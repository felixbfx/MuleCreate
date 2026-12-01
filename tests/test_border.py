"""Strokes at the surface border (the artist's topo-problem-z_shape): a stroke on a surface that touches its border or
briefly slips over the edge onto the neighbouring surface is split at the border – every line lies entirely on one
surface and never hangs on the border in the middle; a short slip is dropped, a longer piece becomes a line of the
neighbouring surface. A new stroke never moves existing lines. Applies equally to fill and curve surfaces."""
import numpy as np

from sketch_machine.core import read, draw
from sketch_machine.vp.snapping import _point_mesh_distance
from tests import core_build as ka
from tests.harness import H, line
from tests.test_loft import _size


def _poly_dist(pts, poly):
    """Largest distance of the points pts to the polyline poly."""
    a, ab = poly[:-1], np.diff(poly, axis=0)
    t = np.clip(np.einsum("pij,ij->pi", pts[:, None] - a[None], ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-18), 0, 1)
    return float(np.linalg.norm(a[None] + t[..., None] * ab[None] - pts[:, None], axis=2).min(axis=1).max())


def _body(h: H, top_kind):
    """Top surface (L-shaped fill surface or square curve surface, y = 0) with a wall at the front edge z = 0
    (curve surface going down, shared border line), all in one line object. -> (top surface id, wall id, all lines)"""
    h.new_scene()
    oid = ka.object(h)
    if top_kind == "fill":
        P = [[0, 0, 0], [6, 0, 0], [6, 0, 2], [2, 0, 2], [2, 0, 6], [0, 0, 6]]
    else:
        P = [[0, 0, 0], [6, 0, 0], [6, 0, 4], [0, 0, 4]]
    P = [np.array(p, float) for p in P]
    top_lines = [ka.line(h, oid, line(a, b, 25)) for a, b in zip(P, P[1:] + P[:1])]
    wall_lines = [top_lines[0]] + [ka.line(h, oid, line(np.array(a, float), np.array(b, float), 13)) for a, b in
                                   (([6, 0, 0], [6, -2, 0]), ([6, -2, 0], [0, -2, 0]), ([0, -2, 0], [0, 0, 0]))]
    top = ka.fill_surface(h, oid, top_lines) if top_kind == "fill" else ka.curve_surface(h, oid, top_lines)
    wall = ka.curve_surface(h, oid, wall_lines)
    ka.done(h)
    return top, wall, [ka.Ref(h, oid, i) for i in top_lines + wall_lines[1:]]


def _draw_z(h: H, top, tip_y):
    """Zigzag stroke on the top surface with the mouse: from inside to the front edge (tip at y = tip_y: < 0 means over
    the edge onto the wall), briefly back, onward, end inside. -> new lines"""
    h.draw_mode()
    h.v._activate(top)
    h.camera([3.0, -0.5, 1.0], 9.0, [0.0, 0.7, -0.7])  # in front of the wall, from obliquely above
    pts = [[2.6, 0, 1.7], [3.0, 0, 0.9], [3.4, 0, 0.05]]
    pts += [[3.5, tip_y, 0.0]] if tip_y < 0 else [[3.5, 0, 0.0 if tip_y == 0 else 0.1]]
    pts += [[3.6, 0, 0.6], [3.9, 0, 0.4], [4.4, 0, 1.0]]
    world = []
    for a, b in zip(pts[:-1], pts[1:]):
        for t in np.linspace(0, 1, 8)[:-1]:
            world.append(np.array(a) + t * (np.array(b) - np.array(a)))
    world.append(np.array(pts[-1], float))
    before = {c.id for c in h.curves()}
    h.stroke_world(np.array(world, float))
    return [c for c in h.curves() if c.id not in before and not read.is_paint(c.line)]


def _check(h: H, top, wall, existing, new):
    core = h.sc.core
    for c, before in existing:  # same shape (an inserted connection point lies on it)
        d = max(_poly_dist(c.points, before), _poly_dist(before, c.points))
        assert d < 1e-9, f"existing line {c.id} moved ({d:.2g})"
    for c in new:
        fid = read.plane(c.line)
        assert fid in (top, wall), f"line {c.id} belongs to none of the surfaces"
        o, fl = read.find(core, fid)
        assert o.id == c.oid
        verts, tris = (np.asarray(x) for x in read.net_world(o, fl)[:2])
        off = max(_point_mesh_distance(p, verts, tris) for p in c.points) / _size(verts)
        assert off < 0.005, f"line {c.id} runs {off:.1%} beside its surface ({fl.name})"
        border_rows = {int(r) for i in read.outlines(fl, o.geo) for r in o.geo.line(i).idx}
        inner = [k for k in range(1, len(c.line.idx) - 1) if int(c.line.idx[k]) in border_rows]
        assert not inner, f"line {c.id} hangs on the border in the middle (point {inner})"


def _run(h: H, kind, tip_y, expect):
    top, wall, lines = _body(h, kind)
    existing = [(c, c.points.copy()) for c in lines]
    new = _draw_z(h, top, tip_y)
    _check(h, top, wall, existing, new)
    on_top = sum(read.plane(c.line) == top for c in new)
    on_wall = sum(read.plane(c.line) == wall for c in new)
    assert (on_top, on_wall) == expect, f"{kind}, tip {tip_y}: {on_top} lines on top, {on_wall} on the wall, expected {expect}"


def test_z_stroke_stays_before_the_edge(h: H):
    for kind in ("fill", "patch"):
        _run(h, kind, 0.1, (1, 0))


def test_z_stroke_touches_the_edge(h: H):
    """Tip exactly on the edge: two lines, split at the border point (no line hangs on the border in the middle)."""
    for kind in ("fill", "patch"):
        _run(h, kind, 0.0, (2, 0))


def test_z_stroke_slips_briefly_over_the_edge(h: H):
    """Tip just over the edge: the slip is dropped, two lines remain on top, both end at the border."""
    for kind in ("fill", "patch"):
        _run(h, kind, -0.04, (2, 0))


def test_z_stroke_runs_onto_the_wall(h: H):
    """Tip clearly on the wall: the piece there becomes a line of the wall, two lines on top."""
    for kind in ("fill", "patch"):
        _run(h, kind, -0.6, (2, 1))


def test_crossing_does_not_move_existing_line(h: H):
    """A new stroke crosses an existing line (just beside it, within tolerance): the shared point lies
    on the existing line, it stays as it was – the new stroke comes to it (core/draw.crossed)."""
    oid = ka.object(h)
    old = ka.Ref(h, oid, ka.line(h, oid, line([0, 0, 0], [4, 0, 0], 41)))
    new = ka.Ref(h, oid, ka.line(h, oid, line([2.03, 0.004, -1], [2.0, 0.004, 1], 21)))
    before = old.points.copy()
    core = h.sc.core
    geo, n = draw.crossed(core.objects[oid].geo, new.id, old.id, 0.01)
    assert n == 1
    core.write(oid, geo=geo)
    ka.done(h)
    shared = set(old.line.idx.tolist()) & set(new.line.idx.tolist())
    assert len(shared) == 1
    k = next(j for j in range(len(old.line.idx)) if old.pid(j) in shared)
    pts = old.points
    seg = np.linalg.norm(np.cross(pts[k] - before[0], before[-1] - before[0])) / np.linalg.norm(before[-1] - before[0])
    assert seg < 1e-9, "crossing point lies on the existing line (it stays straight)"
    assert np.allclose(np.delete(pts, k, axis=0)[[0, -1]], before[[0, -1]])
