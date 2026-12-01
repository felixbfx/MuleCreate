"""Topology rule: at most one line of the same shape between two points. The artist's L-wall from the harbor test
09.11.: each leg extruded individually -> before, a doubled vertical line at the corner. On the core: a knot of the
copy that lies exactly on a knot of another line IS that point, and a connecting line that already stands there is
reused (core/extrude.py)."""
import numpy as np

from tests import core_build as ka
from tests.harness import H
from tests.test_extrude import _extrude, _select_lines
from sketch_machine.core import move, read


def _corner_scene(h):
    """Two connected legs of an L on the ground -> (object id, a, b)."""
    h.new_scene()
    oid = ka.object(h)
    a = ka.line(h, oid, np.linspace([0, 0, 0], [1, 0, 0], 20))
    b = ka.line(h, oid, np.linspace([1, 0, 0], [1, 1, 0], 20))
    ka.done(h)
    o = h.sc.core.objects[oid]
    assert o.geo.line(a).idx[-1] == o.geo.line(b).idx[0], "bottom corner connected"
    return oid, a, b


def _vertical_at(h, oid, xy):
    o = h.sc.core.objects[oid]
    w = o.world()
    return [ln for ln in o.geo.lines if np.allclose(w[ln.idx[0]][:2], xy, atol=1e-3)
            and np.allclose(w[ln.idx[-1]][:2], xy, atol=1e-3) and abs(w[ln.idx[0]][2] - w[ln.idx[-1]][2]) > 0.5]


def _per_leg(h, oid, a, b):
    _select_lines(h, oid, [a])
    _extrude(h, axis="z")
    _select_lines(h, oid, [b])
    _extrude(h, axis="z")


def test_l_wall_extruded_per_leg_no_double_line(h: H):
    oid, a, b = _corner_scene(h)
    _per_leg(h, oid, a, b)
    vert = _vertical_at(h, oid, [1, 0])
    assert len(vert) == 1, f"{len(vert)} vertical lines at the corner instead of one"
    o = h.sc.core.objects[oid]
    w = o.world()
    tops = [ln for ln in o.geo.lines if abs(w[ln.idx[0]][2] - 1) < 1e-6 and abs(w[ln.idx[-1]][2] - 1) < 1e-6]
    corner_rows = {int(ln.idx[k]) for ln in tops for k in (0, -1) if np.allclose(w[ln.idx[k]], [1, 0, 1], atol=1e-6)}
    assert len(corner_rows) == 1, f"top corner not connected: {corner_rows}"
    o.geo.check(strict=True)


def test_surfaces_follow_after_merging(h: H):
    """Both walls hang on the one corner line: they follow it when it bulges."""
    oid, a, b = _corner_scene(h)
    _per_leg(h, oid, a, b)
    core = h.sc.core
    o = core.objects[oid]
    walls = list(o.surfaces)
    assert len(walls) >= 2, f"{len(walls)} walls"
    vert = _vertical_at(h, oid, [1, 0])[0]
    before = [read.net_world(o, fl)[0].copy() for fl in walls]
    core.write(oid, geo=move.points_dragged(o.geo, pieces=[(vert.id, 0, len(vert.idx) - 1)],
                                                  push=np.array([0.2, -0.2, 0]), mode="soft"))
    core.step()
    o = core.objects[oid]
    after = [read.net_world(o, o.surface(fl.id))[0] for fl in walls]
    moved = [float(np.abs(x - y).max()) if x.shape == y.shape else 1.0 for x, y in zip(after, before)]
    assert all(m > 1e-3 for m in moved), f"not every wall follows the shared corner line: {moved}"


def test_existing_foreign_lines_stay(h: H):
    """Only the extrusion's own lines are merged – an existing duplicate line stays untouched."""
    oid, a, b = _corner_scene(h)
    dup = ka.line(h, oid, np.linspace([1, 1, 0], [1, 1, 1], 20), connect=False)
    dup2 = ka.line(h, oid, np.linspace([1, 1, 0], [1, 1, 1], 20), connect=False)
    ka.done(h)
    n = len(h.sc.core.objects[oid].geo.lines)
    _select_lines(h, oid, [a])
    _extrude(h, axis="z")
    o = h.sc.core.objects[oid]
    assert o.geo.line(dup) is not None and o.geo.line(dup2) is not None and len(o.geo.lines) > n


def test_removing_duplicate_lines_reattaches_surface(h: H):
    """\"Remove duplicate lines\": a different point count also counts as duplicate; if the border line of a surface is
    removed, the surface follows the kept line."""
    h.new_scene()
    oid = ka.object(h)
    dup = ka.line(h, oid, np.linspace([0, 0, 0], [1, 0, 0], 13), connect=False)  # on the bottom border, first
    edge = [ka.line(h, oid, np.linspace(p, q, 20)) for p, q in (([0, 0, 0], [1, 0, 0]), ([1, 0, 0], [1, 0, 1]),
                                                                  ([1, 0, 1], [0, 0, 1]), ([0, 0, 1], [0, 0, 0]))]
    fid = ka.curve_surface(h, oid, edge)
    ka.done(h)
    v = h.v
    h.edit_mode("edge")
    v.edge_selection = [("line", oid, lid) for lid in [dup] + edge]
    v._changed()
    v.run_cleanup("duplicates")
    o = h.sc.core.objects[oid]
    assert o.geo.line(dup) is not None and o.geo.line(edge[0]) is None, "the first one stays, the duplicate goes"
    assert dup in [i for e in o.surface(fid).border for i in (e if isinstance(e, tuple) else (e,))], \
        "the surface names the kept line"
    before = read.net_world(o, o.surface(fid))[0].copy()
    core = h.sc.core
    core.write(oid, geo=move.points_dragged(o.geo, [(dup, 6)], push=np.array([0, 0.3, 0]), mode="soft"))
    core.step()
    o = core.objects[oid]
    after = read.net_world(o, o.surface(fid))[0]
    assert after.shape != before.shape or float(np.abs(after - before).max()) > 1e-3, "surface follows the kept line"
