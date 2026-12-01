"""Handling: double-click jumps to the object, snapping on surfaces as in free mode, frozen helper surface."""
import os
import tempfile

import numpy as np

from sketch_machine.core import move, file, read, model
from tests import core_build as ka
from tests.harness import H, expected_failure


def _square(h: H, y=0.0, x0=0.0, size=2.0):
    """Fill surface over a square of four lines in one line object. -> (object id, surface id, [Ref])"""
    oid = ka.object(h)
    pts = [np.array(p, float) for p in ([x0, y, 0], [x0 + size, y, 0], [x0 + size, y, size], [x0, y, size])]
    lids = [ka.line(h, oid, np.linspace(pts[k], pts[(k + 1) % 4], 12)) for k in range(4)]
    fid = ka.fill_surface(h, oid, lids)
    ka.done(h)
    return oid, fid, [ka.Ref(h, oid, i) for i in lids]


def _mesh(h, fid):
    o, fl = read.find(h.sc.core, fid)
    return np.asarray(read.net_world(o, fl)[0], float).copy()


def _fl(h, fid):
    return read.find(h.sc.core, fid)[1]


def _lift(h: H, curve, k, delta):
    """Drag point k of the line as in point mode (with all lines that share it) – one undo step."""
    core = h.sc.core
    o = core.objects[curve.oid]
    core.write(o.id, geo=move.points_dragged(o.geo, [(curve.id, k % len(curve.line.idx))],
                                                   push=o.transform.inv @ np.asarray(delta, float)))
    ka.done(h)


def test_helper_surface_follows_no_line(h: H):
    oid, s, lines = _square(h)
    before = _mesh(h, s)
    h.v.set_surface_aid(s, True)
    assert model.helper_surface(_fl(h, s)), "helper surface"
    _lift(h, lines[2], 0, [0, 0.7, 0])
    assert np.allclose(_mesh(h, s), before), "a boundary line pulled away does not deform the helper surface"
    h.camera([1, 0, 1], 5, [0.05, 1, 0.1])
    h.draw_mode()
    h.v._activate(s)
    h.stroke_world([np.array([0.3, 0, 0.5]), np.array([1.0, 0, 1.4]), np.array([1.7, 0, 0.6])])
    assert np.allclose(_mesh(h, s), before), "a line drawn on it does not deform the helper surface"
    h.v.set_surface_aid(s, False)
    assert not model.helper_surface(_fl(h, s))
    _lift(h, lines[0], 0, [0, -0.5, 0])
    assert np.allclose(_mesh(h, s), before), "line no longer lies on it: surface stays fixed, does not jump back"


def test_helper_surface_is_attached_to_its_lines_again(h: H):
    oid, s, lines = _square(h)
    h.v.set_surface_aid(s, True)
    h.v.set_surface_aid(s, False)
    before = _mesh(h, s)
    _lift(h, lines[2], 0, [0, 0.5, 0])
    assert _mesh(h, s)[:, 1].max() > before[:, 1].max() + 0.3, "lines in place: the surface follows its corner again"


def test_helper_surface_gizmo_moves_only_it(h: H):
    oid, s, lines = _square(h)
    h.v.set_surface_aid(s, True)
    before, line_before = _mesh(h, s), lines[0].points.copy()
    h.edit_mode("face")
    h.v.selection, h.v.edge_selection = [s], []
    h.v._changed()
    target = h.v.transform_target
    target.translate(np.array([0, 0.5, 0]))
    target.end_rigid()
    h.v._changed()
    assert np.allclose(_mesh(h, s), before + [0, 0.5, 0]), "helper surface moved"
    assert np.allclose(lines[0].points, line_before), "its lines stay put"
    path = os.path.join(tempfile.mkdtemp(), "aid.mule")
    h.save(path)
    core = file.open_scene(path)[0].core
    o, fl = read.find(core, s)
    assert model.helper_surface(fl), "saved as helper surface"
    assert np.allclose(np.asarray(read.net_world(o, fl)[0]), before + [0, 0.5, 0], atol=1e-4), "shape comes along"
    h.v.set_surface_aid(s, False)
    assert np.allclose(_mesh(h, s), before + [0, 0.5, 0]), "moved: stays fixed when switched off (does not jump back)"


def _bent_on(h, oid, s):
    """A bent line on the surface s (kink in the middle) -> Ref."""
    return ka.Ref(h, oid, ka.line(h, oid, np.vstack([np.linspace([0.5, 0, 0.5], [1.0, 0, 1.0], 8),
                                                      np.linspace([1.0, 0, 1.0], [1.5, 0, 0.5], 8)[1:]]), on_surface=s))


def test_snapping_on_surface_to_corner_of_a_line(h: H):
    """Drawing on a surface: corners in the middle of lines are snap points (as in free mode); points that are not
    attached to the surface are not."""
    oid, s, lines = _square(h)
    bent = _bent_on(h, oid, s)
    corner = bent.points[7].copy()
    assert 7 in bent.node(), "kink is a point"
    ka.line(h, oid, np.linspace([0.2, 1.5, 0.2], [0.6, 1.5, 0.6], 6))  # in the air above the surface
    ka.done(h)
    h.camera([1, 0, 1], 5, [0.05, 1, 0.1])
    h.draw_mode()
    h.v._activate(s)
    h.v._changed()
    pts = h.v._surface_snap_points()
    assert any(np.allclose(p, corner) for p in pts), "corner on the surface is a snap point"
    assert not any(abs(p[1] - 1.5) < 1e-6 for p in pts), "points above the surface are not"
    start = h.scrf(corner)
    start.setX(start.x() + 5)
    end = h.scrf(np.array([1.0, 0, 0.2]))
    n = len(h.curves())
    h.stroke([start, end])
    assert len(h.curves()) > n
    new = h.curves()[-1]
    first = new.points[0] if np.linalg.norm(new.points[0] - corner) < np.linalg.norm(new.points[-1] - corner)         else new.points[-1]
    assert np.allclose(first, corner, atol=1e-6), f"starts exactly at the corner: {first} instead of {corner}"
    k = 0 if np.allclose(new.points[0], corner) else -1
    assert (new.oid, new.pid(k)) == (bent.oid, bent.pid(7)), "the same point (connected, no second one)"


def test_snapping_at_stroke_end_on_surface(h: H):
    oid, s, lines = _square(h)
    bent = _bent_on(h, oid, s)
    ka.done(h)
    corner = bent.points[7].copy()
    h.camera([1, 0, 1], 5, [0.05, 1, 0.1])
    h.draw_mode()
    h.v._activate(s)
    h.v._changed()
    end = h.scrf(corner)
    end.setY(end.y() + 6)
    h.stroke([h.scrf(np.array([1.0, 0, 1.8])), end])
    new = h.curves()[-1]
    assert np.allclose(new.points[-1], corner, atol=1e-6), "end exactly on the corner"
    assert (new.oid, new.pid(-1)) == (bent.oid, bent.pid(7)), "connected"


def test_double_click_jumps_to_the_other_object(h: H):
    from tests import core_build as ka
    sc = h.sc
    a = ka.object(h)
    ka.line(h, a, np.linspace([0, 0, 0], [2, 0, 0], 12))
    b = ka.object(h)
    line_b = ka.Ref(h, b, ka.line(h, b, np.linspace([0, 0, 1], [2, 0, 1], 12)))
    ka.done(h)
    sc.active_object = a
    h.camera([1, 0, 0.5], 5, [0.05, 1, 0.1])
    h.edit_mode("point")
    assert h.v._active_strokes() == frozenset({a})
    h.dclick(h.scr(line_b.points[5]))
    assert sc.active_object == b, "double-click: the other object is edited"
    assert b in h.v.selection, "also selected in the outliner"
    assert b in h.v._active_strokes(), "its points appear"


# --- Welding selected points (cleanup: Cleanup / Weld) ---
def _weld_lines(h: H, *specs, same=True):
    """Create lines – in ONE object (same): welding only happens within an object (object islands). The
    object stays the same over several calls. Built on the core (tests/core_build.py); ends exactly at the same location
    are already one point. -> [core_build.Ref]"""
    from tests import core_build as ka
    out = []
    if same and getattr(h.sc, "_weld_test_oid", None) not in h.sc.core.objects:
        h.sc.__dict__["_weld_test_oid"] = ka.object(h)
    for pts in specs:
        oid = h.sc._weld_test_oid if same else ka.object(h)
        out.append(ka.Ref(h, oid, ka.line(h, oid, np.asarray(pts, float))))
    ka.done(h)
    return out


def _weld_selected(h: H, chosen, what="all"):
    h.edit_mode("point")
    h.v.selection, h.v.edge_selection, h.v.seg_selection = [], [], []
    h.v.point_selection = [("pt", c.oid, c.id, k % len(c.line.idx)) for c, k in chosen]
    h.v.ws.cleanup_global = False
    h.v.run_cleanup(what)


def _points_near(h: H, center, r=0.05):
    from tests import core_build as ka
    return ka.node_near(h, center, r)


def test_welding_connected_points_and_end(h: H):
    """Two already connected points (two lines each) and a loose end close together: one point, all lines on it
    (formerly only one line moved per point - three separate points)."""
    a, b = _weld_lines(h, np.linspace([0, 0, 0], [-1, 0, 0], 8), np.linspace([0, 0, 0], [0, -1, 0], 8))  # (connected)
    c, d = _weld_lines(h, np.linspace([0.012, 0, 0], [1, 0, 0.2], 8), np.linspace([0.012, 0, 0], [0, 1, 0.3], 8))
    e, = _weld_lines(h, np.linspace([0.006, 0.01, 0], [0.5, 1, 1], 8))
    _weld_selected(h, [(a, 0), (c, 0), (e, 0)])
    pids, knots = _points_near(h, np.array([0.006, 0, 0]))
    assert len(pids) == 1 and len(knots) == 5, f"{len(pids)} points, {len(knots)} lines on them"
    assert all(np.allclose(cc.points[k], knots[0][0].points[knots[0][1]]) for cc, k in knots), "all in one place"


def test_welding_corners_in_the_middle_of_lines(h: H):
    corner = lambda x: np.vstack([np.linspace([x - 1, -1, 0], [x, 0, 0], 8), np.linspace([x, 0, 0], [x - 1, 1, 0], 8)[1:]])
    a, b = _weld_lines(h, corner(0.0), corner(0.008))
    end, = _weld_lines(h, np.linspace([0.004, -0.008, 0.004], [0.3, -1, 0], 6))
    _weld_selected(h, [(a, 7), (b, 7), (end, 0)])
    pids, knots = _points_near(h, np.array([0.004, 0, 0]))
    assert len(pids) == 1 and len(knots) == 3, f"{len(pids)} points, {len(knots)} lines on them"


def test_welding_not_across_object_boundaries(h: H):
    """Two ends in two objects, close together and both selected: they are not connected and stay where they
    are (object islands – Felix 11.11.: no connections between objects)."""
    a, b = _weld_lines(h, np.linspace([-1, 0, 0], [0, 0, 0], 8), np.linspace([0.008, 0, 0], [1, 0, 0.3], 8), same=False)
    assert a.oid != b.oid
    _weld_selected(h, [(a, -1), (b, 0)])
    assert (a.oid, a.pid(7)) != (b.oid, b.pid(0)), "connected across the object boundary"
    assert np.allclose(a.points[-1], [0, 0, 0]) and np.allclose(b.points[0], [0.008, 0, 0]), "ends were moved"
    # … whole lines selected (cleanup without point selection): likewise
    h.edit_mode("edge")
    h.v.point_selection = []
    h.v.edge_selection = [("line", c.oid, c.id) for c in (a, b)]
    h.v.run_cleanup("all")
    assert (a.oid, a.pid(7)) != (b.oid, b.pid(0)) and np.allclose(b.points[0], [0.008, 0, 0])


def test_welding_leaves_unselected_ends_alone(h: H):
    a, b, c = _weld_lines(h, np.linspace([-1, 0, 0], [0, 0, 0], 8), np.linspace([0.008, 0, 0], [1, 0, 0.3], 8),
                          np.linspace([1.005, 0, 0.3], [2, 0, 0], 8))
    _weld_selected(h, [(a, -1), (b, 0)])
    assert a.pid(7) == b.pid(0), "selected ends connected"
    assert b.pid(7) != c.pid(0), "other end of b (not selected) stays loose"
    assert np.allclose(c.points[0], [1.005, 0, 0.3])
