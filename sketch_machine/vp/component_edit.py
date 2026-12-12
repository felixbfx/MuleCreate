"""Edit mode points/edges: find components, insert, convert. Points are (line id, place) of the core: a point
reference ("pt", object id, line id, place) names the row ln.idx[place] of the object's point table."""
from .common import *  # noqa: F401,F403
from .. import keymap
from ..i18n import tr
from ..core import selection, read
from ..core.tool import node as node_from


class ComponentEditMixin:
    # --- Components: point (1) / edge (2) / surface (3) in selection mode ---
    def set_component(self, comp):
        """Switch selection mode; the selection is converted (edge -> its points, points -> edges
        with both ends selected, surface -> its lines), as in Houdini."""
        if comp == self.ws.component:
            return
        self._convert_selection(comp)
        self.ws.component = comp
        self._select_hover = None
        self.notify(tr("Edit: {0} (1 points · 2 edges · 3 surfaces)").format(COMPONENT_NAMES[comp]))
        self.toggles_changed.emit()
        self._changed()

    def set_knot_mode(self, mode):
        """Drag points: auto (as the line bends at the point), soft (always soft) or hard (always hard)."""
        self.ws.knot_mode = mode
        self.ws.target_cache = (None, None)  # rebuild transform target
        self.toggles_changed.emit()
        self.notify({"auto": tr("Drag points: automatic – soft on curves, hard at corners"),
                     "soft": tr("Drag points: always soft"), "hard": tr("Drag points: always hard")}[mode])

    def _line_of(self, ref):
        """(line object, line) of a reference ("line" / "pt" / "seg", object id, line id, …) in the core, otherwise
        None. Painting strokes are no lines: they have no points."""
        o = self.scene.core.objects.get(ref[1])
        ln = o.geo.line(ref[2]) if o is not None and o.kind == "lines" else None
        return None if ln is None else (o, ln)

    def _valid_points(self):
        """[(reference, (object, line))] of the selected points that still exist (at a knot of their line)."""
        out = []
        for r in self.point_selection:
            hit = self._line_of(r)
            if hit is not None and r[3] in node_from(hit[1]):
                out.append((r, hit))
        return out

    def _valid_segs(self):
        """[(reference, (object, line))] of the selected sub-edges that still exist (between two neighbouring knots)."""
        out = []
        for r in self.seg_selection:
            hit = self._line_of(r)
            if hit is not None:
                ks = node_from(hit[1])
                if any((r[3], r[4]) == (a, b) for a, b in zip(ks[:-1], ks[1:])):
                    out.append((r, hit))
        return out

    def _point_row(self, ref):
        """(object id, row of its point table) of a point reference, otherwise None - one point, however many lines
        name it."""
        hit = self._line_of(ref)
        if hit is None or not 0 <= ref[3] < len(hit[1].idx):
            return None
        return ref[1], int(hit[1].idx[ref[3]])

    def _point_pos(self, ref):
        """World position of a point reference, otherwise None."""
        row = self._point_row(ref)
        return None if row is None else self.scene.core.objects[row[0]].world()[row[1]]

    def _unique_points(self, refs):
        """Point references without duplicates: a point that several lines name (the same row) counts once."""
        out, seen = [], set()
        for r in dict.fromkeys(refs):
            row = self._point_row(r)
            if row is None or row in seen:
                continue
            out.append(r)
            seen.add(row)
        return out

    def _active_strokes(self):
        """ids of the line objects whose points are shown: the active one, the selected ones and everything under selected
        nulls. Empty: none active (then all).
        Whoever has selected several objects and then clicks a point loses the object selection that way - the points of the
        other objects stay anyway (remembered set ws.edit_set): it holds until objects are selected again
        (new set), the active object no longer belongs to it or edit mode is left (harbor test 10.11.: after
        the first point only the points of the most recently active object were selectable)."""
        sc = self.scene
        core = sc.core
        live = {o.id for o in read.line_objects(core)}
        active = {sc.active_object} & live
        chosen = set()
        for i in self.selection:
            o = core.objects.get(i)
            if o is not None:
                chosen |= {i, *(core.below(i) if o.kind == "null" else ())} & live
        kept = getattr(self.ws, "edit_set", frozenset())
        if chosen:
            kept = self.ws.edit_set = frozenset(chosen | active)
        elif kept and (not self.select_mode or not active or not active <= kept):
            kept = self.ws.edit_set = frozenset()
        out = active | chosen | kept
        # objects of selected points, sub-edges and edges: their points never vanish from under the selection
        out |= {r[1] for r in (*self.point_selection, *self.seg_selection, *self.edge_selection)} if out else set()
        return frozenset(out & live)

    def _point_under(self, pos, tolerance=POINT_PX):
        """Point reference under the cursor (not clearly behind a drawing surface), otherwise None. The search is in
                the point table of the core (core/selection.py) - among the points of the edited objects."""
        tr = selection.point_under(self._vis(), self._cam_projection(), pos.x(), pos.y(), tolerance,
                                 only=self._active_strokes() or None)
        return None if tr is None else ("pt", tr.object, tr.part, tr.position)

    def _edge_component_under(self, pos):
        """Edge under the cursor: the whole line or - if it has corners - the piece between two points. Only lines of the
        edited objects (as in point mode) - the backdrop is reached by double-click or Shift-click (_take_along)."""
        hit = self._edge_under(pos, visible=True, only=self._active_strokes() or None)
        if hit is None:
            return None
        return self._edge_component(hit[0], hit[1])

    def _edge_component(self, ref, piece):
        """The edge of the line ref at its piece: the whole line or - if it has corners - the piece between two points."""
        ks = node_from(self.scene.core.objects[ref[1]].geo.line(ref[2]))
        if len(ks) <= 2:
            return ref
        k = max(0, min(int(np.searchsorted(ks, piece, side="right")) - 1, len(ks) - 2))
        return ("seg", ref[1], ref[2], ks[k], ks[k + 1])

    def _component_hover(self, pos):
        comp = self.ws.component
        if comp == "point":
            ref = self._point_under(pos)
        elif comp == "edge":
            ref = self._edge_component_under(pos)
        else:
            return None
        return (ref, None) if ref is not None else None

    def _aid_under(self, pos):
        """Plane (only at its border) or mesh under the cursor (drawing surfaces belong in surface mode)."""
        id = self._plane_border_under(pos) or self._mesh_under(pos)[0]
        return id if read.kind(self.scene.core, id) in ("plane", "mesh") else None

    def _component_click(self, pos, how):
        comp = self.ws.component
        null = self._null_under(pos)  # axis cross of a null: clickable in every mode (like an object)
        if null is not None:
            return self._select_click(null, how)
        if comp == "point":
            if how == "remove" and (line := self._insert_hit(pos)) is not None:
                return self._insert_point(line)  # Ctrl + click on a line: insert point
            ref = self._point_under(pos)
            if ref is not None:
                return self._apply_selection((), (), how, pts=[ref])
            if how == "add" and self._take_along(pos):
                return
            return self._select_click(self._instance_line_under(pos) or self._aid_under(pos), how)
        if comp == "edge":
            ref = self._edge_component_under(pos)
            editing = self._active_strokes()  # (empty means "all": then there is no backdrop)
            if how == "add" and editing and (ref is None or ref[1] not in editing) and self._take_along(pos):
                return  # Shift-click on a line of the backdrop: its object is edited along
            if ref is not None and ref[0] == "seg":
                return self._apply_selection((), (), how, segs=[ref])
            if ref is not None:
                return self._select_edge_click(ref, how)
            if how == "add" and self._take_along(pos):
                return
            return self._select_click(self._instance_line_under(pos) or self._aid_under(pos), how)
        # Surfaces: drawing surfaces, planes, meshes; a copy in front (symmetry, array) selects its generator
        self._select_click(self._instance_surface_under(pos) or self._instance_line_under(pos)
                           or self._surface_under(pos)[0], how)

    def _take_along(self, pos):
        """Shift-click in point/edge mode on a line of the backdrop: its object is edited along (like
                Shift+double-click). Only on an exact hit on the line - own points and lines take precedence, they have
                already been checked before (PLAN.md, decision 5)."""
        hit = self._edge_under(pos, tolerance=LINE_EXACT_PX, visible=True)
        if hit is None:
            return False
        owner = self.scene.core.objects.get(hit[0][1])
        editing = self._active_strokes()
        if owner is None or owner.kind != "lines" or not editing or owner.id in editing:
            return False
        # "add": what has been edited so far stays - also the merely active object that is not in the selection
        keep = [i for i in sorted(editing) if i not in self.selection]
        if keep:
            self.selection = list(self.selection) + keep
        return bool(self.jump_to_object(pos, "add", components=False))

    def _insert_hit(self, pos):
        """The line (hit of _edge_under) into which Ctrl + pressing here inserts a point, otherwise None: point mode, no
        point and no null under the cursor. Asked by the click, by the drag and by the preview while hovering."""
        if self.ws.component != "point" or self._null_under(pos) is not None or self._point_under(pos) is not None:
            return None
        hit = self._edge_under(pos)
        return hit if hit is not None and self._line_of(hit[0]) is not None else None

    def _insert_preview(self, pos):
        """Ctrl held in point mode: the point in space where a press would insert one, otherwise None."""
        if not self._ctrl or not self.select_mode or self.ws.value_tool or pos is None:
            return None
        hit = self._insert_hit(pos)
        return hit[2] if hit is not None else None

    def _insert_drag(self, pos):
        """Ctrl + pressing on a line and dragging on: insert a point there and move it at once, parallel to the screen
        (as with the middle of the gizmo). Inserting and moving are one undo step each. -> has a drag begun?"""
        hit = self._insert_hit(pos) if self._press_how == "remove" and not self.ws.axis_mode else None
        if hit is None:
            return False
        self._insert_point(hit)
        self._begin_transform(("center",), pos, self.transform_target, grab=hit[2])
        self._ctrl_used = True  # (Ctrl meant the inserting, it does not snap the movement as well)
        return True

    def _point_drag(self, pos):
        """Pressing on a point and dragging: the point moves at once, parallel to the screen at its depth - with the rest
        of the selection if it belongs to it, otherwise it is selected first. Only points one sees (or has selected).
        Shift and Ctrl are the selection rectangle. -> has a drag begun?"""
        if self.ws.component != "point" or self._press_how != "replace" or self.ws.axis_mode:
            return False
        ref = self._point_under(pos)
        if ref is None:
            return False
        at, chosen = self._point_pos(ref), self._is_chosen_point(ref)
        if not chosen and not self.xray and selection.occluded(self._vis(), self._cam_projection(), at):
            return False
        if not chosen:
            self._apply_selection((), (), "replace", pts=[ref])
        self._begin_transform(("center",), pos, self.transform_target, grab=at)
        return True

    def _is_chosen_point(self, ref):
        """Is this point (row of the point table) selected - also when another line names it?"""
        return self._point_row(ref) in map(self._point_row, self.point_selection)

    def _beneath_gizmo(self, pos):
        """Is there something a click through a handle of the gizmo can select? Points and edges: only those; surface
        mode: a surface, a mesh or a copy (planes lie behind everything and do not count)."""
        if self.ws.axis_mode:
            return False
        if self.ws.component != "face":
            return self._component_hover(pos) is not None
        return (self._instance_surface_under(pos) or self._instance_line_under(pos) or self._mesh_under(pos)[0]) is not None

    def _insert_point(self, hit):
        """Insert a point where the line was hit (_insert_hit) and select it."""
        from ..core import tool as wz
        core = self.scene.core
        o, ln = self._line_of(hit[0])
        _, i, t = wz.next_position(o.geo.points(ln), o.transform.local(hit[2]))
        geo, k = wz.node_inserted(o.geo, ln.id, i, t)  # (as components.insert_point)
        core.write(o.id, geo=geo)
        core.step()
        self._changed()
        # remembered pivot no longer applies: the point numbers have shifted, the new point often has the same
        # number as the previously selected one - the gizmo then stayed there (harbor test 09.11.)
        self.ws.selection_pivot = None
        self.ws.target_cache = (None, None)
        self._apply_selection((), (), "replace", pts=[("pt", hit[0][1], hit[0][2], k)])
        self.notify(keymap.fmt(tr('Point inserted – move, round ({key:surface.bevel}) …')))

    def _points_in_rect(self, rect):
        """Visible points in the selection rectangle (occluded ones only in X-ray mode)."""
        found = selection.points_in_frame(self._vis(), self._cam_projection(), (rect.left(), rect.top(), rect.right(), rect.bottom()),
                                         only=self._active_strokes() or None, through=self.xray,
                                         visible=lambda xy, pts: self._rect_visible(rect)(xy, pts))
        return [("pt", oid, lid, k) for oid, lid, k in found]

    def _convert_selection(self, comp):
        """Convert the selection to another mode (see set_component). Points and edges are rows and lines of the core:
        an edge counts as chosen from points when the rows at both its ends are chosen."""
        core = self.scene.core
        surfaces = [k for k in self.selection if read.kind(core, k) == "surface"]
        if comp == "face":  # points drop out; lines, edges and surfaces stay
            self.point_selection = []
            # ... and every surface whose describing lines are ALL selected is added (recording 10.11. 22:10:
            # select all lines of an object, go to surface mode - the surfaces should come along for duplicating)
            chosen = {(r[1], r[2]) for r in self.edge_selection if r[0] == "line"}
            if chosen:
                have = set(self.selection)
                more = [fl.id for o in read.line_objects(core) for fl in o.surfaces
                        if fl.id not in have and read.shown(core, fl.id)
                        and (ids := read.border_lines(fl)) and all((o.id, i) in chosen for i in ids)]
                if more:
                    self.selection = list(self.selection) + more
            return
        refs = [r for r in self.edge_selection if self._line_of(r) is not None]
        for k in surfaces:  # surface -> its lines
            o, fl = read.find(core, k)
            refs += self._lines_on_surface(o, fl)
        refs = list(dict.fromkeys(refs))
        self.selection = [i for i in self.selection if i not in surfaces]
        if comp == "point":
            pts = list(self.point_selection)
            for r in refs:
                pts += [("pt", r[1], r[2], k) for k in node_from(self._line_of(r)[1])]
            pts += [("pt", r[1], r[2], k) for r, _ in self._valid_segs() for k in (r[3], r[4])]
            self.point_selection = self._unique_points(pts)
            self.edge_selection, self.seg_selection = [], []
            return
        # -> edges: from points the edges whose two ends are both selected
        segs = list(self.seg_selection)
        if self.point_selection:
            chosen = {row for row in map(self._point_row, self.point_selection) if row is not None}
            for o in read.line_objects(core):
                for ln in o.geo.lines:
                    if len(ln.idx) < 2:
                        continue
                    ks = node_from(ln)
                    parts = list(zip(ks[:-1], ks[1:]))
                    hit = [(a, b) for a, b in parts
                           if (o.id, int(ln.idx[a])) in chosen and (o.id, int(ln.idx[b])) in chosen]
                    if hit and len(hit) == len(parts):
                        refs.append(("line", o.id, ln.id))
                    else:
                        segs += [("seg", o.id, ln.id, a, b) for a, b in hit]
        self.edge_selection = list(dict.fromkeys(refs))
        self.seg_selection = list(dict.fromkeys(segs))
        self.point_selection = []

    def _materialize_segments(self):
        """Line commands (X, F, copy, group ...) on partial edges: the line is split at the ends of the chosen pieces
                so that the command gets real lines - written into the core (core/delete.pieces_as_lines),
                in the undo step of the command; the command closes it (if it aborts, _cancelled takes everything back)."""
        from ..core import delete
        segs = self._valid_segs()
        self.seg_selection = []
        if not segs:
            return False
        lines = delete.pieces_as_lines(self.scene.core, [(r[1], r[2], r[3], r[4]) for r, _hit in segs])
        self.edge_selection = list(dict.fromkeys(self.edge_selection + [("line", oid, lid) for oid, lid in lines]))
        self._changed()
        return True

    def _net_marks(self):
        """Connection display: ([connected points], [open line ends], [other points]). Connected is every point
        where it continues: shared points of several lines and points in the middle of a line (corners, inserted ones,
        e.g. with Ctrl+click on a border line) - only free line ends are open. The third list stays empty.
        Which points these are is derived in the core at the lines of an object (selection.marks); where they stand,
        its point table says - a drag asks nothing anew, it only reads the places."""
        si, sw = self._vis(), self._switches()
        active = self._active_strokes()
        shared, free = [], []
        for o in self.scene.core.objects.values():
            if o.kind != "lines" or (active and o.id not in active) or not si.shows(o.id):
                continue
            fixed_, unfixed = selection.marks(o, sw)
            if len(fixed_) or len(unfixed):
                world = o.world()
                shared += list(world[fixed_])
                free += list(world[unfixed])
        return shared, free, []

    MARK_CROWD_MIN = 0.3  # point marks shrink at most this far when they are dense (fraction of their size)

    def _mark_crowd(self, pts):
        """Factor (MARK_CROWD_MIN ... 1) for the size of the point marks: if the points are denser in the image than a mark
        is large, the marks shrink - zoomed out they would otherwise clump into black blots that
        cover the object (artist 12.11.). Measure: how many points share one mark-sized cell in the image; if each
        has its own (zoomed in close), the full size stays."""
        if len(pts) < 8:
            return 1.0
        screen, ok = self.project(np.array(pts))
        w, h = self.width(), self.height()
        inside = ok & (screen[:, 0] >= 0) & (screen[:, 0] <= w) & (screen[:, 1] >= 0) & (screen[:, 1] <= h)
        n = int(inside.sum())
        if n < 8:
            return 1.0
        # grid in mark size: if many points share a cell, they are denser than a mark is large
        cell = 14.0
        cells = np.floor(screen[inside] / cell).astype(np.int64)
        occupied = len(np.unique(cells[:, 0] * 100003 + cells[:, 1]))
        return float(min(1.0, max(self.MARK_CROWD_MIN, np.sqrt(occupied / n))))

    def _draw_net_marks(self, p, plain=True):
        """Connected points (shared and in the middle of a line) filled, open line ends as open rings;
        plain: point mode (stronger), otherwise subtle (edge mode). Every point has a narrow halo in background color:
        it separates it from the line it sits on - on black, colored (border) and light lines, on paper as
        on the chalkboard."""
        marks = getattr(self, "_frame_marks", None)  # this image, without occluded ones (paintGL)
        shared, free, rest = (marks[0], marks[1], []) if marks is not None else self._net_marks()
        crowd = self._mark_crowd(shared + free + rest)
        if not plain:  # edge mode: strongly toned down, only in stroke color (pencil on paper, chalk at night)
            # with a narrow halo in background color: on a line in stroke color (white brush line on the
            # chalkboard, pencil on paper) the point would otherwise be invisible (harbor test 10.11.)
            color, halo = QColor(theme.STROKE_COLOR), QColor(theme.PAPER)
            for pts, filled in ((shared + rest, True), (free, False)):
                if not pts:
                    continue
                screen, ok = self.project(np.array(pts))
                r = (EDGE_MARK_R if filled else EDGE_MARK_R + 0.6) * self.ws.point_scale * crowd
                spots = [QPointF(x, y) for (x, y), visible in zip(screen, ok) if visible]
                hof = EDGE_MARK_HALO * crowd
                p.setPen(Qt.NoPen if filled else QPen(halo, (1.1 + 2 * EDGE_MARK_HALO) * crowd))
                p.setBrush(halo if filled else Qt.NoBrush)
                for q in spots:
                    p.drawEllipse(q, r + (hof if filled else 0.0), r + (hof if filled else 0.0))
                p.setPen(Qt.NoPen if filled else QPen(color, 1.1 * max(crowd, 0.6)))
                p.setBrush(color if filled else Qt.NoBrush)
                for q in spots:
                    p.drawEllipse(q, r, r)
            return
        scale = POINT_SCALE * self.ws.point_scale * crowd
        for pts, core, r in ((shared + rest, MARK_DARK, 3.8), (free, None, 3.8)):
            if not pts:
                continue
            screen, ok = self.project(np.array(pts))
            for (x, y), visible in zip(screen, ok):
                if visible:
                    if core is None:  # open end: light core with dark circle
                        _point_mark(p, QPointF(x, y), r * scale, MARK_LIGHT, plain)
                        p.setPen(QPen(MARK_DARK, 1.6 * scale))
                        p.setBrush(Qt.NoBrush)
                        p.drawEllipse(QPointF(x, y), r * scale, r * scale)
                    else:
                        _point_mark(p, QPointF(x, y), r * scale, core, plain)

    def _draw_hardness(self, p):
        """Hardness tool (K) on: a square around every angular point (the lines kink there), the stronger the harder.
        The hardness is read from the shape (core/shapes.hard_points), not stored."""
        if self.ws.value_tool != "hardness":
            return
        from ..core import shapes
        si, active = self._vis(), self._active_strokes()
        pts, hard = [], []
        for o in self.scene.core.objects.values():
            if o.kind != "lines" or (active and o.id not in active) or not si.shows(o.id):
                continue
            rows, h = shapes.hard_points(o.geo)
            if len(rows):
                pts.append(o.world()[rows])
                hard.append(h)
        if not pts:
            return
        screen, ok = self.project(np.vstack(pts))
        p.setBrush(Qt.NoBrush)
        for (x, y), visible, h in zip(screen, ok, np.concatenate(hard)):
            if not visible:
                continue
            color = QColor(theme.GRAPHITE)
            color.setAlphaF(0.3 + 0.7 * float(h))
            p.setPen(QPen(color, 0.8 + 1.0 * float(h)))
            p.drawRect(QRectF(x - 6.0, y - 6.0, 12.0, 12.0))

    def _draw_points(self, p):
        """Point mode: shared points filled, open ends as a ring; selected ones terracotta, the one under the cursor with
        a green ring; with the hardness tool (K) a square at every angular point."""
        chosen = [q for q in (self._point_pos(r) for r in self.point_selection) if q is not None]
        self._draw_net_marks(p)
        self._draw_hardness(p)
        if chosen:
            s, sok = self.project(np.array(chosen))
            for (x, y), visible in zip(s, sok):
                if visible:
                    _point_mark(p, QPointF(x, y), 4.6 * POINT_SCALE * self.ws.point_scale, theme.TERRACOTTA, True)
        hover = self._select_hover[0] if self._select_hover else None
        if hover is not None and hover[0] == "pt" and (q := self._point_pos(hover)) is not None:
            s, sok = self.project(q[None])
            if sok[0]:
                p.setPen(QPen(CONNECT_COLOR, 2))
                p.setBrush(Qt.NoBrush)
                ring = 7.0 * POINT_SCALE * self.ws.point_scale + 1.5
                p.drawEllipse(QPointF(*s[0]), ring, ring)


POINT_SCALE = 0.7  # point mode: base size of the point symbols (plus the slider View -> Point size)
EDGE_MARK_R = 2.0  # edge mode: points small, only in stroke color
EDGE_MARK_HALO = 1.3  # ... with a halo of this width in background color (px) so they are visible on any line
MARK_DARK = QColor(34, 33, 31)  # point symbols: same in both modes - dark core, white ring, dark outer edge
MARK_LIGHT = QColor(252, 251, 248)


def _point_mark(p, at, r, fill, strong=True):
    """A point symbol as in CAD programs: dark outer edge, white ring, core in fill. A part of it always contrasts
    with what lies underneath (dark or colored lines, light surfaces, paper, chalkboard)."""
    alpha = 1.0 if strong else 0.85
    outer = QColor(MARK_DARK)
    outer.setAlphaF(0.75 * alpha)
    ring = QColor(MARK_LIGHT)
    ring.setAlphaF(alpha)
    core = QColor(fill)
    core.setAlphaF(alpha)
    p.setPen(QPen(outer, 1.0))
    p.setBrush(ring)
    ring = r * (2.6 / 3.8)  # white ring grows with the point
    p.drawEllipse(at, r + ring, r + ring)
    p.setPen(Qt.NoPen)
    p.setBrush(core)
    p.drawEllipse(at, r, r)
