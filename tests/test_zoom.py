"""Zooming (Alt + right mouse button): continuous, also far out (large planes) – never a jump."""
import math

import numpy as np
from PySide6.QtTest import QTest

from sketch_machine import prefs
from tests import core_build as ka
from tests.harness import H, QPoint, QPointF, Qt
from sketch_machine.camera import Camera


def test_zooming_from_large_distance_does_not_jump(h: H):
    cam = Camera()
    cam.dist = 1400.0  # e.g. after framing a 1 km plane
    cam.dolly(0.05)
    assert math.isclose(cam.dist, 1400.0 * math.exp(-0.05)), f"jump to {cam.dist:.0f} m"
    cam.dolly(-0.05)
    assert math.isclose(cam.dist, 1400.0)


def test_zooming_out_to_several_kilometres_and_limits(h: H):
    cam = Camera()
    cam.dist = 10.0
    for _ in range(400):
        cam.dolly(-0.05)
    assert cam.dist == Camera.MAX_DIST, cam.dist
    for _ in range(800):
        cam.dolly(0.05)
    assert cam.dist == Camera.MIN_DIST, cam.dist


def test_clip_plane_grows_with_distance(h: H):
    """Close as always (5 cm), growing along far out: front/back ratio stays, kilometre-scale terrain does not flicker."""
    import numpy as np
    from sketch_machine.vp.common import NEAR
    h.new_scene()
    h.camera([0.0, 0.0, 0.0], 10.0, [0.3, 0.8, 0.5])
    assert h.v._near() == NEAR, "normal distance: unchanged"
    h.camera([0.0, 0.0, 0.0], 5000.0, [0.3, 0.8, 0.5])
    assert math.isclose(h.v._near(), 5.0) and h.v._far() / h.v._near() <= 1e5 + 1
    eye = h.v.cam.eye
    pts = np.array([eye - h.v.cam.back * 2.0, eye - h.v.cam.back * 50.0])  # 2 m in front of the camera: clipped
    _s, ok = h.v.project(pts)
    assert list(ok) == [False, True]


def test_maximum_stroke_width_adjustable(h: H):
    """Pen in world units grows up to the set limit (default 50 m, up to 5 km); a smaller limit takes the pen along."""
    from sketch_machine.workspace import PEN_MAX_WORLD
    v = h.v
    old = (v.pen_world_mode, v.pen_world, v.pen_max_world)
    try:
        v.pen_world_mode = True
        v.pen_world = 5.0
        v._scale_pen(10.0)
        assert math.isclose(v.pen_world, 50.0), "beyond the old 10 m limit"
        for _ in range(20):
            v._scale_pen(10.0)
        assert v.pen_world == PEN_MAX_WORLD == 50.0, "default 50 m"
        v.set_pen_max_world(5000.0)
        for _ in range(20):
            v._scale_pen(10.0)
        assert v.pen_world == 5000.0, "up to 5 km by hand"
        v.set_pen_max_world(2.0)
        assert v.pen_world == 2.0 and v.pen_max_world == 2.0
        v._scale_pen(3.0)
        assert v.pen_world == 2.0
        v.set_pen_max_world(1e9)
        assert v.pen_max_world == 5000.0, "at most 5 km"
    finally:
        v.pen_world_mode, v.pen_world, v.pen_max_world = old


def _far_line(h):
    """A line 20 m behind the orbit centre, away from the middle of the image -> its point under the cursor."""
    h.new_scene()
    oid = ka.object(h)
    ka.line(h, oid, np.array([[3.0, -20.0, 1.0], [5.0, -20.0, 1.0]]), node=(0, 1))
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    h.edit_mode("point")
    return np.array([4.0, -20.0, 1.0])


def _zoom_in(h, p, steps=80):
    at = h.scr(p)
    for _ in range(steps):
        h.wheel(1, pos=at)
    return at


def test_wheel_reaches_what_lies_under_the_cursor(h: H):
    for ortho in (True, False):
        p = _far_line(h)
        h.v.cam.ortho = ortho
        rot = h.v.cam.rot.copy()
        p = h.v._line_hit(h.scr(p)).point  # (exactly at the pixel)
        at = _zoom_in(h, p, 30)
        now = h.scrf(p)
        assert abs(now.x() - at.x()) < 3 and abs(now.y() - at.y()) < 3, "stays under the cursor"
        _zoom_in(h, p, 60)
        assert h.v.cam.dist < 0.5 and np.allclose(rot, h.v.cam.rot)
        assert np.linalg.norm(h.v.cam.eye - p) < 1.0, "arrived, however far away it was"
        for _ in range(60):
            h.wheel(-1, pos=at)
        now = h.scrf(p)
        assert abs(now.x() - at.x()) < 3 and abs(now.y() - at.y()) < 3, "and out again"


def test_alt_drag_zooms_towards_the_pressed_point(h: H):
    p = _far_line(h)
    a = h.scr(p)
    p = h.v._line_hit(a).point
    QTest.mousePress(h.v, Qt.RightButton, Qt.AltModifier, a)
    before = np.linalg.norm(h.v.cam.eye - p)
    for k in range(1, 11):
        h.move(QPointF(a) + QPointF(20 * k, 0), buttons=Qt.RightButton, mods=Qt.AltModifier)
    QTest.mouseRelease(h.v, Qt.RightButton, Qt.AltModifier, a + QPoint(200, 0))
    now = h.scrf(p)
    assert np.linalg.norm(h.v.cam.eye - p) < 0.5 * before
    assert abs(now.x() - a.x()) < 3 and abs(now.y() - a.y()) < 3


def test_zoom_over_empty_space_keeps_the_depth_and_the_old_way_stays_available(h: H):
    _far_line(h)
    cam = h.v.cam
    at = QPoint(200, 150)
    h.wheel(1, pos=at)
    assert 0 < cam.dist < 8 and abs((cam.target @ cam.back)) < 1e-6, "same depth as before"
    old = prefs.get("zoom_to_cursor")
    try:
        prefs.put("zoom_to_cursor", False)
        h.camera([0, 0, 0], 8, [0, 1, 0.01])
        h.wheel(1, pos=at)
        assert np.abs(cam.target).max() < 1e-9 and cam.dist < 8
    finally:
        prefs.put("zoom_to_cursor", old)


def _flown(h):
    target, dist, _rot = h.v._flight[1]
    h.v._stop_flight()
    return target, dist


def test_space_g_frames_the_selected_points_and_edges(h: H):
    h.new_scene()
    oid = ka.object(h)
    lids = [ka.line(h, oid, np.array([[x, 0, -1], [x, 0, 1]], float), node=(0, 1)) for x in (-10, 8, 10)]
    ka.done(h)
    h.camera([0, 0, 0], 30, [0, 1, 0.01])
    h.edit_mode("point")
    h.v.selection = []
    h.v.point_selection = [("pt", oid, lids[1], 1), ("pt", oid, lids[2], 1)]
    h.v._changed()
    h.v.focus_selection()
    target, dist = _flown(h)
    assert np.allclose(target, [9, 0, 1]) and 1 < dist < 6, (target, dist)
    h.v.point_selection = [("pt", oid, lids[0], 0)]
    h.v._changed()
    h.v.focus_selection()
    target, dist = _flown(h)
    assert np.allclose(target, [-10, 0, -1]) and 0.5 < dist < 4, "a single point: not glued to it"
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, lids[0])]
    h.v._changed()
    h.v.focus_selection()
    assert np.allclose(_flown(h)[0], [-10, 0, 0])


def test_zoom_just_beside_a_far_point_arrives(h: H):
    """The cursor rarely stays exactly on a point: beside it the selection gives the depth, without one a near line."""
    end = np.array([5.0, -20.0, 1.0])
    h.v.cam.ortho = False
    for selected in (True, False):
        for off in (QPoint(0, 0), QPoint(12, 0), QPoint(30, 10)):
            _far_line(h)
            if selected:
                h.click(h.scr(end))
                assert len(h.v.point_selection) == 1
            at = h.scr(end) + off
            for _ in range(80):
                h.wheel(1, pos=at)
            assert abs((h.v.cam.eye - end) @ h.v.cam.back) < 1.0, (selected, off, h.v.cam.eye)


def test_zoom_reaches_the_selected_point_behind_a_surface(h: H):
    h.new_scene()
    oid = ka.object(h)
    c = [[-3, -5, -3], [3, -5, -3], [3, -5, 3], [-3, -5, 3]]
    ka.fill_surface(h, oid, [ka.line(h, oid, np.array([a, b], float)) for a, b in zip(c, c[1:] + c[:1])])
    lid = ka.line(h, oid, np.array([[0.5, -30, 0.5], [2, -30, 0.5]], float), node=(0, 1))
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    h.v.cam.ortho = False
    h.edit_mode("point")
    p = np.array([0.5, -30, 0.5])
    at = h.scr(p)
    h.click(at)
    assert h.v.point_selection and h.v.point_selection[0][2] == lid
    for _ in range(80):
        h.wheel(1, pos=at)
    assert np.linalg.norm(h.v.cam.eye - p) < 1.0


def test_lens_keeps_the_framing_and_is_remembered(h: H):
    """View → Camera → Lens: another focal length, the subject at the pivot stays the same size; Cancel in Custom
    restores lens and distance; the lens is that of new viewports; not inside a shot camera."""
    from PySide6.QtCore import QTimer
    from sketch_machine import menus
    h.new_scene()
    v = h.v
    v.cam.ortho = False
    edge = v.cam.target + v.cam.right * 1.0  # beside the pivot, at its depth
    before = v.project(np.array([edge]))[0][0]
    dist = v.cam.dist
    lens = next(a for a in h.w.menuBar().findChildren(type(h.w.menuBar().actions()[0].menu()))
                if a.title().replace("&", "") in ("Lens", "Objektiv"))
    lens.aboutToShow.emit()
    a100 = next(a for a in lens.actions() if a.text() == "100 mm")
    a100.trigger()
    assert abs(v.lens_mm() - 100) < 1e-6 and abs(prefs.get("focal_mm") - 100) < 1e-6
    after = v.project(np.array([edge]))[0][0]
    assert np.allclose(before, after, atol=0.5), (before, after)
    assert v.cam.dist > dist * 2, "the camera moved back (longer lens)"
    lens.aboutToShow.emit()
    assert a100.isChecked()
    # Custom: live while sliding, Cancel restores
    d100 = v.cam.dist
    QTimer.singleShot(0, lambda: (v._lens_dialog.lens_box.setValue(35), v._lens_dialog.reject()))
    menus.lens_dialog(v)
    assert abs(v.lens_mm() - 100) < 1e-6 and math.isclose(v.cam.dist, d100)
    QTimer.singleShot(0, lambda: (v._lens_dialog.lens_box.setValue(85), v._lens_dialog.accept()))
    assert abs(menus.lens_dialog(v) - 85) < 1e-6
    assert np.allclose(before, v.project(np.array([edge]))[0][0], atol=0.5)
    lens.aboutToShow.emit()
    assert not a100.isChecked() and "85" in lens.actions()[-1].text()
    # inside a shot camera: no change
    v._look = "cam"
    assert v.set_lens(50) is None and abs(v.lens_mm() - 85) < 1e-6
    v._look = None
    prefs.put("focal_mm", prefs.BY_KEY["focal_mm"].default)
