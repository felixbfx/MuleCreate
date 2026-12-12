"""Point tools: hardness (K), smoothing (J), sliding (S held), scaling several points – K and J on the core
(core/shapes.py), read from the shape of the lines (nothing stored)."""
import os
import tempfile

import numpy as np

from PySide6.QtTest import QTest

from tests import core_build as ka
from tests.harness import H, QPoint, QPointF, Qt, line
from sketch_machine import components
from sketch_machine.core import file, read, model


def _bow_core(h: H, n=41):
    """Arc with a knot in the middle, on the core -> Ref (tests/core_build), knot place."""
    h.new_scene()
    oid = ka.object(h)
    t = np.linspace(0, 1, n)
    lid = ka.line(h, oid, np.stack([t * 4, np.zeros_like(t), np.sin(t * np.pi)], 1), node=(0, n // 2, n - 1))
    ka.done(h)
    return ka.Ref(h, oid, lid), n // 2


def _select_ref(h: H, ref, k):
    h.camera([2, 0, 0.5], 7, [0, 1, 0.01])
    h.edit_mode("point")
    h.v.point_selection = [("pt", ref.oid, ref.id, k)]
    h.v._changed()


def _sharp_pts(pts, k):
    """Hardness the line has at place k (between its neighbouring knots, here the ends)."""
    return components.sharpness(components.kink_deg(pts[k::-1], pts[k:]))


def test_hardness_keys_and_dragging(h: H):
    """K shapes the line at the point: Shift+K fully hard (kink), Alt+K fully soft (round); dragging sets the angularity
    continuously - the value is the hardness the shape has (nothing stored, the same after saving and opening). Each
    use is one undo step; Esc in the middle of a drag leaves nothing."""
    ref, k = _bow_core(h)
    _select_ref(h, ref, k)
    core = h.sc.core
    h.key(Qt.Key_K, Qt.ShiftModifier)
    assert _sharp_pts(ref.points, k) == 1.0, "Shift+K: hard"
    h.key(Qt.Key_K, Qt.AltModifier)
    assert _sharp_pts(ref.points, k) == 0.0, "Alt+K: soft"
    steps = len(core._undo)
    p0 = QPointF(40, 40)
    h.key(Qt.Key_K)
    assert h.v.ws.value_tool == "hardness"
    h.move(p0)
    h.grab()  # hint at the cursor
    h.stroke([p0, QPointF(p0.x() + 100, p0.y())])
    v = _sharp_pts(ref.points, k)
    assert abs(v - 0.5) < 0.03, f"half way = 0.5, is {v}"
    assert h.v.ws.value_tool == "hardness", "tool stays on"
    assert len(core._undo) == steps + 1, "the drag: one undo step"
    h.grab()
    h.wheel(2, pos=p0)
    assert abs(_sharp_pts(ref.points, k) - 0.6) < 0.03, "mouse wheel"
    assert len(core._undo) == steps + 2, "a wheel notch: one undo step"
    QTest.mousePress(h.v, Qt.LeftButton, Qt.NoModifier, p0.toPoint())
    h.move(QPointF(p0.x() + 300, p0.y()), Qt.LeftButton)
    h.key(Qt.Key_Escape)
    QTest.mouseRelease(h.v, Qt.LeftButton, Qt.NoModifier, QPoint(int(p0.x()) + 300, int(p0.y())))
    h.pump(0.02)
    assert abs(_sharp_pts(ref.points, k) - 0.6) < 0.03, "Esc cancels"
    assert len(core._undo) == steps + 2 and not core._open, "cancelled: no step, nothing open"
    h.key(Qt.Key_K)
    assert h.v.ws.value_tool is None, "K again: off"
    again = ka.reopened(h.sc)
    o = again.core.objects[ref.oid]
    assert abs(_sharp_pts(o.world()[o.geo.line(ref.id).idx], k) - 0.6) < 0.03, "hardness stays (in the shape)"
    h.v.undo()
    assert abs(_sharp_pts(ref.points, k) - 0.5) < 0.03, "Ctrl+Z: the value of the drag"


def test_hardness_tool_shows_squares_at_hard_points(h: H):
    """K on: a square around every angular point, the stronger the harder (read from the shape, core/shapes.hard_points)
    – off: none. Pure display."""
    from sketch_machine.core import shapes
    ref, k = _bow_core(h)
    _select_ref(h, ref, k)
    h.key(Qt.Key_K, Qt.ShiftModifier)  # fully hard
    rows, hard = shapes.hard_points(h.sc.core.objects[ref.oid].geo)
    assert ref.pid(k) in rows.tolist() and hard[rows.tolist().index(ref.pid(k))] == 1.0, "the corner is a hard point"
    h.v.point_selection = []
    h.v._changed()
    h.move(QPointF(20, 20))  # (the slider hint of the tool sits at the cursor: away from the point)
    q = h.scr(ref.points[k])
    area = lambda img: img.copy(q.x() - 14, q.y() - 14, 28, 28)
    off = area(h.grab())
    h.key(Qt.Key_K)
    assert h.v.ws.value_tool == "hardness"
    on = area(h.grab())
    h.key(Qt.Key_K)
    assert h.diff(off, on, step=1) > 10, "no square at the hard point"
    assert h.diff(off, area(h.grab()), step=1) == 0, "K off: the square is gone"


def test_hardness_takes_effect_when_dragging(h: H):
    """Hard point: the line runs straight to the neighbours (kink at the point); soft: round."""
    shapes = {}
    for value in (0.0, 1.0):
        ref, k = _bow_core(h)
        _select_ref(h, ref, k)
        h.v.set_hardness(value)
        target = h.v.transform_target
        target.translate(np.array([0, 0, 1.0]))
        target.end_rigid()
        shapes[value] = ref.points.copy()
    soft, hard = shapes[0.0], shapes[1.0]
    k = len(soft) // 2
    # right next to the point: soft almost as high as the point (flat), hard clearly lower (kink)
    assert soft[k - 3, 2] - hard[k - 3, 2] > 0.05, (soft[k - 3, 2], hard[k - 3, 2])


def _cross(h: H, kinked=True):
    """Straight line E (x axis) and a cross line M that crosses it in the middle (one point) - kinked (V) or round
    (arc), on the core. -> (Ref E, Ref M, place of the crossing on E)."""
    h.new_scene()
    oid = ka.object(h)
    e = ka.line(h, oid, line([0, 0, 0], [4, 0, 0], 41), node=(0, 20, 40))
    t = np.linspace(-1, 1, 41)
    m = ka.line(h, oid, np.stack([np.full_like(t, 2.0), np.abs(t) if kinked else t * t, t * 1.5], 1),
                 node=(0, 20, 40))
    core = h.sc.core
    o = core.objects[oid]
    core.write(oid, geo=model.connected(o.geo, int(o.geo.line(e).idx[20]), int(o.geo.line(m).idx[20])))
    ka.done(h)
    return ka.Ref(h, oid, e), ka.Ref(h, oid, m), 20


def test_edge_hard_where_the_cross_line_kinks(h: H):
    """An edge is hard where the lines that cross it kink - proportional in between up to its ends. The
    cross line itself is soft there (the edge runs straight through)."""
    E, M, k = _cross(h)
    o = h.sc.core.objects[E.oid]
    ce, cm = read.hardness_along(o, E.line), read.hardness_along(o, M.line)
    assert ce[k] == 1.0 and ce[0] == 0.0 and 0.3 < ce[k // 2] < 0.7, ce[[0, k // 2, k]]
    assert not cm.any(), "cross line: the edge does not kink"
    E, M, k = _cross(h, kinked=False)
    o = h.sc.core.objects[E.oid]
    assert not read.hardness_along(o, E.line).any(), "round cross line: soft"


def test_hardness_on_edge_kinks_the_cross_lines(h: H):
    """Edge mode, K: the lines that cross the edge kink at it - the edge itself stays as it is."""
    h.new_scene()
    oid = ka.object(h)
    e = ka.line(h, oid, line([0, 0, 0], [4, 0, 0], 41), node=(0, 20, 40))
    t = np.linspace(-1, 1, 41)
    m = ka.line(h, oid, np.stack([np.full_like(t, 2.0), t * t, t * 1.5], 1), node=(0, 20, 40))
    core = h.sc.core
    o = core.objects[oid]
    from sketch_machine.core import model
    core.write(oid, geo=model.connected(o.geo, int(o.geo.line(e).idx[20]), int(o.geo.line(m).idx[20])))
    ka.done(h)
    E, M = ka.Ref(h, oid, e), ka.Ref(h, oid, m)
    assert E.pid(20) == M.pid(20), "crossing: one point"
    before = E.points.copy()
    h.camera([2, 0, 0], 7, [0.3, 1, 0.4])
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, e)]
    h.v.set_hardness(1.0)
    assert np.array_equal(E.points, before), "the edge stays"
    assert _sharp_pts(M.points, 20) == 1.0, "the cross line kinks at the edge"
    h.v.set_hardness(0.0)
    assert _sharp_pts(M.points, 20) == 0.0, "soft again"


def test_point_slides_along_the_line(h: H):
    """S held + drag: the point slides along its line, the line keeps its shape, the selection follows; one undo step;
    a line hanging at the point (T-junction) goes along."""
    ref, k = _bow_core(h)
    oid, core = ref.oid, h.sc.core
    o = core.objects[oid]
    t_line = ka.line(h, oid, line(o.world()[o.geo.line(ref.id).idx[k]], [2.0, 0.0, 3.0], 21), node=(0, 20))
    core.write(oid, geo=model.connected(core.objects[oid].geo, ref.pid(k), ka.Ref(h, oid, t_line).pid(0)))
    ka.done(h)
    T = ka.Ref(h, oid, t_line)
    _select_ref(h, ref, k)
    shape = ref.points.copy()
    steps = len(core._undo)
    start = h.scrf(shape[k])
    h.v._slide_key = True  # S held (keyClick presses and releases - hence by hand)
    h.stroke([start, QPointF(start.x() + 60, start.y())])
    h.v._slide_key = False
    pts = ref.points
    k2 = [j for j in ref.node() if 0 < j < len(pts) - 1]
    assert len(k2) == 1, k2
    q = pts[k2[0]]
    assert q[0] > shape[k][0] + 0.2, f"point slid to the right ({q[0]:.2f})"
    a, b = shape[:-1], shape[1:]
    t = np.clip(np.einsum("ij,ij->i", q - a, b - a) / np.einsum("ij,ij->i", b - a, b - a), 0, 1)
    assert np.min(np.linalg.norm(a + (b - a) * t[:, None] - q, axis=1)) < 1e-6, "point lies on the old line"
    assert h.v.point_selection[0][3] == k2[0], "selection follows the point"
    assert ref.pid(k2[0]) == T.pid(0) and np.allclose(T.points[0], q), "the T-line goes along"
    assert np.allclose(T.points[-1], [2.0, 0.0, 3.0]), "its far end stays"
    assert len(core._undo) == steps + 1
    h.v.undo()
    assert np.allclose(ref.points, shape), "Ctrl+Z: back"


def test_several_points_scale_only_the_position(h: H):
    """Scaling several selected points moves them apart – their own size (pscale) stays."""
    from sketch_machine.core import move
    h.new_scene()
    oid = ka.object(h)
    lid = ka.line(h, oid, line([0, 0, 0], [4, 0, 0], 41), node=(0, 10, 30, 40))
    ka.done(h)
    core = h.sc.core
    o = core.objects[oid]
    ln = o.geo.line(lid)
    p = o.geo.P[ln.idx[[10, 30]]].mean(axis=0)
    gap = np.linalg.norm(o.geo.P[ln.idx[30]] - o.geo.P[ln.idx[10]])
    geo = move.points_dragged(o.geo, [(lid, 10), (lid, 30)], scale=(np.full(3, 2.0), np.eye(3), p))
    for k in (10, 30):
        assert abs(geo.attribute(int(ln.idx[k]))[4] - 1.0) < 1e-9, "pscale stays"
    assert abs(np.linalg.norm(geo.P[ln.idx[30]] - geo.P[ln.idx[10]]) - 2 * gap) < 1e-6, "distance doubled"


def test_hard_line_kinks_the_surface(h: H):
    """Net surface: a raised line across the surface. Soft, the surface goes smoothly (round) over it, hard it kinks
    at the line (roof); half hardness lies in between."""
    from sketch_machine import netsurf
    n = 41
    u, v = np.meshgrid(np.linspace(0, 4, n), np.linspace(0, 4, n), indexing="ij")
    base = np.stack([u, np.zeros_like(u), v], axis=2)
    cols = np.linspace(1, n - 2, 30)
    uv = np.stack([np.full_like(cols, 20.0), cols], axis=1)
    targets = np.stack([np.full_like(cols, 2.0), np.ones_like(cols), cols * 0.1], axis=1)
    groups = np.zeros(len(cols))
    kink = {}
    for value in (0.0, 0.5, 1.0):
        y = netsurf.solve(base, uv, targets, groups, hard=np.full(len(cols), value))[..., 1]
        row = y[:, n // 2]
        kink[value] = (row[20] - row[18]) - (row[22] - row[20])  # slope jump at the line
    assert kink[1.0] > 1.5 * kink[0.0], kink
    assert kink[0.0] < kink[0.5] < kink[1.0], kink


def test_export_with_hardness(h: H):
    """Sketch Brief: lines along which the surface kinks get primvars:hardness per point (proportional)."""
    from sketch_machine import brief
    E, M, k = _cross(h)
    path = os.path.join(tempfile.mkdtemp(), "scene.usda")
    brief.write_usd(h.sc, brief.analyse(h.sc), path)
    text = open(path, encoding="utf-8").read()
    assert text.count("float[] primvars:hardness") == 1, "only the edge with a kinking cross line"
    values = [float(x) for x in text.split("primvars:hardness = [")[1].split("]")[0].split(",")]
    assert len(values) == len(E.points) and values[k] == 1.0 and values[0] == 0.0


def test_smoothing_down_to_straight(h: H):
    """J: radius 10 cm (world), the jitter disappears (the 4 m arc stays roughly), fully smoothed (10 m) the edge is
    straight; the ends stay. One undo step per drag, Esc leaves nothing."""
    h.new_scene()
    oid = ka.object(h)
    t = np.linspace(0, 1, 121)
    rng = np.random.default_rng(3)
    pts = np.stack([t * 4, np.zeros_like(t), 0.8 * np.sin(t * np.pi) + 0.03 * rng.standard_normal(len(t))], 1)
    lid = ka.line(h, oid, pts, node=(0, len(pts) - 1))
    ka.done(h)
    ref = ka.Ref(h, oid, lid)
    ends = ref.points[[0, -1]].copy()
    h.camera([2, 0, 0.4], 7, [0, 1, 0.01])
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, lid)]
    h.v._changed()
    p0 = QPointF(40, 40)
    h.key(Qt.Key_J)
    assert h.v.ws.value_tool == "smooth"
    QTest.mousePress(h.v, Qt.LeftButton, Qt.NoModifier, p0.toPoint())
    h.move(QPointF(p0.x() + 50, p0.y()), Qt.LeftButton)
    h.move(QPointF(p0.x() + 100, p0.y()), Qt.LeftButton)  # 0.5: radius 10 cm in the world (shapes.smooth_radius)
    jitter = lambda p: float(np.abs(np.diff(p[:, 2], 2)).mean())
    assert jitter(ref.points) < 0.3 * jitter(pts) and ref.points[:, 2].max() > 0.5, "jitter gone, arc stays"
    h.key(Qt.Key_Escape)
    QTest.mouseRelease(h.v, Qt.LeftButton, Qt.NoModifier, QPoint(int(p0.x()) + 100, int(p0.y())))
    h.pump(0.02)
    assert np.allclose(ref.points, pts), "Esc: unchanged"
    steps = len(h.sc.core._undo)
    h.stroke([p0, QPointF(p0.x() + 260, p0.y())])
    d = ends[1] - ends[0]
    off = np.cross(ref.points - ends[0], d / np.linalg.norm(d))
    assert np.allclose(ref.points[[0, -1]], ends) and np.abs(off).max() < 1e-9, "straight"
    assert len(h.sc.core._undo) == steps + 1


def test_hardness_shapes_the_line_at_the_point(h: H):
    """Harden a point on a curve: the line gets a kink there (each side runs straighter towards the point);
    point and ends stay; soft again: the curve is back."""
    ref, k = _bow_core(h)
    _select_ref(h, ref, k)
    pts = ref.points.copy()

    def kink(p):
        u, v = p[k] - p[k - 2], p[k + 2] - p[k]
        return np.degrees(np.arccos(np.clip(u @ v / np.linalg.norm(u) / np.linalg.norm(v), -1, 1)))
    assert kink(pts) < 10, "round at first"
    h.key(Qt.Key_K, Qt.ShiftModifier)
    assert kink(ref.points) > 40, f"hard: kink at the point ({kink(ref.points):.0f}°)"
    assert np.allclose(ref.points[[0, k, -1]], pts[[0, k, -1]]), "point and ends stay"
    h.key(Qt.Key_K, Qt.AltModifier)
    # K reads the original shape from the line (nothing stored): round as before except for an invisible remainder
    assert kink(ref.points) < 10 and np.abs(ref.points - pts).max() < 2e-3 * np.ptp(pts, axis=0).max(), \
        "soft again: as before"


def test_tool_off_on_transform_and_on_second_click(h: H):
    ref, k = _bow_core(h)
    _select_ref(h, ref, k)
    h.key(Qt.Key_K)
    assert h.v.ws.value_tool == "hardness" and h.v.gizmo_target is None, "the tool replaces the gizmo"
    h.key(Qt.Key_T)
    assert h.v.ws.value_tool is None and h.v.gizmo.tool == "translate", "T ends hardness"
    h.v.set_transform_tool(None)
    h.key(Qt.Key_J)  # edge mode
    h.key(Qt.Key_J)
    h.edit_mode("point")
    h.v.point_selection = [("pt", ref.oid, ref.id, k)]
    h.key(Qt.Key_K)
    h.click(h.scr(ref.points[k]))  # again on the selected point
    assert h.v.ws.value_tool is None, "a second click on the selection ends the tool"
    assert h.v.point_selection, "selection stays"


def test_drag_points_auto_soft_hard(h: H):
    """Bar \"Drag points\": Auto/Soft/Hard. A point on a curve: Auto and Soft pull it up round (the
    line does not kink there), Hard with a kink at the point; Auto is the default, the buttons appear in point/edge mode."""
    results = {}
    for mode in ("auto", "soft", "hard"):
        ref, k = _bow_core(h)
        _select_ref(h, ref, k)
        assert h.w.knot_actions[mode].isVisible() or not h.w.isVisible()
        h.w.knot_actions[mode].trigger()
        assert h.v.ws.knot_mode == mode and h.w.knot_actions[mode].isChecked()
        target = h.v.transform_target
        target.translate(np.array([0.0, 0.0, 0.6]))
        target.end_rigid()
        h.v._changed()
        results[mode] = _sharp_pts(ref.points, k)
    h.w.knot_actions["auto"].trigger()
    assert results["auto"] < 0.2 and results["soft"] < 0.2, f"pulled up round: {results}"
    assert results["hard"] > 0.3, f"hard: kink at the point ({results})"
