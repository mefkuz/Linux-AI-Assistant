"""User-authorized, keyboard-only Wayland portal session for one paste."""
from uuid import uuid4

from PyQt6.QtCore import QEventLoop, QMetaType, QObject, QTimer, QVariant, pyqtSlot
from PyQt6.QtDBus import QDBusConnection, QDBusMessage, QDBusObjectPath


_SERVICE = "org.freedesktop.portal.Desktop"
_ROOT = "/org/freedesktop/portal/desktop"
_DESKTOP = "org.freedesktop.portal.RemoteDesktop"
_REQUEST = "org.freedesktop.portal.Request"
_SESSION = "org.freedesktop.portal.Session"


def _uint(value):
    variant = QVariant(value)
    variant.convert(QMetaType(QMetaType.Type.UInt.value))
    return variant


class _Response(QObject):
    def __init__(self):
        super().__init__()
        self.loop = QEventLoop()
        self.reply = None

    @pyqtSlot("uint", "QVariantMap")
    def finished(self, code, values):
        self.reply = (code, values)
        self.loop.quit()


class KeyboardPortal:
    def __init__(self, bus=None):
        self.bus = bus if bus is not None else QDBusConnection.sessionBus()
        self.session = None

    def _call(self, path, interface, method, arguments=()):
        message = QDBusMessage.createMethodCall(_SERVICE, path, interface, method)
        message.setArguments(arguments)
        reply = self.bus.call(message, timeout=2500)
        return None if reply.type() == QDBusMessage.MessageType.ErrorMessage else reply.arguments()

    def _request(self, method, arguments, options, *, timeout=3000):
        token = "linux_ai_" + uuid4().hex
        sender = self.bus.baseService().lstrip(":").replace(".", "_")
        path = f"{_ROOT}/request/{sender}/{token}"
        receiver = _Response()
        if not self.bus.connect(_SERVICE, path, _REQUEST, "Response", receiver.finished):
            return None
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(receiver.loop.quit)
        try:
            reply = self._call(_ROOT, _DESKTOP, method, [*arguments, {**options, "handle_token": token}])
            # PyQt may decode a D-Bus object path as a plain Python string.
            returned = reply[0] if reply else None
            if isinstance(returned, QDBusObjectPath):
                returned = returned.path()
            if returned != path:
                return None
            if receiver.reply is None:
                timer.start(timeout)
                receiver.loop.exec()
            if receiver.reply is None:
                self._call(path, _REQUEST, "Close")
                return None
            code, values = receiver.reply
            return values if code == 0 else None
        finally:
            timer.stop()
            self.bus.disconnect(_SERVICE, path, _REQUEST, "Response", receiver.finished)

    def open(self):
        if not self.bus.isConnected():
            return False
        reply = self._request("CreateSession", [], {"session_handle_token": "linux_ai_" + uuid4().hex})
        handle = None if reply is None else reply.get("session_handle")
        if not handle:
            return False
        self.session = handle if isinstance(handle, QDBusObjectPath) else QDBusObjectPath(handle)
        # 1 = keyboard only. No pointer, screen source, clipboard privilege or
        # persistence token is requested.
        selected = self._request("SelectDevices", [self.session], {"types": _uint(1)})
        if selected is None:
            return False
        started = self._request("Start", [self.session, ""], {}, timeout=45000)
        return started is not None and bool(started.get("devices", 0) & 1)

    def paste(self):
        held = []
        ok = True
        try:
            for key in (29, 47):  # Left Control + V, Linux evdev codes.
                if not self._key(key, 1):
                    ok = False
                    break
                held.append(key)
        finally:
            for key in reversed(held):
                if not self._key(key, 0):
                    ok = False
        return ok

    def _key(self, key, state):
        options = {}
        return self._call(_ROOT, _DESKTOP, "NotifyKeyboardKeycode",
                          [self.session, options, key, _uint(state)]) is not None

    def close(self):
        if self.session is not None:
            path = self.session.path()
            self.session = None
            self._call(path, _SESSION, "Close")
