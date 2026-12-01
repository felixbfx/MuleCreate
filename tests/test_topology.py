"""Topology: what the curve net (F3-F5) is meant to solve. Known problems are marked as expected failures -
as soon as one of them reports BEHOBEN, remove the marker."""
import numpy as np

from sketch_machine import network
from sketch_machine.core import move, file, read
from sketch_machine.core import tool as wz
from tests import core_build as ka
from tests.harness import H, Qt, line
from tests.test_loft import _F


def _loft(h: H, oid, secs):
    """Loft (Shift+F in edge mode) through the cross sections secs (line ids, in this order) -> surface id."""
    h.v.set_select_mode(True)
    h.v.ws.component = "edge"
    h.v.edge_selection = [("line", oid, i) for i in secs]
    h.v._pick_rank = {i: k for k, i in enumerate(secs)}
    h.v._track_pick_order = lambda: None
    try:
        return h.v.do_loft()
    finally:
        del h.v._track_pick_order


def _loft3(h: H):
    """Open loft through three arched cross sections (a curve surface with two side lines, the middle cross section
    lies on it). -> (_F, [Ref] of the cross sections)"""
    oid = ka.object(h)
    t = np.linspace(0, 1, 12)
    secs = [ka.line(h, oid, np.stack([t * 2, 0.4 * np.sin(t * np.pi) + lift, np.full_like(t, z)], axis=1))
            for z, lift in ((0.0, 0.0), (1.0, 0.8), (2.0, 0.0))]
    ka.done(h)
    fid = _loft(h, oid, secs)
    h.v.set_select_mode(False)
    return _F(h, oid, fid), [ka.Ref(h, oid, i) for i in secs]


def _rails(lo):
    """The side lines of the loft (lines of its border that are not cross sections) as Ref."""
    return [r for r in lo.border() if r.id not in {i for ids, _row in lo.net["u"] for i in ids}]


def _delete_lines(h: H, curves):
    h.v.edge_selection = [("line", c.oid, c.id) for c in curves]
    h.v.selection = []
    h.v.set_select_mode(True)
    h.v.ws.component = "edge"
    h.v.delete_selection()


def test_loft_loses_deleted_profile(h: H):
    lo, secs = _loft3(h)
    assert len(lo.net["u"]) == 1, "the middle cross section is a net line of the loft"
    _delete_lines(h, [secs[1]])
    assert not lo.net["u"], f"loft still has {len(lo.net['u'])} middle cross sections"


def test_rails_stay_after_deleting_a_profile(h: H):
    """Topology concept: rails are real lines - if a cross-section is deleted, they stay as they are, and
    the loft keeps passing through them (it is formed from cross-sections and rails)."""
    lo, secs = _loft3(h)
    rail = _rails(lo)[0]
    before = rail.points.copy()
    _delete_lines(h, [secs[1]])
    assert np.array_equal(rail.points, before), "rail stays put"
    verts = np.asarray(lo.fill_mesh()[0])
    mid = before[np.argmin(np.abs(before[:, 2] - 1.0))]
    assert np.linalg.norm(verts - mid, axis=1).min() < 0.05, "loft passes through the rail"


def test_rails_follow_the_profile_at_the_shared_point(h: H):
    """Rails attach to the cross-sections at shared points: if the end point of a cross-section is dragged,
    the rail goes along there (the loft does not move it - the net does)."""
    lo, secs = _loft3(h)
    rail = next(r for r in _rails(lo) if {r.pid(0), r.pid(-1)} & set(secs[2].line.idx.tolist()))
    k = 0 if rail.pid(0) in set(secs[2].line.idx.tolist()) else -1
    end = rail.points[k].copy()
    core = h.sc.core
    o = core.objects[lo.oid]
    j = next(j for j in (0, len(secs[2].line.idx) - 1) if secs[2].pid(j) == rail.pid(k))
    core.write(o.id, geo=move.points_dragged(o.geo, [(secs[2].id, j)], push=np.array([0.0, 0.5, 0.0])))
    ka.done(h)
    assert np.linalg.norm(rail.points[k] - (end + [0, 0.5, 0])) < 1e-6, "rail follows at the shared point"


def test_dissolved_corner_stays_dissolved(h: H):
    """A dissolved corner stays dissolved when the line is changed afterwards (the knots are part of the line)."""
    oid = ka.object(h)
    c = ka.Ref(h, oid, ka.line(h, oid, np.vstack([line([0, 0, 0], [1, 0, 0], 20), line([1, 0, 0], [1, 0, 1], 20)[1:]])))
    ka.done(h)
    corner = c.node()[1]
    core = h.sc.core
    core.write(oid, geo=wz.node_dissolved(core.objects[oid].geo, c.id, corner))
    ka.done(h)
    n = len(c.line.idx)
    assert c.node() == [0, n - 1]
    core.write(oid, geo=move.points_dragged(core.objects[oid].geo, [(c.id, n - 1)], push=np.array([0.3, 0, 0.2])))
    ka.done(h)
    assert c.node() == [0, len(c.line.idx) - 1], f"knots {c.node()}"


def _floor(h):
    from sketch_machine.core import read
    return read.planes(h.sc.core)[0].id


def _corner_lines(h: H):
    from tests import core_build as ka
    oid = ka.object(h)
    out = [ka.Ref(h, oid, ka.line(h, oid, line(p, q, 12), plane=_floor(h)))
           for p, q in (([0, 0, 0], [1, 0, 0]), ([1, 0, 0], [1, 0, 1]))]
    ka.done(h)
    h.camera([0.5, 0, 0.5], 4, [0, 1, 0.01])
    return out


def test_dissolving_a_point_joins_two_lines(h: H):
    a, b = _corner_lines(h)
    h.edit_mode("point")
    h.click(h.scr([1, 0, 0]))
    assert h.v.point_selection, "corner point selected"
    h.key(Qt.Key_Delete)  # Del: dissolve (Ctrl+Del deletes the point)
    assert len(h.curves()) == 1, f"{len(h.curves())} lines - expected one continuous line"
    pts = h.curves()[0].points
    assert np.linalg.norm(pts - [1, 0, 0], axis=1).min() < 1e-6, "shape stays (corner still lies on it)"


def test_removing_a_point_reinterpolates(h: H):
    from tests import core_build as ka
    oid = ka.object(h)
    ka.line(h, oid, np.vstack([line([0, 0, 0], [1, 0, 1], 20), line([1, 0, 1], [2, 0, 0], 20)[1:]]), plane=_floor(h))
    ka.done(h)
    h.camera([1, 0, 0.5], 4, [0, 1, 0.01])
    h.edit_mode("point")
    h.click(h.scr([1, 0, 1]))
    assert hasattr(h.v, "remove_points"), "command Remove Point is missing"
    h.v.remove_points()
    c = h.curves()[0]
    assert np.linalg.norm(c.points - [1, 0, 1], axis=1).min() > 0.2, "the peak is gone, the line runs anew"


def test_shared_point_drags_both_lines(h: H):
    a, b = _corner_lines(h)
    h.edit_mode("point")
    h.click(h.scr([1, 0, 0]))
    assert h.v.point_selection, "corner point selected"
    target = h.v.transform_target
    target.translate(np.array([0.0, 0.0, -0.3]))
    target.end_rigid()
    assert np.allclose(a.points[-1], [1, 0, -0.3]) and np.allclose(a.points[-1], b.points[0]), "both line ends stay together"


def test_double_click_curve_surface_finds_boundary_lines(h: H):
    oid = ka.object(h)
    t = np.linspace(0, 1, 12)
    sides = [np.stack([t * 2, 0.3 * np.sin(t * np.pi), t * 0], 1), np.stack([np.full_like(t, 2), 0.3 * np.sin(t * np.pi), t * 2], 1),
             np.stack([2 - t * 2, 0.3 * np.sin(t * np.pi), np.full_like(t, 2)], 1), np.stack([t * 0, 0.3 * np.sin(t * np.pi), 2 - t * 2], 1)]
    lids = [ka.line(h, oid, sd) for sd in sides]
    fid = ka.curve_surface(h, oid, lids)
    ka.done(h)
    ps = _F(h, oid, fid)
    h.camera([1, 0.2, 1], 5, [0.2, 0.9, 0.4])
    h.edit_mode("face")
    h.v.select_loop(h.scrf(np.asarray(ps.fill_mesh()[0]).mean(axis=0)), "replace")
    found = {r[2] for r in h.v.edge_selection}
    assert h.v.selection == [fid] and found == set(lids), f"{len(found)} of 4 boundary lines"


def test_no_duplicate_rails(h: H):
    """Lofting the same cross sections again takes the side lines that are already there (no second line on top)."""
    lo, secs = _loft3(h)
    _loft(h, lo.oid, [c.id for c in secs])
    pts = [c.points for c in h.curves()]
    dup = sum(1 for i in range(len(pts)) for j in range(i) if pts[i].shape == pts[j].shape and np.allclose(pts[i], pts[j]))
    assert dup == 0, f"{dup} duplicate lines"


def test_edges_of_a_line_at_corners(h: H):
    from tests import core_build as ka
    oid = ka.object(h)
    c = ka.Ref(h, oid, ka.line(h, oid, np.vstack([line([0, 0, 0], [1, 0, 0], 20), line([1, 0, 0], [1, 0, 1], 20)[1:]])))
    ka.done(h)
    assert len(c.node()) - 1 == 2
    assert len(h.curves()) == 1, "one line, two edges"


def _bow(h: H, pts=None):
    """Line on the ground (straight, or through pts) with an inserted (soft) point in the middle. -> (Ref, its place)"""
    oid = ka.object(h)
    c = ka.Ref(h, oid, ka.line(h, oid, line([0, 0, 0], [4, 0, 0], 41) if pts is None else pts,
                                plane=read.planes(h.sc.core)[0].id))
    core = h.sc.core
    geo, _k = wz.node_inserted(core.objects[oid].geo, c.id, 20, 0.0)
    core.write(oid, geo=geo)
    ka.done(h)
    k = [j for j in c.node() if 0 < j < len(c.line.idx) - 1][0]
    return c, k


def _dragged(h, c, k, **drag):
    """Point k of the line c dragged (rotated, scaled) like the gizmo – one undo step."""
    core = h.sc.core
    core.write(c.oid, geo=move.points_dragged(core.objects[c.oid].geo, [(c.id, k)], **drag))
    ka.done(h)


def _attribute(h, c, k):
    return tuple(h.sc.core.objects[c.oid].geo.attribute(c.pid(k)))


def _rot_y(deg):
    a = np.radians(deg)
    return np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])


def test_rotating_a_point_rotates_the_line_there(h: H):
    """F4 orient: rotate a point - it stays, the neighbouring points stay, the line runs through it in the new
    direction; the point remembers the rotation (quaternion), also across save/load."""
    import os, tempfile
    c, k = _bow(h)
    p, ends = c.points[k].copy(), c.points[[0, -1]].copy()
    for _ in range(6):  # like the gizmo: in small steps
        _dragged(h, c, k, rotate=(_rot_y(5), p))
    assert np.allclose(c.points[k], p) and np.allclose(c.points[[0, -1]], ends), "point and neighbours stay"
    d = c.points[k + 2] - c.points[k - 2]
    angle = np.degrees(np.arctan2(-d[2], d[0]))
    assert abs(angle - 30) < 3, f"direction at the point {angle:.1f}° instead of 30°"
    q = _attribute(h, c, k)
    assert np.allclose(q[:4], network.quat_of(_rot_y(30)), atol=1e-6), q
    path = os.path.join(tempfile.mkdtemp(), "orient.mule")
    h.save(path)
    o2 = file.open_scene(path)[0].core.objects[c.oid]
    assert np.allclose(o2.geo.attribute(c.pid(k))[:4], q[:4]), "orient stays on loading"


def test_scaling_a_point_stretches_the_line_there(h: H):
    """F4 pscale: scale up a point of a curve - the line gets wider around it (the curve
    bulgier), point and neighbours stay; pscale remembers the factor."""
    t = np.linspace(0, 1, 41)
    c, k = _bow(h, np.stack([t * 4, np.zeros_like(t), np.sin(t * np.pi)], 1))
    p, ends = c.points[k].copy(), c.points[[0, -1]].copy()
    before = c.points[k - 8].copy()
    _dragged(h, c, k, scale=(np.full(3, 1.5), np.eye(3), p))
    assert np.allclose(c.points[k], p) and np.allclose(c.points[[0, -1]], ends)
    assert np.linalg.norm(c.points[k - 8] - p) > 1.15 * np.linalg.norm(before - p), "surroundings stretched"
    assert abs(_attribute(h, c, k)[4] - 1.5) < 1e-6


def test_removing_a_point_with_shift_del_soft(h: H):
    """Shift+Del removes a point of a curved line: at soft neighbours the new line continues without a kink,
    the neighbours stay."""
    from tests import core_build as ka
    sc = h.sc
    t = np.linspace(0, 1, 61)
    pts = np.stack([t * 6, np.zeros_like(t), np.sin(t * 2 * np.pi)], 1)
    pts[:, 2] += 0.8 * np.exp(-((np.arange(61) - 30) / 5.0) ** 2)  # soft bump in the middle
    oid = ka.object(h)
    lid = ka.line(h, oid, pts, plane=_floor(h), node=(0, 15, 30, 45, 60))  # three inserted (soft) points
    ka.done(h)
    c = ka.Ref(h, oid, lid)
    where = [pts[j].copy() for j in (15, 30, 45)]
    a, k, b = 15, 30, 45
    assert c.node() == [0, 15, 30, 45, 60]
    pa, pb = c.points[a].copy(), c.points[b].copy()
    h.camera([3, 0, 0], 8, [0, 1, 0.01])
    h.edit_mode("point")
    h.click(h.scr(c.points[k]))
    h.key(Qt.Key_Delete, Qt.ShiftModifier)
    c = h.curves()[0]
    assert np.allclose(c.points[a], pa) and np.allclose(c.points[b], pb), "neighbours stay"
    assert not any(np.linalg.norm(c.points[j] - where[1]) < 1e-6 for j in c.node()), "point is gone"
    assert np.linalg.norm(c.points - where[1], axis=1).min() > 0.3, "bump is gone, the line runs anew"
    for j in (a, b):  # no kink at the neighbour
        u, v = c.points[j] - c.points[j - 2], c.points[j + 2] - c.points[j]
        cos = u @ v / np.linalg.norm(u) / np.linalg.norm(v)
        assert cos > np.cos(np.radians(12)), f"kink at the neighbour {np.degrees(np.arccos(cos)):.1f}°"


def test_export_with_orient_and_pscale(h: H):
    """Sketch Brief: lines with point attributes get primvars:orient (quatf) and primvars:pscale per point."""
    import os, tempfile
    from sketch_machine import brief
    c, k = _bow(h)
    _dragged(h, c, k, rotate=(_rot_y(20), c.points[k].copy()))
    _dragged(h, c, k, scale=(np.full(3, 2.0), np.eye(3), c.points[k].copy()))
    path = os.path.join(tempfile.mkdtemp(), "scene.usda")
    brief.write_usd(h.sc, brief.analyse(h.sc), path)
    text = open(path, encoding="utf-8").read()
    assert "quatf[] primvars:orient" in text and "float[] primvars:pscale" in text
    assert " 2," in text.split("float[] primvars:pscale")[1].split("\n")[0], "pscale 2 at the point"
