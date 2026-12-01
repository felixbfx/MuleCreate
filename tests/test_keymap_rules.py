"""Keymap rules in the window (review G5): swapping in the clash dialog keeps the safety rule for both actions (K2),
a window command on Alt+letter acts in the viewport (K3), a held V ends when the viewport loses the focus."""
import os

from tests.harness import H, Qt


def _clean():
    from sketch_machine import keymap
    keymap.use_preset(keymap.DEFAULT_PRESET)
    d = keymap.presets_dir()
    for f in os.listdir(d):
        os.remove(os.path.join(d, f))


def test_swap_checks_the_safety_rule_for_both_actions(h: H):
    """tool.pen onto Ctrl+S, answer "Swap": file.save would get "A" – a window command on a plain letter (typing a
    note would save). The swap is refused, nothing changes; the dialog does not offer it. A swap both sides may take
    still works."""
    from sketch_machine import keymap, prefs
    _clean()
    try:
        win = h.w.open_settings(prefs.KEYMAP)
        page = win.keymap_page
        page.ask_name = lambda: ("Swap test", True)
        asked = []
        page.ask_conflict = lambda aid, key, clashes: asked.append(page.swap_problem(aid, key, clashes)) or "swap"
        assert not page.assign("tool.pen", "Ctrl+S")
        assert asked and asked[0], "the dialog must know that swapping is not possible here"
        assert keymap.keys("file.save") == ("Ctrl+S",) and keymap.keys("tool.pen") == ("A",)
        assert keymap.allowed("file.save", keymap.key("file.save"))
        asked.clear()
        assert page.assign("edit.translate", "R")  # Move <-> Rotate: both may take a letter
        assert asked == [None]
        assert keymap.key("edit.translate") == "R" and keymap.key("edit.rotate") == "T"
        win.close()
    finally:
        _clean()


def test_held_v_ends_when_the_viewport_loses_the_focus(h: H):
    """Like Space, Ctrl, P and S: a key held while the focus goes elsewhere never sees its release."""
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QFocusEvent
    from PySide6.QtWidgets import QApplication
    h.v._vsnap = True
    QApplication.sendEvent(h.v, QFocusEvent(QEvent.FocusOut, Qt.OtherFocusReason))
    assert not h.v._vsnap, "V stays held after the focus went"


def test_window_command_on_alt_letter_acts_in_the_viewport(h: H):
    """Repeat Duplicate on Alt+U: pressed in the viewport, the command runs (before, the viewport took every Alt key
    of the keymap away from the menu shortcuts, also those of window commands). The viewport's own Alt keys stay its
    own: Alt+A is the axis mode, not a menu."""
    from sketch_machine import keymap
    _clean()
    try:
        action = next(a for a, aid in h.w._key_bound if aid == "edit.duplicate_repeat")
        hits = []
        action.triggered.connect(lambda *a: hits.append(1))
        keymap.save_preset("Alt test", {"edit.duplicate_repeat": ("Alt+U",)})
        h.v.setFocus()
        h.w.activateWindow()
        h.pump(0.2)
        h.key(Qt.Key_U, Qt.AltModifier)
        h.pump(0.1)
        assert hits, "Alt+U did not reach the window command"
        from sketch_machine import keymap as km
        assert Qt.Key_A in km.qt_keys_with("Alt") and Qt.Key_U not in km.qt_keys_with("Alt")
    finally:
        _clean()
