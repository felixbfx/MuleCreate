"""Lines in space: where two lines cross (crossings), and rotations of point attributes as quaternions (quat_of,
quat_mul). Used by the core (core/draw.py: crossings of a new stroke; core/move.py: rotation of a point) and
the snapping of the viewport.

(The curve net of the old scene model – point IDs per knot, its reconciliation sync, join, detach, knot_at – lived
here until the old model was deleted; in the core a shared point is one row of the point table, core/model.py.)
"""
import numpy as np


def crossings(a, b, tol):
    """Places where lines a and b cross in space (closer than tol): [(point_on_a, point_on_b)].
    One place per contact (the closest); lines that only appear to cross (on screen) lie farther apart."""
    pa, pb = np.asarray(a.points, float), np.asarray(b.points, float)
    if len(pa) < 2 or len(pb) < 2:
        return []
    if np.any(pa.min(axis=0) - tol > pb.max(axis=0)) or np.any(pb.min(axis=0) - tol > pa.max(axis=0)):
        return []
    p0, d1 = pa[:-1], np.diff(pa, axis=0)
    q0, d2 = pb[:-1], np.diff(pb, axis=0)
    # only piece pairs whose bounding boxes touch (with tol)
    lo_a, hi_a = np.minimum(pa[:-1], pa[1:]) - tol, np.maximum(pa[:-1], pa[1:]) + tol
    lo_b, hi_b = np.minimum(pb[:-1], pb[1:]), np.maximum(pb[:-1], pb[1:])
    hits = []
    for i in range(len(p0)):
        near = np.flatnonzero(np.all(lo_a[i] <= hi_b, axis=1) & np.all(hi_a[i] >= lo_b, axis=1))
        if not len(near):
            continue
        r = p0[i] - q0[near]
        a_ = d1[i] @ d1[i]
        e = np.einsum("ij,ij->i", d2[near], d2[near])
        b_ = d2[near] @ d1[i]
        c_ = r @ d1[i]
        f = np.einsum("ij,ij->i", d2[near], r)
        den = a_ * e - b_ * b_
        s = np.where(den > 1e-18, np.clip((b_ * f - c_ * e) / np.maximum(den, 1e-18), 0, 1), 0.0)
        t = np.clip((b_ * s + f) / np.maximum(e, 1e-18), 0, 1)
        s = np.clip((b_ * t - c_) / max(a_, 1e-18), 0, 1)
        ca = p0[i] + s[:, None] * d1[i]
        cb = q0[near] + t[:, None] * d2[near]
        d = np.linalg.norm(ca - cb, axis=1)
        for j in np.flatnonzero(d < tol):
            hits.append((float(d[j]), i + float(s[j]), ca[j], cb[j]))
    hits.sort(key=lambda h: h[1])
    out, last = [], None  # merge neighboring hits of the same contact: the closest place
    for h in hits:
        if last is not None and h[1] - last[1] < 2.0:
            if h[0] < last[0]:
                out[-1], last = (h[2], h[3]), h
            continue
        out.append((h[2], h[3]))
        last = h
    return out


# --- Point attributes (orient: quaternion w, x, y, z) ---

def quat_of(rot):
    """Rotation matrix -> quaternion (w, x, y, z)."""
    m = np.asarray(rot, float)
    w = np.sqrt(max(0.0, 1 + m[0, 0] + m[1, 1] + m[2, 2])) / 2
    x = np.sqrt(max(0.0, 1 + m[0, 0] - m[1, 1] - m[2, 2])) / 2
    y = np.sqrt(max(0.0, 1 - m[0, 0] + m[1, 1] - m[2, 2])) / 2
    z = np.sqrt(max(0.0, 1 - m[0, 0] - m[1, 1] + m[2, 2])) / 2
    x = np.copysign(x, m[2, 1] - m[1, 2])
    y = np.copysign(y, m[0, 2] - m[2, 0])
    z = np.copysign(z, m[1, 0] - m[0, 1])
    q = np.array([w, x, y, z])
    return q / np.linalg.norm(q)


def quat_mul(a, b):
    """Hamilton product a * b (first b, then a)."""
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return np.array([aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw])
