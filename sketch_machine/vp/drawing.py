"""Drawing: pen width, smoothing, pressure, tool choice, straight lines and shapes, multi-surfaces."""
from .common import *  # noqa: F401,F403
from .. import keymap
from ..i18n import tr
from ..core import read, model
from ..core.shapes import smooth_radius
from .value_tools import _length_text


class DrawingMixin:
    VERIFY_UNDER = False  # tests: _paint_pieces asks the view rays also for the points whose surface was seen when dragging

    def _seen_on(self, point, surface):
        """While dragging: this point of the running stroke is the hit of a view ray on surface (the id) - when the
        stroke is put down, _paint_pieces knows the surface under it without asking the ray again."""
        seen = self.__dict__.get("_under_seen")
        if seen is None:
            seen = self._under_seen = {}
        seen[id(point)] = (point, surface)
        return point

    def set_pen_world_mode(self, on):
        self.pen_world_mode = on
        self._changed()

    def _scale_pen(self, factor):
        if self.erase_mode:  # D held: eraser size instead of pen size
            self.eraser_px = max(4.0, min(400.0, self.eraser_px * factor))
            self.update()
            return
        if self.pen_world_mode:
            self.pen_world = max(0.0005, min(self.pen_max_world, self.pen_world * factor))
            pos = self._press_pos if self._mode == "pensize" else self._last_pos
            hit = self._surface_hit(pos) if pos is not None else None  # depth for the size circle
            self._feedback_depth = (hit - self.cam.eye) @ -self.cam.back if hit is not None else self.cam.dist
        else:
            self.pen_px = max(1.0, min(80.0, self.pen_px * factor))
        self._pen_feedback_until = time.monotonic() + PEN_FEEDBACK_SECONDS
        QTimer.singleShot(int(PEN_FEEDBACK_SECONDS * 1000) + 50, self.update)  # hide the circle again
        self.emit_status()
        self.update()

    def _width_targets(self, mods):
        """Lines for scaling the thickness: [(object id, id of the line or painting stroke, mask of its points)]. Edge
        mode: selected lines and partial edges (Ctrl); drawing (Ctrl + Shift): all lines of the scene."""
        core = self.scene.core
        if self.select_mode and self.ws.component == "edge":
            out = {}

            def add(oid, part, a=None, b=None):
                if part is not None:
                    mask = out.setdefault((oid, part.id), np.zeros(len(part.width), bool))
                    mask[slice(a, None if b is None else b + 1)] = True

            def line(oid, lid):
                o = core.objects.get(oid)
                return o.geo.line(lid) if o is not None and o.kind == "lines" else None

            for r in self.edge_selection:
                add(r[1], line(r[1], r[2]))
            for oid in self.selection:
                o = core.objects.get(oid)
                for part in (*o.geo.lines, *o.paint) if o is not None and o.kind == "lines" else ():
                    add(oid, part)
            for r in self.seg_selection:
                add(r[1], line(r[1], r[2]), r[3], r[4])
            return [(oid, lid, mask) for (oid, lid), mask in out.items()]
        if not self.select_mode and not self.notes_mode and mods & Qt.ShiftModifier:
            return [(o.id, part.id, np.ones(len(part.width), bool)) for o in read.line_objects(core)
                    for part in (*o.geo.lines, *o.paint)]
        return []

    def _scale_widths(self, targets, factor, drag=False):
        """Line thickness × factor (like scaling, only for the thickness; ratios within a line stay) – targets as from
        _width_targets (core/hierarchy.widths_scaled). drag: a movement of the Ctrl+RMB drag – the drag writes from its
        start (the open step is taken back first, factor is the whole drag) and its release is the undo step; otherwise
        (a notch of Ctrl+wheel) one undo step."""
        from ..core import hierarchy
        core = self.scene.core
        if drag:
            core.discard()
        hierarchy.widths_scaled(core, targets, factor, self.pen_max_world)
        if not drag:
            core.step()
        n = len(targets)
        self.notify(tr("Line width × {0} – {1} line(s)").format(factor, n, 'n' if n != 1 else ''))
        self._changed()

    def _movable_plane(self, quiet=False):
        """The active drawing plane, if it may be moved along its normal (not a mesh or surface as drawing surface,
        not a flipbook plane) – otherwise None (with a hint unless quiet)."""
        sc = self.scene
        if sc.active_surface is not None:
            if not quiet:
                self.status_changed.emit(tr("The drawing surface is a mesh – moving with the wheel only works for "
                "planes."))
            return None
        plane = read.drawing_plane(sc.core.objects.get(sc.active_plane))
        if plane is not None and plane.flipbook:  # fixed objects: only with the gizmo (together with all drawings)
            if not quiet:
                self.status_changed.emit(keymap.fmt(tr('Flipbook layers are moved with {key:shots.translate} / '
                '{key:shots.rotate} / {key:shots.scale} (gizmo) – not with '
                'the mouse wheel, {key:plane.back} {key:plane.forward} or '
                'Shift+right-click')))
            return None
        return plane

    def _shift_plane(self, distance, drag=False):
        """Move the active plane along its normal: its transform in the core. A notch of the mouse wheel or [ ] (whole
        steps) lands on multiples of the step (clean heights) – one undo step. drag: a movement of the Shift+RMB drag,
        distance since its start – written from the start (the open step is taken back first), the release is the
        undo step."""
        core = self.scene.core
        if drag:
            core.discard()
        plane = self._movable_plane(quiet=drag)
        if plane is None:
            return
        step = self._plane_step()
        n = distance / step
        if not drag and abs(n - round(n)) < 1e-6 and round(n) != 0:
            n = round(n)
            offset = float(plane.origin @ plane.normal)
            base = math.floor(offset / step + 1e-6) if n > 0 else math.ceil(offset / step - 1e-6)
            distance = (base + n) * step - offset
        transform = core.objects[plane.id].transform
        core.write(plane.id, transform=model.Transform(transform.a, transform.t + plane.normal * distance))
        if not drag:
            core.step()
        self._changed()
        self.emit_status()

    def set_smooth(self, value):
        """Smooth slider 0 … 1 (0: off): the string has the radius shapes.smooth_radius(value) in WORLD units – the
        same scale as J in edit mode (1 mm … 10 m, logarithmic), independent of pen size, pen mode and distance."""
        value = max(0.0, min(1.0, value))
        changed = value != self.smooth
        self.smooth = value
        if changed:
            self.notify(tr("Smooth: {0}").format(self.smooth_text()))

    def smooth_world(self):
        """Radius of the smoothing string in world units (0: off)."""
        return smooth_radius(self.smooth) if self.smooth > 0 else 0.0

    def smooth_text(self):
        """The smoothing radius as a length (mm, cm, m; "0": off) – for the slider and the status line."""
        return _length_text(self.smooth_world())

    def _smooth_radius(self):
        """String radius in pixels: the world radius (smooth_world) at the depth of the running stroke."""
        world = self.smooth_world()
        if world <= 0:
            return 0.0
        depth = (self.current[-1] - self.cam.eye) @ -self.cam.back if self.current else self.cam.dist
        return float(world / self._world_per_px(depth))

    def _pull_tip(self, pos):
        """Trail the tip: only moves once the cursor is farther away than the radius."""
        delta = pos - self._tip
        dist = (delta.x() ** 2 + delta.y() ** 2) ** 0.5
        radius = self._smooth_radius()
        if dist > radius:
            self._tip = self._tip + delta * ((dist - radius) / dist)

    def _freehand_add(self, pos):
        """Append a freehand point at screen position pos (plane, mesh or multi)."""
        if self.multi_mode:
            self._multi_freehand(pos)
        elif not self._draw_ended:
            hit = self._surface_hit(pos)
            on = self._draw_surface()  # (the surface the point is a hit on)
            if hit is not None:
                self._exit = None  # back on the active surface: a detour over the edge stays (Z stroke)
            elif self._draw_surface() is not None and self.current:
                # adjacent drawing surface/mesh directly at the border: keep drawing there – a line only if the stroke comes back
                # onto the active surface (if it ends outside, _trim_exit cuts it off at the edge); painting keeps it
                other, point, _ = self._mesh_under(pos)
                if other is not None and self._continues(self.current[-1], point):
                    if getattr(self, "_exit", None) is None:
                        last = getattr(self, "_last_hit_pos", None)
                        edge = self._edge_point(last, pos) if last is not None else None
                        self._exit = (len(self.current), edge)
                    hit, on = point, other  # the clicked surface stays active
            if hit is None:
                # stroke ends at the mesh border – single misses (stroke grazes the silhouette,
                # pick inaccuracy) do not end it, though, only a stretch of END_GAP_PX away from it
                if self._miss_start is None:
                    self._miss_start = pos
                    # the last point on the surface between the mouse positions (fast strokes)
                    last = getattr(self, "_last_hit_pos", None)
                    edge = self._edge_point(last, pos) if last is not None and self.current else None
                    if edge is not None and np.linalg.norm(edge - self.current[-1]) > 1e-9:
                        self.current.append(self._seen_on(edge, self._draw_surface()))
                elif (pos - self._miss_start).manhattanLength() > END_GAP_PX:
                    if self._lazy_start and self._screen_span(self.current) < 2 * SNAP_PX:
                        # only a corner grazed: discard tiny piece, wait for the proper entry
                        self.current, self._mode, self._press_hit, self._lazy_start = [], "pending", None, False
                        self._miss_start = None
                        return
                    self._draw_ended = self._draw_surface() is not None
            else:
                self._miss_start = None
                self._last_hit_pos = QPointF(pos)
                if np.linalg.norm(hit - self.current[-1]) > 0.001 * self.cam.dist:
                    self.current.append(self._seen_on(hit, on))

    def _screen_span(self, pts):
        """Length of a drag on screen (pixels)."""
        if pts is None or len(pts) < 2:
            return 0.0
        screen, ok = self.project(np.asarray(pts, float))
        return float(np.nansum(np.linalg.norm(np.diff(screen[ok], axis=0), axis=1))) if ok.sum() > 1 else 0.0

    def _edge_point(self, a, b):
        """Last point on the active surface (mesh) when going from a to b on screen – finely sampled,
        so exactly at the border; None without mesh or if a itself does not hit."""
        mesh = self._draw_surface()
        if mesh is None or a is None or b is None:
            return None
        last = None
        for hit, point, _ in self._mesh_samples(self._line_samples(QPointF(a), QPointF(b)), [mesh] if self.xray else None):
            if hit != mesh:
                break
            last = point
        return last

    def _trim_exit(self):
        """On release: if the stroke left the active surface and did not come back, it ends at its
        edge – the piece on the neighboring surface is dropped (drawing target is the active surface). Painting keeps
        it: paint follows the surface under the brush (_paint_pieces puts that piece onto its surface)."""
        exit_, self._exit = getattr(self, "_exit", None), None
        if exit_ is None or not self.current or self._painting():
            return
        k, edge = exit_
        self.current = self.current[:k]
        if edge is not None and (not self.current or np.linalg.norm(edge - self.current[-1]) > 1e-9):
            self.current.append(edge)

    def _finish_line(self, pos):
        """On release with smoothing: the stroke ends at the pen tip (at the end of the string), it no longer
        jumps ahead to the cursor (the artist's request)."""
        return

    def _world_per_px(self, depth):
        """World units per (logical) pixel at a given depth (orthographic: same everywhere).
        depth may also be an array."""
        if self.cam.ortho:
            scale = 2 * self._half_height() / max(self.height(), 1)
            return scale if np.ndim(depth) == 0 else np.full(np.shape(depth), scale)
        return np.maximum(depth, NEAR) * 2 * self._tan_half() / max(self.height(), 1)

    def _widths_for(self, points, pressure=False):
        """Stroke width per point in world units. Pixel mode: so wide that the stroke looks
        pen_px pixels wide everywhere while drawing; afterwards it behaves like a 3D object.
        pressure: the running stroke – pen pressure curve distributed over the points."""
        points = np.asarray(points, float)
        if self.pen_world_mode:
            widths = np.full(len(points), self.pen_world)
        else:
            depth = (points - self.cam.eye) @ -self.cam.back
            widths = self.pen_px * self._world_per_px(depth)
        line_tool = "brush" if self.ws.draw_tool == "brush" else "pen"
        if pressure and self._pressure_trace and self.ws.pressure[line_tool] > 0 and len(points):
            trace = np.asarray(self._pressure_trace, float)
            if len(trace) >= 5:  # smooth slightly (the pressure jitters)
                trace = np.convolve(np.pad(trace, 2, mode="edge"), np.ones(5) / 5, mode="valid")
            at = np.linspace(0, len(trace) - 1, len(points))
            widths = widths * self._pressure_factor(np.interp(at, np.arange(len(trace)), trace), line_tool)
        return widths

    def _pressure_factor(self, p, tool):
        """Factor from the pen pressure p (0..1) for the tool: 1 without pressure sensitivity, at full
        sensitivity from PRESSURE_MIN (lightest touch) to PRESSURE_MAX (firmest)."""
        s = self.ws.pressure.get(tool, 0.0)
        lo, hi = 1 + s * (PRESSURE_MIN - 1), 1 + s * (PRESSURE_MAX - 1)
        return lo + (hi - lo) * np.clip(p, 0.0, 1.0)

    def _current_pressure(self):
        """Pen pressure just now (0..1) or None (mouse, no tablet)."""
        if self._pressure is None or time.monotonic() - self._pressure_at > TABLET_FRESH_S:
            return None
        return self._pressure

    def _working_object(self, runs):
        """id of the line object a new stroke goes into: the active one – is none active, ONE object for the whole
        drag: the object of the surface drawn on, otherwise a new one (written in the same undo step as the stroke).
        It becomes the active one. runs: [(points, id of the drawing surface or None)]."""
        from ..core import draw
        sc, core = self.scene, self.scene.core
        wid = sc.active_object
        if wid is None:
            first = next((s for _, s in runs if s is not None), None)
            hit = draw.own_surface(core, first if first is not None else self._draw_target())
            wid = sc.active_object = hit[0].id if hit is not None else draw.new_object(core)
        return wid

    def _write_strokes(self, runs, kinds, hint):
        """Write the runs of a drag [(points in the world, id of the drawing surface)] into the core as lines - per
                object ONE Scene.write with the finished geometry, the whole drag ONE undo step. Ids come only from
                Scene.new_id. Connecting is the one rule of the old program (SnapMixin._resolve_stroke), computed BEFORE
                writing, on the geometry (core/draw.stroke):
                  1. Pieces of the same drag that meet at a surface change: common point on the border line.
                  2. Ends where the stroke left the surface or came from outside (kinds: "gap"): up to the border line.
                  3. All other ends (magnet on): nearby point or nearby line of the own object - otherwise the mirror plane
                     of a symmetry.
                  4. Crossings with lines of the same surface/plane: common points.
                  5. A stroke that runs past a border line of its surface is split at it; each piece belongs to the
                     surface it lies on (core/draw.over_den_border).
                Only what depends on the view is decided here (into which object, onto which surface, reaches in pixels
                -> object units, what is visible). Only the follow-up when writing binds the stroke to its surface."""
        from ..core import draw
        sc, core = self.scene, self.scene.core
        wid = self._working_object(runs)
        editing = self._active_strokes()
        kinds = list(kinds) if kinds and len(kinds) == len(runs) else [("hit", "hit")] * len(runs)
        wpp = lambda p: float(self._world_per_px(float((np.asarray(p, float) - self.cam.eye) @ -self.cam.back)))
        # where each run belongs: a stroke on the surface of another EDITED object belongs to that object;
        # on a surface of the backdrop it floats (belongs to the active object and is not attached to the surface)
        plan, floating = [], 0
        for (points, surface), kind in zip(runs, kinds):
            if draw.backdrop(core, surface, editing):
                surface, floating = None, floating + 1
            home = draw.home(core, surface, wid, editing)
            plan.append(types.SimpleNamespace(oid=home if home is not None else wid, points=np.array(points, float),
                                              surface=surface, kind=kind, ends=[None, None], lid=None,
                                              pieces=[None, None]))

        def transition(a, sa, b, sb):
            """end sa of a and end sb of b meet at a surface change: common point on the
                        border line between the surfaces (otherwise in the middle, then b hangs on a)."""
            pa = list(a.points) if sa else list(a.points[::-1])
            pb = list(b.points[::-1]) if sb else list(b.points)
            x, on_line = self._transition_point(pa, a.surface, pb, b.surface)
            line = None
            if on_line:
                lines = [ol for k in (a.surface, b.surface) for ol in self._edge_lines(k)]
                line = min(lines, key=lambda ol: _closest_on(read.points(*ol), x)[0])[1].id if lines else None
            a.ends[sa], b.ends[sb] = (x, line), (x, line if line is not None else (a, sa))

        for a, b in zip(plan[:-1], plan[1:]):  # 1. Transitions within the drag
            near = float(np.linalg.norm(a.points[-1] - b.points[0])) < 2 * SNAP_PX * wpp(a.points[-1])
            if (a.kind[1] == "switch" and b.kind[0] == "switch") or \
                    (a.kind[1] == "gap" and b.kind[0] == "gap" and near and a.surface != b.surface):
                transition(a, 1, b, 0)
        for r in plan:  # 2. Borders
            for side, kind in ((0, r.kind[0]), (1, r.kind[1])):
                if r.ends[side] is None and kind in ("gap", "switch"):
                    pts = list(r.points) if side else list(r.points[::-1])
                    hit = self._border_reach_hit(pts, self._surface_at(pts[-1], r.surface))
                    if hit is not None:
                        r.ends[side] = hit
        visible = {t.id for _o, t in self._shown_lines()}
        snaps = {t.id for _o, t in self._snap_curves()}
        geos = {}
        for n, r in enumerate(plan):
            o = core.objects[r.oid]
            geo, transform = geos.get(r.oid, o.geo), o.transform
            g = transform.size
            fl = o.surface(r.surface) if r.surface is not None else None
            fid = r.surface if fl is not None and not model.frozen(fl) else None
            data = {}
            if fid is None and r.surface is not None:
                # drawing plane, mesh, a frozen surface or the surface of another object: the stroke lies
                # there but is not attached to it
                data.update(model.lies_on(read.kind(core, r.surface), r.surface))
            if self.ws.draw_tool == "brush":
                data.update(style="brush", color=tuple(self.ws.paint_color))
            pts, ends = r.points.copy(), [None, None]
            for side in (0, 1):
                if r.ends[side] is None:
                    continue
                x, line = r.ends[side]
                if isinstance(line, tuple):  # the other piece of this drag (its start or its end)
                    run, which_side = line
                    ends[side] = (transform.local(x), run.pieces[which_side] if run.oid == r.oid else None)
                elif line is None or geo.line(line) is not None:
                    ends[side] = (transform.local(x), line)
                else:
                    # the border line belongs to another object: the end moves there; if a line of the
                    # own object lies there, the magnet connects
                    pts[-1 if side else 0] = x
            magnet = None
            if self.ws.magnet:
                if self.ws.snap_backdrop:  # magnet on the backdrop too: an end takes over the position of a point there,
                    # where the pen touched down or let go (connecting happens only within the own object - draw.stroke does that)
                    for side, at in ((0, self._press_pos if n == 0 else None),
                                     (1, self._last_pos if n == len(plan) - 1 else None)):
                        hit = self._end_snap(at) if ends[side] is None and at is not None else None
                        if hit is not None:
                            pts[-1 if side else 0] = hit
                magnet = tuple((end_snap_px() * wpp(p) / g, SNAP_PX * wpp(p) / g) for p in (pts[0], pts[-1]))
            lid = core.new_id()
            new, report = draw.stroke(
                geo, lid, transform.local(pts), self._widths_for(r.points, pressure=True) / g, ends=tuple(ends), magnet=magnet,
                hint=transform.local(hint) if hint is not None and n == len(plan) - 1 else None, visible=snaps,
                cross=[i for i in draw.cross_candidates(geo, o.surfaces, fid, model.lies(data)) if i in visible],
                radius=SNAP_PX * wpp(pts.mean(axis=0)) / g, on_surface=(fid, np.zeros((0, 2))) if fid is not None else None,
                data=data)
            if report is None:
                continue  # stroke without length
            if self.ws.magnet:  # nothing in reach: mirror plane of a symmetry (the seam closes)
                for side in (0, 1):
                    if ends[side] is None and report["ends"][side] is None:
                        k = len(new.line(lid).idx) - 1 if side else 0
                        on_mirror = self._mirror_snap_at(transform.world(new.P[new.line(lid).idx[k]]))
                        if on_mirror is not None:
                            new = draw.connected(new, lid, k, transform.local(on_mirror))
            pieces = [lid]
            if fid is not None:  # over the border of its surface: split, each piece belongs to the surface it lies on
                new, pieces = draw.over_den_border(new, o.surfaces, lid, fid, core.new_id,
                                                       radius=SNAP_PX * wpp(pts.mean(axis=0)) / g)
            r.lid, geos[r.oid] = lid, new
            r.pieces = [pieces[0], pieces[-1]] if pieces else [None, None]
        for oid, geo in geos.items():
            core.write(oid, geo=geo)
        core.step()
        if floating:
            self.notify(tr("Backdrop: the line lies on the surface but belongs to “{0}” and is not attached to it.")
                        .format(read.name(core, wid)))

    def _write_paint_strokes(self, runs):
        """Write the runs of a paint drag [(points in the world, id of the drawing surface)] as paint strokes into the paint layer
                of its object (core/painting.py) - per object ONE Scene.write, the whole drag ONE undo step. Painting
                does not snap and does not split lines. Painting follows the surface under the brush (painting.home): every run
                is split at the borders of the surfaces (_paint_pieces), each piece belongs to the object of the surface it
                lies on - whichever object is being edited, also on the backdrop; on a drawing plane, a mesh or
                a helper surface to the active object. Shots: the flipbook object of the plane (if there is none, it is created in the
                same step), the drawing of the current frame (if it is missing, the valid one is copied here first). On
                a surface of its object the stroke carries only its position on it (it follows it); otherwise its points relative
                to the object with the normals of the drawing surface and, on a mesh, raised a little (painting.RAISE)."""
        from ..core import painting
        sc, core = self.scene, self.scene.core
        runs = [(pts, s if s is not None else self._draw_target()) for pts, s in runs]
        if not runs:
            return
        flip = self._timing_flip_target()  # (id of the flipbook plane that is painted on in the shots)
        wid = None
        if flip is not None:
            fb = painting.flipbook_object(core, flip)
            if fb is None:  # the plane has no object for its drawings yet: create it in the same step
                fid_obj = core.new_id()
                core.write(fid_obj, kind="lines", name=read.name(core, flip), settings={"flipbook": flip})
                fb = core.objects[fid_obj]
            if self._timing_needs_copy(flip):
                self._timing_copy_key(flip)
        else:
            runs = [piece for pts, s in runs for piece in self._paint_pieces(pts, s)]
            wid = self._working_object(runs)
        seq = painting.next_order(core)
        new_items = {}
        for points, target in runs:
            if flip is not None:
                oid = fb.id
            else:
                home = painting.home(core, target)
                oid = home if home is not None else wid
            o = core.objects[oid]
            transform = o.transform
            pts = np.asarray(points, float)
            n = len(pts)
            width = self._widths_for(pts, pressure=True)
            data = {"style": "brush" if self.ws.draw_tool == "brush" else "pencil", "seq": seq}
            seq += 1
            if self.ws.draw_tool == "brush":
                data["color"] = tuple(float(x) for x in self.ws.paint_color)
            if flip is not None:
                data["frame"] = int(sc.image)  # the drawing of this frame
            fid = target if target is not None and o.surface(target) is not None else None
            if fid is None and target is not None:
                data.update(model.lies_on(read.kind(core, target), target))
            on = core.objects.get(target)  # (plane or mesh - a surface is not an object)
            if on is not None and on.kind == "plane":
                normals = np.tile(read.drawing_plane(on).normal, (n, 1))
            elif on is not None and on.kind == "mesh" and not read.mesh_missing(on) and on.geo.net.triangle_count:
                normals = read.mesh_normals(on, pts)
                normals = normals * np.where(np.einsum("ij,ij->i", normals, np.broadcast_to(self.cam.back, normals.shape)) < 0,
                                               -1.0, 1.0)[:, None]
                dist = painting.RAISE * float(np.mean(width)) if len(width) else 1e-3
                pts = pts + normals * dist  # on a mesh: flat on it, raised a little (once, when painting)
                data["lift"] = dist
            else:  # on a surface: only needed if the stroke does not lie on it entirely (paint_stroke asks)
                def normals(target=target, pts=pts, n=n, transform=transform):
                    found = self._surface_net(target)
                    return painting.normals_local(transform, self._surface_normals_at(
                        found[2] if found is not None else None, pts, np.tile(self.cam.back, (n, 1))))
            if not callable(normals):
                normals = painting.normals_local(transform, normals)
            stroke = painting.paint_stroke(o, core.new_id(), transform.local(pts), width / transform.size, fid, data,
                                           normals=normals)
            new_items.setdefault(oid, []).append(stroke)
        for oid, strokes in new_items.items():
            core.write(oid, paint=core.objects[oid].paint + tuple(strokes))
        core.step()
        self.ws.flip_cache = None

    def _paint_pieces(self, points, target):
        """A run of a paint drag, split at the borders of the surfaces: [(points, id of the surface they
                lie on)]. Multi mode splits already while dragging (_split_runs); in single mode a stroke may run over the border
                of the drawing surface onto an adjacent surface (_freehand_add) - these points do not lie on
                target. Which surface lies under a point is told by the same view ray as when dragging: first only against
                target, for the rest against everything shown; a hit counts if it lies at the point (closer than one
                pixel - the points of the stroke are themselves hits of such rays). Where no
                surface and no mesh lies underneath, the point stays with target. At every change one piece ends and the
                other begins at the point between the two neighbors (the stroke stays closed)."""
        core = self.scene.core
        pts = np.asarray(points, float)
        if len(pts) < 2 or read.kind(core, target) not in ("surface", "mesh"):
            return [(points, target)]
        screen, ok = self.project(pts)
        px = self._world_per_px((pts - self.cam.eye) @ -self.cam.back)
        under = [target] * len(pts)
        question = [int(i) for i in np.flatnonzero(ok)]
        # a point that is itself the hit of a ray while dragging (_seen_on) lies on that surface: the same ray again
        # gives the same answer - it is not asked (on a fine net or among many surfaces the rays cost the most when
        # putting down). Only the others (a snapped start, the points of a shape) ask.
        seen = self.__dict__.get("_under_seen") or {}
        known = {}
        for i in question:
            hit = seen.get(id(points[i]))
            if hit is not None and hit[0] is points[i] and hit[1] is not None:
                known[i] = hit[1]
        if not self.VERIFY_UNDER:
            under = [known.get(i, k) for i, k in enumerate(under)]
            question = [i for i in question if i not in known]
        for only in ([target], None):  # first only the drawing surface, then everything shown for the remaining points
            if not question:
                break
            hit = self._mesh_samples([QPointF(*screen[i]) for i in question], only)
            rest = []
            for i, (k, p, _d) in zip(question, hit):
                if k is not None and np.linalg.norm(p - pts[i]) <= px[i] and (
                        only is not None or read.kind(core, k) in ("surface", "mesh")):
                    under[i] = k
                else:
                    rest.append(i)
            question = rest
        for i, k in known.items():  # tests: the remembered surface is what the ray gives now
            assert under[i] == k, f"point {i}: seen on {k} while dragging, the ray now gives {under[i]}"
        if all(k == target for k in under):
            return [(points, target)]
        out, start = [], 0
        for i in range(1, len(pts) + 1):
            if i < len(pts) and under[i] == under[start]:
                continue
            piece = list(pts[start:i])
            if start > 0:
                piece.insert(0, (pts[start - 1] + pts[start]) / 2)
            if i < len(pts):
                piece.append((pts[i - 1] + pts[i]) / 2)
            if len(piece) > 1:
                out.append((piece, under[start]))
            start = i
        return out

    def _click_px(self):
        """Movement up to which a press still counts as a click: more with the pen shortly after touching down."""
        if getattr(self, "_press_tablet", False) and time.monotonic() - getattr(self, "_press_time", 0.0) < TABLET_CLICK_S:
            return TABLET_CLICK_PX
        return CLICK_PX

    def set_pressure(self, tool, value):
        self.ws.pressure[tool] = max(0.0, min(1.0, float(value)))
        self.emit_status()

    def set_multi_mode(self, on):
        """Default: only the active surface, a click switches it; multi (B): a click collects surfaces."""
        self.multi_mode = on
        if on and not self._multi_surfaces():  # start: selected surfaces, otherwise the active one
            chosen = [k for k in self.selection if self._is_drawing_surface(k)]
            self.scene.multi_ids = chosen or [self._draw_target()]
        self.toggles_changed.emit()
        self._changed()

    def set_draw_tool(self, tool):
        """A pen/brush, D eraser – always means: draw (back from edit and notes)."""
        if tool == "eraser":
            if self.ws.draw_tool != "eraser":
                self.ws.last_draw_tool = self.ws.draw_tool
        else:
            self.ws.last_draw_tool = tool
        if tool in ("pen", "brush"):
            self.ws.last_line_tool = tool
        self.ws.draw_tool = tool
        if self.notes_mode:
            self._leave_notes()
        if self.select_mode:
            self.set_select_mode(False)
        self.toggles_changed.emit()
        self._changed()

    def toggle_edit(self):
        """Tab (as in Blender): draw <-> edit; from the notes back to drawing."""
        if self.notes_mode:
            return self.set_notes_mode(False)
        self.set_select_mode(not self.select_mode)

    def set_paint_color(self, rgb):
        """Color for the brush and for tinting the surfaces (RGB 0..1)."""
        self.ws.paint_color = tuple(float(x) for x in rgb)
        self.emit_status()
        self.emit_status()

    def _straighten(self):
        """Holding still at the stroke end: recognize circle, ellipse, rectangle or arc, otherwise straight line."""
        drawn = sum(len(s) for s, _ in self._segments) + len(self.current or [])
        if self._mode == "draw" and drawn > 1 and not self._straight and self._last_pos is not None:
            # started outside the surfaces? (the recognized shape begins at the first point on the surface)
            if self.multi_mode:
                first = self._seg_kinds[0][0] if getattr(self, "_seg_kinds", None) else getattr(self, "_cur_start", None)
                self._shape_start_gap = first == "gap"
            else:
                self._shape_start_gap = bool(getattr(self, "_lazy_start", False))
            self._straight = True
            self._shape = self._recognize_shape()
            if self._shape is not None and self._shape["kind"] != "arc":
                self._draw_snaps = []  # the shape replaces the stroke: its snapped start does not count
            elif self._shape is not None:  # arc: start and end snap as with strokes
                self._draw_snaps = [sn for sn in self._draw_snaps[:1]]
                self._arc_end_snap = None
            if self._shape is not None:
                self.status_changed.emit(tr("{0} recognized – mouse: size").format(shapes.NAMES[self._shape['kind']])
                                         + (tr(" · Ctrl: square") if self._shape["kind"] == "rect" else "")
                                         + tr(" · release: done"))
            self._update_straight(self._last_pos)
            self.update()

        # --- Shape recognition ---
    def _shape_frame(self, points):
        """Plane the shape lies in: the active drawing plane (x/y as on screen), on
        meshes and in multi mode an imaginary plane across the view direction through the stroke center –
        the shape is then projected onto the mesh."""
        if not self.multi_mode and self._draw_surface() is None:
            plane = self._draw_plane()
            up, side = self._snap_dirs(plane.normal)
            return {"origin": plane.origin.copy(), "x": side, "y": up, "plane": plane, "project": False}
        origin = np.mean(points, axis=0)
        c = self.cam
        return {"origin": origin, "x": c.right.copy(), "y": c.up.copy(),
                "plane": read.virtual_plane(origin, c.right.copy(), c.up.copy()), "project": True}

    def _to2d(self, frame, points):
        d = np.asarray(points) - frame["origin"]
        return np.stack([d @ frame["x"], d @ frame["y"]], axis=1)

    def _cursor2d(self, frame, pos):
        hit = self._ray_plane(pos, frame["plane"])[0]
        return None if hit is None else self._to2d(frame, hit[None])[0]

    def _recognize_shape(self):
        points = [pt for seg, _ in self._segments for pt in seg] + list(self.current or [])
        if len(points) < 5:
            return None
        points = np.array(points)
        frame = self._shape_frame(points)
        if frame["project"]:  # stroke lies on the mesh: via the screen onto the imaginary plane
            screen, ok = self.project(points)
            hits = [self._ray_plane(QPointF(*q), frame["plane"])[0] for q, k in zip(screen, ok) if k]
            points = np.array([h for h in hits if h is not None])
            if len(points) < 5:
                return None
        angles = []
        if not frame["project"]:  # axes of the drawing plane as they lie in the shape plane
            u = frame["plane"].axis_u
            angles.append(math.atan2(float(u @ frame["y"]), float(u @ frame["x"])))
        shape = shapes.recognize(self._to2d(frame, points), angles)
        cursor = self._cursor2d(frame, self._last_pos)
        if shape is None or cursor is None:
            return None
        shape = shapes.prepare(shape, cursor)
        shape["frame"] = frame
        return shape

    def _update_shape(self, pos):
        frame = self._shape["frame"]
        cursor = self._cursor2d(frame, pos)
        end_snap = None
        if self._shape["kind"] == "arc" and not self._ctrl and not frame["project"] and self._free_plane is not None:
            snap, on_line = self._free_end_snap(pos)  # free mode: points/lines at any depth
            if snap is not None:  # the arc ends where the point lies on screen
                s, ok = self.project(snap[None])
                hit = self._ray_plane(QPointF(*s[0]), frame["plane"])[0] if ok[0] else None
                if hit is not None:
                    end_snap = (snap, on_line)
                    cursor = self._to2d(frame, hit[None])[0]
            self._arc_end_snap = end_snap
        elif self._shape["kind"] == "arc" and not self._ctrl and not frame["project"]:
            snap, on_line = self._draw_snap(pos)  # arc end snaps to lines (ends)
            if snap is not None:
                end_snap = (snap, on_line)
                cursor = self._to2d(frame, snap[None])[0]
            self._arc_end_snap = end_snap
        if cursor is not None:
            adjusted = shapes.adjust(self._shape, cursor, square=self._ctrl,
                                     snap_deg=self.ws.snap_angle if self._ctrl else None)
            adjusted["frame"] = frame
            self._shape = adjusted
        runs, kinds = [], []
        for line in shapes.polylines(self._shape):
            pts = frame["origin"] + line[:, :1] * frame["x"] + line[:, 1:] * frame["y"]
            if frame["project"]:  # laid onto the mesh / the surfaces: like freehand pieces (borders, transitions)
                r, k = self._project_runs(pts, kinds=True)
                runs += r
                kinds += k
            else:
                runs.append((list(pts), self._draw_target()))
                kinds.append(("hit", "hit"))
        if kinds and kinds[0][0] == "hit" and getattr(self, "_shape_start_gap", False):
            kinds[0] = ("gap", kinds[0][1])  # stroke came from outside: the shape begins on the border
        self._segments, self._seg_kinds = runs[:-1], kinds[:-1]
        self.current, self._current_surface = (list(runs[-1][0]), runs[-1][1]) if runs else ([], None)
        self._cur_start, self._cur_end = kinds[-1] if kinds else (None, None)
        if self._shape["kind"] == "arc" and self.current and not frame["project"]:
            if self._draw_snaps:  # exactly onto the snap points, otherwise hairline gaps stay open
                self.current[0] = self._draw_snaps[0][0].copy()
            if end_snap is not None:
                self.current[-1] = end_snap[0].copy()
        elif self._shape["kind"] == "arc" and self.current and frame["project"] and not self._ctrl:
            # arc laid on surfaces: start and end snap to lines if they lie on the surface
            first = self._segments[0][0] if self._segments else self.current
            if self._draw_snaps and kinds and kinds[0][0] == "hit":
                first[0] = self._draw_snaps[0][0].copy()
            end_snap = None
            if kinds and kinds[-1][1] == "hit":
                snap, on_line = self._draw_snap(pos)
                if snap is not None:
                    end_snap = (snap, on_line)
                    self.current[-1] = snap.copy()
            self._arc_end_snap = end_snap

    def _project_runs(self, pts, kinds=False):
        """Project a line from the imaginary plane onto the mesh (or the multi surfaces): finely sampled
        over the screen; where nothing is hit, a gap arises (several lines). kinds: per line (start, end)
        as in _split_runs."""
        screen, ok = self.project(pts)
        samples = []
        for i in range(len(pts) - 1):
            if ok[i] and ok[i + 1]:
                a, b = QPointF(*screen[i]), QPointF(*screen[i + 1])
                samples += self._line_samples(a, b)[:-1]
        if ok[-1]:
            samples.append(QPointF(*screen[-1]))
        if not samples:
            return ([], []) if kinds else []
        if self.multi_mode:
            hits = self._multi_samples(samples)
        else:
            mesh = self._draw_surface()
            hits = [(point if hit == mesh else None, mesh)
                    for hit, point, _ in self._mesh_samples(samples, [mesh] if self.xray else None)]
        return self._split_runs(hits, kinds=kinds)

    def _multi_start(self, hit):
        point, surface = hit
        self._segments = []
        self.current = [point] if point is not None else []
        self._current_surface = surface
        # how each piece begins/ends: "hit" (started/released on the surface), "switch" (change to another
        # surface without a gap), "gap" (before/after there was no surface under the pen)
        self._seg_kinds, self._cur_start, self._cur_end = [], ("hit" if point is not None else None), None
        self._prev_miss = point is None
        self._multi_prev = QPointF(self._press_pos) if self._press_pos is not None else None

    def _multi_freehand(self, pos):
        point, surface = self._multi_samples([pos])[0]
        prev, self._multi_prev = getattr(self, "_multi_prev", None), QPointF(pos)
        if point is None or surface != self._current_surface:  # gap or other surface: new line
            entry = point
            if prev is not None:  # sample finely between the mouse positions: exactly where the surface ends/begins
                hits = self._multi_samples(self._line_samples(prev, QPointF(pos)))
                if self.current and self._current_surface is not None:
                    last = None
                    for p, srf in hits:
                        if p is None or srf != self._current_surface:
                            break
                        last = p
                    if last is not None and np.linalg.norm(last - self.current[-1]) > 1e-9:
                        self.current.append(last)
                if point is not None:
                    first = None
                    for p, srf in reversed(hits):
                        if p is None or srf != surface:
                            break
                        first = p
                    entry = first if first is not None else point
            if len(self.current) > 1:
                self._segments.append((self.current, self._current_surface))
                self._seg_kinds.append((self._cur_start, "gap" if point is None else "switch"))
            self.current = [] if point is None else (
                [entry, point] if np.linalg.norm(entry - point) > 1e-9 else [point])
            self._current_surface = surface
            self._cur_start = None if point is None else ("gap" if self._prev_miss else "switch")
        elif not self.current or np.linalg.norm(point - self.current[-1]) > 0.001 * self.cam.dist:
            self.current.append(point)
        self._prev_miss = point is None

    def _multi_straight(self, pos):
        if self._penetrate:
            start = self._segments[0][0][0] if self._segments else (self.current[0] if self.current else None)
            end, _ = self._multi_samples([pos])[0]
            if start is not None:
                end = end if end is not None else (self.current[-1] if self.current else start)
                self._segments, self.current = [], [start, end]
            return
        runs, kinds = self._split_runs(self._multi_samples(self._line_samples(self._press_pos, pos)), kinds=True)
        if runs:
            self._segments, self._seg_kinds = runs[:-1], kinds[:-1]
            self.current, self._current_surface = runs[-1]
            self._cur_start, self._cur_end = kinds[-1]
        else:
            self._segments, self.current, self._seg_kinds = [], [], []

    def _finished_runs(self):
        """All pieces of the current drag as [(points, id of the drawing surface)] (None: the imagined plane of a
        free stroke)."""
        runs = list(self._segments)
        if self.current and len(self.current) > 1:
            runs.append((self.current, self._current_surface if self.multi_mode else self._draw_target()))
        return runs

    def _finished_kinds(self):
        """Multi mode: per piece (start, end) as "hit" / "switch" / "gap" (see _multi_start) or None."""
        kinds = list(getattr(self, "_seg_kinds", []))
        if self.current and len(self.current) > 1:
            end = self._cur_end if self._straight and self._cur_end else (
                "gap" if getattr(self, "_prev_miss", False) else "hit")
            kinds.append((self._cur_start, end))
        return kinds if len(kinds) == len(self._finished_runs()) else None

    def _update_straight(self, pos):
        if self._shape is not None:
            return self._update_shape(pos)
        mesh = self._draw_surface()
        if self._ctrl and (self.multi_mode or mesh is not None):
            pos = self._snap_screen(pos)  # Ctrl: end snaps in angle steps
        if self.multi_mode:
            self._multi_straight(pos)
        elif mesh is None:
            plane = self._draw_plane()
            hit = self._ray_plane(pos, plane)[0]
            if hit is not None:
                if self._ctrl:
                    hit = self._snap_line_end(self.current[0], hit, plane.normal)
                else:
                    snap, _ = self._draw_snap(pos)  # end already snaps in the preview
                    hit = snap if snap is not None else hit
                self.current = [self.current[0], hit]
        elif self._penetrate:
            hit = self._surface_hit(pos)
            self.current = [self.current[0], hit if hit is not None else self.current[-1]]
        else:
            points = self._mesh_line(self._press_pos, pos, mesh)
            if len(points) >= 2:
                points[0] = self.current[0]
                self.current = points
