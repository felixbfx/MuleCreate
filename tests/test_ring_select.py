"""Double-click ring in edit mode (Felix 11.12.): after deleting a surface, drawing new segments and filling, the ring
must be complete - with the clicked segment; and the side of the line the double-click lies on decides which of the
two neighbouring rings is meant (tendency). Real mouse double-clicks over the viewport."""
import time

import numpy as np
from PySide6.QtCore import QPoint

from sketch_machine.core import read
from sketch_machine.core.tool import node as node_from
from tests import core_build as ka
from tests.harness import H, Qt, line


def _poly(*corners, step=0.5):
    """Polyline through the corners, a point every step (corners shared)."""
    out = [line(p, q, int(round(np.linalg.norm(np.subtract(q, p)) / step)) + 1)[:-1]
           for p, q in zip(corners[:-1], corners[1:])]
    return np.vstack(out + [np.asarray(corners[-1:], float)])


def _selected_pieces(h):
    """{(object id, line id, a, b)} of the selected edges, split into node-to-node pieces."""
    core = h.sc.core
    out = set()
    for r in h.v.edge_selection:
        ks = node_from(core.objects[r[1]].geo.line(r[2]))
        out |= {(r[1], r[2], a, b) for a, b in zip(ks[:-1], ks[1:])}
    out |= {(r[1], r[2], r[3], r[4]) for r in h.v.seg_selection}
    return out


def _ring(h):
    """(length, closed?, world points of all selected pieces) of the selection."""
    core = h.sc.core
    length, ends, pts = 0.0, {}, []
    for oid, lid, a, b in _selected_pieces(h):
        o = core.objects[oid]
        ln = o.geo.line(lid)
        p = read.points(o, ln)[a:b + 1]
        length += float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())
        pts.append(p)
        for k in (a, b):
            row = int(ln.idx[k])
            ends[row] = ends.get(row, 0) + 1
    return length, bool(ends) and all(v == 2 for v in ends.values()), (np.vstack(pts) if pts else np.zeros((0, 3)))


def _drawn_length(h, oid):
    """Total length of the lines of the object."""
    o = h.sc.core.objects[oid]
    return sum(float(np.linalg.norm(np.diff(read.points(o, ln), axis=0), axis=1).sum()) for ln in o.geo.lines)


def _beside(h, point, towards, px=2.0):
    """Screen position px pixels beside the world point, in the direction of the world point towards."""
    a, b = h.v.project(np.array([point, towards], float))[0]
    d = (b - a) / max(float(np.linalg.norm(b - a)), 1e-9)
    q = a + px * d
    return QPoint(int(round(q[0])), int(round(q[1])))


def _drawn(h, oid, pts, ends):
    """A stroke as the pen puts it down (core/draw.stroke): ends = per end None or (place, line it snapped to)."""
    from sketch_machine.core import draw as zn
    core = h.sc.core
    lid = core.new_id()
    geo, report = zn.stroke(core.objects[oid].geo, lid, pts, ka.WIDTH, ends=ends)
    assert report is not None
    core.write(oid, geo=geo)
    return lid


def _house_wall(h):
    """The case from the recording 09.12. (farm, terrain): a surface that came as ONE closed line with corners (as
    from a template/rectangle), the surface deleted, a new dividing line drawn in two strokes (joined end to end in
    the middle). -> (object id, ids of the two divider strokes)."""
    oid = ka.object(h)
    outline = ka.line(h, oid, _poly([0, 0, 0], [5, 0, 0], [5, 0, 2], [0, 0, 2], [0, 0, 0]))
    fid = ka.fill_surface(h, oid, [outline])
    ka.done(h)
    h.camera([2.5, 0, 1], 9, [0.0, 1.0, 0.02])
    h.edit_mode("face")
    h.v._apply_selection([fid], (), "replace")
    h.key(Qt.Key_Delete)  # delete the surface (its outline stays)
    assert not h.sc.core.objects[oid].surfaces, "surface deleted"
    # new segments, as drawn with the pen: the outer ends snap onto the outline (knot inserted there), the inner
    # ends meet
    lower = _drawn(h, oid, line([2, 0, 0], [2, 0, 1], 9), ends=((np.array([2.0, 0, 0]), outline), None))
    upper = _drawn(h, oid, line([2, 0, 1], [2, 0, 2], 9), ends=(None, (np.array([2.0, 0, 2]), outline)))
    ka.done(h)
    h.edit_mode("edge")
    h.v._apply_selection((), (), "replace")
    return oid, lower, upper


def test_ring_complete_after_delete_redraw_fill(h: H):
    """Double-click beside the new segment: the whole ring on that side (also the part of the old outline that runs
    round its corner), F fills it without a bridge; then the ring on the other side, beside the filled surface - complete
    as well, with the clicked segment."""
    oid, lower, upper = _house_wall(h)
    drawn = _drawn_length(h, oid)
    h.dclick(_beside(h, [2, 0, 0.5], [1, 0, 0.5]))  # left of the lower divider stroke
    length, closed, pts = _ring(h)
    clicked = {r[2] for r in h.v.edge_selection} | {r[2] for r in h.v.seg_selection}
    assert lower in clicked, f"the clicked segment belongs to the ring ({sorted(clicked)})"
    assert closed and abs(length - 8.0) < 1e-6, f"left ring complete: length {length:.3f} of 8, closed {closed}"
    assert pts[:, 0].max() < 2 + 1e-6, f"only the left part (x up to {pts[:, 0].max():.2f})"
    h.key(Qt.Key_F)
    o = h.sc.core.objects[oid]
    assert len(o.surfaces) == 1, f"one fill surface ({len(o.surfaces)})"
    added = _drawn_length(h, oid) - drawn
    assert abs(added) < 1e-6, f"F only splits the outline, no bridge over a gap ({added:.3f} m of line more)"
    h.v._apply_selection((), (), "replace")
    h.dclick(_beside(h, [2, 0, 1.5], [3, 0, 1.5]))  # right of the upper divider stroke, beside the filled surface
    length, closed, pts = _ring(h)
    assert closed and abs(length - 10.0) < 1e-6, f"right ring complete: length {length:.3f} of 10, closed {closed}"
    assert pts[:, 0].min() > 2 - 1e-6, f"only the right part (x from {pts[:, 0].min():.2f})"
    return "rings 8 + 10"


def test_ring_tendency_left_right(h: H):
    """Two rings side by side (left narrow, right wide), shared middle line: a double-click slightly left of it selects
    the left ring, slightly right the right one - not always the shorter one. Again on the same side: the next ring."""
    oid = ka.object(h)
    for p, q in (([0, 0, 0], [2, 0, 0]), ([2, 0, 0], [5, 0, 0]), ([0, 0, 2], [2, 0, 2]), ([2, 0, 2], [5, 0, 2]),
                 ([0, 0, 0], [0, 0, 2]), ([5, 0, 0], [5, 0, 2])):
        ka.line(h, oid, line(p, q, 9))
    middle = ka.line(h, oid, line([2, 0, 0], [2, 0, 2], 9))
    ka.done(h)
    h.camera([2.5, 0, 1], 9, [0.0, 1.0, 0.02])
    h.edit_mode("edge")
    h.dclick(_beside(h, [2, 0, 1], [3, 0, 1]))
    length, closed, pts = _ring(h)
    assert closed and abs(length - 10.0) < 1e-6 and pts[:, 0].min() > 2 - 1e-6, \
        f"right of the line: the right ring (length {length:.2f}, x from {pts[:, 0].min():.2f})"
    h.v._apply_selection((), (), "replace")
    h.dclick(_beside(h, [2, 0, 1], [1, 0, 1]))
    length, closed, pts = _ring(h)
    assert closed and abs(length - 8.0) < 1e-6 and pts[:, 0].max() < 2 + 1e-6, \
        f"left of the line: the left ring (length {length:.2f}, x up to {pts[:, 0].max():.2f})"
    assert middle in {r[2] for r in h.v.edge_selection}
    h.dclick(_beside(h, [2, 0, 1], [1, 0, 1]))  # again on the same side: the next ring (the other one)
    length, closed, _pts = _ring(h)
    assert closed and abs(length - 10.0) < 1e-6, f"double-click again: the next ring (length {length:.2f})"


def test_ring_ignores_line_lying_on_top(h: H):
    """A second line lying exactly on an edge (e.g. a bridge from an earlier fill, farm 09.12.: Millhouse, Main_Barn)
    does not make a "ring" of two edges on top of each other - the double-click on it gives the real ring."""
    oid = ka.object(h)
    corners = [[0, 0, 0], [3, 0, 0], [3, 0, 2], [0, 0, 2], [0, 0, 0]]
    for p, q in zip(corners[:-1], corners[1:]):
        ka.line(h, oid, line(p, q, 9))
    twin = ka.line(h, oid, line([0, 0, 0], [3, 0, 0], 2))  # straight duplicate of the bottom edge
    ka.done(h)
    h.camera([1.5, 0, 1], 7, [0.0, 1.0, 0.02])
    h.edit_mode("edge")
    h.dclick(_beside(h, [1.5, 0, 0], [1.5, 0, 1]))
    length, closed, _pts = _ring(h)
    picked = {r[2] for r in h.v.edge_selection}
    assert closed and abs(length - 10.0) < 1e-6, f"the square (length {length:.2f}, lines {sorted(picked)}, twin {twin})"


def _grid_net(h, oid, x0, n, cell):
    """n x n cells of the size cell in the plane y = 0 from (x0, 0), every cell edge its own line."""
    for i in range(n + 1):
        for j in range(n):
            ka.line(h, oid, line([x0 + i * cell, 0, j * cell], [x0 + i * cell, 0, (j + 1) * cell], 3))
            ka.line(h, oid, line([x0 + j * cell, 0, i * cell], [x0 + (j + 1) * cell, 0, i * cell], 3))


def _picked(h):
    return sorted(_selected_pieces(h))


def test_ring_search_independent_of_speed(h: H):
    """Review 11.12.: the ring search stopped after 0.3 s - on a slow computer another ring came. Left of the clicked
    line a grid (many short rings), right of it one large ring: the double-click right of the line must give the large
    ring, the same with an artificially slowed search."""
    from sketch_machine import fill
    oid = ka.object(h)
    _grid_net(h, oid, 0.0, 3, 2 / 3)
    for p, q in (([2, 0, 0], [12, 0, 0]), ([12, 0, 0], [12, 0, 2]), ([12, 0, 2], [2, 0, 2])):
        ka.line(h, oid, line(p, q, 9))
    ka.done(h)
    h.camera([6, 0, 1], 16, [0.0, 1.0, 0.02])
    h.edit_mode("edge")
    click = _beside(h, [2, 0, 1], [3, 0, 1])
    h.dclick(click)
    fast = _picked(h)
    length, closed, pts = _ring(h)
    assert closed and abs(length - 24.0) < 1e-6 and pts[:, 0].min() > 2 - 1e-6, \
        f"right of the line: the large ring (length {length:.2f}, x from {pts[:, 0].min():.2f})"
    original = fill.cycles_by_length

    def slow(*args, **kw):
        for cycle in original(*args, **kw):
            time.sleep(0.02)
            yield cycle
    fill.cycles_by_length = slow
    try:
        h.v._apply_selection((), (), "replace")
        h.v._fill_last = (None, 0)
        h.dclick(click)
    finally:
        fill.cycles_by_length = original
    length, _closed, _pts = _ring(h)
    assert _picked(h) == fast, f"slowed search: another ring (length {length:.2f} instead of 24)"


def test_ring_outer_rim_fast(h: H):
    """Review 11.12.: on the outer rim of a net no ring lies outside - the search must not run to its limit there. A
    double-click just outside a rim edge of a 14 x 14 grid gives the rim cell, quickly."""
    oid = ka.object(h)
    n, cell = 14, 0.5
    _grid_net(h, oid, 0.0, n, cell)
    ka.done(h)
    h.camera([3.5, 0, 3.5], 12, [0.0, 1.0, 0.02])
    h.edit_mode("edge")
    h.dclick(_beside(h, [3.25, 0, 3.0], [3.25, 0, 2.0]))  # warm-up inside the net (graph, projection)
    h.v._apply_selection((), (), "replace")
    took = []
    for x in (0.25, 3.25, 6.75):
        h.v._apply_selection((), (), "replace")
        t = time.perf_counter()
        h.dclick(_beside(h, [x, 0, 0], [x, 0, -1]))  # just below the bottom rim
        took.append(time.perf_counter() - t)
        length, closed, pts = _ring(h)
        assert closed and abs(length - 4 * cell) < 1e-6 and pts[:, 2].max() < cell + 1e-6, \
            f"rim at x {x}: the rim cell (length {length:.2f})"
    assert max(took) < 0.15, f"double-click on the outer rim took {', '.join(f'{s:.3f}' for s in took)} s"
    return f"rim double-clicks {', '.join(f'{s * 1000:.0f}' for s in took)} ms"
