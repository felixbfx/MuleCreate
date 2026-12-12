"""Selection: objects, edges, points; selection state, pivot, rectangle and loop selection.

Everything here reads the core. self.selection holds ids (object ids and surface ids), self.edge_selection
references ("line", object id, line id), self.point_selection ("pt", object id, line id, place) and
self.seg_selection ("seg", object id, line id, a, b)."""

from .common import *  # noqa: F401,F403
from .. import fill, instances
from .. import keymap, prefs
from ..i18n import tr
from ..core import selection, gizmo_target, read, model
from ..core import fill_surface as ff
from ..core.tool import node as node_from

SELECTABLE = ("lines", "null", "plane", "mesh")  # kinds of core objects a selection can hold (besides surfaces)


def _records_pick(fn):
    """A change of the selection is its own entry in the undo history (core.pick) – one rule for every way of
    selecting. The core scene is not written."""
    def wrapped(self, *a, **k):
        before = self._pick_state()
        try:
            return fn(self, *a, **k)
        finally:
            self.scene.core.pick(before, self._pick_state())
    wrapped.__name__, wrapped.__doc__ = fn.__name__, fn.__doc__
    return wrapped


def _inside_polygon(xy, p):
    """Does the image point p lie inside the closed polygon xy (N, 2)? (even-odd rule - a ring seen at a slant that
    overlaps itself in the image still has an inside)"""
    x, y = xy[:, 0], xy[:, 1]
    x2, y2 = np.roll(x, -1), np.roll(y, -1)
    cross = (y > p[1]) != (y2 > p[1])
    with np.errstate(divide="ignore", invalid="ignore"):
        at = x + (p[1] - y) * (x2 - x) / (y2 - y)
    return bool(np.count_nonzero(cross & (p[0] < at)) % 2)


def _convex_hull(xy):
    """Convex hull (M, 2) of the image points xy (N, 2), counter-clockwise (monotone chain)."""
    pts = np.unique(np.round(xy, 1), axis=0)  # sorted by x, then y
    if len(pts) > 64:  # points inside the polygon of the extreme points (8 directions) are no hull points
        d = np.array([[1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0], [-1, -1], [0, -1], [1, -1]], float)
        ext = pts[np.unique(np.argmax(pts @ d.T, axis=0))]
        ext = ext[np.argsort(np.arctan2(*(ext - ext.mean(axis=0)).T[::-1]))]  # counter-clockwise
        if len(ext) >= 3:
            a, b = ext, np.roll(ext, -1, axis=0)
            cross = ((b[:, 0] - a[:, 0])[None] * (pts[:, 1, None] - a[:, 1][None])
                     - (b[:, 1] - a[:, 1])[None] * (pts[:, 0, None] - a[:, 0][None]))
            pts = pts[~np.all(cross > 1e-9, axis=1)]
    if len(pts) < 3:
        return pts

    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return np.array(half(pts) + half(pts[::-1]))


class SelectionMixin:
    # --- Selection ----------------------------------------------------------
    def _with_descendants(self, ids):
        """The ids plus the objects under selected nulls (each once, order kept) - what a null moves."""
        core = self.scene.core
        out = {}
        for k in ids:
            o = core.objects.get(k)
            for i in [k] + (core.below(k) if o is not None and o.kind == "null" else []):
                out.setdefault(i)
        return list(out)

    def _selected_parts(self):
        """[(id, object, surface or None)] of the selection, as far as it exists in the core."""
        core = self.scene.core
        out = []
        for k in self.selection:
            hit = read.find(core, k)
            if hit is not None and (hit[1] is not None or hit[0].kind in SELECTABLE):
                out.append((k, *hit))
        return out

    @property
    def transform_target(self):
        """What the transform gizmo moves (core/gizmo_target.CoreTarget). The fixed planes 1-3 are not transformed.
        Wholly selected objects (with everything under a null) move their transform; selected lines, points and sub-edges -
        and the lines of a selected surface - move as parts of their object (new geometry). What belongs to a wholly
        selected object goes with it and does not count twice. Axis mode (Alt+A): the gizmo moves only the axis
        (gizmo_target.CoreAxis) – of the one selected null, of the one selected line object (its origin), otherwise the
        pivot of the selection."""
        # Needed on every mouse move and every frame: cached until the selection or the core changes. During a drag
        # the target stays the same this way.
        scene = self.scene
        core = scene.core
        key = (id(scene), core.rev, tuple(self.selection), tuple(self.edge_selection),
               tuple(self.point_selection), tuple(self.seg_selection), self._free_move, self.ws.knot_mode,
               self.ws.axis_mode)
        if self.ws.target_cache[0] == key:
            return self.ws.target_cache[1]
        picked = [(k, o, fl) for k, o, fl in self._selected_parts()
                  if not (fl is None and o.kind == "plane" and o.settings.get("preset"))
                  and not self._flip_locked(k)]  # flipbook moves only with the gizmo in timing (along with its drawings)
        whole = [o for _k, o, fl in picked if fl is None]
        ids = self._with_descendants([o.id for o in whole])  # a null moves everything under it along
        parts = self._chosen_parts(set(ids), [(o, fl) for _k, o, fl in picked if fl is not None])
        target = None
        only = whole[0] if len(whole) == 1 and not parts else None
        if only is not None and only.kind == "null":
            # A null: its axis cross is the pivot (like the object axis in Cinema 4D)
            nid = only.id

            def null_pivot():
                null = core.objects.get(nid)
                return None if null is None else (np.array(null.transform.t, float), np.array(null.transform.axes, float), True)
            target = gizmo_target.CoreTarget(scene, ids, override=null_pivot)
            if self.ws.axis_mode:  # the gizmo moves only the null, the objects below it stay put
                target = gizmo_target.CoreAxis(target, lambda p, a: gizmo_target.null_axis_set(core, nid, p, a))
        elif only is not None and (self._has_origin(only) or self.ws.axis_mode and self._origin_allowed(only)):
            # A line object with its own origin: the origin belongs to the object and travels with it
            oid = only.id

            def object_pivot():
                o = core.objects.get(oid)
                if o is None or o.settings.get("origin") is None:
                    return None
                return o.transform.world(np.asarray(o.settings["origin"], float)), gizmo_target.axes(o), True
            target = gizmo_target.CoreTarget(scene, ids, override=object_pivot)
            if self.ws.axis_mode:  # the origin belongs to the object: set it there (instances stay)
                target = gizmo_target.CoreAxis(target, lambda p, a: gizmo_target.origin_set(core, oid, p, a))
        elif ids or parts:
            sel_key = self._selection_key()
            stored = lambda: self.ws.selection_pivot[1:] if self.ws.selection_pivot and self.ws.selection_pivot[0] == sel_key else None
            store = lambda point, axes, own: setattr(self.ws, "selection_pivot", (sel_key, point, axes, own))
            carried = {}
            for _k, o, fl in picked:
                if fl is not None and o.kind == "lines" and not model.frozen(fl):
                    carried.setdefault(o.id, []).append(fl.id)
            target = gizmo_target.CoreTarget(scene, ids, parts=parts, free=lambda: self._free_move, mode=self.ws.knot_mode,
                                         override=stored, store=store, carried=carried)
            if self.ws.axis_mode:  # the gizmo moves only the pivot of the selection
                target = gizmo_target.CoreAxis(target, lambda p, a: store(p, a, True))
        self.ws.target_cache = (key, target)
        return target

    @staticmethod
    def _origin_allowed(o):
        """A line object that may have an origin of its own: not the one of a flipbook, not empty."""
        return o.kind == "lines" and o.settings.get("flipbook") is None and bool(o.geo.lines or o.paint)

    @classmethod
    def _has_origin(cls, o):
        """A line object (not the one of a flipbook) with an origin of its own (settings["origin"])."""
        return cls._origin_allowed(o) and o.settings.get("origin") is not None

    def _chosen_parts(self, whole, surfaces):
        """What of the selection are PARTS of line objects, per object: {object id: (lines [id], points [(line id,
                location)], partial pieces [(line id, a, b)], frozen surfaces [id])} - read in the core. whole: ids of the
                objects moved as a whole (their parts do not count). surfaces: chosen surfaces [(object, surface)] - moving a surface
                means moving ALL its lines (border, net, cross-sections, lengthwise lines and the lines on it); the
                surface follows its lines, never the reverse. A frozen surface (helper surface) follows no line: it
                moves itself, its lines stay put. Paint strokes are not parts: they follow their surface."""
        core = self.scene.core
        parts = {}

        def part(oid):
            o = core.objects.get(oid)
            if o is None or o.kind != "lines" or oid in whole:
                return None, None
            return o, parts.setdefault(oid, ([], [], [], []))

        for r in self.edge_selection:
            o, t = part(r[1])
            if o is not None and o.geo.line(r[2]) is not None and r[2] not in t[0]:
                t[0].append(r[2])
        for owner, fl in surfaces:
            o, t = part(owner.id)
            if o is not None and model.frozen(fl):
                t[3].append(fl.id)
            elif o is not None:
                t[0].extend(lid for lid in sorted(o.geo.lines.inputs(fl)[2]) if lid not in t[0])
        for r in self.point_selection:
            o, t = part(r[1])
            ln = o.geo.line(r[2]) if o is not None else None
            if ln is not None and r[3] < len(ln.idx) and (r[2], r[3]) not in t[1]:
                t[1].append((r[2], r[3]))
        for r in self.seg_selection:
            o, t = part(r[1])
            ln = o.geo.line(r[2]) if o is not None else None
            if ln is not None and r[4] < len(ln.idx) and (r[2], r[3], r[4]) not in t[2]:
                t[2].append((r[2], r[3], r[4]))
        return {oid: t for oid, t in parts.items() if any(t)}

    @property
    def gizmo_target(self):
        """Transform target for the gizmo - only in selection mode. Draw mode is for drawing;
        moving, rotating, scaling drawing templates belongs in edit mode (Tab)."""
        if self.ws.timing_mode:  # timing: the active flipbook plane with all drawings (T/R/E)
            return self._timing_gizmo_target()
        return self.transform_target if self.select_mode and not self.ws.value_tool else None

    def _selection_key(self):
        return (tuple(self.selection), tuple(self.edge_selection), tuple(self.point_selection),
                tuple(self.seg_selection))

    # --- Axis mode (Alt + A): own pivot for the current selection ---
    def set_axis_mode(self, on):
        """Alt+A: the gizmo moves only the axis of the selection (transform_target) – translate and rotate."""
        self.ws.axis_mode = bool(on)
        if on and self.gizmo.tool not in ("translate", "rotate"):
            self.gizmo.tool = "translate"
        self.toggles_changed.emit()
        self._changed()

    def place_axis(self, where):
        """Origin of the selected line object (or axis cross of the selected null) to "center" (middle), "bottom"
        (middle of the base, Y is up) or "selection" (middle of the selected points/edges of that object). Geometry and
        instances stay where they are seen. One undo step."""
        core = self.scene.core
        parts = self._selected_parts()
        whole = [o for _k, o, fl in parts if fl is None]
        target = whole[0] if len(whole) == 1 and (self._origin_allowed(whole[0]) or whole[0].kind == "null") else None
        refs = [r for r in self.edge_selection + self.point_selection + self.seg_selection]
        if target is None and refs:
            o = core.objects.get(self.scene.active_object)
            target = o if o is not None and self._origin_allowed(o) else None
        if target is None or instances.is_instance(target):
            return self.notify(tr("Set axis: first select a stroke object or a null"))
        if target.kind == "null" and read.null_kind(target) != "null":
            # (symmetry, array: the axis cross IS the mirror plane or rotation axis - offset, the result would jump)
            return self.notify(keymap.fmt(tr('Set axis: for symmetry and array the axis cross defines the result – '
            'move it by hand in axis mode ({key:edit.axis_mode})')))
        members = [target] if target.kind == "lines" else \
            [core.objects[i] for i in core.below(target.id) if core.objects[i].kind in ("lines", "mesh")]
        if where == "selection":
            # (only points and edges of the object itself: otherwise its origin would lie on a foreign object)
            own, pts = {o.id for o in members}, []
            for r in refs:
                hit = self._line_of(r) if r[1] in own else None
                if hit is not None:
                    w = read.points(*hit)
                    pts.append(w[[r[3]]] if r[0] == "pt" else w[r[3]:r[4] + 1] if r[0] == "seg" else w)
            if not pts:
                return self.notify(keymap.fmt(tr('Axis to the selection: first select points or edges (Edit, '
                '{key:mode.edit})')))
            pts = np.vstack(pts)
        else:
            boxes = [gizmo_target.frame(o) for o in members if o.kind != "lines" or o.geo.lines or o.paint]
            if not boxes:
                return self.notify(tr("Set axis: the object is empty"))
            pts = np.array([np.min([b[0] for b in boxes], axis=0), np.max([b[1] for b in boxes], axis=0)])
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        point = (lo + hi) / 2
        if where == "bottom":
            point[1] = lo[1]
        if target.kind == "null":
            gizmo_target.null_axis_set(core, target.id, point)
        else:
            gizmo_target.origin_set(core, target.id, point)
        core.step()
        self.ws.selection_pivot = None
        self.ws.target_cache = (None, None)
        self.notify(tr("Axis of „{0}“ set").format(target.name))
        self._changed()

    def reset_pivot(self):
        """Back to no own axis: the pivot of the selection is forgotten; the one selected line object loses its
        origin (it moves about its middle again) – with instances it gets the middle as its origin instead, so they
        stay where they are seen. One undo step if the object changed."""
        self.ws.selection_pivot = None
        parts = self._selected_parts()
        if len(parts) == 1 and parts[0][2] is None and self._has_origin(parts[0][1]):
            core, o = self.scene.core, parts[0][1]
            if instances.of_source(core, o):
                lo, hi = gizmo_target.frame(o)
                gizmo_target.origin_set(core, o.id, (lo + hi) / 2)
            else:
                gizmo_target.origin_set(core, o.id, None)
            core.step()
        self.ws.target_cache = (None, None)
        self._changed()

    def has_custom_pivot(self):
        """The only selected object is a line object with an origin of its own."""
        parts = self._selected_parts()
        return len(parts) == 1 and parts[0][2] is None and self._has_origin(parts[0][1])

    def _drag_snap(self, pos):
        """V while dragging the gizmo: in axis mode the axis snaps onto a line end/middle or plane corner
        (CoreAxis.set_snap), otherwise the grabbed point of the selection (gizmo.point_snap, _move_snap)."""
        drag = self.gizmo._drag
        target = drag["target"] if drag is not None else None
        if not isinstance(target, gizmo_target.CoreAxis):
            self.gizmo.point_snap = self._move_snap(pos)
            if self.gizmo.point_snap is None:
                self._snap_dot = None
            return
        point = self._pivot_snap_point(pos) if self._vsnap and drag["tool"] == "translate" else None
        if (point is None) != (target.snap is None) or point is not None and not np.allclose(point, target.snap):
            target.set_snap(point)
        self._snap_dot = point

    def _move_snap(self, pos):
        """V while moving: (source point, target point) or None. The target is a line end, a
        line middle or plane corner under the cursor, the source the line end of the selection (position at
        the start) nearest to the target - e.g. a chair leg exactly at the seat corner."""
        drag = self.gizmo._drag
        if not self._vsnap or drag is None or drag["tool"] != "translate":
            return None
        if "vpts" not in drag:
            core = self.scene.core
            lines = [hit for hit in (self._line_of(r) for r in self.edge_selection) if hit is not None]
            for i in self._with_descendants(self.selection):
                o = core.objects.get(i)
                if o is not None and o.kind == "lines":
                    lines += [(o, ln) for ln in o.geo.lines]
            single = [(hit, r[3]) for r in self.point_selection if (hit := self._line_of(r)) is not None]
            if not lines and not single:
                return None
            pts = np.array([read.points(o, ln)[e] for o, ln in lines for e in (0, -1)] +
                           [read.points(*hit)[k] for hit, k in single])
            applied, handle = drag["applied"], drag["handle"]
            shift = drag["axes"][:, handle[1]] * applied if handle[0] == "axis" else np.asarray(applied, float)
            drag["vpts"] = pts - shift
            drag["vsrc_ids"] = {ln.id for _o, ln in lines}
        dst = self._pivot_snap_point(pos, exclude=drag["vsrc_ids"], moved=self.point_selection)
        if dst is None:
            return None
        self._snap_dot = dst
        return drag["vpts"][int(np.argmin(np.linalg.norm(drag["vpts"] - dst, axis=1)))], dst

    def _pivot_snap_point(self, pos, exclude=(), moved=()):
        """V: nearest line start/end, line middle or plane corner/middle at the cursor.
        exclude: ids of the lines that are out of the question (the moved ones themselves). moved: the points being moved
        (point mode) - where they are now, and the middles of their lines, are no targets."""
        candidates = []
        hits = [(hit, r[3]) for r in moved if (hit := self._line_of(r)) is not None]
        here = [read.points(*hit)[k] for hit, k in hits]
        bent = {hit[1].id for hit, _k in hits}
        for o, ln in self._shown_lines():
            if ln.id in exclude:
                continue
            pts = read.points(o, ln)
            arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
            mid = np.array([np.interp(arc[-1] / 2, arc, pts[:, i]) for i in range(3)])
            candidates += [p for p in (pts[0], pts[-1]) if not any(np.allclose(p, q, atol=1e-9) for q in here)]
            if ln.id not in bent:
                candidates.append(mid)
        for plane in self._visible_planes():
            candidates += list(plane.corners()) + [plane.origin]
        if not candidates:
            return None
        pts = np.array(candidates)
        screen, ok = self.project(pts)
        d = np.hypot(screen[:, 0] - pos.x(), screen[:, 1] - pos.y())
        d[~ok | np.isnan(d)] = np.inf
        k = int(np.argmin(d))
        return pts[k].copy() if d[k] < PIVOT_SNAP_PX else None

    def _pick_state(self):
        return (tuple(self.selection), tuple(self.edge_selection), tuple(self.point_selection),
                tuple(self.seg_selection))

    def _pick_apply(self, state):
        self.selection, self.edge_selection, self.point_selection, self.seg_selection = (list(x) for x in state)

    @_records_pick
    def set_selection(self, ids, activate=True):
        """Select these ids (outliner) - what does not exist or is not allowed in this mode drops out. Whole objects
        replace selected points and edges: otherwise Del or the gizmo would also take parts of another object."""
        self.edge_selection, self.point_selection, self.seg_selection = [], [], []
        core = self.scene.core
        self.selection = [i for i in ids if read.find(core, i) is not None
                          and self._timing_allows(i)]  # outliner: flipbook only in timing
        if activate and self.selection:
            self._activate(self.selection[-1])
        self._changed()

    def _activate(self, id):
        """Make the object or surface with this id what is drawn on or into (handling of the session - no undo
        step): a plane, a surface or a mesh becomes the drawing surface; a line object the one new lines go into."""
        sc = self.scene
        hit = read.find(sc.core, id) if id is not None else None
        if hit is None or not self._timing_allows(id):  # flipbook planes only in timing, in timing only them
            return
        o, fl = hit
        if fl is not None or o.kind == "mesh":
            sc.active_surface = id  # meshes and surfaces are drawing surfaces
        elif o.kind == "plane":
            sc.active_plane, sc.active_surface = id, None
            if not o.settings.get("preset") and not o.settings.get("flipbook"):
                sc.last_plane = id  # key 4 (last own plane) never leads to a flipbook plane
        elif o.kind == "lines":
            sc.active_object = id

    # Selection as in classic 3D software: click replaces, Shift adds, Ctrl deselects
    @staticmethod
    def _how(mods):
        if mods & Qt.ControlModifier and not mods & Qt.ShiftModifier:
            return "remove"
        return "add" if mods & Qt.ShiftModifier else "replace"

    @_records_pick
    def _apply_selection(self, ids=(), refs=(), how="replace", activate=True, pts=(), segs=()):
        """Select objects (ids), lines (refs), points (pts) and sub-edges (segs) ("replace"),
        add ("add") or deselect ("remove"). References to the same point (one row of the point table) count as one."""
        ids, refs, pts, segs = list(ids), list(refs), list(pts), list(segs)
        ids = [i for i in ids if self._timing_allows(i)]  # flipbook only in timing
        if how == "replace":
            self.selection, self.edge_selection = list(dict.fromkeys(ids)), list(dict.fromkeys(refs))
            self.point_selection, self.seg_selection = self._unique_points(pts), list(dict.fromkeys(segs))
        elif how == "add":
            self.selection = list(dict.fromkeys(self.selection + ids))
            self.edge_selection = list(dict.fromkeys(self.edge_selection + refs))
            self.point_selection = self._unique_points(self.point_selection + pts)
            self.seg_selection = list(dict.fromkeys(self.seg_selection + segs))
        else:
            self.selection = [i for i in self.selection if i not in ids]
            self.edge_selection = [r for r in self.edge_selection if r not in refs]
            gone = {self._point_row(r) for r in pts} - {None}
            self.point_selection = [r for r in self.point_selection if self._point_row(r) not in gone]
            self.seg_selection = [r for r in self.seg_selection if r not in segs]
        if activate and how != "remove" and ids:
            self._activate(ids[-1])
        elif activate and how != "remove" and (refs or pts or segs):  # line/point clicked: its object becomes active
            self._activate((refs or pts or segs)[-1][1])
        self._end_paste_gizmo()

    def _end_paste_gizmo(self):
        """The move gizmo after pasting applies only to what was pasted: if something else is selected, the
        previous tool is active again (otherwise it is in the way when drawing on)."""
        if self._paste_restore is not None:
            self.gizmo.tool = self._paste_restore[0]
            self._paste_restore = None

    # --- Edit mode (Tab) and edges ---
    def set_select_mode(self, on):
        """Base states: draw (default) and edit (Tab, as in Blender); plus notes (N)."""
        if self._mode == "extrude":
            self.finish_extrude(False)
        if self._mode == "bevel":
            self._finish_bevel(False)
        if on and self.ws.draw_tool == "eraser":  # S leaves the eraser
            self.ws.draw_tool = self.ws.last_draw_tool
        if self.notes_mode:
            self._leave_notes()
        if self.ws.timing_mode:  # draw/edit leave timing
            self._leave_timing()
        self.ws.review_tab = False
        self.select_mode = on
        if not on:
            self.ws.edit_set = frozenset()  # remembered set of edited line objects (_active_strokes)
            self.ws.value_tool = None  # hardness/smoothing exist only in edit mode
        self._select_hover = self._band_end = None
        self.toggles_changed.emit()
        self._changed()

    def set_notes_mode(self, on):
        """Third base state notes (N): create, connect, edit notes; off: drawing (Esc/N: back_from_notes)."""
        if self._mode == "extrude":
            self.finish_extrude(False)
        if self._mode == "bevel":
            self._finish_bevel(False)
        if self.ws.timing_mode:
            self._leave_timing()
        self.ws.review_tab = False
        if on:
            self.ws.notes_from_edit = self.select_mode or self.notes_mode and self.ws.notes_from_edit
            self.select_mode = False
            self._select_hover = self._band_end = None
            self.ws.notes_visible = True
        else:
            self._leave_notes()
        self.ws.notes_mode = on
        self.toggles_changed.emit()
        self._changed()

    def set_review_tab(self, on=True):
        """The Review tab (right of Shots): notes underneath – notes and their boards stay at hand, the note board shows
        beside the view – and the review's tools in the left bar. Off: drawing."""
        if not on:
            return self.set_notes_mode(False)
        self.set_notes_mode(True)
        self.ws.notes_from_edit = False
        self.ws.review_tab = True
        self.toggles_changed.emit()
        self._changed()

    def back_from_notes(self):
        """N again or Esc: back to the mode the notes were opened from (drawing or edit). Not out of the Review tab."""
        if self.ws.review_tab:
            return
        if self.ws.notes_from_edit:
            return self.set_select_mode(True)
        self.set_notes_mode(False)

    def edit_escape(self):
        """Esc in edit mode ends the next thing in this order: hardness/smoothing, axis mode, the selection. It never
        changes the mode (back to drawing: Tab, pen or eraser); a running drag is cancelled before (keyPressEvent)."""
        if self.ws.value_tool:
            return self.set_value_tool(None)
        if self.ws.axis_mode:
            return self.set_axis_mode(False)
        if any(self._selection_key()):
            self._apply_selection()
            self._changed()

    def _leave_notes(self):
        for vp in self.ws.viewports:
            vp.notes_tool.cancel()
        self.ws.notes_mode = False

    def set_notes_visible(self, on):
        self.ws.notes_visible = on
        if not on and self.notes_mode:
            self._leave_notes()
        self.toggles_changed.emit()
        self._changed()

    def _edge_under(self, pos, tolerance=PICK_PX, visible=False, only=None):
        """(ref, piece, 3D point) of the nearest line within tolerance pixels, otherwise None - piece: which
                piece of the line is hit. The search is in the core (core/selection.py).
                visible: lines behind a surface do not count (except X-ray) - otherwise on double-click
                a see-through line far behind wins just because it is 1 px closer to the cursor (harbor test 09 Nov)."""
        tr = self._line_hit(pos, tolerance, visible, only=only)
        return None if tr is None else (("line", tr.object, tr.part), tr.position, tr.point)

    def _select_click(self, id, how):
        """Object or surface by click (click on empty space - None - without a key clears everything)."""
        self._apply_selection([id] if id is not None else [], (), how)

    def _select_edge_click(self, ref, how):
        self._apply_selection((), [ref], how)

    def select_linked(self, mode="object"):
        """L ("object") and Shift+L ("all"): everything connected to the selection (_select_linked); Ctrl+L ("loop"):
        the loop following the flow of the net (_select_flow_loop)."""
        if self.ws.component == "point" and self.point_selection:  # via the lines of the points
            self._convert_selection("edge")
            self.select_linked(mode)
            return self._convert_selection("point")
        if mode == "loop":
            return self._select_flow_loop()
        self.edge_selection = list(dict.fromkeys(self.edge_selection + [("line", r[1], r[2]) for r in self.seg_selection]))
        self.seg_selection = []
        return self._select_linked()

    def _select_linked(self):
        """Also select everything connected to the selection: connected is what shares a point (a row of the point
        table of its object - ends, crossings, T-junctions), never by position. Nothing hangs together across
        objects. Without a selection nothing happens."""
        core = self.scene.core
        by_object = {}
        for o, ln in self._shown_lines():
            by_object.setdefault(o.id, (o, []))[1].append(ln)
        chosen = {i for i in self.selection if i in by_object}
        start = {}
        for r in self.edge_selection:
            start.setdefault(r[1], set()).add(r[2])
        refs = []
        for oid, (o, lines) in by_object.items():
            shown = {ln.id: ln for ln in lines}
            seen = set(shown) if oid in chosen else start.get(oid, set()) & set(shown)
            if not seen:
                continue
            users = o.geo.lines.node_at()
            stack = list(seen)
            while stack:
                ln = shown[stack.pop()]
                for k in ln.node:
                    for lid, _k in users.get(int(ln.idx[k]), ()):
                        if lid in shown and lid not in seen:
                            seen.add(lid)
                            stack.append(lid)
            refs += [("line", oid, ln.id) for ln in lines if ln.id in seen]
        self._apply_selection((), refs, "add", activate=False)

    def _select_flow_loop(self):
        """Ctrl+L: loop following the flow of the net (like an edge loop in a poly modeler) - from the selected edges
        straight on at every point: at a crossing (4 edges) the opposite one, at a point with 2 edges the
        other; at points with 3 or more than 4 edges (T-junction, star) and at free ends it stops."""
        pieces = self._line_pieces()
        start = set()
        for k, (_o, ln, a, b, _, _) in enumerate(pieces):
            for r in self.edge_selection:
                if r[0] == "line" and r[2] == ln.id:
                    start.add(k)
            for r in self.seg_selection:
                if r[2] == ln.id and a < r[4] and b > r[3]:
                    start.add(k)
        if not start:
            return
        ends_at = {}
        for k, (_o, _ln, _a, _b, na, nb) in enumerate(pieces):
            ends_at.setdefault(na, []).append((k, 0))
            ends_at.setdefault(nb, []).append((k, 1))

        def leave(k, end):  # direction in which the piece leaves the node
            o, ln, a, b, _, _ = pieces[k]
            pts = read.points(o, ln)
            d = pts[a + 1] - pts[a] if end == 0 else pts[b - 1] - pts[b]
            return d / max(float(np.linalg.norm(d)), 1e-12)

        chosen = set(start)
        for k0 in start:
            for end0 in (0, 1):
                k, end = k0, end0
                while True:
                    node = pieces[k][4 + end]
                    others = [(q, e) for q, e in ends_at[node] if (q, e) != (k, end)]
                    if len(others) + 1 not in (2, 4):
                        break
                    come = -leave(k, end)
                    q, e = max(others, key=lambda qe: float(come @ leave(*qe)))
                    if q in chosen:
                        break
                    chosen.add(q)
                    k, end = q, 1 - e
        refs, segs = [], []
        whole = {}
        for k, (_o, ln, _a, _b, _, _) in enumerate(pieces):
            whole.setdefault(ln.id, []).append(k in chosen)
        for k in sorted(chosen):
            o, ln, a, b, _, _ = pieces[k]
            if all(whole[ln.id]):
                refs.append(("line", o.id, ln.id))
            else:
                segs += self._piece_segs(o, ln, a, b)
        # (a piece that was selected and now belongs to a wholly selected line does not count twice)
        full = {r[2] for r in refs}
        self._apply_selection(self.selection, self.edge_selection + refs, activate=False, pts=self.point_selection,
                              segs=[r for r in self.seg_selection if r[2] not in full] + segs)

    def _rect_samples(self, pts, rect):
        """Points of a polyline that lie in the screen rectangle: (3D points, screen).
        Lines that merely cross the rectangle also hit (pieces are sampled finely)."""
        x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
        screen, ok = self.project(pts)
        if len(pts) < 2 or not ok.any():
            return None
        a, b = screen[:-1], screen[1:]
        near = (ok[:-1] & ok[1:] & (np.maximum(a[:, 0], b[:, 0]) >= x0) & (np.minimum(a[:, 0], b[:, 0]) <= x1)
                & (np.maximum(a[:, 1], b[:, 1]) >= y0) & (np.minimum(a[:, 1], b[:, 1]) <= y1))
        if not near.any():
            return None
        # sample the affected pieces in one step: n+1 points per piece, t from 0 to 1
        idx = np.flatnonzero(near)
        n = np.clip(np.ceil(np.linalg.norm(b[idx] - a[idx], axis=1) / BOX_SAMPLE_PX), 1, 512).astype(int)
        seg = np.repeat(idx, n + 1)
        starts = np.concatenate([[0], np.cumsum(n + 1)[:-1]])
        t = (np.arange(len(seg)) - np.repeat(starts, n + 1)) / np.repeat(n, n + 1)
        P = pts[seg] + t[:, None] * (pts[seg + 1] - pts[seg])
        s, sok = self.project(P)
        inside = sok & (s[:, 0] >= x0) & (s[:, 0] <= x1) & (s[:, 1] >= y0) & (s[:, 1] <= y1)
        return (P[inside], s[inside]) if inside.any() else None

    def _rect_visible(self, rect):
        """Test function for the box selection: (screen points (N, 2), world points (N, 3)) -> (N,) not occluded? The
                depth image of the surfaces and meshes in the box is read ONCE from the graphics card (one rectangle - not one pixel
                per test point); the depth along the viewing direction is compared."""
        meshes = self._pick_items(self._pickables())
        if not meshes or self.renderer is None:
            return lambda xy, pts: np.ones(len(pts), bool)
        x0, y0, _ = self._physical(rect.bottomLeft())
        x1, y1, size = self._physical(rect.topRight())
        self.makeCurrent()
        self.renderer.update_pick(size, self.cam, self._projection(), meshes)
        data, ox, oy = self.renderer.read_pick(x0, y0, x1 - x0 + 1, y1 - y0 + 1)
        data = np.array(data)
        self._unbind_vao()
        self.doneCurrent()
        dpr, eye, view, tol = self.devicePixelRatioF(), self.cam.eye, -self.cam.back, OCCLUDE_TOL * self.cam.dist

        def visible(xy, pts):
            px = np.clip((xy[:, 0] * dpr).astype(int) - ox, 0, data.shape[1] - 1)
            py = np.clip(size[1] - 1 - (xy[:, 1] * dpr).astype(int) - oy, 0, data.shape[0] - 1)
            front = data[py, px]
            return (front[:, 3] < 0.5) | ((front[:, :3].astype(float) - eye) @ view >= (pts - eye) @ view - tol)
        return visible

    def _edges_in_rect(self, rect):
        """[(ref, pieces in the box)] of the lines of the edited objects that touch the rectangle - only visible ones
        (except X-ray). The backdrop never (as in point mode): it is reached by double-click only."""
        frame = (rect.left(), rect.top(), rect.right(), rect.bottom())
        # (the depth image is read only when there are any lines in the box at all)
        found = selection.lines_in_frame(self._vis(), self._cam_projection(), frame, through=self.xray,
                                         only=self._active_strokes() or None,
                                         visible=lambda xy, pts: self._rect_visible(rect)(xy, pts))
        return [(("line", oid, lid), st) for oid, lid, st in found]

    def _meshes_in_rect(self, rect):
        """ids of the meshes visible in the rectangle (pick buffer). X-ray: every mesh checked individually,
        so occluded ones are found too."""
        meshes = self._pick_items([o.id for o in self._visible_meshes()])
        if not meshes or self.renderer is None:
            return []
        x0, y0, _ = self._physical(rect.bottomLeft())
        x1, y1, size = self._physical(rect.topRight())
        groups = [[m] for m in meshes] if self.xray else [self._pick_items(self._pickables())]
        found = []
        self.makeCurrent()
        for group in groups:
            self.renderer.update_pick(size, self.cam, self._projection(), group)
            data, _, _ = self.renderer.read_pick(x0, y0, x1 - x0 + 1, y1 - y0 + 1)
            found += [self.renderer.pick_mesh(int(i)) for i in np.unique(np.round(data[..., 3])) if i > 0]
        self._unbind_vao()
        self.doneCurrent()
        return [m.id for m in found if m.original]

    def _band_select(self, rect, how):
        """Selection rectangle depending on mode: points (1) in it; edges (2): touched lines or sub-edges,
        planes (at their border) and visible meshes; surfaces (3): drawing surfaces, planes, meshes."""
        comp = self.ws.component
        if comp == "point":
            return self._apply_selection((), (), how, activate=False, pts=self._points_in_rect(rect))
        core = self.scene.core
        ids = [p.id for p in (read.planes(core) if self.planes_visible else [])
               if not p.preset and not p.hidden
               and self._rect_samples(np.vstack([p.corners(), p.corners()[:1]]), rect) is not None]
        ids += self._meshes_in_rect(rect)
        if comp == "face":
            ids += [fl.id for o, fl in self._visible_surfaces()
                    if any(self._rect_samples(o.transform.world(line), rect) is not None for line in read.outline(fl, o.geo))]
            return self._apply_selection(ids, (), how, activate=False)
        lines, segs = [], []
        for ref, pieces in self._edges_in_rect(rect):
            ks = node_from(core.objects[ref[1]].geo.line(ref[2]))  # edges = pieces between two nodes
            hit = sorted({int(k) for k in np.searchsorted(ks, pieces, side="right") - 1})
            if len(ks) <= 2 or len(hit) == len(ks) - 1:
                lines.append(ref)
            else:
                segs += [("seg", ref[1], ref[2], ks[k], ks[k + 1]) for k in hit]
        self._apply_selection(ids, lines, how, activate=False, segs=segs)

    # --- Double-click: jump to another object, loops ---
    def jump_to_object(self, pos, how, components=True):
        """Double-click on another object (every mode: point, edge, surface, drawing): it becomes the edited one -
        active, its points appear (_jump_target). Point/edge mode (components): the point or edge that was hit is
        selected (Del removes it at once - the object itself is not selected, Del would take all of it); otherwise
        the object is selected in the outliner and viewport. One selection entry in the undo history. False if there is
        nothing to jump to (then the double-click is meant for the loop)."""
        target = self._jump_target(pos)
        if target is None:
            return False
        ids, surface, text, hit = target
        comp = self._jump_component(pos, hit) if components and self.select_mode else None
        if comp is not None:
            pts, refs, segs = comp
            self._apply_selection((), refs, how, pts=pts, segs=segs)
        else:
            self._apply_selection(ids, (), how)
        if surface is not None:
            self._activate(surface)  # drawing surface as with a click in draw mode, line object stays active
        self.notify(text)
        return True

    def _jump_hit(self, pos):
        """What a double-click at pos lands on: the nearest point, line or paint stroke in the image within the reach
        (Preferences → Input, jump_reach_px) over ALL visible objects - the backdrop too, so a lone point or a short
        stroke far away is hit. -> (kind "point" | "line" | "paint", object id, part id, position) or None.
        Not what lies clearly behind a surface (except X-ray). If a surface or mesh lies under the cursor, a hit beside
        the cursor counts only if it lies in front of it - its own border and the lines drawn on it count only exactly
        under the cursor (LINE_EXACT_PX), otherwise the double-click is meant for the surface."""
        si, proj, x, y = self._vis(), self._cam_projection(), pos.x(), pos.y()
        reach = float(prefs.get("jump_reach_px"))
        through = self.xray
        front = None if through else self._mesh_under(pos)[2]
        margin = 0.0 if front is None else max(0.01 * abs(front), 4.0 * proj.world_per_pixel(abs(front)))
        found = []  # (pixels, depth along the view ray - as the surface's -, kind, object id, part id, position)
        u, r = proj.ray(x, y)

        def take(kind, oid, part, position, point, px):
            depth = float((point - u) @ r)
            if not through and selection.occluded(si, proj, point):
                return
            if front is not None and px > LINE_EXACT_PX and depth >= front - margin:
                return  # beside the cursor and not in front of the surface under it
            found.append((px, depth, kind, oid, part, position))

        for cand in selection.lines_near(si, proj, x, y, reach):
            t = selection.hit_from(proj, cand, x, y)
            take("line", t.object, t.part, t.position, t.point, t.px)
        t = selection.point_under(si, proj, x, y, reach, through=True)
        if t is not None:
            take("point", t.object, t.part, t.position, t.point, t.px)
        for px, oid, sid, point in self._paint_near(pos, reach):
            take("paint", oid, sid, 0, point, px)
        if not found:
            return None
        px, depth, kind, oid, part, position = min(found, key=lambda f: (f[0], f[1]))
        return kind, oid, part, position

    def _paint_near(self, pos, reach):
        """[(pixels, object id, stroke id, world point)] of the shown paint strokes within reach of pos - per stroke
        the nearest place (a stroke of one point is a point)."""
        p = np.array([pos.x(), pos.y()], float)
        out = []
        for o, s in self._shown_lines(include_paint=True):
            if not read.is_paint(s):
                continue
            pts = read.points(o, s)
            if pts is None or not len(pts):
                continue
            xy, ok = self.project(pts)
            if len(pts) == 1:
                d, k, w = float(np.linalg.norm(xy[0] - p)) if ok[0] else np.inf, 0, pts[0]
            else:
                a, ab = xy[:-1], xy[1:] - xy[:-1]
                with np.errstate(invalid="ignore"):
                    t = np.clip(np.einsum("ij,ij->i", p - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-9), 0, 1)
                    dd = np.linalg.norm(a + ab * t[:, None] - p, axis=1)
                dd[~(ok[:-1] & ok[1:]) | np.isnan(dd)] = np.inf
                k = int(np.argmin(dd))
                d, w = float(dd[k]), pts[k] + (pts[k + 1] - pts[k]) * t[k]
            if d < reach:
                out.append((d, o.id, s.id, w))
        return out

    def _jump_component(self, pos, hit):
        """Point/edge mode: what of the object hit by a double-click (_jump_hit) is selected - (points, edges,
        sub-edges) or None (surface mode, paint stroke, nothing near). Point mode: its nearest point; edge mode: its
        nearest edge (a line of a single point: that line)."""
        comp = self.ws.component
        if hit is None or hit[0] == "paint" or comp not in ("point", "edge"):
            return None
        kind, oid, part, position = hit
        si, proj, x, y = self._vis(), self._cam_projection(), pos.x(), pos.y()
        reach = float(prefs.get("jump_reach_px"))
        if comp == "point":
            if kind != "point":
                t = selection.point_under(si, proj, x, y, reach, only={oid}, through=True)
                if t is None:
                    return None
                part, position = t.part, t.position
            return [("pt", oid, part, position)], [], []
        if kind == "point":
            t = selection.line_under(si, proj, x, y, reach, only={oid}, through=True)
            if t is None:
                return [], [("line", oid, part)], []
            part, position = t.part, t.position
        ref = self._edge_component(("line", oid, part), position)
        return ([], [], [ref]) if ref[0] == "seg" else ([], [ref], [])

    def _jump_target(self, pos):
        """Where a double-click at pos jumps: (ids to select - the last one becomes active, drawing surface or
        None, message, hit of _jump_hit or None) - None if nothing lies there or it is already being edited. Point,
        line or paint stroke (_jump_hit, generous reach): its line object; surface: the surface together with its line
        object (a surface belongs to the object of its lines); mesh: the mesh; instance: its source (whoever edits an
        instance edits all)."""
        core = self.scene.core
        hit = self._jump_hit(pos)
        surface = self._mesh_under(pos)[0] if hit is None else None
        if hit is None and surface is None:
            inst = core.objects.get(self._instance_surface_under(pos) or self._instance_line_under(pos))
            src = instances.source_of(core, inst) if instances.is_instance(inst) else None
            if src is None:
                return None
            return [src.id], None, keymap.fmt(tr('Instance: you are editing the source „{0}“ – each of its {1} '
            'instance(s) changes with it. To make one independent: select the '
            'instance, {key:object.convert}.')).format(
                src.name, len(instances.of_source(core, src))), None
        if hit is not None:
            strokes = [hit[1]]
        else:
            o, fl = read.find(core, surface)
            strokes = [o.id] if fl is not None else []
        editing = self._active_strokes()
        if strokes and all(i in editing for i in strokes):
            return None  # their lines are already being edited: loop or surface with its lines
        if not strokes and surface in self.selection:
            return None
        ids = ([surface] if surface is not None else []) + strokes
        names = ", ".join(read.name(core, i) for i in ids)
        return ids, surface if strokes else None, tr("Now editing: {0} – double-click something else to jump on").format(names), hit

    def _draw_click(self, pos, how):
        """A click while drawing (pen, brush, painting) chooses what is drawn on: the plane, surface or mesh under it
        becomes the drawing surface, a line makes its object the one new lines go into; in multi mode it collects
        surfaces (handling of the session - no undo step). What was before is remembered (_before_click): a double-click
        that follows takes it back before it jumps (_draw_double_click)."""
        core = self.scene.core
        self._before_click = self._operation_state()
        obj = self._object_under(pos)  # (id)
        if self.multi_mode and obj is not None and self._is_drawing_surface(obj) and how == "replace":
            self._toggle_multi(obj)
        elif self.multi_mode and obj is None and how == "replace" and self.scene.multi_ids:
            self.scene.multi_ids.clear()  # click into empty space: multi set empty (handling, no undo step)
            self.notify(tr("Multi: no surface left in the set"))
        elif obj is not None and how == "replace":
            # draw mode: a click means "I want to draw here" - only activate, select nothing
            self._activate(obj)
            self.notify((tr("New lines go into: {0}") if read.kind(core, obj) == "lines"
                         else tr("Drawing on: {0}")).format(read.name(core, obj)))
        else:
            self._apply_selection([obj] if obj is not None else [], (), how)

    def _draw_double_click(self, pos, how):
        """Double-click while drawing on a surface or line of another object (also the backdrop): that object becomes
        the edited one (jump_to_object), the surface the drawing surface. Qt delivers a double-click only after its
        first click was released - that click has already acted (_draw_click); its effect is taken back first, so the
        double-click leaves nothing of it behind. Nothing to jump to (it is already being edited): one click. Never a
        stroke, never a scene step (the session's handling is not in the core); the selection change of both clicks
        together is one selection entry in the undo history."""
        self._take_back_click()
        if not self.jump_to_object(pos, how):
            self._draw_click(pos, how)
            self._before_click = None

    def _take_back_click(self):
        """A double-click follows a click that has already acted (_before_click: drawing or edit mode): take its effect
        back, so the double-click decides from the state before it - in edit mode the click may already have selected
        a line of the backdrop and made its object the edited one, then the double-click would see nothing to jump to.
        The selection's undo entry of the click merges with this one (back at the start: none left)."""
        if self._before_click is None:
            return
        before = self._pick_state()
        self._restore_operation_state(self._before_click)
        self.scene.core.pick(before, self._pick_state())
        self._before_click = None

    def _operation_state(self):
        """What a click while drawing or editing can change: the session's handling (drawing surface, plane, active
        object, last plane, multi set, remembered set of edited objects) and the selection."""
        sc = self.scene
        return (sc.active_plane, sc.active_surface, sc.active_object, sc.last_plane, list(sc.multi_ids),
                list(self.selection), list(self.edge_selection), list(self.point_selection), list(self.seg_selection),
                getattr(self.ws, "edit_set", frozenset()))

    def _restore_operation_state(self, state):
        sc = self.scene
        (sc.active_plane, sc.active_surface, sc.active_object, sc.last_plane, sc.multi_ids, self.selection,
         self.edge_selection, self.point_selection, self.seg_selection, self.ws.edit_set) = state

    def select_loop(self, pos, how):
        """Double-click: the ring through the edge under the cursor on the side of the line the click lies on
        (_loops_through), again: the next ring.
        No line, but a drawing surface below: the surface with all its lines."""
        # lines only exactly under the cursor (in dense drawings there is almost one everywhere within the normal snap
        # radius) - beside it the double-click is meant for the drawing surface
        core = self.scene.core
        hit = self._edge_under(pos, tolerance=LINE_EXACT_PX, visible=True)
        if hit is None:
            surface = self._mesh_under(pos)[0]
            if surface is None:
                # (points and edges: a plane only at its border, as with the click)
                plane = self._plane_under(pos)[0] if self.ws.component == "face" else \
                    read.drawing_plane(core.objects.get(self._plane_border_under(pos)))
                if plane is not None:  # plane: with the lines on it
                    refs = self._lines_on_plane(plane)
                    self._apply_selection([plane.id] if not plane.preset else [], refs, how)
                    self.notify(tr("{0} with {1} line(s) on it selected – transformable together").format(plane.name, len(refs)))
                    return
            else:
                o, fl = read.find(core, surface)
                if fl is not None:
                    refs = self._lines_on_surface(o, fl)
                    self._apply_selection([surface], refs, how)
                    self.notify(tr("{0} with {1} line(s) on it selected – transformable together").format(fl.name, len(refs)))
                    return
            hit = self._edge_under(pos, visible=True)
        if hit is None:
            return
        pieces = self._line_pieces()
        graph = self._edge_graph(pieces)
        lid, i = hit[0][2], hit[1]
        start = next((e for e in graph if e[0] == lid and e[1] <= i < e[2]), next((e for e in graph if e[0] == lid), None))
        if start is None:
            return
        owner = {ln.id: (o, ln) for o, ln, *_ in pieces}
        cycles, side = self._loops_through(start, graph, owner, pos, hit)
        last, index = self._fill_last
        index = index + 1 if last == (start, side) and how == "replace" else 0
        self._fill_last = ((start, side), index)
        refs, segs = [], []
        for cid, a, b in cycles[index % len(cycles)]:
            o, ln = owner[cid]
            if a == 0 and b == len(ln.idx) - 1:
                refs.append(("line", o.id, cid))
            else:  # piece up to the shared point (T-junction): its edges as sub-edges, F/X/Del split the line there
                segs += self._piece_segs(o, ln, a, b)
        self._apply_selection((), refs, how, segs=segs)

    LOOP_SIDE_PX = 1.0  # a double-click closer to the line than this (in the image) leans to neither side
    LOOP_PROBE_PX = 2.0  # at least this far beside the line the side is tested (a click right on it: both sides)
    LOOP_PATHS = 200  # at most this many rings through the edge are looked at, shortest first (farm 09.12.: a large
    # ring between small ones came as the 33rd). A count, no clock: the same click gives the same ring on every computer

    def _loops_through(self, start, graph, owner, pos, hit):
        """The rings through the piece start for the double-click at pos -> ([cycles as lists of pieces, the one to
        select first at the front, the others for repeated double-clicks], side: +1/-1 of the line the click lies on
        in the image, 0 right on it).
        Tendency (Felix 11.12.): a double-click slightly beside the line means the ring on that side - the shortest
        ring whose area in the image contains the click; then the shortest on the other side; then the further rings
        (each avoiding the edges of the previous ones). Right on the line: the shortest ring, unfilled outlines
        first, then the one on its other side. Rings that enclose no area (two lines lying on top of each other,
        there and back) are never offered - they cannot be filled and look like a single edge."""
        if graph[start][0] == graph[start][1]:
            return [[start]], 0
        probes, side = self._loop_probes(pos, hit)
        polygon = {}

        def inside(cycle, k):  # does the ring contain probe k in the image? None: cannot be told
            key = tuple(cycle)
            if key not in polygon:
                pts = self._cycle_points(cycle, graph, owner)
                xy, ok = self.project(pts) if pts is not None else (None, None)
                polygon[key] = xy if pts is not None and bool(np.all(ok)) else None
            xy = polygon[key]
            return None if xy is None or probes is None else _inside_polygon(xy, probes[k])

        def flat(cycle):
            pts = self._cycle_points(cycle, graph, owner)
            return pts is None or fill.is_degenerate(pts)

        rings, near, far = [], None, None  # (near: on the clicked side, far: on the other)
        # a probe outside the image hull of the net around the edge lies in no ring (outer rim): not searched for
        outside = self._outside_net(start, graph, owner, probes)
        for cycle in fill.cycles_by_length(graph, start, self.LOOP_PATHS):
            if flat(cycle):
                continue
            rings.append(cycle)
            if probes is None:
                break
            if near is None and inside(cycle, 0):
                near = cycle
            if far is None and inside(cycle, 1):
                far = cycle
            if (near is not None or outside[0]) and (far is not None or outside[1]):
                break
        if not side and rings:  # right on the line: the shortest, unfilled outlines first (they are to be filled)
            core = self.scene.core
            filled = [set(read.outlines(fl, o.geo)) for o in read.line_objects(core) for fl in o.surfaces
                      if fl.kind == ff.KIND]
            open_ = [c for c in rings if {e[0] for e in c} not in filled]
            first = open_[0] if open_ else rings[0]
            k = 0 if inside(first, 0) else 1 if inside(first, 1) else None
            other = None if k is None else next((c for c in rings if c is not first and inside(c, 1 - k)), None)
            near, far = first, other
        further = [c for c in fill.shortest_cycles(graph, start, LOOP_CHOICES) if not flat(c)]
        out = []
        for c in [near, far, *rings[:1], *further, *rings[1:]]:
            if c is not None and c not in out:
                out.append(c)
        return (out[:LOOP_CHOICES] or [[start]]), side

    def _loop_probes(self, pos, hit):
        """Where the side of a double-click on a line is tested: (two image points just beside the hit place - the
        first on the side of the click, the second mirrored to the other - or None, side +1/-1/0)."""
        o = self.scene.core.objects[hit[0][1]]
        pts = read.points(o, o.geo.line(hit[0][2]))
        i = max(0, min(int(hit[1]), len(pts) - 2))
        xy, ok = self.project(np.array([pts[i], pts[i + 1], hit[2]], float))
        along = xy[1] - xy[0]
        length = float(np.linalg.norm(along))
        if not bool(np.all(ok)) or length < 1e-6:
            return None, 0
        normal = np.array([-along[1], along[0]]) / length
        offset = float((np.array([pos.x(), pos.y()], float) - xy[2]) @ normal)
        side = 0 if abs(offset) < self.LOOP_SIDE_PX else (1 if offset > 0 else -1)
        lean = (side or 1) * max(abs(offset), self.LOOP_PROBE_PX) * normal
        return (xy[2] + lean, xy[2] - lean), side

    def _outside_net(self, start, graph, owner, probes):
        """(probe 0, probe 1) -> True where the probe lies outside the convex hull, in the image, of all lines
        connected to the piece start: every ring through start lies within it, so none can contain that probe (a
        double-click beside the outer rim of a net - otherwise the search ran to LOOP_PATHS there)."""
        if probes is None:
            return False, False
        nodes, todo = {graph[start][0]}, [graph[start][0]]
        touching = {}
        for e, (na, nb, _length) in graph.items():
            touching.setdefault(na, []).append(e)
            touching.setdefault(nb, []).append(e)
        pieces = set()
        while todo:
            for e in touching.get(todo.pop(), ()):
                pieces.add(e)
                for nxt in graph[e][:2]:
                    if nxt not in nodes:
                        nodes.add(nxt)
                        todo.append(nxt)
        pts = [read.points(*owner[e[0]])[e[1]:e[2] + 1] for e in sorted(pieces)]
        xy, ok = self.project(np.vstack(pts))
        if not bool(np.all(ok)):  # partly behind the camera: no image hull
            return False, False
        hull = _convex_hull(np.asarray(xy, float))
        return tuple(len(hull) >= 3 and not _inside_polygon(hull, np.asarray(p, float)) for p in probes)

    def _cycle_points(self, cycle, graph, owner):
        """World points of a ring (pieces from _edge_graph, each one starting where the previous one ends - as
        fill.cycles_by_length and shortest_cycles give them) in running order, or None if they do not join."""
        node = graph[cycle[0]][0]
        out = []
        for e in cycle:
            na, nb, _ = graph[e]
            o, ln = owner[e[0]]
            pts = read.points(o, ln)[e[1]:e[2] + 1]
            if na == node:
                out.append(pts[:-1])
                node = nb
            elif nb == node:
                out.append(pts[::-1][:-1])
                node = na
            else:
                return None
        return np.vstack(out) if node == graph[cycle[0]][0] else None

    @staticmethod
    def _piece_segs(o, ln, a, b):
        """Sub-edges of the piece a..b of a line: one per pair of neighbouring knots (a sub-edge is always the piece
        between two neighbouring knots - a longer one would not count as selected, _changed would drop it: the
        ring then showed gaps where a line has a corner of its own inside the piece)."""
        ks = [k for k in node_from(ln) if a <= k <= b]
        return [("seg", o.id, ln.id, p, q) for p, q in zip(ks[:-1], ks[1:])]

    def _line_pieces(self):
        """The shown lines split at the knots they share with other shown lines (crossing, T-junction) into pieces
        [(object, line, a, b, node_a, node_b)]. Node = (object id, row of the point table) - connected is only what
        names the same row, never by position."""
        lines = [(o, ln) for o, ln in self._shown_lines() if len(ln.idx) >= 2]
        count = {}
        for o, ln in lines:
            for row in {int(ln.idx[k]) for k in ln.node}:
                count[(o.id, row)] = count.get((o.id, row), 0) + 1
        out = []
        for o, ln in lines:
            ks = node_from(ln)
            node = lambda k: (o.id, int(ln.idx[k]))
            cuts = [k for k in ks[1:-1] if count.get(node(k), 0) > 1]
            bounds = [0, *cuts, len(ln.idx) - 1]
            out += [(o, ln, a, b, node(a), node(b)) for a, b in zip(bounds[:-1], bounds[1:])]
        return out

    def _edge_graph(self, pieces):
        """Curve net as a graph for loops: {(line id, a, b): (node_a, node_b, length)} from _line_pieces."""
        graph = {}
        for o, ln, a, b, na, nb in pieces:
            pts = read.points(o, ln)
            graph[(ln.id, a, b)] = (na, nb, float(np.linalg.norm(np.diff(pts[a:b + 1], axis=0), axis=1).sum()))
        return graph

    def _lines_on_plane(self, plane):
        """References of the shown lines (and painting) lying entirely in the plane (read.Plane) - within its rectangle
        or painted on it."""
        tol = ON_SURFACE_TOL * max(plane.size_u, plane.size_v, 1e-9)
        out = []
        for o, ln in self._shown_lines(include_paint=True):
            if read.is_paint(ln) and read.plane(ln) == plane.id:
                out.append(("line", o.id, ln.id))
                continue
            pts = read.points(o, ln)
            d = (pts - plane.origin) @ plane.normal
            if len(pts) and np.all(np.abs(d) <= tol) and (plane.preset or all(plane.contains(p) for p in pts)):
                out.append(("line", o.id, ln.id))
        return out

    def _lines_on_surface(self, o, fl):
        """References of the shown lines of a surface: the lines it hangs on (border, net, cross-sections,
        longitudinal lines) and the lines drawn on it - what moves when the surface is moved."""
        lines = (o.geo.line(lid) for lid in sorted(o.geo.lines.inputs(fl)[2]))
        return [("line", o.id, ln.id) for ln in lines if ln is not None and self._curve_shown(o, ln)]
