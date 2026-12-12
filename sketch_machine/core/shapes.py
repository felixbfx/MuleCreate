"""Shaping lines at their points, on the core: hardness (K) and smoothing (J). Pure functions on the geometry block
of a line object (points relative to the object); writing goes through Scene.write, the caller closes the undo step
(a drag on the slider writes every mouse movement from the start: first Scene.discard, then the whole value).

Hardness is the angularity of the lines at a point (components.sharpness of the kink) – it is not stored: K
shapes the lines at the point until they kink as strongly as set. Per continuing line (pair of edge pieces,
hardness_pairs) the direction at the point is blended between soft (from neighbour to neighbour: the rounding runs
through) and hard (each side straight toward the point) – one Hermite offset per side; the point itself and the
neighbouring nodes stay put. Smoothing: edge pieces between two nodes are smoothed (components.smooth_points) with a
radius in WORLD units (Felix 11.12.: the same value smooths the same, whatever object is selected – not relative to the
edge length or the object's size); from a radius of the piece's length on it is the straight line between its nodes;
the nodes stay."""
from dataclasses import replace

import numpy as np

from .. import components
from . import move, model
from .tool import node, point_pasted


# ------------------------------------------------------------------------------------------------ Smoothing

def smooth_pieces(geo, lines=(), pieces=()):
    """The edge pieces [(line id, a, b)] for smoothing: selected partial pieces, whole lines piece by piece between
    their nodes – each once."""
    out = [(lid, a, b) for lid, a, b in pieces if geo.line(lid) is not None and b < len(geo.line(lid).idx)]
    for lid in lines:
        ln = geo.line(lid)
        if ln is not None:
            ks = node(ln)
            out += list(zip([lid] * (len(ks) - 1), ks[:-1], ks[1:]))
    return list(dict.fromkeys(out))


SMOOTH_RADIUS_MIN, SMOOTH_RADIUS_MAX = 0.001, 10.0  # J slider 0 … 1: radius 1 mm … 10 m (logarithmic), world units


def smooth_radius(value):
    """Radius in world units for the J slider value 0 … 1 (0: unchanged) – a fixed scale, the same for every object."""
    if value <= 0:
        return 0.0
    return SMOOTH_RADIUS_MIN * (SMOOTH_RADIUS_MAX / SMOOTH_RADIUS_MIN) ** min(float(value), 1.0)


def smoothed(geo, pieces, radius, transform=model.ONE):
    """The block with smoothed edge pieces: radius in world units (smooth_radius). The pieces are smoothed as world
    points (transform: the object's – size, also non-uniform, counts) and written back relative to the object."""
    row_ids, locations = [], []
    for lid, a, b in pieces:
        rows = geo.line(lid).idx[a:b + 1]
        new = transform.local(components.smooth_points(transform.world(geo.P[rows]), radius))
        row_ids.extend(rows[1:-1].tolist())
        locations.extend(new[1:-1])
    return model.offset(geo, row_ids, np.array(locations).reshape(-1, 3)) if row_ids else geo


# ------------------------------------------------------------------------------------------------ Hardness

def hardness_targets(geo, points=(), lines=(), pieces=()):
    """{row: ids of the lines that K does NOT shape there}: selected points [(line id, position)] (all lines
    through the point), the nodes of selected partial pieces and lines (without the edge itself – that is how the edge
    becomes hard)."""
    out = {}

    def added(lid, k, without):
        ln = geo.line(lid)
        if ln is None or k >= len(ln.idx):
            return
        row = int(ln.idx[k])
        old = out.get(row)
        out[row] = set() if (old is not None and not old) or not without else (old or set()) | without
    for lid, k in points:
        added(lid, k, set())
    for lid, a, b in pieces:
        for k in (a, b):
            added(lid, k, {lid})
    for lid in lines:
        ln = geo.line(lid)
        for k in node(ln) if ln is not None else ():
            added(lid, k, {lid})
    return out


def _pairs_at(geo, row, without):
    """Lines that run through the row row: [(side, side)], side = (line id, a, b, point at b?). A line
    with the point in its middle (or at the seam of a ring) runs through; so do two line ends, if exactly two
    are there (split line, corner between two lines). without: lines that do not count (components.pairs_at)."""
    out, ends = [], []
    for lid, k in geo.lines.user()[row]:
        ln = geo.line(lid)
        n = len(ln.idx)
        if lid in without or n < 2:
            continue
        ks = node(ln)
        if 0 < k < n - 1 and k in ks:
            i = ks.index(k)
            out.append(((lid, ks[i - 1], k, True), (lid, k, ks[i + 1], False)))
        elif ln.closed and len(ks) > 2:
            if k == 0:
                out.append(((lid, ks[-2], n - 1, True), (lid, 0, ks[1], False)))
        elif len(ks) >= 2 and k in (0, n - 1):
            ends.append((lid, ks[-2], k, True) if k == n - 1 else (lid, 0, ks[1], False))
    if len(ends) == 2 and ends[0][0] != ends[1][0]:
        out.append(tuple(ends))
    return out


def hard_points(geo):
    """How angular the lines are at their nodes -> (rows (K,), hardness (K,)) of the nodes at which a continuing
    line kinks (hardness above 0.02; components.point_sharpness: the strongest kink). For the display when
    K is switched on – read from the shape, nothing stored; derived, depends on the block."""
    def compute():
        row_ids = sorted({int(ln.idx[k]) for ln in geo.lines for k in node(ln)})
        out = []
        for row in row_ids:
            h = max((components.sharpness(components.kink_deg(_side(geo, geo.P, a), _side(geo, geo.P, b)))
                     for a, b in _pairs_at(geo, row, set())), default=0.0)
            if h > 0.02:
                out.append((row, h))
        return (model.readonly(np.array([r for r, _h in out], np.intp), np.intp),
                model.readonly(np.array([h for _r, h in out], float)))
    return model.derived(geo, "harte_punkte", (geo,), compute)


def _side(geo, P, side):
    """An edge piece as a polyline leading away from the point."""
    lid, lo, hi, p_hi = side
    seg = P[geo.line(lid).idx[lo:hi + 1]]
    return seg[::-1] if p_hi else seg


def hardness_pairs(geo, targets):
    """Per continuing line at the target rows a pair of edge pieces and how K shapes it: [{"sides": [(line id,
    a, b, point at b?, rows (m,), offset (m, 3))], "v0": blend now}]."""
    P, pairs = geo.P, []
    for row, without in targets.items():
        for pair in _pairs_at(geo, row, without):
            far = [P[geo.line(lid).idx[lo if p_hi else hi]] for lid, lo, hi, p_hi in pair]
            through = far[1] - far[0]
            n = float(np.linalg.norm(through))
            if n < 1e-12:
                continue
            through /= n
            sides, v0 = [], []
            for i, (lid, lo, hi, p_hi) in enumerate(pair):
                rows = geo.line(lid).idx[lo:hi + 1]
                p = P[rows[-1] if p_hi else rows[0]]
                chord = p - far[i] if p_hi else far[i] - p
                soft = through if (i == 0) == p_hi else -through
                delta = chord - soft * float(np.linalg.norm(chord))
                t = np.linspace(0.0, 1.0, len(rows))[:, None]
                basis = t ** 3 - t ** 2 if p_hi else t ** 3 - 2 * t ** 2 + t
                sides.append((lid, lo, hi, p_hi, rows, basis * delta))
                # how far the direction is already blended from soft to hard (limits of the slider)
                sp = _side(geo, P, (lid, lo, hi, p_hi))
                now = 2 * (sp[1] - sp[0]) - 0.5 * (sp[2] - sp[0]) if len(sp) > 2 else sp[-1] - sp[0]
                now = now / nj if (nj := float(np.linalg.norm(now))) > 1e-12 else None
                gone_soft = -through if i == 0 else through
                gone_hard = (far[i] - p) / max(float(np.linalg.norm(far[i] - p)), 1e-12)
                u = gone_hard - gone_soft
                du = np.cross(now, u) if now is not None else np.zeros(3)
                nn = float(du @ du)
                v0.append(float(np.clip(-(np.cross(now, gone_soft) @ du) / nn, 0, 1)) if nn > 1e-12 else 0.0)
            pairs.append({"sides": sides, "v0": float(np.mean(v0))})
    return pairs


def _kink(P, pair, w):
    drags = []
    for lid, lo, hi, p_hi, rows, offset in pair["sides"]:
        seg = P[rows] + w * offset
        drags.append(seg[::-1] if p_hi else seg)
    return components.kink_deg(drags[0], drags[1])


def _offset(P, pair, value):
    """Multiple of the Hermite offset with which the line kinks at the point as strongly as value."""
    lo, hi = -pair["v0"], 1.0 - pair["v0"]
    if value <= 0.0:
        return lo
    sharp = lambda w: components.sharpness(_kink(P, pair, w))
    if value >= sharp(hi):
        return hi
    a, b = lo, hi
    for _ in range(24):
        middle = (a + b) / 2
        a, b = (middle, b) if sharp(middle) < value else (a, middle)
    return (a + b) / 2


def hardness_now(geo, pairs):
    """Mean hardness of the pairs, how the lines kink now."""
    return float(np.mean([components.sharpness(_kink(geo.P, p, 0.0)) for p in pairs])) if pairs else 0.0


def hardened(geo, pairs, value):
    """The block at which the lines of the pairs kink as hard as value (0 soft … 1 hard)."""
    P = geo.P
    sum = {}
    for pair in pairs:
        w = _offset(P, pair, value)
        for lid, lo, hi, p_hi, rows, offset in pair["sides"]:
            for r, d in zip(rows.tolist(), w * offset):
                sum[r] = sum.get(r, 0.0) + d
    if not sum:
        return geo
    row_ids = list(sum)
    return model.offset(geo, row_ids, P[row_ids] + np.array([sum[r] for r in row_ids]))


# ------------------------------------------------------------------------------------------------ Sliding

def slide_span(geo, lid, k):
    """(a, b): the neighbouring nodes between which node k of the line can slide – None at a line end or
    if k is not a node."""
    ln = geo.line(lid)
    if ln is None or not 0 < k < len(ln.idx) - 1 or k not in node(ln):
        return None
    ks = node(ln)
    i = ks.index(k)
    return ks[i - 1], ks[i + 1]


def slid(geo, lid, k, piece, t, mode="auto"):
    """Let node k of the line slide to the position piece + t (piece piece -> piece + 1 of its polyline, 0 <= t < 1):
    the line keeps its shape, the node then sits there (on an existing point or an inserted one); where it was, an
    ordinary point remains. Whatever else hangs on the node (a T junction) goes along and tapers off softly toward
    its neighbouring nodes (move.points_dragged). -> (Geo, new position of the node)"""
    ln = geo.line(lid)
    n = len(ln.idx)
    if t > 1 - 1e-6 and piece + 1 < n - 1:
        piece, t = piece + 1, 0.0
    target = geo.P[ln.idx[piece]] + t * (geo.P[ln.idx[piece + 1]] - geo.P[ln.idx[piece]])
    if t < 1e-6 and piece == k:
        return geo, k
    row = int(ln.idx[k])
    other = [(i, m) for i, m in geo.user()[row] if i != lid]
    geo = model.separated(geo, lid, k)  # the line lets go of the point; it now belongs only to the others
    if other:
        geo = move.points_dragged(geo, other, push=target - geo.P[row], mode=mode)
    if t < 1e-6:
        at = piece
    else:
        geo, at = point_pasted(geo, lid, piece, t, node=False)
        k = k + 1 if k > piece else k
    if other:
        geo = model.connected(geo, row, int(geo.line(lid).idx[at]))
    ln = geo.line(lid)
    kn = tuple(sorted({j for j in ln.node if j != k} | {at}))
    return model.Geo(geo.P, tuple(replace(x, node=kn) if x.id == lid else x for x in geo.lines), geo.A), at
