"""Geometry import: OBJ (trimesh) and USD (usd-core), triangles + optional colors only.

Everything is converted to Houdini convention: Y up, 1 unit = 1 meter.
"""
import contextlib
import os
import time

import numpy as np
from .i18n import tr

DEFAULT_COLOR = np.array([0.64, 0.645, 0.66], dtype=np.float32)  # imported meshes without own color: medium gray – pencil readable, paper set off
Z_UP_TO_Y_UP = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], dtype=np.float64)  # (x, y, z) -> (x, z, -y)


class Geometry:
    """Immutable mesh data. Not copied in the undo snapshot but shared."""

    def __init__(self, vertices, faces, colors=None, edges=None, scatter=None):
        self.vertices = np.ascontiguousarray(vertices, dtype=np.float32)  # (N, 3)
        self.faces = np.ascontiguousarray(faces, dtype=np.int32)  # (M, 3)
        # edges for the wireframe (E, 2): the polygon edges of the file; None = derived from the triangles on first need
        self._edges = None if edges is None else np.ascontiguousarray(edges, dtype=np.int32)
        if colors is None:
            colors = np.broadcast_to(DEFAULT_COLOR, self.vertices.shape)
        self.colors = np.ascontiguousarray(colors, dtype=np.float32)  # (N, 3)
        # display-only copies (heavy point instancers: grass, corn, forest) – NOT in vertices/faces: what is painted on,
        # snapped to and measured triangle by triangle stays the solid net; the box includes them (framing, culling)
        self.scatter = scatter
        boxes = ([(self.vertices.min(axis=0).astype(float), self.vertices.max(axis=0).astype(float))] if len(self.vertices)
                 else []) + ([scatter.bbox] if scatter is not None else [])
        if boxes:
            self.bbox = (np.min([b[0] for b in boxes], axis=0), np.max([b[1] for b in boxes], axis=0))
        else:
            self.bbox = (np.zeros(3), np.zeros(3))

    @property
    def triangle_count(self):
        return len(self.faces)

    def normals_near(self, points):
        """Normal (unit vector, local) at the nearest point of the mesh for each of the points – area-weighted per
        mesh point, cached. Direction as the triangles are wound (the caller checks the sign)."""
        from scipy.spatial import cKDTree
        if getattr(self, "_near", None) is None:
            v = self.vertices.astype(np.float64)
            f = self.faces
            fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
            vn = np.zeros_like(v)
            for k in range(3):
                np.add.at(vn, f[:, k], fn)
            vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-30)
            self._near = (cKDTree(v), vn)
        tree, vn = self._near
        _, idx = tree.query(np.asarray(points, np.float64))
        return vn[idx]

    @property
    def edges(self):
        if self._edges is None:
            self._edges = feature_edges(self.vertices, self.faces)
        return self._edges

    def __deepcopy__(self, memo):
        return self


EMPTY = Geometry(np.zeros((0, 3)), np.zeros((0, 3)))


SCATTER_ARRAYS = ("vertices", "faces", "colors", "edges", "proto_vertices", "proto_faces", "proto_edges", "proto_part",
                  "matrices", "proto")


RAY_GROUP = 256  # instances per group box (ray_groups)


def _spread10(x):
    """The lower 10 bits of x (uint32) spread to every third bit (Morton order)."""
    u = np.uint32
    x = x & u(0x3FF)
    x = (x | (x << u(16))) & u(0x30000FF)
    x = (x | (x << u(8))) & u(0x300F00F)
    x = (x | (x << u(4))) & u(0x30C30C3)
    return (x | (x << u(2))) & u(0x9249249)


def ray_groups(lo, hi):
    """The instance boxes lo/hi (N, 3) grouped for a view ray: (order (N,) - the instances along a space-filling curve
    (Morton, cubic cells: a flat field stays 2D) -, box per RAY_GROUP consecutive ones in that order (G, 3), (G, 3)).
    A ray tests the group boxes and only the instances of the groups it passes (core/selection.ScatterRays).
    Farm 12.12.: millions of instances, every ray against all boxes cost ~0.4 s at every orbit/zoom start (turns
    around the point under the cursor); building this costs about as much once - here, at loading, not at the
    first ray. Instances whose box is not finite (NaN in the file) are in no group: no ray can hit them anyway, and
    they must not spoil the box of their group."""
    ok = np.flatnonzero(np.isfinite(lo).all(axis=1) & np.isfinite(hi).all(axis=1))
    n = len(ok)
    if not n:
        return np.zeros(0, np.int64), np.zeros((0, 3)), np.zeros((0, 3))
    lo, hi = lo[ok], hi[ok]
    base = lo.min(axis=0)
    scale = 1023.0 / max(float((hi.max(axis=0) - base).max()), 1e-30)
    cell = np.clip(((lo + hi) * 0.5 - base) * scale, 0, 1023).astype(np.uint32)
    key = _spread10(cell[:, 0]) | (_spread10(cell[:, 1]) << np.uint32(1)) | (_spread10(cell[:, 2]) << np.uint32(2))
    order = np.argsort(key)  # (order within a cell does not matter)
    start = np.arange(0, n, RAY_GROUP)
    return ok[order], np.minimum.reduceat(lo[order], start, axis=0), np.maximum.reduceat(hi[order], start, axis=0)


class Scatter:
    """Copies that are only shown: the prototypes of point instancers once, and per instance where it stands (3x4:
    object point = A·p + b) and which prototype it is. Immutable, rides on its Geometry (undo, copies and the clipboard
    share it). The renderer draws it with one instanced call per prototype; a view ray hits the exact prototype
    triangles of an instance (core/selection.ScatterRays). Nothing is painted on it, nothing snaps to it.

    vertices/colors (V, 3), faces (F, 3) and edges (E, 2) with indices into vertices; per prototype its rows [first,
    count] of vertices, faces and edges and its part (number in parts: the instancer it came from); per instance
    matrices (N, 3, 4) and proto (N,), sorted by prototype."""

    def __init__(self, vertices, faces, colors, edges, proto_vertices, proto_faces, proto_edges, proto_part, matrices,
                 proto, parts=()):
        self.vertices = np.ascontiguousarray(vertices, np.float32)
        self.faces = np.ascontiguousarray(faces, np.int32).reshape(-1, 3)
        self.colors = np.ascontiguousarray(colors, np.float32)
        self.edges = np.ascontiguousarray(edges, np.int32).reshape(-1, 2)
        self.proto_vertices = np.asarray(proto_vertices, np.int64).reshape(-1, 2)
        self.proto_faces = np.asarray(proto_faces, np.int64).reshape(-1, 2)
        self.proto_edges = np.asarray(proto_edges, np.int64).reshape(-1, 2)
        self.proto_part = np.asarray(proto_part, np.int64).reshape(-1)
        self.parts = list(parts)
        proto = np.asarray(proto, np.int64).reshape(-1)
        order = np.argsort(proto, kind="stable")
        self.proto = np.ascontiguousarray(proto[order], np.int32)
        self.matrices = np.ascontiguousarray(np.asarray(matrices, np.float32).reshape(-1, 3, 4)[order])
        n_proto = len(self.proto_faces)
        counts = np.bincount(self.proto, minlength=n_proto)
        self.proto_instances = np.stack([np.concatenate([[0], np.cumsum(counts)[:-1]]), counts], 1).astype(np.int64)
        # boxes: per prototype from its points, per instance its 8 corners placed (object space)
        lo = np.zeros((n_proto, 3))
        hi = np.zeros((n_proto, 3))
        for k, (a, n) in enumerate(self.proto_vertices):
            if n:
                lo[k] = self.vertices[a:a + n].min(axis=0)
                hi[k] = self.vertices[a:a + n].max(axis=0)
        self.proto_lo, self.proto_hi = lo, hi
        if len(self.proto):
            m = self.matrices.astype(np.float64)
            corners = np.stack([np.stack([np.where(i & 4, hi[:, 0], lo[:, 0]), np.where(i & 2, hi[:, 1], lo[:, 1]),
                                          np.where(i & 1, hi[:, 2], lo[:, 2])], 1) for i in range(8)], 1)  # (P, 8, 3)
            c = corners[self.proto]  # (N, 8, 3)
            w = np.einsum("nij,nkj->nki", m[:, :, :3], c) + m[:, None, :, 3]
            self.lo, self.hi = w.min(axis=1), w.max(axis=1)
            self.bbox = (self.lo.min(axis=0), self.hi.max(axis=0))
        else:
            self.lo = self.hi = np.zeros((0, 3))
            self.bbox = (np.zeros(3), np.zeros(3))
        self.groups = ray_groups(self.lo, self.hi)  # with the boxes, never at the first ray (= orbit start)
        self.rays = None  # (core/selection.ScatterRays, made at the first view ray)

    @property
    def instance_count(self):
        return len(self.proto)

    @property
    def kinds(self):
        """Number of prototypes that are placed at least once."""
        return int((self.proto_instances[:, 1] > 0).sum())

    @property
    def triangle_count(self):
        """Triangles of all instances together (what an expanded net would hold)."""
        return int((self.proto_instances[:, 1] * self.proto_faces[:, 1]).sum())

    def part_of(self, instance):
        """Name (prim path) of the instancer an instance comes from, None without names."""
        k = int(self.proto_part[self.proto[instance]])
        return self.parts[k] if 0 <= k < len(self.parts) else None

    def arrays(self):
        """The arrays (SCATTER_ARRAYS) as they go between processes – instances already sorted."""
        return {"vertices": self.vertices, "faces": self.faces, "colors": self.colors, "edges": self.edges,
                "proto_vertices": self.proto_vertices, "proto_faces": self.proto_faces, "proto_edges": self.proto_edges,
                "proto_part": self.proto_part, "matrices": self.matrices, "proto": self.proto}

    @staticmethod
    def join(named):
        """One scatter from several instancers [(name, arrays dict of instancer())] -> Scatter or None."""
        named = [(n, p) for n, p in named if p is not None and len(p["proto"])]
        if not named:
            return None
        parts, pieces = [n for n, _p in named], [p for _n, p in named]
        out = {k: [] for k in SCATTER_ARRAYS}
        nv = nf = ne = npr = 0
        for k, p in enumerate(pieces):
            out["vertices"].append(p["vertices"])
            out["colors"].append(np.broadcast_to(p["colors"], np.shape(p["vertices"])))
            out["faces"].append(np.asarray(p["faces"]) + nv)
            out["edges"].append(np.asarray(p["edges"]).reshape(-1, 2) + nv)
            out["proto_vertices"].append(np.asarray(p["proto_vertices"]) + [nv, 0])
            out["proto_faces"].append(np.asarray(p["proto_faces"]) + [nf, 0])
            out["proto_edges"].append(np.asarray(p["proto_edges"]) + [ne, 0])
            out["proto_part"].append(np.full(len(p["proto_faces"]), k, np.int64))  # (piece k = instancer k = parts[k])
            out["matrices"].append(np.asarray(p["matrices"]).reshape(-1, 3, 4))
            out["proto"].append(np.asarray(p["proto"]) + npr)
            nv += len(p["vertices"])
            nf += len(p["faces"])
            ne += len(np.asarray(p["edges"]).reshape(-1, 2))
            npr += len(p["proto_faces"])
        return Scatter(*(np.concatenate(out[k]) for k in SCATTER_ARRAYS), parts=parts)


def _unique_edges(a, b):
    """Edges (a[i], b[i]) without duplicates and without direction -> (E, 2) int32."""
    lo, hi = np.minimum(a, b).astype(np.int64), np.maximum(a, b).astype(np.int64)
    n = int(hi.max(initial=0)) + 1
    keys = np.sort(lo * n + hi)  # sort instead of np.unique: its hash path is ~20x slower here (USD loading)
    keys = keys[np.concatenate([[True], keys[1:] != keys[:-1]])] if len(keys) else keys
    return np.stack([keys // n, keys % n], axis=1).astype(np.int32)


def polygon_edges(counts, indices):
    """Edges of the polygons (counts, flat indices) in corner positions of the flat array: (corner, next corner)."""
    counts = np.asarray(counts, dtype=np.int64)
    starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
    valid = counts >= 3
    counts, starts = counts[valid], starts[valid]
    pos = np.repeat(starts, counts) + (np.arange(int(counts.sum())) - np.repeat(np.cumsum(counts) - counts, counts))
    nxt = pos + 1
    last = np.cumsum(counts) - 1  # last corner of each polygon -> back to the first
    nxt[last] = starts
    return pos, nxt


def feature_edges(vertices, faces):
    """Wireframe without polygon info (OBJ): triangle edges, except between two triangles of the same plane
    (diagonals of quads and flat surfaces are dropped)."""
    faces = np.asarray(faces, dtype=np.int64)
    if not len(faces):
        return np.zeros((0, 2), np.int32)
    v = np.asarray(vertices, dtype=np.float64)
    n = np.cross(v[faces[:, 1]] - v[faces[:, 0]], v[faces[:, 2]] - v[faces[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
    a = faces[:, [0, 1, 2]].reshape(-1)
    b = faces[:, [1, 2, 0]].reshape(-1)
    tri = np.repeat(np.arange(len(faces)), 3)
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    key = lo * (len(v) + 1) + hi
    order = np.argsort(key, kind="stable")
    key, tri = key[order], tri[order]
    first = np.concatenate([[True], key[1:] != key[:-1]])
    group = np.cumsum(first) - 1
    counts = np.bincount(group)
    keep = counts != 2  # border or more than two triangles: always
    pair = np.flatnonzero(~first)  # second triangle of an edge
    two = group[pair][counts[group[pair]] == 2]
    other = pair[counts[group[pair]] == 2]
    flat = np.abs(np.einsum("ij,ij->i", n[tri[other - 1]], n[tri[other]])) > 0.9999
    keep[two[~flat]] = True
    keys = key[first][keep]
    m = len(v) + 1
    return np.stack([keys // m, keys % m], axis=1).astype(np.int32)


USD_EXT = (".usd", ".usda", ".usdc", ".usdz")


def load(path, prim=None, purpose=None):
    """Geometry of a file; prim: for USD only this mesh prim; purpose: "render" (default) or "proxy" - which meshes of a
    point instancer's prototypes count (USD purpose). Carries the stamp of what it was read from (Geometry.stamp)."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".obj":
        return load_obj(path)
    if ext in USD_EXT:
        return load_usd(path, prim, purpose)
    raise ValueError(tr("Format not supported: {0}").format(ext))


# --- Stamps: what Load Latest compares (refresh.changed) ---------------------------------------------------------
# A stamp is a tuple ((file, mtime_ns, size), ...) sorted by file: every file the geometry was read from - for USD each
# file layer the stage used (sublayers, references, payloads; the layers inside a .usdz count by the package), for OBJ
# the file. A missing file stands as (file, None, None). Not the newest time alone: an older state copied back is a
# change, too. It rides on the Geometry (geo.stamp) and is never saved: on opening a scene the meshes are read again.
def _stat(path):
    try:
        st = os.stat(path)
    except OSError:
        return None, None
    return st.st_mtime_ns, st.st_size


def file_stamp(path):
    """The stamp of one file read on its own (OBJ, a flattened copy)."""
    path = os.path.normpath(os.path.abspath(path))
    return ((path, *_stat(path)),)


def restat(stamp):
    """The stamp as the files stand now - only their times and sizes are looked up, nothing is opened."""
    return tuple((f, *_stat(f)) for f, _t, _n in stamp)


def _layer_file(layer):
    """The file a USD layer is read from (a layer inside a .usdz: the package) - None for anonymous layers (the session
    layer, layers made in memory) and layers without a file."""
    from pxr import Ar
    if layer.anonymous or not layer.realPath:
        return None
    real = layer.realPath
    if Ar.IsPackageRelativePath(real):
        real = Ar.SplitPackageRelativePathOuter(real)[0]
    return os.path.normpath(real)


# --- OBJ -------------------------------------------------------------------
def load_obj(path):
    import trimesh

    stamp = file_stamp(path)  # (before reading: a change while it is read is found next time)
    try:
        mesh = trimesh.load(path, force="mesh", process=False, skip_materials=True)
    except TypeError:  # older trimesh versions do not know skip_materials
        mesh = trimesh.load(path, force="mesh", process=False)
    if mesh.is_empty:
        raise ValueError(tr("The OBJ file contains no faces."))
    colors = None
    visual = getattr(mesh, "visual", None)
    if visual is not None and getattr(visual, "kind", None) == "vertex":
        colors = np.asarray(visual.vertex_colors)[:, :3] / 255.0
    geo = Geometry(mesh.vertices, mesh.faces, colors)
    geo.stamp = stamp
    return geo


# --- USD -------------------------------------------------------------------
def _fan_triangulate(counts, indices):
    """Polygons (counts, flat indices) -> triangles (M, 3) and origin index per triangle corner."""
    counts = np.asarray(counts, dtype=np.int64)
    valid = counts >= 3
    starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
    counts, starts = counts[valid], starts[valid]
    if not len(counts):  # (no faces, or only lines and points)
        return np.zeros((0, 3), np.int64), np.zeros((0, 3), np.int64), np.zeros(0, np.int64)
    tris_per_face = counts - 2
    face_of_tri = np.repeat(np.arange(len(counts)), tris_per_face)
    first_tri = np.concatenate([[0], np.cumsum(tris_per_face)[:-1]])
    k = np.arange(len(face_of_tri)) - np.repeat(first_tri, tris_per_face) + 1  # 1 .. n-2
    s = starts[face_of_tri]
    corners = np.stack([s, s + k, s + k + 1], axis=1)  # positions in the flat index array
    valid_face_ids = np.flatnonzero(valid)[face_of_tri]
    return np.asarray(indices)[corners], corners, valid_face_ids


_LAYER_TIMES = {}  # layer identifier -> (mtime_ns, size) of its file from before the layer was last read
_STAGES = {}  # path -> (stamp, stage, frame): a file with many meshes is opened once
STAGE_CACHE_MAX = 4


UNSURE = (-1, -1)  # stamp of a file written while it was read: it never matches, Load Latest reads it again
_ONE_READING = None  # inside one_reading(): paths whose cached stage was checked once already in this reading


@contextlib.contextmanager
def one_reading():
    """Many meshes read as one (opening a scene, Load Latest): a cached stage is checked against its files once, not for
    every mesh (a file with thousands of prims and dozens of layers: dozens of thousands of lookups otherwise). Nested
    readings belong to the outer one."""
    global _ONE_READING
    outer = _ONE_READING
    if outer is None:
        _ONE_READING = set()
    try:
        yield
    finally:
        if outer is None:
            _ONE_READING = None


def open_stage(path):
    """(Stage, (to_y_up, meters, xform_cache), stamp) - cached as long as none of the files of its layers changes
    (stamp: only their times and sizes are looked up). A changed file is read again: the stages of the cache that use it
    are dropped (USD lets go of layers nobody holds) and a layer that is still held elsewhere is reloaded - forced, USD's
    own check of the file time is too coarse (whole seconds)."""
    from pxr import Usd, UsdGeom

    path = os.path.abspath(path)
    hit = _STAGES.get(path)
    known = ()
    if hit is not None:
        if _ONE_READING is not None and path in _ONE_READING:
            return hit[1], hit[2], hit[0]
        now = restat(hit[0])
        if now == hit[0]:
            if _ONE_READING is not None:
                _ONE_READING.add(path)
            return hit[1], hit[2], hit[0]
        known = [f for f, _t, _n in hit[0]]
        gone = {f for (f, *a), (_f, *b) in zip(hit[0], now) if a != b}
        for key in [k for k, (stamp, _s, _f) in _STAGES.items() if any(f in gone for f, _t, _n in stamp)]:
            del _STAGES[key]
        hit = None
    stage, stamp = _open_stamped(path, known)
    to_y_up = Z_UP_TO_Y_UP if UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.z else np.eye(3)
    # Without a value, centimeters apply per the USD specification. But many tools do not write the value
    # and mean meters (Houdini creates stages with 1 m per unit) -> only an explicitly set unit counts.
    authored = stage.HasAuthoredMetadata(UsdGeom.Tokens.metersPerUnit)
    meters = (UsdGeom.GetStageMetersPerUnit(stage) or 1.0) if authored else 1.0
    frame = (to_y_up, meters, UsdGeom.XformCache(Usd.TimeCode.Default()))
    while len(_STAGES) >= STAGE_CACHE_MAX:
        _STAGES.pop(next(iter(_STAGES)))
    _STAGES[path] = (stamp, stage, frame)
    if _ONE_READING is not None:
        _ONE_READING.add(path)
    return stage, frame, stamp


def open_fresh(path):
    """Usd.Stage.Open with fresh layers (reload_stale) - not cached."""
    return _open_stamped(path)[0]


def _open_stamped(path, known=()):
    """Usd.Stage.Open with fresh layers -> (stage, stamp of the state that was read). Every file is looked up BEFORE USD
    reads it where it is known beforehand (the root, known: the files of the last reading): a file that changes while
    it is read - an export writes its layers one after another - keeps its old time in the stamp and is found by Load
    Latest. A file first met while reading that was written since the reading began counts as unsure (UNSURE)."""
    from pxr import Sdf, Usd
    held = {layer.identifier for layer in Sdf.Layer.GetLoadedLayers()}
    start = time.time_ns()
    before = {f: _stat(f) for f in {os.path.normpath(path), *known}}
    stage = Usd.Stage.Open(path)
    if stage is None:
        raise ValueError(tr("The USD file could not be opened."))
    return stage, reload_stale(stage, held, before, start)


def reload_stale(stage, held, before=None, start=None):
    """Layers of the stage that USD already held before it was opened (held: their identifiers) and whose file changed
    since Mule last read them: read again (forced), until the composition stands - a reloaded layer may refer to
    other files. Every layer read now is noted with the time and size of its file from before it was read (before:
    {file: looked up before the stage was opened}; start: time.time_ns() then) -> the stamp of the stage."""
    before = dict(before or {})
    start = time.time_ns() if start is None else start
    for _round in range(16):
        stale = []
        for layer in stage.GetUsedLayers():
            f = _layer_file(layer)
            if f is not None and layer.identifier in held and _LAYER_TIMES.get(layer.identifier) != _stat(f):
                stale.append(layer)
        if not stale:
            break
        for layer in stale:
            f = _layer_file(layer)
            ahead = _stat(f)
            try:
                layer.Reload(force=True)
            except Exception:  # noqa: BLE001 - its file is gone: USD keeps what it had, the stamp says it is missing
                pass
            held.discard(layer.identifier)
            _LAYER_TIMES[layer.identifier] = ahead
    found = {}
    for layer in stage.GetUsedLayers():
        f = _layer_file(layer)
        if f is None:
            continue
        if layer.identifier not in held:  # (read from its file just now)
            if f in before:
                was = before[f]
            else:
                was = _stat(f)
                was = UNSURE if was[0] is not None and was[0] >= start else was
            _LAYER_TIMES[layer.identifier] = was
        was = _LAYER_TIMES.get(layer.identifier, UNSURE)
        found[f] = was if found.get(f, was) == was else UNSURE  # (layers of one .usdz read at different times)
    return tuple(sorted((f, *was) for f, was in found.items()))


def _open_stage(path):
    """(Stage, (to_y_up, meters, xform_cache)) - open_stage without the stamp."""
    return open_stage(path)[:2]


RENDER = ("default", "render")  # USD purposes Mule shows: the finished form (guides never)
PROXY = ("default", "proxy")  # the light stand-in form
BOTH = ("default", "render", "proxy")


def _keep(purpose):
    return PROXY if purpose == "proxy" else RENDER


def _shown(prim, keep=RENDER):
    """Visible and of one of the purposes keep (default: meant for rendering - no guides, no proxies)."""
    from pxr import UsdGeom

    img = UsdGeom.Imageable(prim)
    return img.ComputeVisibility() != UsdGeom.Tokens.invisible and str(img.ComputePurpose()) in keep


def purpose_of(prim):
    """USD purpose of a prim as a word: "default", "render", "proxy", "guide"."""
    from pxr import UsdGeom
    return str(UsdGeom.Imageable(prim).ComputePurpose())


def _proto_purposes(prim):
    """Purposes of the meshes below the prototypes of a point instancer (set of words)."""
    from pxr import Usd, UsdGeom
    out = set()
    for target in UsdGeom.PointInstancer(prim).GetPrototypesRel().GetForwardedTargets():
        root = prim.GetStage().GetPrimAtPath(target)
        for p in Usd.PrimRange(root, Usd.TraverseInstanceProxies()) if root else ():
            if p.IsA(UsdGeom.Mesh):
                out.add(purpose_of(p))
    return out


def _mesh_arrays(prim, frame):
    """(points, triangles, colors, edges) of a mesh prim in world (Y up, meters) – or None if empty."""
    from pxr import Usd, UsdGeom

    to_y_up, meters, xform_cache = frame
    mesh = UsdGeom.Mesh(prim)
    time = Usd.TimeCode.Default()
    points = mesh.GetPointsAttr().Get(time)
    if points is None:  # only time samples present
        time = Usd.TimeCode.EarliestTime()
        points = mesh.GetPointsAttr().Get(time)
    counts = mesh.GetFaceVertexCountsAttr().Get(time)
    indices = mesh.GetFaceVertexIndicesAttr().Get(time)
    if points is None or counts is None or indices is None or len(points) == 0:
        return None
    pts = np.asarray(points, dtype=np.float64)
    m = np.asarray(xform_cache.GetLocalToWorldTransform(prim), dtype=np.float64)  # row vector convention
    pts = pts @ m[:3, :3] + m[3, :3]
    pts = (pts @ to_y_up.T) * meters

    tris, corners, face_ids = _fan_triangulate(counts, indices)
    colors, per_corner = _display_colors(mesh, len(pts), len(indices), len(counts), corners, face_ids, time)
    pos, nxt = polygon_edges(counts, indices)  # wireframe: polygon edges, no triangle diagonals
    idx = np.asarray(indices, dtype=np.int64)
    if not per_corner:
        colors = colors if colors is not None else np.broadcast_to(DEFAULT_COLOR, pts.shape)
        return pts, tris, colors, _unique_edges(idx[pos], idx[nxt])
    flat = tris.reshape(-1)  # colors per corner -> decouple corners
    vertex_of_corner = np.zeros(len(idx), np.int64)  # corner -> one of its decoupled points
    vertex_of_corner[corners.reshape(-1)] = np.arange(len(flat))
    return pts[flat], np.arange(len(flat)).reshape(-1, 3), colors, \
        _unique_edges(vertex_of_corner[pos], vertex_of_corner[nxt])


SCATTER_FROM = 1_000_000  # triangles: a point instancer that would expand to more is shown as scatter (display only)
SCATTER_AT_MOST = 2_000_000  # instances per instancer; beyond it every k-th is shown


def shown_prims(stage, keep=RENDER):
    """What a file shows, in file order: [(prim, "mesh" | "instancer")] – visible, of the purposes keep (default: meant
    for rendering); below a point instancer nothing (its prototypes are templates, they do not stand where they are
    written)."""
    from pxr import Usd, UsdGeom
    out = []
    walk = iter(Usd.PrimRange(stage.GetPseudoRoot(), Usd.TraverseInstanceProxies()))
    for p in walk:
        if p.IsA(UsdGeom.PointInstancer):
            walk.PruneChildren()
            if _shown(p, keep):
                out.append((p, "instancer"))
        elif p.IsA(UsdGeom.Mesh) and _shown(p, keep):
            out.append((p, "mesh"))
    return out


def forms_of(prim, kind):
    """The forms a shown prim (shown_prims) is read in - THE rule, for the import, Load Latest and the live review alike:
    (None,) = purpose "default": the same in both forms; ("render",) / ("proxy",) = only in that form (explicit purpose:
    shown only there, twin or not - an empty proxy means "nothing in the proxy view", as in USD); ("render", "proxy") =
    a point instancer that differs between the forms (then two parts come from it: its render form with the prototypes
    of purpose default and render, its proxy form with those of default and proxy)."""
    pur = purpose_of(prim)
    if pur in ("render", "proxy"):
        return (pur,)
    if kind != "instancer":
        return (None,)
    got = _proto_purposes(prim)
    if not got & {"render", "proxy"}:
        return (None,)
    return tuple(f for f, on in (("render", bool(got & set(RENDER))), ("proxy", bool(got & set(PROXY)))) if on)


def shown_forms(stage):
    """[(prim, kind, forms)] of what the file shows in either form (shown_prims, forms_of)."""
    return [(p, kind, forms_of(p, kind)) for p, kind in shown_prims(stage, BOTH)]


def proxy_items(stage):
    """The proxy form of a whole file as [(prim, kind, purpose)] for read_shown_each - or None: nothing in the file
    switches form (no explicit purpose "render" or "proxy" on meshes or point instancer prototypes). As usd_tree reads an
    import: meshes of purpose default and proxy; a point instancer with its default and proxy prototypes. An empty list:
    the file has a proxy form, and it shows nothing (render meshes only - they vanish from the proxy view)."""
    items, switches = [], False
    for p, kind, forms in shown_forms(stage):
        switches = switches or forms != (None,)
        if forms == (None,):
            items.append((p, kind, None))
        elif "proxy" in forms:
            items.append((p, kind, "proxy"))
    return items if switches else None


def read_shown_each(stage, frame, items, mesh=None):
    """read_shown for [(prim, kind, purpose)] - every prim in its own form (proxy_items)."""
    blocks, scattered, notes = [], [], []
    for p, kind, purpose in items:
        b, s, n = read_shown(stage, frame, [(p, kind)], mesh, purpose)
        blocks += b
        scattered += s
        notes += n
    return blocks, scattered, notes


def instancer(prim, frame, mesh=None, purpose=None):
    """A point instancer -> (kind, arrays, note). "net": (points, triangles, colors, edges) – its prototypes expanded at
    every place (light ones: facades, fences – then they are a mesh like any other, paintable); "scatter": arrays dict
    for Scatter.join – prototypes once, per instance its placement (heavy ones: grass, corn, forest; shown only);
    None: nothing to show. note: what was left out, or None. The ONE place that decides, for the import and the live
    review alike. mesh(prim, frame): reads a prototype mesh (default _mesh_arrays; the live loader adds material colors).
    purpose: "render" (default) or "proxy" - which prototype meshes count."""
    from pxr import Usd, UsdGeom
    mesh = mesh or _mesh_arrays
    keep = _keep(purpose)
    inst = UsdGeom.PointInstancer(prim)
    time = Usd.TimeCode.Default()
    if inst.GetPositionsAttr().Get(time) is None:
        time = Usd.TimeCode.EarliestTime()
    which = inst.GetProtoIndicesAttr().Get(time)
    xforms = inst.ComputeInstanceTransformsAtTime(time, time) if which is not None else None
    if which is None or xforms is None or not len(xforms):
        return None, None, None
    which, xforms = np.asarray(which), np.asarray(xforms, float).reshape(-1, 4, 4)
    mask = np.asarray(inst.ComputeMaskAtTime(time), bool) if inst.ComputeMaskAtTime(time) else None
    if mask is not None and len(mask) == len(which) and len(xforms) != len(which):
        which = which[mask]  # (the transforms come already masked)
    if len(which) != len(xforms):
        return None, None, f"{prim.GetPath()}: point instancer not readable"
    to_y, meters, cache = frame
    m = np.asarray(cache.GetLocalToWorldTransform(prim), float)  # (row vectors)
    protos = []
    for target in inst.GetPrototypesRel().GetForwardedTargets():
        root = prim.GetStage().GetPrimAtPath(target)
        got = []
        for p in Usd.PrimRange(root, Usd.TraverseInstanceProxies()) if root else ():
            if p.IsA(UsdGeom.Mesh) and purpose_of(p) in keep:
                a = mesh(p, (np.eye(3), 1.0, _Below(root, cache)))
                got += [a] if a is not None and len(a[1]) else []
        if not got:
            protos.append(None)
            continue
        o = np.cumsum([0] + [len(a[0]) for a in got[:-1]])
        protos.append((np.vstack([a[0] for a in got]), np.vstack([a[1] + k for a, k in zip(got, o)]),
                       np.vstack([np.broadcast_to(a[2], np.shape(a[0])) for a in got]),
                       np.vstack([np.reshape(a[3], (-1, 2)) + k for a, k in zip(got, o)])))
    which = np.where((which >= 0) & (which < len(protos)), which, -1)
    keep = np.array([p is not None for p in protos] + [False], bool)[which]  # (-1 -> the False at the end)
    which, xforms = which[keep], xforms[keep]
    if not len(which):
        return None, None, None
    world = xforms @ m
    total = sum(int((which == k).sum()) * len(p[1]) for k, p in enumerate(protos) if p is not None)
    if total <= SCATTER_FROM:
        vs, ts, cs, es, first = [], [], [], [], 0
        for k, p in enumerate(protos):
            x = world[which == k]
            if p is None or not len(x):
                continue
            v, t, c, e = p
            pts = np.einsum("vi,nij->nvj", v, x[:, :3, :3]) + x[:, None, 3, :3]
            shift = first + np.arange(len(x))[:, None, None] * len(v)
            vs.append((pts.reshape(-1, 3) @ to_y.T) * meters)
            ts.append((t[None] + shift).reshape(-1, 3))
            es.append((e[None] + shift).reshape(-1, 2))
            cs.append(np.tile(c, (len(x), 1)))
            first += len(x) * len(v)
        return "net", (np.vstack(vs), np.vstack(ts), np.vstack(cs), np.vstack(es)), None
    note = None
    if len(which) > SCATTER_AT_MOST:
        pick = np.linspace(0, len(which) - 1, SCATTER_AT_MOST).astype(int)
        note = f"{prim.GetPath()}: {len(which):,} instances - every {len(which) / SCATTER_AT_MOST:.1f}th shown"
        which, world = which[pick], world[pick]
    # placement in Mule's world (column vectors): p_mule = meters · to_y · (W[:3,:3]^T p + W[3,:3])
    a = meters * np.einsum("ij,nkj->nik", to_y, world[:, :3, :3])
    b = meters * world[:, 3, :3] @ to_y.T
    used = [k for k, p in enumerate(protos) if p is not None]
    renumber = np.full(len(protos), -1, np.int64)
    renumber[used] = np.arange(len(used))
    vs, ts, cs, es, pv, pf, pe, nv, nf, ne = [], [], [], [], [], [], [], 0, 0, 0
    for k in used:
        v, t, c, e = protos[k]
        vs.append(v)
        cs.append(c)
        ts.append(t + nv)
        es.append(e + nv)
        pv.append((nv, len(v)))
        pf.append((nf, len(t)))
        pe.append((ne, len(e)))
        nv, nf, ne = nv + len(v), nf + len(t), ne + len(e)
    return "scatter", {"vertices": np.vstack(vs), "faces": np.vstack(ts), "colors": np.vstack(cs), "edges": np.vstack(es),
                       "proto_vertices": np.array(pv), "proto_faces": np.array(pf), "proto_edges": np.array(pe),
                       "matrices": np.concatenate([a, b[:, :, None]], axis=2), "proto": renumber[which]}, note


class _Below:
    """Like UsdGeom.XformCache, but relative to a prototype: what stands above it does not count."""

    def __init__(self, root, cache):
        self.cache, self.away = cache, cache.GetParentToWorldTransform(root).GetInverse()

    def GetLocalToWorldTransform(self, prim):
        return self.cache.GetLocalToWorldTransform(prim) * self.away


def read_shown(stage, frame, items, mesh=None, purpose=None):
    """(solid blocks [(name, (points, triangles, colors, edges))], scatter pieces [(name, arrays)], notes) of the prims
    items [(prim, kind)] (shown_prims)."""
    blocks, scattered, notes = [], [], []
    for p, kind in items:
        name = str(p.GetPath())
        if kind == "instancer":
            how, arrays, note = instancer(p, frame, mesh, purpose)
            notes += [note] if note else []
            if how == "net":
                blocks.append((name, arrays))
            elif how == "scatter":
                scattered.append((name, arrays))
        else:
            arrays = (mesh or _mesh_arrays)(p, frame)
            if arrays is not None and len(arrays[1]):
                blocks.append((name, arrays))
    return blocks, scattered, notes


def load_usd(path, prim=None, purpose=None, opened=None):
    """All visible meshes of the file as one Geometry – or only the prim prim (path, e.g. "/Glider/Seat": a mesh or a
    point instancer). Heavy point instancers come as its scatter (Geometry.scatter). purpose: "render" (default) or
    "proxy" - the form of the file (or of the instancer's prototypes) that is read. opened: what open_stage gave (many
    prims of one file read from the same state). A prim without faces gives an empty Geometry of its own - with the
    stamp, so that it is read again when it has faces again."""
    from pxr import UsdGeom

    stage, frame, stamp = opened or open_stage(path)
    if prim is not None:
        p = stage.GetPrimAtPath(prim)
        if not p or not (p.IsA(UsdGeom.Mesh) or p.IsA(UsdGeom.PointInstancer)):
            raise ValueError(tr("Prim {0} is missing from the USD file.").format(prim))
        items = [(p, "instancer" if p.IsA(UsdGeom.PointInstancer) else "mesh")]
    else:
        items = shown_prims(stage, _keep(purpose))
    blocks, scattered, _notes = read_shown(stage, frame, items, purpose=purpose)
    scatter = Scatter.join(scattered)
    if not blocks:
        if scatter is None and prim is None:
            raise ValueError(tr("The USD file contains no visible meshes."))
        geo = Geometry(np.zeros((0, 3)), np.zeros((0, 3)), scatter=scatter)
    else:
        offset = np.cumsum([0] + [len(a[0]) for _n, a in blocks[:-1]])
        geo = Geometry(np.vstack([a[0] for _n, a in blocks]),
                       np.vstack([a[1] + o for (_n, a), o in zip(blocks, offset)]),
                       np.vstack([np.broadcast_to(a[2], np.shape(a[0])) for _n, a in blocks]),
                       np.vstack([np.reshape(a[3], (-1, 2)) + o for (_n, a), o in zip(blocks, offset)]), scatter=scatter)
    geo.stamp = stamp
    return geo


def usd_tree(path):
    """Structure of the file as in Solaris: [dict(path, name, kind "group"/"mesh", parent, origin, axes, purposes)] in
    traversal order – groups (Xform, Scope …) only if visible meshes lie below them; a point instancer is a "mesh"
    (one part with all its copies). origin/axes: position
    of the prim in the world (Y up, meters; axes orthonormal) – the null's handle. purposes: the forms a mesh part is
    read in (forms_of) - (None,) = shown in both forms (purpose "default"); ("render",) or ("proxy",) only in that form
    (explicit purpose, with or without a twin); ("render", "proxy") for a point instancer that differs between the forms
    (then two parts come from it). An empty tuple for groups."""
    from pxr import Usd, UsdGeom

    stage, (to_y_up, meters, xform_cache) = _open_stage(path)
    found = shown_forms(stage)
    forms = {p.GetPath(): f for p, _kind, f in found}
    meshes = [p for p, _kind, _f in found]  # (a point instancer is one part: its prototypes are not listed)
    groups = set()
    for p in meshes:
        q = p.GetParent()
        while q and not q.IsPseudoRoot():
            groups.add(q.GetPath())
            q = q.GetParent()
    wanted = groups | {p.GetPath() for p in meshes}
    out = []
    for p in Usd.PrimRange(stage.GetPseudoRoot(), Usd.TraverseInstanceProxies()):
        if p.GetPath() not in wanted:
            continue
        m = np.asarray(xform_cache.GetLocalToWorldTransform(p), dtype=np.float64)
        origin = (m[3, :3] @ to_y_up.T) * meters
        rot = to_y_up @ m[:3, :3].T  # columns: local axes in world (Y up)
        u, _, vt = np.linalg.svd(rot)
        axes = u @ vt
        if np.linalg.det(axes) < 0:  # mirrored: use a right-handed frame as the handle
            axes[:, 2] *= -1
        parent = p.GetParent()
        leaf = p.IsA(UsdGeom.Mesh) or p.IsA(UsdGeom.PointInstancer)
        out.append({"path": str(p.GetPath()), "name": p.GetName(), "kind": "mesh" if leaf else "group",
                    "parent": None if parent.IsPseudoRoot() else str(parent.GetPath()), "origin": origin, "axes": axes,
                    "purposes": forms.get(p.GetPath(), ()) if leaf else ()})
    return out


def _display_colors(mesh, n_points, n_indices, n_faces, corners, face_ids, time):
    """(colors, per_corner): (n_points, 3) for vertex/constant, (n_tri*3, 3) per triangle corner
    for uniform/faceVarying, or (None, False) without displayColor."""
    from pxr import UsdGeom

    primvar = UsdGeom.PrimvarsAPI(mesh.GetPrim()).GetPrimvar("displayColor")
    if not primvar or not primvar.HasValue():
        return None, False
    values = primvar.ComputeFlattened(time)
    if values is None or len(values) == 0:
        return None, False
    values = np.asarray(values, dtype=np.float32)
    interp = primvar.GetInterpolation()
    if interp == UsdGeom.Tokens.constant or len(values) == 1:
        return np.broadcast_to(values[0], (n_points, 3)), False
    if interp in (UsdGeom.Tokens.vertex, UsdGeom.Tokens.varying) and len(values) == n_points:
        return values, False
    if interp == UsdGeom.Tokens.uniform and len(values) == n_faces:
        return np.repeat(values[face_ids], 3, axis=0), True
    if interp == UsdGeom.Tokens.faceVarying and len(values) == n_indices:
        return values[corners.reshape(-1)], True
    return None, False
