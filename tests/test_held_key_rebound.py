"""A held shortcut triggers its command once - also after the keymap changed (a key rebound, another preset): every
action that has a key then is set again, not only those of the menus."""
from PySide6.QtGui import QAction, QKeySequence

from tests.harness import H


def test_held_key_once_after_a_keymap_change(h: H):
    from sketch_machine import keymap
    late = QAction("late command", h.w)  # (an action that got its key after the start)
    late.setShortcut(QKeySequence("Ctrl+Alt+Shift+F11"))
    h.w.addAction(late)
    try:
        assert late.autoRepeat(), "Qt's default: repeats"
        keymap.use_preset(keymap.DEFAULT_PRESET)  # (announces a keymap change)
        keymap._changed()
        keyed = [a for a in h.w.findChildren(QAction) if a.shortcuts()]
        repeating = [a.text() for a in keyed if a.autoRepeat()]
        assert not repeating, repeating
    finally:
        h.w.removeAction(late)
        late.deleteLater()
