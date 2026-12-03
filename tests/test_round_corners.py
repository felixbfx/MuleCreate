"""Rounding (Ctrl+B) on the core (core/bevel.py): an outline corner of a fill surface – the surface follows the arc,
as if a point had been inserted and the line rounded by hand; trimmed ends end the connection; a corner at the seam of
a closed line keeps what hangs at its other corners; edges and corners where three lines meet (a box) get the edge
bevel, with a surface on the rounding where surfaces adjoin."""
import itertools

import numpy as np
from PySide6.QtCore import QPointF, Qt

from tests import core_build as ka
from tests.harness import H, line
from tests.test_loft import _size
from sketch_machine.core import bevel as ab
from sketch_machine.core import move, read
from sketch_machine.core import fill_surface as ff
from sketch_machine.core import curve_surface as kf
from sketch_machine.core.model import Geo, Scene, with_line
from sketch_machine.vp.snapping import _point_mesh_distance

# Z in plan view (x, z): upper bar, diagonal, lower bar
Z = [[0, 0], [6, 0], [6, 1.5], [2.5, 4.5], [6, 4.5], [6, 6], [0, 6], [0, 4.5], [3.5, 1.5], [0, 1.5]]
UP, DOWN = 2, 7  # raise the diagonal at top right, lower it at bottom left (outline line k: Z[k] -> Z[k+1])


def _z_fill(h: H, bent=False):
    """Flat Z fill surface (y = 0) on the core -> (object id, surface id, [outline line ids])."""
    h.new_scene()
    oid = ka.object(h)
    P = [np.array([x, 0.0, z]) for x, z in Z]
    lids = [ka.line(h, oid, line(a, b, 31)) for a, b in zip(P, P[1:] + P[:1])]
    fid = ka.fill_surface(h, oid, lids)
    if bent:
        core = h.sc.core
        for k, amount in ((UP, 0.8), (DOWN, -1.1)):
            o = core.objects[oid]
            core.write(oid, geo=move.points_dragged(o.geo, [(lids[k], 15)], push=np.array([0, amount, 0]),
                                                          mode="soft"))
    ka.done(h)
    h.camera([3, 0, 3], 13.0, [0.0, 1.0, 0.15])  # from above
    return oid, fid, lids


def _loop(o, fl):
    return np.vstack(ff.outline(fl, o.geo)) @ o.transform.a.T + o.transform.t


def _check_follows(o, fl, arc, corner):
    verts, tris = read.net_world(o, fl)[:2]
    size = _size(verts)
    loop = _loop(o, fl)
    assert min(np.linalg.norm(loop - corner, axis=1)) > 0.02 * size, "surface still has the sharp corner"
    pts = o.world()[arc.idx]
    on_rim = max(min(np.linalg.norm(loop - p, axis=1)) for p in pts)
    assert on_rim < 1e-6 * size, f"outline of the surface runs {on_rim:.3f} beside the arc"
    off = max(_point_mesh_distance(p, verts, tris) for p in pts) / size
    assert off < 0.01, f"arc {off:.1%} beside the surface"


def test_rounding_an_outline_corner(h: H):
    for bent in (False, True):
        oid, fid, lines = _z_fill(h, bent)
        core = h.sc.core
        corner = core.objects[oid].world()[core.objects[oid].geo.line(lines[1]).idx[0]].copy()  # line 0 meets line 1
        before = {ln.id for ln in core.objects[oid].geo.lines}
        h.edit_mode("point")
        h.click(h.scr(corner))
        steps = len(core._undo)  # (the click on the corner is an undo step of its own)
        assert h.v.point_selection, "corner selected"
        h.key(Qt.Key_B, Qt.ControlModifier)
        assert h.v._mode == "bevel"
        p0 = h.scrf(corner)
        h.move(QPointF(p0.x() - 60, p0.y()))
        h.click(QPointF(p0.x() - 60, p0.y()).toPoint())
        h.grab()
        assert len(core._undo) == steps + 1 and not core._open, "the rounding: one undo step"
        o = core.objects[oid]
        new = [ln for ln in o.geo.lines if ln.id not in before]
        assert len(new) == 1, f"one arc expected, {len(new)} new lines"
        arc = new[0]
        _check_follows(o, o.surface(fid), arc, corner)
        o.geo.check(strict=True)
        # the surface keeps following its outline (it is not frozen)
        mesh0 = read.net_world(o, o.surface(fid))[0].copy()
        core.write(oid, geo=move.points_dragged(o.geo, [(lines[5], 15)], push=np.array([0, 0.6, 0]),
                                                      mode="soft"))
        core.step()
        o = core.objects[oid]
        verts = read.net_world(o, o.surface(fid))[0]
        assert verts.shape != mesh0.shape or np.abs(verts - mesh0).max() > 0.1, "surface no longer follows the outline"
        _check_follows(o, o.surface(fid), o.geo.line(arc.id), corner)
        # Ctrl+Z twice (the drag, then the rounding): corner and surface as before
        h.key(Qt.Key_Z, Qt.ControlModifier)
        h.key(Qt.Key_Z, Qt.ControlModifier)
        o = core.objects[oid]
        loop = _loop(o, o.surface(fid))
        assert min(np.linalg.norm(loop - corner, axis=1)) < 1e-6, "after undo the corner is sharp again"


def test_esc_leaves_nothing(h: H):
    oid, fid, lines = _z_fill(h)
    core = h.sc.core
    corner = core.objects[oid].world()[core.objects[oid].geo.line(lines[1]).idx[0]].copy()
    h.edit_mode("point")
    h.click(h.scr(corner))
    geo0, rev = core.objects[oid].geo, len(core._undo)
    h.key(Qt.Key_B, Qt.ControlModifier)
    p0 = h.scrf(corner)
    h.move(QPointF(p0.x() - 60, p0.y()))
    assert core.objects[oid].geo is not geo0, "the rounding shows while dragging"
    h.key(Qt.Key_F)
    assert h.v._bevel["flat"], "F: straight chamfer"
    h.key(Qt.Key_Escape)
    assert h.v._mode is None and core.objects[oid].geo is geo0 and len(core._undo) == rev and not core._open


def _round(geo, rows=(), edges=(), d=0.5, flat=False, surfaces=()):
    sz = Scene()
    counter = iter(range(1000, 2000))
    _g, p = ab.plan(geo, rows, edges)
    return ab.bevelled(geo, surfaces, p, d, flat, lambda: next(counter), lambda: "Rundung") + (p, sz)


def test_bevel_ends_the_connection_at_the_trimmed_ends(h: H):
    """Rounding shortens both line ends – the corner point disappears, the connection ends there."""
    for n, d in ((12, 0.5), (12, 0.1), (2, 0.5), (3, 0.5)):
        g = with_line(Geo(), 1, line([0, 0, 0], [2, 0, 0], n))
        g = with_line(g, 2, line([2, 0, 0], [2, 0, 2], n), users={0: int(g.line(1).idx[-1])})
        row = int(g.line(1).idx[-1])
        geo, _fl, new_items, _m, p, _sz = _round(g, [row], d=d)
        a, b = geo.line(1), geo.line(2)
        assert np.allclose(geo.P[a.idx[-1]], [2.0 - d, 0, 0]) and np.allclose(geo.P[b.idx[0]], [2.0, 0, d]), (n, d)
        assert a.idx[-1] != b.idx[0], "the trimmed ends are no longer one point"
        arc = geo.line(new_items[0])
        assert {int(arc.idx[0]), int(arc.idx[-1])} == {int(a.idx[-1]), int(b.idx[0])}, "the arc connects the new ends"
        geo.check(strict=True)


def test_bevel_at_the_seam_keeps_attached_lines_at_their_corners(h: H):
    """Rounding the seam corner of a closed line moves the seam – lines attached at its other corners stay there."""
    corners = [np.array(p, float) for p in ([0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2], [0, 0, 0])]
    pts = np.vstack([np.linspace(p, q, 11)[:-1] for p, q in zip(corners[:-1], corners[1:])] + [corners[-1][None]])
    g = with_line(Geo(), 1, pts, node=(0, 10, 20, 30, 40))
    ring = g.line(1)
    g = with_line(g, 2, line([2, 0, 0], [4, 1, -1], 12), users={0: int(ring.idx[10])})
    g = with_line(g, 3, line([0, 0, 2], [-2, 1, 3], 12), users={0: int(ring.idx[30])})
    geo, _fl, _new, _m, _p, _sz = _round(g, [int(ring.idx[0])], d=0.3)
    ring, a, b = geo.line(1), geo.line(2), geo.line(3)
    assert ring.closed, "the ring stays closed"
    assert np.allclose(geo.P[a.idx[0]], [2, 0, 0]) and np.allclose(geo.P[b.idx[0]], [0, 0, 2])
    assert int(a.idx[0]) in ring.idx and int(b.idx[0]) in ring.idx, "attached lines hang at their corners"
    assert min(np.linalg.norm(geo.points(ring) - [0, 0, 0], axis=1)) > 0.1, "the seam corner is round"
    geo.check(strict=True)


def _box(h: H, faces=()):
    """Unit cube of twelve connected edges on the core -> (object id, {corner bits: row}, {(bits, bits): line id},
    [surface ids]). faces: [(axis, value)] – a fill surface on that side."""
    h.new_scene()
    oid = ka.object(h)
    pt = lambda c: np.array(c, float)
    corners = list(itertools.product((0, 1), repeat=3))
    edges = {}
    for a, b in itertools.combinations(corners, 2):
        if sum(x != y for x, y in zip(a, b)) == 1:
            edges[(a, b)] = ka.line(h, oid, np.linspace(pt(a), pt(b), 11))
    fids = []
    for axis, value in faces:
        side = [lid for (a, b), lid in edges.items() if a[axis] == value and b[axis] == value]
        fids.append(ka.fill_surface(h, oid, side))
    ka.done(h)
    o = h.sc.core.objects[oid]
    rows = {}
    for (a, b), lid in edges.items():
        ln = o.geo.line(lid)
        rows[a], rows[b] = int(ln.idx[0]), int(ln.idx[-1])
    return oid, rows, edges, fids


def test_box_edge_bevel(h: H):
    """An edge of a box (three lines at each end): two new edges in the adjoining sides, an arc at each end, the four
    neighbours shortened; both side surfaces follow the new edges, and the rounding gets its own surface."""
    oid, rows, edges, fids = _box(h, faces=((1, 0), (2, 0)))  # y = 0 and z = 0: they meet at the edge along x
    e = edges[((0, 0, 0), (1, 0, 0))]
    h.camera([0.5, 0.5, 0.5], 5, [0.4, 0.6, 0.7])
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, e)]
    h.v._changed()
    core = h.sc.core
    h.v.start_bevel()
    assert h.v._mode == "bevel" and h.v._bevel["count"] == 1, "one edge"
    h.v._bevel["size"] = 0.2
    h.v._bevel_write()
    h.v._finish_bevel(True)
    o = core.objects[oid]
    assert o.geo.line(e) is None, "the edge is replaced"
    assert len(o.geo.lines) == 12 - 1 + 4, f"{len(o.geo.lines)} lines (two edges and two arcs instead of one)"
    o.geo.check(strict=True)
    for fid in fids:
        fl = o.surface(fid)
        assert e not in kf.border_ids(fl) and read.net_world(o, fl) is not None, f"{fl.name} follows the new edge"
    round = [fl for fl in o.surfaces if fl.id not in fids]
    assert len(round) == 1 and round[0].kind == kf.KIND and read.net_world(o, round[0]) is not None, "surface on the rounding"
    w = o.world()
    assert min(np.linalg.norm(w - [0, 0, 0], axis=1)) > 0.05, "the corner at the origin is gone (three-way corner)"


def test_box_corner_bevel(h: H):
    """A selected corner of the box: its three lines shortened, the neighbours each connected with an arc; with three
    surfaces at the corner a fill surface in the corner."""
    oid, rows, edges, fids = _box(h, faces=((0, 0), (1, 0), (2, 0)))
    o = h.sc.core.objects[oid]
    g, surfaces, new_items, made, p, _sz = _round(o.geo, [rows[(0, 0, 0)]], d=0.25, surfaces=o.surfaces)
    assert len(p.stars) == 1 and len(new_items) == 3 and made == 1, (len(p.stars), len(new_items), made)
    g.check(strict=True)
    for fid in fids:
        fl = next(f for f in surfaces if f.id == fid)
        assert sum(1 for i in new_items if i in kf.border_ids(fl)) == 1, f"{fl.name}: the arc belongs to its outline"
