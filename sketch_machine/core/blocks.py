"""The immutable data blocks of the core model: read-only arrays, derived values, Transform, the geometry block
(Geo, Line, Lines), surfaces and paint strokes, and the per-surface bookkeeping (result, frozen state, change).
Re-exported by model.py – callers keep writing model.X."""
import collections
import types
from dataclasses import dataclass, field, replace

import numpy as np

COUNTER = collections.Counter()  # for measuring in tests only: how often something derived was actually computed


def readonly(a, dtype=float):
    """Field read-only and owned: fields are replaced, never changed. Everything that is still writable or merely a view
    onto foreign memory is copied (audit A6: a read-only view onto a writable field changed with its origin; a field from
    the file held the whole file buffer)."""
    a = np.asarray(a, dtype)
    if a.flags.writeable or not a.flags.owndata:
        a = a.copy()
        a.setflags(write=False)
    return a


def readonly_tree(v):
    """Make the fields in a tree of dictionaries/lists read-only (data of a record)."""
    if isinstance(v, np.ndarray):
        return readonly(v, v.dtype)
    if hasattr(v, "items"):
        return types.MappingProxyType({k: readonly_tree(x) for k, x in v.items()})
    if isinstance(v, (list, tuple)):
        return tuple(readonly_tree(x) for x in v)
    return v


def raw(v):
    """Inverse of readonly_tree: settings of the core (read-only) as ordinary dictionaries and lists - for readers who
    pass them on (brief, dialogs); fields stay as they are."""
    if hasattr(v, "items"):
        return {k: raw(x) for k, x in v.items()}
    if isinstance(v, (tuple, list)):
        return [raw(x) for x in v]
    return v


def readonly_dict(d):
    """Dictionary of a record: read-only (audit A6: whoever changed it in place bypassed the write function, counter
    and undo)."""
    return d if isinstance(d, types.MappingProxyType) else types.MappingProxyType(dict(d))


def derived(holder, name, sources, compute):
    """Derived value on the holder: valid as long as it was computed from exactly these sources (the same objects).
    The sources are held on to - compared by "is the same object", never by memory addresses."""
    cache = holder.__dict__.setdefault("_abg", {})
    hit = cache.get(name)
    if hit is not None and len(hit[0]) == len(sources) and all(a is b for a, b in zip(hit[0], sources)):
        return hit[1]
    COUNTER[name] += 1
    value = compute()
    cache[name] = (tuple(sources), value)
    return value


def derived_per(holder, name, sources, compute):
    """Like derived, for many holders with the same sources in ONE computation: compute(holders whose value for these
    sources is missing) -> their values in the same order. Each holder keeps its value as with derived (the same
    field, as long as the sources are the same). -> values of all holders"""
    sources = tuple(sources)
    valid = lambda t: (hit := t.__dict__.get("_abg", {}).get(name)) is not None and len(hit[0]) == len(sources) and         all(a is b for a, b in zip(hit[0], sources))
    missing = [t for t in holder if not valid(t)]
    if missing:
        COUNTER[name] += len(missing)
        for t, value in zip(missing, compute(missing)):
            t.__dict__.setdefault("_abg", {})[name] = (sources, value)
    return [t.__dict__["_abg"][name][1] for t in holder]


# ------------------------------------------------------------------------------------------------ Transform

@dataclass(frozen=True, eq=False)
class Transform:
    """Transform of an object: world point = a @ local + t. Immutable. It is the ONE place of an object - of any kind:
    line object, null (group, symmetry, array, instance), drawing plane, imported mesh. a is a general invertible 3x3
    matrix: rotation AND size (also non-uniform, also mirrored). Moving, rotating and scaling a whole object means:
    replace the transform (`then`) - nothing else (Felix 28.11.: size sits on the transform, as in Blender). What
    follows from it is derived: the stroke width in the world (width x size), normals (direction), the axis cross for
    the gizmo (axes)."""
    a: np.ndarray
    t: np.ndarray

    def __post_init__(self):
        object.__setattr__(self, "a", readonly(np.asarray(self.a, float).reshape(3, 3)))
        object.__setattr__(self, "t", readonly(np.asarray(self.t, float).reshape(3)))

    def world(self, p):
        return np.asarray(p, float) @ self.a.T + self.t

    def local(self, p):
        return (np.asarray(p, float) - self.t) @ self.inv.T

    def then(self, a, t):
        """This transform, then the movement x -> a @ x + t (in the world)."""
        a = np.asarray(a, float)
        return Transform(a @ self.a, a @ self.t + np.asarray(t, float))

    @property
    def inv(self):
        """a^-1 (derived). A transform is always invertible - Scene.write rejects a flattened one."""
        return derived(self, "inv", (self,), lambda: readonly(np.linalg.inv(self.a)))

    @property
    def size(self):
        """The mean size of the transform (cube root of |det a|): factor of the stroke widths in the world."""
        return derived(self, "groesse", (self,), lambda: float(np.cbrt(abs(np.linalg.det(self.a)))))

    @property
    def axes(self):
        """Axis cross of the transform without size: columns orthogonal and of length 1, as close to the columns of a as
        possible (first column keeps its direction). For the gizmo and everything that needs a direction."""
        return derived(self, "axes", (self,), lambda: readonly(right_angled(self.a)))

    def matrix(self):
        """4x4 local -> world."""
        m = np.eye(4)
        m[:3, :3], m[:3, 3] = self.a, self.t
        return m

    def direction(self, n):
        """Normals (N, 3) local -> world: with the inverse transpose, length as before (a stretched surface is the
        stretched image of the old one - its normals tilt accordingly)."""
        n = np.asarray(n, float)
        out = n @ self.inv
        return out * (np.linalg.norm(n, axis=-1, keepdims=True) / np.maximum(np.linalg.norm(out, axis=-1, keepdims=True), 1e-300))


def right_angled(a):
    """Columns of a made orthogonal and set to length 1 (Gram-Schmidt in column order; the handedness of a is kept:
    a mirrored transform has a mirrored axis cross)."""
    q, r = np.linalg.qr(np.asarray(a, float))
    return q * np.where(np.diag(r) < 0, -1.0, 1.0)


ONE = Transform(np.eye(3), np.zeros(3))


# ------------------------------------------------------------------------------------------------ geometry block

@dataclass(frozen=True, eq=False)
class Line:
    """A line: sequence of row numbers of the point table of its object. Closed means: first and last position name
    the same row (the seam is structure, not a duplicate point)."""
    id: int
    idx: np.ndarray  # (n,) int32: rows in Geo.P
    width: np.ndarray  # (n,) stroke width per position
    node: tuple = ()  # positions that are nodes (ends, corners, inserted points)
    # (surface id, uv (n, 2)[, on (n,) bool]): the line lies on a surface of its object and shapes it - uv is
    # its place in the surface parameter, on (only where needed) says which of its points rest on it at all
    on_surface: tuple | None = None
    data: dict = field(default_factory=dict)  # style, colour, hidden, created, drawing plane/mesh (plane) ...

    def __post_init__(self):
        object.__setattr__(self, "data", readonly_tree(dict(self.data)))  # (deep, like Surface and Stroke)
        object.__setattr__(self, "idx", readonly(self.idx, np.int32))
        object.__setattr__(self, "width", readonly(self.width))
        object.__setattr__(self, "node", tuple(int(k) for k in self.node))
        if self.on_surface is not None:
            object.__setattr__(self, "on_surface", (int(self.on_surface[0]), readonly(self.on_surface[1]),
                                             *((readonly(self.on_surface[2], bool),) if len(self.on_surface) > 2 and self.on_surface[2] is not None else ())))

    @property
    def closed(self):
        return len(self.idx) > 2 and self.idx[0] == self.idx[-1]


def with_width(part, width):
    """A line or paint stroke with other widths - everything else the SAME objects (rows, nodes, binding, points,
    data). A width is not a shape: what is derived of the part carries over (its points relative to the object, in the
    world, on its surface, the normals of the display) - the display then sees the same points and uploads only the
    widths. Rule for derived values of a part: whoever reads its width names the width among the sources (derived
    then computes anew)."""
    width = readonly(width)
    assert width.shape == part.width.shape, "with_width: one width per position"
    new = object.__new__(type(part))
    d = new.__dict__
    d.update(part.__dict__)
    d["width"] = width
    if "_abg" in d:
        d["_abg"] = dict(d["_abg"])
    return new


def only_widths(a, b):
    """Do a and b differ at most in widths? Two lines or two paint strokes (with_width), two geometry blocks (the same
    points, lines of the same form: Lines.with_widths) or two sequences of them (a paint layer). Everything but the
    widths compared by identity - what the display built from them (points, normals) still holds."""
    if a is b:
        return True
    if type(a) is not type(b):
        return False
    if isinstance(a, Line):
        return a.id == b.id and a.idx is b.idx and a.node is b.node and a.on_surface is b.on_surface and a.data is b.data
    if isinstance(a, Stroke):
        return a.id == b.id and a.points is b.points and a.on_surface is b.on_surface and a.data is b.data
    if isinstance(a, Geo):
        return a.P is b.P and a.A is b.A and a.net is b.net and a.lines.form() is b.lines.form()
    if isinstance(a, tuple):
        return len(a) == len(b) and all(only_widths(x, y) for x, y in zip(a, b))
    return False


class Lines(tuple):
    """The lines of a geometry block - a part of its own, immutable: the tuple of lines, and derived from it everything
    that depends ONLY on the lines and not on the locations of the points: who hangs on which row (user), the
    directory by identifier (line), who lies on which surface (on_surface), at which rows nodes sit (node_at). A block with
    displaced points (offset) carries on the SAME part - a drag that only displaces points rebuilds none of it
    (review R, C1: previously this hung on the block and was rebuilt in loops over every position of the object on
    every write).
    A part whose lines differ from another only in their widths (with_widths) has the same FORM: the same rows, nodes,
    bindings and data - it carries on everything derived here that names no line object (users, numbers, nodes, inputs of
    the surfaces), and a change between the two moves no point and hangs nothing anew (change, touched)."""

    _WIDTH_FREE = ("nutzer", "zahl", "knoten_an")  # derived from the lines part alone, without naming a line object

    def line(self, lid):
        return derived(self, "verzeichnis", (self,), lambda: {ln.id: ln for ln in self}).get(lid)

    def form(self):
        """The lines part this one differs from at most in widths (itself if it was not made by with_widths)."""
        return self.__dict__.get("_form", self)

    def with_widths(self, lines):
        """The lines part with these lines - each the same line as here or the same with other widths (with_width).
        It keeps the form of this part and carries on what is derived of it and independent of widths."""
        new = Lines(lines)
        assert len(new) == len(self) and all(only_widths(a, b) for a, b in zip(new, self))
        d, old = new.__dict__, self.__dict__
        d["_form"] = self.form()
        cache = old.get("_abg", {})
        d["_abg"] = {name: ((new,), cache[name][1]) for name in self._WIDTH_FREE
                     if name in cache and len(cache[name][0]) == 1 and cache[name][0][0] is self}
        if "_eingaben" in old:
            d["_eingaben"] = dict(old["_eingaben"])
        return new

    def user(self):
        """Per row: [(line id, position)] - who hangs on this point?"""
        def compute():
            out = [[] for _ in range(1 + max((int(ln.idx.max()) for ln in self), default=-1))]
            for ln in self:
                last = len(ln.idx) - 1
                for k, row in enumerate(ln.idx.tolist()):
                    if k == last and ln.closed:
                        continue  # the seam counts once
                    out[row].append((ln.id, k))
            return out
        return derived(self, "nutzer", (self,), compute)

    def number(self):
        """Per row: how many distinct lines hang on it (N,)."""
        return derived(self, "zahl", (self,),
                          lambda: readonly(np.array([len({lid for lid, _ in u}) for u in self.user()], np.int32), np.int32))

    def on_surface(self, fid):
        """Lines that lie on surface fid."""
        def compute():
            out = {}
            for ln in self:
                if ln.on_surface is not None:
                    out.setdefault(ln.on_surface[0], []).append(ln)
            return out
        return derived(self, "on_surface", (self,), compute).get(fid, [])

    def node_at(self):
        """{row: [(line id, node position)]} - which nodes of which lines are the same point."""
        def compute():
            out = {}
            for ln in self:
                for k in ln.node:
                    out.setdefault(int(ln.idx[k]), []).append((ln.id, k))
            return out
        return derived(self, "knoten_an", (self,), compute)

    def inputs(self, fl):
        """What surface fl depends on in this lines part -> (rows of its shape lines (K,), rows of them including
        neighbours (M,), identifiers of all lines it depends on).
        ONE rule: input is whatever goes into the computation of its shape. Which lines those are is told by its kind
        (KINDS[kind].shapes: the lines of its definition if the shape can be computed from them - if one is missing, the
        kind keeps the last shape, and its position determines nothing any more - and which lines on it shape it);
        a frozen surface computes nothing (result) - no line shapes it. At the rows of the shape lines, both where the
        point lies AND who hangs on it count. NEIGHBOURS are lines that hang on a node of a line ON it: their kink there
        determines the hardness with which this line shapes the surface (components.crease_along - the only place where a
        kind reads the position of foreign lines; second audit, S2). At their rows only where the point lies counts. The
        kink at a node of the border enters no shape: a line that merely touches the border is not a neighbour (harbour,
        silo: 4 of 7 surfaces were thus followed without change in the edge run).
        The identifiers (border, where there is one, and the lines on it) name the definition, even if it currently
        determines no shape: if one is added or removed, the surface is touched (touched); the same identifiers are
        selected, copied and moved with the surface. Derived, hangs on the lines part."""
        border_shape, on_shape = ((), ()) if frozen(fl) else KINDS[fl.kind].shapes(fl, self)
        tab = self.__dict__.setdefault("_eingaben", {})
        key = (fl.id, fl.border, tuple(border_shape), tuple(on_shape))
        hit = tab.get(key)
        if hit is None:
            COUNTER["eingaben"] += 1
            border = [i for e in fl.border for i in (e if isinstance(e, tuple) else (e,))]
            on_surface = list(self.on_surface(fl.id))
            ids = frozenset([i for i in border if self.line(i) is not None] + [ln.id for ln in on_surface])
            shaping = [self.line(i) for i in on_shape]
            shape = [self.line(i) for i in border_shape] + shaping
            users = self.node_at()
            neighbors = {lid for ln in shaping for k in ln.node for lid, _k in users[int(ln.idx[k])]} - {ln.id for ln in shape}
            own = np.unique(np.concatenate([ln.idx for ln in shape])) if shape else np.zeros(0, np.intp)
            all_items = np.unique(np.concatenate([own] + [self.line(lid).idx for lid in neighbors])) if neighbors else own
            hit = tab[key] = (readonly(own, np.intp), readonly(all_items, np.intp), ids)
        return hit


@dataclass(frozen=True, eq=False)
class Geo:
    """Geometry block of an object: the point table (relative to the object, every point exactly once) and the lines
    (a part of its own: Lines). Connected means: two lines name the same row. Immutable - every operation returns a
    new block; if it only changes locations, the new block carries the same lines part.
    Row numbers are not identifiers: they only apply within one block. Outward one refers to
    (line id, position)."""
    P: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    lines: tuple = ()
    # Point attributes as columns of the point table: (N, 5) rotation (quaternion w, x, y, z) and size per point - or
    # None as long as no point has one (then NEUTRAL applies to all)
    A: np.ndarray | None = None
    # Object of kind "mesh" (imported geometry): its triangles as an immutable block relative to the object
    # (geometry.Geometry) - None: no mesh, or its file could not be loaded. Not stored in the file of the
    # scene: there it says where it comes from (once: path, prim); core/nets.loaded loads it on opening.
    net: object = None

    def __post_init__(self):
        P = np.asarray(self.P, float)
        # (a block that takes over the point table of another keeps the same field: reshape only where needed)
        object.__setattr__(self, "P", readonly(P if P.ndim == 2 and P.shape[1] == 3 else P.reshape(-1, 3)))
        if type(self.lines) is not Lines:
            object.__setattr__(self, "lines", Lines(self.lines))
        if self.A is not None:
            a = np.asarray(self.A, float).reshape(-1, 5)
            assert len(a) == len(self.P), "point attributes: one row per point"
            object.__setattr__(self, "A", None if (a == NEUTRAL).all() else readonly(a))

    def attribute(self, row):
        """(qw, qx, qy, qz, size) of the point."""
        return NEUTRAL if self.A is None else tuple(float(x) for x in self.A[row])

    def line(self, lid):
        return self.lines.line(lid)

    def points(self, line):
        """Points of a line (relative to the object) - a read view."""
        return self.P[line.idx]

    def user(self):
        """Per row: [(line id, position)] - who hangs on this point? (hangs on the lines part)"""
        return self.lines.user()

    def on_surface(self, fid):
        """Lines that lie on surface fid (hangs on the lines part)."""
        return self.lines.on_surface(fid)

    def check(self, strict=False):
        """Consistency of the block (tests): every row is used, every index points into the table, ids unique;
        per line: widths and nodes fit its positions, a binding is consistent in itself.
        strict: additionally no piece of length zero - two consecutive positions never name the same row
        (audit A9). No operation of the core produces such a thing; converted old scenes can bring it along (in
        the harbour scene 40 of 7,002 lines, among them lines of two positions at the same point) - hence not always."""
        used = np.zeros(len(self.P), bool)
        assert self.A is None or len(self.A) == len(self.P), "point attributes: one row per point"
        for ln in self.lines:
            assert len(ln.idx) >= 2 and len(ln.idx) == len(ln.width), f"line {ln.id}: lengths differ"
            assert ln.idx.min() >= 0 and ln.idx.max() < len(self.P), f"line {ln.id}: index outside the table"
            assert all(0 <= k < len(ln.idx) for k in ln.node), f"line {ln.id}: node outside the line"
            assert len(set(ln.node)) == len(ln.node), f"Linie {ln.id}: Knoten doppelt"
            assert not strict or (ln.idx[1:] != ln.idx[:-1]).all(), \
                f"line {ln.id}: piece of length zero (same row twice in a row)"
            if ln.on_surface is not None and len(ln.on_surface) > 2:
                assert len(ln.on_surface[2]) == len(ln.on_surface[1]), f"line {ln.id}: binding – uv and \"lies on\" differ in length"
            used[ln.idx] = True
        assert used.all(), "point table has rows that no line uses"
        if strict:  # a connection is a node (with_junction)
            number = self.lines.number()
            for ln in self.lines:
                loose = [k for k in range(1, len(ln.idx) - 1) if number[ln.idx[k]] > 1 and k not in ln.node]
                assert not loose, f"line {ln.id}: another line is attached at {loose[:5]}, but they are not nodes"
        assert len({ln.id for ln in self.lines}) == len(self.lines), "Linien-ids doppelt"
        return True


NEUTRAL = (1.0, 0.0, 0.0, 0.0, 1.0)


def _with_rows(A, n):
    """Extend attribute columns by n neutral rows."""
    return None if A is None else np.vstack([A, np.tile(NEUTRAL, (n, 1))])


def _densified(P, lines, A=None):
    """Remove unused rows, renumber lines -> Geo. (Rows in the order of the table.)"""
    used = np.zeros(len(P), bool)
    for ln in lines:
        used[ln.idx] = True
    if used.all():
        return Geo(P, lines, A)
    new = np.cumsum(used) - 1
    return Geo(P[used], tuple(replace(ln, idx=new[ln.idx]) for ln in lines), None if A is None else A[used])


def with_attribute(geo, row, value):
    """Set rotation/size of a point (NEUTRAL: reset)."""
    A = np.tile(NEUTRAL, (len(geo.P), 1)) if geo.A is None else geo.A.copy()
    A[row] = value
    return Geo(geo.P, geo.lines, A)


def with_line(geo, lid, points, width=0.02, node=None, users=None, on_surface=None, data=None):
    """New line. an: {position: row} - these positions take over an existing point (snapping: connected from the
    start; the position becomes a node on both lines). If first and last point coincide, the line is closed (one row for both)."""
    assert geo.line(lid) is None, f"line id {lid} already exists"
    pts = np.asarray(points, float).reshape(-1, 3)
    n = len(pts)
    users = dict(users or {})
    if n > 2 and np.array_equal(pts[0], pts[-1]) and (n - 1) not in users:
        users[n - 1] = users.get(0, "seam")
    idx = np.empty(n, np.int32)
    new_items = []
    for k in range(n):
        if k in users and users[k] != "seam":
            idx[k] = users[k]
        elif k in users:
            idx[k] = idx[0]
        else:
            idx[k] = len(geo.P) + len(new_items)
            new_items.append(pts[k])
    P = np.vstack([geo.P, np.array(new_items).reshape(-1, 3)])
    b = np.full(n, float(width)) if np.ndim(width) == 0 else np.asarray(width, float)
    kn = tuple(sorted(set(node if node is not None else (0, n - 1))))
    lines = geo.lines + (Line(lid, idx, b, kn, on_surface, data or {}),)
    foreign = [z for z in users.values() if z != "seam"]
    if foreign:  # connected: the connection is a node on both lines
        lines = with_junction(lines, foreign)
    return Geo(P, lines, _with_rows(geo.A, len(new_items)))


def without_line(geo, lid):
    assert geo.line(lid) is not None
    return _densified(geo.P, tuple(ln for ln in geo.lines if ln.id != lid), geo.A)


def offset(geo, rows, points):
    """Deform: rows of the point table get new locations. All lines that name these rows go along -
    there is nothing to reconcile."""
    P = geo.P.copy()
    P[np.asarray(rows, int)] = np.asarray(points, float).reshape(-1, 3)
    return Geo(P, geo.lines, geo.A)


def connected(geo, stays, goes):
    """Connect = merge rows: everything that names row `goes` (one row or several) afterwards names row
    `stays` (its location applies). Within ONE line (audit A9), decided as in the old program:
      - connecting its two ends closes it (there: ends at the same point) - explicitly, with one row at the
        seam; it can be opened again with `opened`;
      - connecting two neighbouring positions makes ONE position of both (no piece of length zero); width, node
        and binding go along;
      - if only one point of the line would remain, nothing is connected (ValueError) - a line has at least two."""
    gone = {int(g) for g in (goes if np.ndim(goes) else [goes])} - {int(stays)}
    if not gone:
        return geo
    remap = np.arange(len(geo.P))
    remap[sorted(gone)] = stays
    lines = tuple(_without_null_pieces(replace(ln, idx=remap[ln.idx])) if np.isin(ln.idx, sorted(gone)).any() else ln
                   for ln in geo.lines)
    lines = with_junction(lines, [int(stays)])
    return _densified(geo.P, lines, geo.A)  # (the attribute of the point that stays applies)


def with_junction(lines, rows):
    """A connection is a node: if more than one line hangs on one of the rows, the position is a node on EVERY one
    of these lines (review R, A9: otherwise selection, snapping and dragging would not see the connection - they only
    know nodes). The rule applies in the whole core (check(strict)); whoever merges rows calls this.
    -> the lines (the same ones where there was nothing to do)"""
    rows = np.asarray(sorted(set(int(z) for z in rows)), np.int64)
    hit = [(ln, np.flatnonzero(np.isin(ln.idx, rows))) for ln in lines]
    users = {}
    for ln, ks in hit:
        for z in set(ln.idx[ks].tolist()):
            users.setdefault(z, set()).add(ln.id)
    out = []
    for ln, ks in hit:
        new = {int(k) for k in ks if len(users[int(ln.idx[k])]) > 1 and 0 < k < len(ln.idx) - 1} - set(ln.node)
        out.append(replace(ln, node=tuple(sorted(set(ln.node) | new))) if new else ln)
    return tuple(out) if any(a is not b for a, b in zip(out, lines)) else lines


def _without_null_pieces(ln):
    """If two consecutive positions name the same row, one position remains; width, node and binding of the
    line go along (the first of the two applies)."""
    n = len(ln.idx)
    stays = np.concatenate([[True], ln.idx[1:] != ln.idx[:-1]])
    if stays.all():
        return ln
    if int(stays.sum()) < 2:
        raise ValueError(f"Linie {ln.id} fiele auf einen Punkt zusammen")
    new = np.cumsum(stays) - 1
    on_surface = ln.on_surface
    if on_surface is not None and len(on_surface[1]) == n:
        on_surface = (on_surface[0], on_surface[1][stays]) + ((on_surface[2][stays],) if len(on_surface) > 2 else ())
    return replace(ln, idx=ln.idx[stays], width=ln.width[stays], node=tuple(sorted({int(new[k]) for k in ln.node})),
                   on_surface=on_surface)


def opened(geo, lid):
    """Open a closed line: its end gets a point of its own at the location of the seam; the start (and whoever else
    hangs on the seam) keeps the old one. An open line stays as it is."""
    ln = geo.line(lid)
    if not ln.closed:
        return geo
    row = int(ln.idx[0])
    idx = ln.idx.copy()
    idx[-1] = len(geo.P)
    A = None if geo.A is None else np.vstack([geo.A, geo.A[row:row + 1]])
    kn = tuple(sorted(set(ln.node) | {0, len(idx) - 1}))
    return Geo(np.vstack([geo.P, geo.P[row:row + 1]]),
               tuple(replace(x, idx=idx, node=kn) if x.id == lid else x for x in geo.lines), A)


def separated(geo, lid, position):
    """Separate = duplicate row: the line gets its own point at the same location at this position; all others
    keep the old one. (Closed line at the seam: both ends take the new one.) If nobody else hangs on the
    point, the block stays the same."""
    ln = geo.line(lid)
    row = int(ln.idx[position])
    positions = [k for k in range(len(ln.idx)) if ln.idx[k] == row] if ln.closed and position in (0, len(ln.idx) - 1) \
        else [position]
    other = [(i, k) for i, k in geo.user()[row] if not (i == lid and k in positions)]
    if not other:
        return geo
    idx = ln.idx.copy()
    idx[positions] = len(geo.P)
    P = np.vstack([geo.P, geo.P[row:row + 1]])
    A = None if geo.A is None else np.vstack([geo.A, geo.A[row:row + 1]])  # rotation and size go along
    return Geo(P, tuple(replace(x, idx=idx) if x.id == lid else x for x in geo.lines), A)


def row_from(geo, lid, position):
    return int(geo.line(lid).idx[position])


# ------------------------------------------------------------------------------------------------ surfaces

@dataclass(frozen=True, eq=False)
class Surface:
    """Surface as a record of its object: the definition (which lines, which settings) and what cannot be
    computed (`data`: per surface kind). The grid is NOT here - it is derived (Flächenart.grid)."""
    id: int
    kind: str
    name: str
    border: tuple  # line ids of the own object
    data: dict = field(default_factory=dict)  # definition and non-computable data of the kind (never changed in place)
    settings: dict = field(default_factory=dict)  # material, tint, opacity ...

    def __post_init__(self):
        object.__setattr__(self, "border", tuple(tuple(int(i) for i in e) if isinstance(e, (tuple, list)) else int(e)
                                               for e in self.border))
        object.__setattr__(self, "data", readonly_tree(dict(self.data)))  # (deep: data["net"] too is read-only)
        object.__setattr__(self, "settings", readonly_tree(dict(self.settings)))


@dataclass(frozen=True, eq=False)
class Stroke:
    """A paint stroke of the paint layer of an object. If it lies on a surface of the object, only its place in the
    surface parameter is stored here (on_surface = (surface id, uv)) - its points are derived and follow the surface by
    themselves (Object.stroke_points). Otherwise (free, on a drawing plane, on an imported mesh) it carries its points
    relative to the object."""
    id: int
    width: np.ndarray
    on_surface: tuple | None = None
    points: np.ndarray | None = None
    data: dict = field(default_factory=dict)  # style, colour, order (seq), frame (frame), plane, raise, normals

    def __post_init__(self):
        object.__setattr__(self, "width", readonly(self.width))
        if self.on_surface is not None:
            object.__setattr__(self, "on_surface", (int(self.on_surface[0]), readonly(self.on_surface[1])))
        if self.points is not None:
            object.__setattr__(self, "points", readonly(np.asarray(self.points, float).reshape(-1, 3)))
        object.__setattr__(self, "data", readonly_tree(dict(self.data)))


# Surface kind -> module; registers itself. Each kind brings along: compute(fl, geo) -> result or None (a pure
# function), follow(fl, geo, prior) -> (record, geometry, rebinding of the painting or None), evaluate(fl, geo,
# uv) and data_from(data from the file).
KINDS = {}


class Result(types.SimpleNamespace):
    """The computation result of a surface on a geometry block - ONE per surface and block: .shape (the grid or
    the net relative to the object) and everything the kind learns in the same computation and that someone else would
    otherwise have to compute a second time (hardness of the net lines for the display, the curves of the net for the
    next follow, the cage of the fill surface for the painting). Derived: never in the file, no behaviour hangs on it."""


def result(fl, geo):
    """The ONE computation result of the surface on this block - or None if no shape can be computed from the lines.
    It hangs on the block (one entry per surface, valid for exactly this record): the same block means "still valid" -
    after moving the object (new transform, same block) nothing is asked; a new block gets the results of the surfaces
    that the write did not touch from the one before (Scene.write). All read this one: the grid, the display
    (hardness), the painting, the next follow. Undo resets the block - its results are still on it.
    A frozen surface (data["frozen"]) computes nothing: its result is its held shape, one per
    record - the same on every block."""
    fz = fl.data.get("frozen")
    if fz is not None:
        return derived(fl, "frozen", (fl.data,), lambda: _frozen(fl, fz))
    tab = geo.__dict__.setdefault("_ergebnisse", {})
    hit = tab.get(fl.id)
    if hit is None or hit[0] is not fl:
        if hit is not None and same_inputs(hit[0], fl):  # only renamed, material, visibility ...: valid
            hit = tab[fl.id] = (fl, hit[1])
        else:
            COUNTER["gitter"] += 1
            hit = tab[fl.id] = (fl, KINDS[fl.kind].compute(fl, geo))
    return hit[1]


# Frozen (helper surface, core/rebuild.py): data["frozen"] = {"shape": the shape at freezing time in the form
# of its kind (curve surface, loft: grid (r, m, 3); fill surface: (points, triangles, uv)), relative to the object;
# "hard_at": (rows, columns) at which the grid kinks; "helper": True if it is a helper surface}. The surface no longer follows any line - not even one lying on
# it; only moving the surface itself replaces the shape. Its definition (border, net ...) stays: if, on
# thawing, its lines still lie so that they yield exactly this shape, it hangs on them again.

def frozen(fl):
    """Is the surface frozen?"""
    return fl.data.get("frozen") is not None


# What a line or paint stroke merely LIES on (without being bound, Line.on_surface / Stroke.on_surface): data["plane"] -
# a drawing plane or a mesh (object identifier) - OR data["surface"] - a surface (surface identifier: a
# frozen one, the surface of another object). At most one of the two keys is present.
LIES = ("plane", "surface")


def lies(data):
    """What a part with this data merely lies on (identifier) - or None."""
    return data.get("plane", data.get("surface"))


def lies_on(kind, id):
    """The data for "lies on kennung" (kind: "surface" or the object kind, read.kind) -> {key: identifier}."""
    return {"surface" if kind == "surface" else "plane": int(id)}


def without_lies(data):
    return {k: v for k, v in data.items() if k not in LIES}


def helper_surface(fl):
    """Is the surface a helper surface (only for drawing on, without material)? ONE truth: it is in the state of
    freezing (data["frozen"]["helper"]) - a helper surface is always frozen. Frozen without "helper":
    a surface with material that holds its shape (it should be thawed, but its lines no longer fit)."""
    fz = fl.data.get("frozen")
    return fz is not None and bool(fz.get("helper"))


def _frozen(fl, fz):
    """The computation result of a frozen surface: its held shape (as held, without lines)."""
    shape = fz["shape"]
    e = Result(shape=shape, held=True, frozen=True, fixed_uv={}, net=fl.data.get("net"), curves=None,
                 new=False, cage_data=None, basis=shape if isinstance(shape, np.ndarray) else None)
    if isinstance(shape, np.ndarray) and shape.ndim == 3:
        r, m = shape.shape[:2]
        hz, hs = fz.get("hard_at") or ((), ())
        rows, cols = sorted({0, r - 1, *hz}), sorted({0, m - 1, *hs})
        e.hardness = (rows, cols, [np.full(m, float(i in hz)) for i in rows], [np.full(r, float(j in hs)) for j in cols], None)
        e.size = max(float(np.linalg.norm(np.ptp(shape.reshape(-1, 3), axis=0))), 1e-9)
    return e


def frozen_from(fz):
    """data["frozen"] from the file (lists -> the shapes of the store)."""
    shape = fz["shape"]
    if isinstance(shape, (list, tuple)):
        v, t, uv = shape
        shape = (readonly(v), readonly(t, np.int32), readonly(uv))
    else:
        shape = readonly(shape)
    return {"shape": shape, **({"hard_at": tuple(tuple(int(i) for i in x) for x in fz["hard_at"])} if fz.get("hard_at") else {}),
            **({"helper": True} if fz.get("helper") else {})}


def frozen_moved(fz, f):
    """data["frozen"] with the shape whose points f (relative to the object) have moved."""
    shape = fz["shape"]
    if isinstance(shape, tuple):
        shape = (readonly(f(np.asarray(shape[0], float))), shape[1], shape[2])
    else:
        shape = readonly(f(np.asarray(shape, float).reshape(-1, 3)).reshape(shape.shape))
    return dict(fz, shape=shape)


def same_inputs(a, b):
    """Two records of the same surface with the same shape inputs - they differ at most in name
    or settings from which the kind computes nothing (material, opacity, hidden ...; what a kind does read from
    the settings it names in SETTINGS_INPUTS). Their computation result is valid for both: renaming or
    hiding a surface computes no shape."""
    if a is b:
        return True
    if a is None or b is None or a.id != b.id or a.kind != b.kind or a.border != b.border:
        return False
    return _same_tree(a.data, b.data) and all(
        _same_tree(a.settings.get(k), b.settings.get(k)) for k in getattr(KINDS[b.kind], "SETTINGS_INPUTS", ()))


def remember(fl, geo, e):
    """Enter the computation result e of the surface on this block (the follow has just computed it)."""
    geo.__dict__.setdefault("_ergebnisse", {})[fl.id] = (fl, e)


def grid(fl, geo):
    """Shape of the surface relative to the object (curve surface, loft: grid (r, m, 3); fill surface: (points,
    triangles, uv)) or None: from the computation result - if none can be computed, the last shape from the record."""
    e = result(fl, geo)
    return e.shape if e is not None else fl.data.get("shape")


def shape_before(fl, prior):
    """The shape the surface had before this write - from the geometry before (the computation result there is
    usually already present; otherwise it is computed - the same). On it depends whether "the last shape stays"
    (second audit, S1)."""
    return grid(fl, prior) if prior is not None else fl.data.get("shape")


def change(prior, geo):
    """What has changed from the block before to geo? -> (moved, hangs, bindings) or None ("everything").
        moved     (N,) bool over the rows of geo: the point lies elsewhere than before (or is new)
        hangs     (N,) bool: other positions hang on the point than before (a line was added, removed,
                   connected, separated, knotted differently) - None: nowhere
        bindings  {(line id, surface id)}: the binding of the line to this surface (Line.on_surface) is a different one
    Same lines part (only points displaced - every mouse movement of a drag): a comparison of the point tables, nothing
    else. Other lines: the rows from before are mapped to those of geo via the lines that exist in both
    (row numbers only apply within one block) - one pass over the lines, the rest in arrays.
    This is the same question as Scene.changed_since, one level deeper; each surface asks again with its inputs
    (Lines.inputs), nobody compares values per surface."""
    L0, L1 = prior.lines, geo.lines
    if L0.form() is L1.form():  # the same lines (at most other widths: they shape no surface)
        if len(geo.P) != len(prior.P):
            return None
        return (np.zeros(len(geo.P), bool) if geo.P is prior.P else (geo.P != prior.P).any(axis=1)), None, frozenset()
    hangs, moved, bindings = np.zeros(len(geo.P), bool), np.ones(len(geo.P), bool), set()
    pairs, old_items, sequence_0 = [], [], []
    for ln in L1:
        old = L0.line(ln.id)
        if old is None:  # new
            hangs[ln.idx] = True
            continue
        sequence_0.append(old)
        if old is ln:
            pairs.append((old, ln))
            continue
        if not _same_binding(old.on_surface, ln.on_surface):
            bindings.update((ln.id, x[0]) for x in (old.on_surface, ln.on_surface) if x is not None)
        if len(old.idx) != len(ln.idx) or old.node != ln.node:  # other positions, other nodes
            hangs[ln.idx] = True
            old_items.append(old)
        else:
            pairs.append((old, ln))
    if len(sequence_0) != len(L0):
        old_items += [old for old in L0 if L1.line(old.id) is None]  # removed
        if sequence_0 != [old for old in L0 if L1.line(old.id) is not None]:
            return None  # the lines are in a different order: nothing remains valid
    elif any(a is not b for a, b in zip(sequence_0, L0)):
        return None
    after = np.full(len(prior.P), -1, np.intp)  # row from before -> row from geo
    if pairs:
        z0, z1 = np.concatenate([a.idx for a, _ in pairs]), np.concatenate([b.idx for _, b in pairs])
        after[z0] = z1
        other = after[z0] != z1  # one row from before, two from geo: separated there
        hangs[z1[other]] = True
        hangs[after[z0[other]]] = True
        hangs[np.bincount(after[after >= 0], minlength=len(geo.P)) > 1] = True  # two rows from before, one from geo: connected
        moved[z1] = False  # (all other rows are new)
        moved[z1[(geo.P[z1] != prior.P[z0]).any(axis=1)]] = True
    for old in old_items:  # where a removed or rebuilt line hung, something else hangs now
        z = after[old.idx]
        hangs[z[z >= 0]] = True
    return moved, hangs, bindings


def _same_binding(a, b):
    if a is None or b is None:
        return a is b
    return a[0] == b[0] and len(a) == len(b) and all(x is y or np.array_equal(x, y) for x, y in zip(a[1:], b[1:]))


def touched(fl, prior, geo, chg):
    """Does the change chg (change(prior, geo)) touch the surface? No means: its inputs are the same - its
    record and its computation result remain valid on the new block."""
    if chg is None:
        return True
    moved, hangs, bindings = chg
    same = prior.lines.form() is geo.lines.form()
    if same and not moved.any():
        return False  # the same lines, no point moved (a write of widths): no input is another
    own, all_items, ids = geo.lines.inputs(fl)
    if not same and prior.lines.inputs(fl)[2] != ids:
        return True  # an input line was added or removed
    return bool(moved[all_items].any()) or (hangs is not None and bool(hangs[own].any()))         or any(lid in ids and fid == fl.id for lid, fid in bindings)


def _same_tree(a, b):
    """Two settings trees with the same content? (fields by value)"""
    if a is b:
        return True
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        return isinstance(a, np.ndarray) and isinstance(b, np.ndarray) and a.shape == b.shape and bool(np.array_equal(a, b))
    if hasattr(a, "items") and hasattr(b, "items"):
        return a.keys() == b.keys() and all(_same_tree(a[k], b[k]) for k in a)
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)):
        return len(a) == len(b) and all(_same_tree(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b
