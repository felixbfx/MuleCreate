"""A held shortcut triggers its command once - every action with a key, also of the bars and F9 (Qt repeats a held
shortcut about every 40 ms: the session protocols counted 820 roundings from 143 presses)."""
from PySide6.QtGui import QAction

from tests.harness import H


def test_held_key_triggers_once(h: H):
    keyed = [a for a in h.w.findChildren(QAction) if a.shortcuts()]
    repeating = [a.text() for a in keyed if a.autoRepeat()]
    undo = [a for a, aid in h.w._key_bound if aid in ("edit.undo", "edit.redo")]
    assert len(keyed) > 10, len(keyed)
    assert undo, "undo/redo have their keys"
    assert not repeating, repeating  # undo/redo too: one step per press (Felix 11.12.)
