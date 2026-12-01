"""subd_patterns.py - coded Catmull-Clark cages for hard surfaces (Blender bmesh, headless).

The idea in one line: design topology in the surface's own (u, v) parameter space, where it is a flat quad grid,
and let a smooth parametric surface carry it into 3D. Curvature then never bends the pattern; every opening,
seam and junction is a *patch* that replaces a block of grid cells and matches the block's boundary vertex for
vertex, so the whole cage stays quads by construction.

Layers
  Hull        smooth surface S(u, v) lofted through section curves (u around, periodic; v along the sections)
  QMesh       a quad mesh whose vertices live in (u, v, h): h is an offset along the surface normal or a fixed
              direction (grooves, walls, towers). to_bmesh() maps it into 3D.
  patterns    grid(), seam rows, ring patches (hole, boss, hatch, tower), density steps (3-to-1, 2-to-1),
              end caps (circle-in-grid). Every pattern is a function that edits a QMesh.

Units are metres in the hull's space. Nothing here needs bpy except to_bmesh()/to_object().
"""
import math

import numpy as np


# ----------------------------------------------------------------------------------------------------------------
# smooth surface through section curves
# ----------------------------------------------------------------------------------------------------------------
def _resample_closed(pts, n, up):
    """Closed polyline -> n points evenly by arc length, starting at the point that lies furthest along `up` from the
    centre (so all sections start at the same feature and their vertices correspond)."""
    pts = np.asarray(pts, float)
    c = pts.mean(0)
    start = int(np.argmax((pts - c) @ np.asarray(up, float)))
    pts = np.roll(pts, -start, axis=0)
    # smooth first (periodic Catmull-Rom, 16 steps per span): resampling the polyline itself would put the
    # targets on a polygon, and its facets alias against the cage columns (ripples in the zebra)
    k = len(pts)
    f = np.linspace(0, 1, 16, endpoint=False)[:, None, None]
    pm, p0, p1, pp = np.roll(pts, 1, 0), pts, np.roll(pts, -1, 0), np.roll(pts, -2, 0)
    sm = 0.5 * (2 * p0 + (-pm + p1) * f + (2 * pm - 5 * p0 + 4 * p1 - pp) * f ** 2
                + (-pm + 3 * p0 - 3 * p1 + pp) * f ** 3)        # (16, k, 3)
    pts = sm.transpose(1, 0, 2).reshape(16 * k, 3)
    loop = np.vstack([pts, pts[:1]])
    seg = np.linalg.norm(np.diff(loop, axis=0), axis=1)
    s = np.concatenate([[0], np.cumsum(seg)])
    t = np.linspace(0, s[-1], n, endpoint=False)
    return np.stack([np.interp(t, s, loop[:, k]) for k in range(3)], 1)


def _smooth_open(pts, steps=16):
    """Catmull-Rom through an open polyline (ends padded by reflection), steps samples per span plus the end."""
    p = np.asarray(pts, float)
    ext = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
    f = np.linspace(0, 1, steps, endpoint=False)[:, None, None]
    pm, p0, p1, pp = ext[:-3], ext[1:-2], ext[2:-1], ext[3:]
    sm = 0.5 * (2 * p0 + (-pm + p1) * f + (2 * pm - 5 * p0 + 4 * p1 - pp) * f ** 2
                + (-pm + 3 * p0 - 3 * p1 + pp) * f ** 3)
    return np.vstack([sm.transpose(1, 0, 2).reshape(-1, 3), p[-1:]])


def _arc_resample(poly, n):
    """n points evenly by arc length along an open polyline, its end excluded."""
    seg = np.linalg.norm(np.diff(poly, axis=0), axis=1)
    s = np.concatenate([[0], np.cumsum(seg)])
    t = np.linspace(0, s[-1], n, endpoint=False)
    return np.stack([np.interp(t, s, poly[:, k]) for k in range(3)], 1), float(s[-1])


def find_corners(pts, angle=30.0):
    """Indices of the vertices of a closed polyline where it turns by more than `angle` degrees."""
    p = np.asarray(pts, float)
    a = p - np.roll(p, 1, 0); b = np.roll(p, -1, 0) - p
    cosv = (a * b).sum(1) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1) + 1e-12)
    return [int(i) for i in np.nonzero(np.degrees(np.arccos(np.clip(cosv, -1, 1))) > angle)[0]]


def _split_spans(pts, corners, up):
    """Rotate a closed polyline so the corner furthest along `up` comes first; return the spans corner -> corner."""
    p = np.asarray(pts, float)
    c = p.mean(0)
    first = max(range(len(corners)), key=lambda k: float(np.dot(p[corners[k]] - c, up)))
    cs = corners[first:] + corners[:first]
    spans = []
    for k in range(len(cs)):
        a, b = cs[k], cs[(k + 1) % len(cs)]
        idx = list(range(a, b + 1)) if b > a else list(range(a, len(p))) + list(range(0, b + 1))
        spans.append(p[idx])
    return spans


def _natural_spline_m(t, y):
    """Second derivatives of a natural cubic spline through (t, y); y (S, ...)."""
    n = len(t)
    m = np.zeros_like(y)
    if n < 3:
        return m
    h = np.diff(t)
    a = np.zeros(n); b = np.ones(n); c = np.zeros(n)
    d = np.zeros_like(y)
    for i in range(1, n - 1):
        a[i] = h[i - 1]; b[i] = 2 * (h[i - 1] + h[i]); c[i] = h[i]
        d[i] = 6 * ((y[i + 1] - y[i]) / h[i] - (y[i] - y[i - 1]) / h[i - 1])
    # parabolic run-out (m[0] = m[1], m[-1] = m[-2]): the end sections keep the curvature of their neighbours
    # (a natural spline would flatten a nose right where its cap starts)
    b[1] += a[1]; b[n - 2] += c[n - 2]
    a[1] = 0.0; c[n - 2] = 0.0
    # Thomas algorithm
    cp = np.zeros(n); dp = np.zeros_like(y)
    for i in range(1, n - 1):
        den = b[i] - a[i] * cp[i - 1]
        cp[i] = c[i] / den
        dp[i] = (d[i] - a[i] * dp[i - 1]) / den
    for i in range(n - 2, 0, -1):
        m[i] = dp[i] - cp[i] * m[i + 1]
    m[0] = m[1]; m[n - 1] = m[n - 2]
    return m


class Hull:
    """Smooth surface lofted through closed section curves.

    sections : list of (K_i, 3) closed polylines, ordered along the body, all running the same way round.
    up       : direction that marks vertex 0 of every section (seam of the u parameter).
    u in [0, 1) runs round each section (periodic), v in [0, 1] runs from the first to the last section
    (chord length of the section centres). Su x Sv is made to point outwards."""

    def __init__(self, sections, up=(0, 0, 1), dense=1024, corner_angle=None, corners=None):
        """corner_angle / corners: sections with hard corners (a box, a chine, a deck edge). Every section must have
        the same number of corners (found where the outline turns by more than corner_angle degrees, or given as an
        index list per section). Each corner then sits at the same u on every section (self.corner_u), so a cage
        column can run exactly along it; between corners the sections are resampled evenly and never smoothed
        across a corner."""
        self.corner_u, self.span_len = [], []
        up = np.asarray(up, float)
        if corner_angle is not None or corners is not None:
            cl = corners or [find_corners(s, corner_angle) for s in sections]
            if len({len(c) for c in cl}) != 1 or not cl[0]:
                raise ValueError(f"every section needs the same number of corners, found {[len(c) for c in cl]}")
            spans = [_split_spans(s, c, up) for s, c in zip(sections, cl)]
            smooth = [[_smooth_open(sp_) for sp_ in ss] for ss in spans]
            lens = np.array([[float(np.linalg.norm(np.diff(q, axis=0), axis=1).sum()) for q in ss] for ss in smooth])
            share = (lens / lens.sum(1, keepdims=True)).mean(0)
            counts = np.maximum(2, np.round(share * dense).astype(int))
            counts[-1] += dense - counts.sum()
            self.P = np.stack([np.vstack([_arc_resample(q, n)[0] for q, n in zip(ss, counts)]) for ss in smooth])
            self.corner_u = list(np.concatenate([[0], np.cumsum(counts)[:-1]]) / dense)
            self.span_len = list(lens.mean(0))
        else:
            self.P = np.stack([_resample_closed(s, dense, up) for s in sections])  # (S, D, 3)
        # v follows the surface: mean distance between corresponding points of neighbouring sections (meridian
        # length), so even rows stay even where the body turns (noses, tails)
        d = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(self.P, axis=0), axis=2).mean(1))])
        self.t = d / d[-1]
        self.M = _natural_spline_m(self.t, self.P)
        self.D = dense
        self.sign = 1.0
        # outward check at the middle
        p = self.point(0.0, 0.5); n = self.normal(0.0, 0.5)
        c = self.point(np.linspace(0, 1, 16, endpoint=False), np.full(16, 0.5)).mean(0)
        if np.dot(p - c, n) < 0:
            self.sign = -1.0

    def _along(self, v):
        """Spline weights: evaluate all dense columns at v -> (..., D, 3)."""
        v = np.clip(v, 0.0, 1.0)
        k = np.clip(np.searchsorted(self.t, v) - 1, 0, len(self.t) - 2)
        t0, t1 = self.t[k], self.t[k + 1]
        h = t1 - t0
        A = (t1 - v) / h; B = (v - t0) / h
        C = (A ** 3 - A) * h * h / 6; Dd = (B ** 3 - B) * h * h / 6
        P, M = self.P, self.M
        return (A[..., None, None] * P[k] + B[..., None, None] * P[k + 1]
                + C[..., None, None] * M[k] + Dd[..., None, None] * M[k + 1])

    def point(self, u, v):
        u = np.asarray(u, float); v = np.asarray(v, float)
        scalar = u.ndim == 0
        u = np.atleast_1d(u); v = np.atleast_1d(v)
        cols = self._along(v)  # (N, D, 3)
        x = (u % 1.0) * self.D
        i0 = np.floor(x).astype(int) % self.D
        i1 = (i0 + 1) % self.D
        im = (i0 - 1) % self.D; ip = (i1 + 1) % self.D
        f = (x - np.floor(x))[:, None]
        r = np.arange(len(u))
        p0, p1, pm, pp = cols[r, i0], cols[r, i1], cols[r, im], cols[r, ip]
        # Catmull-Rom across the dense samples: smooth in u as well
        f2, f3 = f * f, f * f * f
        out = 0.5 * ((2 * p0) + (-pm + p1) * f + (2 * pm - 5 * p0 + 4 * p1 - pp) * f2 + (-pm + 3 * p0 - 3 * p1 + pp) * f3)
        return out[0] if scalar else out

    def derivs(self, u, v, eps=1e-4):
        u = np.atleast_1d(np.asarray(u, float)); v = np.atleast_1d(np.asarray(v, float))
        su = (self.point(u + eps, v) - self.point(u - eps, v)) / (2 * eps)
        va = np.clip(v - eps, 0, 1); vb = np.clip(v + eps, 0, 1)
        sv = (self.point(u, vb) - self.point(u, va)) / (vb - va)[:, None]
        return su, sv

    def normal(self, u, v):
        su, sv = self.derivs(u, v)
        n = np.cross(su, sv) * self.sign
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
        return n[0] if np.ndim(u) == 0 else n

    def metric(self, u, v):
        """Metres per unit u and per unit v at (u, v)."""
        su, sv = self.derivs(u, v)
        return float(np.linalg.norm(su[0])), float(np.linalg.norm(sv[0]))


def ellipse_end_sections(x_from, x_tip, radius, r_last, n=6, axis="x", seg=96):
    """Sections of an elliptic nose/tail from the full radius at x_from towards the tip at x_tip, ending at radius
    r_last (the ring a grid cap closes). Returns (sections, cap_length): give cap_length to loft_hull. Making the
    nose part of the loft keeps it curvature-continuous with the body (a separate dome would only be tangent-
    continuous: the zebra stripes kink at the joint)."""
    a = x_tip - x_from
    ts = np.linspace(0, math.acos(r_last / radius), n + 1)[1:]   # angle from the equator
    secs = [circle_section((x_from + a * math.sin(t), 0, 0), radius * math.cos(t), seg, axis) for t in ts]
    return secs, abs(a) * (1 - math.sin(ts[-1]))


def circle_section(center, radius, n=64, axis="x", squash=1.0):
    """Closed circle (or ellipse via squash on the vertical) perpendicular to an axis - a helper for lofts."""
    a = np.linspace(0, 2 * math.pi, n, endpoint=False)
    c = np.asarray(center, float)
    y, z = radius * np.cos(a), radius * squash * np.sin(a)
    if axis == "x":
        return np.stack([np.full(n, c[0]), c[1] + y, c[2] + z], 1)
    raise ValueError(axis)


# ----------------------------------------------------------------------------------------------------------------
# quad mesh in parameter space
# ----------------------------------------------------------------------------------------------------------------
class QMesh:
    """Vertices in (u, v, h, dirmode); faces as index tuples; one tag per face (hull, door, groove ...).
    dirmode 'n' = h along the surface normal at (u, v); a 3-vector = h along that fixed direction."""

    def __init__(self):
        self.uv = []      # [u, v]
        self.h = []
        self.dir = []
        self.faces = []
        self.ftag = []
        self.grid = None  # ids[j][i] of the base grid, when built by grid()
        self.closed_u = True
        self.extra3d = {}  # vid -> explicit 3D point (caps)
        self.nofit = set()  # vertices fit_limit leaves alone (held edges: their softening is meant)

    def add(self, u, v, h=0.0, d="n"):
        self.uv.append([float(u), float(v)]); self.h.append(float(h)); self.dir.append(d)
        return len(self.uv) - 1

    def face(self, ids, tag="hull"):
        self.faces.append(tuple(ids)); self.ftag.append(tag)

    def remove_faces(self, keep):
        fs = [(f, t) for f, t in zip(self.faces, self.ftag) if keep(f, t)]
        self.faces = [f for f, _ in fs]; self.ftag = [t for _, t in fs]

    # ---- to 3D --------------------------------------------------------------------------------------------------
    def points3d(self, hull):
        uv = np.asarray(self.uv)
        P = hull.point(uv[:, 0], uv[:, 1])
        N = hull.normal(uv[:, 0], uv[:, 1])
        H = np.asarray(self.h)
        for i, d in enumerate(self.dir):
            if isinstance(d, str):
                P[i] = P[i] + H[i] * N[i]
            elif isinstance(d, tuple):          # ("b", w, up): blend from the surface normal to a fixed direction
                dv = (1 - d[1]) * N[i] + d[1] * np.asarray(d[2], float)
                P[i] = P[i] + H[i] * dv / np.linalg.norm(dv)
            else:
                P[i] = P[i] + H[i] * np.asarray(d, float)
        for i, p in self.extra3d.items():
            P[i] = p
        return P

    def compact(self):
        used = sorted({i for f in self.faces for i in f})
        remap = {o: n for n, o in enumerate(used)}
        self.uv = [self.uv[i] for i in used]; self.h = [self.h[i] for i in used]
        self.dir = [self.dir[i] for i in used]
        self.extra3d = {remap[i]: p for i, p in self.extra3d.items() if i in remap}
        self.nofit = {remap[i] for i in self.nofit if i in remap}
        self.faces = [tuple(remap[i] for i in f) for f in self.faces]
        if self.grid is not None:
            self.grid = [[remap.get(i, -1) for i in row] for row in self.grid]
        return remap


def limit_points(P, faces):
    """Catmull-Clark limit positions of the cage vertices (all-quad cage). Interior vertex of valence n:
    (n^2 v + 4 sum(edge neighbours) + sum(face-opposite vertices)) / (n (n + 5)); boundary vertex: (a + 4 v + b) / 6
    along its boundary edges; boundary corners stay."""
    nv = len(P)
    E = [set() for _ in range(nv)]; F = [[] for _ in range(nv)]
    from collections import Counter
    edge_use = Counter()
    for f in faces:
        k = len(f)
        for i in range(k):
            a, b = f[i], f[(i + 1) % k]
            E[a].add(b); E[b].add(a)
            edge_use[(min(a, b), max(a, b))] += 1
            if k == 4:
                F[a].append(f[(i + 2) % 4])
    bnd = [[] for _ in range(nv)]
    for (a, b), c in edge_use.items():
        if c == 1:
            bnd[a].append(b); bnd[b].append(a)
    return E, F, bnd


def fit_limit(qm, hull, iters=16):
    """Move the cage vertices of smooth areas along their normal until the Catmull-Clark limit surface lands on the
    designed surface. Without it a coarse area shrinks more than a fine one (a dent wherever density changes:
    density steps, ring patches, caps). Smooth = h is 0 and no edge neighbour is lifted or sunk; grooves, walls and
    support-loop corners keep their place, their softening is meant."""
    T = qm.points3d(hull)
    E, F, bnd = limit_points(T, qm.faces)
    H = np.abs(np.asarray(qm.h))
    nv = len(T)
    smooth = [H[i] < 1e-9 and all(H[j] < 1e-9 for j in E[i]) and len(E[i]) > 0 and i not in qm.nofit
              for i in range(nv)]
    idx = [i for i in range(nv) if smooth[i]]
    # orientation-free normals from the neighbours (smallest principal axis)
    N = np.zeros_like(T)
    for i in idx:
        nb = T[list(E[i])] - T[i]
        _, _, vt = np.linalg.svd(np.vstack([nb, -nb]), full_matrices=False)
        N[i] = vt[-1]
    X = T.copy()
    for _ in range(iters):
        L = X.copy()
        for i in idx:
            if bnd[i]:
                if len(bnd[i]) == 2:
                    a, b = bnd[i]
                    L[i] = (X[a] + 4 * X[i] + X[b]) / 6
                continue
            n = len(E[i])
            if len(F[i]) != n:
                continue
            L[i] = (n * n * X[i] + 4 * X[list(E[i])].sum(0) + X[F[i]].sum(0)) / (n * (n + 5))
        for i in idx:
            X[i] += np.dot(T[i] - L[i], N[i]) * N[i]
    return X


def to_bmesh(qm, hull, fit=True):
    """QMesh -> bmesh.types.BMesh (face tags as an int layer "tag"; qm.tag_names lists their names).
    fit: compensate the subdivision shrink on smooth areas (fit_limit) - leave on unless the cage is final as is."""
    import bmesh
    qm.compact()
    P = fit_limit(qm, hull) if fit else qm.points3d(hull)
    bm = bmesh.new()
    vs = [bm.verts.new(p) for p in P]
    bm.verts.ensure_lookup_table()
    tags = sorted(set(qm.ftag))
    lay = bm.faces.layers.int.new("tag")
    for f, t in zip(qm.faces, qm.ftag):
        try:
            bf = bm.faces.new([vs[i] for i in f])
        except ValueError:
            continue
        bf[lay] = tags.index(t)
        bf.smooth = True
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])  # one consistent, outward winding
    bm.normal_update()
    qm.tag_names = tags  # index of the int layer "tag" -> name
    return bm


def to_object(bm, name, levels=0, collection=None):
    """bmesh -> mesh object (optionally with a Subdivision Surface modifier)."""
    import bpy
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    ob = bpy.data.objects.new(name, me)
    (collection or bpy.context.scene.collection).objects.link(ob)
    if levels:
        m = ob.modifiers.new("Subdivision", "SUBSURF")
        m.levels = m.render_levels = levels
        m.quality = 3
    return ob


# ----------------------------------------------------------------------------------------------------------------
# base grid and seams
# ----------------------------------------------------------------------------------------------------------------
def grid(nu, v_rows, closed_u=True, u0=0.0, u1=1.0, u_of=None, qm=None, tag="hull", u_cols=None):
    """Structured quad grid. nu columns round (periodic when closed_u), rows at v_rows (a list of numbers, or of
    callables v(u) for rows that bend - seams). u_of(i, v) may bend columns the same way. u_cols: explicit column
    positions instead of even ones (hulls with corners: corner_columns)."""
    qm = qm or QMesh(); qm.closed_u = closed_u
    if u_cols is not None:
        nu = len(u_cols) if closed_u else len(u_cols) - 1
        u_of = (lambda i, v, _c=list(u_cols): _c[i])
    ncol = nu if closed_u else nu + 1
    ids = []
    for j, vr in enumerate(v_rows):
        row = []
        for i in range(ncol):
            u = u0 + (u1 - u0) * i / nu
            v = vr(u) if callable(vr) else vr
            if u_of is not None:
                u = u_of(i, v)
            row.append(qm.add(u, v))
        ids.append(row)
    for j in range(len(v_rows) - 1):
        for i in range(nu):
            a, b = ids[j][i], ids[j][(i + 1) % ncol] if closed_u else ids[j][i + 1]
            c = ids[j + 1][(i + 1) % ncol] if closed_u else ids[j + 1][i + 1]
            d = ids[j + 1][i]
            qm.face((a, b, c, d), tag)
    qm.grid = ids
    return qm


def seam_rows(v_base, v_seam, width, support, sv_metric, depth=0.0):
    """Rows for a grid with one seam (panel line) that follows the curve v = v_seam(u) all the way round.

    v_base : list of plain row values (the hull's even rows)
    v_seam : callable u -> v (the seam curve in parameter space; a slanted or wavy ring)
    width  : half width of the groove in metres; support: distance of the support loops from the groove edge
    Returns (rows, depth_rows) where depth_rows maps a row index to its h (groove bottom).
    The plain rows nearest the seam are moved out of its way so spacing stays even - no loop is cut."""
    e1 = width / sv_metric; e2 = (width + support) / sv_metric
    mid = float(np.mean([v_seam(u) for u in np.linspace(0, 1, 32, endpoint=False)]))
    amp = max(abs(v_seam(u) - mid) for u in np.linspace(0, 1, 64, endpoint=False))
    # drop plain rows that would collide with the seam band (band + amplitude + one cell of air)
    cell = float(np.median(np.diff(v_base)))
    keep_lo = [v for v in v_base if v < mid - amp - e2 - 0.6 * cell]
    keep_hi = [v for v in v_base if v > mid + amp + e2 + 0.6 * cell]
    lo_edge = keep_lo[-1]; hi_edge = keep_hi[0]

    def follow(off, w):
        # a row between a plain row and the seam: blends the straight row into the seam's shape
        return lambda u: (1 - w) * (lo_edge if off < 0 else hi_edge) + w * (v_seam(u) + off)

    # in-between rows on each side so the cells next to the band are about one cell tall
    gap_lo = (mid - e2) - lo_edge; gap_hi = hi_edge - (mid + e2)
    n_lo = max(0, int(round(gap_lo / cell)) - 1); n_hi = max(0, int(round(gap_hi / cell)) - 1)
    rows = list(keep_lo)
    for k in range(1, n_lo + 1):
        w = k / (n_lo + 1)
        rows.append((lambda w_: (lambda u: (1 - w_) * lo_edge + w_ * (v_seam(u) - e2)))(w))
    band = [(-e2, 0.0), (-e1, 0.0), (0.0, -depth), (e1, 0.0), (e2, 0.0)]
    depth_rows = {}
    for off, h in band:
        depth_rows[len(rows)] = h
        rows.append((lambda o: (lambda u: v_seam(u) + o))(off))
    for k in range(1, n_hi + 1):
        w = k / (n_hi + 1)
        rows.append((lambda w_: (lambda u: w_ * hi_edge + (1 - w_) * (v_seam(u) + e2)))(w))
    rows += keep_hi
    return rows, depth_rows


def apply_row_heights(qm, depth_rows, tag="seam"):
    for j, h in depth_rows.items():
        for vid in qm.grid[j]:
            qm.h[vid] = h
    # tag the faces of the band
    band = set()
    js = sorted(depth_rows)
    for j in js[:-1]:
        band |= set(qm.grid[j])
    band_hi = set(qm.grid[js[-1]])
    for k, f in enumerate(qm.faces):
        if all(i in band | band_hi for i in f) and any(i in band for i in f):
            qm.ftag[k] = tag


def circ_mean(u):
    """Mean of periodic u values in [0, 1)."""
    a = 2 * math.pi * np.asarray(u, float)
    return float((math.atan2(np.sin(a).mean(), np.cos(a).mean()) / (2 * math.pi)) % 1.0)


# ----------------------------------------------------------------------------------------------------------------
# block boundary of a grid region
# ----------------------------------------------------------------------------------------------------------------
def block_loop(qm, i0, i1, j0, j1):
    """Vertex ids round the block of cells i0..i1 x j0..j1 (counter-clockwise in u, v, starting at (i0, j0)) and the
    four corner positions in that list."""
    g = qm.grid
    ncol = len(g[0])
    col = lambda i: i % ncol
    loop = [g[j0][col(i)] for i in range(i0, i1)]
    loop += [g[j][col(i1)] for j in range(j0, j1)]
    loop += [g[j1][col(i)] for i in range(i1, i0, -1)]
    loop += [g[j][col(i0)] for j in range(j1, j0, -1)]
    nx, ny = i1 - i0, j1 - j0
    return loop, (0, nx, nx + ny, 2 * nx + ny), nx, ny


def remove_block(qm, i0, i1, j0, j1):
    g = qm.grid; ncol = len(g[0])
    inside = {g[j][i % ncol] for j in range(j0 + 1, j1) for i in range(i0 + 1, i1)}
    cells = set()
    for j in range(j0, j1):
        for i in range(i0, i1):
            cells.add(frozenset((g[j][i % ncol], g[j][(i + 1) % ncol], g[j + 1][(i + 1) % ncol], g[j + 1][i % ncol])))
    qm.remove_faces(lambda f, t: frozenset(f) not in cells)
    return inside


# ----------------------------------------------------------------------------------------------------------------
# outlines in the block's metric frame
# ----------------------------------------------------------------------------------------------------------------
def rounded_rect(hw, hh, r, counts, offset=0.0, arc_weight=2.0):
    """Points of a rounded rectangle (half sizes hw, hh of the straight parts' end points, corner radius r), offset
    outwards by `offset`, sampled side by side with counts = (bottom, right, top, left) segments. Side k runs from the
    middle of one corner arc to the middle of the next, so the block corners map onto the 45 degree points of the
    arcs. hw = hh = 0 gives a circle of radius r."""
    r = max(r + offset, 1e-6)
    hw, hh = max(hw, 0.0), max(hh, 0.0)
    centres = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]          # BL, BR, TR, TL
    mids = [225, 315, 45, 135]
    out = []
    for k in range(4):
        n = counts[k]
        c0, c1 = centres[k], centres[(k + 1) % 4]
        a0 = math.radians(mids[k]); a1 = a0 + math.radians(45)       # half arc after the start corner
        b0 = math.radians(mids[(k + 1) % 4] - 45); b1 = math.radians(mids[(k + 1) % 4])
        p_a1 = np.array(c0) + r * np.array([math.cos(a1), math.sin(a1)])
        p_b0 = np.array(c1) + r * np.array([math.cos(b0), math.sin(b0)])
        L_arc = r * math.pi / 4
        L_str = float(np.linalg.norm(p_b0 - p_a1))
        W = arc_weight
        tot = W * L_arc * 2 + L_str
        for s in range(n):
            t = tot * s / n
            if t < W * L_arc:
                a = a0 + (a1 - a0) * t / (W * L_arc)
                p = np.array(c0) + r * np.array([math.cos(a), math.sin(a)])
            elif t < W * L_arc + L_str:
                f = (t - W * L_arc) / max(L_str, 1e-12)
                p = p_a1 + (p_b0 - p_a1) * f
            else:
                f = (t - W * L_arc - L_str) / (W * L_arc)
                a = b0 + (b1 - b0) * f
                p = np.array(c1) + r * np.array([math.cos(a), math.sin(a)])
            out.append(p)
    return np.array(out)


# ----------------------------------------------------------------------------------------------------------------
# the ring patch engine (holes, bosses, hatches, towers)
# ----------------------------------------------------------------------------------------------------------------
def ring_patch(qm, hull, block, outline, profile, n_morph=1, fill="grid", n_back=2, back_scale=0.55, tag="detail",
               up_dir=None, relax=20):
    """Replace a block of grid cells by concentric rings that turn the block's square boundary into `outline`
    and then follow `profile`.

    block   : (i0, i1, j0, j1) cells of qm.grid
    outline : (hw, hh, r) rounded rectangle in metres, centred in the block (hw = hh = 0: circle of radius r)
    profile : list of rings (offset, h, dirmode) - offset of the outline in metres (+ outwards), h its height;
              dirmode 'n' (surface normal), 'up' (the block's centre normal, for straight walls) or a number w in
              0..1 (blend from normal to up - fillet rings)
    n_morph : rings between the block boundary and the first profile ring (square -> outline)
    fill    : 'grid' fills the inside with a grid (after n_back rings that turn the outline back into a square,
              so the four 3-poles sit on the flat face, away from the edge); 'open' leaves a hole.
    Returns dict of ring id lists (for checks) and the corner (pole) vertices it made."""
    i0, i1, j0, j1 = block
    loop, corners, nx, ny = block_loop(qm, i0, i1, j0, j1)
    remove_block(qm, i0, i1, j0, j1)
    uvb = np.array([qm.uv[i] for i in loop])
    # unwrap u round the block centre (u is periodic: circular mean)
    cu = circ_mean(uvb[:, 0]); cv = float(np.mean(uvb[:, 1]))
    du = ((uvb[:, 0] - cu + 0.5) % 1.0) - 0.5
    cu = (cu + float(du.mean())) % 1.0; du = ((uvb[:, 0] - cu + 0.5) % 1.0) - 0.5
    su, sv = hull.metric(cu, cv)
    R = np.stack([du * su, (uvb[:, 1] - cv) * sv], 1)   # block boundary in metres
    counts = (nx, ny, nx, ny)
    hw, hh, r = outline
    up = np.asarray(up_dir if up_dir is not None else hull.normal(cu, cv), float)

    def to_uv(xy):
        return cu + xy[:, 0] / su, cv + xy[:, 1] / sv

    def mk_ring(xy, h, d):
        u, v = to_uv(xy)
        dd = "n" if d == "n" else up if d == "up" else ("b", float(d), tuple(up))
        return [qm.add(u[k], v[k], h, dd) for k in range(len(xy))]

    rings = [loop]
    info = {"rings": [], "corner_outer": [loop[c] for c in corners]}
    O0 = rounded_rect(hw, hh, r, counts, profile[0][0])
    ext_o, ext_b = np.abs(O0).max(0), np.abs(R).max(0)
    if np.any(ext_o > ext_b - 0.35 * np.array([ext_b[0] * 2 / nx, ext_b[1] * 2 / ny])):
        raise ValueError(f"ring_patch: outline ({ext_o[0]:.3f} x {ext_o[1]:.3f} m half size) does not fit the block "
                         f"({ext_b[0]:.3f} x {ext_b[1]:.3f} m) with a third of a cell of margin - use a bigger block")
    layers = [R] + [(1 - k / (n_morph + 1)) * R + k / (n_morph + 1) * O0 for k in range(1, n_morph + 1)] + [O0]
    # relax the morph rings (Laplacian in the block's metric plane; block boundary and outline stay): even cells
    # where the square turns round keep the highlights on the surrounding surface calm
    for _ in range(relax):
        for k in range(1, n_morph + 1):
            L_ = layers[k]
            layers[k] = 0.25 * (np.roll(L_, 1, 0) + np.roll(L_, -1, 0) + layers[k - 1] + layers[k + 1])
    for k in range(1, n_morph + 1):
        rings.append(mk_ring(layers[k], 0.0, "n"))
    for off, h, d in profile:
        rings.append(mk_ring(rounded_rect(hw, hh, r, counts, off), h, d))
        info["rings"].append(rings[-1])
    last_off, last_h, last_d = profile[-1]
    if fill == "grid":
        OL = rounded_rect(hw, hh, r, counts, last_off)
        ext = np.abs(OL).max(0)
        K = R / np.abs(R).max(0) * ext * back_scale
        for k in range(1, n_back + 1):
            t = k / (n_back + 1) if n_back > 1 else 0.5
            t = min(1.0, t * 1.4)
            rings.append(mk_ring((1 - t) * OL + t * K, last_h, last_d))
    for a, b in zip(rings[:-1], rings[1:]):
        n = len(a)
        for k in range(n):
            qm.face((a[k], a[(k + 1) % n], b[(k + 1) % n], b[k]), tag)
    if fill == "grid":
        inner = rings[-1]
        info["corner_inner"] = [inner[c] for c in corners]
        _coons_fill(qm, inner, nx, ny, tag)
    else:
        info["corner_inner"] = []
    info["block_center_uv"] = (cu, cv)
    return info


def _coons_fill(qm, loop, nx, ny, tag):
    """Fill a closed loop of 2(nx+ny) vertices (corners at 0, nx, nx+ny, 2nx+ny) with an nx x ny grid."""
    uv = np.array([qm.uv[i] for i in loop]); h = np.array([qm.h[i] for i in loop])
    d = qm.dir[loop[0]]
    cu = circ_mean(uv[:, 0]); uv[:, 0] = ((uv[:, 0] - cu + 0.5) % 1.0) - 0.5 + cu
    X = np.column_stack([uv, h])
    bottom = [loop[i] for i in range(0, nx + 1)]
    right = [loop[i] for i in range(nx, nx + ny + 1)]
    top = [loop[(2 * nx + ny - i)] for i in range(0, nx + 1)]           # left -> right
    left = [loop[(2 * nx + 2 * ny - j) % len(loop)] for j in range(0, ny + 1)]  # bottom -> top
    pos = {vid: X[loop.index(vid)] for vid in loop}
    ids = [[None] * (nx + 1) for _ in range(ny + 1)]
    for i in range(nx + 1):
        ids[0][i] = bottom[i]; ids[ny][i] = top[i]
    for j in range(ny + 1):
        ids[j][0] = left[j]; ids[j][nx] = right[j]
    P00, P10, P11, P01 = pos[bottom[0]], pos[bottom[nx]], pos[top[nx]], pos[top[0]]
    for j in range(1, ny):
        for i in range(1, nx):
            s, t = i / nx, j / ny
            p = ((1 - t) * pos[bottom[i]] + t * pos[top[i]] + (1 - s) * pos[left[j]] + s * pos[right[j]]
                 - ((1 - s) * (1 - t) * P00 + s * (1 - t) * P10 + s * t * P11 + (1 - s) * t * P01))
            ids[j][i] = qm.add(p[0], p[1], p[2], d)
    for j in range(ny):
        for i in range(nx):
            qm.face((ids[j][i], ids[j][i + 1], ids[j + 1][i + 1], ids[j + 1][i]), tag)


# ----------------------------------------------------------------------------------------------------------------
# ready-made openings and junctions (thin wrappers over ring_patch with tested profiles)
# ----------------------------------------------------------------------------------------------------------------
def round_hole(qm, hull, block, radius, depth, support=0.012, fill="open", tag="hole"):
    """Round hole (or recess with fill='grid') into the surface. Segment count = 2(nx+ny) of the block; square
    blocks give 4n segments - the circle-in-grid rule."""
    prof = [(support, 0.0, "n"), (0.0, 0.0, "n"), (0.0, -support, "up"), (0.0, -depth + support, "up"),
            (0.0, -depth, "up")]
    if fill == "grid":
        prof += [(-support, -depth, "up")]
    return ring_patch(qm, hull, block, (0.0, 0.0, radius), prof, n_morph=1, fill=fill, tag=tag)


def round_boss(qm, hull, block, radius, height, fillet=0.02, support=0.01, tag="boss"):
    """Round boss standing on the surface, with a small fillet at its foot and a held top edge."""
    prof = [(fillet, 0.0, "n")]   # no support loop at the foot: a fillet runs out tangentially
    prof += _fillet(fillet, 2)
    prof += [(0.0, height - support, "up"), (0.0, height, "up"), (-support, height, "up")]
    return ring_patch(qm, hull, block, (0.0, 0.0, radius), prof, n_morph=1, fill="grid", tag=tag)


def hatch(qm, hull, block, half_w, half_h, corner_r, gap=0.006, depth=0.012, support=0.006, tag="hatch"):
    """Rectangular door/hatch as a panel line cut into a curved panel: a groove round a rounded rectangle, held by a
    support loop on each side; the door face keeps the hull's curvature (h along the normal)."""
    g, s = gap, support
    prof = [(g + s, 0.0, "n"), (g, 0.0, "n"), (g, -depth, "n"), (-g, -depth, "n"), (-g, 0.0, "n"), (-g - s, 0.0, "n")]
    return ring_patch(qm, hull, block, (half_w - corner_r, half_h - corner_r, corner_r), prof, n_morph=1,
                      fill="grid", n_back=2, tag=tag)


def tower(qm, hull, block, half_w, half_h, corner_r, height, fillet=0.15, support=0.03, tag="tower"):
    """Tower / fin / sail on a hull (a T-junction): footprint a rounded rectangle, a filleted foot that blends into
    the hull, straight walls along the block normal, a held top edge and a gridded top."""
    prof = [(fillet, 0.0, "n")]   # no support loop at the foot: a fillet runs out tangentially
    prof += _fillet(fillet, 3)
    prof += [(0.0, fillet + support, "up"), (0.0, height * 0.5, "up"), (0.0, height - support, "up"),
             (0.0, height, "up"), (-support, height, "up")]
    return ring_patch(qm, hull, block, (half_w - corner_r, half_h - corner_r, corner_r), prof, n_morph=2,
                      fill="grid", n_back=2, tag=tag)


def _fillet(f, n):
    """Rings of a quarter-round fillet between surface (offset f, h 0) and wall (offset 0, h f), interior only."""
    out = []
    for k in range(1, n + 1):
        a = math.pi / 2 * k / (n + 1)
        # direction turns from the surface normal (foot) to the wall direction (top): on a curved hull the two
        # differ, and a fillet that rises along the normal alone twists round the footprint
        out.append((f * (1 - math.sin(a)), f * (1 - math.cos(a)), k / (n + 1)))
    out.append((0.0, f, "up"))
    return out


# ----------------------------------------------------------------------------------------------------------------
# density steps (3-to-1 and 2-to-1) as a band of three cell rows between a fine and a coarse row
# ----------------------------------------------------------------------------------------------------------------
TILES = {"S": (1, 1), "T3": (3, 1), "T2": (4, 2)}   # tile -> (fine edges, coarse edges)


def plan_for(n_fine, n_coarse, kind):
    """Tile plan for a closed row: kind 'T3' (3-to-1) or 'T2' (2-to-1, done as 4-to-2), each tile followed by one
    spacer column 'S'. Tiles sharing a coarse corner would make it a valence-6 pole; the spacer keeps every corner at
    valence 5 (see RESEARCH.md)."""
    wf, wc = TILES[kind]
    k = n_fine // (wf + 1)
    if k * (wf + 1) != n_fine or k * (wc + 1) != n_coarse:
        raise ValueError(f"{kind}: {n_fine} fine / {n_coarse} coarse do not fit tiles of {wf + 1}:{wc + 1}")
    return [kind, "S"] * k


def density_band(qm, fine_row, coarse_row, plan, tag="step", closed=True):
    """Join a fine row to a coarse row (vertex id lists in the same direction, fine row at lower v, both starting at
    the same u) with three cell rows: a plain fine row, the reduction row, a plain coarse row. plan: tile names in
    order ('T3', 'T2', 'S'). Returns the pole vertices it made: valence 3 inside the tiles, 5 at tile corners."""
    nf, nc = len(fine_row), len(coarse_row)
    if sum(TILES[t][0] for t in plan) != (nf if closed else nf - 1) or \
            sum(TILES[t][1] for t in plan) != (nc if closed else nc - 1):
        raise ValueError("plan does not match the row lengths")
    uvf = np.array([qm.uv[i] for i in fine_row]); uvc = np.array([qm.uv[i] for i in coarse_row])

    def along(uvs, x, n):
        """point at fractional index x along a (closed) row"""
        k = int(math.floor(x)) % n if closed else min(int(math.floor(x)), n - 2)
        f = x - math.floor(x) if closed else x - k
        a, b = uvs[k], uvs[(k + 1) % n]
        du = ((b[0] - a[0]) + 0.5) % 1.0 - 0.5
        return np.array([(a[0] + f * du) % 1.0, a[1] + f * (b[1] - a[1])])

    def at(xf, xc, y):
        """y = 0 fine row, 1 coarse row; xf/xc fractional indices on both"""
        p, q = along(uvf, xf, nf), along(uvc, xc, nc)
        du = ((q[0] - p[0]) + 0.5) % 1.0 - 0.5
        return (p[0] + y * du) % 1.0, p[1] + y * (q[1] - p[1])

    r1 = [qm.add(*at(k, k * nc / nf, 1 / 3)) for k in range(nf)]
    r2 = [qm.add(*at(k * nf / nc, k, 2 / 3)) for k in range(nc)]
    # plain rows
    for k in range(nf if closed else nf - 1):
        qm.face((fine_row[k], fine_row[(k + 1) % nf], r1[(k + 1) % nf], r1[k]), tag)
    for k in range(nc if closed else nc - 1):
        qm.face((r2[k], r2[(k + 1) % nc], coarse_row[(k + 1) % nc], coarse_row[k]), tag)
    poles = []
    xf = xc = 0
    for t in plan:
        wf, wc = TILES[t]
        A = [r1[(xf + k) % nf] for k in range(wf + 1)]
        B = [r2[(xc + k) % nc] for k in range(wc + 1)]

        def inner(fx, y):  # fx in fine units inside the tile
            return qm.add(*at(xf + fx, xc + fx * wc / wf, 1 / 3 + y / 3))

        if t == "S":
            qm.face((A[0], A[1], B[1], B[0]), tag)
        elif t == "T3":
            m1, m2 = inner(1.0, 0.45), inner(2.0, 0.45)
            qm.face((A[0], A[1], m1, B[0]), tag)
            qm.face((A[1], A[2], m2, m1), tag)
            qm.face((A[2], A[3], B[1], m2), tag)
            qm.face((m1, m2, B[1], B[0]), tag)
            poles += [m1, m2, B[0], B[1]]
        elif t == "T2":
            m = inner(2.0, 0.5)
            qm.face((A[0], A[1], m, B[0]), tag)
            qm.face((A[1], A[2], A[3], m), tag)
            qm.face((A[3], A[4], B[2], m), tag)
            qm.face((m, B[2], B[1], B[0]), tag)
            # the two valence-3 vertices would sit on a straight line: pull them off it (they are interior)
            for vid, y in ((A[2], -0.18), (B[1], 0.18)):
                base = qm.uv[vid]
                p = at(xf + 2.0, xc + 1.0, 1 / 3 + y / 3) if vid == A[2] else at(xf + 2.0, xc + 1.0, 2 / 3 + y / 3)
                qm.uv[vid] = [p[0], p[1]]
            poles += [A[2], B[1], B[0], B[2]]
        xf += wf; xc += wc
    return poles


# ----------------------------------------------------------------------------------------------------------------
# end cap: circle-in-grid dome on the last section ring
# ----------------------------------------------------------------------------------------------------------------
def grid_cap(qm, hull, ring, end, length, rings=((0.87, 0.45),), sq_scale=0.74, tag="cap"):
    """Close an open end ring (4m vertices) with a dome: rings (radius share, squareness) that shrink towards the tip
    and turn the ring's round shape into a square, a last square ring at sq_scale of the radius, then an m x m grid
    (circle-in-grid). The defaults keep the grid cells about as wide as the ring's own spacing. Four valence-3 poles end up near the tip,
    where the dome is smooth and nearly flat, instead of one 4m-valent pole.
    The dome's profile is a Hermite curve that leaves the ring with the hull's own slope (no kink in the highlights)
    and meets the axis flat. end: 0 for the v = 0 end, 1 for the v = 1 end."""
    rings_spec = rings
    n = len(ring)
    if n % 4:
        raise ValueError("cap ring needs 4m vertices")
    m = n // 4
    P = qm.points3d(hull)[ring]
    C = P.mean(0)
    cu = np.linspace(0, 1, 16, endpoint=False)
    vend = float(end); vin = abs(vend - 0.01)
    c_end = hull.point(cu, np.full(16, vend)); c_in = hull.point(cu, np.full(16, vin))
    A = c_end.mean(0) - c_in.mean(0); dist = np.linalg.norm(A); A /= dist
    R = float(np.linalg.norm(P - C, axis=1).mean())
    r_in = float(np.linalg.norm(c_in - c_in.mean(0), axis=1).mean())
    k = (R - r_in) / dist                                  # d radius / d axial, outwards
    e1 = P[0] - C; e1 -= A * np.dot(e1, A); e1 /= np.linalg.norm(e1)
    e2 = np.cross(A, e1)
    xy = np.stack([(P - C) @ e1, (P - C) @ e2], 1) / R    # unit-ish ring
    corners = [0, m, 2 * m, 3 * m]
    sq = np.zeros_like(xy)
    for c in range(4):
        a_, b_ = xy[corners[c]], xy[corners[(c + 1) % 4]]
        for s_ in range(m):
            sq[corners[c] + s_] = a_ + (b_ - a_) * s_ / m
    # profile (rho, z) in units of R: continue the hull's meridian. An axis-aligned conic
    # A rho^2 + B z^2 + C z = 1 through this ring and two rows before it keeps slope and (nearly) curvature, so the
    # highlights run on into the cap. Falls back to a Hermite curve to the given length if the fit is not a dome.
    samples = []
    for dv in (0.0, 0.025, 0.05):
        vv = vend - dv if end else vend + dv
        pts = hull.point(cu, np.full(16, vv))
        samples.append((float(np.linalg.norm(pts - pts.mean(0), axis=1).mean()) / R,
                        float(np.dot(pts.mean(0) - C, A)) / R))
    M3 = np.array([[r_ * r_, z_ * z_, z_] for r_, z_ in samples])
    t = np.linspace(0, 1, 400)
    rho_t = z_t = None
    try:
        Aq, Bq, Cq = np.linalg.solve(M3, np.ones(3))
        if Bq > 0 and Aq > 0:
            rr = np.linspace(1.0, 0.0, 400)
            disc = Cq * Cq - 4 * Bq * (Aq * rr * rr - 1)
            if np.all(disc >= 0):
                z1 = (-Cq + np.sqrt(disc)) / (2 * Bq)
                if abs(z1[0]) < 0.02 and np.all(np.diff(z1) > 0):
                    rho_t, z_t = rr, z1
    except np.linalg.LinAlgError:
        pass
    if rho_t is None:
        L = length / R
        h00, h10, h01, h11 = 2*t**3 - 3*t**2 + 1, t**3 - 2*t**2 + t, -2*t**3 + 3*t**2, t**3 - t**2
        T0 = np.array([k, 1.0]); T0 = T0 / np.linalg.norm(T0) * 1.6 * L
        T1 = np.array([-1.0, 0.0]) * 1.6
        rho_t = h00 * 1 + h10 * T0[0] + h11 * T1[0]
        z_t = h10 * T0[1] + h01 * L + h11 * T1[1]
    order = np.argsort(rho_t)

    def lift(p2):
        rho = np.linalg.norm(p2, axis=1)
        z = np.interp(rho, rho_t[order], z_t[order])
        return C + R * (p2[:, :1] * e1 + p2[:, 1:] * e2 + z[:, None] * A)

    def new3(p):
        vid = qm.add(0.0, vend, 0.0); qm.extra3d[vid] = p
        return vid

    rings = [ring]
    for rho, w in list(rings_spec) + [(None, 1.0)]:
        if rho is None:
            pts = sq * sq_scale
        else:
            pts = (1 - w) * rho * xy + w * sq * sq_scale
        rings.append([new3(p) for p in lift(pts)])
    last = rings[-1]
    for a_, b_ in zip(rings[:-1], rings[1:]):
        for kk in range(n):
            qm.face((a_[kk], a_[(kk + 1) % n], b_[(kk + 1) % n], b_[kk]), tag)
    lastxy = {v: np.array([np.dot(qm.extra3d[v] - C, e1), np.dot(qm.extra3d[v] - C, e2)]) / R for v in last}
    bottom = [last[i] for i in range(0, m + 1)]
    right = [last[i] for i in range(m, 2 * m + 1)]
    top = [last[3 * m - i] for i in range(0, m + 1)]
    left = [last[(4 * m - j) % n] for j in range(0, m + 1)]
    ids = [[None] * (m + 1) for _ in range(m + 1)]
    for i in range(m + 1):
        ids[0][i] = bottom[i]; ids[m][i] = top[i]
    for j in range(m + 1):
        ids[j][0] = left[j]; ids[j][m] = right[j]
    pos = lastxy
    P00, P10, P11, P01 = pos[bottom[0]], pos[bottom[m]], pos[top[m]], pos[top[0]]
    for j in range(1, m):
        for i in range(1, m):
            s_, tt = i / m, j / m
            p = ((1 - tt) * pos[bottom[i]] + tt * pos[top[i]] + (1 - s_) * pos[left[j]] + s_ * pos[right[j]]
                 - ((1 - s_) * (1 - tt) * P00 + s_ * (1 - tt) * P10 + s_ * tt * P11 + (1 - s_) * tt * P01))
            ids[j][i] = new3(lift(p[None])[0])
    for j in range(m):
        for i in range(m):
            qm.face((ids[j][i], ids[j][i + 1], ids[j + 1][i + 1], ids[j + 1][i]), tag)
    # relax every cap vertex but the end ring in the cap plane (Laplacian), then lift it back onto the dome: the
    # radial lines would otherwise kink where the round ring turns square, and the kinks ripple the highlights
    cap_v = {v for r_ in rings[1:] for v in r_} | {ids[j][i] for j in range(1, m) for i in range(1, m)}
    nbr = {v: set() for v in cap_v}
    for f in qm.faces[-(n * (len(rings) - 1) + m * m):]:
        for a_ in range(4):
            if f[a_] in nbr:
                nbr[f[a_]].update((f[(a_ + 1) % 4], f[(a_ + 3) % 4]))
    pos2 = {v: np.array([np.dot(qm.extra3d[v] - C, e1), np.dot(qm.extra3d[v] - C, e2)]) / R for v in cap_v}
    pos2.update({v: xy[k_] for k_, v in enumerate(ring)})
    for _ in range(30):
        new = {v: np.mean([pos2[u_] for u_ in nbr[v]], axis=0) for v in cap_v}
        pos2.update(new)
    for v in cap_v:
        qm.extra3d[v] = lift(pos2[v][None])[0]
    return [ids[0][0], ids[0][m], ids[m][m], ids[m][0]]


def loft_hull(hull, nu, nv, caps=(0.0, 0.0), v_rows=None, tag="hull", u_cols=None, hard_cols=(), hard_rows=()):
    """Lofted hull from section curves with matched vertex counts: nu vertices on every section ring (4m when the
    ends get grid caps), nv rows from end to end. caps per end (v = 0, v = 1): 0 = open, a number = dome cap of that
    length (grid_cap), "flat" = flat end with a held edge (flat_cap; needs a hull with four corners).
    u_cols / hard_cols: explicit columns and the indices of the held ones (corner_columns); hard_rows: indices of
    held rows (held_rows). Held vertices are left alone by fit_limit.
    Returns the QMesh; qm.grid[j][i] are the hull vertices."""
    rows = v_rows if v_rows is not None else list(np.linspace(0, 1, nv + 1))
    qm = grid(nu, rows, tag=tag, u_cols=u_cols)
    qm.corner_cols = [i for i in hard_cols if getattr(hull, "corner_u", None) and
                      min(abs(u_cols[i] - cu) for cu in hull.corner_u) < 1e-9] if u_cols is not None else []
    for i in hard_cols:
        qm.nofit.update(row[i] for row in qm.grid)
    for j in hard_rows:
        qm.nofit.update(qm.grid[j])
    qm.cap_poles = []
    for end, cap in enumerate(caps):
        if not cap:
            continue
        ring = qm.grid[0] if end == 0 else qm.grid[-1]
        if cap == "flat":
            qm.cap_poles += flat_cap(qm, hull, ring, qm.corner_cols)
        else:
            qm.cap_poles += grid_cap(qm, hull, ring, end, cap)
    return qm


# ----------------------------------------------------------------------------------------------------------------
# hard corners: columns along corners, held rows, flat end caps
# ----------------------------------------------------------------------------------------------------------------
def corner_columns(hull, cell, support):
    """Cage columns for a hull with corners (Hull(..., corner_angle=...)): one column exactly on every corner, a
    support column `support` metres to each side of it, even columns about `cell` metres apart between.
    Returns (u_cols, hard_cols): hard_cols are the indices of corner and support columns."""
    if not hull.corner_u:
        raise ValueError("hull has no corners - build it with corner_angle=... or corners=...")
    us, hard = [], []
    K = len(hull.corner_u)
    for k in range(K):
        u0 = hull.corner_u[k]; u1 = hull.corner_u[k + 1] if k + 1 < K else 1.0
        L = hull.span_len[k]
        ds = (u1 - u0) * support / L
        n = max(1, int(round((L - 2 * support) / cell)))
        hard += [len(us), len(us) + 1]
        us += [u0, u0 + ds]
        us += list(np.linspace(u0 + ds, u1 - ds, n + 1)[1:-1])
        hard.append(len(us))
        us.append(u1 - ds)
    return us, hard


def held_rows(v_rows, held, support, sv_metric):
    """Insert rows `support` metres to both sides of each v in `held` (a hard edge across the body: an end that gets
    a flat cap, a kink in the length profile). Returns (rows, hard_rows): the held rows and their support rows."""
    dv = support / sv_metric
    extra = []
    for v in held:
        extra += [v] + [w for w in (v - dv, v + dv) if 0.0 <= w <= 1.0]
    rows = sorted(set([round(float(v), 9) for v in v_rows] + [round(float(v), 9) for v in extra]))
    # drop plain rows that crowd a held row (closer than 1.5 support distances)
    keep = []
    for v in rows:
        if any(abs(v - w) < 1e-9 for w in extra) or all(abs(v - w) > 1.5 * dv for w in extra):
            keep.append(v)
    hard = [j for j, v in enumerate(keep) if any(abs(v - w) < 1e-9 for w in extra)]
    return keep, hard


def _new3(qm, p, uv=(0.0, 0.0)):
    vid = qm.add(uv[0], uv[1], 0.0)
    qm.extra3d[vid] = np.asarray(p, float)
    return vid


def _coons3d(qm, loop, P, nx, ny, tag, uv=(0.0, 0.0)):
    """Fill a closed loop of 2(nx+ny) vertices (corners at 0, nx, nx+ny, 2nx+ny; P maps vid -> 3D point) with an
    nx x ny grid of explicit 3D points. Returns the grid ids [j][i]."""
    bottom = [loop[i] for i in range(0, nx + 1)]
    right = [loop[i] for i in range(nx, nx + ny + 1)]
    top = [loop[(2 * nx + ny - i)] for i in range(0, nx + 1)]
    left = [loop[(2 * nx + 2 * ny - j) % len(loop)] for j in range(0, ny + 1)]
    ids = [[None] * (nx + 1) for _ in range(ny + 1)]
    for i in range(nx + 1):
        ids[0][i] = bottom[i]; ids[ny][i] = top[i]
    for j in range(ny + 1):
        ids[j][0] = left[j]; ids[j][nx] = right[j]
    P00, P10, P11, P01 = P[bottom[0]], P[bottom[nx]], P[top[nx]], P[top[0]]
    for j in range(1, ny):
        for i in range(1, nx):
            s_, t_ = i / nx, j / ny
            p = ((1 - t_) * P[bottom[i]] + t_ * P[top[i]] + (1 - s_) * P[left[j]] + s_ * P[right[j]]
                 - ((1 - s_) * (1 - t_) * P00 + s_ * (1 - t_) * P10 + s_ * t_ * P11 + (1 - s_) * t_ * P01))
            ids[j][i] = _new3(qm, p, uv)
    for j in range(ny):
        for i in range(nx):
            qm.face((ids[j][i], ids[j][i + 1], ids[j + 1][i + 1], ids[j + 1][i]), tag)
    return ids


def flat_cap(qm, hull, ring, corner_cols, tag="cap"):
    """Flat end on a hull with four corners: a Coons grid on the end ring. The side faces' support columns run on
    across the end face as its support lines, so the end edge is held from both sides (give the hull a held row next
    to the end: held_rows). The four corners of the box are its valence-3 vertices - three hard edges meet there,
    as on every subdivided box."""
    if len(corner_cols) != 4:
        raise ValueError("flat_cap needs a hull with exactly four corners")
    c = sorted(corner_cols)
    n = len(ring)
    loop = ring[c[0]:] + ring[:c[0]]
    pos = [(ci - c[0]) % n for ci in c]
    spans = [pos[1] - pos[0], pos[2] - pos[1], pos[3] - pos[2], n - pos[3]]
    if spans[0] != spans[2] or spans[1] != spans[3]:
        raise ValueError(f"flat_cap: opposite sides need the same column count, got {spans}")
    P3 = qm.points3d(hull)
    P = {v: P3[v] for v in loop}
    uv = qm.uv[loop[0]]
    ids = _coons3d(qm, loop, P, spans[0], spans[1], tag, uv)
    qm.nofit.update(v for row in ids for v in row)
    return [loop[p_] for p_ in pos]


# ----------------------------------------------------------------------------------------------------------------
# pipe / fin root meeting a curved body
# ----------------------------------------------------------------------------------------------------------------
def project(hull, p, uv0, iters=12):
    """(u, v) of the point of the hull nearest to p (Gauss-Newton from uv0)."""
    u, v = float(uv0[0]), float(uv0[1])
    for _ in range(iters):
        q = hull.point(u, v)
        su, sv = hull.derivs(u, v)
        J = np.stack([su[0], sv[0]], 1)
        d, *_ = np.linalg.lstsq(J, np.asarray(p, float) - q, rcond=None)
        u, v = u + d[0], float(np.clip(v + d[1], 0.0, 1.0))
        if abs(d[0]) + abs(d[1]) < 1e-9:
            break
    return u % 1.0, v


def pipe(qm, hull, block, direction, radius, length, fillet=0.04, support=0.01, n_fillet=3, n_wall=None,
         end="cap", n_morph=1, relax=20, tag="pipe"):
    """A round pipe (exhaust, periscope, mast, strut) leaving a curved body at any angle, with a fillet at its root.

    block     : cells of qm.grid the root sits in; the ring count 2(nx+ny) is the pipe's segment count
    direction : the pipe axis (3-vector); it starts at the block centre on the surface
    length    : along the axis from the surface point; end 'cap' (held edge + circle-in-grid) or 'open'
    The footprint is the true intersection of the pipe with the surface (an oval when the pipe leans). The fillet
    rings are quadratic Bezier curves from a foot on the surface, over the intersection point, to the pipe wall:
    tangent to the surface at the foot and to the pipe at the top. Morph rings (relaxed) turn the square block into
    the oval foot. Poles: 5 at the block corners on the calm surface, 3 on the flat end cap."""
    i0, i1, j0, j1 = block
    loop, corners, nx, ny = block_loop(qm, i0, i1, j0, j1)
    remove_block(qm, i0, i1, j0, j1)
    n = len(loop)
    uvb = np.array([qm.uv[i] for i in loop])
    cu = circ_mean(uvb[:, 0]); cv = float(np.mean(uvb[:, 1]))
    du = ((uvb[:, 0] - cu + 0.5) % 1.0) - 0.5
    su, sv = hull.metric(cu, cv)
    R = np.stack([du * su, (uvb[:, 1] - cv) * sv], 1)
    P0 = hull.point(cu, cv)
    Su, Sv = hull.derivs(cu, cv)
    Tu, Tv = Su[0] / np.linalg.norm(Su[0]), Sv[0] / np.linalg.norm(Sv[0])
    D = np.asarray(direction, float); D /= np.linalg.norm(D)
    if np.dot(D, hull.normal(cu, cv)) < 0.2:
        raise ValueError("pipe: direction must leave the surface (more than ~80 degrees from it)")
    # angle of every boundary vertex: per side evenly from -45 to +45 degrees round the block (circle-in-grid)
    phis = []
    for side, cnt in enumerate((nx, ny, nx, ny)):
        base = -135 + 90 * side
        phis += [math.radians(base + 90 * k / cnt) for k in range(cnt)]
    W = []
    for ph in phis:
        w = math.cos(ph) * Tu + math.sin(ph) * Tv
        w = w - np.dot(w, D) * D
        W.append(w / np.linalg.norm(w))
    W = np.array(W)

    def gap(p, uv0):
        uv = project(hull, p, uv0)
        return float(np.dot(p - hull.point(*uv), hull.normal(*uv))), uv

    X, Xuv, tX = [], [], []
    for w in W:
        line = lambda t, w_=w: P0 + t * D + radius * w_
        ts = np.linspace(-3 * radius, 3 * radius, 49)
        uv0 = (cu, cv); prev = None
        found = None
        for t in ts:
            g, uv0 = gap(line(t), uv0)
            if prev is not None and prev[0] <= 0 < g:
                lo, hi = prev[1], t
                for _ in range(40):
                    mid = 0.5 * (lo + hi)
                    gm, uv0 = gap(line(mid), uv0)
                    lo, hi = (mid, hi) if gm <= 0 else (lo, mid)
                found = 0.5 * (lo + hi)
                break
            prev = (g, t)
        if found is None:
            raise ValueError("pipe: no intersection with the surface found - check direction and radius")
        X.append(line(found)); Xuv.append(project(hull, line(found), uv0)); tX.append(found)
    X = np.array(X)
    # fillet foot on the surface, `fillet` away from the intersection, outwards
    A_uv = []
    for x, xuv, w in zip(X, Xuv, W):
        nrm = hull.normal(*xuv)
        o = w - np.dot(w, nrm) * nrm; o /= np.linalg.norm(o)
        A_uv.append(project(hull, x + fillet * o, xuv))
    A_uv = np.array(A_uv)
    Axy = np.stack([(((A_uv[:, 0] - cu + 0.5) % 1.0) - 0.5) * su, (A_uv[:, 1] - cv) * sv], 1)
    if np.any(np.abs(Axy[:, 0]) > np.abs(R[:, 0]).max() * 0.92) or np.any(np.abs(Axy[:, 1]) > np.abs(R[:, 1]).max() * 0.92):
        raise ValueError("pipe: the fillet foot does not fit the block - use a bigger block")
    # morph rings in the block's metric plane, relaxed, then the foot ring (all on the surface)
    layers = [R] + [(1 - k / (n_morph + 1)) * R + k / (n_morph + 1) * Axy for k in range(1, n_morph + 1)] + [Axy]
    for _ in range(relax):
        for k in range(1, n_morph + 1):
            L_ = layers[k]
            layers[k] = 0.25 * (np.roll(L_, 1, 0) + np.roll(L_, -1, 0) + layers[k - 1] + layers[k + 1])
    rings = [loop]
    for k in range(1, n_morph + 2):
        xy = layers[k]
        rings.append([qm.add(cu + xy[i, 0] / su, cv + xy[i, 1] / sv) for i in range(n)])
    A3 = qm.points3d(hull)[rings[-1]]
    # fillet rings (Bezier foot -> intersection -> pipe wall), then the pipe wall
    B = np.array([P0 + (t + fillet) * D + radius * w for t, w in zip(tX, W)])
    for k in range(1, n_fillet + 1):
        s_ = k / (n_fillet + 1)
        pts = (1 - s_) ** 2 * A3 + 2 * s_ * (1 - s_) * X + s_ ** 2 * B
        rings.append([_new3(qm, p, (cu, cv)) for p in pts])
    rings.append([_new3(qm, p, (cu, cv)) for p in B])
    t_top = np.array(tX) + fillet
    end_t = length - (support if end == "cap" else 0.0)
    cell = np.linalg.norm(R[1] - R[0])
    nw = n_wall if n_wall is not None else max(1, int(round((end_t - t_top.mean()) / max(cell, 1e-6))))
    for k in range(1, nw + 1):
        tt = t_top + (end_t - t_top) * k / nw
        rings.append([_new3(qm, P0 + t * D + radius * w, (cu, cv)) for t, w in zip(tt, W)])
    held = []
    if end == "cap":
        E = P0 + length * D
        rings.append([_new3(qm, E + radius * w, (cu, cv)) for w in W]); held.append(rings[-1])
        held.append(rings[-2])
        rings.append([_new3(qm, E + (radius - support) * w, (cu, cv)) for w in W]); held.append(rings[-1])
        # turn the round end into a square, then a grid (circle in grid)
        sq = np.zeros((n, 3))
        cidx = [0, nx, nx + ny, 2 * nx + ny]
        for c in range(4):
            a_, b_ = W[cidx[c]], W[cidx[(c + 1) % 4]]
            cnt = (nx, ny, nx, ny)[c]
            for k in range(cnt):
                sq[cidx[c] + k] = a_ + (b_ - a_) * k / cnt
        r_in = radius - support
        for f_ in (0.45, 0.85):
            pts = E + r_in * ((1 - f_) * W * 0.8 + f_ * sq * 0.62)
            rings.append([_new3(qm, p, (cu, cv)) for p in pts])
    for a_, b_ in zip(rings[:-1], rings[1:]):
        for k in range(n):
            qm.face((a_[k], a_[(k + 1) % n], b_[(k + 1) % n], b_[k]), tag)
    poles = [loop[c] for c in corners]
    if end == "cap":
        P = {v: qm.extra3d[v] for v in rings[-1]}
        ids = _coons3d(qm, rings[-1], P, nx, ny, tag, (cu, cv))
        held.append([v for row in ids for v in row])
        poles += [ids[0][0], ids[0][nx], ids[ny][nx], ids[ny][0]]
    for r_ in held:
        qm.nofit.update(r_)
    return {"poles": poles, "footprint": X}


def rows_index(qm, v):
    """Index of the grid row whose mean v is nearest to v."""
    return int(np.argmin([abs(np.mean([qm.uv[i][1] for i in row]) - v) for row in qm.grid]))
