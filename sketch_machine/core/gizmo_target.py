"""Target of the gizmo on the core (PLAN_2.md, steps C1 and C2): move, rotate, scale whole objects and groups - and
selected parts of line objects (points, partial pieces, whole lines).

WHOLE OBJECTS: moving means setting the transform - nothing else: per object ONE `Scene.write(oid, transform=...)`; geometry,
surfaces, paint layer and settings remain the same records. This holds for all three handles and for every
object kind (line object, null, instance, drawing plane, mesh), because every object carries its place only in its transform, and
the transform also carries the size (Felix 28.11., as in Blender). A null moves its own transform and the transforms of the
objects below it.

PARTS: moving means a new geometry - per object ONE `Scene.write(oid, geo=...)` with the result of
move.points_dragged (points, partial pieces; soft to the neighbour nodes) or move.lines_dragged (whole lines;
connected things taper off softly). The movement of the gizmo is in the world and is converted per object into its transform.
Alt (free) separates: the moved positions detach from everything else that hangs on their points.

Writing happens with every mouse movement, and FROM THE START of the drag: the target remembers the whole movement since the
grab; every mouse movement undoes the running step (Scene.discard) and writes state-from-start x whole
movement. Therefore HOW it is dragged may change in the middle of a drag (Alt pressed or released): the next
mouse movement writes the whole drag in the new way. A handle action is ONE undo step (end_rigid closes it).

What the gizmo reads at the target: pivot() and local_axes() (where and how it stands), scale_axes (which axes can
be scaled), translate / rotate / scale (move), end_rigid (end the handle action), cancel. The pivot belongs
to the selection: on first request the centre of the frame, afterwards remembered (store) and carried along with every movement -
otherwise the centre would lie elsewhere after every rotation. override: () -> (point, axes or None, own axis?) or None;
store(point, axes, own).
"""
from dataclasses import replace

import numpy as np

from .. import instances
from . import move, read, model
from .tool import TOL, node, connected_at


class CoreTarget:
    def __init__(self, session, ids, parts=None, free=None, mode="auto", override=None, store=None, carried=None):
        self.session = session
        # identifiers of the core objects that move WHOLE (nulls including everything below); a mesh with a render/proxy
        # twin takes it along - one part in two forms (imports and live parts alike, read.purpose_twin)
        core = session.core
        self.ids = list(dict.fromkeys(i for k in ids for i in (k, read.purpose_twin(core, k)) if i is not None))
        # parts of line objects: {object id: (lines [id], points [(line id, position)], partial pieces [(line id, a, b)],
        # frozen surfaces [id])} - a frozen surface moves its shape, not its lines
        self.parts = {oid: tuple(list(x) for x in (*t, [])[:4]) for oid, t in (parts or {}).items() if oid not in self.ids}
        self.free = free or (lambda: False)  # Alt: is asked on every mouse movement
        # chosen (not frozen) surfaces per object {object id: [surface id]}: with Alt what lies on them (lines bound
        # to them, paint) stays behind and comes loose instead of travelling along
        self.carried = {oid: list(f) for oid, f in (carried or {}).items()}
        self.mode = mode  # dragged points: "auto" (as the line kinks there), "soft", "hard"
        self.override, self.store = override, store
        # the whole movement since the start of the drag: (a, t, kind) - x -> a @ x + t in the world; kind names it for the
        # parts ("schieben", d) | ("rotate", rotation, pivot) | ("scale", factors, axes, pivot). None: no drag
        self._drag = None

    @property
    def only_transform(self):
        """A drag of this target changes nothing but the transform of its objects (Viewport.update_transform)."""
        return not self.parts

    @property
    def has_parts(self):
        """Are lines, points, pieces or surfaces of an object selected (and not only whole objects)?"""
        return any(any(p) for p in self.parts.values())

    def end_rigid(self):
        """Handle action finished: one undo step."""
        self._drag = None
        self.session.core.step()

    def connect_at(self, location):
        """V when moving, before release: the moved parts were deliberately set to the world point location - whatever
        lies exactly there in their object becomes one point (tool.connected_at). Belongs to the same undo step.
        Whole objects do not connect: across object boundaries nothing hangs together (object islands)."""
        core = self.session.core
        for oid in self.parts:
            o = core.objects.get(oid)
            if o is not None and o.kind == "lines":
                core.write(oid, geo=connected_at(o.geo, o.transform.local(location), TOL / o.transform.size))

    def cancel(self):
        """Handle action aborted (a closed tool or an error in the middle of a drag): what it has written
        is undone - no half drag remains or merges with the next handle action."""
        self._drag = None
        self.session.core.discard()

    def _objects(self):
        core = self.session.core
        return [core.objects[i] for i in self.ids if i in core.objects]

    # --- where the gizmo stands ----------------------------------------------------------------------------------
    @property
    def scale_axes(self):
        """Drawing planes alone scale only width and height (their two own axes)."""
        return (0, 1) if not self.parts and all(o.kind == "plane" for o in self._objects()) else (0, 1, 2)

    def _positions(self, o, part):
        """Rows of the point table that the selected parts of the object name (what no longer exists does not count)."""
        lines, points, pieces = part[:3]
        geo, rows = o.geo, []
        for lid in lines:
            ln = geo.line(lid)
            if ln is not None:
                rows.extend(ln.idx.tolist())
        for lid, k in points:
            ln = geo.line(lid)
            if ln is not None and k < len(ln.idx):
                rows.append(int(ln.idx[k]))
        for lid, a, b in pieces:
            ln = geo.line(lid)
            if ln is not None and b < len(ln.idx):
                rows.extend(ln.idx[a:b + 1].tolist())
        return rows

    def bounds(self):
        """Frame of the target in the world: the wholly moved objects and the selected parts - the gizmo stands at whatever
        is selected."""
        core = self.session.core
        go, his = [], []
        for o in self._objects():
            lo, hi = frame(o)
            go.append(lo), his.append(hi)
        for oid, part in self.parts.items():
            o = core.objects.get(oid)
            rows = self._positions(o, part) if o is not None else []
            if rows:
                w = o.world()[rows]
                go.append(w.min(axis=0)), his.append(w.max(axis=0))
            for fl in _frozen(o, part):
                w = o.transform.world(_shape_points(fl.data["frozen"]["shape"]))
                go.append(w.min(axis=0)), his.append(w.max(axis=0))
        if not go:
            return np.zeros(3), np.zeros(3)
        return np.min(go, axis=0), np.max(his, axis=0)

    def points(self):
        """World points of the target (N,3): of wholly moved objects the points of their lines (others: the corners of
        their frame), of parts the selected ones. Every point counts once."""
        core, out = self.session.core, []
        for o in self._objects():
            if o.kind == "lines":
                out.append(o.world())
            elif o.kind == "plane":
                out.append(read.drawing_plane(o).corners())
            elif o.kind != "null":
                lo, hi = frame(o)
                out.append(np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]))
        for oid, part in self.parts.items():
            o = core.objects.get(oid)
            if o is not None:
                out.append(o.world()[sorted(set(self._positions(o, part)))])
                out += [o.transform.world(_shape_points(fl.data["frozen"]["shape"])) for fl in _frozen(o, part)]
        return np.vstack([np.asarray(p, float).reshape(-1, 3) for p in out]) if out else np.zeros((0, 3))

    def _override(self):
        return self.override() if self.override is not None else None

    def pivot(self):
        """The pivot: the remembered one - otherwise the centre of the frame, which applies to this selection from now on."""
        custom = self._override()
        if custom is not None:
            return np.array(custom[0], float)
        lo, hi = self.bounds()
        middle = (lo + hi) / 2
        if self.store is not None:
            self.store(middle, None, False)
        return middle

    def local_axes(self):
        """Axes of the gizmo in "local" space: the remembered ones - otherwise those of the first wholly moved object."""
        custom = self._override()
        if custom is not None and custom[1] is not None:
            return custom[1]
        objects = self._objects()
        return axes(objects[0]) if objects and not self.parts else np.eye(3)

    def _carry(self, location, axes=None):
        """Carry the remembered pivot (and own axes) along with the movement."""
        custom = self._override()
        if custom is None or self.store is None:
            return
        point, own, eigen = custom
        if axes is not None and own is not None:
            own = axes(own)
        self.store(location(point), own, eigen)

    def _show_moved(self):
        """Identifiers of the instances in the target whose source is a group that itself stays put while something IN
        it is moved along: what moves in it the instance already shows (it shows the source) - if it also moved
        itself once more, it would be doubled (_moved compensates for this)."""
        core, ids = self.session.core, set(self.ids)
        out = set()
        for o in self._objects():
            src = instances.source_of(core, o) if instances.is_instance(o) else None
            if src is not None and src.kind == "null" and src.id not in ids                     and any(m.id in ids for m in instances.members(core, src)):
                out.add(o.id)
        return out

    # --- move ---------------------------------------------------------------------------------------------
    def _moved(self, a, t, kind):
        """The movement x -> a @ x + t (in the world; kind: the same for the parts) is added to the drag; writing happens
        from the start: per whole object its transform before the drag, then the whole movement; per object with parts its
        geometry before the drag, deformed by the whole movement. The three fixed drawing planes stay put.
        An instance whose source group stays put while something in it is moved along (_show_moved) shows the
        moved thing exactly ONCE moved: its matrix M (instances.matrix) becomes B.M.B^-1 (B the movement) - whatever stays in the
        source it then shows as the movement rotates or scales it around its own transform.
        If a write fails, the error goes to the caller - which aborts the handle action (cancel)."""
        core = self.session.core
        a0, t0, kind_0 = self._drag or (np.eye(3), np.zeros(3), None)
        a, t = a @ a0, a @ t0 + t
        kind = _together(kind_0, kind) if self.parts else None
        free = bool(self.free())
        core.discard()
        balance = self._show_moved()
        b = np.eye(4)
        b[:3, :3], b[:3, 3] = a, t
        for o in self._objects():
            if o.kind == "plane" and o.settings.get("preset"):
                continue
            if o.id in balance:
                q = instances.source_frame(instances.source_of(core, o))
                m = b @ o.transform.matrix() @ np.linalg.inv(q) @ np.linalg.inv(b) @ q
                core.write(o.id, transform=model.Transform(m[:3, :3], m[:3, 3]))
            else:
                core.write(o.id, transform=o.transform.then(a, t))
        for oid, part in self.parts.items():
            o = core.objects.get(oid)
            if o is None or o.kind != "lines":
                continue
            new = {}
            stay = _riders(o, self.carried.get(oid, ())) if free else set()
            if stay:  # Alt: the lines on a chosen surface stay where they are
                part = ([lid for lid in part[0] if lid not in stay], *part[1:])
            if any(part[:3]):
                new["geo"] = _deformed(o, part, kind, free, self.mode)
            if free:  # Alt: what is dragged leaves its surface, what stays behind leaves the moved one
                new["geo"] = _unbound(new.get("geo", o.geo), {lid for lid in part[0]} | {p[0] for p in part[1]} |
                                      {p[0] for p in part[2]} | stay)
                paint = _paint_left(o, self.carried.get(oid, ()))
                if paint is not o.paint:
                    new["paint"] = paint
            fixed = {fl.id for fl in _frozen(o, part)}
            if fixed:
                # the movement relative to the object: x -> transform^-1(a . transform(x) + t)
                al, tl = o.transform.inv @ a @ o.transform.a, o.transform.local(a @ o.transform.t + t)
                new["surfaces"] = tuple(replace(fl, data=dict(fl.data, frozen=model.frozen_moved(
                    fl.data["frozen"], lambda p: p @ al.T + tl))) if fl.id in fixed else fl for fl in o.surfaces)
            core.write(oid, **new)
        self._drag = (a, t, kind)

    def translate(self, delta):
        delta = np.asarray(delta, float)
        self._moved(np.eye(3), delta, ("push", delta))
        self._carry(lambda p: p + delta)

    def rotate(self, rot, pivot):
        rot, pivot = np.asarray(rot, float), np.asarray(pivot, float)
        self._moved(rot, pivot - rot @ pivot, ("rotate", rot, pivot))
        self._carry(lambda p: pivot + rot @ (p - pivot), lambda ax: rot @ ax)

    def scale(self, factors, axes, pivot):
        """Size: one factor per axis of the gizmo, around the pivot (negative: mirrored)."""
        factors, axes, pivot = np.asarray(factors, float), np.asarray(axes, float), np.asarray(pivot, float)
        m = axes @ np.diag(factors) @ axes.T
        self._moved(m, pivot - m @ pivot, ("scale", factors, axes, pivot))
        self._carry(lambda p: pivot + m @ (np.asarray(p, float) - pivot))



class CoreAxis:
    """Axis mode (Alt+A): the gizmo moves only the axis of the selection - place (T) and direction (R), never the geometry;
    scaling does nothing (an axis has no size). target is the CoreTarget of the selection: pivot
    and axes come from there, and the gizmo reads back there what has been written. write(point, axes) sets the axis -
    that of a null (null_axis_set) or of a line object (origin_set) in the open step of the
    core, otherwise the remembered pivot of the selection (operation state of the session, no undo step). Writing happens from the
    start of the drag: point and axes at the grab, then the whole translation and rotation; snap (V held) fixes
    the point. A drag is one undo step."""
    scale_axes = (0, 1, 2)
    only_transform = False

    def __init__(self, target, write):
        self.target, self._write = target, write
        self.session = target.session
        self.snap = None
        self._drag = None  # (point, axes at the grab, translation, rotation) - None: no drag

    @property
    def ids(self):
        return self.target.ids

    def bounds(self):
        return self.target.bounds()

    def points(self):
        return self.target.points()

    @property
    def has_parts(self):
        return self.target.has_parts

    def pivot(self):
        return self.target.pivot()

    def local_axes(self):
        return self.target.local_axes()

    def _begin(self):
        if self._drag is None:
            self._drag = (np.array(self.pivot(), float), np.array(self.local_axes(), float), np.zeros(3), np.eye(3))

    def _written(self):
        p0, a0, d, r = self._drag
        self.session.core.discard()
        self._write(np.array(self.snap if self.snap is not None else p0 + d, float), r @ a0)

    def translate(self, delta):
        self._begin()
        p0, a0, d, r = self._drag
        self._drag = (p0, a0, d + np.asarray(delta, float), r)
        self._written()

    def rotate(self, rot, pivot):
        self._begin()
        p0, a0, d, r = self._drag
        self._drag = (p0, a0, d, np.asarray(rot, float) @ r)
        self._written()

    def scale(self, factors, axes, pivot):
        pass

    def set_snap(self, point):
        """V held: the axis onto this world point (None: dragged freely again)."""
        self._begin()
        self.snap = None if point is None else np.array(point, float)
        self._written()

    def end_rigid(self):
        self._drag, self.snap = None, None
        self.session.core.step()

    def cancel(self):
        self._drag, self.snap = None, None
        self.session.core.discard()


def _instances_stay(core, src_id, change):
    """change() resets the reference of the source src_id (transform of a null, origin of a line object): the instances
    of the source stay where they are seen - their matrix M stays, their transform becomes M x new reference."""
    before = [(n.id, instances.matrix(core, n)) for n in instances.of_source(core, core.objects[src_id])]
    change()
    reference = instances.source_frame(core.objects[src_id])
    for nid, m in before:
        if m is not None:
            f = m @ reference
            core.write(nid, transform=model.Transform(f[:3, :3], f[:3, 3]))


def null_axis_set(core, nid, point, cross=None):
    """Offset/rotate the axis of a null: its transform then stands with the origin at point and with the
    axis cross cross (columns, world; None: as before) - its size stays. The objects below stay put (each has its
    own transform), instances of the group too."""
    n = core.objects[nid]
    a = n.transform.a if cross is None else np.asarray(cross, float) @ n.transform.axes.T @ n.transform.a
    _instances_stay(core, nid, lambda: core.write(nid, transform=model.Transform(a, point)))


def origin_set(core, oid, point, cross=None):
    """Origin of a line object at the world point point (None: none - the centre applies again), own
    axis cross cross (columns, world; None: as before) - relative to its transform in settings["origin"] / settings["axes"]. The
    geometry stays put, instances of the object too."""
    o = core.objects[oid]
    e = dict(o.settings)
    if point is None:
        e.pop("origin", None)
    else:
        e["origin"] = [float(x) for x in o.transform.local(np.asarray(point, float))]
    if cross is not None and not np.allclose(np.asarray(cross, float), axes(o), atol=1e-12):
        e["axes"] = (o.transform.inv @ np.asarray(cross, float)).tolist()
    _instances_stay(core, oid, lambda: core.write(oid, settings=e))


def frame(o):
    """(smallest, largest corner) of a wholly moved object in the world: line object - its lines and paint strokes
    (empty: its place); mesh - its frame; drawing plane - its rectangle; null - its place (what lies below it is
    itself in the target)."""
    if o.kind == "lines":
        pts = [p for t in read.parts(o) for p in [read.points(o, t)] if p is not None and len(p)]
        if pts:
            return np.min([p.min(axis=0) for p in pts], axis=0), np.max([p.max(axis=0) for p in pts], axis=0)
    elif o.kind == "mesh":
        return read.mesh_frame(o)
    elif o.kind == "plane":
        return read.drawing_plane(o).bounds()
    return np.array(o.transform.t, float), np.array(o.transform.t, float)


def axes(o):
    """Axis cross of an object for the gizmo (columns, orthogonal, length 1): line object - the axes of its transform
    or, if it has own ones (settings["axes"], relative to the transform), these placed into the world with the transform; drawing plane -
    direction u, direction v, normal; mesh - the columns of its transform; otherwise the axes of the transform."""
    if o.kind == "lines" and o.settings.get("axes") is not None:
        return model.right_angled(o.transform.a @ np.asarray(o.settings["axes"], float))
    if o.kind == "plane":
        e = read.drawing_plane(o)
        return np.column_stack([e.axis_u, e.axis_v, e.normal])
    if o.kind == "mesh":
        return o.transform.a / np.maximum(np.linalg.norm(o.transform.a, axis=0), 1e-12)
    return np.array(o.transform.axes, float)


def _frozen(o, part):
    """The selected frozen surfaces of the object (those that still exist and are still frozen)."""
    if o is None or not part[3]:
        return []
    return [fl for fl in o.surfaces if fl.id in part[3] and model.frozen(fl)]


def _shape_points(shape):
    """Points of a held shape (grid or net) as (N, 3)."""
    return np.asarray(shape[0] if isinstance(shape, tuple) else shape, float).reshape(-1, 3)


def _together(prior, added):
    """Two movements of the same kind one after the other as one (a drag of the gizmo keeps its kind, its pivot
    and its axes)."""
    if prior is None:
        return added
    assert prior[0] == added[0], "a drag is ONE kind of movement (the gizmo stays with its tool during the drag)"
    if added[0] == "push":
        return ("push", prior[1] + added[1])
    if added[0] == "rotate":
        return ("rotate", added[1] @ prior[1], added[2])
    return ("scale", prior[1] * added[1], added[2], added[3])


def _riders(o, fids):
    """Lines bound to one of the surfaces fids: they lie on it (its border is never bound to it, rebuild)."""
    return {ln.id for ln in o.geo.lines if ln.on_surface is not None and ln.on_surface[0] in fids} if fids else set()


def _unbound(geo, lids):
    """Alt drag: the lines lids no longer hang on a surface (their points stay where they are)."""
    if not any(ln.on_surface is not None for ln in geo.lines if ln.id in lids):
        return geo
    return replace(geo, lines=tuple(replace(ln, on_surface=None) if ln.id in lids and ln.on_surface is not None else ln
                                    for ln in geo.lines))


def _paint_left(o, fids):
    """Alt drag of surfaces fids: their paint stays where it is - free strokes with their points (like a frozen surface
    leaves it, rebuild.frozen)."""
    if not fids or not any(s.on_surface is not None and s.on_surface[0] in fids for s in o.paint):
        return o.paint
    by_id = {fl.id: fl for fl in o.surfaces}
    out = []
    for s in o.paint:
        if s.on_surface is not None and s.on_surface[0] in fids and s.on_surface[0] in by_id:
            fl = by_id[s.on_surface[0]]
            s = replace(s, on_surface=None, points=model.KINDS[fl.kind].evaluate(fl, o.geo, s.on_surface[1]),
                        data=dict(s.data, surface=fl.id))
        out.append(s)
    return tuple(out)


def _deformed(o, part, kind, free, mode):
    """The geometry of object o, its selected parts moved by the movement kind (in the world). If points or
    partial pieces are included, whole lines go into the SAME movement as their partial pieces (two movements side by side
    would move shared points twice)."""
    transform, geo = o.transform, o.geo
    if kind[0] == "push":
        how = {"push": transform.inv @ kind[1]}
    elif kind[0] == "rotate":
        how = {"rotate": (transform.inv @ kind[1] @ transform.a, transform.local(kind[2]))}
    else:
        how = {"scale": (kind[1], transform.inv @ kind[2], transform.local(kind[3]))}
    lines = [lid for lid in part[0] if geo.line(lid) is not None]
    points = [(lid, k) for lid, k in part[1] if geo.line(lid) is not None and k < len(geo.line(lid).idx)]
    pieces = [(lid, a, b) for lid, a, b in part[2] if geo.line(lid) is not None and b < len(geo.line(lid).idx)]
    if points or pieces:
        existing = set(pieces)
        for lid in lines:
            ks = node(geo.line(lid))
            pieces += [(lid, a, b) for a, b in zip(ks[:-1], ks[1:]) if (lid, a, b) not in existing]
        return move.points_dragged(geo, points, pieces, mode=mode, separate=free, **how)
    return move.lines_dragged(geo, lines, separate=free, **how)

