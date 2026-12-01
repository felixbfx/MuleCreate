"""Topology concept (plan document, section "test criteria"): the artist's test scene topology.sketch.json, tasks 1-5 –
on the core. A surface is named by its id (read.find), a line by tests/core_build.Ref, a point by (object id, row
of its point table): connected means the same row.

Hierarchy: points -> real lines -> surfaces -> fog/painting; nothing further down moves anything further up.
The scene's red brush strokes are the templates: real lines are drawn along them, the way the artist would
do it (stroke a little past the surface edge). All checks of a task must pass.
"""
import numpy as np

from PySide6.QtCore import QPointF

from tests import core_build as ka
from tests.harness import H, Qt, expected_failure
from sketch_machine import network
from sketch_machine.core import fill_surface as ff
from sketch_machine.core import curve_surface as kf
from sketch_machine.core import read, model
from sketch_machine.core import loft_surface as lf
from sketch_machine.core import tool as wz

SCENE = "tests/scenes/topology.mule"
MOVE_TOL = 1e-6  # how far points that are not moved may shift
ON_TOL = 0.01  # fraction of the surface size: how close the surface must lie to its lines


# --- Scene and queries ---

def _of(h: H, fid):
    """(line object, surface) of the surface fid – the state of now."""
    return read.find(h.sc.core, fid)


def _surfaces(h: H):
    return [fl.id for o in read.line_objects(h.sc.core) for fl in o.surfaces]


def _surface(h: H, name):
    return next(fl.id for o in read.line_objects(h.sc.core) for fl in o.surfaces if fl.name == name)


def _mesh(h: H, fid):
    o, fl = _of(h, fid)
    return read.net_world(o, fl)


def _grid(h: H, fid):
    o, fl = _of(h, fid)
    return read.grid_world(o, fl)


def _box(h: H, fid):
    v = _mesh(h, fid)[0]
    return v.min(axis=0), v.max(axis=0)


def _size(h: H, fid):
    lo, hi = _box(h, fid)
    return float(np.linalg.norm(hi - lo))


def _paint(ref):
    return read.is_paint(ref.line)


def _lines(h: H):
    return [c for c in h.curves() if not _paint(c)]


def _on(ref):
    """The surface the line or paint stroke lies on (or its drawing plane/mesh) – or None."""
    return read.plane(ref.line)


def _guides(h: H, fid, red_only=True):
    """Red brush strokes (painting) above the surface, sorted by position."""
    lo, hi = _box(h, fid)
    out = []
    for c in h.curves():
        if not _paint(c) or len(c.points) < 10:
            continue
        color = read.color(c.line)
        if red_only and color is not None and color[1] > 0.4:  # yellow hatching
            continue
        m = c.points.mean(axis=0)
        if np.all(m[[0, 2]] >= lo[[0, 2]]) and np.all(m[[0, 2]] <= hi[[0, 2]]):
            out.append(c)
    return out


def _border(h: H, fid):
    """Boundary lines of the surface (split ones as their pieces)."""
    o, fl = _of(h, fid)
    return [ka.Ref(h, o.id, i) for e in fl.border for i in kf.members(e) if o.geo.line(i) is not None]


def _rows(ref):
    """The points at the knots of a line: {(object id, row)}."""
    return {(ref.oid, ref.pid(k)) for k in ref.node()}


def _end(ref, k):
    return ref.oid, ref.pid(k)


def _border_pids(h: H, fid):
    return {p for c in _border(h, fid) for p in _rows(c)}


def _degree(h: H, pid):
    """How many different lines hang at the point."""
    oid, row = pid
    return len({lid for lid, _k in h.sc.core.objects[oid].geo.user()[row]})


def _positions(h: H):
    """{(object id, row of its point table): world position} of all net points – the knots of the lines (ends,
    corners, connections, inserted points); the points between them follow the line's shape."""
    out = {}
    for o in read.line_objects(h.sc.core):
        w = o.world()
        for ln in o.geo.lines:
            out.update({(o.id, int(ln.idx[k])): w[int(ln.idx[k])].copy() for k in wz.node(ln)})
    return out


def _top_view(h: H, fid):
    lo, hi = _box(h, fid)
    h.camera((lo + hi) / 2, float(np.linalg.norm(hi - lo)) * 1.6, [0.0, 1.0, 0.01])


def _draw_along(h: H, fid, guide, over=0.06):
    """Draw a real line along a template on the surface, extending a little past the template at both ends
    (as if dragged over the edge). Returns the new line."""
    h.draw_mode()
    h.v._activate(fid)
    _top_view(h, fid)
    pts = guide.points
    size = _size(h, fid)
    a = pts[0] + (pts[0] - pts[min(4, len(pts) - 1)]) / max(np.linalg.norm(pts[0] - pts[min(4, len(pts) - 1)]), 1e-9) * over * size
    b = pts[-1] + (pts[-1] - pts[-min(5, len(pts))]) / max(np.linalg.norm(pts[-1] - pts[-min(5, len(pts))]), 1e-9) * over * size
    idx = np.linspace(0, len(pts) - 1, 24).astype(int)
    before = {c.id for c in h.curves()}
    h.stroke_world(np.vstack([a[None], pts[idx], b[None]]))
    new = [c for c in _lines(h) if c.id not in before]
    assert len(new) == 1, f"{len(new)} new lines instead of one"
    return new[0]


def _members(h: H, fid):
    """Real lines of the surface: boundary and those drawn on it."""
    return _border(h, fid) + [c for c in _lines(h) if _on(c) == fid]


def _dist_to_mesh(points, verts, tris):
    """Distance of each point to the triangle surface (rough enough for tests: nearest point on each triangle)."""
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    out = []
    for p in points:
        out.append(float(np.min(_point_tri(p, a, b, c))))
    return np.array(out)


def _point_tri(p, a, b, c):
    ab, ac, ap = b - a, c - a, p - a
    n = np.cross(ab, ac)
    nn = np.einsum("ij,ij->i", n, n)
    ok = nn > 1e-18
    # projection onto the plane, then barycentric; outside: nearest point of the edges
    best = np.full(len(a), np.inf)
    w = np.where(ok[:, None], np.cross(ab, ap), 0)
    v = np.where(ok[:, None], np.cross(ap, ac), 0)
    s = np.einsum("ij,ij->i", v, n) / np.maximum(nn, 1e-18)
    t = np.einsum("ij,ij->i", w, n) / np.maximum(nn, 1e-18)
    inside = ok & (s >= 0) & (t >= 0) & (s + t <= 1)
    proj = a + s[:, None] * ab + t[:, None] * ac
    best[inside] = np.linalg.norm(proj[inside] - p, axis=1)
    for x, y in ((a, b), (b, c), (c, a)):
        xy = y - x
        u = np.clip(np.einsum("ij,ij->i", p - x, xy) / np.maximum(np.einsum("ij,ij->i", xy, xy), 1e-18), 0, 1)
        best = np.minimum(best, np.linalg.norm(x + u[:, None] * xy - p, axis=1))
    return best


def _off_surface(h: H, fid):
    """Largest distance of the surface to its real lines (fraction of the surface size)."""
    verts, tris = _mesh(h, fid)[:2]
    worst = 0.0
    for c in _members(h, fid):
        pts = c.points[np.linspace(0, len(c.points) - 1, min(len(c.points), 15)).astype(int)]
        worst = max(worst, float(_dist_to_mesh(pts, verts, tris).max()))
    return worst / _size(h, fid)


def _covers(h: H, fid, point, tol=0.05):
    """Does the surface lie over this point (seen from above)?"""
    verts, tris = _mesh(h, fid)[:2]
    p = np.asarray(point, float)
    flat = verts.copy()
    flat[:, 1] = 0
    q = p.copy()
    q[1] = 0
    return float(_dist_to_mesh([q], flat, tris)[0]) < tol


def _move_point(h: H, pid, delta):
    """Drag a net point as in point mode (with all lines that share it) – through the core (core/move.points_dragged,
    like the gizmo in point mode). pid: (object id, row of its point table)."""
    from sketch_machine.core import move
    core = h.sc.core
    oid, row = pid
    o = core.objects[oid]
    lid, k = o.geo.user()[row][0]
    core.write(oid, geo=move.points_dragged(o.geo, [(lid, k)], push=o.transform.inv @ np.asarray(delta, float)))
    core.step()
    h.v._changed()


def _pid_at(h: H, point, tol=0.05):
    pos = _positions(h)
    pid = min(pos, key=lambda p: np.linalg.norm(pos[p] - point))
    assert np.linalg.norm(pos[pid] - point) < tol, f"no net point at {point}"
    return pid


def _check_connected(h: H, fid, lines):
    """Every end of every new line is a shared point (boundary or other line); crossings are points."""
    border = _border_pids(h, fid)
    for c in lines:
        for k in (0, len(c.points) - 1):
            pid = _end(c, k)
            assert pid in border or _degree(h, pid) > 1, f"line end {c.points[k].round(2)} hangs loose"
    for i, a in enumerate(lines):
        for b in lines[:i]:
            if network.crossings(a, b, 0.01 * _size(h, fid)):
                assert _rows(a) & _rows(b), "crossing is not a shared point"


def _lift_and_check(h: H, fid, pid, delta):
    before = _positions(h)
    count = len(before)
    _move_point(h, pid, delta)
    after = _positions(h)
    assert len(after) == count, f"{len(after) - count:+d} points"
    moved = [p for p in before if p in after and np.linalg.norm(after[p] - before[p]) > MOVE_TOL]
    assert moved == [pid], f"{len(moved)} points moved, expected only the dragged one"
    off = _off_surface(h, fid)
    assert off < ON_TOL, f"surface lies {off * 100:.1f} % beside its lines"


# --- Task 1: raise a corner ---

def test_task1_raise_a_corner(h: H):
    h.load(SCENE)
    surf = _surface(h, "Curve surface 1")
    lines = [_draw_along(h, surf, g) for g in _guides(h, surf)]
    assert len(lines) == 2
    _check_connected(h, surf, lines)
    corner = _pid_at(h, [22.76, 0.0, 3.83])
    _lift_and_check(h, surf, corner, [0, 2.0, 0])
    _check_connected(h, surf, lines)
    h.save_image("konzept_task1.png")


# --- Task 2: raise a crossing ---

def test_task2_raise_a_crossing(h: H):
    h.load(SCENE)
    surf = _surface(h, "Curve surface 3")
    lines = [_draw_along(h, surf, g) for g in _guides(h, surf)[:2]]
    _check_connected(h, surf, lines)
    shared = _rows(lines[0]) & _rows(lines[1])
    assert len(shared) == 1, "one crossing"
    _lift_and_check(h, surf, shared.pop(), [0, 1.5, 0])
    _check_connected(h, surf, lines)
    h.save_image("konzept_task2.png")


# --- Tasks 3 and 4: delete a corner ---

def _delete_point(h: H, point):
    h.edit_mode("point")
    h.click(h.scr(point))
    assert h.v.point_selection, "point selected"
    h.key(Qt.Key_Delete, Qt.ControlModifier)  # Ctrl+Del: delete (Del dissolves)


def test_task3_delete_corner_bridge(h: H):
    h.load(SCENE)
    surf = _surface(h, "Curve surface 5")
    _top_view(h, surf)
    a, b, gone = np.array([-18.88, 0, 3.83]), np.array([-13.0, 0, -6.7]), np.array([-21.18, 0, -1.74])
    _delete_point(h, gone)
    near = [c for c in _lines(h) if np.linalg.norm(c.points - gone, axis=1).min() < 0.3]
    assert not near, "adjoining pieces are gone"
    bridge = [c for c in _lines(h) if {tuple(np.round(c.points[0], 1)), tuple(np.round(c.points[-1], 1))}
              == {tuple(np.round(a, 1)), tuple(np.round(b, 1))}]
    assert len(bridge) == 1, "neighbouring points connected by a new line"
    assert not _covers(h, surf, [-17.7, 0, -1.5]), "surface without the deleted corner"
    assert _covers(h, surf, [-12.0, 0, 0.0]), "rest of the surface stays"


def test_task4_delete_corner_outline_via_grid_lines(h: H):
    h.load(SCENE)
    surf = _surface(h, "Curve surface 6")
    guides = [g for g in _guides(h, surf) if np.linalg.norm(np.ptp(g.points, axis=0)) > 0.3 * _size(h, surf)]  # without the circle
    lines = [_draw_along(h, surf, g) for g in guides]
    assert len(lines) == 2, f"{len(lines)} grid lines"
    _check_connected(h, surf, lines)
    _delete_point(h, np.array([-47.38, 0, -1.74]))
    assert not _covers(h, surf, [-43.4, 0, -0.8]), "yellow area is gone"
    assert _covers(h, surf, [-38.0, 0, -2.0]), "rest of the surface stays"
    a, b = np.array([-45.1, 0, 3.8]), np.array([-39.2, 0, -6.7])
    bridge = [c for c in _lines(h) if np.linalg.norm(c.points[0] - a) < 0.2 and np.linalg.norm(c.points[-1] - b) < 0.2]
    assert not bridge, "no bridge: the outline over the grid lines applies"


# --- Task 5: several connected surfaces ---

def test_task5_move_every_point(h: H):
    h.load(SCENE)
    names = ("Curve surface 7", "Curve surface 8", "Curve surface 9")
    surfs = [_surface(h, n) for n in names]
    lo = np.min([_box(h, s)[0] for s in surfs], axis=0)
    hi = np.max([_box(h, s)[1] for s in surfs], axis=0)
    guides = [c for c in h.curves() if _paint(c) and len(c.points) > 60
              and np.all(c.points.mean(axis=0)[[0, 2]] >= lo[[0, 2]]) and np.all(c.points.mean(axis=0)[[0, 2]] <= hi[[0, 2]])]
    assert len(guides) == 7, f"{len(guides)} templates"
    lines = []
    for g in guides:  # every template lies on a surface
        mid = g.points[len(g.points) // 2]
        surf = min(surfs, key=lambda s: float(_dist_to_mesh([mid], *_mesh(h, s)[:2])[0]))
        lines.append((surf, _draw_along(h, surf, g, over=0.01)))
    for surf in surfs:
        _check_connected(h, surf, [c for s, c in lines if s == surf])
    pids = set()
    for surf in surfs:
        for c in _members(h, surf):
            pids |= _rows(c)
    for k, pid in enumerate(sorted(pids)):
        before = _positions(h)
        _move_point(h, pid, [0.0, 0.4 if k % 2 else -0.3, 0.0])
        after = _positions(h)
        assert len(after) == len(before), "no new points"
        moved = [p for p in before if np.linalg.norm(after[p] - before[p]) > MOVE_TOL]
        assert moved == [pid], f"point {k}: {len(moved)} points moved"
        for surf in surfs:
            off = _off_surface(h, surf)
            assert off < ON_TOL, f"{_of(h, surf)[1].name} lies {off * 100:.1f} % beside its lines"
    for surf in surfs:
        _check_connected(h, surf, [c for s, c in lines if s == surf])
    h.save_image("konzept_task5.png")


def test_scene_loads_all_surfaces(h: H):
    h.load(SCENE)
    assert sum(_of(h, s)[1].kind == kf.KIND for s in _surfaces(h)) == 9


def test_edge_connects_even_with_smoothing_and_a_fast_stroke(h: H):
    """debugging_topo: with smoothing the stroke ends at the trailing tip, fast strokes hit the surface
    last a bit before the edge - still the start (placed outside) and the end (dragged over the edge) must land on
    the boundary line."""
    h.load(SCENE)
    surf = _surface(h, "Curve surface 1")
    h.draw_mode()
    h.v._activate(surf)
    _top_view(h, surf)
    h.v.set_smooth(0.7)
    try:
        guide = _guides(h, surf)[0]
        pts = guide.points
        size = _size(h, surf)
        a = pts[0] + (pts[0] - pts[6]) / np.linalg.norm(pts[0] - pts[6]) * 0.08 * size
        b = pts[-1] + (pts[-1] - pts[-7]) / np.linalg.norm(pts[-1] - pts[-7]) * 0.05 * size
        before = {c.id for c in h.curves()}
        h.stroke([h.scrf(p) for p in np.vstack([a[None], pts[::6], b[None]])], step_px=25)
    finally:
        h.v.set_smooth(0.0)
    new = [c for c in _lines(h) if c.id not in before]
    assert len(new) == 1
    _check_connected(h, surf, new)
    border = _border_pids(h, surf)
    c = new[0]
    assert _end(c, 0) in border and _end(c, len(c.points) - 1) in border, "both ends on the edge"


@expected_failure("The surface swings out (-1.09 .. 1.14) as soon as its grid is really recomputed – also on main "
                  "and on prototype 4 (re-measured 24.11., STAND.md). Previously hidden: the file brought the grid rows along, "
                  "and the matching after loading did not recompute in the test run.")
def test_close_lines_without_strong_waves(h: H):
    """debugging_topo (artist): four short lines close together, one raised by 0.184. On the coarse grid
    (up to v0.84.1) the surface swung from -2.6 to +1.1; on the full grid only the small overshoot of the
    smooth surface remains."""
    from sketch_machine import netsurf
    assert netsurf.sparse is not None, "scipy missing (requirements.txt)"
    h.load("tests/scenes/net_close_lines.mule")
    surf = _surfaces(h)[0]
    y = _grid(h, surf)[..., 1]
    assert -0.35 < y.min() and y.max() < 0.25, f"surface swings out: {y.min():.2f} .. {y.max():.2f}"
    assert _off_surface(h, surf) < 0.002


def test_edge_points_sideways_and_corners_without_outliers(h: H):
    """debugging_topo (2nd state, artist): drag edge points sideways, raise corners, push a raised line over
    another (crossing at different heights). Formerly: the surface swung out by up to 18 units (parameter slid
    away under the lines, Coons dent, contradiction). Now: rest shape + smooth deformation, contradictions averaged."""
    moves = [([4.29, 0, -6.5], [1.0, 0, 0]), ([4.29, 0, -6.5], [0, 0, 1.0]), ([8.38, 0, -10.98], [1.0, 0, 0]),
             ([8.38, 0, -10.98], [0, 1.0, 0]), ([-3.99, 0, -0.55], [0, 0, 1.0]), ([1.08, 0.57, 1.65], [0, 0, 1.0])]
    for point, delta in moves:
        h.load("tests/scenes/net_border_points.mule")
        surf = _surfaces(h)[0]
        _move_point(h, _pid_at(h, point, tol=0.02), delta)
        ys = np.concatenate([c.points[:, 1] for c in _members(h, surf)])
        y = _grid(h, surf)[..., 1]
        over = max(y.max() - ys.max(), ys.min() - y.min(), 0.0)
        assert over < 0.5, f"{point} by {delta}: surface swings {over:.2f} beyond the lines"
        assert _off_surface(h, surf) < 0.01, f"{point} by {delta}: surface lies beside its lines"


def test_dissolving_at_the_surface_edge_keeps_shape(h: H):
    """Del on the joint of two boundary lines of a curve surface: the two lines become one, the shape of line and
    surface stays, the surface knows the new boundary line."""
    h.load(SCENE)
    surf = _surface(h, "Curve surface 5")
    _top_view(h, surf)
    lines_before = {c.id for c in _lines(h)}
    grid_before = _grid(h, surf).copy()
    pos = _positions(h)
    joint = pos[_pid_at(h, [-18.88, 0, 3.83])]  # joint of two boundary lines, not a corner of the curve surface
    pts_before = np.vstack([c.points for c in _border(h, surf)])
    h.edit_mode("point")
    h.click(h.scr(joint))
    assert h.v.point_selection, "point selected"
    h.key(Qt.Key_Delete)
    border = _border(h, surf)
    assert len(border) == len(_of(h, surf)[1].border) == 4, f"{len(border)} boundary lines (5 before)"
    after = np.vstack([c.points for c in border])
    gap = max(np.linalg.norm(after - p, axis=1).min() for p in pts_before)
    assert gap < 1e-9, f"line points stay ({gap:.2g})"
    assert np.abs(_grid(h, surf) - grid_before).max() < 1e-3 * _size(h, surf), "surface stays as it was"
    # (on the core the connected line keeps the id of the first – wave 3b; formerly it got a new one)
    now = {c.id for c in _lines(h)}
    assert len(lines_before - now) == 1 and not now - lines_before, "not exactly two lines into one"
    merged = [c for c in border if np.linalg.norm(c.points - joint, axis=1).min() < 1e-9]
    assert len(merged) == 1 and np.linalg.norm(merged[0].points - joint, axis=1).min() < 1e-9
    assert all(np.linalg.norm(merged[0].points[k] - joint) > 1e-6 for k in merged[0].node()), \
        "no point left at the joint"


def test_crossing_is_not_dissolved(h: H):
    h.load(SCENE)
    surf = _surface(h, "Curve surface 3")
    lines = [_draw_along(h, surf, g) for g in _guides(h, surf)[:2]]
    x = (_rows(lines[0]) & _rows(lines[1])).pop()
    pos = _positions(h)[x]
    n_before = len(h.curves())
    h.edit_mode("point")
    h.click(h.scr(pos))
    h.key(Qt.Key_Delete)
    assert x in _positions(h) and _degree(h, x) == 2, "crossing stays a point"
    assert len(h.curves()) == n_before


def _folded(g):
    du, dv = g[1:, :-1] - g[:-1, :-1], g[:-1, 1:] - g[:-1, :-1]
    n = np.cross(du, dv)[..., 1]
    return int(((np.sign(n) != np.sign(np.median(n))) & (np.abs(n) > 1e-9)).sum())


def test_corner_far_sideways_without_folds(h: H):
    """Edge nodes hang at fixed places of the boundary lines: if a corner is dragged far sideways, the surface stays
    unfolded (even redistribution at the edge formerly shifted all edge nodes of the side: 133 folded cells)."""
    h.load("tests/scenes/net_border_points.mule")
    surf = _surfaces(h)[0]
    rest = _folded(_grid(h, surf))
    _move_point(h, _pid_at(h, [8.38, 0, -10.98], tol=0.02), [8.0, 0, -6.0])
    assert _folded(_grid(h, surf)) <= rest + 2, f"{_folded(_grid(h, surf))} folded cells"
    assert _off_surface(h, surf) < 0.002


def _multi(h: H, names):
    surfs = [_surface(h, n) for n in names]
    _multi_on(h, surfs)
    return surfs


def _multi_on(h: H, surfs):
    lo = np.min([_box(h, s)[0] for s in surfs], axis=0)
    hi = np.max([_box(h, s)[1] for s in surfs], axis=0)
    h.draw_mode()
    h.camera((lo + hi) / 2, float(np.linalg.norm(hi - lo)) * 1.4, [0.0, 1.0, 0.01])
    h.v.set_multi_mode(True)
    h.sc.multi_ids = list(surfs)
    h.v._changed()


def _stroke_new(h: H, a, b, n=40):
    a, b = np.asarray(a, float), np.asarray(b, float)
    before = {c.id for c in h.curves()}
    h.stroke([h.scrf(a + t * (b - a)) for t in np.linspace(0, 1, n)])
    return [c for c in _lines(h) if c.id not in before]


def test_multi_across_surface_boundaries_connected(h: H):
    """Multi mode (artist): a stroke across three surfaces with shared boundary lines and past the outer edge.
    Each piece ends on a boundary line of its surface; transitions are shared points; crossings too."""
    h.load(SCENE)
    surfs = _multi(h, ("Curve surface 7", "Curve surface 8", "Curve surface 9"))
    try:
        first = _stroke_new(h, [-71.0, 0, 1.0], [-49.0, 0, -7.5])
        second = _stroke_new(h, [-64.0, 0, -9.0], [-57.0, 0, 6.5])
    finally:
        h.v.set_multi_mode(False)
    assert len(first) >= 2 and len(second) >= 2, (len(first), len(second))
    for c in first + second:
        border = _border_pids(h, _on(c))
        for k in (0, len(c.points) - 1):
            assert _end(c, k) in border, f"end {c.points[k].round(2)} does not lie on the edge of {_of(h, _on(c))[1].name}"
    for i, a in enumerate(first):  # transitions: consecutive pieces share a point
        for b in first[i + 1:i + 2]:
            assert _rows(a) & _rows(b), "transition is not a shared point"
    for a in second:
        for b in first:
            if _on(a) == _on(b) and network.crossings(a, b, 0.01 * _size(h, _on(a))):
                assert _rows(a) & _rows(b), "crossing is not a shared point"
    _check_connected(h, surfs[0], [c for c in first + second if _on(c) == surfs[0]])


def test_multi_artist_scene(h: H):
    """The artist's multi scene (net_multi): two curve surfaces with a shared boundary line; stroke across both and past both
    outer edges, a second one crosses an existing line. Everything connected."""
    h.load("tests/scenes/net_multi.mule")
    surfs = _surfaces(h)
    _multi_on(h, surfs)
    try:
        a = _stroke_new(h, [-4.5, 0, -7.5], [11.5, 0, 12.5])  # next to the artist's old line
        b = _stroke_new(h, [2.0, 0, -6.0], [1.5, 0, 0.5])  # crosses the existing line at z ~ -3
    finally:
        h.v.set_multi_mode(False)
    assert len(a) == 2, f"{len(a)} pieces"
    assert _rows(a[0]) & _rows(a[1]), "transition is a shared point"
    shared = (_rows(a[0]) & _rows(a[1])).pop()
    assert all(shared in _border_pids(h, s) for s in surfs), "transition lies on the shared boundary line"
    for c in a:
        for k in (0, len(c.points) - 1):
            assert _end(c, k) in _border_pids(h, _on(c)), f"end {c.points[k].round(2)} not on the edge"
    ids = {c.id for c in a + b}
    old = [c for c in _lines(h) if c.id not in ids and _on(c) == _on(b[0])]
    hits = [o for o in old if network.crossings(b[0], o, 0.05)]
    assert hits, "test setup: second stroke crosses an existing line"
    assert all(_rows(b[0]) & _rows(o) for o in hits), "crossing is a shared point"


def test_recognised_shape_across_surface_boundaries_connected(h: H):
    """netz_multi_v002 (artist): a stroke held still at the end is recognised as an arc and laid anew onto the surfaces
    - transitions and edges were lost in the process (all ends loose). Multi and single mode."""
    from sketch_machine.core import delete
    scene = "tests/scenes/net_multi_v002.mule"
    h.load(scene)
    last = lambda: (read.line_objects(h.sc.core)[-1], list(read.line_objects(h.sc.core)[-1].geo.lines[-2:]))
    o, two = last()
    path = np.vstack([o.world()[ln.idx] for ln in two])  # the artist's arc across both surfaces
    d0 = (path[0] - path[5]) / np.linalg.norm(path[0] - path[5])
    d1 = (path[-1] - path[-6]) / np.linalg.norm(path[-1] - path[-6])
    pts = np.vstack([path[0] + d0 * 0.6, path[::8], path[-1] + d1 * 0.6])
    for multi in (True, False):
        h.load(scene)
        sc = h.sc
        o, two = last()
        delete.deleted(sc.core, lines=[(o.id, ln.id) for ln in two])  # remove the artist's loose lines
        sc.core.step()
        h.v._changed()
        surfs = _surfaces(h)
        lo = np.min([_box(h, s)[0] for s in surfs], axis=0)
        hi = np.max([_box(h, s)[1] for s in surfs], axis=0)
        h.draw_mode()
        h.camera((lo + hi) / 2, float(np.linalg.norm(hi - lo)) * 1.4, [0.0, 1.0, 0.01])
        if multi:
            h.v.set_multi_mode(True)
            sc.multi_ids = list(surfs)
        else:
            h.v._activate(surfs[0])
        h.v._changed()
        before = {c.id for c in h.curves()}
        try:
            h.stroke([h.scrf(p) for p in pts], hold=True)
        finally:
            h.v.set_multi_mode(False)
        new = [c for c in _lines(h) if c.id not in before]
        assert new, "arc drawn"
        for c in new:
            border = _border_pids(h, _on(c))
            for k in (0, len(c.points) - 1):
                pid = _end(c, k)
                assert pid in border or _degree(h, pid) > 1, \
                    f"{'Multi' if multi else 'Single'}: end {c.points[k].round(2)} hangs loose"
        if multi:
            assert len(new) == 2 and _rows(new[0]) & _rows(new[1]), "transition connected"


def _loose_ends(h: H):
    """Free ends of all line objects – counted in the core (core/draw.topology like network._stats)."""
    from sketch_machine.core import draw
    return sum(draw.topology(o.geo)["free_ends"] for o in h.sc.core.objects.values() if o.kind == "lines")


def test_cleanup_connects_loose_ends_of_old_scenes(h: H):
    """Cleanup "connect ends and crossings" applies the connection rule to existing lines: the artist's scenes
    netz_multi_v002/_v003 (drawn before the rule) afterwards have no loose ends close to lines any more."""
    for scene in ("tests/scenes/net_multi_v002.mule", "tests/scenes/net_multi_v003.mule"):
        h.load(scene)
        _top_view(h, _surfaces(h)[0])
        assert _loose_ends(h) > 0, "test setup: loose ends present"
        h.v.set_cleanup_global(True)
        try:
            h.v.run_cleanup("crossings")
        finally:
            h.v.set_cleanup_global(False)
        assert _loose_ends(h) == 0, f"{scene}: {_loose_ends(h)} loose ends"


# --- Fill surfaces as a net surface (core/fill_surface.py) ---

FILL = "tests/scenes/net_fill_cross.mule"


def _fill_border(h: H, fid):
    """The points of the outline lines of the fill surface."""
    return {(o.id, int(ln.idx[k])) for o, ln in h.v._edge_lines(fid) for k in wz.node(ln)}


def _fill_off(h: H, fid):
    verts, tris = _mesh(h, fid)[:2]
    worst = 0.0
    for c in [c for c in _lines(h) if _on(c) == fid]:
        pts = c.points[np.linspace(0, len(c.points) - 1, min(len(c.points), 15)).astype(int)]
        worst = max(worst, float(_dist_to_mesh(pts, verts, tris).max()))
    return worst / _size(h, fid)


def _fill_draw(h: H, fid, a, b):
    h.draw_mode()
    h.v._activate(fid)
    _top_view(h, fid)
    return _stroke_new(h, a, b)


def test_fill_surface_raise_a_crossing(h: H):
    """Like task 2, on a fill surface: two lines criss-cross (past the edge), raise the crossing - the
    surface bulges along, only the dragged point moves, everything stays connected."""
    h.load(FILL)
    surf = _surfaces(h)[0]
    a = _fill_draw(h, surf, [-8.5, 0, -3.0], [7.0, 0, -0.5])
    b = _fill_draw(h, surf, [-3.0, 0, -9.5], [-1.0, 0, 5.0])
    assert len(a) == 1 and len(b) == 1, (len(a), len(b))
    border = _fill_border(h, surf)
    for c in a + b:
        for k in (0, len(c.points) - 1):
            assert _end(c, k) in border, f"end {c.points[k].round(2)} not on the outline"
    shared = _rows(a[0]) & _rows(b[0])
    assert shared, "crossing connected"
    pid = shared.pop()
    before = _positions(h)
    _move_point(h, pid, [0, 1.5, 0])
    after = _positions(h)
    moved = [p for p in before if p in after and np.linalg.norm(after[p] - before[p]) > MOVE_TOL]
    assert moved == [pid], f"{len(moved)} points moved"
    o, fl = _of(h, surf)
    assert fl.kind == ff.KIND and model.result(fl, o.geo) is not None, "fill surface follows its lines"
    assert float(_mesh(h, surf)[0][:, 1].max()) > 1.2, "surface bulges along"
    off = _fill_off(h, surf)
    assert off < 0.01, f"surface lies {off * 100:.1f} % beside its lines"
    h.save_image("fuellflaeche_kreuzung.png")


def test_fill_surface_raise_corner_lines_stay(h: H):
    """Raise a corner of the outline: the surface deforms, the lines on it stay where they are, and the surface keeps
    passing through them."""
    h.load(FILL)
    surf = _surfaces(h)[0]
    _fill_draw(h, surf, [-3.0, 0, -9.5], [-1.0, 0, 5.0])
    keep = {c.id: (c, c.points.copy()) for c in _lines(h) if _on(c) == surf}
    corner = _pid_at(h, [-6.53, 0, -8.44], tol=0.05)
    _move_point(h, corner, [0, 2.0, 0])
    for c, pts in keep.values():
        assert c.line is not None and np.array_equal(c.points, pts), "line on the surface stayed put"
    assert float(_mesh(h, surf)[0][:, 1].max()) > 1.5, "surface follows the corner"
    assert _fill_off(h, surf) < 0.01


def _loft3(h: H):
    """Open loft through three arcs (Shift+F, on the core) -> (surface id, [section Refs])."""
    from tests.test_loft import _loft_from
    h.new_scene()
    t = np.linspace(0, 1, 12)
    secs = [np.stack([t * 2, 0.4 * np.sin(t * np.pi) + lift, np.full_like(t, z)], axis=1)
            for z, lift in ((0.0, 0.0), (1.0, 0.8), (2.0, 0.0))]
    oid, fid, lids = _loft_from(h, secs)
    assert fid is not None
    return fid, [ka.Ref(h, oid, i) for i in lids]


def test_loft_raise_a_crossing(h: H):
    """Like task 2, on a loft: two lines on it cross, raise the crossing - the loft goes along, only the
    dragged point moves, the lines stay connected and on the surface; the side lines stay put."""
    lo, secs = _loft3(h)
    rails = {c.id: c.points.copy() for c in _border(h, lo) if c.id not in {s.id for s in secs}}
    assert len(rails) == 2, "two side lines"
    h.draw_mode()
    h.v._activate(lo)
    h.camera([1, 1.2, 1], 5, [0.05, 1, 0.05])
    a = _stroke_new(h, [-0.3, 1.0, 0.5], [2.3, 1.0, 0.5])
    b = _stroke_new(h, [1.0, 1.0, -0.3], [1.0, 1.0, 2.3])
    assert len(a) == 1 and len(b) == 1, (len(a), len(b))
    shared = _rows(a[0]) & _rows(b[0])
    assert shared, "crossing connected"
    pid = shared.pop()
    before = _positions(h)
    _move_point(h, pid, [0, 0.6, 0])
    after = _positions(h)
    moved = [p for p in before if p in after and np.linalg.norm(after[p] - before[p]) > MOVE_TOL]
    assert moved == [pid], f"{len(moved)} points moved"
    verts, tris = _mesh(h, lo)[:2]
    for c in (a[0], b[0]):
        pts = c.points[np.linspace(0, len(c.points) - 1, 15).astype(int)]
        assert _dist_to_mesh(pts, verts, tris).max() < 0.01 * _size(h, lo), "loft passes through the lines"
    o = _of(h, lo)[0]
    for cid, pts in rails.items():  # shape stays (snapped strokes only insert points)
        rail = ka.Ref(h, o.id, cid)
        gap = max(wz.next_position(pts, p)[0] for p in rail.points)
        assert gap < 1e-9, f"side line has moved ({gap:.2g})"


def test_fill_surface_delete_corner_outline_over_line(h: H):
    """Like task 4, on a fill surface: a line across a corner, then delete the corner (Ctrl+Del) - the
    outline runs over the line, the surface loses the corner, no bridge; without a line: straight bridge (like task 3)."""
    h.load(FILL)
    surf = _surfaces(h)[0]
    corner = np.array([-6.53, 0, -8.44])
    _fill_draw(h, surf, [-7.5, 0, -5.0], [-1.5, 0, -9.8])  # cuts off the corner
    assert _covers(h, surf, [-5.6, 0, -7.6]), "test setup: corner belongs to the surface"
    n_lines = len(_lines(h))
    _top_view(h, surf)
    _delete_point(h, corner)
    assert not _covers(h, surf, [-5.6, 0, -7.6]), "corner is gone"
    assert _covers(h, surf, [0.0, 0, -2.0]), "rest stays"
    assert len(_lines(h)) >= n_lines - 2, "no bridge instead of the outline"
    assert not any(np.linalg.norm(c.points - corner, axis=1).min() < 0.05 for c in _lines(h))


def _pick_lines(h: H, oid, lids):
    """Select lines one after another (like Shift+click in edge mode) - the order is remembered."""
    h.edit_mode("edge")
    h.v.selection = []
    h.v.edge_selection = []
    h.v._track_pick_order()
    for lid in lids:
        h.v.edge_selection = h.v.edge_selection + [("line", oid, lid)]
        h.v._track_pick_order()


def _loft(h: H, oid, lids):
    _pick_lines(h, oid, lids)
    fid = h.v.do_loft()
    assert fid is not None, "a loft"
    return fid


def test_open_loft_becomes_a_curve_surface_with_whole_lines(h: H):
    """loft_test (artist): a cross-section has points (pieces) and is selected as a whole line - the whole
    line belongs to the loft. An open loft then becomes a curve surface like any other (edge: first cross-section,
    rail, last cross-section, rail), the middle cross-sections shape it as lines on it. (Until 2026-11-24 a single
    selected piece stood for its whole line; now a piece is a piece: tests/test_loft.py.)"""
    h.new_scene()
    oid = ka.object(h)
    t = np.linspace(0, 1, 40)
    rows = []
    for z, lift in ((0.0, 0.0), (3.0, 1.2), (6.0, 0.3)):
        pts = np.stack([t * 6 - 3, lift + 0.8 * np.sin(t * np.pi), np.full_like(t, z)], axis=1)
        rows.append(ka.line(h, oid, pts, node=(0, 13, 26, 39) if z == 3.0 else None))
    ka.done(h)
    mid = ka.Ref(h, oid, rows[1])
    n = len(mid.points)
    assert len(mid.node()) == 4, "points on the middle cross-section -> three pieces"
    fid = _loft(h, oid, rows)
    o, fl = _of(h, fid)
    assert fl.kind == kf.KIND, f"open loft is {fl.kind}, not a curve surface"
    assert mid.line is not None and len(mid.points) == n, "middle line stays whole (not split)"
    assert _on(mid) == fid, "middle cross-section belongs to the surface as a line"
    verts, tris = _mesh(h, fid)[:2]
    size = float(np.linalg.norm(np.ptp(verts, axis=0)))
    for lid in rows:
        pts = ka.Ref(h, oid, lid).points[::4]
        assert _dist_to_mesh(pts, verts, tris).max() < 0.01 * size, "surface passes through all cross-sections (whole)"
    border = {c.id for c in _border(h, fid)}
    assert rows[0] in border and rows[2] in border and rows[1] not in border


def test_loft_from_profiles_in_pieces_stays_a_ruled_surface(h: H):
    """Skyscraper: cross-sections made of several lines (U profile with kinks). The curve surfaces must lie exactly like
    the ruled surface between them - rest shape and edge take the same corners in the same order."""
    from sketch_machine import loft

    def u_profile(z, w, d, shift):
        a = np.linspace([-w, 0, z], [-w, d, z], 15)
        b = np.linspace([-w, d, z], [w, d, z], 30)[1:]
        c = np.linspace([w, d, z], [w, 0, z], 15)[1:]
        return np.vstack([a, b, c]) + [shift, 0, 0]

    h.new_scene()
    oid = ka.object(h)
    secs = [u_profile(0, 2, 1.5, 0), u_profile(5, 1.2, 3, 0.8)]
    lids = [ka.line(h, oid, part) for s in secs for part in (s[:15], s[14:44], s[43:])]
    ka.done(h)
    h.v.set_select_mode(True)
    h.v.ws.component = "edge"
    h.v.edge_selection = [("line", oid, i) for i in lids]
    h.v.do_loft()
    # the kinks of the U profile (90°) are hard points: three curve surfaces (artist 2026-11-09), together the ruled surface
    s = _surfaces(h)
    assert len(s) == 3 and all(_of(h, f)[1].kind == kf.KIND for f in s), [_of(h, f)[1].kind for f in s]
    ruled = loft.grid(np.array(loft.prepare(secs)[0]), 12).reshape(-1, 3)
    size = float(np.linalg.norm(np.ptp(ruled, axis=0)))
    d = np.min([_dist_to_mesh(ruled[::3], *_mesh(h, f)[:2]) for f in s], axis=0).max()
    assert d < 0.01 * size, f"surfaces deviate {d / size:.1%} from the ruled surface"


def test_extruding_open_becomes_a_curve_surface(h: H):
    """Extruding with drawing surface: open profile -> curve surface (edge: original, connecting line, copy,
    connecting line), closed -> tube (loft)."""
    h.new_scene()
    for closed in (False, True):
        oid = ka.object(h)
        t = np.linspace(0, 1, 40)
        if closed:
            a = t * 2 * np.pi
            pts = np.stack([2 * np.cos(a), np.zeros_like(a), 2 * np.sin(a) + 10], axis=1)
        else:
            pts = np.stack([t * 6 - 3, np.zeros_like(t), np.sin(t * np.pi * 1.5)], axis=1)
        lid = ka.line(h, oid, pts)
        ka.done(h)
        h.v.ws.extrude_surface = True
        h.v.set_select_mode(True)
        h.v.ws.component = "edge"
        h.v.edge_selection = [("line", oid, lid)]
        h.v.start_extrude()
        h.v._extrude_set_axis("y")
        h.v._extrude["length"] = 3.0
        h.v._extrude_write()
        h.v.finish_extrude(True)
        o = h.sc.core.objects[oid]
        fl = o.surfaces[-1]
        if closed:
            assert fl.kind == lf.KIND and fl.data["closed"], f"closed: {fl.kind}"
        else:
            assert fl.kind == kf.KIND, f"open: {fl.kind}"
            assert lid in kf.border_ids(fl), "original is the edge of the curve surface"


def test_free_stroke_connects_explicitly(h: H):
    """Free mode (Q): stroke from the end of a line to a line at another depth - both ends are afterwards connected
    with shared points (via the single connection rule, not via the position)."""
    h.new_scene()
    oid = ka.object(h)
    la = ka.line(h, oid, np.linspace([-3, 0, 0], [0, 0, 0], 20))
    lb = ka.line(h, oid, np.linspace([2, -2, 4], [2, 3, 4], 20))
    ka.done(h)
    a, b = ka.Ref(h, oid, la), ka.Ref(h, oid, lb)
    h.frame(np.vstack([a.points, b.points]), back=(0.2, 0.3, 1.0))
    h.draw_mode()
    h.v.ws.magnet = True
    h.v.set_free_draw(True)
    try:
        start, end = h.scrf(a.points[-1]), h.scrf(b.points[10])
        mid = (start + end) / 2 + QPointF(0, -40)
        h.stroke([start, mid, end])
    finally:
        h.v.set_free_draw(False)  # the window is reused by the next tests
    new = [c for c in _lines(h) if c.id not in (la, lb)]
    assert len(new) == 1, f"{len(new)} new lines"
    c = new[0]
    p0, p1 = _end(c, 0), _end(c, len(c.points) - 1)
    assert p0 == _end(a, len(a.points) - 1), "start shares the point with the line end"
    assert _degree(h, p1) >= 2 and p1 in _rows(b), "end is a point on the other line"


def _square_with_gap(h: H, gap):
    """Square made of four lines (edge 4), open by gap at one corner; the other corners are shared points.
    -> (object id, [line ids])"""
    h.new_scene()
    oid = ka.object(h)
    c = [[0, 0, 0], [4, 0, 0], [4, 0, 4], [0, 0, 4]]
    lids = []
    for i in range(4):
        a, b = np.array(c[i], float), np.array(c[(i + 1) % 4], float)
        if i == 3:
            b = b + [gap, 0, 0]  # last line ends just before the corner
        lids.append(ka.line(h, oid, np.linspace(a, b, 30)))
    ka.done(h)
    h.v.set_select_mode(True)
    h.v.ws.component = "edge"
    h.v.edge_selection = [("line", oid, i) for i in lids]
    return oid, lids


def test_surface_small_gap_becomes_a_shared_point(h: H):
    """Gap rule: gap under 2 % of the shorter line -> the ends become a shared point (in the middle),
    no new line; the surface is created."""
    oid, lids = _square_with_gap(h, 0.04)  # 1 % of 4
    before = len(h.curves())
    h.v.do_fill()
    assert len(h.curves()) == before, "no bridge"
    a, b = ka.Ref(h, oid, lids[3]), ka.Ref(h, oid, lids[0])
    assert a.pid(-1) == b.pid(0), "corner is a shared point"
    assert np.allclose(a.points[-1], [0.02, 0, 0], atol=1e-6), "meeting in the middle"
    assert any(_of(h, f)[1].kind == ff.KIND for f in _surfaces(h))


def test_surface_large_gap_becomes_a_real_line(h: H):
    """Gap rule: larger gap -> a real straight line, connected to shared points at both ends."""
    oid, lids = _square_with_gap(h, 1.0)
    before = len(h.curves())
    h.v.do_fill()
    new = [c for c in _lines(h) if c.id not in lids]
    assert len(h.curves()) == before + 1 and len(new) == 1, "one bridge"
    br = new[0]
    assert {br.pid(0), br.pid(-1)} == {ka.Ref(h, oid, lids[3]).pid(-1), ka.Ref(h, oid, lids[0]).pid(0)}
    assert np.allclose(ka.Ref(h, oid, lids[0]).points[0], [0, 0, 0]), "the rest stays where it is"
    assert br.id in {c.id for c in _border(h, _surfaces(h)[-1])}, "bridge belongs to the outline"


def test_curve_surface_with_gap(h: H):
    """Alt+F uses the same gap rule: an open square yields a curve surface including a bridge."""
    _square_with_gap(h, 1.0)
    h.v.do_patch()
    fid = _surfaces(h)[-1]
    assert _of(h, fid)[1].kind == kf.KIND, "curve surface is created despite the gap"
    assert len(_border(h, fid)) == 5


def _outline(h: H, poly):
    """Closed, connected outline made of straight lines in the XZ plane, all selected."""
    oid = ka.object(h)
    pts = [np.array([x, 0.0, z]) for x, z in poly]
    lids = [ka.line(h, oid, np.linspace(pts[i], pts[(i + 1) % len(pts)], 25)) for i in range(len(pts))]
    ka.done(h)
    h.camera([2, 0, 2], 9, [0, 1, 0.01])
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, i) for i in lids]
    return lids


def test_f_is_a_surface_command(h: H):
    """F: curve surface if its grid does not fold (also triangle, hexagon); inward-kinked outline (L shape)
    -> fill surface, without folds. One undo step takes everything back."""
    hexagon = [[2 * np.cos(a), 2 * np.sin(a)] for a in np.linspace(0, 2 * np.pi, 7)[:-1]]
    for poly, kind in (([[0, 0], [4, 0], [2, 3.5]], kf.KIND), (hexagon, kf.KIND),
                       ([[0, 0], [4, 0], [4, 1.5], [1.5, 1.5], [1.5, 4], [0, 4]], ff.KIND)):
        h.new_scene()
        _outline(h, poly)
        h.key(Qt.Key_F)
        s = _surfaces(h)
        assert len(s) == 1, f"{len(s)} surfaces"
        surf_kind = _of(h, s[0])[1].kind
        assert surf_kind == kind, f"{len(poly)}-gon: {surf_kind} instead of {kind}"
        v, t = _mesh(h, s[0])[:2]
        n = np.cross(v[t][:, 1] - v[t][:, 0], v[t][:, 2] - v[t][:, 0])[:, 1]
        p = np.array(poly)
        true = 0.5 * abs(np.dot(p[:, 0], np.roll(p[:, 1], 1)) - np.dot(p[:, 1], np.roll(p[:, 0], 1)))
        assert abs(0.5 * np.abs(n).sum() - true) < 0.01 * true, "surface covers exactly the outline (no fold)"
    h.v.undo()
    assert not _surfaces(h), "one undo step"


def test_loft_order_as_selected_and_middle_shapes(h: H):
    """Skyscraper test 2 (artist): two cross-sections at the bottom, a strongly curved one at the top whose centre lies between the
    others. Selected bottom, bottom, top -> exactly this order (guessed, the upper one would be in the middle). The
    middle cross-section then lies exactly on the curve surface, even if it deviates far from the raw surface."""
    from sketch_machine import loft as L
    h.new_scene()
    oid = ka.object(h)
    t = np.linspace(0, 1, 60)
    a = np.stack([6 + 1.5 * t, np.zeros_like(t), -0.6 + 10.6 * t], 1)
    b = np.stack([2.2 - 3.7 * t, np.full_like(t, 2.5), 1.2 + 7.9 * t], 1)
    c = np.stack([2.1 + 0.9 * t + 1.2 * np.sin(t * 3 * np.pi), np.full_like(t, 3.8), 5.4 - 5.6 * t], 1)
    la, lb, lc = [ka.line(h, oid, p) for p in (a, b, c)]
    ka.done(h)
    guess = L.order([a, b, c])
    assert guess[1] == 2, "test setup: guessed, the upper one would be in the middle"
    s = _loft(h, oid, [la, lb, lc])
    assert _of(h, s)[1].kind == kf.KIND
    border = {x.id for x in _border(h, s)}
    assert la in border and lc in border and lb not in border, "first and last as selected"
    mid = ka.Ref(h, oid, lb)
    assert _on(mid) == s, "middle cross-section shapes the surface"
    verts, tris = _mesh(h, s)[:2]
    size = float(np.linalg.norm(np.ptp(verts, axis=0)))
    d = _dist_to_mesh(mid.points, verts, tris).max()
    # right next to the rail, edge and cross-section hold the same grid node: there the solution averages slightly
    assert d < 0.005 * size, f"middle cross-section {d / size:.2%} beside the surface"


def test_loft_strongly_arched_middle_read_on_the_surface(h: H):
    """Middle cross-section far above the raw surface (Coons from the edge alone): it is not bound by proximity,
    but by its position in the loft - the curve surface passes exactly through it, at every point of the line."""
    h.new_scene()
    oid = ka.object(h)
    rows = []
    for z, lift in ((0.0, 0.0), (3.0, 3.0), (6.0, 0.0)):
        x = np.linspace(-3, 3, 11)  # roughly drawn: few points, distinct corners of the polyline
        rows.append(ka.line(h, oid, np.stack([x, lift * (1 - (x / 3) ** 2), np.full_like(x, z)], 1)))
    ka.done(h)
    s = _loft(h, oid, rows)
    mid = ka.Ref(h, oid, rows[1])
    assert _on(mid) == s
    verts, tris = _mesh(h, s)[:2]
    size = float(np.linalg.norm(np.ptp(verts, axis=0)))
    d = _dist_to_mesh(mid.points, verts, tris)
    assert d.max() < 0.003 * size, f"points beside the surface: {np.round(d / size, 4)}"


def test_loft_selected_surface_does_not_count_in_edge_mode(h: H):
    """After a loft the new surface stays selected. If lines for the next loft are then selected in edge mode,
    it must not count as an additional cross-section."""
    h.new_scene()
    oid = ka.object(h)
    x = np.linspace(-2, 2, 20)
    lines = [ka.line(h, oid, np.stack([x, np.zeros_like(x), np.full_like(x, z)], 1)) for z in (0.0, 3.0, 10.0, 13.0)]
    ka.done(h)
    first = _loft(h, oid, lines[:2])
    assert h.v.selection == [first]
    h.v.edge_selection = []
    h.v._track_pick_order()
    for lid in lines[2:]:
        h.v.edge_selection = h.v.edge_selection + [("line", oid, lid)]
        h.v._track_pick_order()
    second = h.v.do_loft()
    assert second is not None and second != first
    assert _mesh(h, second)[0][:, 2].min() > 9.9, "second loft only through its two lines"


def test_loft_cross_section_from_pieces_via_points(h: H):
    """A cross-section made of two pieces that share a point is one cross-section - combined via the
    curve net, also in the middle of the selection."""
    h.new_scene()
    oid = ka.object(h)
    a = ka.line(h, oid, np.linspace([-2, 0, 0], [2, 0, 0], 20))
    m1 = ka.line(h, oid, np.linspace([-2, 1, 3], [0, 1.5, 3], 10))
    m2 = ka.line(h, oid, np.linspace([0, 1.5, 3], [2, 1, 3], 10))
    b = ka.line(h, oid, np.linspace([-2, 0, 6], [2, 0, 6], 20))
    ka.done(h)
    assert ka.Ref(h, oid, m1).pid(-1) == ka.Ref(h, oid, m2).pid(0), "test setup: the pieces share a point"
    s = _loft(h, oid, [a, m1, m2, b])
    assert _of(h, s)[1].kind == kf.KIND
    border = {x.id for x in _border(h, s)}
    assert a in border and b in border and m1 not in border and m2 not in border
    assert _on(ka.Ref(h, oid, m1)) == s and _on(ka.Ref(h, oid, m2)) == s
