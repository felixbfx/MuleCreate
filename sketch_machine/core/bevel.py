"""Bevel (Ctrl+B) on the core: pure functions on the geometry block of ONE object, relative to the object. The
caller writes the result via Scene.write (one stroke: every mouse movement from the start) and closes the step.

As in the old program (components.Bevel, EdgeBevel):
  - Corner of two lines: a corner in the middle of a line is replaced by an arc; if exactly two line ends meet
    (a rectangle of four lines), both are shortened and a new arc joins them. The size is the distance from the
    corner point along the legs, limited per corner to just under half of the adjoining pieces. The corner point
    disappears from the shortened lines - the connection ends there (rule of 24.11.).
  - Three-way corners (box, crossings - as in Blender): an edge at whose two ends at least three lines meet with
    their ends is replaced by two edges in the two adjoining sides (sides = the neighbours of the edge in the order
    around the corner); an arc joins them at both ends. At a three-way corner the neighbours are shortened; if more
    lines meet, the neighbours are split and the corner remains for the rest. A selected corner point: all lines
    shortened, neighbours each joined by an arc.
  - flat: straight chamfer instead of an arc.
  - Surfaces learn who stands in place of the old line (C3): a replaced edge becomes, in every surface, the new edge
    on its side; an arc at an outline corner belongs to the outline member of the shortened line (the surface
    follows the arc); a split-off piece belongs to the chain of its line. If surfaces border a bevelled edge, the
    rounding gets its own surface (curve surface between the two arcs, the new edges are its sides); if surfaces
    border a bevelled corner, a fill surface made of its arcs.
"""
from dataclasses import dataclass, field, replace

import numpy as np

from . import surfaces as fk
from . import fill_surface as ff
from . import curve_surface as kf
from . import model
from . import tool as wz
from .move import seam_relocated
from .model import Geo, Line

LIMIT = 0.49  # at most this share of an adjoining piece


def _at(pts, wid, arc, s):
    """Point and width at arc length s."""
    i = int(np.clip(np.searchsorted(arc, s, side="right") - 1, 0, len(pts) - 2))
    t = (s - arc[i]) / max(arc[i + 1] - arc[i], 1e-12)
    return pts[i] + t * (pts[i + 1] - pts[i]), wid[i] + t * (wid[i + 1] - wid[i])


def round_arch(corner, a, b):
    """Circular arc from a to b that touches both legs (corner -> a, corner -> b) - or None if the legs continue
    (almost) straight or reverse."""
    u1, u2 = a - corner, b - corner
    d1, d2 = np.linalg.norm(u1), np.linalg.norm(u2)
    if d1 < 1e-9 or d2 < 1e-9:
        return None
    angle = float(np.arccos(np.clip(u1 @ u2 / (d1 * d2), -1, 1)))  # interior angle of the corner
    if angle > np.pi - 0.03 or angle < 0.02:
        return None
    half = u1 / d1 + u2 / d2
    half /= np.linalg.norm(half)
    middle = corner + half * ((d1 + d2) / 2) / np.cos(angle / 2)
    va, vb = a - middle, b - middle
    arc = np.pi - angle
    n = max(4, int(np.ceil(arc / (np.pi / 24))))
    t = np.linspace(0, 1, n + 1)[:, None]
    return middle + (np.sin((1 - t) * arc) * va + np.sin(t * arc) * vb) / np.sin(arc)


def cycle(directions):
    """Order of the directions around their corner (like the edges around a mesh point) -> indices."""
    r = np.asarray(directions, float)
    n = -r.sum(axis=0)
    if np.linalg.norm(n) < 0.15 * len(r):  # flat (a cross in one plane): the normal of the plane
        n = np.linalg.svd(r - r.mean(axis=0))[2][-1] if len(r) > 2 else np.cross(r[0], r[1])
    n = n / max(np.linalg.norm(n), 1e-12)
    ref = r[0] - (r[0] @ n) * n
    if np.linalg.norm(ref) < 1e-9:
        ref = np.cross(n, [1.0, 0, 0]) if abs(n[0]) < 0.9 else np.cross(n, [0, 1.0, 0])
    ref /= np.linalg.norm(ref)
    side = np.cross(n, ref)
    return list(np.argsort(np.arctan2(r @ side, r @ ref)))


@dataclass
class Plan:
    """What the bevel does to an object - determined once on the block at the start (positions apply to it, after
    the seams have been moved)."""
    seam: list = field(default_factory=list)  # [(line id, position)]: seam of a closed line to be moved there first
    corners: dict = field(default_factory=dict)  # {line id: {position}}: corners in the middle of a line
    joints: list = field(default_factory=list)  # [(row, (line, end), (line, end))]: exactly two ends
    edges: list = field(default_factory=list)  # [dict(lid, P, Q, split)]: edges at three-way corners
    stars: list = field(default_factory=list)  # [(row, [(line, end, direction)] in circulation order)]

    @property
    def number(self):
        return sum(len(k) for k in self.corners.values()) + len(self.joints) + len(self.edges) + len(self.stars)


def _end(ln, e):
    return 0 if e == 0 else len(ln.idx) - 1


def _direction(geo, ln, e):
    """Direction in which the line leaves its end e (0 / -1) (first piece) - or None."""
    p = geo.points(ln)
    v = p[1] - p[0] if e == 0 else p[-2] - p[-1]
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else None


def _star(geo, row):
    """Line ends at the row if at least three lines meet there with their ends: [(line, end)] -
    otherwise None (a line running through there does not count: the corner of two legs applies there)."""
    users = geo.user()[row]
    out = []
    for lid, k in users:
        ln = geo.line(lid)
        if ln.closed or 0 < k < len(ln.idx) - 1:
            return None
        out.append((lid, 0 if k == 0 else -1))
    if len({lid for lid, _e in out}) != len(out) or len(out) < 3:
        return None
    return out


def _cycle(geo, ends):
    entries = [(lid, e, _direction(geo, geo.line(lid), e)) for lid, e in ends]
    if any(t[2] is None for t in entries):
        return None
    return entries


def plan(geo, rows=(), edges=()):
    """What is bevelled: rows - selected points (rows of the point table), edges - selected lines (edges at
    three-way corners as edge chamfer, otherwise their nodes as corners). -> (geo with moved seams, plan)"""
    p = Plan()
    used = set()
    for lid in edges:
        ln = geo.line(lid)
        if ln is None or lid in used or ln.closed:
            continue
        sides = []
        for e in (0, -1):
            ends = _star(geo, int(ln.idx[_end(ln, e)]))
            entries = _cycle(geo, ends) if ends else None
            if not entries:
                break
            own = next((j for j, (o, f, _r) in enumerate(entries) if o == lid and f == e), None)
            if own is None:
                break
            sequence = cycle([t[2] for t in entries])
            i = sequence.index(own)
            a, b = sequence[i - 1], sequence[(i + 1) % len(sequence)]
            sides.append(([entries[a], entries[b]], len(entries) > 3))
        if len(sides) != 2:
            continue
        (ps, pt), (qs, qt) = sides
        if ps[0][2] @ qs[1][2] > ps[0][2] @ qs[0][2]:  # the same side at both ends
            qs = qs[::-1]
        used.add(lid)
        p.edges.append({"lid": lid, "P": ps, "Q": qs, "split": (pt, qt)})
    in_edges = {lid for k in p.edges for lid in [k["lid"]] + [t[0] for t in k["P"] + k["Q"]]}
    points = []
    for z in rows:
        ends = _star(geo, int(z))
        entries = _cycle(geo, ends) if ends else None
        if entries and not any(lid in used for lid, _e, _r in entries):
            if not any(s[0] == int(z) for s in p.stars):
                sequence = cycle([t[2] for t in entries])
                p.stars.append((int(z), [entries[k] for k in sequence]))
            continue
        points.append(int(z))
    for lid in edges:  # the remaining selected lines: their nodes as corners
        ln = geo.line(lid)
        if ln is not None and lid not in used:
            points += [int(ln.idx[k]) for k in wz.node(ln)]
    points = list(dict.fromkeys(points))
    for z in points:  # a corner at the seam of a closed line: move the seam elsewhere, then it is an ordinary one
        for lid, k in geo.user()[z]:
            ln = geo.line(lid)
            if ln.closed and k == 0 and lid not in {i for i, _s in p.seam}:
                inner = wz.node(ln)[1:-1]
                s = inner[len(inner) // 2] if inner else (len(ln.idx) - 1) // 2
                p.seam.append((lid, s))
                geo = seam_relocated(geo, lid, s)
    for z in points:
        users = geo.user()[z]
        inner = [(lid, k) for lid, k in users if 0 < k < len(geo.line(lid).idx) - 1]
        ends = [(lid, 0 if k == 0 else -1) for lid, k in users if k in (0, len(geo.line(lid).idx) - 1)]
        for lid, k in inner:
            if lid not in in_edges:
                p.corners.setdefault(lid, set()).add(k)
        if not inner and len(ends) == 2 and ends[0][0] != ends[1][0] and not {ends[0][0], ends[1][0]} & in_edges:
            p.joints.append((z, ends[0], ends[1]))
    return geo, p


def _arc_from(geo, ln):
    return np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(geo.points(ln), axis=0), axis=1))])


def _piece_limit(geo, ln, e):
    """Just under half of the first or last piece of the line (between end and next node)."""
    ks = wz.node(ln)
    pts = geo.points(ln)
    seg = pts[:ks[1] + 1] if e == 0 else pts[ks[-2]:]
    return LIMIT * float(np.linalg.norm(np.diff(seg, axis=0), axis=1).sum())


def _length_limit(geo, ln):
    return LIMIT * float(_arc_from(geo, ln)[-1])


class _Build:
    """The new block in the making: rows are only appended at the back (the rows of the block at the start remain
    valid), lines are replaced, removed, appended; in the end, rows that nobody names any more are dropped."""

    def __init__(self, geo):
        self.geo0, self.P, self.n = geo, [geo.P], len(geo.P)
        self.lines = {ln.id: ln for ln in geo.lines}
        self.sequence = [ln.id for ln in geo.lines]

    def rows(self, pts):
        pts = np.asarray(pts, float).reshape(-1, 3)
        r = np.arange(self.n, self.n + len(pts))
        self.P.append(pts)
        self.n += len(pts)
        return r

    def point(self, row):
        if len(self.P) > 1:
            self.P = [np.vstack(self.P)]
        return self.P[0][row]

    def set(self, ln):
        if ln.id not in self.lines:
            self.sequence.append(ln.id)
        self.lines[ln.id] = ln

    def gone(self, lid):
        self.lines.pop(lid, None)

    def between(self):
        """The block as it is now - with all rows (they remain valid)."""
        P = np.vstack(self.P)
        self.P = [P]
        return Geo(P, tuple(self.lines[i] for i in self.sequence if i in self.lines),
                   model._with_rows(self.geo0.A, len(P) - len(self.geo0.P)))

    def adopt(self, geo):
        """Lines from a block that came from between() and got no row for it (bindings to a surface)."""
        assert len(geo.P) == self.n
        for ln in geo.lines:
            self.set(ln)

    def done(self):
        g = self.between()
        return model._densified(g.P, g.lines, g.A)


def _rounded(build, ln, corners, shorten, d, flat):
    """The line (state at the start) with its corners as arcs and shortened ends (shorten: {end: length}) -> {end:
    row of the new end point}. Unchanged points keep their rows (what hangs there stays connected)."""
    geo = build.geo0
    pts, wid, n = geo.points(ln), ln.width, len(ln.idx)
    arc = _arc_from(geo, ln)
    length = arc[-1]
    ks = wz.node(ln)
    ranges, done_ = [], set()
    for k in sorted(corners):
        j = ks.index(k)
        dd = min(d, LIMIT * (arc[k] - arc[ks[j - 1]]), LIMIT * (arc[ks[j + 1]] - arc[k]))
        (a, wa), (b, wb) = _at(pts, wid, arc, arc[k] - dd), _at(pts, wid, arc, arc[k] + dd)
        replacement = round_arch(pts[k], a, b)
        if replacement is None:
            continue
        if flat:
            replacement = np.array([a, b])
        done_.add(k)
        ranges.append((arc[k] - dd, arc[k] + dd, replacement, np.linspace(wa, wb, len(replacement)), (0, len(replacement) - 1)))
    ends = {}
    if 0 in shorten:
        a, wa = _at(pts, wid, arc, shorten[0])
        ranges.append((-np.inf, shorten[0], a[None], np.array([wa]), ()))
        ends[0] = True
    if -1 in shorten:
        a, wa = _at(pts, wid, arc, length - shorten[-1])
        ranges.append((length - shorten[-1], np.inf, a[None], np.array([wa]), ()))
        ends[-1] = True
    if not ranges:
        return {}
    ranges.sort(key=lambda r: r[0])
    idx, width, node, new_p = [], [], [], []  # idx: row or ("new", j)
    stays = set(ks) - done_

    def original(lo, hi):
        for i in range(n):
            if lo < arc[i] < hi or (i == 0 and lo == -np.inf and hi > 0):
                if i in stays and 0 < i < n - 1:
                    node.append(len(idx))
                idx.append(int(ln.idx[i]))
                width.append(float(wid[i]))

    prior = -np.inf
    for s0, s1, replacement, w, rk in ranges:
        if s0 > -np.inf:
            original(prior, s0)
        basis = len(idx)
        node.extend(basis + i for i in rk)
        for q, x in zip(replacement, w):
            idx.append(("new", len(new_p)))
            new_p.append(q)
            width.append(float(x))
        prior = s1
    if prior < np.inf:
        original(prior, np.inf)
    rows = build.rows(new_p) if new_p else []
    idx = np.array([rows[i[1]] if isinstance(i, tuple) else i for i in idx], np.int32)
    m = len(idx)
    new = replace(ln, idx=idx, width=np.array(width), node=tuple(sorted({k for k in node if 0 < k < m - 1} | {0, m - 1})))
    build.set(new)
    return {e: int(idx[0 if e == 0 else -1]) for e in ends}


def _widths(pts, wa, wb):
    """From wa at the start to wb at the end, proportional to the arc length."""
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    return wa + (wb - wa) * (s / max(s[-1], 1e-12))


def _width_at(build, lid, row):
    ln = build.lines[lid]
    k = int(np.flatnonzero(ln.idx == row)[0])
    return float(ln.width[k])


def _profile(corner, a, b, flat):
    pts = None if flat else round_arch(corner, a, b)
    return np.array([a, b]) if pts is None else pts


def _new_line(build, new_id, pts, width, users, how):
    """New line through pts; users: {0 / -1: existing row} -> line id. Style, colour, drawing plane as the line how."""
    pts = np.asarray(pts, float)
    inner = pts[1:-1]
    rows = list(build.rows(inner)) if len(inner) else []
    start = users[0] if 0 in users else int(build.rows(pts[:1])[0])
    end = users[-1] if -1 in users else int(build.rows(pts[-1:])[0])
    lid = new_id()
    data = {k: v for k, v in how.data.items() if k != wz.ORIGIN}
    build.set(Line(lid, np.array([start] + rows + [end], np.int32), np.asarray(width, float), (0, len(pts) - 1),
                    None, data))
    return lid


def _in_outline(fl, l1, e1, l2, new):
    """New arc at the outline corner where l1 (at end e1) and l2 meet: it belongs to the outline member of l1 -
    like an arc that had been rounded within l1 itself (cage and rest shape remain, the surface follows the arc).
    -> record (the same one if l1 and l2 form no corner of this surface there)"""
    ids = [list(kf.members(e)) for e in fl.border]
    k = next((j for j, chain in enumerate(ids) if l1 in chain), None)
    n = len(ids)
    if k is None or not any(l2 in ids[j] for j in (k, (k - 1) % n, (k + 1) % n)):
        return fl
    chain = ids[k]
    i = chain.index(l1)
    if i > 0 and chain[i - 1] == l2:
        chain.insert(i, new)
    elif i + 1 < len(chain) and chain[i + 1] == l2:
        chain.insert(i + 1, new)
    elif len(chain) == 1:
        chain.insert(0 if e1 == 0 else 1, new)
    else:
        chain.insert(0 if i == 0 else len(chain), new)
    border = tuple(tuple(c) if len(c) > 1 else c[0] for c in ids)
    return replace(fl, border=border)


def _outline_surface(fl):
    return fl.kind in (ff.KIND, kf.KIND)


def bevelled(geo, surfaces, p, d, flat, new_id, name):
    """The bevel of size d (relative to the object) according to plan p (on the block at the start: geo) -> (geo,
    surfaces, new line ids, number of surfaces on bevels). name(): name of the next surface on a bevel."""
    for lid, s in p.seam:
        geo = seam_relocated(geo, lid, s)
    if d <= 1e-12 or not p.number:
        return geo, tuple(surfaces), [], 0
    build = _Build(geo)
    surfaces = list(surfaces)
    new_items, made = [], 0
    # 1. collect shortenings (a line can be shortened at both ends)
    shorten = {}
    for _z, (l1, e1), (l2, e2) in p.joints:
        dd = min(d, _piece_limit(geo, geo.line(l1), e1), _piece_limit(geo, geo.line(l2), e2))
        shorten.setdefault(l1, {})[e1] = dd
        shorten.setdefault(l2, {})[e2] = dd
    edges_dd = []
    for job in p.edges:
        dd = min([d] + [_length_limit(geo, geo.line(o)) for o, _e, _r in job["P"] + job["Q"]])
        edges_dd.append(dd)
        for o, e, _r in job["P"] + job["Q"]:
            shorten.setdefault(o, {})[e] = dd
    stars_dd = []
    for _z, side in p.stars:
        dd = min([d] + [_length_limit(geo, geo.line(o)) for o, _e, _r in side])
        stars_dd.append(dd)
        for o, e, _r in side:
            shorten.setdefault(o, {})[e] = dd
    # 2. relay the lines
    end_new = {}
    for lid in dict.fromkeys(list(p.corners) + list(shorten)):
        for e, row in _rounded(build, geo.line(lid), p.corners.get(lid, set()), shorten.get(lid, {}), d, flat).items():
            end_new[(lid, e)] = row
    # 3. arcs at the joints; they belong to the outline of the surfaces at the corner
    for z, (l1, e1), (l2, e2) in p.joints:
        a, b = end_new.get((l1, e1)), end_new.get((l2, e2))
        if a is None or b is None:
            continue
        pts = _profile(geo.P[z], build.point(a), build.point(b), flat)
        bid = _new_line(build, new_id, pts, _widths(pts, _width_at(build, l1, a), _width_at(build, l2, b)),
                          {0: a, -1: b}, geo.line(l1))
        new_items.append(bid)
        surfaces = [_in_outline(fl, l1, e1, l2, bid) if _outline_surface(fl) else fl for fl in surfaces]
    # 4. edges at three-way corners
    split_off = set()  # (two edges in a row share the neighbours at their common corner: one piece for both)
    for job, dd in zip(p.edges, edges_dd):
        e = geo.line(job["lid"])
        pts = geo.points(e)
        s = _arc_from(geo, e)
        s = (s / max(s[-1], 1e-12))[:, None]
        sides = []
        for side in (0, 1):
            (lp, ep, ra), (lq, eq, rb) = job["P"][side], job["Q"][side]
            r = (1 - s) * ra + s * rb
            r /= np.maximum(np.linalg.norm(r, axis=1, keepdims=True), 1e-12)
            drag = pts + dd * r
            ap, aq = end_new[(lp, ep)], end_new[(lq, eq)]
            drag[0], drag[-1] = build.point(ap), build.point(aq)  # (exactly at the shortened neighbours: connected)
            sides.append((_new_line(build, new_id, drag, e.width, {0: ap, -1: aq}, e), ap, aq))
        (k1, p1, q1), (k2, p2, q2) = sides
        prof_p = _profile(pts[0], build.point(p1), build.point(p2), flat)
        prof_q = _profile(pts[-1], build.point(q1), build.point(q2), flat)
        arc_p = _new_line(build, new_id, prof_p, np.full(len(prof_p), float(e.width[0])), {0: p1, -1: p2}, e)
        arc_q = _new_line(build, new_id, prof_q, np.full(len(prof_q), float(e.width[-1])), {0: q1, -1: q2}, e)
        pieces = {}  # more than three lines at the corner: the neighbour piece up to the corner remains for the rest
        for key, split in (("P", job["split"][0]), ("Q", job["split"][1])):
            if not split:
                continue
            for o, oe, _r in job[key]:
                if (o, oe) in split_off:
                    continue
                ln = geo.line(o)
                bo = _arc_from(geo, ln)
                if oe == 0:
                    inner = [i for i in range(len(ln.idx)) if 0 < bo[i] < shorten[o][0] - 1e-12]
                    rows = [int(ln.idx[0])] + [int(ln.idx[i]) for i in inner] + [end_new[(o, 0)]]
                else:
                    inner = [i for i in range(len(ln.idx) - 1, -1, -1) if bo[-1] - shorten[o][-1] + 1e-12 < bo[i] < bo[-1]]
                    rows = [int(ln.idx[-1])] + [int(ln.idx[i]) for i in inner] + [end_new[(o, -1)]]
                sid = new_id()
                build.set(Line(sid, np.array(rows, np.int32), np.full(len(rows), float(np.mean(ln.width))),
                                (0, *(n for n, i in enumerate(inner, 1) if i in ln.node), len(rows) - 1), None,
                                {k: v for k, v in ln.data.items() if k != wz.ORIGIN}))
                pieces[(o, oe)] = sid
                split_off.add((o, oe))
                new_items.append(sid)
        build.gone(e.id)
        new_items += [k1, k2, arc_p, arc_q]
        touched = False
        out = []
        for fl in surfaces:
            ids = {i for x in fl.border for i in kf.members(x)}
            if e.id in ids:
                touched = True
                choice = k1 if job["P"][0][0] in ids or job["Q"][0][0] in ids else k2
                fl = wz.surfaces_with_replacement((fl,), {e.id: (choice,)})[0]
            else:
                for (o, oe), sid in pieces.items():
                    if o in ids:
                        fl = wz.surfaces_with_replacement((fl,), {o: (sid, o) if oe == 0 else (o, sid)})[0]
            out.append(fl)
        surfaces = out
        if touched:  # a surface on the bevel: between the arcs, the new edges are its sides
            g = build.between()
            g2, fl, _kind = fk.loft(g, new_id(), name(), [[arc_p], [arc_q]], new_id, lengthwise=[k1, k2])
            if fl is not None:
                build.adopt(g2)
                surfaces.append(fl)
                made += 1
    # 5. selected three-way corners: all shortened, neighbours each joined by an arc
    for (z, side), dd in zip(p.stars, stars_dd):
        ends = [end_new[(o, e)] for o, e, _r in side]
        arcs = []
        for i in range(len(side)):
            j = (i + 1) % len(side)
            pts = _profile(geo.P[z], build.point(ends[i]), build.point(ends[j]), flat)
            bid = _new_line(build, new_id, pts, _widths(pts, _width_at(build, side[i][0], ends[i]),
                                                           _width_at(build, side[j][0], ends[j])),
                              {0: ends[i], -1: ends[j]}, geo.line(side[0][0]))
            arcs.append((i, j, bid))
            new_items.append(bid)
        touched = False
        out = []
        for fl in surfaces:
            if _outline_surface(fl):
                for i, j, bid in arcs:
                    new = _in_outline(fl, side[i][0], side[i][1], side[j][0], bid)
                    if new is not fl:
                        fl, touched = new, True
                        break
            out.append(fl)
        surfaces = out
        if touched:  # a fill surface in the corner, made of its arcs
            g = build.between()
            fl = ff.create(g, new_id(), name(), [(bid, False) for _i, _j, bid in arcs])
            if fl is not None:
                surfaces.append(fl)
                made += 1
    return build.done(), tuple(surfaces), new_items, made
