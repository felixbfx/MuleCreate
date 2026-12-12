"""Header bar (Felix 10.12.): the view switches back as their own buttons as before v0.99.346, the look as one framed
dropdown "Look: Bright ▾" (Felix 11.12.), Load Latest in the Review bar and as a reload symbol in the outliner. Cleanup: a click welds and merges, the arrow opens the
menu, seldom commands under "More"."""
import os

from PySide6.QtWidgets import QToolButton

from tests.harness import H, OUT


def test_header_bar_buttons_and_look_button(h: H):
    top = h.w.findChild(type(h.w.rail), "modes")
    shown = [a for a in top.actions() if a.isVisible()]
    for a in (h.w.xray_action, h.w.wire_action, h.w.color_view_action, h.w.notes_visible_action, h.w.planes_action,
              h.w.layers_action):
        assert a in shown, a.text()
    assert not hasattr(h.w, "display_action") and not hasattr(h.w, "load_latest_action"), "Load Latest: Review bar"
    b = h.w.look_button
    assert [a.text() for a in b.menu().actions()] == ["Hell", "Dunkel", "Himmel"]
    assert b.text() == "Look: Hell", b.text()
    assert b.popupMode() == QToolButton.InstantPopup and b.minimumHeight() >= 30, "a large dropdown button"
    assert "border: 1px solid" in b.styleSheet(), "framed"
    h.w.backdrop_actions["chalk"].trigger()
    assert b.text() == "Look: Dunkel", "the button names the current look"
    h.w.backdrop_actions["paper"].trigger()
    assert b.text() == "Look: Hell"
    h.w.resize(1700, 800)
    h.pump(0.05)
    assert b.isVisible(), "the look button fits on a wide window"
    h.w.grab().save(os.path.join(OUT, "kopfleiste.png"))


def test_cleanup_click_welds_and_merges(h: H):
    h.w.select_action.trigger()  # (the button shows in Edit)
    assert h.w.cleanup_button.isEnabled(), "enabled in Edit"
    ran = []
    old = h.v.run_cleanup
    h.v.run_cleanup = lambda k: ran.append(k)
    try:
        h.w.cleanup_button.click()
    finally:
        h.v.run_cleanup = old
    assert ran == ["all"], ran
    assert h.w.cleanup_button.popupMode() == QToolButton.MenuButtonPopup
    texts = [a.text() for a in h.w.cleanup_menu.actions()]
    more = next(a.menu() for a in h.w.cleanup_menu.actions() if a.menu() is not None)
    assert len([t for t in texts if t]) <= 4, texts  # (global, weld + merge, duplicates, More)
    assert len([a for a in more.actions() if not a.isSeparator()]) == 8


def test_hold_z_sees_through_in_edit(h: H):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    h.w.select_action.trigger()
    h.v.setFocus()
    assert not h.v.xray
    QTest.keyPress(h.v, Qt.Key_Z)
    assert h.v.xray, "Z held: see-through (selects hidden parts too)"
    QTest.keyRelease(h.v, Qt.Key_Z)
    assert not h.v.xray, "released: as before"
    h.w.xray_action.trigger()  # on already: holding and releasing keeps it on
    QTest.keyPress(h.v, Qt.Key_Z)
    QTest.keyRelease(h.v, Qt.Key_Z)
    assert h.v.xray
    h.w.xray_action.trigger()


def test_imports_switch_right_after_show_hide(h: H):
    """Felix 11.12./12.12.: render or proxy form of the imports as its own framed dropdown right after Show/Hide, like
    the look button ("Imports: Render" with its symbol, the menu holds Render and Proxy), greyed out (with the reason in
    its tooltip) when there is nothing to switch; no longer a row in the Show/Hide menu."""
    import tempfile
    from tests.test_proxy import _farm
    from sketch_machine.core import read
    top = h.w.findChild(type(h.w.rail), "modes")
    acts = top.actions()
    after = top.widgetForAction(acts[acts.index(h.w.layers_action) + 1])
    assert after is not None and after.isAncestorOf(h.w.purpose_switch), "the switch comes right after Show/Hide"
    assert "border: 1px solid" in h.w.purpose_switch.styleSheet(), "framed"
    assert [b.text() for b in h.w.purpose_buttons.values()] == ["Render", "Proxy"]
    assert h.w.purpose_switch.menu().actions() == list(h.w.purpose_buttons.values()), "one dropdown, not two buttons"
    assert all(not b.icon().isNull() for b in h.w.purpose_buttons.values()), "each choice has its symbol"
    assert not any(a.text() == "Proxy" for a in h.w.layers_action.menu().actions()), "one place: not in Show/Hide"
    h.new_scene()
    assert not h.w.purpose_buttons["proxy"].isEnabled() and not h.w.purpose_switch.isEnabled(), "nothing to switch"
    assert h.w.purpose_switch.toolTip().startswith("Nichts umzuschalten"), h.w.purpose_switch.toolTip()
    h.v.import_mesh(_farm(tempfile.mkdtemp()))
    h.pump(0.02)
    p, r = h.w.purpose_buttons["proxy"], h.w.purpose_buttons["render"]
    assert p.isEnabled() and r.isChecked() and not p.isChecked(), "after the import: on, the scene shows render"
    assert h.w.purpose_switch.isEnabled() and h.w.purpose_switch.text() == "Importe: Render", h.w.purpose_switch.text()
    p.trigger()
    assert read.purpose_view(h.sc.core) == "proxy" and p.isChecked() and not r.isChecked()
    assert h.w.purpose_switch.text() == "Importe: Proxy", "the button names the scene's form"
    h.w.history(redo=False)
    assert read.purpose_view(h.sc.core) == "render" and r.isChecked(), "Undo: the switch shows the scene's state"
    p.trigger()
    h.w.resize(1700, 800)
    h.pump(0.05)
    assert h.w.purpose_switch.isVisible(), "the switch fits on a wide window"
    shot = h.w.grab()
    shot.copy(0, 0, shot.width(), top.geometry().bottom() + 8).save(os.path.join(OUT, "kopfleiste_importe.png"))
