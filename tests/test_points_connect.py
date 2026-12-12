"""Point mode as in a modelling program: F, Shift+F and Ctrl+Shift+F connect points, straight lofts, Ctrl + drag on a line
inserts a point and shapes it, a click beside clears the selection even in front of a plane (issue 7)."""
import numpy as np

from PySide6.QtTest import QTest

from sketch_machine.core import read
from tests import core_build as ka
from tests.harness import H, QPoint, QPointF, Qt, circle, line

SMOOTH = (Qt.Key_F, Qt.ShiftModifier)
STRAIGHT = (Qt.Key_F, Qt.ControlModifier | Qt.ShiftModifier)


def _scene(h, *lines):
    """Object with these lines (two points each), front view, point mode -> (object, [line])."""
    h.new_scene()
    oid = ka.object(h)
    lids = [ka.line(h, oid, np.array(pts, float), node=(0, 1)) for pts in lines]
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    h.edit_mode("point")
    return oid, lids


def _geo(h, oid):
    return h.sc.core.objects[oid].geo


def _pick(h, *points):
    for k, p in enumerate(points):
        h.click(h.scr(p), Qt.ShiftModifier if k else Qt.NoModifier)
    assert len(h.v.point_selection) == len(points), h.v.point_selection


def _key(h, key):
    """Keys with Ctrl are menu commands: the command of the menu runs."""
    if key is STRAIGHT:
        h.v.do_loft_key(straight=True)
    else:
        h.key(*key)


L1, L2, L3 = ([-2, 0, -1], [-2, 0, 1]), ([0, 0, -1], [0, 0, 1.6]), ([2, 0, -1], [2, 0, 1])


def test_f_connects_two_points(h: H):
    oid, lids = _scene(h, L1, L2)
    _pick(h, L1[1], L2[1])
    h.key(Qt.Key_F)
    geo = _geo(h, oid)
    assert len(geo.lines) == 3
    new = geo.lines[-1]
    assert new.idx[0] == geo.line(lids[0]).idx[-1] and new.idx[-1] == geo.line(lids[1]).idx[-1], "shares the points"
    P = geo.points(new)
    d = (P[-1] - P[0]) / np.linalg.norm(P[-1] - P[0])
    assert np.abs(np.cross(P - P[0], d)).max() < 1e-9, "straight"
    assert len(h.v.point_selection) == 2 and h.v.ws.component == "point", "the points stay selected"
    h.key(Qt.Key_F)
    assert len(_geo(h, oid).lines) == 3, "already connected: nothing doubled"
    h.sc.core.undo()
    h.v._changed()
    assert len(_geo(h, oid).lines) == 2, "one undo step"


def test_f_on_two_corners_of_a_closed_line(h: H):
    """One closed line with four corners: its sides are there already, also the one at the seam - the diagonal is new."""
    h.new_scene()
    oid = ka.object(h)
    c = np.array([[-2, 0, 1], [2, 0, 1], [2, 0, -1], [-2, 0, -1], [-2, 0, 1]], float)
    lid = ka.line(h, oid, np.concatenate([np.linspace(a, b, 9)[:-1] for a, b in zip(c, c[1:])] + [c[:1]]))
    ka.done(h)
    assert _geo(h, oid).line(lid).closed
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    h.edit_mode("point")
    for k in range(4):
        _pick(h, c[k], c[k + 1])
        h.key(Qt.Key_F)
        assert len(_geo(h, oid).lines) == 1, k
    _pick(h, c[0], c[2])
    h.key(Qt.Key_F)
    assert len(_geo(h, oid).lines) == 2


def test_smooth_and_straight_line_through_several_points(h: H):
    for key in (SMOOTH, STRAIGHT):
        oid, lids = _scene(h, L1, L2, L3)
        _pick(h, L1[1], L2[1], L3[1])
        _key(h, key)
        geo = _geo(h, oid)
        assert len(geo.lines) == 4, "one continuous line"
        new = geo.lines[-1]
        rows = [geo.line(i).idx[-1] for i in lids]
        assert [r for r in new.idx if r in rows] == rows
        P = geo.points(new)
        turn = np.diff(P, axis=0)
        turn /= np.linalg.norm(turn, axis=1, keepdims=True)
        sharp = np.degrees(np.arccos(np.clip((turn[1:] * turn[:-1]).sum(axis=1), -1, 1))).max()
        assert sharp < 8 if key is SMOOTH else sharp > 20, sharp


def test_line_follows_the_clicks_or_the_short_way(h: H):
    oid, lids = _scene(h, L1, L2, L3)
    _pick(h, L2[1], L1[1], L3[1])
    _key(h, STRAIGHT)
    geo = _geo(h, oid)
    ends = {int(geo.lines[-1].idx[0]), int(geo.lines[-1].idx[-1])}
    assert ends == {int(geo.line(lids[0]).idx[-1]), int(geo.line(lids[2]).idx[-1])} or \
        geo.lines[-1].idx[0] == geo.line(lids[1]).idx[-1], "click order"
    assert geo.lines[-1].idx[0] == geo.line(lids[1]).idx[-1]
    oid, lids = _scene(h, L3, L1, L2)  # (order in the object is not the order in space)
    h.v.point_selection = [("pt", oid, lid, len(_geo(h, oid).line(lid).idx) - 1) for lid in lids]
    h.v._changed()
    _key(h, SMOOTH)
    geo = _geo(h, oid)
    assert {int(geo.lines[-1].idx[0]), int(geo.lines[-1].idx[-1])} == \
        {int(geo.line(lids[0]).idx[-1]), int(geo.line(lids[1]).idx[-1])}, "all at once: from one end to the other"


def test_points_of_two_objects_are_not_connected(h: H):
    h.new_scene()
    a = ka.object(h)
    ka.line(h, a, np.array(L1, float), node=(0, 1))
    b = ka.object(h)
    ka.line(h, b, np.array(L2, float), node=(0, 1))
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    h.edit_mode("point")
    h.v.point_selection = [("pt", o.id, o.geo.lines[0].id, 1) for o in read.line_objects(h.sc.core)]
    h.v._changed()
    before = dict(h.sc.core.objects)
    for key in ((Qt.Key_F, Qt.NoModifier), SMOOTH, STRAIGHT):
        _key(h, key)
        assert dict(h.sc.core.objects) == before and len(h.v.point_selection) == 2


def test_f_with_the_corners_builds_the_surface(h: H):
    c = [[-2, 0, 1], [2, 0, 1], [2, 0, -1], [-2, 0, -1]]
    h.new_scene()
    oid = ka.object(h)
    from sketch_machine.core import model
    lids = [ka.line(h, oid, np.array([a, b], float), node=(0, 1)) for a, b in zip(c, c[1:] + c[:1])]
    geo = _geo(h, oid)
    for k, lid in enumerate(lids):
        geo = model.connected(geo, model.row_from(geo, lid, 1), model.row_from(geo, lids[(k + 1) % 4], 0))
    h.sc.core.write(oid, geo=geo)
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    h.edit_mode("point")
    _pick(h, *c)
    h.key(Qt.Key_F)
    o = h.sc.core.objects[oid]
    assert len(o.surfaces) == 1 and len(o.geo.lines) == 4


def test_f_with_points_that_enclose_nothing_leaves_everything(h: H):
    """One point has no edge to the others (nothing may be filled without it); on one straight line lies no surface."""
    for lines, points in (((L1, L2, L3), (L1[0], L1[1], L3[1])), ((L1, ([0, 0, 1], [1, 0, 1])), (L1[0], [0, 0, 1], [1, 0, 1]))):
        oid, lids = _scene(h, *lines)
        _pick(h, *points)
        before, steps = h.sc.core.objects[oid], h.sc.core.can_undo() if callable(getattr(h.sc.core, "can_undo", None)) else 0
        h.key(Qt.Key_F)
        assert h.sc.core.objects[oid] is before and len(h.v.point_selection) == 3


def test_straight_loft_between_curved_sections_is_ruled(h: H):
    t = np.linspace(-1, 1, 25)
    arc = lambda y, up: np.stack([2 * t, np.full(25, y), up * (1 - t ** 2)], 1)
    oid, lids = _sections(h, [arc(-2, 1.0), arc(0, 2.0), arc(2, 0.5)])
    h.v.do_loft_key(straight=True)
    for P in _loft_points(h, oid):
        want = np.interp(P[:, 1], (-2, 0, 2), (1, 2, 0.5)) * (1 - (P[:, 0] / 2) ** 2)
        assert np.abs(P[:, 2] - want).max() < 0.06  # (equal shares of the length, not equal x)


def _loft_points(h, oid):
    o = h.sc.core.objects[oid]
    return [read.net_world(o, f, 1.0, False)[0] for f in o.surfaces]


def _sections(h, cuts):
    h.new_scene()
    oid = ka.object(h)
    lids = [ka.line(h, oid, c) for c in cuts]
    ka.done(h)
    h.camera([0, 0, 0], 12, [0.3, 1, 0.4])
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, i) for i in lids]
    h.v._changed()
    return oid, lids


def test_straight_loft_is_flat_between_the_sections(h: H):
    heights = (0.0, 2.0, 0.0, 1.0)
    oid, lids = _sections(h, [line([-1, y, z], [1, y, z], 8) for y, z in zip((-3, -1, 1, 3), heights)])
    h.v.do_loft_key(straight=True)
    assert len(h.sc.core.objects[oid].surfaces) == 3
    for P in _loft_points(h, oid):
        assert np.abs(P[:, 2] - np.interp(P[:, 1], (-3, -1, 1, 3), heights)).max() < 1e-6, "flat from section to section"
    h.sc.core.undo()
    assert not h.sc.core.objects[oid].surfaces, "one undo step"


def test_straight_loft_through_closed_sections_hangs_together(h: H):
    oid, lids = _sections(h, [np.stack([r * np.cos(t), np.full(49, y), r * np.sin(t)], 1) for y, r in
                           ((-2, 1.0), (0, 2.0), (2, 0.8)) for t in [np.linspace(0, 2 * np.pi, 49)]])
    h.v.do_loft_key(straight=True)
    o = h.sc.core.objects[oid]
    assert len(o.surfaces) == 2, len(o.surfaces)
    assert len(o.geo.lines) == 3 + 4 + 4, "the longitudinal lines go on at the middle section"
    ends = [int(ln.idx[k]) for ln in o.geo.lines if not ln.closed for k in (0, -1)]
    middle = set(map(int, o.geo.line(lids[1]).idx))
    assert len([z for z in ends if z in middle]) == 8 and len({z for z in ends if z in middle}) == 4, "shared points"
    for P in _loft_points(h, oid):
        r = np.hypot(P[:, 0], P[:, 2])
        assert np.abs(r - np.interp(P[:, 1], (-2, 0, 2), (1, 2, 0.8))).max() < 0.02


def test_ctrl_drag_on_a_line_inserts_a_point_and_moves_it(h: H):
    oid, (lid,) = _scene(h, ([-2, 0, 0], [2, 0, 0]))
    h.v.gizmo.tool = None  # works without a chosen tool as well
    start, end = h.scrf([0.5, 0, 0]), h.scrf([0.5, 0, 1.03])
    h.stroke([start, (start + end) / 2, end], mods=Qt.ControlModifier)
    geo = _geo(h, oid)
    assert len(geo.lines) == 1 and len(geo.lines[0].node) == 3, "one point more"
    ref, = h.v.point_selection
    P = geo.points(geo.lines[0])
    assert np.abs(P[ref[3]] - [0.5, 0, 1.03]).max() < 0.02, (P[ref[3]], "moved freely, Ctrl does not snap")
    assert h.v.gizmo.tool is None and h.v._mode is None
    h.sc.core.undo()
    h.v._changed()
    assert len(_geo(h, oid).lines[0].node) == 3 and np.abs(_geo(h, oid).points(_geo(h, oid).lines[0])[:, 2]).max() < 1e-9
    h.sc.core.undo()  # (the selection is an entry of its own)
    h.sc.core.undo()
    assert len(_geo(h, oid).lines[0].node) == 2


def test_ctrl_shows_where_the_point_lands(h: H):
    oid, (lid,) = _scene(h, ([-2, 0, 0], [2, 0, 0]))
    h.move(h.scrf([0.5, 0, 0]))
    assert h.v._snap_dot is None
    h.v._set_ctrl(True)  # pressing the key is enough
    assert h.v._snap_dot is not None and np.abs(h.v._snap_dot - [0.5, 0, 0]).max() < 0.02
    h.grab()
    h.v._set_ctrl(False)
    assert h.v._snap_dot is None
    for at, seen in (([0.5, 0, 0], True), ([2, 0, 0], False), ([0.5, 0, 1], False)):
        h.v._set_ctrl(False)
        h.move(h.scrf(at))
        h.v._set_ctrl(True)
        assert (h.v._snap_dot is not None) == seen, at
    h.v._set_ctrl(False)


def test_ctrl_drag_in_empty_space_stays_the_rectangle(h: H):
    oid, lids = _scene(h, L1, L2)
    _pick(h, L1[1], L2[1])
    a, b = h.scrf([-3, 0, 2]), h.scrf([-1, 0, 0.5])
    h.stroke([a, (a + b) / 2, b], mods=Qt.ControlModifier)
    assert [r[2] for r in h.v.point_selection] == [lids[1]] and len(_geo(h, oid).lines[0].node) == 2


def _with_plane(h):
    """Two lines in front of an own drawing plane (6 x 6) that faces the camera -> (object, plane)."""
    oid, _lids = _scene(h, L1, L2)
    h.v.new_plane()
    plane = h.sc.active_plane
    h.sc.core.write(plane, settings={**h.sc.core.objects[plane].settings, "size_u": 6.0, "size_v": 6.0})
    ka.done(h)
    h.edit_mode("point")
    h.v.selection = []
    h.v._changed()
    return oid, plane


def test_click_beside_clears_the_selection_in_front_of_a_plane(h: H):
    oid, plane = _with_plane(h)
    c = read.drawing_plane(h.sc.core.objects[plane]).corners()
    inside, border = c.mean(axis=0) * 0.5 + (c[2] + c[3]) / 4 * 1.0, (c[2] * 0.7 + c[3] * 0.3)
    for comp in ("point", "edge"):
        h.edit_mode(comp)
        h.click(h.scr(L1[1] if comp == "point" else [-2, 0, 0.1]))
        assert h.v.point_selection or h.v.edge_selection or h.v.seg_selection
        h.click(h.scr(inside))
        assert not (h.v.point_selection or h.v.edge_selection or h.v.seg_selection or h.v.selection), (comp, h.v.selection)
        h.dclick(h.scr(inside))
        assert not h.v.selection, (comp, "double-click")
        h.click(h.scr(border))
        assert h.v.selection == [plane], (comp, "border")
        h.click(h.scr(inside))
        assert not h.v.selection
    h.edit_mode("face")
    h.click(h.scr(inside))
    assert h.v.selection == [plane], "surface mode: as before, also inside"


def test_two_sections_stay_one_surface_and_the_ring_has_its_key(h: H):
    from sketch_machine import keymap
    assert keymap.key("surface.loft_ring") == "Ctrl+Alt+F" and keymap.key("surface.loft_straight") == "Ctrl+Shift+F"
    oid, lids = _sections(h, [line([-1, y, 0], [1, y, 0], 8) for y in (-1, 1)])
    h.v.do_loft_key(straight=True)
    assert len(h.sc.core.objects[oid].surfaces) == 1
