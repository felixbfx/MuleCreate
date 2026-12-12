"""Selection and picking on the core (PLAN_2, package 2d): what lies under the mouse, what lies in the frame?

Only the core is read, nothing else: the point table of an object (every point once, relative to the object), its
lines as row numbers, its surfaces – and its transform as a matrix. Nobody builds world points here:

- **Lines and points** are placed into the image per object with ONE matrix (projection × transform) – the point
  table once, the pieces of the lines are row pairs in it. Measuring happens in the image, because the reach is a
  number in pixels; this is right for any transform (rotated, stretched, mirrored). Before that an object drops out
  whose box in the image does not reach the mouse.
- **Surfaces and meshes** are hit by the view ray: it is taken into object space with the inverse transform
  (without normalizing it to length 1 – the parameter on the ray is then the same as in the world) and intersected
  there with the triangle net. Does a surface occlude a line? is the same question with the ray through the line's
  image point.
- **Copies** under symmetry, array and instance are further transforms onto the same geometry (matrix of the copy ×
  transform), the symmetry plane a half-space in object space. Nothing is cut or copied for that.

**Visibility** is ONE derived value: `vis(scene, switches)` holds as long as the scene's counter (`Scene.rev`)
and the view's switches are the same. A mouse movement builds nothing: what is needed per object (pieces,
nodes, box, triangles) hangs as derived data on the geometry block or on the surface record and holds as long as it
is the same.

Without a window: the camera comes as `Projection`, the nets of the surfaces via `Nets` (default: from the core's grid).
"""
from dataclasses import dataclass

import time

import numpy as np

from . import model
from .. import counters, geometry
from .tool import node as node_from

EQUAL_PX = 1.5  # lines that lie this close together in the image count as on top of each other: the front one wins
BLOCK = 64  # triangles per block of a net (one box per block: the ray checks the boxes first)
SAMPLES = 24  # box selection: check at most this many positions per line for occlusion
BORDER_EPS = 1e-7  # this close to the symmetry plane a point still counts to the kept side


# ------------------------------------------------------------------------------------------------ Projection

@dataclass(frozen=True, eq=False)
class Projection:
    """The camera of an image: world -> image (pixels, y down) and image point -> view ray."""
    eye: np.ndarray
    right: np.ndarray
    top: np.ndarray
    back: np.ndarray
    width: float
    height: float
    tan: float = 0.41421356  # tangent of half the (vertical) field of view
    ortho: bool = False
    half: float = 1.0  # orthographic: half the image height in world units
    near: float = 0.05
    depth: float = 1e4  # orthographic: this far in front of and behind the eye is shown

    def __post_init__(self):
        for k in ("eye", "right", "top", "back"):
            object.__setattr__(self, k, np.asarray(getattr(self, k), float))
        object.__setattr__(self, "r", np.stack([self.right, self.top, -self.back]))

    def with_(self, a, t):
        """(m, v): points relative to an object with the transform (a, t) -> camera coordinates = P @ m.T + v."""
        return self.r @ a, self.r @ (t - self.eye)

    def image_from(self, k):
        """Camera coordinates (N, 3) -> (image points (N, 2), visible (N,), depth (N,))."""
        x, y, z = k[:, 0], k[:, 1], k[:, 2]
        w, h = self.width, self.height
        asp = w / max(h, 1)
        if self.ortho:
            return (np.stack([w / 2 + x / (self.half * asp) * (w / 2), h / 2 - y / self.half * (h / 2)], axis=1),
                    np.abs(z) < self.depth, z)
        ok = z > self.near
        zs = np.where(ok, z, np.nan)
        return (np.stack([w / 2 + (x / (zs * self.tan * asp)) * (w / 2), h / 2 - (y / (zs * self.tan)) * (h / 2)], axis=1),
                ok, z)

    def image(self, points):
        """World points (N, 3) -> (image points, visible, depth)."""
        return self.image_from((np.asarray(points, float).reshape(-1, 3) - self.eye) @ self.r.T)

    def ray(self, x, y):
        """(origin, direction of length 1) of the view ray through the image point. Orthographic: parallel, the origin
        lies behind everything that is shown."""
        w, h = self.width, self.height
        nx, ny = (x / w) * 2 - 1, 1 - (y / h) * 2
        asp = w / max(h, 1)
        if self.ortho:
            return (self.eye + nx * self.half * asp * self.right + ny * self.half * self.top + self.back * self.depth,
                    -self.back)
        d = -self.back + nx * self.tan * asp * self.right + ny * self.tan * self.top
        return self.eye, d / np.linalg.norm(d)

    def world_per_pixel(self, depth):
        """World units per pixel at this depth (orthographic: the same everywhere)."""
        if self.ortho:
            return 2 * self.half / max(self.height, 1)
        return max(float(depth), self.near) * 2 * self.tan / max(self.height, 1)


# ------------------------------------------------------------------------------------------------ Switches, nets

@dataclass(frozen=True)
class Switches:
    """What the view shows – handling, not scene content. Together with the scene's counter they determine
    what is visible and thus selectable."""
    lines: bool = True  # pencil lines
    brush: bool = True  # color lines (style "brush")
    surfaces: bool = True
    guides: bool = True  # drawing aids: helper surfaces
    planes: tuple = ()  # ids of the shown drawing planes


class Nets:
    """Where the triangle net of a surface comes from: (points relative to the object, triangles) or None. The default
    builds it from the core's grid. The display hands in its finer display net here (then one hits exactly
    what one sees) and the triangles of imported meshes (fl = None; they are not in the core, only their path).
    snapshot: changes when the same records yield a different net (e.g. the display resolution)."""
    snapshot = None

    @staticmethod
    def scatter(o):
        """The scatter of an imported mesh – the core's own nets know none (meshes are not in the core)."""
        return None

    def __call__(self, o, fl):
        if fl is None:
            return None
        try:
            g = o.grid(fl)
        except Exception:  # noqa: BLE001 – a surface that cannot be computed has no shape
            return None
        if g is None:
            return None
        return model.derived(fl, "auswahl.netz", (g,), lambda: _grid_net(g))


def _grid_net(g):
    if isinstance(g, tuple):  # fill surface: (points, triangles, uv)
        return np.asarray(g[0], float), np.asarray(g[1], np.int64).reshape(-1, 3)
    g = np.asarray(g, float)
    r, c = g.shape[:2]
    i = (np.arange(r - 1)[:, None] * c + np.arange(c - 1)[None, :]).ravel()
    return g.reshape(-1, 3), np.concatenate([np.stack([i, i + 1, i + c + 1], 1), np.stack([i, i + c + 1, i + c], 1)])


_NETS = Nets()


class DisplayNets(Nets):
    """The nets the display draws – one hits what one sees: the display net of a surface relative to the
    object (read.net at the display quality; depends on the computation result of the surface, nothing of its own is
    built here) and the triangles of an imported mesh (its geometry block, Geo.net). ONE source per quality
    (the vis compares them via "is the same object")."""

    def __init__(self, quality=1.0, fine=True):
        self.snapshot = (float(quality), bool(fine))

    @staticmethod
    def scatter(o):
        """The scatter of an imported mesh (geometry.Scatter: copies that are only shown) – one hits what one sees."""
        g = o.geo.net
        return None if g is None else g.scatter

    def __call__(self, o, fl):
        from . import read
        if fl is None:
            g = o.geo.net
            return None if g is None else (g.vertices, g.faces)
        try:
            net = read.net(fl, o.geo, *self.snapshot)
        except Exception:  # noqa: BLE001 – a surface that cannot be computed has no shape
            return None
        return None if net is None else (net[0], net[1])


# ------------------------------------------------------------------------------------------------ Derived per block

@dataclass(frozen=True, eq=False)
class Pieces:
    """The pieces (point to point) of all lines of a block as fields."""
    a: np.ndarray  # row of the start in Geo.P
    b: np.ndarray  # row of the end
    line: np.ndarray  # number of the line in Geo.lines
    position: np.ndarray  # which piece of its line


def pieces(geo):
    """All pieces of the block (derived, depends on the block) or None."""
    def compute():
        if not geo.lines:
            return None
        n = np.array([len(ln.idx) - 1 for ln in geo.lines])
        first = np.concatenate([[0], np.cumsum(n)[:-1]])
        return Pieces(np.concatenate([ln.idx[:-1] for ln in geo.lines]), np.concatenate([ln.idx[1:] for ln in geo.lines]),
                       np.repeat(np.arange(len(geo.lines)), n), np.arange(int(n.sum())) - np.repeat(first, n))
    return model.derived(geo, "auswahl.stuecke", (geo,), compute)


def _line_shown(ln, sw):
    return not ln.data.get("hidden") and (sw.brush if ln.data.get("style") == "brush" else sw.lines)


def _shown(geo, sw):
    """(pieces of the shown lines or None, shown per line (bool))."""
    def compute():
        all_items = pieces(geo)
        if all_items is None:
            return None, np.zeros(0, bool)
        ok = np.array([_line_shown(ln, sw) for ln in geo.lines])
        if ok.all():
            return all_items, ok
        m = ok[all_items.line]
        return (Pieces(all_items.a[m], all_items.b[m], all_items.line[m], all_items.position[m]) if m.any() else None), ok
    return model.derived(geo, ("auswahl.gezeigt", sw.lines, sw.brush), (geo,), compute)


@dataclass(frozen=True, eq=False)
class Node:
    """The points of a block that one grabs in point mode: rows of the point table at which a node of a shown line
    sits – every row once (a shared point IS one row)."""
    row: np.ndarray
    line: np.ndarray  # number of the (first) line in Geo.lines that names the point
    position: np.ndarray  # its position in that line


def node(geo, sw=Switches()):
    def compute():
        ok = _shown(geo, sw)[1]
        rows, lines, positions = [], [], []
        for li, ln in enumerate(geo.lines):
            if ok[li]:
                ks = node_from(ln)
                rows.extend(int(ln.idx[k]) for k in ks)
                lines.extend([li] * len(ks))
                positions.extend(ks)
        if not rows:
            return None
        z, first = np.unique(np.array(rows), return_index=True)
        return Node(z, np.array(lines)[first], np.array(positions)[first])
    return model.derived(geo, ("auswahl.knoten", sw.lines, sw.brush), (geo,), compute)


def box(geo):
    """(smallest, largest corner) of the point table or None (derived, depends on the block)."""
    return model.derived(geo, "auswahl.kasten", (geo,),
                             lambda: (geo.P.min(axis=0), geo.P.max(axis=0)) if len(geo.P) else None)


def _corners(lo, hi):
    return np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])


# ------------------------------------------------------------------------------------------------ Triangles

def _box_entry(lo, hi, u, r):
    """Which boxes (N, 3)/(N, 3) does the ray u + s·r, s >= 0 hit? -> (hit (N,), s at entry (N,))"""
    par = r == 0
    with np.errstate(divide="ignore", invalid="ignore"):
        inv = 1.0 / r
        t1, t2 = (lo - u) * inv, (hi - u) * inv
    a = np.where(par, -np.inf, np.minimum(t1, t2)).max(axis=1)
    src = np.where(par, np.inf, np.maximum(t1, t2)).min(axis=1)
    inside = (~par | ((lo <= u) & (u <= hi))).all(axis=1)
    return inside & (a <= src) & (src >= 0), a


def _box_hit(lo, hi, u, r):
    return _box_entry(lo, hi, u, r)[0]


def _from_front(lo, hi, u, r, also=None):
    """[(s at entry, number)] of the boxes hit, the frontmost first."""
    hits, a = _box_entry(lo, hi, u, r)
    if also is not None:
        hits &= also
    idx = np.flatnonzero(hits)
    return [(float(a[i]), int(i)) for i in idx[np.argsort(a[idx], kind="stable")]]


def _cross(a, b):
    """Row-wise cross product ((N, 3) or (3,) with (N, 3)) – without the detour of np.cross over the axes."""
    a0, a1, a2 = a[..., 0], a[..., 1], a[..., 2]
    b0, b1, b2 = b[..., 0], b[..., 1], b[..., 2]
    return np.stack([a1 * b2 - a2 * b1, a2 * b0 - a0 * b2, a0 * b1 - a1 * b0], axis=-1)


class Triangles:
    """A triangle net relative to its object, prepared for intersection with a ray: corner and two edges per
    triangle, plus one box per BLOCK of triangles (nets from grids lie together in sequence)."""
    __slots__ = ("v0", "e1", "e2", "lo", "hi", "box")

    def __init__(self, points, triangles):
        v = np.asarray(points, float)
        t = np.asarray(triangles, np.int64).reshape(-1, 3)
        c0, c1, c2 = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]  # (three flat tables: a third of the time of one (M, 3, 3))
        self.v0, self.e1, self.e2 = c0, c1 - c0, c2 - c0
        if len(t):
            start = np.arange(0, len(t), BLOCK)
            self.lo = np.minimum.reduceat(np.minimum(np.minimum(c0, c1), c2), start, axis=0)
            self.hi = np.maximum.reduceat(np.maximum(np.maximum(c0, c1), c2), start, axis=0)
            self.box = (self.lo.min(axis=0), self.hi.max(axis=0))
        else:
            self.lo = self.hi = np.zeros((0, 3))
            self.box = None

    def cut(self, u, r, half=()):
        """The frontmost intersection of the ray u + s·r (s > 0) with the net -> (s, number of the triangle) or None.
        half: half-spaces (n, c) – only intersection points p with n·p + c >= 0 count."""
        bl = np.flatnonzero(_box_hit(self.lo, self.hi, u, r))
        if not len(bl):
            return None
        i = (bl[:, None] * BLOCK + np.arange(BLOCK)[None, :]).ravel()
        i = i[i < len(self.v0)]
        v0, e1, e2 = self.v0[i], self.e1[i], self.e2[i]
        pv = _cross(r, e2)
        det = np.einsum("ij,ij->i", e1, pv)
        ok = np.abs(det) > 1e-300
        inv = 1.0 / np.where(ok, det, 1.0)
        tv = u - v0
        a = np.einsum("ij,ij->i", tv, pv) * inv
        qv = _cross(tv, e1)
        b = (qv @ r) * inv
        s = np.einsum("ij,ij->i", e2, qv) * inv
        eps = 1e-9
        hit = ok & (a >= -eps) & (b >= -eps) & (a + b <= 1 + eps) & (s > 0)
        for n, c in half:
            hit &= (u + s[:, None] * r) @ n + c >= -BORDER_EPS
        if not hit.any():
            return None
        k = int(np.argmin(np.where(hit, s, np.inf)))
        return float(s[k]), int(i[k])


class ScatterRays:
    """The copies of a scatter (geometry.Scatter) prepared for a ray: first the boxes of the instances, then front to
    back the ray taken into the instance (inverse placement – the parameter on the ray stays the same) and cut with
    the triangles of its prototype, prepared once per prototype. Exact: what is hit is a triangle that is drawn, never
    empty space in a box. Not every instance box is tested: first the group boxes of the scatter (geometry.ray_groups),
    then only the instances of the groups the ray passes."""
    __slots__ = ("sc", "protos", "box")

    def __init__(self, sc):
        self.sc = sc
        self.protos = {}
        self.box = sc.bbox if sc.instance_count else None

    def _from_front(self, u, r):
        """[(s at entry, number of the instance)] of the instance boxes the ray hits, the frontmost first."""
        order, glo, ghi = self.sc.groups
        ch = np.flatnonzero(_box_hit(glo, ghi, u, r))
        if not len(ch):
            return []
        i = (ch[:, None] * geometry.RAY_GROUP + np.arange(geometry.RAY_GROUP)[None, :]).ravel()
        idx = np.sort(order[i[i < len(order)]])  # (file order: of two boxes at the same depth the first wins, as before)
        counters.C["strahl_instanzen"] += len(idx)
        return [(a, int(idx[j])) for a, j in _from_front(self.sc.lo[idx], self.sc.hi[idx], u, r)]

    def _proto(self, k):
        t = self.protos.get(k)
        if t is None:
            (a, n), (fa, fn) = self.sc.proto_vertices[k], self.sc.proto_faces[k]
            t = self.protos[k] = Triangles(self.sc.vertices[a:a + n], self.sc.faces[fa:fa + fn] - a)
        return t

    def cut(self, u, r, half=()):
        """The frontmost intersection of the ray u + s·r (s > 0) with an instance -> (s, number of the instance) or
        None. half: half-spaces (n, c) in object space, as Triangles.cut."""
        best = None
        for a, i in self._from_front(u, r):
            if best is not None and a > best[0]:
                break
            m = self.sc.matrices[i].astype(np.float64)
            try:
                inv = np.linalg.inv(m[:, :3])
            except np.linalg.LinAlgError:
                continue  # flattened instance: no area to hit
            b = m[:, 3]
            local_half = tuple((m[:, :3].T @ n, float(n @ b) + c) for n, c in half)
            hit = self._proto(int(self.sc.proto[i])).cut(inv @ (u - b), inv @ r, local_half)
            if hit is not None and (best is None or hit[0] < best[0]):
                best = (hit[0], i)
        return best


def scatter_rays(sc):
    """ScatterRays of a scatter – made once, at the first ray (it is immutable)."""
    if sc.rays is None:
        sc.rays = ScatterRays(sc)
    return sc.rays


class _NetBundle:
    """The nets of an object for the ray: per shown surface (or for the mesh: holder = the object) its net
    and its box; a mesh with scatter has it as a second entry (the geometry.Scatter itself, same holder and id). A net is prepared for intersection (triangles) only when a ray hits its box –
    and then once: derived on the record, holds as long as the net is the same."""
    __slots__ = ("ids", "holder", "nets", "lo", "hi", "box")

    def __init__(self, ids, holder, nets):
        self.ids, self.holder, self.nets = ids, holder, nets
        if nets:
            # (a mesh knows its box from loading: not every point looked at again – harbour 05.12.: 2.7 s at the first pick)
            boxes = [n.bbox if isinstance(n, geometry.Scatter) else
                     _known_box(h, n[0]) or (np.min(n[0], axis=0), np.max(n[0], axis=0)) for h, n in zip(holder, nets)]
            self.lo = np.array([b[0] for b in boxes], float)
            self.hi = np.array([b[1] for b in boxes], float)
            self.box = (self.lo.min(axis=0), self.hi.max(axis=0))
        else:
            self.lo = self.hi = np.zeros((0, 3))
            self.box = None

    def triangles(self, j):
        """What a ray is cut with: Triangles – or ScatterRays for a mesh's scatter (then the number is an instance)."""
        n = self.nets[j]
        if isinstance(n, geometry.Scatter):
            return scatter_rays(n)
        return model.derived(self.holder[j], "auswahl.dreiecke", (n[0], n[1]), lambda: Triangles(n[0], n[1]))


def _known_box(holder, points):
    """The box of an imported mesh's points as its geometry block knows it, None if these are other points."""
    g = getattr(getattr(holder, "geo", None), "net", None)
    return g.bbox if g is not None and g.vertices is points else None


def _surface_shown(fl, sw):
    e = fl.settings
    return not e.get("hidden") and (sw.guides if model.helper_surface(fl) else sw.surfaces)


def _net_bundle(o, sw, nets):
    """Derived on the object: holds as long as geometry and surfaces are the same (a new transform changes nothing)."""
    def compute():
        ids, holder, out = [], [], []
        if o.kind == "mesh":
            n = nets(o, None)
            if n is not None and len(n[1]):
                ids, holder, out = [None], [o], [n]
            sc = nets.scatter(o)
            if sc is not None and sc.instance_count:
                ids, holder, out = ids + [None], holder + [o], out + [sc]
            return _NetBundle(ids, holder, out)
        for fl in o.surfaces:
            if not _surface_shown(fl, sw):
                continue
            n = nets(o, fl)
            if n is None or not len(n[1]):
                continue
            ids.append(fl.id)
            holder.append(fl)
            out.append(n)
        return _NetBundle(ids, holder, out)
    return model.derived(o, ("auswahl.netze", sw.surfaces, sw.guides, nets.snapshot), (o.geo, o.surfaces, o.settings, nets), compute)


# ------------------------------------------------------------------------------------------------ Visibility

@dataclass(frozen=True, eq=False)
class Copy:
    """A copy of an object under a generator (symmetry, array) or an instance: who produces it (what a click on the
    copy selects; None: the original itself, only trimmed), its matrix in the world (4×4 or
    None) and the half-spaces (n, c) that leave of the original's geometry what satisfies n·p + c >= 0
    (p in the original's world – the side of the symmetry plane)."""
    who: int | None = None
    m: np.ndarray | None = None
    half: tuple = ()


def copy_from_sequence(who, sequence):
    """A sequence of generator operations – ("clip", n, o) cuts off what has n·(x-o) < 0, ("xform", M)
    transforms – as a copy: ONE matrix and half-spaces in the original's world."""
    m, half, switched = np.eye(4), [], False
    for op in sequence:
        if op[0] == "clip":
            n, o = np.asarray(op[1], float), np.asarray(op[2], float)
            half.append((m[:3, :3].T @ n, float(n @ (m[:3, 3] - o))))
        else:
            m, switched = np.asarray(op[1], float) @ m, True
    return Copy(who if switched else None, m if switched else None, tuple(half))


def copies(scene):
    """{object id: [copy]} of the line objects and meshes under symmetry, array and instance – or None if there are
    none: the sequences from read.copies as matrix and half-spaces per copy. Derived, hangs on them."""
    from . import read
    follow = read.copies(scene)
    hit = scene.__dict__.get("_auswahl_kopien")
    if hit is None or hit[0] is not follow:
        out = {oid: [copy_from_sequence(key[-1][0] if key else None, sequence) for key, sequence in f]
               for oid, f in follow.items() if oid in scene.objects and scene.objects[oid].kind in ("lines", "mesh")}
        hit = scene.__dict__["_auswahl_kopien"] = (follow, out or None)
    return hit[1]


@dataclass(frozen=True, eq=False)
class Entry:
    """An object at a place: the original or one of its copies. a, t: its points -> world; inv = a⁻¹."""
    o: object
    a: np.ndarray
    t: np.ndarray
    inv: np.ndarray
    who: int | None = None
    half: tuple = ()  # half-spaces (n, c) in object space


class Visibility:
    """What is visible and thus selectable – derived from the scene (its ONE counter) and the switches."""

    def __init__(self, scene, switches, copies, nets):
        self.scene, self.rev, self.switches, self.copies, self.nets = scene, scene.rev, switches, copies, nets
        self.net_snapshot = nets.snapshot
        self.part_hidden = _hidden(scene)
        self.entries, self.after_object = [], {}
        corners, has = [], []
        for o in scene.objects.values():
            if o.kind not in ("lines", "mesh") or self.part_hidden[o.id]:
                continue
            k = box(o.geo) if o.kind == "lines" else None
            for kp in (copies.get(o.id) if copies else None) or (Copy(),):
                a, t, inv = o.transform.a, o.transform.t, o.transform.inv
                half = tuple((a.T @ n, float(n @ t + c)) for n, c in kp.half)
                if kp.m is not None:
                    a, t = kp.m[:3, :3] @ a, kp.m[:3, :3] @ t + kp.m[:3, 3]
                    inv = np.linalg.inv(a)
                e = Entry(o, a, t, inv, kp.who, half)
                self.after_object.setdefault(o.id, []).append(e)
                self.entries.append(e)
                has.append(k is not None)
                corners.append(_corners(*k) @ a.T + t if k is not None else np.zeros((8, 3)))
        self.corners = np.array(corners).reshape(-1, 8, 3)  # box of the point table per entry, in the world
        self.has_lines = np.array(has, bool)
        self._net_box = None

    def shows(self, oid):
        """Is the object visible (itself and everything above it)?"""
        return oid in self.scene.objects and not self.part_hidden.get(oid, False)

    def net_boxes(self):
        """(smallest, largest corner per entry in the world, has a net per entry) – for the ray's first look.
        Built only when a ray asks for it."""
        if self._net_box is None:
            lo, hi, has = np.zeros((len(self.entries), 3)), np.zeros((len(self.entries), 3)), np.zeros(len(self.entries), bool)
            for i, e in enumerate(self.entries):
                k = _net_bundle(e.o, self.switches, self.nets).box
                if k is not None:
                    w = _corners(*k) @ e.a.T + e.t
                    lo[i], hi[i], has[i] = w.min(axis=0), w.max(axis=0), True
            self._net_box = (lo, hi, has)
        return self._net_box


def _hidden(scene):
    """{id: hidden?} – an object is hidden if it itself or one above it is not visible."""
    out = {}

    def gone(oid):
        if oid in out:
            return out[oid]
        o = scene.objects.get(oid)
        if o is None:
            return False
        out[oid] = False  # (a cycle in the parents ends here)
        out[oid] = (not o.visible) or (o.parent is not None and gone(o.parent))
        return out[oid]

    for oid in scene.objects:
        gone(oid)
    return out


def vis(scene, switches=Switches(), copies=None, nets=None):
    """The view of the scene – the same as long as the scene's counter, the switches, the copies (the same
    dict {object id: [copy]}) and the source of the nets are the same. Otherwise once anew (costs the number of
    objects, not that of the lines)."""
    nets = nets or _NETS
    hit = scene.__dict__.get("_auswahl_sicht")
    if (hit is not None and hit.rev == scene.rev and hit.switches == switches and hit.copies is copies
            and hit.nets is nets and hit.net_snapshot == nets.snapshot):
        return hit
    model.COUNTER["auswahl.sicht"] += 1
    hit = scene.__dict__["_auswahl_sicht"] = Visibility(scene, switches, copies, nets)
    return hit


# ------------------------------------------------------------------------------------------------ Hits

@dataclass(frozen=True, eq=False)
class Hit:
    """What was hit. kind: "line" (part = line id, position = piece), "point" (part = line id, position =
    position in the line), "surface" (part = surface id), "mesh" (position: its triangle; -1 - k: instance k of
    its scatter), "plane". who: a copy was hit – the
    id of whoever produces it."""
    kind: str
    object: int
    part: int | None = None
    position: int = 0
    point: np.ndarray | None = None  # in the world
    px: float = 0.0  # distance from the mouse in the image
    depth: float = 0.0  # along the view ray
    who: int | None = None

    @property
    def choice(self):
        """The id that a click on it selects."""
        return self.object if self.who is None else self.who


def _fits(e, only, copies):
    return (only is None or e.o.id in only) and (copies is None or (e.who is not None) == copies)


def _in_image(si, projection, x0, y0, x1, y1):
    """Numbers of the entries whose box (of the point table) reaches the rectangle in the image."""
    if not len(si.entries):
        return []
    xy, ok, _ = projection.image(si.corners)
    xy, ok = xy.reshape(-1, 8, 2), ok.reshape(-1, 8)
    all_items = ok.all(axis=1)
    sx, sy = np.where(ok, xy[..., 0], 0.0), np.where(ok, xy[..., 1], 0.0)
    inside = (sx.min(axis=1) <= x1) & (sx.max(axis=1) >= x0) & (sy.min(axis=1) <= y1) & (sy.max(axis=1) >= y0)
    return np.flatnonzero(si.has_lines & (~all_items | inside))  # (if a box reaches behind the camera, compute)


def _half_ok(e, points):
    ok = np.ones(len(points), bool)
    for n, c in e.half:
        ok &= points @ n + c >= -BORDER_EPS
    return ok


def lines_near(si, projection, x, y, tolerance, only=None, copies=False):
    """[(distance in the image, entry, number of the line, piece, t in the image)] – per line (and copy) the nearest
    piece, only within tolerance pixels. copies: False originals only, True copies only, None both."""
    sw, p, out = si.switches, np.array([x, y], float), []
    for i in _in_image(si, projection, x - tolerance, y - tolerance, x + tolerance, y + tolerance):
        e = si.entries[i]
        if not _fits(e, only, copies):
            continue
        geo = e.o.geo
        st = _shown(geo, sw)[0]
        if st is None:
            continue
        m, v = projection.with_(e.a, e.t)
        xy, ok, _ = projection.image_from(geo.P @ m.T + v)  # the point table once; the pieces are row pairs in it
        sa, ab = xy[st.a], xy[st.b] - xy[st.a]
        with np.errstate(invalid="ignore"):
            t = np.clip(np.einsum("ij,ij->i", p - sa, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-9), 0, 1)
            d = np.linalg.norm(sa + ab * t[:, None] - p, axis=1)
        d[~(ok[st.a] & ok[st.b]) | np.isnan(d)] = np.inf
        near = np.flatnonzero(d < tolerance)
        if len(near) and e.half:
            near = near[_half_ok(e, geo.P[st.a[near]] + (geo.P[st.b[near]] - geo.P[st.a[near]]) * t[near, None])]
        if not len(near):
            continue
        near = near[np.argsort(d[near], kind="stable")]
        _, first = np.unique(st.line[near], return_index=True)
        out += [(float(d[k]), e, int(st.line[k]), int(st.position[k]), float(t[k])) for k in near[np.sort(first)]]
    return out


def hit_from(projection, cand, x, y):
    """The hit for a candidate: the point of the piece that lies nearest to the view ray (taking the parameter from
    the image into space would be perspectively wrong – for lines into the depth the point would lie far away)."""
    px, e, li, position, t_image = cand
    ln = e.o.geo.lines[li]
    a, b = e.o.geo.P[ln.idx[position:position + 2]] @ e.a.T + e.t
    u, r = projection.ray(x, y)
    w, uu, ur = b - a, float((b - a) @ (b - a)), float((b - a) @ r)
    denominator = uu - ur * ur
    if denominator < 1e-12 * max(uu, 1e-12):  # the piece lies (almost) in the view ray
        point = a + w * t_image
    else:
        w0 = a - u
        point = a + w * min(max((ur * float(r @ w0) - float(w @ w0)) / denominator, 0.0), 1.0)
    return Hit("line", e.o.id, ln.id, position, point, px, float((point - u) @ r), e.who)


def occluded(si, projection, point, border_px=4.0, border_part=0.01):
    """Is there clearly a surface or a mesh in front of the world point – at ITS image point? (Compared at the
    mouse's image point, lines on the same surface would drop out at a flat view: the depth changes strongly per
    pixel there.) "Clearly": more than border_part of the depth and more than border_px pixels in front – a line on its
    own surface is not occluded."""
    xy, ok, z = projection.image(point)
    if not ok[0]:
        return False
    front = surface_at_ray(si, projection, float(xy[0, 0]), float(xy[0, 1]))
    if front is None:
        return False
    zf = float((front.point - projection.eye) @ -projection.back)
    return float(z[0]) > zf + max(border_part * abs(zf), border_px * projection.world_per_pixel(abs(zf)))


def line_under(si, projection, x, y, tolerance=8.0, only=None, through=False, copies=False, equal=EQUAL_PX):
    """The line under the image point (hit) or None: the nearest in the image; if several lie on top of each other in the
    image (up to equal pixels apart), the front one. through=False: lines that lie clearly behind a surface do not
    count (through=True: x-ray). Checked in order – only as many view rays as necessary."""
    cand = sorted(lines_near(si, projection, x, y, tolerance, only, copies), key=lambda k: k[0])
    for n, k in enumerate(cand):
        tr = hit_from(projection, k, x, y)
        if not through and occluded(si, projection, tr.point):
            continue
        # tr is the nearest visible line. If another lies almost as near in the image AND in front in space, that one wins
        # – checked from front to back until one is visible (usually no further view ray)
        prior = [t for t in (hit_from(projection, q, x, y) for q in cand[n + 1:] if q[0] <= k[0] + equal) if t.depth < tr.depth]
        for t in sorted(prior, key=lambda t: t.depth):
            if through or not occluded(si, projection, t.point):
                return t
        return tr
    return None


def point_under(si, projection, x, y, tolerance=9.0, only=None, through=False):
    """The node under the image point (hit, kind "point") or None: the nearest in the image that does not lie clearly
    behind a surface – if all lie behind, the nearest (one sees them through the paper)."""
    sw, cand = si.switches, []
    for i in _in_image(si, projection, x - tolerance, y - tolerance, x + tolerance, y + tolerance):
        e = si.entries[i]
        if not _fits(e, only, False):
            continue
        geo = e.o.geo
        kn = node(geo, sw)
        if kn is None:
            continue
        m, v = projection.with_(e.a, e.t)
        xy, ok, _ = projection.image_from(geo.P[kn.row] @ m.T + v)
        with np.errstate(invalid="ignore"):
            d = np.hypot(xy[:, 0] - x, xy[:, 1] - y)
        d[~ok | np.isnan(d)] = np.inf
        near = np.flatnonzero(d < tolerance)
        if len(near) and e.half:
            near = near[_half_ok(e, geo.P[kn.row[near]])]
        cand += [(float(d[k]), e, kn, int(k)) for k in near]
    if not cand:
        return None
    cand.sort(key=lambda k: k[0])
    u, r = projection.ray(x, y)

    def hit(k):
        px, e, kn, j = k
        point = e.o.geo.P[kn.row[j]] @ e.a.T + e.t
        return Hit("point", e.o.id, e.o.geo.lines[kn.line[j]].id, int(kn.position[j]), point, px, float((point - u) @ r), e.who)

    if not through:
        for k in cand:
            tr = hit(k)
            if not occluded(si, projection, tr.point):
                return tr
    return hit(cand[0])


def ray_hit(si, u, r, only=None, copies=None, parts=None):
    """The frontmost surface (or mesh) on the ray u + s·r -> hit or None. Per object the ray goes
    into object space with the inverse transform; s stays the distance in the world (r has length 1).
    parts: only these surfaces (surface ids) and meshes (object ids) – everything else does not exist for the ray."""
    lo, hi, has = si.net_boxes()
    best = None
    # front to back: if the best intersection lies before the entry into the next box, it is the frontmost
    for a, i in _from_front(lo, hi, u, r, has):
        if best is not None and a > best[0]:
            break
        e = si.entries[i]
        if not _fits(e, only, copies):
            continue
        ul, rl = (u - e.t) @ e.inv.T, r @ e.inv.T
        bundle = _net_bundle(e.o, si.switches, si.nets)
        for a_j, j in _from_front(bundle.lo, bundle.hi, ul, rl):
            if best is not None and a_j > best[0]:
                break
            if parts is not None and (bundle.ids[j] if bundle.ids[j] is not None else e.o.id) not in parts:
                continue
            hit = bundle.triangles(j).cut(ul, rl, e.half)
            if hit is not None and (best is None or hit[0] < best[0]):
                scattered = isinstance(bundle.nets[j], geometry.Scatter)
                best = (hit[0], e, bundle.ids[j], -1 - hit[1] if scattered else hit[1])
    if best is None:
        return None
    s, e, fid, triangle = best
    return Hit("mesh" if e.o.kind == "mesh" else "surface", e.o.id, fid, triangle, u + s * r, 0.0, s, e.who)


def warm(si, stop=lambda: False):
    """Prepare every net of the scene for the ray ahead of time (a review, a live review: the first pick in the harbor
    built them all at once – 3.3 s frozen, Felix 05.12.). Safe in a thread of its own: it only fills the derived cache,
    the first one to finish keeps it; stop() -> True ends it early."""
    for e in list(si.entries):
        bundle = _net_bundle(e.o, si.switches, si.nets)
        for j in range(len(bundle.nets)):
            if stop():
                return
            bundle.triangles(j)
            time.sleep(0.002)  # (in a thread: the window keeps its share of the time)


def surface_at_ray(si, projection, x, y, only=None, copies=None, parts=None):
    """The frontmost surface (or mesh) under the image point -> hit or None."""
    u, r = projection.ray(x, y)
    return ray_hit(si, u, r, only, copies, parts)


def plane_at_ray(si, projection, x, y, endless=False):
    """The frontmost shown drawing plane under the image point, within its rectangle (endless: everywhere)."""
    u, r = projection.ray(x, y)
    best = None
    for pid in si.switches.planes:
        o = si.scene.objects.get(pid)
        if o is None or o.kind != "plane":
            continue
        q, a = o.transform.axes, o.transform.a
        n = np.cross(q[:, 0], q[:, 1])
        denominator = float(r @ n)
        if abs(denominator) < 1e-6:
            continue
        s = float((o.transform.t - u) @ n) / denominator
        if s <= 0 or (best is not None and s >= best.depth):
            continue
        p = u + s * r
        d = p - o.transform.t
        if not endless and (abs(d @ q[:, 0]) > float(o.settings.get("size_u", 10.0)) * np.linalg.norm(a[:, 0]) / 2
                           or abs(d @ q[:, 1]) > float(o.settings.get("size_v", 10.0)) * abs(float(a[:, 1] @ q[:, 1])) / 2):
            continue
        best = Hit("plane", o.id, None, 0, p, 0.0, s)
    return best


# ------------------------------------------------------------------------------------------------ Frame

def rays_visible(si, projection, play):
    """Check function for the box selection without a graphics card: which world points lie (at their image point) no
    more than play behind the frontmost surface? One view ray per point – for few points (tests, small boxes); the
    display hands in its depth image instead."""
    def visible(xy, points):
        out = np.ones(len(points), bool)
        for k, (q, p) in enumerate(zip(xy, points)):
            u, r = projection.ray(float(q[0]), float(q[1]))
            front = ray_hit(si, u, r)
            out[k] = front is None or front.depth >= float((p - u) @ r) - play
        return out
    return visible


def _in_rectangle(a, b, x0, y0, x1, y1):
    """Does the segment a-b (in the image, (N, 2)) intersect the rectangle? -> (hits (N,), parameter of the middle of the
    part in the rectangle (N,))."""
    d = b - a
    t0, t1 = np.zeros(len(a)), np.ones(len(a))
    hits = np.ones(len(a), bool)
    with np.errstate(divide="ignore", invalid="ignore"):
        for p, q in ((-d[:, 0], a[:, 0] - x0), (d[:, 0], x1 - a[:, 0]), (-d[:, 1], a[:, 1] - y0), (d[:, 1], y1 - a[:, 1])):
            null = p == 0
            hits &= ~(null & (q < 0))
            rr = q / np.where(null, 1.0, p)
            t0 = np.where(~null & (p < 0), np.maximum(t0, rr), t0)
            t1 = np.where(~null & (p > 0), np.minimum(t1, rr), t1)
    return hits & (t0 <= t1), (t0 + t1) / 2


def lines_in_frame(si, projection, frame, only=None, through=False, visible=None, play=0.0):
    """Lines that touch the rectangle frame = (x0, y0, x1, y1) in the image -> [(object id, line id, pieces in the
    frame (ascending))]. through=False: only lines that are not occluded at at least one checked position –
    visible(image points (N, 2), world points (N, 3)) -> (N,) bool decides that (default: one view ray per position)."""
    x0, y0, x1, y1 = frame
    sw, finds, samples_xy, samples_p, samples_find = si.switches, [], [], [], []
    for i in _in_image(si, projection, x0, y0, x1, y1):
        e = si.entries[i]
        if not _fits(e, only, False):
            continue
        geo = e.o.geo
        st = _shown(geo, sw)[0]
        if st is None:
            continue
        m, v = projection.with_(e.a, e.t)
        xy, ok, _ = projection.image_from(geo.P @ m.T + v)
        okst = ok[st.a] & ok[st.b]
        a, b = np.where(okst[:, None], xy[st.a], 0.0), np.where(okst[:, None], xy[st.b], 0.0)
        hits, tm = _in_rectangle(a, b, x0, y0, x1, y1)
        idx = np.flatnonzero(hits & okst)
        if len(idx) and e.half:
            idx = idx[_half_ok(e, geo.P[st.a[idx]] + (geo.P[st.b[idx]] - geo.P[st.a[idx]]) * tm[idx, None])]
        if not len(idx):
            continue
        lines, start = np.unique(st.line[idx], return_index=True)  # (the pieces of a line stand together)
        for li, s0, s1 in zip(lines, start, list(start[1:]) + [len(idx)]):
            part = idx[s0:s1]
            finds.append((e.o.id, geo.lines[int(li)].id, np.sort(st.position[part])))
            if not through:
                choice = part[np.linspace(0, len(part) - 1, min(len(part), SAMPLES)).astype(int)]
                local = geo.P[st.a[choice]] + (geo.P[st.b[choice]] - geo.P[st.a[choice]]) * tm[choice, None]
                samples_p.append(local @ e.a.T + e.t)
                samples_xy.append(a[choice] + (b[choice] - a[choice]) * tm[choice, None])
                samples_find.append(np.full(len(choice), len(finds) - 1))
    if through or not finds:
        return finds
    xy, p, to = np.vstack(samples_xy), np.vstack(samples_p), np.concatenate(samples_find)
    free = (visible or rays_visible(si, projection, play))(xy, p)
    shows = np.zeros(len(finds), bool)
    shows[to[np.asarray(free, bool)]] = True
    return [f for f, z in zip(finds, shows) if z]


def points_in_frame(si, projection, frame, only=None, through=False, visible=None, play=0.0):
    """Nodes in the rectangle -> [(object id, line id, position)]; occluded ones only with through (x-ray)."""
    x0, y0, x1, y1 = frame
    sw, finds, xys, pts = si.switches, [], [], []
    for i in _in_image(si, projection, x0, y0, x1, y1):
        e = si.entries[i]
        if not _fits(e, only, False):
            continue
        geo = e.o.geo
        kn = node(geo, sw)
        if kn is None:
            continue
        m, v = projection.with_(e.a, e.t)
        xy, ok, _ = projection.image_from(geo.P[kn.row] @ m.T + v)
        with np.errstate(invalid="ignore"):
            inside = ok & (xy[:, 0] >= x0) & (xy[:, 0] <= x1) & (xy[:, 1] >= y0) & (xy[:, 1] <= y1)
        idx = np.flatnonzero(inside)
        if len(idx) and e.half:
            idx = idx[_half_ok(e, geo.P[kn.row[idx]])]
        if not len(idx):
            continue
        finds += [(e.o.id, geo.lines[int(kn.line[j])].id, int(kn.position[j])) for j in idx]
        xys.append(xy[idx])
        pts.append(geo.P[kn.row[idx]] @ e.a.T + e.t)
    if through or not finds:
        return finds
    free = (visible or rays_visible(si, projection, play))(np.vstack(xys), np.vstack(pts))
    return [f for f, z in zip(finds, free) if z]


# ------------------------------------------------------------------------------------------------ Point marks

def marks(o, sw):
    """The points of a line object that are shown as marks in point and edge mode -> (rows of the connected points,
    rows of the open line ends). Connected is every point where it continues: shared points of several lines and
    nodes in the middle of a line – only free line ends are open. Derived on the lines part (who hangs on what): a
    drag that offsets points asks nothing anew – where the marks stand is told by the point table (Object.world)."""
    def compute():
        lines = o.geo.lines
        user = lines.user()
        fixed_, free, seen = [], [], set()
        for ln in lines:
            if len(ln.idx) < 2 or not _line_shown(ln, sw):
                continue
            ks = list(node_from(ln))
            last = len(ln.idx) - 1
            if ln.closed:
                ks = [k for k in ks if k != last]  # the seam only once
            for k in ks:
                row = int(ln.idx[k])
                if len(user[row]) <= 1 and k in (0, last) and not ln.closed:
                    free.append(row)
                elif row not in seen:
                    seen.add(row)
                    fixed_.append(row)
        return np.array(fixed_, np.intp), np.array(free, np.intp)
    return model.derived(o, ("marken", sw.lines, sw.brush), (o.geo.lines,), compute)


# ------------------------------------------------------------------------------------------------ Checking references

def line_shown(si, oid, lid):
    """Does the line (or paint stroke) lid exist in object oid, and is it visible? Costs a look into the
    block's directory – not the size of the scene."""
    if not si.shows(oid):
        return False
    o = si.scene.objects[oid]
    if o.kind != "lines":
        return False
    ln = o.geo.line(lid)
    if ln is not None:
        return _line_shown(ln, si.switches)
    return any(s.id == lid for s in o.paint)


def point_valid(si, oid, lid, position):
    """Is (line, position) a node of a shown line?"""
    if not line_shown(si, oid, lid):
        return False
    ln = si.scene.objects[oid].geo.line(lid)
    return ln is not None and position in node_from(ln)


def piece_valid(si, oid, lid, a, b):
    """Is (a, b) an edge of a shown line – the piece between two neighbouring nodes?"""
    if not line_shown(si, oid, lid):
        return False
    ln = si.scene.objects[oid].geo.line(lid)
    if ln is None:
        return False
    ks = node_from(ln)
    return a in ks and ks.index(a) + 1 < len(ks) and ks[ks.index(a) + 1] == b
