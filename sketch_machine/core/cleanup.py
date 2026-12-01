"""Cleanup on the core (Ctrl+F, Ctrl+Shift+F, menu "Aufräumen") - pure functions on the geometry of ONE object:
connecting only happens within one object (object islands), the geometry of other objects is never shown to them.
The caller writes the result per object in ONE Scene.write and closes the step.

    ends_welded   close gaps: line ends that are closer in space than the reach become one point
    ends_on_lines     a loose end near a line lands exactly on it (T-junction, the line stays whole)
    merged         two lines that continue each other at one end without a kink and where nothing else
                         ends, become one
    crossings_connected the connection rule of drawing applied to existing lines: loose ends snap to points and
                         lines within reach; where they cross other lines in space, a shared point is created

The rules and tolerances are those of the old program (CleanupMixin._weld_ends, _weld_onto_lines, fuse_lines,
connect_crossings). Distances in space (the reach of the cleanup) apply in the world: the functions receive
the transform of the object and measure at the world locations; moving happens in the coordinates of the object.

`in_range(lid, position, location)` says which ends the cleanup may move (the selection; location: where the end currently
lies in the world); all other ends of the object count as anchors that the selected ones move to. `visible`: identifiers of the lines that take part at all.
"""
from dataclasses import replace

import numpy as np

from .. import fill
from . import model
from . import tool as wz
from . import draw as zn
from .move import points_dragged
from .model import Line
from .tool import TOL, node


def ends(geo, visible=None):
    """[(line id, position)] of the ends of all lines - a closed line has one (its seam)."""
    out = []
    for ln in geo.lines:
        if visible is not None and ln.id not in visible:
            continue
        out.append((ln.id, 0))
        if not ln.closed:
            out.append((ln.id, len(ln.idx) - 1))
    return out


def _length(p):
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())


def end_dragged(geo, transform, lid, position, target_world):
    """Pull a line end to target (in the world) (CleanupMixin._move_end): if something already hangs on it, the point
    goes along with everything connected, softly as when dragging in point mode; otherwise the movement tapers off
    over the whole line to the other end (linear by arc length). -> (Geo, 1 if it moved, otherwise 0)"""
    ln = geo.line(lid)
    row = int(ln.idx[position])
    d = transform.inv @ (np.asarray(target_world, float) - transform.world(geo.P[row]))  # the movement in object coordinates
    if np.linalg.norm(transform.a @ d) < 1e-12:
        return geo, 0
    if len(geo.user()[row]) > 1:
        return points_dragged(geo, [(lid, position)], push=d), 1
    pts = geo.points(ln)
    arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    t = arc / max(arc[-1], 1e-12)
    w = t if position else 1 - t
    P = geo.P.copy()
    P[ln.idx] = pts + w[:, None] * d
    P[row] = geo.P[row] + d
    return model.Geo(P, geo.lines, geo.A), 1


def node_merged(geo, location, tol=TOL):
    """All nodes exactly at location (object coordinates) become one point (network.merge_at) - the point with the
    most hanging on it stays. -> (Geo, number of merged points)"""
    location = np.asarray(location, float)
    rows = []
    for ln in geo.lines:
        pts = geo.points(ln)
        rows += [int(ln.idx[k]) for k in node(ln) if np.linalg.norm(pts[k] - location) < tol]
    rows = list(dict.fromkeys(rows))
    if len(rows) < 2:
        return geo, 0
    user = geo.user()
    stays = max(rows, key=lambda r: (len(user[r]), -r))
    try:
        return model.connected(geo, stays, [r for r in rows if r != stays]), len(rows) - 1
    except ValueError:  # a line would collapse onto one point: no connecting there
        return geo, 0


def ends_welded(geo, transform, tol, in_range, visible=None):
    """Close gaps (CleanupMixin._weld_ends): line ends that are closer than tol in space become one point. An end
    with something already hanging on it stays put and the loose ones come to it (otherwise it would drag everything
    connected); otherwise the selected ends come to the remaining ones, otherwise they meet in the middle. A short
    line (below 3 x tol) does not pull both ends onto one point. -> (Geo, count)"""
    all_items = ends(geo, visible)
    if len(all_items) < 2:
        return geo, 0
    world = lambda g, lid, k: transform.world(g.P[int(g.line(lid).idx[k])])
    locations = np.array([world(geo, lid, k) for lid, k in all_items])
    groups = {}
    for e, node in zip(all_items, fill.cluster_endpoints(locations, tol)):
        groups.setdefault(node, []).append(e)
    made = 0
    for members in groups.values():
        if len(members) < 2:
            continue
        short = {lid for lid, k in members if k == 0 and any(o == lid and ok != 0 for o, ok in members)
                and _length(transform.world(geo.points(geo.line(lid)))) < 3 * tol}
        members = [(lid, k) for lid, k in members if lid not in short]
        inside = {(lid, k): in_range(lid, k, world(geo, lid, k)) for lid, k in members}
        my = [e for e in members if inside[e]]
        if not my or len(members) < 2:
            continue
        user = geo.user()
        anchor = [world(geo, lid, k) for lid, k in members if not inside[(lid, k)]]
        held = [world(geo, lid, k) for lid, k in members if len(user[int(geo.line(lid).idx[k])]) > 1]
        target = np.mean(held or anchor or [world(geo, lid, k) for lid, k in my], axis=0)
        here = 0
        for lid, k in my:
            k = 0 if k == 0 else len(geo.line(lid).idx) - 1  # (positions do not change when dragging, but better safe than sorry)
            geo, n = end_dragged(geo, transform, lid, k, target)
            here += n
        geo, merged = node_merged(geo, transform.local(target))
        made += here or (1 if merged else 0)
    return geo, made


def _open_ends(geo, visible=None):
    """Ends with no other end at them (exactly, up to TOL) - an end in the middle of another
    line (T-junction) counts as open."""
    all_items = ends(geo, visible)
    locations = np.array([geo.P[int(geo.line(lid).idx[k])] for lid, k in all_items]).reshape(-1, 3)
    out = []
    for i, e in enumerate(all_items):
        d = np.linalg.norm(locations - locations[i], axis=1)
        d[i] = np.inf
        if not (d < TOL).any():
            out.append(e)
    return out


def ends_on_lines(geo, transform, tol, in_range, visible=None):
    """A loose end closer than tol (in space) to another line lands exactly on it, and the line gets a point there
    that both share (CleanupMixin._weld_onto_lines; the line stays whole). -> (Geo, count)"""
    made = 0
    for lid, k in _open_ends(geo, visible):
        ln = geo.line(lid)
        k = 0 if k == 0 else len(ln.idx) - 1
        p = transform.world(geo.P[int(ln.idx[k])])
        if not in_range(lid, k, p):
            continue
        best = None
        for o in geo.lines:
            if o.id == lid or (visible is not None and o.id not in visible) or len(o.idx) < 2:
                continue
            pts = transform.world(geo.points(o))
            if np.any(p < pts.min(axis=0) - tol) or np.any(p > pts.max(axis=0) + tol):
                continue
            d, i, t = wz.next_position(pts, p)
            if d < tol and (best is None or d < best[0]):
                best = (d, pts[i] + t * (pts[i + 1] - pts[i]), o.id)
        if best is None:
            continue
        geo, n = end_dragged(geo, transform, lid, k, best[1])
        made += n
        # T-junction: the line gets a node there (exactly at the location of the end), both share it; it stays whole
        geo = zn.connected(geo, lid, k, geo.P[int(geo.line(lid).idx[k])], best[2])
    return geo, made


def _direction(pts, position, gone):
    """Direction in which the line runs out at this end - measured over a distance away (not just the last piece,
    which jitters on freehand lines; CleanupMixin._end_direction)."""
    p = pts if position else pts[::-1]
    seg = np.linalg.norm(np.diff(p[::-1], axis=0), axis=1)
    k = int(np.searchsorted(np.cumsum(seg), gone)) + 1
    d = p[-1] - p[-1 - min(k, len(p) - 1)]
    n = np.linalg.norm(d)
    return d / n if n > 1e-12 else None


def _merged_pair(geo, surfaces, a, ea, b, eb):
    """Make a and b at the common end ONE line (CleanupMixin._fuse_pair): it keeps the identifier of a, the meeting
    point is the middle of the two ends; b is dropped, surfaces name a in its place."""
    la, lb = geo.line(a), geo.line(b)
    na, nb = len(la.idx), len(lb.idx)
    forward_a, forward_b = ea == na - 1, eb == 0
    ia, wa = (la.idx, la.width) if forward_a else (la.idx[::-1], la.width[::-1])
    ib, wb = (lb.idx, lb.width) if forward_b else (lb.idx[::-1], lb.width[::-1])
    ka = {k if forward_a else na - 1 - k for k in node(la)}
    kb = {k if forward_b else nb - 1 - k for k in node(lb)}
    hit = int(ia[-1])
    P = geo.P.copy()
    P[hit] = (geo.P[ia[-1]] + geo.P[ib[0]]) / 2
    idx = np.concatenate([ia, ib[1:]])
    width = np.concatenate([wa[:-1], [(wa[-1] + wb[0]) / 2], wb[1:]])
    kn = ({k for k in ka if k != na - 1} | {na - 1 + k for k in kb if k != 0} | {0, len(idx) - 1})
    on_surface = None
    if la.on_surface is not None and lb.on_surface is not None and la.on_surface[0] == lb.on_surface[0]:
        on_surface = (la.on_surface[0], np.zeros((0, 2)))  # (wrong length: the follow rebinds via the location)
    data = dict(la.data)
    if model.lies(la.data) != model.lies(lb.data):
        data = model.without_lies(data)
    if not (la.data.get("created") and lb.data.get("created")):
        data.pop("created", None)
    new = Line(a, idx, width, tuple(sorted(kn)), on_surface, data)
    lines = tuple(new if x.id == a else x for x in geo.lines if x.id != b)
    lines = model.with_junction(lines, [hit])
    geo = model._densified(P, lines, geo.A)  # (two halves of a circle: closed, one row at the seam)
    return geo, _without_double(wz.surfaces_with_replacement(surfaces, {b: (a,)}))


def _without_double(surfaces):
    """Chains in the border in which the same line appears twice in a row after merging name it once."""
    def entry(e):
        if not isinstance(e, tuple):
            return e
        out = tuple(i for n, i in enumerate(e) if n == 0 or e[n - 1] != i)
        return out[0] if len(out) == 1 else out
    out = []
    for fl in surfaces:
        border = tuple(entry(e) for e in fl.border)
        if border != fl.border:
            data = dict(fl.data)
            net = data.get("net")
            if net is not None:
                data["net"] = dict(net, **{k: tuple((entry(tuple(ids)), at) for ids, at in net[k]) for k in ("u", "v")})
            fl = replace(fl, border=border, data=data)
        out.append(fl)
    return tuple(out)


def merged(geo, surfaces, transform, tol, in_range, measure_path, max_grad, positions=None, visible=None):
    """Merge lines (CleanupMixin.fuse_lines): if exactly two line ends are closer than tol to each other in space
    (no node with three or more ends), both lines belong to the scope, and one continues into the other without a
    kink (below max_grad, measured via measure_path(location in the world) - at most a tenth of the shorter line),
    they become ONE line. positions: selected points (world locations) - then only there. Several passes (chains).
    -> (Geo, surfaces, count)"""
    made = 0
    while True:
        all_items = [(lid, k) for lid, k in ends(geo, visible) if not geo.line(lid).closed]
        if not all_items:
            break
        locations = np.array([transform.world(geo.P[int(geo.line(lid).idx[k])]) for lid, k in all_items])
        users = {}
        for e, node in zip(all_items, fill.cluster_endpoints(locations, tol)):
            users.setdefault(node, []).append(e)
        used, pairs = set(), []
        for members in users.values():
            if len(members) != 2:
                continue
            (a, ea), (b, eb) = members
            if a == b or a in used or b in used:
                continue
            hit = transform.world(geo.P[int(geo.line(a).idx[ea])])
            if not (in_range(a, ea, hit) and in_range(b, eb, transform.world(geo.P[int(geo.line(b).idx[eb])]))):
                continue
            if positions is not None and (not len(positions) or np.linalg.norm(positions - hit, axis=1).min() > tol):
                continue
            pa, pb = transform.world(geo.points(geo.line(a))), transform.world(geo.points(geo.line(b)))
            gone = min(0.1 * min(_length(pa), _length(pb)), measure_path(hit))
            existing, db = _direction(pa, ea, gone), _direction(pb, eb, gone)
            if existing is None or db is None or existing @ -db < np.cos(np.radians(max_grad)):
                continue
            used.update((a, b))
            pairs.append((a, ea, b, eb))
        if not pairs:
            break
        for a, ea, b, eb in pairs:
            geo, surfaces = _merged_pair(geo, surfaces, a, ea, b, eb)
            made += 1
    return geo, surfaces, made


def crossings_connected(geo, lines, reach, visible=None, mirror=None):
    """The connection rule of drawing applied to existing lines (CleanupMixin.connect_crossings): loose ends of the
    lines snap to a point or line within reach (draw.end_target; reach(location in the object) ->
    (point, line) in object units), otherwise to the mirror plane of a symmetry (mirror(location in the object) -> location or
    None); where they cross another visible line of the object in space, a shared point is created.
    -> (Geo, connected ends, crossings)"""
    free_before = zn.topology(geo)["free_ends"]
    for lid in lines:
        for side in (0, 1):
            ln = geo.line(lid)
            if ln is None or ln.closed:
                break
            k = len(ln.idx) - 1 if side else 0
            if not zn._loose(geo, lid, k):
                continue
            tp, tl = reach(geo.P[int(ln.idx[k])])
            find = zn.end_target(geo, lid, k, tp, tl, visible=visible)
            if find is not None:
                location, on_line, target = find
                partner_loose = target != lid and not on_line and zn._loose(
                    geo, target, min(node(geo.line(target)), key=lambda j: np.linalg.norm(geo.points(geo.line(target))[j] - location)))
                geo = zn.connected(geo, lid, k, location, target)
                if partner_loose:
                    k = zn._end(geo, lid, side)
                    line = zn.end_target(geo, lid, k, tp, tl, excluding=(target,), only_lines=True, visible=visible)
                    if line is not None:
                        geo = zn.connected(geo, lid, k, line[0], line[2])
            elif mirror is not None:
                location = mirror(geo.P[int(ln.idx[k])])
                if location is not None:
                    geo = zn.connected(geo, lid, k, location)
        if geo.line(lid) is not None:
            geo = zn._closed(geo, lid)
    connected_ends = max(0, free_before - zn.topology(geo)["free_ends"])
    crossings = 0
    seen = set()
    for lid in lines:
        for o in [x.id for x in geo.lines]:
            if o == lid or (o, lid) in seen or (visible is not None and o not in visible):
                continue
            seen.add((lid, o))
            if geo.line(lid) is None or geo.line(o) is None:
                continue
            geo, n = zn.crossed(geo, lid, o, zn.cross_tol(geo.line(lid).width, geo.line(o).width))
            crossings += n
    return geo, connected_ends, crossings


# ------------------------------------------------------------------------------------------- menu "Aufräumen"
# (cleanup.py of the old program; per function as there, on the geometry of one object)

STRAIGHT_REL = 0.02  # a piece between two points counts as almost straight up to this deviation (share of the length)
TINY_REL = 0.002  # a line counts as tiny below this share of the scene size


def scene_size(scene):
    """Diagonal of all line points of the scene in the world (yardstick for "tiny" and "double")."""
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for o in scene.objects.values():
        if o.kind == "lines" and len(o.geo.P):
            w = o.world()
            lo, hi = np.minimum(lo, w.min(axis=0)), np.maximum(hi, w.max(axis=0))
    return float(np.linalg.norm(hi - lo)) if np.isfinite(lo).all() else 1.0


def pasted_dissolved(geo, transform, lines):
    """Dissolve inserted points: inner nodes that are not a real corner (the line stays as it is; one with another
    line hanging on it stays - there it is the connection). -> (Geo, count)"""
    made = 0
    for lid in lines:
        ln = geo.line(lid)
        if ln is None:
            continue
        corners = set(zn.corners(transform.world(geo.points(ln))))
        for k in sorted(set(ln.node), reverse=True):
            if 0 < k < len(ln.idx) - 1 and k not in corners:
                new = wz.node_dissolved(geo, lid, k)
                if new is not None:
                    geo, made = new, made + 1
    return geo, made


def straightened(geo, lines):
    """Pull almost straight pieces between two points (corners, ends) exactly straight - corners and point count stay
    (a straight line stays straight in the object as in the world). A point with another line hanging on it goes along.
    -> (Geo, number of pieces)"""
    P, made = geo.P.copy(), 0
    for lid in lines:
        ln = geo.line(lid)
        if ln is None:
            continue
        ks = node(ln)
        for a, b in zip(ks[:-1], ks[1:]):
            if b - a < 2:
                continue
            seg = P[ln.idx[a:b + 1]]
            chord = seg[-1] - seg[0]
            n = float(np.linalg.norm(chord))
            if n < 1e-12:
                continue
            u = chord / n
            rel = seg - seg[0]
            dev = float(np.linalg.norm(rel - np.outer(rel @ u, u), axis=1).max())
            if 1e-9 < dev <= STRAIGHT_REL * n:
                t = np.maximum.accumulate(np.clip(rel @ u / n, 0, 1))  # (the order stays)
                P[ln.idx[a + 1:b]] = (seg[0] + np.outer(t, chord))[1:-1]
                made += 1
    return (model.Geo(P, geo.lines, geo.A) if made else geo), made


def tiny(geo, transform, lines, limit):
    """Lines that are shorter than limit in the world (remnants of misclicks) -> [line id]"""
    return [lid for lid in lines if geo.line(lid) is not None
            and _length(transform.world(geo.points(geo.line(lid)))) < limit]


def double(geo, surfaces, lines, tol):
    """Lines that lie on another one (same shape, also reversed and with a different point count; topology.same_shape)
    -> {duplicate line id: the one that stays}. One running in reverse stays if a surface names it (an
    ordered outline would twist)."""
    import types

    from .. import topology
    named = {i for fl in surfaces for e in fl.border for i in (e if isinstance(e, tuple) else (e,))}
    ans = lambda lid: types.SimpleNamespace(points=geo.points(geo.line(lid)))
    seen, out = [], {}
    for lid in lines:
        ln = geo.line(lid)
        if ln is None or len(ln.idx) < 2:
            continue
        c, keep = ans(lid), None
        for o in seen:
            op = ans(o).points
            equal = np.linalg.norm(op[0] - c.points[0]) < tol and np.linalg.norm(op[-1] - c.points[-1]) < tol
            rotated = np.linalg.norm(op[0] - c.points[-1]) < tol and np.linalg.norm(op[-1] - c.points[0]) < tol
            if (equal or rotated) and topology.same_shape(ans(o), c, tol) and (equal or lid not in named):
                keep = o
                break
        if keep is not None:
            out[lid] = keep
        else:
            seen.append(lid)
    return out
