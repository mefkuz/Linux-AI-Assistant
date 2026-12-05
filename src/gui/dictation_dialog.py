"""Local dictation preview and guarded insertion into the original window."""
import os
import re
import shutil
import subprocess

from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout,
)


def active_target():
    wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    tool = "kdotool" if wayland and "kde" in desktop else ("xdotool" if not wayland else None)
    executable = shutil.which(tool) if tool else None
    if not executable and tool == "kdotool":
        from src.gui.kwin_focus import kwin_active_id
        identity = kwin_active_id()
        return ("kwin", identity) if identity else None
    if not executable:
        return None
    try:
        result = subprocess.run([executable, "getactivewindow"], capture_output=True, text=True, timeout=1)
    except (OSError, subprocess.SubprocessError):
        return None
    identity = result.stdout.strip()
    return (executable, identity) if result.returncode == 0 and re.fullmatch(r"[{]?[a-fA-F0-9-]+[}]?", identity) and identity != "0" else None


def read_dictation_selection():
    """Only read the system's primary selection, never the Ctrl+C clipboard."""
    wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))
    tool, args = (("wl-paste", ["--primary", "--no-newline", "--type", "text"])
                  if wayland else ("xclip", ["-o", "-selection", "primary", "-target", "UTF8_STRING"]))
    executable = shutil.which(tool)
    if not executable:
        return ""
    try:
        response = subprocess.run([executable, *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  timeout=0.8, check=False)
        if response.returncode == 0:
            return response.stdout.decode("utf-8").strip()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        pass
    return ""


class DictationDialog(QDialog):
    def __init__(self, text, can_insert, tr, parent=None):
        super().__init__(parent)
        self.action = None
        self.setWindowTitle(tr("Sesle yazdır"))
        self.resize(510, 310)
        layout = QVBoxLayout(self)
        self.editor = QPlainTextEdit(text, self)
        hint = QLabel(tr("Ekle demeden metin belgeye yazılmaz.") if can_insert else
                      tr("Hedef pencere doğrulanamadı. Metni kopyalayıp kendin yapıştırabilirsin."), self)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addWidget(self.editor)
        self.buttons = QDialogButtonBox(self)
        self.copy_button = QPushButton(tr("Kopyala"), self)
        self.buttons.addButton(self.copy_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.copy_button.clicked.connect(lambda: self.finish("copy"))
        if can_insert:
            self.insert_button = QPushButton(tr("Ekle"), self)
            self.buttons.addButton(self.insert_button, QDialogButtonBox.ButtonRole.ActionRole)
            self.insert_button.clicked.connect(lambda: self.finish("insert"))
        cancel = self.buttons.addButton(tr("İptal"), QDialogButtonBox.ButtonRole.RejectRole)
        cancel.setAutoDefault(False)
        self.buttons.rejected.connect(self.reject)
        self.editor.setFocus()
        layout.addWidget(self.buttons)

    def finish(self, action):
        if self.editor.toPlainText().strip():
            self.action = action
            self.accept()
