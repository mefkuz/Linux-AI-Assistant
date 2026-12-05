"""Offline tests for opt-in AI dictation and screenshot sharing."""
import json
import unittest
from unittest.mock import Mock, patch

from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication, QWidget

from src.gui.app import AppManager, OverlayWindow, UserQuestionDialog
from src.gui.dictation_dialog import read_dictation_selection
from src.llm.client import LLMClient
from src.tools.executor import ToolExecutor
from src.tools.image_annotations import encode_image, prepare_visual_answer
from src.tools.questions import VisualAnswer


class DraftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def image(self):
        image = QImage(64, 64, QImage.Format.Format_RGB32)
        image.fill(0xffdddddd)
        return {"name": "fixture.png", "data": encode_image(image)}

    def test_ai_pill_sends_without_opening_dictation_preview(self):
        overlay = OverlayWindow({}, QWidget())
        self.assertFalse(overlay.draft_pill.isChecked())
        self.assertFalse(hasattr(overlay, "mode_label"))
        choices = []
        overlay.draft_toggled.connect(choices.append)
        overlay.draft_pill.click()
        self.assertEqual(choices, [True])
        manager = AppManager.__new__(AppManager)
        manager.overlay = overlay
        manager._draft_selected = True
        with patch("src.gui.app.DictationDialog") as preview, patch("src.gui.app.threading.Thread") as thread:
            manager._show_dictation_gui("Dikte edilmiş soru", ("kwin", "ilk"), "İşaretli başlık")
        preview.assert_not_called()
        thread.assert_called_once_with(target=manager._generate_dictation_draft,
                                       args=("Dikte edilmiş soru", "İşaretli başlık", ("kwin", "ilk")), daemon=True)
        thread.return_value.start.assert_called_once_with()

    def test_plain_dictation_still_opens_preview_without_sending_to_ai(self):
        manager = AppManager.__new__(AppManager)
        manager.overlay = Mock()
        manager._draft_selected = False
        with patch("src.gui.app.DictationDialog") as preview, patch("src.gui.app.threading.Thread") as thread:
            manager._show_dictation_gui("Dikte edilmiş metin", None, "İşaretli başlık")
        preview.assert_called_once()
        thread.assert_not_called()

    def test_draft_uses_separate_prompt_no_history_and_sends_only_explicit_input(self):
        manager = AppManager.__new__(AppManager)
        manager.settings = {"dictation_system_prompt": "Özel taslak promptu"}
        manager.comm = Mock()
        manager._dictation_pending = True
        with patch("src.gui.app.LLMClient") as factory:
            client = factory.return_value
            client.generate_response.return_value = "Taslak [EKRANDA_GOSTER]"
            manager._generate_dictation_draft("Araştır", "Seçim", ("kwin", "ilk"))
        self.assertTrue(factory.call_args.kwargs["draft_mode"])
        prompt, payload = client.generate_response.call_args.args
        self.assertIn("Özel taslak promptu", prompt)
        self.assertEqual(json.loads(payload), {"istek": "Araştır", "seçili_metin": "Seçim"})
        self.assertFalse(client.generate_response.call_args.kwargs["use_history"])
        manager.comm.finish_dictation_draft.emit.assert_called_once_with("Taslak", ("kwin", "ilk"), False, "Seçim")
        manager.comm.show_response.emit.assert_not_called()
        self.assertTrue(manager._dictation_pending)

    def test_ai_draft_is_inserted_without_response_window(self):
        manager = AppManager.__new__(AppManager)
        manager.app = Mock()
        manager._dictation_pending = True
        target = ("kwin", "ilk")
        with patch.object(manager, "_show_response_gui") as response, patch.object(
            manager, "_show_dictation_gui"
        ) as preview, patch("src.gui.app.active_target", return_value=target), patch(
            "src.gui.app.paste_into_original", side_effect=lambda text, clipboard, focused:
                "pasted" if focused() else "wrong-target"
        ) as paste:
            manager._finish_dictation_draft_gui("Yeni metin", target, False)
        self.assertEqual(paste.call_args.args[0], "Yeni metin")
        response.assert_not_called()
        preview.assert_not_called()
        self.assertFalse(manager._dictation_pending)

    def test_moved_focus_preserves_draft_without_pasting_elsewhere(self):
        manager = AppManager.__new__(AppManager)
        manager.app = Mock()
        manager._dictation_pending = True
        with patch.object(manager, "_show_dictation_gui") as preview, patch(
            "src.gui.app.active_target", return_value=("kwin", "diğer")
        ), patch("src.gui.app.paste_into_original") as paste:
            def check_focus(text, clipboard, focused):
                self.assertFalse(focused())
                return "wrong-target"
            paste.side_effect = check_focus
            manager._finish_dictation_draft_gui("Taslak", ("kwin", "ilk"), False)
        preview.assert_called_once_with("Taslak", None)
        self.assertFalse(manager._dictation_pending)

    def test_wayland_only_reads_primary_selection_as_utf8(self):
        with patch.dict("os.environ", {"XDG_SESSION_TYPE": "wayland"}), patch(
            "src.gui.dictation_dialog.shutil.which", return_value="/usr/bin/wl-paste"
        ), patch("src.gui.dictation_dialog.subprocess.run",
                 return_value=Mock(returncode=0, stdout="İşaretli başlık".encode())) as run:
            self.assertEqual(read_dictation_selection(), "İşaretli başlık")
        self.assertEqual(run.call_args.args[0],
                         ["/usr/bin/wl-paste", "--primary", "--no-newline", "--type", "text"])

    def test_changed_selection_does_not_get_overwritten(self):
        manager = AppManager.__new__(AppManager)
        manager.app = Mock()
        target = ("kwin", "ilk")
        with patch.object(manager, "_show_dictation_gui") as preview, patch(
            "src.gui.app.active_target", return_value=target
        ), patch("src.gui.app.read_dictation_selection", return_value="Yeni seçim"), patch(
            "src.gui.app.paste_into_original"
        ) as paste:
            def check_focus(text, clipboard, destination):
                self.assertFalse(destination())
                return "wrong-target"
            paste.side_effect = check_focus
            manager._finish_dictation_draft_gui("Taslak", target, False, "İlk seçim")
        preview.assert_called_once_with("Taslak", None)

    def test_model_error_is_never_pasted(self):
        manager = AppManager.__new__(AppManager)
        manager._dictation_pending = True
        with patch.object(manager, "_show_response_gui") as response, patch(
            "src.gui.app.paste_into_original"
        ) as paste:
            manager._finish_dictation_draft_gui("Model hatası", ("kwin", "ilk"), True)
        response.assert_called_once_with("Model hatası")
        paste.assert_not_called()
        self.assertFalse(manager._dictation_pending)

    def test_draft_does_not_expose_file_desktop_clipboard_or_shell_tools(self):
        client = LLMClient({"llm_mode": "local"}, draft_mode=True)
        schema = {t["function"]["name"]: t["function"] for t in client._tool_definitions()}
        self.assertEqual(set(schema), {"ask_user", "web_search"})
        self.assertNotIn("image_paths", schema["ask_user"]["parameters"]["properties"])
        executor = ToolExecutor({}, draft_mode=True)
        for name in ("run_shell_command", "get_clipboard_text", "read_screen_text", "read_file", "write_file"):
            with self.subTest(name=name):
                self.assertIn("unavailable", executor.execute_tool(name, {}))

    def test_draft_screenshot_denial_does_not_capture_even_with_auto_allow(self):
        confirm = Mock(return_value=False)
        question = Mock(return_value="Görselsiz devam.")
        executor = ToolExecutor({"auto_allow_clipboard": True}, confirm_callback=confirm,
                                question_callback=question, draft_mode=True)
        with patch("src.tools.question_images.capture_screenshot") as grab, patch(
            "src.tools.question_images.load_attachment"
        ) as load:
            out = executor.execute_tool("ask_user", {"question": "Eksik mi?", "screenshot": True,
                                                   "image_paths": ["/tmp/fixture.png"]})
        grab.assert_not_called()
        load.assert_not_called()
        confirm.assert_called_once()
        self.assertTrue(question.call_args.args[0]["draft_screenshot_requested"])
        self.assertEqual(json.loads(out)["status"], "answered")
        self.assertEqual(executor.pending_answer_images, [])

    def test_capture_approval_still_requires_explicit_sharing(self):
        screenshot = self.image()
        question = {"question": "Neresi?", "draft_screenshot_requested": True,
                    "attachments": [screenshot]}
        dialog = UserQuestionDialog(question)
        self.assertFalse(dialog.share_screenshot.isChecked())
        dialog.answer_input.setPlainText("Sadece bu metni kullan.")
        dialog._submit_text()
        self.assertIsInstance(dialog.answer, str)
        shared = UserQuestionDialog(question)
        shared.share_screenshot.setChecked(True)
        shared._submit_text()
        self.assertIsInstance(shared.answer, VisualAnswer)
        self.assertTrue(shared.answer.send_images)
        self.assertTrue(shared.answer.only_marked_regions)
        continued = UserQuestionDialog(question)
        continued.share_screenshot.setChecked(True)
        continued._continue_without_image()
        self.assertIsInstance(continued.answer, str)
        grab_permission = Mock(return_value=True)
        callback = Mock(return_value=shared.answer)
        executor = ToolExecutor({"auto_allow_clipboard": True}, confirm_callback=grab_permission,
                                question_callback=callback, draft_mode=True)
        with patch("src.tools.question_images.capture_screenshot", return_value=screenshot) as grab:
            executor.execute_tool("ask_user", {"question": "Neresi?", "screenshot": True})
            executor.execute_tool("ask_user", {"question": "Tekrar?", "screenshot": True})
        self.assertEqual(grab_permission.call_count, 2)
        self.assertEqual(grab.call_count, 2)
        self.assertEqual(len(executor.pending_answer_images), 1)

    def test_marked_draft_shares_only_the_selected_crop(self):
        import base64
        from src.tools.question_images import decode_image
        marks = [{"shape": "box", "image": 0, "points": [.25, .25, .75, .75], "label": ""}]
        answer = VisualAnswer("bak", [self.image()], marks, True, only_marked_regions=True)
        with patch("src.tools.image_annotations.ocr_rows", return_value=[]):
            _, urls = prepare_visual_answer(answer)
        crop = decode_image(base64.b64decode(urls[0].split(",", 1)[1]))
        self.assertEqual((crop.width(), crop.height()), (32, 32))
