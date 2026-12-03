"""Null objects and generators in the viewport: create (Alt+G, Objects menu), reparent (outliner), dissolve (Shift+G),
draw as an axis cross and click."""
from .common import *  # noqa: F401,F403
from .. import arrays, generators, instances
from .. import keymap
from ..i18n import tr
from ..core import read

NULL_PICK_PX = 9  # a click this close to the axis cross counts as a hit
NULL_AXIS_PX = 26  # length of the axes on screen (same size at every distance)
KIND_NAMES = {"null": "Null", "symmetry": tr("Symmetry"), "array": "Array", "instance": tr("Instance")}


class NullMixin:
    # --- Create, reparent, dissolve ---
    def create_null(self, kind="null"):
        """Alt+G (null) or Objects menu: new null/generator; the selected objects go under it (core/hierarchy.py,
        one undo step). A null sits in the middle of the selection. Symmetry and array take position and rotation of
        the selected null (or of the null the selection lies in), otherwise they sit at the world origin (there lies
        the mirror plane or the pivot - moving in axis mode Alt+A, the objects then stay put). Without a selection a
        generator gets an empty stroke object that is drawn into from now on."""
        from ..core import hierarchy as gl
        from ..core.model import ONE, Transform
        core = self.scene.core
        picked = gl.tree_selection(core, self.selection)
        transform = ONE
        if kind == "null" and picked:
            box = gl.box(core, picked)
            if box is not None:
                transform = Transform(np.eye(3), (box[0] + box[1]) / 2)
        parent = gl.shared_parent(core, picked) if picked else None
        frame = None
        if kind != "null":  # the only selected null, otherwise the null the selection lies in
            nulls = [i for i in picked if core.objects[i].kind == "null"]
            frame = core.objects.get(nulls[0] if len(nulls) == 1 else parent)
            if frame is not None:
                transform = Transform(frame.transform.axes, frame.transform.t)
        params = generators.default_params(kind)
        if kind == "symmetry":
            params["side"] = gl.mirror_side(core, transform, params["plane"], picked)
        nid = core.new_id()
        name = gl.unique_name(core, KIND_NAMES[kind], "null")
        gl.null_created(core, nid, kind, name, transform, parent, picked, params or None)
        made = ""
        if not picked and kind != "null":
            from ..core import draw
            self.scene.active_object = draw.new_object(core, parent=nid)  # (in the same step; becomes the active object)
            made = tr(" – new lines go into “{0}” below it").format(core.objects[self.scene.active_object].name)
        core.step()
        self.selection, self.edge_selection, self.point_selection, self.seg_selection = [nid], [], [], []
        self.ws.target_cache = (None, None)
        where = (tr("at the center of the selection") if kind == "null" and picked else
                 tr("on “{0}”").format(frame.name) if frame is not None else tr("at the world origin"))
        self.notify(tr("{0} “{1}” {2} with {3} object(s){4}").format(KIND_NAMES[kind], name, where, len(picked), made))
        self._changed()
        return nid

    def set_parent(self, ids, null_id):
        """Outliner (drag): put objects under the null null_id (None: top level) - one undo step, written to the core
        (core/hierarchy.reparented: no surfaces, planes, flipbook drawings, no cycles)."""
        from ..core import hierarchy
        core = self.scene.core
        moved = hierarchy.reparented(core, ids, null_id)
        if not moved:
            return
        core.step()
        null = core.objects.get(null_id) if null_id is not None else None
        self.ws.target_cache = (None, None)
        self.notify(tr("{0} object(s) ").format(len(moved)) + (tr("under “{0}”").format(null.name) if null else tr("to the top level")))
        self._changed()

    def set_null_color(self, ids, rgb):
        """Outliner (right-click -> color): color strip of the selected nulls (None: none) - one undo step."""
        from ..core import hierarchy
        core = self.scene.core
        if not hierarchy.null_color_set(core, ids, rgb):
            return
        core.step()
        self._changed()

    def dissolve_null(self):
        """Shift+G: dissolve selected nulls - the objects below them stay where and as they are (one undo step)."""
        from ..core import hierarchy as gl
        core = self.scene.core
        nulls = [i for i in self.selection if read.kind(core, i) == "null" and not instances.is_instance(core.objects[i])]
        if not nulls:
            return self.notify(tr("Ungroup: first select a null, a symmetry or an array"))
        kids = gl.dissolved(core, nulls)
        core.step()
        self.selection = [i for i in kids if i in core.objects]
        self.ws.target_cache = (None, None)
        self.notify(tr("{0} group(s) dissolved – {1} object(s) one level up").format(len(nulls), len(kids)))
        self._changed()

    # --- Instances (rebuild plan step 5, instances.py) ---
    def create_instance(self):
        """Ctrl+Alt+D: instance of the chosen line objects, meshes or nulls - the same lines, surfaces and painting
                once more, with its own transform (core/objects.instance_created, one undo step). The instance first lies on
                its source and is selected afterwards (move with the gizmo). From an instance another
                instance of the same source arises (with its transform)."""
        from ..core import hierarchy as gl
        from ..core import objects
        core = self.scene.core
        tree = gl.tree_selection(core, self.selection)
        sources, twins = [], []
        for i in tree:
            o = core.objects[i]
            if instances.is_instance(o):
                if instances.source_of(core, o) is not None:
                    twins.append(i)
            elif (o.kind == "lines" and o.settings.get("flipbook") is None and o.geo.lines) or o.kind == "null" \
                    or (o.kind == "mesh" and not read.mesh_missing(o)):
                sources.append(i)
        if not sources and not twins:
            return self.notify(tr("Instance: first select a stroke object, a mesh or a null (object mode or outliner)"))
        made = []
        for i in sources:
            o = core.objects[i]
            made.append(objects.instance_created(core, core.new_id(), i, gl.unique_name(core, tr("{0} Instance").format(o.name), "null"),
                                                 parent=o.parent))
        for i in twins:
            n, src = core.objects[i], instances.source_of(core, core.objects[i])
            made.append(objects.instance_created(core, core.new_id(), src.id, gl.unique_name(core, tr("{0} Instance").format(src.name), "null"),
                                                 parent=n.parent, transform=n.transform))
        core.step()
        self.selection, self.edge_selection, self.point_selection, self.seg_selection = made, [], [], []
        self.ws.target_cache = (None, None)
        self.gizmo.tool = "translate"
        if not self.select_mode:
            self.set_select_mode(True)
        self.notify(keymap.fmt(tr('{0} instance(s) created – they lie on their source: move them with the gizmo. '
        'Changing the source changes every instance; {key:object.convert} makes an '
        'instance independent.')).format(len(made)))
        self._changed()
        return made

    def make_instances_real(self):
        """Alt+C on instances: make independent - real copy in the place of the instance (core/objects.standalone,
                one undo step). Returns True if instances were chosen."""
        from ..core import hierarchy as gl
        from ..core import objects
        core = self.scene.core
        picked = [i for i in self.selection if i in core.objects and instances.is_instance(core.objects[i])]
        if not picked:
            return False
        created, lost = [], 0
        for i in picked:
            new = objects.standalone(core, i, lambda: gl.unique_name(core, "Stroke", "lines"))
            created += new
            lost += not new
        core.step()
        self.selection = [i for i in created if i in core.objects and core.objects[i].parent not in created]
        self.edge_selection, self.point_selection, self.seg_selection = [], [], []
        self.ws.target_cache = (None, None)
        self.notify(tr("{0} instance(s) made independent").format(len(picked) - lost)
                    + (tr(" – {0} without a source (deleted?) skipped").format(lost) if lost else ""))
        self._changed()
        return True

    def convert_generators(self):
        """Alt+C: turn selected generators (or those in selected nulls) into real geometry (core/convert.py) – one
        undo step. On instances: make them independent."""
        from ..core import hierarchy as gl
        from ..core import convert
        if self.make_instances_real():
            return
        core = self.scene.core
        gen = lambda o: o.kind == "null" and read.null_kind(o) in ("symmetry", "array")
        picked = [core.objects[i] for i in self.selection if i in core.objects and core.objects[i].kind == "null"]
        gens = [o.id for o in picked if gen(o)]
        gens += [d for o in picked if read.null_kind(o) == "null" for d in core.below(o.id) if gen(core.objects[d])]
        top = [g for g in dict.fromkeys(gens) if not any(a.id in gens for a in read.ancestors(core, g))]  # the outer one does the inner one
        if not top:
            return self.notify(tr("Convert: first select a symmetry or an array"))
        texts = []
        for g in top:
            b = convert.converted(core, g, lambda: gl.unique_name(core, "Stroke", "lines"))
            parts = [tr("{0} copies as real objects").format(b["copies"])]
            if b["cut"]:
                parts.append(tr("{0} line(s) cut at the mirror plane").format(b["cut"]))
            if b["rebuilt"]:
                parts.append(tr("{0} surface(s) rebuilt with a seam").format(b["rebuilt"]))
            if b["removed"]:
                parts.append(tr("{0} object(s) entirely on the mirror side removed").format(b["removed"]))
            if b["welded"]:
                parts.append(tr("{0} seam point(s) welded").format(b["welded"]))
            if b["kept"]:
                parts.append(tr("not cut (crosses the plane): ") + ", ".join(b["kept"]))
            texts.append(" – ".join(parts))
        core.step()
        self.selection = [g for g in top if g in core.objects]
        self.edge_selection, self.point_selection, self.seg_selection = [], [], []
        self.ws.target_cache = (None, None)
        self._changed()
        self.notify(tr("Converted: ") + "; ".join(texts))

    def set_null_param(self, nid, key, value, drag=False):
        """Change a setting of a generator (outliner) - one undo step; drag: from a slider being dragged (the step
        stays open until drag_end – one drag is one undo step)."""
        from ..core import hierarchy
        core = self.scene.core
        if not hierarchy.null_value_set(core, nid, key, value):
            return
        if not drag:
            core.step()
        self.ws.target_cache = (None, None)
        self._changed()

    def assign_array_line(self, nid, key):
        """Array along a line: the selected line (edit, edge mode) becomes the path (key "path") or the up line."""
        core = self.scene.core
        lid = next((r[2] for r in self.edge_selection if r[0] == "line" and r[1] in core.objects
                    and core.objects[r[1]].kind == "lines" and core.objects[r[1]].geo.line(r[2]) is not None), None)
        if lid is None:
            return self.notify(tr("First select a line (Edit, edge mode), then take it here"))
        self.set_null_param(nid, key, lid)
        self.notify((tr("Path") if key == "path" else tr("Up line")) + tr(" of the array set"))

    def _mirror_snap(self, pos):
        """Snap to the mirror plane (like "clamp points to axis" in Cinema 4D, but already while drawing):
        if the pen is near the plane of a symmetry the active stroke object lies in, the point lands exactly
        on it - shifted along the drawing surface, so the seam meets the mirror. Otherwise None."""
        if pos is None:
            return None
        ref = self._surface_hit(pos) if self._mirror_syms() else None
        return None if ref is None else self._mirror_snap_at(ref)

    def _active_syms(self):
        """Symmetries the active stroke object lies in (new lines land there)."""
        core, oid = self.scene.core, self.scene.active_object
        if oid is None:
            return []
        return [n for n in read.ancestors(core, oid) if read.null_kind(n) == "symmetry" and generators.is_on(n)]

    def _mirror_syms(self):
        return self._active_syms() if self.ws.magnet else []  # snap only with magnet

    def _mirror_snap_at(self, ref):
        """Point ref on the drawing surface -> the same point on the nearby mirror plane (end_snap_px) or None."""
        syms = self._mirror_syms()
        if not syms:
            return None
        ref = np.asarray(ref, float)
        plane = read.drawing_plane(self.scene.core.objects.get(self.scene.canvas))
        m = plane.normal if plane is not None else None
        best = None
        for null in syms:
            n, o = generators.mirror_plane(null)
            dist = float((ref - o) @ n)
            d = n - m * float(m @ n) if m is not None else n  # along the drawing plane to the mirror plane
            if abs(float(n @ d)) < 1e-6:
                continue  # drawing plane parallel to the mirror plane: no seam on it
            point = ref - d * (dist / float(n @ d))
            screen, ok = self.project(np.array([ref, point]))
            if not ok.all():
                continue
            px = float(np.hypot(*(screen[0] - screen[1])))
            if px < end_snap_px() and (best is None or px < best[0]):
                best = (px, point)
        return None if best is None else best[1]

    # --- Click copies: selects the generator (like in Cinema 4D) ---
    def _instance_line_under(self, pos):
        """id of the generator (or instance) whose line copy lies under the cursor (PICK_PX), otherwise None.
        Copies are further transforms onto the same geometry (core/selection.py) – nothing is cut or copied for this."""
        hit = self._line_hit(pos, PICK_PX, copies=True)
        return None if hit is None else self._null_id(hit.who)

    def _instance_surface_under(self, pos):
        """id of the generator (or instance) of the frontmost surface copy under the cursor - if a real surface
        lies in front, None."""
        from ..core import selection
        hit = selection.surface_at_ray(self._vis(), self._cam_projection(), pos.x(), pos.y())
        return None if hit is None else self._null_id(hit.who)

    def _null_id(self, id):
        """id if it names a null of the core, otherwise None."""
        return id if read.kind(self.scene.core, id) == "null" else None

    # --- Display and hits ---
    def _visible_nulls(self):
        """The nulls (core objects) whose axis cross is shown - the same list as long as the core is the same (with
        USD hierarchies thousands of nulls per frame)."""
        if not self.planes_visible:  # axis crosses belong to the drawing aids
            return []
        core = self.scene.core
        memo = self.__dict__.get("_vis_nulls_memo")
        if memo is None or memo[0] is not core or memo[1] != core.rev:
            hidden = self._hidden_ids()
            memo = self._vis_nulls_memo = (core, core.rev, [o for o in core.objects.values()
                                                             if o.kind == "null" and o.id not in hidden])
        return memo[2]

    def _nulls_screen(self, nulls):
        """Per null (center, [(axis end, color)]) on screen or None (behind the camera) - one projection for all (USD
        hierarchies have dozens)."""
        if not nulls:
            return []
        eps = max(self.cam.dist, 1e-3) * 1e-3
        origins = np.array([n.transform.t for n in nulls], float)
        ends = np.concatenate([origins[:, None, :], origins[:, None, :] + np.array([n.transform.axes.T for n in nulls]) * eps],
                              axis=1)  # (N, 4, 3): center + three axis ends
        screen, ok = self.project(ends.reshape(-1, 3))
        screen, ok = screen.reshape(-1, 4, 2), ok.reshape(-1, 4)
        out = []
        for s, k in zip(screen, ok):
            if not k[0]:
                out.append(None)
                continue
            c = s[0]
            axes = []
            for j, (_, _, color) in enumerate(AXES):
                d = s[j + 1] - c if k[j + 1] else np.zeros(2)
                length = float(np.hypot(*d))
                d = d / length * NULL_AXIS_PX if length > 1e-9 else np.zeros(2)
                axes.append((c + d, color))
            out.append((c, axes))
        return out

    def _null_under(self, pos):
        """id of the null whose axis cross lies under the cursor (NULL_PICK_PX), otherwise None."""
        best, hit = NULL_PICK_PX, None
        p = np.array([pos.x(), pos.y()], float)
        nulls = self._visible_nulls()
        for null, s in zip(nulls, self._nulls_screen(nulls)):
            if s is None:
                continue
            c, axes = s
            for end, _ in [(c, None)] + axes:  # center or along an axis
                ab = end - c
                t = float(np.clip((p - c) @ ab / max(ab @ ab, 1e-9), 0, 1)) if ab @ ab > 0 else 0.0
                d = float(np.linalg.norm(c + ab * t - p))
                if d < best:
                    best, hit = d, null.id
        return hit

    def _draw_nulls(self, p):
        """Axis cross per null (selected: thicker, with ring); generators with a small mark in the center."""
        selected = set(self.selection) if self.select_mode else set()
        nulls = sorted(self._visible_nulls(), key=lambda n: n.id in selected)  # selected on top
        marks = [(null, s) for null, s in zip(nulls, self._nulls_screen(nulls)) if s is not None]
        reach = NULL_AXIS_PX + 4
        w, h = self.width(), self.height()
        shown = [(null, s) for null, s in marks if -reach < s[0][0] < w + reach and -reach < s[0][1] < h + reach]
        if shown:  # all in one image (one each per null costs ~10 ms per frame with USD hierarchies)
            cs = np.array([s[0] for _, s in shown])
            x0, y0 = cs.min(axis=0) - reach
            x1, y1 = cs.max(axis=0) + reach

            def draw(q):
                for null, (c, axes) in shown:
                    sel = null.id in selected
                    kind = read.null_kind(null)
                    o = QPointF(c[0] - x0, c[1] - y0)
                    for end, color in axes:
                        q.setPen(QPen(color, 2.4 if sel else 1.4))
                        q.drawLine(o, QPointF(end[0] - x0, end[1] - y0))
                    ring = QColor(SELECTED_STROKE_COLOR if sel else theme.GRAPHITE)
                    q.setPen(QPen(ring, 1.6 if sel else 1.0))
                    q.setBrush(QColor(255, 255, 255, 200))
                    if kind == "symmetry":  # diamond: mirrored
                        r = 5.5
                        q.drawPolygon(QPolygonF([o + QPointF(0, -r), o + QPointF(r, 0), o + QPointF(0, r),
                                                 o + QPointF(-r, 0)]))
                    elif kind == "array":  # square: multiplied
                        q.drawRect(QRectF(o.x() - 4, o.y() - 4, 8, 8))
                    else:
                        q.drawEllipse(o, 3.5, 3.5)

            self._raster(p, x0, y0, x1 - x0, y1 - y0, draw)
        for null, _ in marks:
            if null.id in selected and read.null_kind(null) == "symmetry" and generators.is_on(null):
                self._draw_mirror_plane(p, null)
        if not self.select_mode and not self.notes_mode and self.planes_visible:  # drawing into a symmetry:
            for null in self._active_syms():  # show their plane subtly
                if not read.is_hidden(self.scene.core, null):
                    self._draw_mirror_plane(p, null, alpha=80)

    def _draw_mirror_plane(self, p, null, alpha=170):
        """Selected symmetry (core object): its mirror plane as a dashed rectangle around the content (kept side:
        arrow)."""
        n, o = generators.mirror_plane(null)
        axis = generators.SYMMETRY_PLANES.get(read.null_parameter(null).get("plane", "zy"), 0)
        u, v = (np.array(null.transform.axes[:, k], float) for k in range(3) if k != axis)
        box = arrays.content_box(self.scene.core, null)
        if box is not None:
            pts = np.array([[a, b, c] for a in (box[0][0], box[1][0]) for b in (box[0][1], box[1][1])
                            for c in (box[0][2], box[1][2])])
            least = 0.35 * float(np.linalg.norm(box[1] - box[0])) + 0.2  # flat content: still clearly visible
            du = max(np.abs((pts - o) @ u).max() * 1.15, least)
            dv = max(np.abs((pts - o) @ v).max() * 1.15, least)
        else:
            du = dv = 1.0
        corners = np.array([o - u * du - v * dv, o + u * du - v * dv, o + u * du + v * dv, o - u * du + v * dv,
                            o - u * du - v * dv])
        color = QColor(SELECTED_STROKE_COLOR)
        color.setAlpha(alpha)
        p.setPen(QPen(color, 1.2, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        self.draw_polyline(p, corners)
        size = 0.25 * min(du, dv)
        p.setPen(QPen(color, 1.6))
        self.draw_polyline(p, np.array([o, o + n * size]))  # points to the kept side
