"""Offline checks for the two hotkeys and explicit dictation handoff."""
import signal
import unittest
from unittest.mock import Mock, patch

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QDialog, QWidget

from src.audio.hotkeys import HotkeyManager, ShortcutChord, validate_hotkeys
from pynput.keyboard import Key, KeyCode
from src.gui.app import AppManager, OverlayWindow, SettingsWindow
from src.gui.dictation_dialog import DictationDialog, active_target
from src.core.settings import DEFAULT_SETTINGS


class DictationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_draft_pill_swaps_sparkle_and_checkmark_without_resizing(self):
        overlay = OverlayWindow({}, QWidget())
        pill = overlay.draft_pill
        pill.show()
        pill.resize(pill.sizeHint())
        pill.ensurePolished()
        initial = pill.sizeHint()
        rendered_normal = pill.grab().toImage()
        for state in (QIcon.State.Off, QIcon.State.On):
            icon = pill.icon().pixmap(pill.iconSize(), QIcon.Mode.Normal, state).toImage()
            self.assertTrue(any(icon.pixelColor(x, y).alpha()
                                for y in range(icon.height()) for x in range(icon.width())))
        states = []
        overlay.draft_toggled.connect(states.append)
        pill.click()
        self.assertTrue(pill.isChecked())
        self.assertEqual(pill.sizeHint(), initial)
        rendered_checked = pill.grab().toImage()
        self.assertEqual(rendered_checked.size(), rendered_normal.size())
        changed = [(x, y) for y in range(rendered_normal.height()) for x in range(rendered_normal.width())
                   if rendered_normal.pixel(x, y) != rendered_checked.pixel(x, y)]
        self.assertTrue(changed)
        xs, ys = zip(*changed)
        scale = pill.devicePixelRatioF()
        self.assertLess(max(xs) - min(xs), 16 * scale)
        self.assertLess(max(ys) - min(ys), 16 * scale)
        pill.click()
        self.assertEqual(states, [True, False])
        self.assertEqual(pill.sizeHint(), initial)
        self.assertEqual(pill.grab().toImage(), rendered_normal)

    def test_independent_hotkey_callbacks_and_overlap(self):
        ask, dictate = Mock(), Mock()
        one, two = "<ctrl>+<alt>+a", "<ctrl>+<alt>+d"
        with patch("src.audio.hotkeys.ShortcutListener") as listener:
            manager = HotkeyManager(one, ask, two, dictate)
            manager.start()
            installed = listener.call_args.args[0]
            installed[one]()
            installed[two]()
            ask.assert_called_once_with()
            dictate.assert_called_once_with()
            manager.update_hotkeys(one, "")
            self.assertEqual(list(listener.call_args.args[0]), [one])
        for combo in ("a+<alt>+<ctrl>", "<ctrl>+a", "<ctrl>+<alt>+<shift>+a"):
            with self.assertRaisesRegex(ValueError, "conflict"):
                validate_hotkeys(one, combo)

    def test_main_key_required_even_if_its_previous_release_was_lost(self):
        action = Mock()
        chord = ShortcutChord("<ctrl>+<alt>+y", action)
        y = KeyCode.from_char("y")
        for key in (Key.ctrl, Key.alt, KeyCode.from_char("a")):
            chord.press(key)
        action.assert_not_called()
        chord.press(y)
        chord.press(y)
        action.assert_called_once_with()
        chord.release(Key.alt)
        chord.release(Key.ctrl)
        chord.press(Key.ctrl)
        chord.press(Key.alt)
        action.assert_called_once_with()
        chord.press(y)
        self.assertEqual(action.call_count, 2)

    def test_modifier_only_binding_is_invalid(self):
        with self.assertRaisesRegex(ValueError, "invalid"):
            validate_hotkeys("<ctrl>+<alt>", "")
        with self.assertRaisesRegex(ValueError, "invalid"):
            validate_hotkeys("<ctrl>+<alt>+a", "<ctrl>+<alt>")

    def test_settings_reject_conflict_and_save_two_distinct_bindings(self):
        class Settings(dict):
            def set(self, key, value):
                self[key] = value

        settings = Settings(DEFAULT_SETTINGS)
        manager = Mock()
        window = SettingsWindow(settings, manager)
        window.dictate_hotkey_input.setText(window.hotkey_input.text())
        with patch("src.gui.app.QMessageBox.warning") as warning:
            window._save()
        warning.assert_called_once()
        self.assertEqual(settings["dictation_hotkey"], "")
        manager.update_hotkeys.assert_not_called()
        window.dictate_hotkey_input.setText("<ctrl>+<alt>+d")
        with patch("src.gui.app.QMessageBox.information"):
            window._save()
        self.assertEqual(settings["dictation_hotkey"], "<ctrl>+<alt>+d")
        manager.update_hotkeys.assert_called_once_with(settings["hotkey"], settings["dictation_hotkey"])

    def test_preview_requires_explicit_choice_and_preserves_edits(self):
        cancelled = DictationDialog("ilk", True, str)
        cancelled.reject()
        self.assertIsNone(cancelled.action)
        self.assertEqual(cancelled.result(), QDialog.DialogCode.Rejected)
        dialog = DictationDialog("ilk", True, str)
        dialog.editor.setPlainText("Düzenlenmiş metin.")
        self.assertIsNone(dialog.action)
        dialog.insert_button.click()
        self.assertEqual(dialog.action, "insert")
        self.assertEqual(dialog.editor.toPlainText(), "Düzenlenmiş metin.")
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        fallback = DictationDialog("metin", False, str)
        self.assertFalse(hasattr(fallback, "insert_button"))
        fallback.copy_button.click()
        self.assertEqual(fallback.action, "copy")

    def test_missing_original_window_falls_back_to_copy_preview(self):
        manager = AppManager.__new__(AppManager)
        manager.app, manager.tray = Mock(), Mock()
        manager._show_dictation_gui = Mock()
        with patch("src.gui.app.paste_into_original") as paste:
            manager._insert_dictation("Metin", None)
        manager._show_dictation_gui.assert_called_once_with("Metin", None)
        manager.app.clipboard.assert_not_called()
        paste.assert_not_called()

    def test_dictation_does_not_call_model_or_accept_cancelled_audio(self):
        import threading
        manager = AppManager.__new__(AppManager)
        manager.comm, manager.audio, manager.router = Mock(), Mock(), Mock()
        manager.audio.listen_and_transcribe.return_value = "çıktı"
        manager._is_listening = True
        target = ("kdotool", "abc-123")
        cancel = threading.Event()
        manager._record_dictation(target, cancel, "seçim")
        manager.router.assert_not_called()
        manager.router.parse_and_route.assert_not_called()
        manager.comm.show_dictation.emit.assert_called_once_with("çıktı", target, "seçim")
        manager.comm.reset_mock()
        manager._is_listening = True
        cancel.set()
        manager._record_dictation(target, cancel, "seçim")
        manager.comm.show_dictation.emit.assert_not_called()

    def test_wayland_does_not_mistake_xwayland_window_for_target(self):
        env = {"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "KDE"}
        with patch.dict("os.environ", env, clear=True), patch(
            "src.gui.dictation_dialog.shutil.which", return_value=None
        ) as find, patch("src.gui.kwin_focus.kwin_active_id", side_effect=[None, "active-uuid"]):
            self.assertIsNone(active_target())
            self.assertEqual(active_target(), ("kwin", "active-uuid"))
        self.assertEqual([call.args[0] for call in find.call_args_list], ["kdotool", "kdotool"])

    def test_shortcut_toggles_one_listening_overlay_without_starting_another_worker(self):
        for mode in ("ask", "dictate"):
            with self.subTest(mode=mode):
                manager = AppManager.__new__(AppManager)
                manager._dictation_pending = manager._capture_busy = manager._is_listening = False
                manager._last_hotkey_time = 0
                manager.app, manager.overlay, manager.comm = Mock(), Mock(), Mock()
                manager._show_overlay = Mock()
                manager._hide_overlay = Mock()
                manager._start_waveform = Mock()
                manager._stop_waveform = Mock()
                other = "dictate" if mode == "ask" else "ask"
                with patch("src.gui.app.active_target", return_value=None), patch(
                    "src.gui.app.threading.Thread"
                ) as worker, patch("src.gui.app.time.monotonic", side_effect=[10, 10.02, 10.2, 10.25, 10.6, 11]):
                    manager._capture_requested(mode)
                    cancel = manager._capture_cancel
                    manager._capture_requested(mode)  # duplicate event
                    manager._capture_requested(other)
                    self.assertFalse(cancel.is_set())
                    manager._capture_requested(mode)  # deliberate second press
                    self.assertTrue(cancel.is_set())
                    manager._capture_requested(mode)  # worker still cleaning up
                    manager._show_overlay.assert_called_once_with()
                    manager._hide_overlay.assert_called_once_with()
                    manager._stop_waveform.assert_called_once_with()
                    count = worker.call_count
                    manager._capture_finished()
                    manager._capture_requested(mode)
                    self.assertGreater(worker.call_count, count)
                    self.assertEqual(manager._show_overlay.call_count, 2)

    def test_cancelled_ask_does_not_send_transcript_to_router(self):
        import threading
        manager = AppManager.__new__(AppManager)
        manager.comm, manager.audio, manager.router = Mock(), Mock(), Mock()
        manager._is_listening = True
        cancel = threading.Event()

        def late_transcript(**kwargs):
            self.assertIs(kwargs["cancel_event"], cancel)
            cancel.set()
            return "İptal edilmiş konuşma"

        manager.audio.listen_and_transcribe.side_effect = late_transcript
        manager._process("", cancel)
        manager.router.parse_and_route.assert_not_called()
        manager.comm.show_response.emit.assert_not_called()

    def test_external_shortcuts_route_signals_to_the_correct_mode(self):
        manager = AppManager.__new__(AppManager)
        manager._capture_requested = Mock()
        for sig, name in ((signal.SIGUSR1, "ask"), (signal.SIGUSR2, "dictate")):
            manager._sig_handler(sig, None)
            manager._check_sigusr1()
            manager._capture_requested.assert_called_with(name)
