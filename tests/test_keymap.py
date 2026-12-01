"""Keymap in use: presets (save, load, export, import, back to Mule Default), a rebound key acts in the viewport and
the old one no longer does, and tooltips, status line, menus and the manual show the new key."""
import json
import os

from PySide6.QtCore import Qt

from tests.harness import H


def _fresh(h):
    from sketch_machine import keymap
    os.makedirs(keymap.presets_dir(), exist_ok=True)
    for f in os.listdir(keymap.presets_dir()):
        os.remove(os.path.join(keymap.presets_dir(), f))
    keymap.use_preset(keymap.DEFAULT_PRESET)
    return keymap


def test_presets_save_load_export_import_and_reset(h: H):
    keymap = _fresh(h)
    assert "keymaps" in keymap.presets_dir() and "sketch_tests_" in keymap.presets_dir(), "tests: own folder"
    assert keymap.preset_names() == [keymap.DEFAULT_PRESET]
    try:
        keymap.set_keys("surface.extrude", ["E"])
        raise AssertionError("Mule Default must be read-only")
    except ValueError:
        pass
    keymap.save_preset("Felix Tablet", {})
    keymap.set_keys("surface.extrude", ["W"])
    keymap.set_keys("value.smooth", [])
    data = json.load(open(keymap.preset_path("Felix Tablet"), encoding="utf-8"))
    assert data == {"format": 1, "name": "Felix Tablet", "bindings": {"surface.extrude": "W", "value.smooth": []}}, \
        "only the deviations"
    keymap.use_preset(keymap.DEFAULT_PRESET)
    assert keymap.key("surface.extrude") == "X" and keymap.label("value.smooth") == "J", "Mule Default is back"
    keymap.use_preset("Felix Tablet")
    assert keymap.key("surface.extrude") == "W" and keymap.key("value.smooth") == ""
    assert keymap.key("comp.point") == "1", "everything else: Mule Default"
    out = os.path.join(keymap.presets_dir(), "..", "export_test.json")
    keymap.export_preset("Felix Tablet", out)
    data = json.load(open(out, encoding="utf-8"))
    data["bindings"]["no.such.action"] = "Q"
    data["bindings"]["comp.edge"] = "W"  # clashes with the extrusion in edit
    data["name"] = "Shared"
    json.dump(data, open(out, "w", encoding="utf-8"))
    name, unknown, clashes = keymap.import_preset(out)
    assert name == "Shared" and unknown == ["no.such.action"]
    assert ("comp.edge", "surface.extrude", "W") in clashes, clashes
    try:
        keymap.import_preset(out)
        raise AssertionError("an import never overwrites without asking")
    except FileExistsError:
        pass
    keymap.rename_preset("Shared", "Shared 2")
    assert "Shared 2" in keymap.preset_names() and "Shared" not in keymap.preset_names()
    keymap.delete_preset("Shared 2")
    keymap.use_preset("Felix Tablet")
    from sketch_machine import prefs
    assert prefs.settings().value("keymap_preset") == "Felix Tablet", "the active preset is remembered"
    assert keymap.load_at_start() == "Felix Tablet"
    keymap.use_preset(keymap.DEFAULT_PRESET)
    os.remove(out)


def test_page_rebinds_with_conflict_answers(h: H):
    keymap = _fresh(h)
    from sketch_machine import prefs
    win = h.w.open_settings(prefs.KEYMAP)
    page = win.keymap_page
    page.ask_name = lambda: ("Eigene", True)
    try:
        page.ask_conflict = lambda aid, key, clashes: "cancel"
        assert not page.assign("surface.extrude", "F"), "cancelled"
        assert keymap.is_default_active(), "nothing changed, Mule Default untouched"
        page.ask_conflict = lambda aid, key, clashes: "swap"
        assert page.assign("surface.extrude", "F")
        assert keymap.active_preset() == "Eigene", "first change: an own preset"
        assert keymap.key("surface.extrude") == "F" and keymap.key("surface.fill") == "X", "swapped"
        page.ask_conflict = lambda aid, key, clashes: "remove"
        assert page.assign("comp.point", "F")
        assert keymap.key("comp.point") == "F" and keymap.key("surface.extrude") == "", "removed there"
        item = page.items["comp.point"]
        assert item.text(2) == "↺", "changed rows are marked"
        assert not page.assign("file.save", "S"), "app context: a single letter is refused"
        page.filter_key("F")
        shown = [aid for aid, it in page.items.items() if not it.isHidden()]
        assert "comp.point" in shown and "draw.colorize" in shown and "comp.edge" not in shown, shown
        page.filter_names("")
        page._use(keymap.DEFAULT_PRESET)
        assert keymap.key("surface.extrude") == "X" and keymap.key("comp.point") == "1"
        assert keymap.conflicts() == []
    finally:
        page.ask_conflict = page._ask_conflict
        keymap.use_preset(keymap.DEFAULT_PRESET)
        win.close()


def test_rebound_key_acts_and_old_key_no_longer(h: H):
    keymap = _fresh(h)
    keymap.save_preset("Test", {"comp.point": ("W",), "draw.free": ("G",)})
    try:
        h.edit_mode("edge")
        h.key(Qt.Key_W)
        assert h.v.ws.component == "point", "W now picks points"
        h.v.set_component("edge")
        h.key(Qt.Key_1)
        assert h.v.ws.component == "edge", "1 does nothing any more"
        h.draw_mode()
        h.key(Qt.Key_Q)
        assert not h.v.free_draw, "Q no longer switches free mode"
        h.key(Qt.Key_G)
        assert h.v.free_draw, "G does"
        h.key(Qt.Key_G)
    finally:
        keymap.use_preset(keymap.DEFAULT_PRESET)


def _row(html, text):
    import re
    return next(r for r in re.findall(r"<tr>.*?</tr>", html, re.S) if text in r)


def test_tooltip_status_menu_and_manual_show_the_new_key(h: H):
    """After rebinding no place shows the old key: tooltips, menu hints, status line, the manual (its tab Keys and the
    rows of the other tabs)."""
    keymap = _fresh(h)
    from sketch_machine import manual
    keymap.save_preset("Test", {"edit.translate": ("W",), "surface.extrude": ("Ctrl+Alt+X",),
                                "view.focus": ("Space+K",)})
    try:
        tip = h.w.transform_actions["translate"].toolTip()
        assert "(W)" in tip and "(T)" not in tip, tip
        hints = {aid: a.text() for a, t, aid in h.w._key_hints if aid in ("surface.extrude", "view.focus")}
        assert hints["surface.extrude"].endswith("\tStrg+Alt+X") and hints["view.focus"].endswith("\tSpace+K"), hints
        h.edit_mode("edge")
        h.v.ws.notice = None  # (a notice of an earlier test would win for a few seconds)
        h.v.emit_status()
        status = h.w.statusBar().currentMessage()
        assert "Strg+Alt+X: extrudieren" in status, status
        assert "· X: extrudieren" not in status, status
        tabs = dict(manual.tabs())
        keys = tabs[manual.KEYS_TAB]
        assert "&nbsp;Strg&nbsp;" in _row(keys, keymap.name("surface.extrude")) and \
            "&nbsp;X&nbsp;" in _row(keys, keymap.name("surface.extrude")), "manual Keys: the bound key"
        move = _row(tabs["Edit"], "Verschieben · Drehen · Skalieren")
        assert "&nbsp;W&nbsp;" in move and "&nbsp;T&nbsp;" not in move, move
        win = manual.ManualWindow()
        assert "&nbsp;W&nbsp;" in win.tabs.widget(2).toHtml().replace("\xa0", "&nbsp;") or \
            "W" in win.tabs.widget(2).toPlainText()
        keymap.use_preset(keymap.DEFAULT_PRESET)
        assert "(T)" in h.w.transform_actions["translate"].toolTip(), "back with Mule Default"
        assert "&nbsp;T&nbsp;" in _row(dict(manual.tabs())["Edit"], "Verschieben · Drehen · Skalieren")
        win.close()
    finally:
        keymap.use_preset(keymap.DEFAULT_PRESET)
