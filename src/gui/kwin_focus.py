"""Read only the active KDE window ID using a short-lived KWin script."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import UUID, uuid4


def kwin_active_id():
    qdbus = shutil.which("qdbus6")
    if not qdbus:
        return None
    try:
        from PyQt6.QtCore import QEventLoop, QObject, QTimer, pyqtClassInfo, pyqtSlot
        from PyQt6.QtDBus import QDBusConnection
    except ImportError:
        return None

    @pyqtClassInfo("D-Bus Interface", "org.linuxai.WindowProbe")
    class WindowProbe(QObject):
        done = False
        identity = None

        @pyqtSlot(str)
        def capture(self, identity):
            try:
                value = UUID(identity)
                if value.int:
                    self.identity = str(value)
            except ValueError:
                pass
            self.done = True
            loop.quit()

    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return None
    tag = "linux_ai_probe_" + uuid4().hex
    object_path = "/" + tag
    loop = QEventLoop()
    probe = WindowProbe()
    if not bus.registerObject(object_path, probe, QDBusConnection.RegisterOption.ExportAllSlots):
        return None

    def call(path, method, *args):
        return subprocess.run([qdbus, "org.kde.KWin", path, method, *args],
                              capture_output=True, text=True, timeout=0.9)

    script_loaded = False
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    try:
        with tempfile.TemporaryDirectory(prefix="linux-ai-focus-") as temporary:
            path = Path(temporary) / "focus.js"
            destination = ", ".join(map(json.dumps, (
                bus.baseService(), object_path, "org.linuxai.WindowProbe", "capture",
            )))
            path.write_text(
                "const win = workspace.activeWindow;\n"
                f"callDBus({destination}, win ? String(win.internalId) : '');\n", encoding="utf-8",
            )
            loaded = call("/Scripting", "org.kde.kwin.Scripting.loadScript", str(path), tag)
            number = loaded.stdout.strip()
            if loaded.returncode or not number.isdecimal():
                return None
            script_loaded = True
            for script_path in (f"/Scripting/Script{number}", f"/{number}"):
                start = call(script_path, "org.kde.kwin.Script.run")
                if not start.returncode:
                    break
            else:
                return None
            if not probe.done:
                timer.start(650)
                loop.exec()
            return probe.identity
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return None
    finally:
        timer.stop()
        if script_loaded:
            try:
                call("/Scripting", "org.kde.kwin.Scripting.unloadScript", tag)
            except (OSError, subprocess.SubprocessError):
                pass
        bus.unregisterObject(object_path)
