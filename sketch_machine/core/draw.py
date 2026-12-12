"""Drawing a stroke on the core - a pure function: from the geometry of an object, the points of the new
stroke (relative to the object), its widths and what the mouse has snapped to, the new geometry results.

    geo, report = stroke(obj.geo, scene.new_id(), points, widths, magnet=(tol_point, tol_line), on_surface=(fid, empty))
    scene.write(obj.id, geo=geo)        # the follow binds the stroke to the surface

The rules and tolerances are those of the old program (SnapMixin._resolve_stroke - deleted in wave 3b, the state
is in tests/assets/kern_zeichnen_alt.json -, network.connect_crossings):

  1. Nodes: the ends and the corners (components.detect_corners), determined once when drawing.
  2. A node exactly on an existing point of the object (closer than TOL) is the same point from the start.
  3. Ends: what the caller specifies (ends: place and line, e.g. the border of the surface that the stroke
     ran over) applies. Otherwise the magnet searches (magnet: reaches for points and lines in object units): an
     existing point, otherwise the nearest position of a line - the end moves exactly there; in the middle of a
     line a point is created there that both share (the line stays whole). The own other end takes precedence
     (the stroke closes): closed means ONE row at the seam.
  4. Crossings with lines of the same object (cross): a shared point, both lines stay whole - not at
     the ends of the stroke; an already nearby shared point counts as the same crossing; a nearby free node
     of the stroke merges into the crossing.

Connecting only happens within the object - the geometry of other objects is never shown to this function.
What depends on the view (pixels -> reach, which lines are visible, which surface is drawn on)
is determined by the caller and passed in as numbers and lists.
"""
import types
from dataclasses import replace

import numpy as np

from .. import components, network
from . import model
from . import tool as wz
from .curve_surface import BIND_TOL
from .tool import TOL, node


def corners(points):
    """Positions where the stroke kinks (as when drawing in the old program)."""
    return [int(k) for k in components.detect_corners(np.asarray(points, float))]


def cross_tol(width_a, width_b):
    """Lines cross if they visibly touch: centres closer than half the mean stroke width
    (in the old program SnapMixin._cross_tol)."""
    wa = float(np.mean(width_a)) if len(width_a) else 0.0
    wb = float(np.mean(width_b)) if len(width_b) else 0.0
    return max(0.25 * (wa + wb), 1e-5)


def cross_candidates(geo, surfaces=(), fid=None, plane=None):
    """Lines with which a stroke forms crossings (in the old program SnapMixin._connect_crossings_of): on a surface its
    border lines (cross sections, longitudinal lines) and the lines on it; on a drawing plane or a mesh the lines
    of the same plane. A free stroke forms none. -> line ids"""
    if fid is not None:
        border = set()
        for fl in surfaces:
            if fl.id == fid:
                border = {i for e in fl.border for i in (e if isinstance(e, tuple) else (e,))}
        return [ln.id for ln in geo.lines if ln.id in border or (ln.on_surface is not None and ln.on_surface[0] == fid)]
    if plane is not None:
        return [ln.id for ln in geo.lines if model.lies(ln.data) == plane]
    return []


def _loose(geo, lid, position):
    """Do fewer than two edges hang on this node? (network.degree < 2: an open end with nothing else
    hanging on it)"""
    grad = 0
    for i, k in geo.user()[model.row_from(geo, lid, position)]:
        o = geo.line(i)
        grad += 1 if k in (0, len(o.idx) - 1) else 2
        if o.closed and k == 0:
            grad += 1  # the seam: two edges
    return grad < 2


def end_target(geo, lid, position, tol_point, tol_line, at=None, excluding=(), only_lines=False, visible=None):
    """Where does the end `position` of line lid snap to? (in the old program SnapMixin._end_target) An existing node within tol_point,
    otherwise the nearest position of a line within tol_line; the own other end takes precedence if it is near and
    the distance is clearly shorter than the stroke. The same condition applies to the point where the other end already
    hangs: this end only snaps there if the stroke really closes - a short stroke next to a
    node would otherwise collapse onto one point or become a tiny loop through it (review R, A5).
    at: search from this place instead of from the end (smoothing: the position
    under the mouse). visible: only these line ids (None: all). -> (place, on a line?, line id) or None"""
    ln = geo.line(lid)
    own = geo.points(ln)
    p = np.asarray(own[position] if at is None else at, float)
    length = float(np.linalg.norm(np.diff(own, axis=0), axis=1).sum())
    other = int(ln.idx[0 if position else -1])  # the row of the own other end
    closes = lambda d: d < 0.25 * length
    # If this end already hangs on a point of other lines (started exactly on it), it does not move to the own other
    # end - it would take along what hangs on the point. Then the other end comes to it (review R, A4).
    hangs = len(geo.user()[int(ln.idx[position])]) > 1
    best_point = best_line = own_end = None
    for o in geo.lines:
        self = o.id == lid
        if len(o.idx) < 2 or o.id in excluding or (visible is not None and o.id not in visible and not self):
            continue
        pts = geo.points(o)
        if np.any(p < pts.min(axis=0) - tol_line) or np.any(p > pts.max(axis=0) + tol_line):
            continue
        for j in node(o):
            if self and (j == position or abs(j - position) < len(pts) // 2):
                continue  # the own end only with the other end (the stroke closes)
            d = float(np.linalg.norm(pts[j] - p))
            if self:
                if not hangs and j in (0, len(pts) - 1) and d < tol_point and closes(d) and (own_end is None or d < own_end[0]):
                    own_end = (d, pts[j].copy(), o.id)
                continue
            if int(o.idx[j]) == other and not closes(d):
                continue
            if d < tol_point and (best_point is None or d < best_point[0]):
                best_point = (d, pts[j].copy(), o.id)
        if self:
            continue
        d, i, t = wz.next_position(pts, p)
        location = pts[i] + t * (pts[i + 1] - pts[i])
        if (o.idx == other).any() and np.linalg.norm(location - geo.P[other]) < tol_point and not closes(d):
            continue  # (the position would lie at the point where the other end hangs)
        if d < tol_line and (best_line is None or d < best_line[0]):
            best_line = (d, location, o.id)
    if own_end is not None and not only_lines:
        return own_end[1], False, own_end[2]
    if best_point is not None and not only_lines:
        return best_point[1], False, best_point[2]
    if best_line is not None:
        return best_line[1], True, best_line[2]
    return None


def connected(geo, lid, position, location, users=None):
    """The end `position` of line lid moves to location - with everything that already hangs on it - and is connected there with line
    `users`: at its node there, otherwise it gets a point at this position (it stays whole).
    (in the old program: network.move_point, knot_at, join.) users None or the line itself: only the
    place. If the other end of a stroke of only two points already hangs exactly there, it stays at the place (connected, the
    line would collapse onto one point - stroke discards such a stroke). -> Geo"""
    geo = model.offset(geo, [model.row_from(geo, lid, position)], [np.asarray(location, float)])
    if users is not None and users != lid:
        geo, j = wz.node_at(geo, users, location)
        target, ln = model.row_from(geo, users, j), geo.line(lid)
        if set(int(r) for r in ln.idx) - {int(ln.idx[position])} != {target}:
            geo = model.connected(geo, target, model.row_from(geo, lid, position))
    return geo


def _end(geo, lid, side):
    return len(geo.line(lid).idx) - 1 if side else 0


def _closed(geo, lid):
    """If the ends lie on each other, the line is closed: one row at the seam."""
    ln = geo.line(lid)
    if len(ln.idx) > 2 and ln.idx[0] != ln.idx[-1] and np.linalg.norm(geo.P[ln.idx[0]] - geo.P[ln.idx[-1]]) < TOL:
        geo = model.connected(geo, int(ln.idx[0]), int(ln.idx[-1]))
    return geo


def _free_node(geo, lid, point, radius):
    """Inner node of the line closer than radius to point, with no other line hanging on it - or None
    (network._free_knot_near)."""
    ln = geo.line(lid)
    pts, n, user = geo.points(ln), len(ln.idx), geo.user()
    near = [k for k in node(ln) if 0 < k < n - 1 and np.linalg.norm(pts[k] - point) < radius
           and len(user[int(ln.idx[k])]) <= 1]
    return min(near, key=lambda k: np.linalg.norm(pts[k] - point)) if near else None


def crossed(geo, lid, other, tol, radius=None):
    """At every crossing of line lid with line `other` a shared point; both stay whole
    (network.connect_crossings). Crossings at the ends of lid do not count (the rule for ends connects there).
    radius: if the two already have a shared point this close, it is the same crossing. -> (Geo, count)"""
    if other == lid or geo.line(other) is None:
        return geo, 0
    radius = tol if radius is None else max(radius, tol)
    view = lambda i: types.SimpleNamespace(points=np.asarray(geo.points(geo.line(i))))
    made = 0
    for _pa, m in network.crossings(view(lid), view(other), tol):
        ln, o = geo.line(lid), geo.line(other)
        cp, op = geo.points(ln), geo.points(o)
        # m lies on the existing line: it stays as it is - the new stroke comes to it
        if min(np.linalg.norm(cp[0] - m), np.linalg.norm(cp[-1] - m)) < tol:
            continue
        shared = set(int(r) for r in ln.idx) & set(int(r) for r in o.idx)
        if any(int(ln.idx[k]) in shared and np.linalg.norm(cp[k] - m) < radius for k in range(len(ln.idx))):
            continue
        if not any(np.linalg.norm(op[k] - m) < tol for k in node(o)):
            # an own, otherwise unconnected node very close (the corner detected when drawing, where the stroke kinks over
            # a fold) merges into the crossing: dissolved, no second point next to it
            free = _free_node(geo, lid, m, radius)
            if free is not None:
                geo = wz.node_dissolved(geo, lid, free)
        geo, kb = wz.node_at(geo, other, m, tol=tol, hold=True)
        geo, ka = wz.node_at(geo, lid, geo.P[model.row_from(geo, other, kb)], tol=tol, hold=True)
        geo = model.connected(geo, model.row_from(geo, other, kb), model.row_from(geo, lid, ka))
        made += 1
    return geo, made


def stroke(geo, lid, points, width=0.02, *, ends=(None, None), magnet=None, hint=None, visible=None,
           cross=(), radius=None, on_surface=None, data=None):
    """A new stroke in the object. -> (Geo, report) - or (geo, None) if the stroke has no length (also if
    both ends snap to the same point).

        points, width   the stroke relative to the object; its width per point (or a number)
        ends            per end (start, end) None or what the mouse snapped to: (place, line id or None) -
                         also a list of these, applied one after another. An end connected in this way no longer searches.
        magnet           None (off) or (reach point, reach line) in object units, also a pair per end:
                         ends without a specification snap to points and lines of the own object
        hint          with smoothing: the place under the mouse (where the end of the stroke wanted to go)
        visible         line ids the magnet snaps to (None: all of the object)
        cross          line ids with which the stroke forms crossings (cross_candidates), in this order
        radius           reach "same crossing" (in the old program SNAP_PX at the depth of the stroke)
        on_surface              (surface id, empty uv): the stroke was drawn on this surface - the follow binds it
    """
    pts = np.asarray(points, float).reshape(-1, 3)
    n = len(pts)
    if n < 2 or float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()) < 1e-7:
        return geo, None  # stroke without length (Scene.add_curve)
    assert geo.line(lid) is None, f"line id {lid} already exists"
    prior = geo
    kn = [0, *corners(pts), n - 1]
    # a node exactly on an existing point of the object: the same point (in the old program the net reconciliation)
    present = sorted({int(ln.idx[k]) for ln in geo.lines for k in node(ln)})
    users = {}
    if present:
        locations = geo.P[present]
        for k in kn:
            d = np.linalg.norm(locations - pts[k], axis=1)
            j = int(np.argmin(d))
            if d[j] < TOL and present[j] not in users.values():
                users[k] = present[j]
    if n > 2 and np.linalg.norm(pts[0] - pts[-1]) < TOL and 0 not in users and n - 1 not in users:
        pts = pts.copy()
        pts[-1] = pts[0]  # drawn closed: one row at the seam (with_line)
    geo = model.with_line(geo, lid, pts, width=width, node=kn, users=users, on_surface=on_surface, data=data)
    report = {"line": lid, "ends": [None, None], "crossings": 0}
    for side in (0, 1):
        default = ends[side]
        if default is not None:
            for location, target in (default if isinstance(default, list) else [default]):
                geo = connected(geo, lid, _end(geo, lid, side), location, target)
                report["ends"][side] = target if target is not None else "place"
            continue
        if magnet is None:
            continue
        tp, tl = magnet[side] if np.ndim(magnet[0]) else magnet
        k = _end(geo, lid, side)
        find = end_target(geo, lid, k, tp, tl, visible=visible)
        if find is None and hint is not None and side:
            find = end_target(geo, lid, k, tp, tl, at=hint, visible=visible)
        if find is None:
            continue
        location, on_line, target = find
        # two loose ends meet: if there is also a line within reach, the shared point goes onto it
        partner_loose = target != lid and not on_line and _loose(
            geo, target, min(node(geo.line(target)), key=lambda j: np.linalg.norm(geo.points(geo.line(target))[j] - location)))
        geo = connected(geo, lid, k, location, target)
        report["ends"][side] = target
        if partner_loose:
            k = _end(geo, lid, side)
            line = end_target(geo, lid, k, tp, tl, excluding=(target,), only_lines=True, visible=visible)
            if line is not None:
                geo = connected(geo, lid, k, line[0], line[2])
    geo = _closed(geo, lid)
    if float(np.linalg.norm(np.diff(geo.points(geo.line(lid)), axis=0), axis=1).sum()) < 1e-7:
        return prior, None  # the ends snapped to the same point: a stroke without length
    for other in cross:
        if other != lid and geo.line(other) is not None:
            o = geo.line(other)
            geo, k = crossed(geo, lid, other, cross_tol(geo.line(lid).width, o.width), radius)
            report["crossings"] += k
    report["closed"] = bool(geo.line(lid).closed)
    return geo, report


THROUGH_SPAN = 24  # points per piece of a line through points: enough to bend it softly (as tool.SOFT_MIN)


def _pieces_over(ln, rows):
    """The shortest pieces of a line (rows of the point table) that reach over all these points - of a closed line also
    across its seam."""
    want = {int(r) for r in rows}
    idx = [int(r) for r in ln.idx]
    if not want <= set(idx):
        return
    if ln.closed:
        idx = idx[:-1] + idx
    for a, first in enumerate(idx):
        if first in want:
            open_ = set(want)
            for b in range(a, len(idx)):
                open_.discard(idx[b])
                if not open_:
                    yield idx[a:b + 1]
                    break


def _same_course(a, b):
    """Do two polylines run the same way (as long and nowhere apart, up to a thousandth of the length)?"""
    la, lb = (float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) for p in (a, b))
    return abs(la - lb) < 1e-3 * lb and all(wz.next_position(a, p)[0] < 1e-3 * lb for p in b)


def through_points(geo, lid, rows, width, straight=False):
    """A new line through existing points of the object, in this order: straight pieces or one smooth curve (the loft's
    curve: points on a circle give that circle, on a straight line that line). It shares every point with the lines that
    hang there. rows: rows of the point table, width: one per point. -> Geo, or None if a line already runs exactly
    like this."""
    from .. import loft
    P = geo.P[[int(r) for r in rows]]
    at = [k * THROUGH_SPAN for k in range(len(P))]
    if straight:
        pts = np.stack([np.interp(np.arange(at[-1] + 1), at, P[:, i]) for i in range(3)], axis=1)
    else:
        pts = loft.interp_rows(P[:, None, :], at)[:, 0]
    pts[at] = P
    if any(_same_course(geo.P[part], pts) for ln in geo.lines for part in _pieces_over(ln, rows)):
        return None
    return model.with_line(geo, lid, pts, width=np.interp(np.arange(len(pts)), at, width), node=at,
                           users={k: int(r) for k, r in zip(at, rows)})


def in_order(points):
    """Order of points picked all at once (rectangle): the short way through them, from one end to the other."""
    P = np.asarray(points, float)
    D = np.linalg.norm(P[:, None] - P[None], axis=2)
    length = lambda o: float(D[o[:-1], o[1:]].sum())
    best = None
    for start in range(len(P)) if len(P) <= 60 else [int(np.argmax(D.sum(axis=1)))]:
        order, left = [start], set(range(len(P))) - {start}
        while left:
            order.append(min(left, key=lambda j: D[order[-1], j]))
            left.discard(order[-1])
        if best is None or length(order) < length(best):
            best = order
    return best


def topology(geo):
    """Key figures of the net as network._stats: points (rows that are nodes), shared points (where more
    than one line hangs), free ends (ends of open lines with nothing else hanging on them)."""
    lines_at = {}
    for ln in geo.lines:
        for k in node(ln):
            lines_at.setdefault(int(ln.idx[k]), set()).add(ln.id)
    free = sum(1 for ln in geo.lines if not ln.closed for k in (0, len(ln.idx) - 1)
               if len(lines_at[int(ln.idx[k])]) == 1)
    return {"points": len(lines_at), "shared": sum(1 for s in lines_at.values() if len(s) > 1), "free_ends": free}


# ------------------------------------------------------------------------------- stroke across the border of its surface

BORDER_REACH = 0.015  # a piece that goes over the border by less than this share of the surface size is dropped
BORDER_NEAR = 0.05  # a change onto/off the surface only gets a border point if a border line is that close
NEIGHBOR_NEAR = 0.01  # a piece lies on another surface if it is closer to it than this share of its size


def _net(fl, geo):
    """(points, triangles) of the shape of a surface relative to the object - grid (curve surface, loft) as two triangles per
    cell, fill surface its net - or None."""
    shape = model.grid(fl, geo)
    if shape is None:
        return None
    if isinstance(shape, tuple):
        return np.asarray(shape[0], float), np.asarray(shape[1], np.intp)
    g = np.asarray(shape, float)
    r, m = g.shape[:2]
    i = np.arange(r * m).reshape(r, m)
    a, b, c, d = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel(), i[1:, :-1].ravel()
    return g.reshape(-1, 3), np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])


def _distance(points, net):
    """Smallest distance of each point (N, 3) to the triangle net (perpendicular inside, otherwise to the nearest edge)."""
    V, T = net
    pts = np.asarray(points, float).reshape(-1, 3)
    out = np.full(len(pts), np.inf)
    if not len(T):
        return out
    A, B, C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    lo, hi = np.minimum(np.minimum(A, B), C), np.maximum(np.maximum(A, B), C)
    n = np.cross(B - A, C - A)
    nn = np.maximum(np.einsum("ij,ij->i", n, n), 1e-300)
    for j, p in enumerate(pts):
        # (only triangles whose box is not farther away than the nearest corner of the net - exact, not estimated)
        top = float(np.sqrt(np.einsum("ij,ij->i", V - p, V - p).min()))
        box = np.linalg.norm(np.maximum(np.maximum(lo - p, p - hi), 0), axis=1)
        cand = np.flatnonzero(box <= top)
        a, b, c, nk = A[cand], B[cand], C[cand], n[cand]
        dot = np.einsum("ij,ij->i", p - a, nk)
        q = p - nk * (dot / nn[cand])[:, None]
        w0 = np.einsum("ij,ij->i", np.cross(c - b, q - b), nk) / nn[cand]
        w1 = np.einsum("ij,ij->i", np.cross(a - c, q - c), nk) / nn[cand]
        inner = (w0 >= 0) & (w1 >= 0) & (1 - w0 - w1 >= 0)
        d = np.where(inner, np.abs(dot) / np.sqrt(nn[cand]), np.inf)
        for x, y in ((a, b), (b, c), (c, a)):
            xy = y - x
            t = np.clip(np.einsum("ij,ij->i", p - x, xy) / np.maximum(np.einsum("ij,ij->i", xy, xy), 1e-300), 0, 1)
            d = np.minimum(d, np.linalg.norm(x + xy * t[:, None] - p, axis=1))
        out[j] = float(d.min())
    return out


def _with_border(fl):
    """Does the surface have border lines where a stroke can end? (Curve surface, fill surface - not loft.)"""
    return fl.kind in ("curve_surface", "fill_surface") and bool(fl.border)


def over_den_border(geo, surfaces, lid, fid, new_id, radius=None):
    """A stroke that was drawn on surface fid and runs beyond one of its border lines is split at every
    border point (in the old program SnapMixin._split_over_borders): each piece belongs to the surface it lies
    on - a line never runs beyond the border of its surface and never hangs on it in the middle.
      1. Where the stroke changes from the surface to its outside (per point: does it lie on the surface?), it gets a
         shared point with the border line it crosses there - exactly on it, it stays as it is. At most
         one change per already existing border point (the crossings of drawing).
      2. It is split at every inner node of the stroke that is a point of a border line.
      3. A piece beside the surface lies on another surface of the object (then it belongs to it) or on none;
         if it goes over the border by less than BORDER_REACH of the surface size (dragged over the border, slipped
         briefly), it is dropped. A piece on another surface forms crossings there (radius as when
         drawing).
    new_id: source of the identifiers (Scene.new_id). Only the follow on writing binds the pieces to their surface
    (on_surface = (surface, empty uv)). -> (Geo, [line ids of the pieces in stroke order])"""
    fl = next((f for f in surfaces if f.id == fid), None)
    if fl is None or not _with_border(fl) or geo.line(lid) is None:
        return geo, [lid]
    net = _net(fl, geo)
    if net is None:
        return geo, [lid]
    size = float(np.linalg.norm(np.ptp(net[0], axis=0)))
    tol = BIND_TOL * size  # (this close a point counts as "on the surface" - the same limit as when binding)
    border = [i for e in fl.border for i in (e if isinstance(e, tuple) else (e,)) if geo.line(i) is not None and i != lid]
    if not border:
        return geo, [lid]
    # 1. change onto/off the surface
    ln = geo.line(lid)
    pts = geo.points(ln)
    on_surface = _distance(pts, net) < tol
    switch = [i for i in range(len(on_surface) - 1) if on_surface[i] != on_surface[i + 1]]
    if switch:
        border_rows = {int(r) for i in border for r in geo.line(i).idx}
        arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
        reach = BORDER_REACH * size
        existing = [arc[k] for k in range(len(ln.idx)) if int(ln.idx[k]) in border_rows]
        src = set()
        for x in existing:
            near = [i for i in switch if abs(arc[i] - x) < reach and i not in src]
            if near:
                src.add(min(near, key=lambda i: abs(arc[i] - x)))
        for i in reversed(switch):  # from the back: inserted points do not shift the positions before
            if i in src:
                continue
            pts = geo.points(geo.line(lid))
            a, b = pts[i], pts[i + 1]
            best = None
            for rid in border:
                rp = geo.points(geo.line(rid))
                for t in np.linspace(0.0, 1.0, 9):
                    q = a + t * (b - a)
                    d, j, s = wz.next_position(rp, q)
                    if best is None or d < best[0]:
                        best = (d, rid, j, s, t)
            d, rid, j, s, t = best
            rp = geo.points(geo.line(rid))
            q = rp[j] + s * (rp[j + 1] - rp[j])
            if float(np.linalg.norm(q - (a + t * (b - a)))) > BORDER_NEAR * size:
                continue  # no border nearby (gap in the hit, no real change)
            geo, kb = wz.node_at(geo, rid, q, position=j, t=s, hold=True)
            q = geo.P[model.row_from(geo, rid, kb)]
            geo, k = wz.node_inserted(geo, lid, i, float(np.clip(t, 0.0, 1.0)))
            if not 0 < k < len(geo.line(lid).idx) - 1:
                continue
            geo = model.offset(geo, [model.row_from(geo, lid, k)], [q])
            geo = model.connected(geo, model.row_from(geo, rid, kb), model.row_from(geo, lid, k))
    # 2. split at the border points
    border_rows = {int(r) for i in border if geo.line(i) is not None for r in geo.line(i).idx}
    ln = geo.line(lid)
    n = len(ln.idx)
    cuts = sorted(k for k in node(ln) if 0 < k < n - 1 and int(ln.idx[k]) in border_rows)
    if not cuts:
        return geo, [lid]
    ids = {0: lid}
    for s in reversed(cuts):
        ids[s] = new_id()
        geo, _replaced = wz.split(geo, lid, s, ids[s])  # (a new stroke is not yet the border of any surface)
    pieces = [ids[a] for a in [0] + cuts]
    # 3. who owns each piece?
    neighbors = [(f, _net(f, geo)) for f in surfaces if f.id != fid and _with_border(f)]
    neighbors = [(f, nz, float(np.linalg.norm(np.ptp(nz[0], axis=0)))) for f, nz in neighbors if nz is not None]
    border_pts = [geo.points(geo.line(i)) for i in border]
    out = []
    for sid in pieces:
        st = geo.line(sid)
        sp = geo.points(st)
        middle = sp[len(sp) // 2]
        if _distance(middle[None], net)[0] < tol:
            out.append(sid)
            continue
        host = min(((f, d) for f, nz, g in neighbors for d in [_distance(middle[None], nz)[0]] if d < NEIGHBOR_NEAR * g),
                   key=lambda x: x[1], default=(None, None))[0]
        # how far does the piece go beyond the border? (not its length - running along the border does not count)
        far = max(min(wz.next_position(r, p)[0] for r in border_pts) for p in sp)
        if far < BORDER_REACH * size:
            geo = model.without_line(geo, sid)
            continue
        geo = model.Geo(geo.P, tuple(replace(x, on_surface=(host.id, np.zeros((0, 2))) if host is not None else None)
                                      if x.id == sid else x for x in geo.lines), geo.A)
        if host is not None:  # on the neighbour surface: crossings there
            for other in cross_candidates(geo, surfaces, host.id):
                if other != sid and geo.line(other) is not None:
                    geo, _k = crossed(geo, sid, other, cross_tol(st.width, geo.line(other).width), radius)
        out.append(sid)
    return geo, out


# ------------------------------------------------------------------------------------------------ where a stroke belongs

def new_object(scene, parent=..., active=None):
    """Write a new, empty line object -> its identifier. It is called "Stroke N" (the smallest free number) and
    lies under the same null as the object active (parent: a specific place - identifier of a null or None for
    the top level). The caller closes the undo step: drawing creates the object in the same step as the
    first stroke."""
    if parent is ...:
        a = scene.objects.get(active)
        parent = a.parent if a is not None and a.kind == "lines" else None
    names = {o.name for o in scene.objects.values() if o.kind == "lines"}
    n = 1
    while f"Stroke {n}" in names:
        n += 1
    oid = scene.new_id()
    scene.write(oid, kind="lines", name=f"Stroke {n}", parent=parent)
    return oid


def own_surface(scene, id):
    """(line object, surface) for the identifier of a surface that belongs to a line object and is not a helper surface -
    otherwise None (drawing plane, imported mesh, helper surface: they belong to no object)."""
    from . import read
    hit = read.find(scene, id) if id is not None else None
    if hit is None or hit[1] is None or model.helper_surface(hit[1]):
        return None
    return hit


def backdrop(scene, id, edited):
    """Backdrop: does the drawing surface id belong to a line object that is currently not being edited? edited:
    identifiers of the edited line objects (empty = all). A line drawn on it floats: it
    belongs to the active object and does not hang on the surface (Felix 15.11.); the eraser does not cut its lines.
    Painting knows no backdrop - it follows the surface under the brush (painting.home, Felix 30.11.)."""
    hit = own_surface(scene, id) if edited else None
    return hit is not None and hit[0].id not in edited


def _self_slot(scene, a, b):
    """May a stroke lie in object b instead of object a without changing what one sees? Only if the same
    generators stand above both (otherwise it would gain or lose copies) and both are equally visible, they
    themselves and everything above them. A simple null (folder) in between does not count."""
    from . import read

    def slot(o):
        over = read.ancestors(scene, o.id)
        return ([n.id for n in over if read.null_kind(n) != "null"], not o.visible or any(not n.visible for n in over))
    return a.parent == b.parent and a.visible == b.visible or slot(a) == slot(b)


def home(scene, id, active, edited=None):
    """Which line object does a new stroke on the drawing surface id belong in, if active (identifier) is the active
    object? The identifier of the object of the surface if it is edited along - or None: it stays with the active one
    (no surface of a line object, helper surface, the active one is a flipbook object, already the active one, backdrop,
    or the object of the surface stands under another generator or is visible differently)."""
    hit = own_surface(scene, id)
    a = scene.objects.get(active)
    if hit is None or a is None or a.settings.get("flipbook") is not None or hit[0].id == a.id:
        return None
    if edited is not None and backdrop(scene, id, edited):
        return None
    return hit[0].id if _self_slot(scene, a, hit[0]) else None


def plane_created(scene, name, middle, u, v, size):
    """Write a new own drawing plane -> its identifier: through middle, spanned by u and v (orthogonal,
    length 1), edge length size. It is called "name N" (the smallest number that no drawing plane carries). The
    caller closes the undo step."""
    names = {o.name for o in scene.objects.values() if o.kind == "plane"}
    n = 1
    while f"{name} {n}" in names:
        n += 1
    u, v = np.asarray(u, float), np.asarray(v, float)
    eid = scene.new_id()
    scene.write(eid, kind="plane", name=f"{name} {n}",
                   transform=model.Transform(np.column_stack([u, v, np.cross(u, v)]), np.asarray(middle, float)),
                   settings={"size_u": float(size), "size_v": float(size)})
    return eid
