"""Operations on the core from which the tools are built: pure functions that return new parts. The
caller writes them in ONE `Scene.write` (and `remove`) – one undo step.

    split a line, insert a point            split, point_pasted
    double a foreign border line            doubled          (Felix 24.11.: the copy remembers its origin but does not
                                                              follow the original.)
    merge objects                           merged           (… and copy and original become one line again
                                                              if they still lie congruent)

Whoever changes the number or distribution of the points of a line need not update anything on surfaces: following
sees from the geometry beforehand what changed (model._follow). Only when a line is REPLACED by others
(splitting) must the surfaces know who now stands in its place – for that `surfaces_with_replacement`.
"""
from dataclasses import replace

import numpy as np

from . import model
from .model import Geo, Transform, Line

ORIGIN = "origin"  # Line.data[ORIGIN] = (object id, line id) of the original of a doubled border line


def point_pasted(geo, lid, position, t=0.5, node=True):
    """Insert a point into the line, between position and position + 1 at fraction t. -> (Geo, new position).
    Width proportional; the binding to a surface (uv) moves along via the location when following."""
    ln = geo.line(lid)
    assert 0 <= position < len(ln.idx) - 1
    a, b = geo.P[ln.idx[position]], geo.P[ln.idx[position + 1]]
    p = a + t * (b - a)  # (same formula as components.insert_point: bit-identical with the old program)
    row = len(geo.P)
    idx = np.insert(ln.idx, position + 1, row)
    width = np.insert(ln.width, position + 1, ln.width[position] + t * (ln.width[position + 1] - ln.width[position]))
    kn = tuple(sorted({k if k <= position else k + 1 for k in ln.node} | ({position + 1} if node else set())))
    new = replace(ln, idx=idx, width=width, node=kn)  # (on stays as it is: wrong length = "moves along")
    return Geo(np.vstack([geo.P, p[None]]), tuple(new if x.id == lid else x for x in geo.lines),
               model._with_rows(geo.A, 1)), position + 1


TOL = 1e-5  # closer than this = the same point (components.WELD_TOL)
SOFT_MIN = 24  # a piece next to an inserted node gets at least this many points (components.SOFT_MIN_POINTS)


def node(ln):
    """Node positions of a line, ascending, with both ends: [0, …, n - 1] (like components.knots)."""
    n = len(ln.idx)
    return [0, *sorted(k for k in set(ln.node) if 0 < k < n - 1), n - 1]


def _replaced(geo, new):
    """The block with a replaced line; rows that nobody names afterwards drop out."""
    return model._densified(geo.P, tuple(new if x.id == new.id else x for x in geo.lines), geo.A)


def next_position(points, p):
    """(distance, piece i, fraction t) of the position on the polyline nearest to p (like Scene._closest_on)."""
    a, b = points[:-1], points[1:]
    ab = b - a
    t = np.clip(np.einsum("ij,ij->i", p - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-18), 0, 1)
    d = np.linalg.norm(a + ab * t[:, None] - p, axis=1)
    i = int(np.argmin(d))
    return float(d[i]), i, float(t[i])


def densified_around(geo, lid, position):
    """Subdivide finely the two pieces next to the node `position` if they have only few points (a straight line of
    two points would have nothing to bend when dragging softly) – like components._densify_around: evenly by
    arc length, SOFT_MIN points, the new points lie on the old pieces. -> (Geo, new position of the node)
    In the core a position that is not a node can also be connected to another line; such a position becomes
    a node here (otherwise subdividing would lose the connection)."""
    ln = geo.line(lid)
    n = len(ln.idx)
    user = geo.user()
    foreign = {k for k in range(1, n - 1) if any(i != lid for i, _ in user[int(ln.idx[k])])}
    if not foreign <= set(ln.node):
        ln = replace(ln, node=tuple(sorted(set(ln.node) | foreign)))
        geo = _replaced(geo, ln)
    ks = node(ln)
    if position not in ks:
        return geo, position
    j = ks.index(position)
    thin = {(ks[i], ks[i + 1]) for i in (j - 1, j) if 0 <= i < len(ks) - 1 and ks[i + 1] - ks[i] + 1 < SOFT_MIN}
    if not thin:
        return geo, position
    pts, wid = geo.points(ln), ln.width
    new_p, idx, out_w, new_at = [], [int(ln.idx[0])], [float(wid[0])], {0: 0}
    for a, b in zip(ks[:-1], ks[1:]):
        seg, sw, rows = pts[a:b + 1], wid[a:b + 1], [int(r) for r in ln.idx[a:b + 1]]
        if (a, b) in thin:
            arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(seg, axis=0), axis=1))])
            if arc[-1] > 0:
                t = np.linspace(0, arc[-1], SOFT_MIN)
                inner = np.stack([np.interp(t, arc, seg[:, i]) for i in range(3)], axis=1)[1:-1]
                sw = np.interp(t, arc, sw)
                rows = [rows[0]] + [len(geo.P) + len(new_p) + i for i in range(len(inner))] + [rows[-1]]
                new_p.extend(inner)
        idx.extend(rows[1:])
        out_w.extend(float(w) for w in sw[1:])
        new_at[b] = len(idx) - 1
    new = replace(ln, idx=np.array(idx, np.int32), width=np.array(out_w),
                  node=tuple(sorted({new_at[k] for k in ks})))  # (on stays: wrong length = "moves along")
    P = np.vstack([geo.P, np.array(new_p).reshape(-1, 3)])
    return model._densified(P, tuple(new if x.id == lid else x for x in geo.lines),
                              model._with_rows(geo.A, len(new_p))), new_at[position]


def node_inserted(geo, lid, position, t):
    """Set a node on the piece position -> position + 1 at fraction t, like components.insert_point: if the
    position lies practically on an existing point (t < 0.02 or > 0.98), that one becomes the node; otherwise a
    point arises. Afterwards sparsely populated neighbouring pieces are subdivided finely (densified_around).
    -> (Geo, position of the node)"""
    ln = geo.line(lid)
    n = len(ln.idx)
    if t < 0.02 or t > 0.98:
        k = position if t < 0.5 else position + 1
        if 0 < k < n - 1 and k not in ln.node:
            geo = _replaced(geo, replace(ln, node=tuple(sorted(set(ln.node) | {k}))))
    else:
        geo, k = point_pasted(geo, lid, position, t)
    return densified_around(geo, lid, k)


def node_at(geo, lid, point, position=None, t=None, tol=None, hold=False):
    """Node of the line at location point, like network.knot_at: an existing one within tol, otherwise inserted (on the
    piece position at fraction t, without either at the nearest position). Afterwards the node lies exactly on point –
    except with hold, if it existed already (an existing point is then not moved). -> (Geo, position)"""
    point = np.asarray(point, float)
    tol = TOL if tol is None else tol
    ln = geo.line(lid)
    pts = geo.points(ln)
    near = [k for k in node(ln) if np.linalg.norm(pts[k] - point) < tol]
    if near:
        k = min(near, key=lambda j: np.linalg.norm(pts[j] - point))
        if hold:
            return geo, k
    else:
        if position is None:
            _, position, t = next_position(pts, point)
        geo, k = node_inserted(geo, lid, position, t)
    row = model.row_from(geo, lid, k)
    if np.linalg.norm(geo.P[row] - point) > 0:
        geo = model.offset(geo, [row], [point])  # (whoever hangs on the point goes along)
    return geo, k


def connected_at(geo, location, tol=TOL):
    """Deliberately connected (V when moving, Scene.insert_knot_at + network.merge_at): everything that lies exactly at
    location becomes ONE point – nodes of different lines there are merged; a line that only passes there
    (its middle) gets a node at that position and is attached too. The point with the most attached stays.
    If only ONE line lies there, the block stays as it is. -> Geo"""
    location = np.asarray(location, float)
    there = []  # Lines that have a node at location or pass by there
    for ln in geo.lines:
        pts = geo.points(ln)
        if np.any(location < pts.min(axis=0) - tol) or np.any(location > pts.max(axis=0) + tol):
            continue
        if next_position(pts, location)[0] < tol:
            there.append(ln.id)
    if len(there) < 2:
        return geo
    positions = []
    for lid in there:
        pts = geo.points(geo.line(lid))
        near = [k for k in node(geo.line(lid)) if np.linalg.norm(pts[k] - location) < tol]
        if near:
            positions += [(lid, k) for k in near]
        else:
            _, i, t = next_position(pts, location)
            geo, k = node_inserted(geo, lid, i, t)
            positions.append((lid, k))
    # (inserting changes positions only in the line itself and afterwards it is not touched again: the remembered
    # positions still hold – except those of the lines that got a node after them; hence via the location)
    rows = []
    for lid in there:
        ln = geo.line(lid)
        pts = geo.points(ln)
        rows += [int(ln.idx[k]) for k in node(ln) if np.linalg.norm(pts[k] - location) < tol]
    rows = list(dict.fromkeys(rows))
    if len(rows) < 2:
        return geo
    user = geo.user()
    stays = max(rows, key=lambda r: (len(user[r]), -r))
    try:
        return model.connected(geo, stays, [r for r in rows if r != stays])
    except ValueError:  # a line would collapse to a point: no connecting there
        return geo


def node_dissolved(geo, lid, position):
    """Dissolve a corner or an inserted point: the handle disappears, the line stays exactly as it is
    (components.dissolve). Ends and the seam cannot be dissolved, nor can a position with another line attached
    (there the node is the connection). -> Geo or None (rejected)"""
    ln = geo.line(lid)
    n = len(ln.idx)
    if not 0 < position < n - 1 or position not in ln.node:
        return None
    row = int(ln.idx[position])
    if len(geo.user()[row]) > 1:
        return None
    return _replaced(geo, replace(ln, node=tuple(k for k in ln.node if k != position)))


def split(geo, lid, position, new_id):
    """Split the line at an inner position in two: lid keeps the start, new_id gets the end; both name
    the same row at the cut (they stay connected). -> (Geo, {lid: (lid, new_id)}) – the replacement for
    surfaces_with_replacement. A closed line becomes open in the process (two pieces meeting at both ends)."""
    ln = geo.line(lid)
    assert 0 < position < len(ln.idx) - 1, "splitting happens at an inner position"
    assert geo.line(new_id) is None

    def piece(i, a, b):
        on_surface = None
        if ln.on_surface is not None:
            uv = ln.on_surface[1][a:b] if len(ln.on_surface[1]) == len(ln.idx) else ln.on_surface[1][:0]
            on_surface = (ln.on_surface[0], uv) if len(ln.on_surface) < 3 else (ln.on_surface[0], uv, ln.on_surface[2][a:b])
        kn = tuple(sorted({k - a for k in ln.node if a <= k < b} | {0, b - a - 1}))
        return Line(i, ln.idx[a:b], ln.width[a:b], kn, on_surface, ln.data)

    first, second = piece(lid, 0, position + 1), piece(new_id, position, len(ln.idx))
    lines = []
    for x in geo.lines:
        lines += [first, second] if x.id == lid else [x]
    return Geo(geo.P, tuple(lines), geo.A), {lid: (lid, new_id)}


def surfaces_with_replacement(surfaces, replacement):
    """Surfaces in whose border/cross-sections/longitudinal lines a replaced line stands name the chain of its pieces
    there. (In the old model `split_map` did that for the whole scene; here it stands on the surface itself.)"""
    def entry(e):
        ids = e if isinstance(e, tuple) else (e,)
        if not any(i in replacement for i in ids):
            return e
        out = tuple(j for i in ids for j in replacement.get(i, (i,)))
        return out[0] if len(out) == 1 else out

    out = []
    for fl in surfaces:
        border = tuple(entry(e) for e in fl.border)
        if border != fl.border:
            data = dict(fl.data)
            net = data.get("net")
            if net is not None:  # curve surface: the net lines are chains too
                data["net"] = dict(net, **{k: tuple((entry(tuple(ids)), at) for ids, at in net[k]) for k in ("u", "v")})
            fl = replace(fl, border=border, data=data)
        out.append(fl)
    return tuple(out)


def doubled(source, lid, target, new_id):
    """Copy a line of object `source` into object `target` (foreign border line for a surface): an
    independent line at the same place in space, with its own points, that only remembers its origin.
    -> new geometry for target"""
    ln = source.geo.line(lid)
    pts = target.transform.local(source.transform.world(source.geo.points(ln)))
    data = dict(ln.data)
    data[ORIGIN] = (source.id, lid)
    return model.with_line(target.geo, new_id, pts, width=ln.width, node=ln.node, data=data)


def _converted(fl, f):
    """Convert what stands in a surface record as locations (last shape, fixed cross-sections) into another transform."""
    data = dict(fl.data)
    if data.get("shape") is not None:
        shape = data["shape"]
        data["shape"] = (f(shape[0]),) + tuple(shape[1:]) if isinstance(shape, tuple) else f(shape.reshape(-1, 3)).reshape(shape.shape)
    if data.get("fixed"):
        data["fixed"] = tuple((k, f(p)) for k, p in data["fixed"])
    return replace(fl, data=data)


def merged(a, b, tol=1e-9):
    """Put object b into object a: merge geometry (b is converted into the transform of a), surfaces and paint layer
    move along. If a line carries the origin of a line of the other object and copy and original still lie
    congruent, they become ONE line again (the original stays; whoever named the copy names the original).
    If either was deformed, both stay. -> (parts for a as dict, report)
    Afterwards: scene.write(a.id, **parts); scene.remove(b.id)."""
    f = lambda p: a.transform.local(b.transform.world(np.asarray(p, float)))
    n = len(a.geo.P)
    lines = list(a.geo.lines) + [replace(ln, idx=ln.idx + n) for ln in b.geo.lines]
    P = np.vstack([a.geo.P, f(b.geo.P)])
    A = None
    if a.geo.A is not None or b.geo.A is not None:
        neutral = lambda g: np.tile(model.NEUTRAL, (len(g.P), 1)) if g.A is None else g.A
        A = np.vstack([neutral(a.geo), neutral(b.geo)])
    geo = Geo(P, tuple(lines), A)
    surfaces = tuple(a.surfaces) + tuple(_converted(fl, f) for fl in b.surfaces)
    paint = tuple(a.paint) + tuple(replace(s, points=f(s.points)) if s.points is not None else s for s in b.paint)
    report = {"merged": 0, "deformed": []}
    existing = {ln.id: ln for ln in geo.lines}
    for copy in list(geo.lines):
        origin = copy.data.get(ORIGIN)
        if origin is None or origin[0] not in (a.id, b.id) or origin[1] not in existing or existing[origin[1]] is copy:
            continue
        original = existing[origin[1]]
        pk, po = geo.P[copy.idx], geo.P[original.idx]
        equal = len(pk) == len(po) and float(np.abs(pk - po).max()) <= tol
        rotated = len(pk) == len(po) and float(np.abs(pk - po[::-1]).max()) <= tol
        if not (equal or rotated):
            report["deformed"].append((copy.id, original.id))
            continue
        # merge rows of the copy with those of the original (whoever hung on the copy now hangs on the original) …
        target = original.idx if equal else original.idx[::-1]
        remap = np.arange(len(geo.P))
        remap[copy.idx] = target
        lines_2 = model.with_junction(tuple(replace(ln, idx=remap[ln.idx]) for ln in geo.lines if ln.id != copy.id),
                                               target.tolist())
        geo = model._densified(geo.P, lines_2, geo.A)
        # … and in the surfaces the original stands where the copy stood
        surfaces = surfaces_with_replacement(surfaces, {copy.id: (original.id,)})
        existing = {ln.id: ln for ln in geo.lines}
        report["merged"] += 1
    return {"geo": geo, "surfaces": surfaces, "paint": paint}, report


class DragIds:
    """Ids of a drag: a drag writes from the start on every mouse movement (Scene.discard, then everything anew) – and
    thereby hands out the same ids in the same order. The result then does not depend on how often it was written;
    only when a movement needs more does it fetch new ones from the scene. Call: one id; from_front(): the
    next movement begins."""

    def __init__(self, scene):
        self.scene, self.entry_list, self.i = scene, [], 0

    def __call__(self):
        if self.i == len(self.entry_list):
            self.entry_list.append(self.scene.new_id())
        self.i += 1
        return self.entry_list[self.i - 1]

    def from_front(self):
        self.i = 0

