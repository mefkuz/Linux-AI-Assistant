"""Tests for the guarded clipboard/native Wayland paste path."""
import unittest
from unittest.mock import Mock, patch

from src.gui.dictation_paste import copy_native, paste_into_original
from src.gui.wayland_keyboard import KeyboardPortal


class DictationPasteTests(unittest.TestCase):
    def test_wayland_clipboard_keeps_utf8_and_uses_detached_streams(self):
        clipboard = Mock()
        with patch("src.gui.dictation_paste.is_wayland", return_value=True), patch(
            "src.gui.dictation_paste.shutil.which", return_value="/usr/bin/wl-copy"
        ), patch("src.gui.dictation_paste.subprocess.run", return_value=Mock(returncode=0)) as run:
            copy_native("Türkçe 🌿", clipboard)
        self.assertEqual(run.call_args.kwargs["input"], "Türkçe 🌿".encode())
        self.assertIn("text/plain;charset=utf-8", run.call_args.args[0])
        clipboard.setText.assert_not_called()

    def test_native_portal_fallback_and_session_close_without_uinput(self):
        focus, clipboard = Mock(return_value=True), Mock()
        with patch("src.gui.dictation_paste.is_wayland", return_value=True), patch(
            "src.gui.dictation_paste.shutil.which", return_value="/usr/bin/ydotool"
        ), patch("src.gui.dictation_paste.ensure_ydotoold", return_value=False), patch(
            "src.gui.dictation_paste.copy_native"
        ) as copy, patch("src.gui.dictation_paste.KeyboardPortal") as factory:
            portal = factory.return_value
            portal.open.return_value = portal.paste.return_value = True
            self.assertEqual(paste_into_original("metin", clipboard, focus), "pasted")
        portal.open.assert_called_once_with()
        copy.assert_called_once_with("metin", clipboard)
        portal.paste.assert_called_once_with()
        portal.close.assert_called_once_with()

    def test_denied_portal_only_copies_no_key(self):
        clipboard = Mock()
        with patch("src.gui.dictation_paste.is_wayland", return_value=True), patch(
            "src.gui.dictation_paste.shutil.which", return_value=None
        ), patch("src.gui.dictation_paste.copy_native") as copy, patch(
            "src.gui.dictation_paste.KeyboardPortal"
        ) as factory:
            portal = factory.return_value
            portal.open.return_value = False
            self.assertEqual(paste_into_original("metin", clipboard, lambda: True), "copied")
        copy.assert_called_once_with("metin", clipboard)
        portal.paste.assert_not_called()
        portal.close.assert_called_once_with()

    def test_focus_change_during_portal_permission_never_pastes(self):
        clipboard = Mock()
        with patch("src.gui.dictation_paste.is_wayland", return_value=True), patch(
            "src.gui.dictation_paste.shutil.which", return_value=None
        ), patch("src.gui.dictation_paste.copy_native") as copy, patch(
            "src.gui.dictation_paste.KeyboardPortal"
        ) as factory, patch("src.gui.dictation_paste._wait_for_focus", side_effect=[True, False]):
            portal = factory.return_value
            portal.open.return_value = True
            self.assertEqual(paste_into_original("metin", clipboard, lambda: False), "wrong-target")
        copy.assert_not_called()
        portal.paste.assert_not_called()
        portal.close.assert_called_once_with()

    def test_guard_checks_focus_again_after_clipboard(self):
        clipboard = Mock()
        with patch("src.gui.dictation_paste.is_wayland", return_value=True), patch(
            "src.gui.dictation_paste.shutil.which", return_value=None
        ), patch("src.gui.dictation_paste.copy_native"), patch(
            "src.gui.dictation_paste.KeyboardPortal"
        ) as factory, patch("src.gui.dictation_paste._wait_for_focus", return_value=True):
            portal = factory.return_value
            portal.open.return_value = True
            self.assertEqual(paste_into_original("metin", clipboard, lambda: False), "copied")
        portal.paste.assert_not_called()
        portal.close.assert_called_once_with()

    def test_portal_requests_keyboard_only_and_releases_modifier_on_error(self):
        portal = KeyboardPortal(Mock())
        portal.bus.isConnected.return_value = True
        portal._request = Mock(side_effect=[
            {"session_handle": "/session/test"}, {}, {"devices": 1},
        ])
        self.assertTrue(portal.open())
        self.assertEqual(portal._request.call_args_list[1].args[2]["types"].value(), 1)
        self.assertEqual(portal._request.call_args_list[2].args[2], {})
        portal._key = Mock(side_effect=[True, False, True])
        self.assertFalse(portal.paste())
        self.assertEqual([call.args for call in portal._key.call_args_list], [(29, 1), (47, 1), (29, 0)])


    def test_portal_accepts_string_object_paths_returned_by_pyqt(self):
        bus = Mock()
        bus.baseService.return_value = ":1.42"
        portal = KeyboardPortal(bus)
        def fake_call(path, interface, method, args):
            token = args[-1]["handle_token"]
            request_path = "/org/freedesktop/portal/desktop/request/1_42/" + token
            response_slot = bus.connect.call_args.args[-1]
            response_slot(0, {"devices": 1})
            return [request_path]
        portal._call = fake_call
        self.assertEqual(portal._request("Start", [], {}), {"devices": 1})
        bus.disconnect.assert_called_once()
