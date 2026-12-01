"""Preferences (prefs.py, prefs_window.py): one directory, one window; changes apply at once and land in QSettings
under the keys Mule always used."""
from PySide6.QtCore import Qt

from tests import harness
from tests.harness import H


def _real_org(prefs):
    """Point prefs at a test organisation in the real settings store (never the artist's 'SketchMachine')."""
    saved = (prefs.QSettings, prefs.ORG, prefs.APP)
    prefs.QSettings, prefs.ORG, prefs.APP = harness._OrigSettings, "MuleTestOrg", "MuleTestPrefs"
    return saved


def test_prefs_write_and_read_qsettings_of_a_test_organisation(h: H):
    from sketch_machine import prefs
    saved = _real_org(prefs)
    store = harness._OrigSettings("MuleTestOrg", "MuleTestPrefs")
    try:
        store.clear()
        assert prefs.get("backup_minutes") == 10 and prefs.is_default("backup_minutes"), "nothing stored: default"
        got = []
        listen = lambda k, v: got.append((k, v))  # noqa: E731
        prefs.signals.changed.connect(listen)
        prefs.put("backup_minutes", 7)
        assert int(store.value("backup_minutes")) == 7, "written under the old key"
        assert prefs.get("backup_minutes") == 7 and ("backup_minutes", 7) in got, "read back and announced"
        prefs.put("backup_minutes", 100000)
        assert prefs.get("backup_minutes") == 240, "clamped to the range"
        store.setValue("snap_angle", "nonsense")
        assert prefs.get("snap_angle") == 10.0, "nonsense stored: default"
        prefs.put("color_view", False)
        assert prefs.get("color_view") is False
        prefs.reset("backup_minutes")
        assert store.value("backup_minutes") is None and prefs.get("backup_minutes") == 10
        assert store.organizationName() == "MuleTestOrg" and "SketchMachine" not in store.fileName()
    finally:
        store.clear()
        prefs.QSettings, prefs.ORG, prefs.APP = saved
        prefs.signals.changed.disconnect(listen)
        h.w._set_color_view(True, persist=False)


def test_window_has_every_setting_and_applies_at_once(h: H):
    from sketch_machine import backup, prefs
    win = h.w.open_settings(prefs.FILES)
    try:
        assert set(win.rows) == {p.key for p in prefs.PREFS}, "a row for every entry of the directory"
        assert win.pages.count() == 8 and win.stack.currentIndex() == prefs.PAGES.index(prefs.FILES)
        spin = win.rows["backup_minutes"][1]
        spin.setValue(3)
        assert backup.minutes() == 3 and h.w._backup_timer.interval() == 3 * 60 * 1000, "applies at once"
        check = win.rows["color_view"][1]
        check.setChecked(False)
        assert not h.w.color_view_action.isChecked(), "the button at the top follows"
        h.w.color_view_action.trigger()
        assert prefs.get("color_view") and check.isChecked(), "and the window follows the button"
        prefs.reset_page(prefs.FILES)
        assert backup.minutes() == 10 and spin.value() == 10, "page to defaults"
        win.search.setText("backup")
        hidden = [win.pages.item(i).isHidden() for i in range(win.pages.count())]
        assert not hidden[prefs.PAGES.index(prefs.FILES)] and hidden[prefs.PAGES.index(prefs.INTERFACE)], hidden
        win.search.clear()
    finally:
        prefs.put("color_view", True)
        prefs.reset_page(prefs.FILES)
        win.close()


def test_old_settings_dialog_is_gone(h: H):
    import inspect
    from sketch_machine import app
    src = inspect.getsource(app)
    assert "QDialogButtonBox.Ok | QDialogButtonBox.Cancel)\n        lay.addWidget(buttons)\n        self._settings_dialog" not in src
    assert not hasattr(h.w, "_settings_dialog") and not hasattr(h.w, "_review_keep_spin")
    texts = [a.text() for m in h.w.menuBar().actions() for a in m.menu().actions()]
    assert not any("Sprache" in t or "Startanimation" in t for t in texts), "settings live in the preferences now"


def test_the_six_switches_are_saved(h: H):
    """Pen in world units, extrude creates surfaces, upright free plane, magnet also on the backdrop, X-ray and
    wireframe opacity: changed in the bars/menus, they land in QSettings and a new workspace starts with them."""
    from sketch_machine import prefs
    from sketch_machine.workspace import Workspace
    keys = ("pen_world_mode", "extrude_surface", "free_upright", "snap_backdrop", "xray_opacity", "wire_opacity")
    try:
        h.w.snap_all_action.setChecked(True)
        h.w.opacity_slider.setValue(35)
        h.w.wire_slider.setValue(70)
        prefs.put("pen_world_mode", False)
        prefs.put("extrude_surface", False)
        prefs.put("free_upright", True)
        assert prefs.get("snap_backdrop") and abs(prefs.get("xray_opacity") - 0.35) < 1e-9
        assert abs(prefs.get("wire_opacity") - 0.7) < 1e-9
        assert h.v.pen_world_mode is False and h.v.ws.extrude_surface is False and h.v.ws.free_upright is True
        assert abs(h.v.ws.xray_opacity - 0.35) < 1e-9, "applied at once"
        ws = Workspace()
        assert (ws.pen_world_mode, ws.extrude_surface, ws.free_upright) == (False, False, True), "a new start keeps them"
        assert abs(ws.xray_opacity - 0.35) < 1e-9 and abs(ws.wire_opacity - 0.7) < 1e-9
        for k in keys:
            assert prefs.settings().value(k) is not None, k
    finally:
        for k in keys:
            prefs.reset(k)
    assert h.v.pen_world_mode is True and not h.w.snap_all_action.isChecked() and h.w.opacity_slider.value() == 60


def test_mouse_wheel_zooms_by_default(h: H):
    """Felix 30.11.: the mouse wheel zooms; moving the plane with the wheel is an option (Shift + wheel the other
    function), [ and ] keep moving it."""
    import numpy as np
    from sketch_machine import prefs
    h.new_scene()
    h.draw_mode()
    assert prefs.get("wheel_mode") == "zoom"
    plane = lambda: h.v._draw_plane().origin.copy()  # noqa: E731
    d0, p0 = h.v.cam.dist, plane()
    h.wheel(1)
    assert h.v.cam.dist < d0 and np.allclose(plane(), p0), "a notch forward zooms in, the plane stays"
    d1 = h.v.cam.dist
    h.wheel(1, Qt.ShiftModifier)
    assert h.v.cam.dist == d1 and not np.allclose(plane(), p0), "Shift + wheel: the other function (plane)"
    prefs.put("zoom_invert", True)
    prefs.put("wheel_mode", "plane")
    try:
        p1, d2 = plane(), h.v.cam.dist
        h.wheel(1)
        assert not np.allclose(plane(), p1) and h.v.cam.dist == d2, "option: the wheel moves the plane"
        h.wheel(1, Qt.ShiftModifier)
        assert h.v.cam.dist > d2, "… and Shift + wheel zooms, inverted"
    finally:
        prefs.reset("zoom_invert")
        prefs.reset("wheel_mode")
    h.v.undo()
    h.v.undo()


def test_key_tips_can_be_switched_off(h: H):
    from sketch_machine import prefs
    prefs.put("key_tips", False)
    try:
        assert h.w.transform_actions["translate"].toolTip() == "Verschieben", h.w.transform_actions["translate"].toolTip()
    finally:
        prefs.reset("key_tips")
    assert h.w.transform_actions["translate"].toolTip() == "Verschieben (T)"
