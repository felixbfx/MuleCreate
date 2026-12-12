"""Points and edges on lines – selection mode point (1) and edge (2), as in Houdini.

A line remains a single stroke (pencil grain, smoothing, lofts depend on it). Its points
("knots") are the ends and the corners – kink from extrude.CORNER_DEG, detected on first use and
then remembered on the line (Curve.knots), so that a point does not vanish when one straightens the corner
– plus points inserted with Ctrl+click. Edges are the pieces between two neighboring knots.

References: ("pt", stroke_id, line_id, index) and ("seg", stroke_id, line_id, a, b) with a < b
knot indices. An edge that spans the whole line is the line itself: ("line", stroke_id, line_id).

Moving is soft: a moved knot takes the line along up to the neighboring knots, tapering off linearly by
arc length (straight pieces stay straight); a piece with both ends moved moves
rigidly. Knots at the same place (welded line ends, also on other lines) move together.
"""
import numpy as np

from . import extrude

WELD_TOL = 1e-5  # closer than this = the same point


def is_closed(points):
    return len(points) > 2 and np.linalg.norm(points[0] - points[-1]) < WELD_TOL


def detect_corners(points):
    """Inner point indices where the line kinks by at least CORNER_DEG (measured as in
    extruding, over a short piece of the slightly smoothed line – hand jitter does not count)."""
    pts = np.asarray(points, float)
    n = len(pts)
    if n < 3:
        return []
    arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    length = arc[-1]
    if length <= 1e-12:
        return []
    closed = is_closed(pts)
    samples = extrude.SAMPLES
    t = np.linspace(0, length, samples + 1)
    even = np.stack([np.interp(t, arc, pts[:, i]) for i in range(3)], axis=1)
    if closed:
        even, t = even[:-1], t[:-1]
    m_n = len(even)
    measure = extrude._smooth(even, closed)
    m = max(2, int(round(extrude.CORNER_SPAN * samples)))
    idx = np.arange(m_n)
    if closed:
        before, after = measure - measure[(idx - m) % m_n], measure[(idx + m) % m_n] - measure
        valid = np.ones(m_n, bool)
    else:
        before = measure - measure[np.clip(idx - m, 0, m_n - 1)]
        after = measure[np.clip(idx + m, 0, m_n - 1)] - measure
        valid = (idx >= m) & (idx < m_n - m)
    kink = np.where(valid, extrude._angle(before, after), 0.0)
    out = set()
    for peak in extrude._peaks(kink >= extrude.CORNER_DEG, kink, closed):
        k = int(np.argmin(np.abs(arc - t[peak])))  # nearest real point of the line
        if 0 < k < n - 1:
            out.add(k)
    return sorted(out)


def knots(curve):
    """Knot indices of the line: [0, corners …, n-1] (closed: 0 and n-1 are the same point).

    Corners are detected only once (on first use, for drawn lines right while drawing). If the point count changes
    afterwards (resampling, smoothing …), the known knots move to the same place on the line
    (same fraction of the arc length) – dissolved corners do not come back, inserted points stay."""
    n = len(curve.points)
    k = curve.knots
    if k is None or k[0] != n:
        memo = getattr(curve, "_knot_t", None)
        if k is not None and memo is not None and memo[0] == k:
            t_new = _arc_t(curve.points)
            k = (n, tuple(sorted({int(np.argmin(np.abs(t_new - t))) for t in memo[2]} - {0, n - 1})))
        else:
            k = (n, tuple(detect_corners(curve.points)))
        curve.knots = k
    memo = getattr(curve, "_knot_t", None)
    if memo is None or memo[0] != k or memo[1] != id(curve.points):  # remember the position of the knots on the line
        t = _arc_t(curve.points)
        curve._knot_t = (k, id(curve.points), tuple(float(t[i]) for i in k[1] if 0 < i < n - 1))
    return [0, *[i for i in k[1] if 0 < i < n - 1], n - 1]


def segments(curve):
    """Edges of the line as [(a, b)] of neighboring knots."""
    ks = knots(curve)
    return list(zip(ks[:-1], ks[1:]))


def insert_point(curve, index, t):
    """Insert a new knot on the piece index -> index+1 at t (0..1); returns its index.
    If the place is practically on an existing point, that becomes the knot."""
    pts, wid = curve.points, curve.widths
    knots(curve)
    inner = list(curve.knots[1])
    if t < 0.02 or t > 0.98:
        k = index if t < 0.5 else index + 1
    else:
        point = pts[index] + t * (pts[index + 1] - pts[index])
        width = wid[index] + t * (wid[index + 1] - wid[index])
        curve.points = np.vstack([pts[:index + 1], point, pts[index + 1:]])
        curve.widths = np.concatenate([wid[:index + 1], [width], wid[index + 1:]])
        k = index + 1
        inner = [i + 1 if i > index else i for i in inner]
    n = len(curve.points)
    if 0 < k < n - 1:
        inner = sorted(set(inner) | {k})
    curve.knots = (n, tuple(inner))
    return _densify_around(curve, k)


SOFT_MIN_POINTS = 24  # a piece next to an inserted point gets at least this many points (softly draggable)


def _densify_around(curve, k):
    """Subdivide the two pieces next to knot k finely if they have only a few points (e.g. a straight line
    of two points) – otherwise there would be nothing to bend when dragging softly, and a
    corner would result. The shape stays exact (new points lie on the old pieces). Returns the new index of k."""
    ks = knots(curve)
    if k not in ks:
        return k
    j = ks.index(k)
    sparse = {(ks[i], ks[i + 1]) for i in (j - 1, j) if 0 <= i < len(ks) - 1 and ks[i + 1] - ks[i] + 1 < SOFT_MIN_POINTS}
    if not sparse:
        return k
    pts, wid = curve.points, curve.widths
    out_p, out_w, new_index = [pts[0]], [wid[0]], {0: 0}
    for a, b in zip(ks[:-1], ks[1:]):
        seg, sw = pts[a:b + 1], wid[a:b + 1]
        if (a, b) in sparse:
            arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(seg, axis=0), axis=1))])
            t = np.linspace(0, arc[-1], SOFT_MIN_POINTS)
            seg = np.stack([np.interp(t, arc, seg[:, i]) for i in range(3)], axis=1) if arc[-1] > 0 else seg
            sw = np.interp(t, arc, sw) if arc[-1] > 0 else sw
        out_p.extend(seg[1:])
        out_w.extend(sw[1:])
        new_index[b] = len(out_p) - 1
    curve.points, curve.widths = np.array(out_p), np.array(out_w)
    m = len(curve.points)
    curve.knots = (m, tuple(sorted(new_index[i] for i in ks[1:-1])))
    return new_index[k]


def dissolve(curve, index):
    """Dissolve a corner or inserted point: the handle disappears, the line stays exactly as it is.
    Line ends (and the seam of closed lines) cannot be dissolved -> False."""
    n = len(curve.points)
    if not 0 < index < n - 1:
        return False
    knots(curve)
    inner = [k for k in curve.knots[1] if k != index]
    if len(inner) == len(curve.knots[1]):
        return False
    curve.knots = (n, tuple(inner))
    return True


def _arc_t(points):
    arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))])
    return arc / max(arc[-1], 1e-12)


# --- Hardness = angularity, derived from the shape (nothing stored) ---
# A point is as hard as the line running through it kinks there: soft up to SHARP_FROM_DEG (0), fully hard from
# SHARP_FULL_DEG (1), continuous in between. An edge is hard where the lines that cross it at its points
# (or end at it and continue) kink there – there the surface kinks; in between proportionally.
SHARP_FROM_DEG = 15.0
SHARP_FULL_DEG = 45.0  # middle (hardness 0.5) = extrude.CORNER_DEG: from there on it is a corner everywhere
SHARP_PROBE = 0.08  # direction at the point: measured over this fraction of the adjoining edge (second order)


def sharpness(deg):
    """Kink angle (degrees) -> hardness 0 … 1."""
    return float(np.clip((deg - SHARP_FROM_DEG) / (SHARP_FULL_DEG - SHARP_FROM_DEG), 0.0, 1.0))


def _lead(poly):
    """Direction at the start of the polyline (away from poly[0]): estimated from the places at s and 2s (parabola – a
    curve does not fake a kink), s = SHARP_PROBE of the length. None at length 0."""
    poly = np.asarray(poly, float)
    arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(poly, axis=0), axis=1))])
    if len(poly) < 2 or arc[-1] <= 1e-12:
        return None
    s = min(SHARP_PROBE * arc[-1], arc[-1] / 2)
    q1, q2 = (np.array([np.interp(x, arc, poly[:, i]) for i in range(3)]) for x in (s, 2 * s))
    d = 2 * (q1 - poly[0]) - 0.5 * (q2 - poly[0])
    n = float(np.linalg.norm(d))
    if n <= 1e-12:
        d, n = q1 - poly[0], float(np.linalg.norm(q1 - poly[0]))
    return d / n if n > 1e-12 else None


def side_points(side):
    """Edge piece (line, a, b, point at b?) as a polyline away from the point."""
    c, lo, hi, p_hi = side
    seg = c.points[lo:hi + 1]
    return seg[::-1] if p_hi else seg


def kink_deg(before, after):
    """Kink (degrees) between two polylines that both start at the point (0 = straight through)."""
    a, b = _lead(before), _lead(after)
    if a is None or b is None:
        return 0.0
    return float(np.degrees(np.arccos(np.clip(float(-a @ b), -1.0, 1.0))))


def pairs_at(refs, exclude=()):
    """Lines running through a point: [(side, side)] with side = (line, a, b, point at b?). A line with
    the point in its middle (or at the seam of a ring) runs through; two line ends likewise, if exactly two are there
    (split line, corner between two lines). refs: [(line, knot)] of the point; exclude: ids of lines that
    do not count (the edge along which the query is made)."""
    out, ends = [], []
    for c, k in refs:
        if c.id in exclude or len(c.points) < 2:
            continue
        ks = knots(c)
        n = len(c.points)
        if 0 < k < n - 1 and k in ks:
            i = ks.index(k)
            out.append(((c, ks[i - 1], k, True), (c, k, ks[i + 1], False)))
        elif is_closed(c.points) and len(ks) > 2:
            if k == 0:
                out.append(((c, ks[-2], n - 1, True), (c, 0, ks[1], False)))
        elif len(ks) >= 2:
            ends.append((c, ks[-2], k, True) if k == n - 1 else (c, 0, ks[1], False))
    if len(ends) == 2 and ends[0][0] is not ends[1][0]:
        out.append(tuple(ends))
    return out


def pair_kink(pair):
    return kink_deg(side_points(pair[0]), side_points(pair[1]))


def point_sharpness(refs, exclude=()):
    """Hardness of a point: the strongest kink of the lines running through it (without exclude)."""
    return max((sharpness(pair_kink(p)) for p in pairs_at(refs, exclude)), default=0.0)


def _refs_at(c, k, index):
    """[(line, knot)] of the same net point as knot k of c."""
    if index is None:
        return [(c, k)]
    out = [(o, j) for _, o, j in index.linked(c, k)]
    return out if any(o is c and j == k for o, j in out) else out + [(c, k)]


def hardness(c, k, index=None, corners=None, auto=True):
    """Hardness of knot k for dragging: how strongly the line itself kinks there (0 curve … 1 corner). A line end
    at which exactly one other line continues has the kink between the two; otherwise it is hard (free end, corner
    of several lines)."""
    n = len(c.points)
    refs = _refs_at(c, k, index)
    if 0 < k < n - 1 or is_closed(c.points):
        mine = pairs_at([(c, 0 if k == n - 1 else k)])
        return sharpness(pair_kink(mine[0])) if mine else 1.0
    others = [(o, j) for o, j in refs if o is not c]
    if len(others) != 1:
        return 1.0
    pairs = pairs_at([(c, k)] + others)
    return sharpness(pair_kink(pairs[0])) if pairs and pairs[0][1][0] is not pairs[0][0][0] else 1.0


def crease_along(c, refs_by_pid):
    """Crease hardness per line point (N,): at each point of the line the kink of the lines that cross it there or continue
    at it (itself does not count); between the points proportional by arc length. refs_by_pid:
    {point id: [(line, knot)]} – the core builds it from its point table (core/curve_surface.py). All soft: zeros."""
    ks = knots(c)
    pids = c.pids or {}
    h = np.array([point_sharpness(refs_by_pid.get(pids[k], []), {c.id}) if k in pids else 0.0 for k in ks])
    if not h.any():
        return np.zeros(len(c.points))
    arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(c.points, axis=0), axis=1))])
    return np.interp(arc, arc[ks], h)


_WIDTH_SEGS = [None, None]  # (key, segment arrays) of the lines asked last – the same ones for each extrusion


def width_near(lines, p, fallback):
    """Stroke width of the line nearest to p there (real, current width) – fallback without lines.
    All segments in one go (harbor test: extruding 123 surfaces, for each connecting line all lines one by one -> 3 s per
    preview image); the stacked segments stay remembered for the same lines."""
    lines = [c for c in lines if c is not None and len(c.points)]
    if not lines:
        return fallback
    key = tuple((id(c.points), id(c.widths)) for c in lines)
    if _WIDTH_SEGS[0] != key:
        a, ab, wa, wb, single = [], [], [], [], []
        for c in lines:
            pts, w = np.asarray(c.points, float), np.asarray(c.widths, float)
            if len(pts) < 2:
                single.append((pts[0], float(w[0])))
                continue
            a.append(pts[:-1]); ab.append(np.diff(pts, axis=0)); wa.append(w[:-1]); wb.append(w[1:])
        segs = (np.vstack(a), np.vstack(ab), np.concatenate(wa), np.concatenate(wb)) if a else None
        _WIDTH_SEGS[:] = [key, (segs, single, [c.points for c in lines])]  # hold on to the points: ids stay valid
    segs, single, _keep = _WIDTH_SEGS[1]
    p = np.asarray(p, float)
    best_d, best_w = np.inf, fallback
    if segs is not None:
        a, ab, wa, wb = segs
        t = np.clip(np.einsum("ij,ij->i", p - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-18), 0, 1)
        d = np.linalg.norm(a + ab * t[:, None] - p, axis=1)
        i = int(np.argmin(d))
        best_d, best_w = float(d[i]), float(wa[i] * (1 - t[i]) + wb[i] * t[i])
    for q, w in single:
        d = float(np.linalg.norm(q - p))
        if d < best_d:
            best_d, best_w = d, w
    return best_w


def widths_through(points, anchors, fallback):
    """Stroke widths (N,) of a new line that connects existing lines: at the anchor points anchors
    [(point index, width)] their width, in between proportional by arc length, before/after like the nearest."""
    pts = np.asarray(points, float)
    if not anchors:
        return np.full(len(pts), float(fallback))
    arc = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    anchors = sorted((int(i), float(w)) for i, w in anchors)
    return np.interp(arc, arc[[i for i, _ in anchors]], [w for _, w in anchors])


def widths_between(points, lines_a, lines_b, fallback):
    """Like widths_through for a line from one line (lines_a, at the start) to another (lines_b, at the end)."""
    pts = np.asarray(points, float)
    return widths_through(pts, [(0, width_near(lines_a, pts[0], fallback)),
                                (len(pts) - 1, width_near(lines_b, pts[-1], fallback))], fallback)


def smooth_points(seg, radius):
    """Smooth edge (J): Gaussian filter by arc length with the ABSOLUTE radius (sigma) radius, in the units of seg
    (the caller passes world points – the same radius smooths the same in the world, whatever the object, its
    size or its edge length). Open pieces: the deviation from the straight line between the two ends is filtered,
    odd-mirrored at both ends (the ends stay) – first small wobbles disappear, then the large arcs; from a radius of
    the piece's length on it is the straight line (the remainder would be below 1 %). Closed pieces (start = end)
    are filtered all around, at most with an eighth of their length (they do not shrink to a point)."""
    seg = np.asarray(seg, float)
    n = len(seg)
    if n < 3 or radius <= 0:
        return seg.copy()
    arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(seg, axis=0), axis=1))])
    length = arc[-1]
    if length <= 1e-12:
        return seg.copy()
    ds = np.gradient(arc)  # weight per point: distance to the neighbors (unevenly distributed points)
    if np.linalg.norm(seg[0] - seg[-1]) < 1e-9 * max(length, 1.0):
        sigma = min(float(radius), 0.12 * length)
        dx = np.abs(arc[:, None] - arc[None, :])
        dx = np.minimum(dx, length - dx)
        w = np.exp(-0.5 * (dx / sigma) ** 2) * ds[None, :]
        out = (w @ seg) / w.sum(axis=1, keepdims=True)
        out[-1] = out[0]
        return out
    chord = seg[0] + (arc / length)[:, None] * (seg[-1] - seg[0])
    if radius >= length:
        return chord
    dev = seg - chord
    sigma = float(radius)
    x, y = arc[:, None], arc[None, :]
    num = np.zeros((n, n))
    den = np.zeros((n, n))
    reach = int(np.ceil(4 * sigma / (2 * length))) + 1  # images of the odd 2L-periodic continuation within 4 sigma
    for k in range(-reach, reach + 1):
        direct = np.exp(-0.5 * ((x - y - 2 * k * length) / sigma) ** 2)
        mirror = np.exp(-0.5 * ((x + y - 2 * k * length) / sigma) ** 2)
        num += direct - mirror
        den += direct + mirror
    out = chord + ((num * ds[None, :]) @ dev) / (den * ds[None, :]).sum(axis=1, keepdims=True)
    out[0], out[-1] = seg[0], seg[-1]
    return out


def _falloff(t, soft_moved, soft_other):
    """Fraction of the displacement along a piece (t: 0 at the dragged point … 1 at the neighboring point). Soft means:
    no kink (slope 0) at this end; hard: straight. soft_*: 0 (hard) … 1 (soft) – intermediate values
    mix the shapes."""
    a, b = float(soft_moved), float(soft_other)
    both = 1 - (3 * t * t - 2 * t * t * t)
    return (a * b * both + a * (1 - b) * (1 - t * t) + (1 - a) * b * (1 - t) ** 2 + (1 - a) * (1 - b) * (1 - t))


# --- Closed lines --------------------------------------------------------------------------------------

