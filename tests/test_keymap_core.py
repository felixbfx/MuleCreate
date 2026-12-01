"""Keymap directory (keymap.py): Mule Default has no clashes, every action has its handler and every handler its
action, and no letter key is wired up outside the directory any more."""
import pathlib
import re

LEVEL = "core"
ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_mule_default_has_no_conflicts_in_any_context(h=None):
    from sketch_machine import keymap
    assert keymap.conflicts(bound={}) == [], keymap.conflicts(bound={})
    # same key, places that do not overlap: allowed
    assert keymap.key("draw.plane_side") == keymap.key("surface.extrude") == "X"
    assert not keymap.conflicts_of("draw.plane_side", "X")
    # same key where both act: a clash
    assert keymap.conflicts_of("surface.extrude", "F") == ["surface.fill"]
    assert "edit.copy" in keymap.conflicts_of("file.save", "Ctrl+C"), "app context acts in every mode"
    assert not keymap.conflicts_of("board.copy", "Ctrl+C"), "the board takes its keys first"
    # conditional: R over a shot note shares its key with the Shots gizmo
    assert not keymap.conflicts_of("notes.rotate", "R")


def test_app_context_only_with_ctrl_old_or_f_keys(h=None):
    from sketch_machine import keymap
    assert not keymap.allowed("file.save", "S") and keymap.allowed("file.save", "Ctrl+Shift+S")
    assert keymap.allowed("help.manual", "F2") and keymap.allowed("edit.copy", "Alt+C")
    assert not keymap.allowed("board.fit", "Space+F") and keymap.allowed("view.home", "Space+H")
    for a in keymap.ACTIONS:
        if not a.fixed:
            assert all(keymap.allowed(a.id, k) for k in a.keys), a.id


def test_every_action_has_a_handler_and_every_handler_an_action(h=None):
    from sketch_machine import keymap
    from sketch_machine.vp import key_actions
    viewport = set(key_actions.HANDLERS) | set(key_actions.SPACE)
    menus = (ROOT / "sketch_machine" / "menus.py").read_text(encoding="utf-8")
    board = (ROOT / "sketch_machine" / "note_board.py").read_text(encoding="utf-8")
    outliner = (ROOT / "sketch_machine" / "outliner.py").read_text(encoding="utf-8")
    missing = []
    for a in keymap.ACTIONS:
        if a.fixed:
            continue
        where = {"app": menus, "board": board, "outliner": outliner}.get(a.ctx)
        if where is not None:
            if f'"{a.id}"' not in where:
                missing.append(a.id)
        elif a.id not in viewport:
            missing.append(a.id)
    assert not missing, f"actions without a handler: {missing}"
    assert not viewport - set(keymap.BY_ID), f"handlers without an action: {viewport - set(keymap.BY_ID)}"
    assert set(key_actions.RELEASE) == {a.id for a in keymap.ACTIONS if a.kind == "hold"}


def test_no_wired_letter_keys_outside_the_keymap(h=None):
    """Viewport, vp/, note tool, note board, outliner: a letter key appears only where a running tool reads it (axes
    X/Y/Z/N while extruding, F while rounding) - every other key comes from the keymap."""
    allowed = {("viewport.py", "Key_X"), ("viewport.py", "Key_Y"), ("viewport.py", "Key_Z"), ("viewport.py", "Key_N"),
               ("viewport.py", "Key_F"), ("outliner.py", "Key_A"), ("outliner.py", "Key_Z")}
    found = []
    files = [ROOT / "sketch_machine" / n for n in ("viewport.py", "note_tool.py", "note_board.py", "outliner.py")]
    files += sorted((ROOT / "sketch_machine" / "vp").glob("*.py"))
    for path in files:
        for m in re.finditer(r"Qt\.(Key_[A-Z])\b", path.read_text(encoding="utf-8")):
            if (path.name, m.group(1)) not in allowed:
                found.append(f"{path.name}: {m.group(1)}")
    assert not found, found


def test_labels_follow_the_language(h=None):
    from sketch_machine import i18n, keymap
    old = i18n.LANG
    try:
        i18n.LANG = "de"
        assert keymap.label("edit.delete_points") == "Strg+Entf" and keymap.label("shots.prev_frame") == "←"
        i18n.LANG = "en"
        assert keymap.label("edit.delete_points") == "Ctrl+Del"
        assert keymap.fmt("Extrude ({key:surface.extrude})") == "Extrude (X)"
    finally:
        i18n.LANG = old
