"""Edit without detours (issue 7, round 2): drag points directly, click through the gizmo, Esc never changes the mode,
Space+5 looks straight at the selection and Space+N puts the plane there."""
import numpy as np

from PySide6.QtTest import QTest

from sketch_machine.core import read
from sketch_machine.core.tool import node_inserted
from tests import core_build as ka
from tests.harness import H, QPoint, QPointF, Qt

A, B, C = [-2, 0, -1], [0, 0, 1], [2, 0, -1]


def _scene(h, tool=None):
    """Two separate lines A-B and C-(2,0,1) seen from above, point mode -> (object, [line])."""
    h.new_scene()
    oid = ka.object(h)
    lids = [ka.line(h, oid, np.array(p, float), node=(0, 1)) for p in ((A, B), (C, [2, 0, 1]))]
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    h.v.cam.ortho = False
    h.edit_mode("point")
    h.v.gizmo.tool = tool
    return oid, lids


def _end(h, oid, lid, k):
    o = h.sc.core.objects[oid]
    return read.points(o, o.geo.line(lid))[k]


def _drag(h, a, b, mods=Qt.NoModifier):
    a, b = h.scrf(a), h.scrf(b)
    h.stroke([a, (a + b) / 2, b], mods=mods)


def _free(h):
    return h.v._mode is None and not h.v.gizmo.dragging


def test_drag_a_point_directly(h: H):
    for tool in (None, "translate", "rotate", "scale"):
        oid, (a, b) = _scene(h, tool)
        _drag(h, A, [-1, 0, -2])
        assert np.abs(_end(h, oid, a, 0) - [-1, 0, -2]).max() < 0.03, (tool, _end(h, oid, a, 0))
        assert [r[2] for r in h.v.point_selection] == [a] and h.v.gizmo.tool == tool and _free(h)
        h.sc.core.undo()
        h.v._changed()
        assert np.allclose(_end(h, oid, a, 0), A), "one undo step for the movement"


def test_dragging_a_selected_point_takes_the_selection_along(h: H):
    oid, (a, b) = _scene(h)
    h.click(h.scr(A))
    h.click(h.scr(C), Qt.ShiftModifier)
    _drag(h, A, [-2, 0, -2])
    assert np.abs(_end(h, oid, a, 0) - [-2, 0, -2]).max() < 0.03 and np.abs(_end(h, oid, b, 0) - [2, 0, -2]).max() < 0.03
    assert len(h.v.point_selection) == 2
    _drag(h, B, [0, 0, 2])  # not selected: only this one
    assert [r[2] for r in h.v.point_selection] == [a] and np.abs(_end(h, oid, b, 0) - [2, 0, -2]).max() < 0.03


def test_the_grabbed_point_stays_under_the_cursor(h: H):
    """Points at different depths: the one that is grabbed follows the cursor, not the middle of the selection."""
    h.new_scene()
    oid = ka.object(h)
    lid = ka.line(h, oid, np.array([[-1, 3, 0], [1, -12, 0]], float), node=(0, 1))
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    h.edit_mode("point")
    h.v.point_selection = [("pt", oid, lid, 0), ("pt", oid, lid, 1)]
    h.v._changed()
    at = h.scrf([-1, 3, 0])
    to = at + QPointF(80, 60)
    h.stroke([at, to])
    now = h.scrf(_end(h, oid, lid, 0))
    assert abs(now.x() - to.x()) < 2 and abs(now.y() - to.y()) < 2


def test_shift_and_empty_space_stay_the_rectangle(h: H):
    oid, (a, b) = _scene(h)
    _drag(h, A, [0.5, 0, 1.5], Qt.ShiftModifier)
    assert np.allclose(_end(h, oid, a, 0), A) and ("pt", oid, a, 1) in h.v.point_selection, "Shift: rectangle from a point"
    _drag(h, [1, 0, -2], [3, 0, 2])
    assert {r[2] for r in h.v.point_selection} == {b} and len(h.v.point_selection) == 2


def test_escape_takes_the_dragged_point_back(h: H):
    oid, (a, b) = _scene(h)
    p, q = h.scr(A), h.scr([-1, 0, -2])
    QTest.mousePress(h.v, Qt.LeftButton, Qt.NoModifier, p)
    h.move((QPointF(p) + QPointF(q)) / 2, Qt.LeftButton)
    h.move(q, Qt.LeftButton)
    assert not np.allclose(_end(h, oid, a, 0), A)
    h.key(Qt.Key_Escape)
    assert np.allclose(_end(h, oid, a, 0), A) and h.v.select_mode
    QTest.mouseRelease(h.v, Qt.LeftButton, Qt.NoModifier, q)
    assert _free(h) and h.v.select_mode


def test_a_jittery_click_on_the_gizmo_moves_nothing(h: H):
    oid, (a, b) = _scene(h, "translate")
    h.click(h.scr(A))
    before = h.sc.core.objects[oid]
    p = h.scr(A)
    QTest.mousePress(h.v, Qt.LeftButton, Qt.NoModifier, p)
    h.move(p + QPoint(1, 1), Qt.LeftButton)
    QTest.mouseRelease(h.v, Qt.LeftButton, Qt.NoModifier, p + QPoint(1, 1))
    assert h.sc.core.objects[oid] is before and [r[2] for r in h.v.point_selection] == [a]


def _handle_point(h, i):
    """A pixel in the middle of the arm of axis i."""
    t = h.v.transform_target
    g = h.v.gizmo
    return h.scr(t.pivot() + g.axes(t)[:, i] * g._length(t.pivot()) * 0.75)


def test_click_through_the_gizmo_selects_what_lies_beneath(h: H):
    oid, (a, b) = _scene(h, "translate")
    h.click(h.scr(A))
    at = _handle_point(h, 0)
    assert h.v.gizmo.hit(QPointF(at), h.v.gizmo_target) == ("axis", 0)
    h.click(at)  # nothing beneath: the selection stays
    assert [r[2] for r in h.v.point_selection] == [a]
    u, d = h.v.ray(QPointF(at))
    here = u + d * (-u[1] / d[1])
    lid = ka.line(h, oid, np.array([here, here + [0, 0, 3]]), node=(0, 1))  # a point exactly beneath the arm
    ka.done(h)
    h.click(h.scr(A))
    h.click(at)
    assert [r[2] for r in h.v.point_selection] == [lid], h.v.point_selection
    # a drag on the same arm still moves along the axis
    h.click(h.scr(A))
    h.stroke([QPointF(at), QPointF(at) + QPointF(60, 25)])
    p = _end(h, oid, a, 0)
    assert p[0] > A[0] + 0.3 and np.abs(p[1:] - A[1:]).max() < 1e-6 and np.allclose(_end(h, oid, lid, 0), here)


def test_escape_in_edit_never_leaves_it(h: H):
    oid, (a, b) = _scene(h, "translate")
    h.click(h.scr(A))
    h.v.set_axis_mode(True)
    h.key(Qt.Key_Escape)
    assert not h.v.ws.axis_mode and h.v.point_selection, "first the axis mode"
    h.key(Qt.Key_Escape)
    assert h.v.select_mode and not h.v.point_selection, "then the selection"
    h.key(Qt.Key_Escape)
    assert h.v.select_mode, "then nothing"
    h.sc.core.undo()
    h.v._changed()
    h.key(Qt.Key_Tab)
    assert not h.v.select_mode
    h.key(Qt.Key_Escape)
    assert h.v.gizmo.tool == "translate", "Esc while drawing leaves the gizmo tool alone"
    h.v.gizmo.tool = None


def test_notes_lead_back_where_they_were_opened(h: H):
    _scene(h)
    for key in (Qt.Key_Escape, Qt.Key_N):
        h.edit_mode("point")
        h.key(Qt.Key_N)
        assert h.v.notes_mode
        h.key(key)
        assert not h.v.notes_mode and h.v.select_mode
        h.draw_mode()
        h.key(Qt.Key_N)
        h.key(key)
        assert not h.v.notes_mode and not h.v.select_mode


def _arrive(h):
    if h.v._flight is not None:
        h.v.cam.set_state(*h.v._flight[1])
        h.v._stop_flight()


def _tilted(h):
    """A curve in a tilted plane away from the origin -> (object, line, middle, normal)."""
    h.new_scene()
    n = np.array([0.4, 0.7, 0.59])
    n /= np.linalg.norm(n)
    u = np.cross(n, [0, 1, 0])
    u /= np.linalg.norm(u)
    w = np.cross(n, u)
    c = np.array([5.0, 3.0, -4.0])
    t = np.linspace(0, 2.5, 30)
    oid = ka.object(h)
    lid = ka.line(h, oid, c + np.outer(2 * np.cos(t), u) + np.outer(np.sin(t), w))
    ka.done(h)
    h.camera([0, 0, 0], 14, [0.2, 0.5, 1.0])
    h.v.cam.ortho, h.v._persp_view = False, None
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, lid)]
    h.v._changed()
    return oid, lid, c, n


def test_space_5_looks_straight_at_the_selection_and_back(h: H):
    oid, lid, c, n = _tilted(h)
    before = h.v.cam.state()
    h.v.selection_view()
    _arrive(h)
    assert abs(h.v.cam.back @ n) > 1 - 1e-6 and h.v.cam.ortho
    s, ok = h.v.project(read.points(h.sc.core.objects[oid], h.sc.core.objects[oid].geo.line(lid)))
    assert ok.all() and (s > 0).all() and (s[:, 0] < h.v.width()).all() and (s[:, 1] < h.v.height()).all(), "in the image"
    h.v.perspective_view()
    _arrive(h)
    assert not h.v.cam.ortho and np.allclose(h.v.cam.target, before[0]) and np.allclose(h.v.cam.rot, before[2])
    h.v.selection_view()
    h.v.perspective_view()  # (while still flying there)
    _arrive(h)
    assert not h.v.cam.ortho


def test_space_n_after_space_5_lies_in_the_plane_of_the_curve(h: H):
    for kind in ("edge", "point", "seg"):
        oid, lid, c, n = _tilted(h)
        ln = h.sc.core.objects[oid].geo.line(lid)
        if kind != "edge":
            h.sc.core.write(oid, geo=node_inserted(h.sc.core.objects[oid].geo, lid, 14, 0.5)[0])
            ka.done(h)
        if kind == "point":
            h.edit_mode("point")
            h.v.edge_selection = []
            ln = h.sc.core.objects[oid].geo.line(lid)
            h.v.point_selection = [("pt", oid, lid, k) for k in ln.node]
        elif kind == "seg":
            h.v.edge_selection = []
            h.v.seg_selection = [("seg", oid, lid, *h.sc.core.objects[oid].geo.line(lid).node[:2])]
        h.v._changed()
        h.v.selection_view()
        h.v.new_plane()  # (at once, without waiting for the flight)
        plane = read.drawing_plane(h.sc.core.objects[h.sc.active_plane])
        assert abs(plane.normal @ n) > 1 - 1e-6 and abs((plane.origin - c) @ n) < 1e-6, kind
        assert not any(h.v._selection_key())


def test_space_5_on_a_straight_line_one_point_and_nothing(h: H):
    h.new_scene()
    oid = ka.object(h)
    a, b = np.array([1.0, 0, 0]), np.array([4.0, 2.0, 5.0])
    lid = ka.line(h, oid, np.array([a, b]), node=(0, 1))
    ka.done(h)
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, lid)]
    d = (b - a) / np.linalg.norm(b - a)
    for back in ([0.2, 0.5, 1.0], d):  # also looking along the line
        h.camera([0, 0, 0], 14, back)
        h.v._changed()
        h.v.selection_view()
        _arrive(h)
        assert abs(h.v.cam.back @ d) < 1e-6, "parallel to the screen"
    h.edit_mode("point")
    for pts in ([("pt", oid, lid, 0)], []):
        h.v.edge_selection, h.v.point_selection = [], pts
        h.v._changed()
        h.v.selection_view()
        assert h.v._flight is None, "a point alone has no direction"
