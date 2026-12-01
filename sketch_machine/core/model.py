"""The core of Mule: the data model (Object and Scene). The data blocks live in blocks.py, the undo history in
history.py, the integrity check in integrity.py and the file tree in file_tree.py; this module re-exports all of
them, so model.X stays the one address.

The rules that hold here and that the design enforces instead of merely promising them:

  1. An object is the only unit with geometry. It consists of a few parts: transform, geometry block, surfaces,
     (paint layer). Every part is immutable – arrays are read-only, records frozen. Changing means REPLACING a
     part.
  2. There is exactly one write function: Scene.write. It replaces parts of an object, follows up the object's
     surfaces, advances the scene counter and remembers the old references for undo. Nobody else writes.
  3. One counter for "has changed": Scene.rev. Every object carries the number of its last change;
     Scene.changed_since(n) answers the same question for every consumer.
  4. Derived data (world points, grids, nets, reference lists) hangs on the part it was computed from and keeps
     its sources as references. The same source means: still valid. Nobody declares anything invalid.
     The computed result of a surface hangs on the geometry block (result). A write says WHAT changed (change:
     which rows, which bindings); a surface that names none of it is not touched – its result stays valid on the
     new block. The cost of a write depends on the change, not on the size of the object; nothing is compared by
     value per surface.
  5. The file holds the same blocks and nothing derived; ids stay the same across saving and loading.
"""
import collections
import types
from dataclasses import dataclass, field, replace

import numpy as np

from .blocks import (  # noqa: F401  (re-exported: model.X stays the one address of the model)
    COUNTER, readonly, readonly_tree, raw, readonly_dict, derived, derived_per, Transform, right_angled, ONE, Line,
    with_width, only_widths, Lines, Geo, NEUTRAL, _with_rows, _densified, with_attribute, with_line, without_line, offset, connected,
    with_junction, _without_null_pieces, opened, separated, row_from, Surface, Stroke, KINDS, Result, result,
    frozen, LIES, lies, lies_on, without_lies, helper_surface, _frozen, frozen_from, frozen_moved, same_inputs,
    remember, grid, shape_before, change, _same_binding, touched, _same_tree)
from .history import HistoryMixin
from .integrity import CheckMixin, _ids, named_images  # noqa: F401

# ------------------------------------------------------------------------------------------------ Object and Scene

PARTS = ("kind", "name", "parent", "visible", "transform", "geo", "surfaces", "paint", "settings")
# Kinds whose objects do not belong to undo: "brief" – task and clarified answers of the Sketch Brief (from the
# brief dialog and from the AI via MCP). They are saved, but Ctrl+Z never takes them back (as in the old Mule:
# "stored, no undo step"), and a write in the middle of a gesture does not land in its step.
WITHOUT_UNDO = frozenset(("brief",))
# A snapshot of the scene (Scene.snapshot): the id counter and per object its parts – immutable
ObjectState = collections.namedtuple("ObjectState", ("id",) + PARTS)
Snapshot = collections.namedtuple("Snapshot", "next objects")


class Object:
    """Everything in the scene is an object – so the one write function, the counter and undo apply to everything.
    kind "lines": the only unit with geometry (transform, geometry block, surfaces, paint layer). The other kinds
    carry only transform and settings: "null" (group, symmetry, array, instance), "plane", "mesh", "note", exactly
    one "scene" (id 0: light, timing, project note …) and at most one "brief" (task and clarifications of the Sketch
    Brief, WITHOUT_UNDO). Parts are replaced only through Scene.write."""
    __slots__ = ("id", "rev", "__dict__") + PARTS

    def __init__(self, oid, **parts):
        object.__setattr__(self, "id", oid)
        object.__setattr__(self, "rev", 0)
        values = dict(kind="lines", name="", parent=None, visible=True, transform=ONE, geo=Geo(), surfaces=(), paint=(),
                     settings=readonly_dict({}))
        values.update(parts)
        for k in PARTS:
            object.__setattr__(self, k, values[k])

    def __setattr__(self, name, value):
        raise AttributeError("Parts of an object are replaced only through Scene.write")

    def parts(self):
        return tuple(getattr(self, k) for k in PARTS)

    def world(self):
        """World points of the point table – a read view (snapping, selection, export). Derived from geometry and
        transform; whoever wants to write converts into the object's transform and calls Scene.write."""
        return derived(self, "welt", (self.geo, self.transform), lambda: readonly(self.transform.world(self.geo.P)))

    def surface(self, fid):
        return next((f for f in self.surfaces if f.id == fid), None)

    def stroke_points(self, stroke):
        """Points of a paint stroke relative to the object: its own – or, if it lies on a surface, its location on the
        current shape of the surface (derived). None: the surface does not exist (any more) or has no shape."""
        if stroke.on_surface is None:
            return stroke.points
        fl = self.surface(stroke.on_surface[0])
        return KINDS[fl.kind].evaluate(fl, self.geo, stroke.on_surface[1]) if fl is not None else None

    def grid(self, fl):
        """Grid of a surface relative to the object (derived)."""
        return grid(fl, self.geo)


def locations_on(fl, geo, strokes):
    """Points of the paint strokes on surface fl relative to the object, on its current shape – with ONE evaluation
    of the surface for all of them (Object.stroke_points per stroke gives the same numbers, but costs a net lookup
    per stroke). -> [array or None] in the order of the strokes"""
    long = [len(s.on_surface[1]) for s in strokes]
    pts = KINDS[fl.kind].evaluate(fl, geo, np.concatenate([np.asarray(s.on_surface[1], float).reshape(-1, 2) for s in strokes]))
    if pts is None:
        return [None] * len(strokes)
    return [readonly(p) for p in np.split(pts, np.cumsum(long)[:-1])]


class Scene(HistoryMixin, CheckMixin):
    def __init__(self):
        self.objects = {}  # id -> object, in the order of the outliner
        self.rev = 0  # THE counter: every change gets the next number
        self._after_rev = collections.OrderedDict()  # id -> None, most recently changed last
        self._gone = collections.OrderedDict()  # removed id -> number of the removal
        self._next = 1  # the next free id (new_id); stored in the file
        self._open = {}  # running undo step: id -> parts before (None: did not exist)
        self._undo, self._redo = [], []
        self._waiting = []  # foreign writers waiting until no step is open (when_idle)

    @classmethod
    def from_objects(cls, objects, next=1):
        """A scene from finished objects (file, conversion) – the only entry besides write: without following (the
        records apply as they stand), without undo. next: the id counter from the file – an id is never given out twice
        in the life of a scene, not even after saving and opening (audit G2, K3: a surface that holds its shape still
        names its deleted border line; if a new line got that id, it would silently become the border line). It also
        starts above every id that occurs in the objects OR is named (converted scenes, files without a counter)."""
        scene = cls()
        for o in objects:
            scene.objects[o.id] = o
            scene._set(o, {})
        scene._next = max([int(next) - 1, 0] + [i for o in objects for i in _ids(o)]) + 1
        return scene

    def new_id(self):
        """The next free id – the only source of ids (objects, lines, surfaces, paint strokes, notes, cameras …).
        Whoever has to name something derived (the read view) takes none from here."""
        self._next += 1
        return self._next - 1

    # --- read
    def snapshot(self):
        """The state of the scene as it is now – only references to its immutable blocks (per object its parts), nothing
        copied. It stays what it is while the scene keeps writing: saving and backup hand it to another thread
        (as_tree)."""
        return Snapshot(self._next, tuple(ObjectState(o.id, *o.parts()) for o in self.objects.values()))

    def changed_since(self, n):
        """What changed since number n? -> (objects, removed ids). Costs as much as has changed."""
        out = []
        for oid in reversed(self._after_rev):
            o = self.objects[oid]
            if o.rev <= n:
                break
            out.append(o)
        gone = []
        for oid in reversed(self._gone):  # (most recently removed last; what came back is no longer in it: _set)
            if self._gone[oid] <= n:
                break
            gone.append(oid)
        return out, gone[::-1]

    # --- write: the one function
    def write(self, oid, **parts):
        """Replace parts of an object (kind, name, parent, visible, transform, geo, surfaces, paint, settings); an unknown
        oid creates the object. With new geometry the object's surfaces are followed up – those the change touches
        (change, touched); all others stay the same records with the same result. If a surface from before is missing
        in surfaces (surface removed), the bindings to it are detached (_detached): no line and no paint stroke ever names
        a surface that does not exist. Returns the object."""
        assert set(parts) <= set(PARTS), set(parts) - set(PARTS)
        o = self.objects.get(oid)
        if "settings" in parts:
            parts = dict(parts, settings=readonly_dict(readonly_tree(dict(parts["settings"]))))
            if o is not None and _same_tree(parts["settings"], o.settings):
                parts["settings"] = o.settings
        if o is not None and all(getattr(o, k) is v or (k in ("kind", "name", "parent", "visible") and getattr(o, k) == v)
                                 for k, v in parts.items()):
            return o  # nothing replaced: no new number
        if "transform" in parts and not abs(np.linalg.det(parts["transform"].a)) > 1e-300:
            raise ValueError("A transform must be invertible (the object would be flattened)")
        # compute first, then enter: if following fails, nothing has happened to the scene (audit A5)
        old_geo = o.geo if o is not None else Geo()
        old_fl = o.surfaces if o is not None else ()
        if "surfaces" in parts and o is not None:
            stays = {f.id for f in parts["surfaces"]}
            gone = {f.id: f for f in old_fl if f.id not in stays}
            if gone:  # surfaces removed: what hung on them hangs on nothing any more
                geo, paint = _detached(parts.get("geo", old_geo), tuple(parts.get("paint", o.paint)), gone, old_geo)
                parts = dict(parts, geo=geo, paint=paint)
        if ("geo" in parts and parts["geo"] is not old_geo) or "surfaces" in parts:
            surfaces, geo, paint = _follow(tuple(parts.get("surfaces", old_fl)), parts.get("geo", old_geo),
                                              old_geo if o is not None else None, old_fl,
                                              tuple(parts.get("paint", o.paint if o is not None else ())))
            if len(surfaces) == len(old_fl) and all(a is b for a, b in zip(surfaces, old_fl)):
                surfaces = old_fl  # no surface followed up: the surfaces part stays the same (the display sees no change)
            parts = dict(parts, geo=geo, surfaces=surfaces, paint=paint)
            if o is not None and "paint" in parts and parts["paint"] is o.paint:
                del parts["paint"]
        if (o.kind if o is not None else parts.get("kind", "lines")) not in WITHOUT_UNDO:
            self._remember(oid, o.parts() if o is not None else None)
        if o is None:
            o = self.objects[oid] = Object(oid)
        self._set(o, parts)
        return o

    def below(self, oid):
        """ids of all objects below oid (children, grandchildren …), in the order of the outliner."""
        under = {oid}
        for _ in range(len(self.objects)):  # (children may come before their parents: until nothing is added)
            new = [o.id for o in self.objects.values() if o.parent in under and o.id not in under]
            if not new:
                break
            under.update(new)
        return [i for i in self.objects if i in under and i != oid]

    def remove(self, oid):
        """Remove an object – with everything below it (a null takes along what lies in it, as in the old program; to
        dissolve only the null means: reparent the children first). -> ids of the removed objects.
        An instance whose source disappears this way stays and shows nothing (its transform and its reference stay; if
        the source comes back with undo, it shows it again) – only what the user selected is removed."""
        gone = [oid] + self.below(oid)
        for i in gone:
            if self.objects[i].kind not in WITHOUT_UNDO:
                self._remember(i, self.objects[i].parts())
            self.objects.pop(i)
            self._after_rev.pop(i, None)
            self.rev += 1
            self._gone[i] = self.rev
            self._gone.move_to_end(i)
        return gone

    def _set(self, o, parts):
        for k, v in parts.items():
            object.__setattr__(o, k, v)
        self.rev += 1
        object.__setattr__(o, "rev", self.rev)
        self._after_rev[o.id] = None
        self._after_rev.move_to_end(o.id)
        self._gone.pop(o.id, None)  # (a removed object is back: undo, redo)

    # --- undo: references, no copies


    # --- the open step has an owner


TRIGGER = None  # the event handling: TRIGGER(fn) runs fn after the current input (viewport.py sets it to
# QTimer.singleShot(0, fn)) – Scene._free_become; None: tests without a window call free() themselves
CHECK = False  # check switch: when on, every step checks the whole scene (Scene.check, strict) – on in the test runs


def _detached(geo, paint, gone, prior):
    """Detach bindings to removed surfaces (gone: {surface id: record from before}) -> (geometry, paint layer).
    Lines stay where they are and lie on nothing any more. Paint strokes on the surface stay too: they get the
    location they last had on it as their own points (as in the old program: what lay on the surface stays); if the
    surface had no shape, there is no location for them – then they go with it."""
    if any(ln.on_surface is not None and ln.on_surface[0] in gone for ln in geo.lines):
        geo = replace(geo, lines=tuple(replace(ln, on_surface=None) if ln.on_surface is not None and ln.on_surface[0] in gone else ln
                                        for ln in geo.lines))
    out = []
    for st in paint:
        if st.on_surface is not None and st.on_surface[0] in gone:
            fl = gone[st.on_surface[0]]
            pts = KINDS[fl.kind].evaluate(fl, prior, st.on_surface[1])
            if pts is None:
                continue
            st = replace(st, on_surface=None, points=pts)
        out.append(st)
    return geo, tuple(out) if len(out) != len(paint) or any(a is not b for a, b in zip(out, paint)) else paint


def _follow(surfaces, geo, prior, surfaces_before, paint):
    """Follow up the surfaces of an object after a change of its geometry -> (surfaces, geometry, paint layer).
    The write says what changed (change); only what it touches is followed up. Untouched surfaces stay THE SAME
    records, and their result from the block before stays valid on the new one – a moved point that touches no
    surface costs no surface anything. prior: the object's geometry before this write (None: new object) – from it,
    and only from it, a surface sees what changed on a line (more points, moved, deleted). surfaces_before: the
    records belonging to prior.
    None of it depends on derived data: session and loaded file follow up the same way.
    A surface never moves a point; it may change bindings (uv on lines and – when it lays out its net anew – on the
    paint strokes on it). Then the surfaces look once more (at most as many rounds as there are surfaces)."""
    surfaces = list(surfaces)
    old = {f.id: f for f in surfaces_before} if prior is not None else {}
    # per surface the block its record is followed up to: the one before (a record from before) or none (new)
    snapshot = [prior if same_inputs(old.get(fl.id), fl) else None for fl in surfaces]
    change_for, chg = None, {}  # per block (by identity): change(block, geo) – for the current geo
    for _round in range(len(surfaces) + 1):
        before = geo
        for i, fl in enumerate(surfaces):
            src = snapshot[i]
            if src is geo:
                continue
            if frozen(fl):  # follows no line: nothing to follow up
                snapshot[i] = geo
                continue
            if src is not None:
                if change_for is not geo:
                    change_for, chg = geo, {}
                if id(src) not in chg:
                    chg[id(src)] = change(src, geo)
                if not touched(fl, src, geo, chg[id(src)]):
                    hit = src.__dict__.get("_ergebnisse", {}).get(fl.id)
                    if hit is not None and same_inputs(hit[0], fl):
                        remember(fl, geo, hit[1])
                    snapshot[i] = geo
                    continue
            surfaces[i], geo, rebind = KINDS[fl.kind].follow(fl, geo, prior)
            snapshot[i] = geo
            if rebind is not None and any(st.on_surface is not None and st.on_surface[0] == fl.id for st in paint):
                paint = tuple(replace(st, on_surface=(fl.id, rebind(st.on_surface[1]))) if st.on_surface is not None and st.on_surface[0] == fl.id else st
                            for st in paint)
        if geo is before:
            break
    else:
        raise RuntimeError("Surfaces of an object do not settle")
    return tuple(surfaces), geo, paint


from .file_tree import (  # noqa: E402,F401  (re-exported; file_tree reads Scene and Object from here)
    FORMAT, FORMATS, VERSION, is_core, upgraded, _version_4, UPGRADE, FIRST, as_tree, _tree, _data_from, Unreadable,
    from_tree)
