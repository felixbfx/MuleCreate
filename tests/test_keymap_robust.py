"""Keymap presets written by hand (review G5, K1): a broken preset never stops Mule from starting – the file is passed
over with a sentence, Mule Default applies –, and a file whose name differs from the name inside it is listed under
its file name and reported, not silently replaced by Mule Default."""
import json
import os

LEVEL = "core"

BROKEN = {
    "no_json": "{not json",
    "empty": "",
    "list": "[]",
    "format_null": json.dumps({"format": None, "name": "format_null", "bindings": {}}),
    "format_list": json.dumps({"format": [1], "name": "format_list", "bindings": {}}),
    "format_newer": json.dumps({"format": 99, "name": "format_newer", "bindings": {}}),
    "value_number": json.dumps({"format": 1, "name": "value_number", "bindings": {"edit.scale": 5}}),
    "value_list_number": json.dumps({"format": 1, "name": "value_list_number", "bindings": {"edit.scale": [5]}}),
    "value_dict": json.dumps({"format": 1, "name": "value_dict", "bindings": {"edit.scale": {"a": 1}}}),
    "name_number": json.dumps({"format": 1, "name": 7, "bindings": {}}),
}


def _folder():
    from sketch_machine import keymap
    d = keymap.presets_dir()
    for f in os.listdir(d):
        os.remove(os.path.join(d, f))
    return d


def _write(d, stem, text):
    with open(os.path.join(d, stem + ".json"), "w", encoding="utf-8") as f:
        f.write(text)


def test_broken_presets_are_passed_over_with_a_sentence(h=None):
    from sketch_machine import keymap, prefs
    d = _folder()
    try:
        for stem, text in BROKEN.items():
            _write(d, stem, text)
            try:
                keymap._read(os.path.join(d, stem + ".json"))
            except ValueError as exc:
                assert str(exc), stem
            else:
                raise AssertionError(f"{stem}: read as a preset")
        _write(d, "good", json.dumps({"format": 1, "name": "good", "bindings": {"edit.scale": "W"}}))
        assert keymap.preset_names() == [keymap.DEFAULT_PRESET, "good"], keymap.preset_names()
        report = keymap.preset_report()
        for stem in BROKEN:
            assert any(stem + ".json" in line for line in report), (stem, report)
        for stem in ("value_number", "format_null"):  # the active preset of last time is broken: Mule still starts
            prefs.settings().setValue("keymap_preset", stem)
            assert keymap.load_at_start() == keymap.DEFAULT_PRESET
            assert stem in (keymap.last_problem() or ""), keymap.last_problem()
            assert keymap.key("edit.scale") == "E"
        assert keymap.use_preset("good") == "good" and keymap.last_problem() is None
        assert keymap.key("edit.scale") == "W"
    finally:
        keymap.use_preset(keymap.DEFAULT_PRESET)
        _folder()


def test_window_command_clashes_with_a_conditional_viewport_action(h=None):
    """A conditional action (F2 renames a note under the mouse) may share its key with an unconditional one only
    among the viewport's own keys: a window command's menu shortcut comes first everywhere, so F2 on a window command
    would silence the rename – that is a clash, asked about like any other (review G5)."""
    from sketch_machine import keymap
    assert "notes.rename" in keymap.conflicts_of("help.manual", "F2")
    assert "help.manual" in keymap.conflicts_of("notes.rename", "F1")
    assert ("help.manual", "notes.rename", "F2") in keymap.conflicts(bound={"help.manual": ("F2",)})
    assert not keymap.conflicts_of("notes.rotate", "R"), "among viewport keys, sharing stays allowed"


def test_name_in_the_file_differs_from_the_file_name(h=None):
    from sketch_machine import keymap
    d = _folder()
    try:
        _write(d, "datei", json.dumps({"format": 1, "name": "Other name", "bindings": {"edit.scale": "W"}}))
        names = keymap.preset_names()
        assert names == [keymap.DEFAULT_PRESET, "datei"], names
        assert any("datei.json" in line and "Other name" in line for line in keymap.preset_report())
        assert keymap.use_preset(names[1]) == "datei" and keymap.key("edit.scale") == "W"
    finally:
        keymap.use_preset(keymap.DEFAULT_PRESET)
        _folder()
