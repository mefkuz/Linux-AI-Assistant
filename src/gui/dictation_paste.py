"""A paste waits for the original focus and never redirects to another app."""
import os
import shutil
import subprocess

from PyQt6.QtCore import QEventLoop, QTimer

from src.gui.wayland_keyboard import KeyboardPortal
from src.tools.os_input import ensure_ydotoold, get_ydotool_socket_path, is_wayland, send_key_combination


def copy_native(text, clipboard):
    if is_wayland():
        executable = shutil.which("wl-copy")
        if executable:
            try:
                result = subprocess.run([executable, "--type", "text/plain;charset=utf-8"],
                    input=text.encode("utf-8"), stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=3)
                if result.returncode == 0:
                    return
            except (OSError, subprocess.SubprocessError):
                pass
    clipboard.setText(text)


def _wait_for_focus(is_original):
    for i in range(5):
        if is_original():
            return True
        if i != 4:
            loop = QEventLoop()
            QTimer.singleShot(125, loop.quit)
            loop.exec()
    return False


def _ydotool_paste(executable):
    try:
        result = subprocess.run(
            [executable, "key", "--key-delay=50", "29:1", "47:1", "47:0", "29:0"],
            env=dict(os.environ, YDOTOOL_SOCKET=get_ydotool_socket_path()),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def paste_into_original(text, clipboard, is_original):
    """Return pasted, copied, or wrong-target; never emit unverified input."""
    if not _wait_for_focus(is_original):
        return "wrong-target"
    if not is_wayland():
        copy_native(text, clipboard)
        if not is_original():
            return "copied"
        return "pasted" if send_key_combination("ctrl+v")[0] else "copied"

    executable = shutil.which("ydotool")
    if executable and ensure_ydotoold():
        if not _wait_for_focus(is_original):
            return "wrong-target"
        copy_native(text, clipboard)
        if not is_original():
            return "copied"
        if _ydotool_paste(executable):
            return "pasted"

    portal = KeyboardPortal()
    try:
        if not portal.open():
            # Keyboard permission declined or unavailable. Copy only while the
            # original destination remains active, never send keys.
            if not _wait_for_focus(is_original):
                return "wrong-target"
            copy_native(text, clipboard)
            return "copied"
        if not _wait_for_focus(is_original):
            return "wrong-target"
        copy_native(text, clipboard)
        if not is_original():
            return "copied"
        return "pasted" if portal.paste() else "copied"
    finally:
        portal.close()
