import logging

from pynput import keyboard

logger = logging.getLogger(__name__)


_MODIFIERS = frozenset((keyboard.Key.ctrl, keyboard.Key.alt, keyboard.Key.shift, keyboard.Key.cmd))


def _shortcut_keys(shortcut):
    keys = frozenset(keyboard.HotKey.parse(shortcut))
    if len(keys - _MODIFIERS) != 1:
        raise ValueError("invalid")
    return keys


def validate_hotkeys(ask, dictate):
    ask_keys = _shortcut_keys(ask)
    if dictate:
        dictate_keys = _shortcut_keys(dictate)
        if ask_keys <= dictate_keys or dictate_keys <= ask_keys:
            raise ValueError("conflict")


class ShortcutChord:
    """Activate only on the main key's press, never on a modifier press."""

    def __init__(self, shortcut, callback):
        keys = _shortcut_keys(shortcut)
        self.modifiers = keys & _MODIFIERS
        self.main_key, = keys - _MODIFIERS
        self.callback = callback
        self.held_modifiers = set()
        self.triggered = False

    def press(self, key):
        if key in self.modifiers:
            self.held_modifiers.add(key)
        elif key == self.main_key and self.held_modifiers == self.modifiers and not self.triggered:
            self.triggered = True
            self.callback()

    def release(self, key):
        if key == self.main_key or key in self.modifiers:
            # Losing a main-key release must not leave it armed for a later
            # modifier-only chord. Releasing a modifier ends the current chord.
            self.triggered = False
            self.held_modifiers.discard(key)


class ShortcutListener(keyboard.Listener):
    def __init__(self, bindings):
        self.chords = [ShortcutChord(shortcut, callback) for shortcut, callback in bindings.items()]
        super().__init__(on_press=self._press, on_release=self._release)

    def _press(self, key, *_):
        canonical = self.canonical(key)
        for chord in self.chords:
            chord.press(canonical)

    def _release(self, key, *_):
        canonical = self.canonical(key)
        for chord in self.chords:
            chord.release(canonical)


class HotkeyManager:
    def __init__(self, hotkey_str, trigger_callback, dictate_str="", dictate_callback=None):
        self.hotkey_str = hotkey_str
        self.trigger_callback = trigger_callback
        self.dictate_str = dictate_str
        self.dictate_callback = dictate_callback
        self.listener = None

    def start(self):
        try:
            try:
                validate_hotkeys(self.hotkey_str, self.dictate_str)
            except ValueError:
                logger.warning("Dikte kısayolu geçersiz veya çakışıyor; yalnızca soru kısayolu kullanılacak.")
                bindings = {self.hotkey_str: self.trigger_callback}
            else:
                bindings = {self.hotkey_str: self.trigger_callback}
                if self.dictate_str and self.dictate_callback:
                    bindings[self.dictate_str] = self.dictate_callback
            self.listener = ShortcutListener(bindings)
            self.listener.start()
        except Exception as exc:
            logger.error("Kısayol dinleyicisi başlatılamadı: %s", exc)

    def stop(self):
        if self.listener:
            self.listener.stop()
            self.listener = None

    def update_hotkeys(self, ask, dictate):
        if (ask, dictate) != (self.hotkey_str, self.dictate_str):
            self.stop()
            self.hotkey_str, self.dictate_str = ask, dictate
            self.start()

    def update_hotkey(self, new_hotkey_str):
        self.update_hotkeys(new_hotkey_str, self.dictate_str)
