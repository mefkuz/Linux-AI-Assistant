"""Editable preview and explicit destination selection for Markdown notes."""
from pathlib import Path

from PyQt6.QtCore import QStandardPaths, Qt
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox,
    QPlainTextEdit, QPushButton, QVBoxLayout,
)

from src.core.notes import save_note


class NoteDialog(QDialog):
    def __init__(self, markdown, settings, tr, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.tr = tr
        self.saved_path = None
        self.directory = str(settings.get("notes_dir", "") or "")
        self.setWindowTitle(tr("Markdown notu"))
        self.resize(560, 440)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Kaydedilecek metni ve kaynakları düzenleyebilirsin.")))
        self.preview = QPlainTextEdit(markdown)
        layout.addWidget(self.preview)
        folder_row = QHBoxLayout()
        self.folder_label = QLabel()
        self.folder_label.setTextFormat(Qt.TextFormat.PlainText)
        self.folder_label.setWordWrap(True)
        folder_row.addWidget(self.folder_label, 1)
        choose = QPushButton(tr("Klasör seç"))
        choose.clicked.connect(self.choose_directory)
        folder_row.addWidget(choose)
        layout.addLayout(folder_row)
        self.buttons = QDialogButtonBox(self)
        self.save_button = QPushButton(tr("Notu kaydet"), self)
        self.buttons.addButton(self.save_button, QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton(tr("İptal"), QDialogButtonBox.ButtonRole.RejectRole)
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.preview.textChanged.connect(self.update_state)
        self.update_state()

    def update_state(self):
        valid = bool(self.directory and Path(self.directory).is_dir())
        self.folder_label.setText(self.directory if valid else self.tr("Henüz not klasörü seçilmedi."))
        self.save_button.setEnabled(valid and bool(self.preview.toPlainText().strip()))

    def choose_directory(self):
        start = self.directory if self.directory and Path(self.directory).is_dir() else (
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
        )
        directory = QFileDialog.getExistingDirectory(self, self.tr("Not klasörünü seç"), start)
        if directory:
            self.directory = directory
            self.update_state()

    def save(self):
        if not self.directory or not self.preview.toPlainText().strip():
            return
        try:
            self.saved_path = save_note(self.directory, self.preview.toPlainText())
        except (OSError, ValueError):
            QMessageBox.warning(self, self.tr("Markdown notu"), self.tr(
                "Not yazılamadı. Klasörü ve yazma iznini kontrol et."
            ))
            return
        if self.directory != self.settings.get("notes_dir", ""):
            self.settings.set("notes_dir", self.directory)
        self.accept()
