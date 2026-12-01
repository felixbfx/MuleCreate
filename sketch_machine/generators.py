"""Generators (symmetry, array): instances of the objects below them - display and export only, until converted.

A generator is a core object of the kind "null" (settings["kind"]: "symmetry" / "array"; "instance": instances.py). Only
the children and the generator's settings are stored. What it produces is a list of copies;
each copy is a sequence of operations on the world geometry of a child:
  ("clip", n, o)  cut off everything on the side n·(x-o) < 0 (symmetry: the mirror side)
  ("xform", M)    apply 4x4 matrix (mirroring, array copy)
Nested (symmetry in array, array in array ...) the sequences are chained: first those of the inner
generator, then those of the outer - so each generator acts on the finished result of the generators below it.

A sequence without "xform" is the original itself (for symmetry: cut at the plane); it keeps its id.
Every other copy gets its own fixed display id (vid) - for the coverage map: lines belong to the copy
of their surface that has the same sequence.

Everything here reads the core (core.model.Scene): a null's place is its transform, its settings settings["params"]
(core/read/hierarchy.py: null_kind, null_parameter).
"""
import itertools

import numpy as np

NULL_KINDS = ("null", "symmetry", "array", "instance")
GENERATOR_KINDS = ("symmetry", "array")  # produce copies of what lies below them
# "instance": shows another object or a group once more, with its own transform (instances.py)
SYMMETRY_PLANES = {"zy": 0, "xz": 1, "xy": 2}  # mirror plane (local) -> axis along which to mirror

CLIP_EPS = 1e-7  # this close to the mirror plane a point counts as on it (stays)
_vid_counter = itertools.count(8_000_000)  # display ids of the copies: separate from the object ids, exact as float32
_VIDS = {}


def default_params(kind):
    """Settings of a new generator (symmetry: mirror plane and kept side; array: see arrays.py)."""
    if kind == "symmetry":
        return {"plane": "zy", "side": 1}
    if kind == "instance":
        return {"source": None, "scale": 1.0}
    if kind == "array":
        return {"mode": "radial", "count": 6, "angle": 360.0, "offset": [1.0, 0.0, 0.0], "path": None, "up": None,
                "spin": 0.0, "rand_rot": 0.0, "rot_axes": [True, True, True], "rand_off": 0.0,
                "off_axes": [True, True, True], "seed": 1}
    return {}


def _read():
    from .core import read  # (core/read.py reads the constants above)
    return read


def mirror_plane(null):
    """(Normal, point) of the mirror plane of a symmetry in world coordinates; the normal points to the kept side."""
    prm = _read().null_parameter(null)
    n = np.array(null.transform.axes[:, SYMMETRY_PLANES.get(prm.get("plane", "zy"), 0)], float)
    n = n / max(float(np.linalg.norm(n)), 1e-12)
    return n * (1.0 if prm.get("side", 1) >= 0 else -1.0), np.array(null.transform.t, float)


def reflection(n, o):
    """4x4 reflection at the plane through o with normal n."""
    m = np.eye(4)
    m[:3, :3] -= 2.0 * np.outer(n, n)
    m[:3, 3] = 2.0 * (o @ n) * n
    return m


# --- Copies of a generator ---
def is_on(null):
    """Generator switched on (outliner switch)? Off: it cuts and multiplies nothing, its content stays as it
    is – like a plain null."""
    return bool(_read().null_parameter(null).get("on", True))


def generator_copies(core, null):
    """[(key, operations)] of a generator – the first copy is always the original (without xform)."""
    kind = _read().null_kind(null)
    if not is_on(null):
        return [((null.id, 0), ())]
    if kind == "symmetry":
        n, o = mirror_plane(null)
        clip = ("clip", n, o)
        return [((null.id, 0), (clip,)), ((null.id, 1), (clip, ("xform", reflection(n, o))))]
    if kind == "array":
        from . import arrays
        mats = arrays.matrices(core, null)
        return [((null.id, 0), ())] + [((null.id, k), (("xform", m),)) for k, m in enumerate(mats[1:], start=1)]
    return [((null.id, 0), ())]


def copies_by_object(core):
    """{id: [(key, operations)]} for all objects under at least one generator or shown again by an instance: line
    objects and meshes – and the surfaces of a line object (they go with it: the same sequences under their own id).
    If an object is missing, it is drawn as it is. Hidden generators produce nothing – they are hidden together
    with everything below."""
    read = _read()
    gens = {}
    out = {}

    def chained(chain):
        seqs = [((), ())]
        for null in chain:  # the inner generator first
            if null.id not in gens:
                gens[null.id] = generator_copies(core, null)
            seqs = [(key + (gk,), ops + gops) for key, ops in seqs for gk, gops in gens[null.id]]
        return seqs

    nulls = [o for o in core.objects.values() if o.kind == "null"]
    if not any(read.null_kind(n) != "null" for n in nulls):
        return out
    for obj in core.objects.values():
        if obj.kind not in ("lines", "mesh"):
            continue
        chain = [n for n in read.ancestors(core, obj.id) if read.null_kind(n) in GENERATOR_KINDS]
        if not chain:
            continue
        out[obj.id] = chained(chain)
    if any(read.null_kind(n) == "instance" for n in nulls):
        # Instances (instances.py): the source once more, with the transform of the instance - as a further copy beside what
        # the generators supply. The original (without a generator: the empty sequence) stays the first.
        from . import instances

        def between(node, until):
            chain = []
            for n in read.ancestors(core, node.id):
                if read.null_kind(n) in GENERATOR_KINDS:
                    chain.append(n)
                if until is not None and n is until:
                    break
            return chained(chain)

        for oid, extra in instances.copies(core, between).items():
            out.setdefault(oid, [((), ())]).extend(extra)
    for oid in list(out):
        o = core.objects[oid]
        if o.kind == "lines":
            for fl in o.surfaces:
                out[fl.id] = out[oid]
    return out


def in_object_space(ops, frame):
    """The same operations for geometry given RELATIVE to an object with the 4x4 frame (local -> world): what they do
    in the world, expressed in the object's own coordinates (clip plane and matrices taken into the object). The
    result of applying them stands relative to the object again - its transform puts it into the world like the original.
    If generator and object move together, these operations stay the same: nothing has to be cut or copied anew."""
    frame = np.asarray(frame, float)
    inv = np.linalg.inv(frame)
    a = frame[:3, :3]
    out = []
    for op in ops:
        if op[0] == "clip":
            n = a.T @ np.asarray(op[1], float)
            out.append(("clip", n / max(float(np.linalg.norm(n)), 1e-300), inv[:3, :3] @ np.asarray(op[2], float) + inv[:3, 3]))
        else:
            out.append(("xform", inv @ np.asarray(op[1], float) @ frame))
    return tuple(out)


def is_original(ops):
    return not any(op[0] == "xform" for op in ops)


def vid(oid, key):
    """Fixed display id of the copy key of the object oid (the original keeps its id)."""
    k = (oid, key)
    if k not in _VIDS:
        _VIDS[k] = next(_vid_counter)
    return _VIDS[k]


def vid_owner(v):
    """id of the object whose copy has the display id v (None: no known copy)."""
    return next((oid for (oid, _), x in _VIDS.items() if x == v), None)


def ops_key(ops):
    """Hashable fingerprint of an operation sequence (for caches)."""
    parts = []
    for op in ops:
        parts.append(op[0])
        for a in op[1:]:
            parts.append(np.round(np.asarray(a, float), 9).tobytes())
    return tuple(parts)


def matrix_of(ops):
    """Total matrix of the xform steps (cuts do not change position)."""
    m = np.eye(4)
    for op in ops:
        if op[0] == "xform":
            m = op[1] @ m
    return m


def flips(ops):
    """Does the sequence reverse the orientation (odd number of mirrorings)?"""
    return float(np.linalg.det(matrix_of(ops)[:3, :3])) < 0


# --- Geometry: polylines ---
def clip_polyline(points, n, o, extra=()):
    """Cut a polyline at the plane, n·(x-o) >= 0 is kept. extra: further arrays per point (widths,
    normals) that are interpolated too. Returns [(points, extras)] of the kept pieces (at least 2 points)."""
    pts = np.asarray(points, float)
    if len(pts) < 2:
        return []
    d = (pts - o) @ n
    if np.all(d >= -CLIP_EPS):
        return [(pts, tuple(extra))]
    if np.all(d <= CLIP_EPS):
        return []
    pieces, cur = [], None

    def at(i, j, t):
        return pts[i] + (pts[j] - pts[i]) * t, tuple(np.asarray(e)[i] + (np.asarray(e)[j] - np.asarray(e)[i]) * t
                                                     for e in extra)

    def start():
        return [[], [[] for _ in extra]]

    def push(piece, p, ex):
        piece[0].append(p)
        for lst, v in zip(piece[1], ex):
            lst.append(v)

    inside = d >= -CLIP_EPS
    for i in range(len(pts)):
        if inside[i]:
            if cur is None:
                cur = start()
                if i > 0:  # coming in from outside: intersection point first
                    t = d[i - 1] / (d[i - 1] - d[i])
                    push(cur, *at(i - 1, i, t))
            push(cur, pts[i], tuple(np.asarray(e)[i] for e in extra))
        elif cur is not None:  # going out: intersection point, piece finished
            t = d[i - 1] / (d[i - 1] - d[i])
            push(cur, *at(i - 1, i, t))
            pieces.append(cur)
            cur = None
    if cur is not None:
        pieces.append(cur)
    out = []
    for p, ex in pieces:
        p = np.array(p)
        if len(p) < 2:
            continue
        keep = np.r_[True, np.linalg.norm(np.diff(p, axis=0), axis=1) > 1e-12]  # cut exactly on a point
        p = p[keep]
        if len(p) >= 2:
            out.append((p, tuple(np.array(e)[keep] for e in ex)))
    return out


def transform_points(points, m):
    return np.asarray(points, float) @ m[:3, :3].T + m[:3, 3]


def transform_normals(normals, m):
    """Normals (N, 3) with the linear part of m: with the inverse transpose, length as before (like
        Transform.direction). For rotation and mirroring this is the same as the matrix itself; in the coordinates of a
        stretched object (in_object_space: inv × M × transform) it is not - there the normal would otherwise stand askew to the surface
        (audit G2, K5)."""
    n = np.asarray(normals, float)
    out = n @ np.linalg.inv(m[:3, :3])
    return out * (np.linalg.norm(n, axis=-1, keepdims=True) / np.maximum(np.linalg.norm(out, axis=-1, keepdims=True), 1e-300))


def apply_polyline(points, ops, extra=(), normal_slots=()):
    """Operations on a polyline: [(points, extras)]. normal_slots: indices of the extras that are directions
    (normals – rotate/mirror along, without offset; transform_normals)."""
    pieces = [(np.asarray(points, float), tuple(extra))]
    for op in ops:
        if op[0] == "clip":
            pieces = [q for p, ex in pieces for q in clip_polyline(p, op[1], op[2], ex)]
        else:
            m = op[1]
            pieces = [(transform_points(p, m), tuple(transform_normals(e, m) if k in normal_slots else e
                                                     for k, e in enumerate(ex))) for p, ex in pieces]
    return pieces


# --- Geometry: triangle meshes ---
def clip_mesh(verts, tris, n, o):
    """Cut a triangle mesh at the plane (kept: n·(x-o) >= 0). New points on split edges are shared by
    both triangles – the mesh stays connected, the cut border lies exactly on the plane."""
    verts = np.asarray(verts, float)
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    if not len(tris):
        return verts, tris
    d = (verts - o) @ n
    inside = d >= -CLIP_EPS
    tin = inside[tris]
    full = tris[tin.all(axis=1)]
    mixed = tris[tin.any(axis=1) & ~tin.all(axis=1)]
    if not len(mixed) and len(full) == len(tris):
        return verts, tris
    new_pts, edge_index = [], {}

    def cut(a, b):
        key = (a, b) if a < b else (b, a)
        if key not in edge_index:
            t = d[a] / (d[a] - d[b])
            edge_index[key] = len(verts) + len(new_pts)
            new_pts.append(verts[a] + (verts[b] - verts[a]) * t)
        return edge_index[key]

    extra = []
    for tri in mixed:
        poly = []
        for k in range(3):  # Sutherland-Hodgman at one plane, winding order stays
            a, b = int(tri[k]), int(tri[(k + 1) % 3])
            if inside[a]:
                poly.append(a)
            if inside[a] != inside[b]:
                poly.append(cut(a, b))
        for k in range(1, len(poly) - 1):
            extra.append((poly[0], poly[k], poly[k + 1]))
    all_verts = np.vstack([verts] + ([np.array(new_pts)] if new_pts else []))
    all_tris = np.vstack([full] + ([np.array(extra, np.int64)] if extra else [])) if len(full) or extra \
        else np.zeros((0, 3), np.int64)
    used = np.unique(all_tris)  # keep only used points (smaller, bounds are correct)
    remap = np.full(len(all_verts), -1, np.int64)
    remap[used] = np.arange(len(used))
    return all_verts[used], remap[all_tris]


def apply_mesh(verts, tris, ops):
    """Operations on a triangle mesh; when mirrored the winding order is reversed (normals point correctly)."""
    v, t = np.asarray(verts, float), np.asarray(tris).reshape(-1, 3)
    for op in ops:
        if op[0] == "clip":
            v, t = clip_mesh(v, t, op[1], op[2])
        else:
            v = transform_points(v, op[1])
            if float(np.linalg.det(op[1][:3, :3])) < 0:
                t = t[:, [0, 2, 1]]
    return v, t


class LRU:
    """Cache: same input (identity of the arrays + operations) -> same output objects, so that the
    renderer can reuse its buffers. Holds on to the input (so its id stays unique). When it is full,
    the least recently used entry drops out – never everything at once (otherwise with large scenes every
    frame would be recomputed and uploaded in full)."""

    def __init__(self, size=50000):
        from collections import OrderedDict
        self.size, self.data = size, OrderedDict()

    def get(self, sources, key, make):
        k = tuple(id(s) for s in sources) + (key,)
        hit = self.data.get(k)
        if hit is not None and all(a is b for a, b in zip(hit[0], sources)):
            self.data.move_to_end(k)
            return hit[1]
        value = make()
        self.data[k] = (tuple(sources), value)
        while len(self.data) > self.size:
            self.data.popitem(last=False)
        return value
