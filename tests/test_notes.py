"""Offline tests for the Markdown note preview, source handling and saving."""
from datetime import date
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QTextCursor
from PyQt6.QtWidgets import QApplication, QDialog

from src.core.notes import note_markdown, save_note, source_links
from src.gui.app import ResponseWindow
from src.gui.note_dialog import NoteDialog


class Settings:
    def __init__(self, directory=""):
        self.directory = directory

    def get(self, key, default=""):
        return self.directory if key == "notes_dir" else default

    def set(self, key, value):
        assert key == "notes_dir"
        self.directory = value


class NoteTests(unittest.TestCase):
    stamp = date(2026, 12, 5)

    def test_markdown_has_title_date_body_and_distinct_web_sources(self):
        urls = ["https://example.org/article#section", "https://example.org/article#section",
                "file:///tmp/secret", "https://user:pass@example.org", "https://[invalid"]
        text = note_markdown("**Türkçe**", "Okuma notu", urls, today=self.stamp)
        self.assertEqual(source_links(urls), ("https://example.org/article#section",))
        self.assertEqual(text, "# Okuma notu\n\n2026-12-05\n\n**Türkçe**\n\n"
                               "## Kaynaklar\n- <https://example.org/article#section>\n")

    def test_duplicate_names_create_private_files_without_following_links(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "untouched"
            target.write_text("keep", encoding="utf-8")
            (root / "2026-12-05-örnek.md").symlink_to(target)
            existing = root / "2026-12-05-örnek-2.md"
            existing.write_text("existing", encoding="utf-8")
            result = save_note(root, "# Örnek\n\nYeni not", today=self.stamp)
            self.assertEqual(result.name, "2026-12-05-örnek-3.md")
            self.assertEqual(result.read_text(encoding="utf-8"), "# Örnek\n\nYeni not\n")
            self.assertEqual(stat.S_IMODE(result.stat().st_mode), 0o600)
            self.assertEqual(target.read_text(encoding="utf-8"), "keep")
            self.assertEqual(existing.read_text(encoding="utf-8"), "existing")


class NoteGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_cancel_does_not_create_file_or_remember_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings()
            dialog = NoteDialog("# Deneme", settings, str)
            self.assertFalse(dialog.save_button.isEnabled())
            with patch("src.gui.note_dialog.QFileDialog.getExistingDirectory", return_value=folder):
                dialog.choose_directory()
            self.assertTrue(dialog.save_button.isEnabled())
            dialog.reject()
            self.assertEqual(settings.directory, "")
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_folder_and_edited_preview_are_saved_and_reused(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings()
            dialog = NoteDialog("# İlk", settings, str)
            with patch("src.gui.note_dialog.QFileDialog.getExistingDirectory", return_value=folder):
                dialog.choose_directory()
            dialog.preview.setPlainText("# Yeni başlık\n\nDüzenlendi.")
            dialog.save_button.click()
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            self.assertEqual(settings.directory, folder)
            self.assertEqual(dialog.saved_path.read_text(encoding="utf-8"), "# Yeni başlık\n\nDüzenlendi.\n")
            reused = NoteDialog("# Sonraki", settings, str)
            self.assertTrue(reused.save_button.isEnabled())

    def test_response_button_saves_only_selection_when_present(self):
        with tempfile.TemporaryDirectory() as folder:
            window = ResponseWindow("Sadece bu.\n\nDahil etme.", settings=Settings(folder),
                                    sources=("https://example.org",))
            cursor = window.text_browser.textCursor()
            cursor.setPosition(0)
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            window.text_browser.setTextCursor(cursor)
            with patch.object(NoteDialog, "exec", lambda dialog: (dialog.save_button.click(), dialog.result())[1]):
                window.note_button.click()
            saved, = Path(folder).glob("*.md")
            text = saved.read_text(encoding="utf-8")
            self.assertIn("Sadece bu.", text)
            self.assertNotIn("Dahil etme.", text)
            self.assertIn("https://example.org", text)
            self.assertIn(saved.name, window.note_status.text())

    def test_response_without_selection_preserves_full_markdown(self):
        with tempfile.TemporaryDirectory() as folder:
            window = ResponseWindow("**Yanıt**\n\n`kod`", settings=Settings(folder))
            with patch.object(NoteDialog, "exec", lambda dialog: (dialog.save_button.click(), dialog.result())[1]):
                window.note_button.click()
            saved, = Path(folder).glob("*.md")
            self.assertIn("**Yanıt**\n\n`kod`", saved.read_text(encoding="utf-8"))

    def test_failed_response_has_no_note_button(self):
        window = ResponseWindow("[LLM Hatası (cli)]: örnek", settings=Settings())
        self.assertFalse(hasattr(window, "note_button"))
