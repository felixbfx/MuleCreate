"""Projection, rays and picking: what lies under the cursor (lines, surfaces, meshes, planes)."""
from .common import *  # noqa: F401,F403
from .. import keymap
from ..i18n import tr
from ..core import selection, read


class PickingMixin:
    # --- Projection -------------------------------------------------------
    def _tan_half(self):
        """tan of half the (vertical) angle of view; _fov_zoom > 1 widens it for one image only (clean_image with
        a foreign aspect ratio: capture wider, then crop top/bottom)."""
        cam_tan = getattr(self, "_cam_tan", None)  # timing: through a camera (its focal length, image format fitted)
        if cam_tan is None:
            base = math.tan(self.fov / 2)  # (Preferences → Viewport: focal length of new viewports)
        elif getattr(self, "_cam_exact", False):  # image of the camera: exactly its vertical angle of view
            base = cam_tan
        else:
            base = timing_mod.gate_fit(cam_tan, self.width(), self.height())[0]
        return base * getattr(self, "_fov_zoom", 1.0)

    def _half_height(self):
        """Orthographic: half image height in world units (as large as perspective at target)."""
        return self.cam.dist * self._tan_half()

    def _ortho_depth(self):
        return max(ORTHO_DEPTH_MIN, self.cam.dist * ORTHO_DEPTH_FACTOR)

    def _projection(self):
        aspect = self.width() / max(self.height(), 1)
        if self.cam.ortho:
            return ortho_matrix(self._half_height(), aspect, self._ortho_depth())
        return projection_matrix(2 * math.atan(self._tan_half()), aspect, self._near(), self._far())

    def _focal(self):
        """Pixel scale for the stroke width in the shader (see RIBBON_GS)."""
        return 1.0 / self._half_height() if self.cam.ortho else 1.0 / self._tan_half()

    def project(self, points):
        """(N,3) world points -> (N,2) screen (logical pixels), plus mask for visible points."""
        c = self.cam
        v = points - c.eye
        x, y, z = v @ c.right, v @ c.up, -(v @ c.back)
        w, h = self.width(), self.height()
        aspect = w / max(h, 1)
        if c.ortho:
            hh = self._half_height()
            sx = w / 2 + x / (hh * aspect) * (w / 2)
            sy = h / 2 - y / hh * (h / 2)
            return np.stack([sx, sy], axis=1), np.abs(z) < self._ortho_depth()
        t = self._tan_half()
        near = self._near()
        z_safe = np.where(z > near, z, np.nan)
        sx = w / 2 + (x / (z_safe * t * aspect)) * (w / 2)
        sy = h / 2 - (y / (z_safe * t)) * (h / 2)
        return np.stack([sx, sy], axis=1), z > near

    def ray(self, pos):
        """(origin, direction) of the view ray. Orthographic: parallel, with the origin behind everything visible."""
        c = self.cam
        w, h = self.width(), self.height()
        nx = (pos.x() / w) * 2 - 1
        ny = 1 - (pos.y() / h) * 2
        if c.ortho:
            hh = self._half_height()
            origin = c.eye + nx * hh * (w / max(h, 1)) * c.right + ny * hh * c.up + c.back * self._ortho_depth()
            return origin, -c.back
        t = self._tan_half()
        d = -c.back + nx * t * (w / max(h, 1)) * c.right + ny * t * c.up
        return c.eye, d / np.linalg.norm(d)

    def _near(self):
        """Front clipping plane: grows live with the camera distance (from ~50 m) so that terrain of kilometers also lies cleanly
        in depth; below that fixed as always (the depth offsets of the strokes are tuned to it)."""
        return max(NEAR, self.cam.dist * NEAR_PER_DIST)

    def _far(self):
        return max(1000.0, self.cam.dist * 100)

    # --- Selection on the core (core/selection.py): camera, switches and view of this viewport ---
    def _cam_projection(self):
        """The camera of this viewport for the selection on the core."""
        c = self.cam
        return selection.Projection(c.eye, c.right, c.up, c.back, self.width(), self.height(), self._tan_half(), bool(c.ortho),
                             self._half_height(), self._near(), self._ortho_depth())

    def _switches(self):
        """What this viewport shows (switches at the top right, drawing aids, shown planes)."""
        lv = self.ws.layers_visible
        return selection.Switches(bool(lv["lines"]), bool(lv["brush"]), bool(lv.get("surfaces", True)),
                                bool(self.planes_visible), tuple(p.id for p in self._visible_planes()))

    def _vis(self):
        """What is visible and selectable: derived from the counter of the core and from the switches - a mouse movement
                builds nothing on it."""
        core = self.scene.core
        return selection.vis(core, self._switches(), selection.copies(core), self.ws.nets)

    def _ray_plane(self, pos, plane):
        """Intersection point and ray parameter with the (infinite) plane (a read.Plane)."""
        eye, d = self.ray(pos)
        n = plane.normal
        denom = d @ n
        if abs(denom) < 1e-6:
            return None, None
        s = ((plane.origin - eye) @ n) / denom
        return (eye + s * d, s) if s > 0 else (None, None)

    # --- What is drawn on: the handling of the session, read at the core ---
    def _draw_plane(self):
        """The plane drawn on (read.Plane): during a free stroke the imagined view plane through its start point,
        otherwise the active plane of the session."""
        if self._free_plane is not None:
            return self._free_plane
        return read.drawing_plane(self.scene.core.objects.get(self.scene.active_plane))

    def _draw_surface(self):
        """id of the surface or mesh drawn on instead of the plane - or None: the plane. Also None during a
        free stroke and for a surface that is not shown (hidden, without a shape): one draws only on what one sees."""
        k = self.scene.active_surface if self._free_plane is None else None
        return k if k is not None and self._is_drawing_surface(k) else None

    def _draw_target(self):
        """id of what is drawn on: the surface or mesh, otherwise the plane (None: the imagined plane of a free
        stroke - it is not in the scene)."""
        k = self._draw_surface()
        return k if k is not None else self._draw_plane().id

    def _visible_planes(self):
        """Displayed planes [read.Plane]. Drawing aids off: none at all, not even the base planes - the result raw
        (drawing still continues on the active plane)."""
        if not self.planes_visible:
            return []
        core = self.scene.core
        planes = [e for e in read.planes(core) if not e.preset]
        active = self._draw_plane()
        if active.preset:
            planes.append(active)
        if self.multi_mode:  # base planes in the multi set are visible
            for k in self._multi_surfaces():
                e = read.drawing_plane(core.objects.get(k))
                if e is not None and e.preset and not any(e.id == q.id for q in planes):
                    planes.append(e)
        return [p for p in planes if not p.hidden]

    def _visible_meshes(self):
        """The imported meshes that are shown [object of kind "mesh"] - of an import with proxies the form the view
        shows (render or proxy, read.purpose_hidden); pictures without controls (for the agents) always the render form."""
        core = self.scene.core
        clean = getattr(self, "_clean_frame", False)
        return [o for o in core.objects.values()
                if o.kind == "mesh" and not read.mesh_missing(o) and not read.is_hidden(core, o)
                and not (read.purpose_hidden(core, o) if not clean else o.settings.get("purpose") == "proxy")]

    def _plane_under(self, pos):
        """(plane (read.Plane), point, distance) of the nearest visible plane within its limits."""
        tr = selection.plane_at_ray(self._vis(), self._cam_projection(), pos.x(), pos.y())
        if tr is None:
            return None, None, None
        return read.drawing_plane(self.scene.core.objects[tr.object]), tr.point, tr.depth

    def _plane_border_under(self, pos):
        """id of the own drawing plane whose border lies under the cursor (PICK_PX), not clearly behind a surface -
        otherwise None. (Editing points and edges the inside of a plane is empty space, as is a base plane.)"""
        frames = []
        for plane in self._visible_planes():
            if not plane.preset:
                c = plane.corners()
                frames.append((plane.id, np.vstack([np.linspace(a, b, 33) for a, b in zip(c, np.roll(c, -1, axis=0))])))
        points = dict(frames)
        for _d, id, i, t in self._near_segments(pos, frames, PICK_PX):
            at = self._segment_point(pos, points[id][i], points[id][i + 1], t)
            if self.xray or not selection.occluded(self._vis(), self._cam_projection(), at):
                return id
        return None

    def _physical(self, pos):
        dpr = self.devicePixelRatioF()
        pw, ph = int(self.width() * dpr), int(self.height() * dpr)
        return int(pos.x() * dpr), ph - 1 - int(pos.y() * dpr), (pw, ph)

    def _unbind_vao(self):
        """moderngl leaves its last vertex array bound. Qt's QPainter would write its own
        attributes into it and destroy it -> always unbind after own GL."""
        self.context().extraFunctions().glBindVertexArray(0)

    def _mesh_samples(self, samples, meshes=None):
        """For each screen point (id, point, distance) of the frontmost surface or mesh among meshes (ids;
                default: all shown), otherwise (None, None, None): per screen point a view ray in object space against the nets
                of the surfaces and meshes (core/selection.py) - the same route as for ONE point (_mesh_under), no pick image
                from the graphics card. (A stroke on a surface, a straight line projected onto a mesh, the eraser.)"""
        si, bl = self._vis(), self._cam_projection()
        parts = None if meshes is None else set(meshes)
        out = []
        for s in samples:
            u, r = bl.ray(s.x(), s.y())
            tr = selection.ray_hit(si, u, r, copies=False, parts=parts)
            out.append((None, None, None) if tr is None else
                       (tr.part if tr.kind == "surface" else tr.object, tr.point, tr.depth))
        return out

    def _mesh_under(self, pos, meshes=None):
        """(id, point, distance) of the surface or mesh under the cursor, otherwise (None, None, None): the
                view ray in object space against the nets of the surfaces and meshes (core/selection.py) - no pick image.
                meshes: only these (ids)."""
        parts = None if meshes is None else set(meshes)
        tr = selection.surface_at_ray(self._vis(), self._cam_projection(), pos.x(), pos.y(), copies=False, parts=parts)
        if tr is None:
            return None, None, None
        return tr.part if tr.kind == "surface" else tr.object, tr.point, tr.depth

    @staticmethod
    def _line_samples(p0, p1):
        n = max(2, int((p1 - p0).manhattanLength() / SURFACE_SAMPLE_PX) + 1)
        return [p0 + (p1 - p0) * (i / (n - 1)) for i in range(n)]

    def _mesh_line(self, p0, p1, mesh):
        """Project the screen segment p0 -> p1 onto the surface or mesh with the id mesh.
        Returns the points from the start to the first place where the mesh is left – an adjoining
        surface does not continue the line (drawing target is only the active surface)."""
        points = []
        for hit_mesh, point, _ in self._mesh_samples(self._line_samples(p0, p1), [mesh]):
            if hit_mesh != mesh:
                break
            points.append(point)
        return points

    def _continues(self, prev, point):
        """Does point lie in space directly next to prev (stroke changes seamlessly to an adjoining surface)?"""
        depth = (prev - self.cam.eye) @ -self.cam.back
        return np.linalg.norm(point - prev) < CONTINUE_PX * float(self._world_per_px(depth))

    def _pickables(self):
        """ids of everything that occludes and can be drawn on like on a mesh: the shown meshes and surfaces
        (their pick items for the graphics card: _pick_items)."""
        return [o.id for o in self._visible_meshes()] + [fl.id for _o, fl in self._visible_surfaces()]

    # --- Multi-plane mode (B) ---
    def _is_drawing_surface(self, id):
        """Can one draw on it? A plane, a surface that is shown and has a shape, an imported mesh whose file is there."""
        core = self.scene.core
        hit = read.find(core, id) if id is not None else None
        if hit is None:
            return False
        o, fl = hit
        if fl is not None:
            return read.shown(core, id) and read.has_shape(o, fl)
        return o.kind == "plane" or o.kind == "mesh" and not read.mesh_missing(o)

    def _multi_surfaces(self):
        """The multi set [id]: planes, surfaces and meshes drawn on in multi mode. Independent of the selection
        (is kept when switching to selection mode)."""
        found = [k for k in self.scene.multi_ids if self._is_drawing_surface(k)]
        return found or [self._draw_target()]  # empty set: the active surface

    def _toggle_multi(self, id):
        """Multi mode: clicking a surface adds it to the set or removes it again. (The set is handling like the
                active drawing surface - no undo step, not in the core.)"""
        ids = self.scene.multi_ids
        name = read.name(self.scene.core, id)
        if not any(self._is_drawing_surface(i) for i in ids):
            # empty set (only stood in for the active surface): the first click starts a new set
            ids.clear()
            ids.append(id)
            self._activate(id)
            self.notify(keymap.fmt(tr('Drawing on: {0} – click more surfaces: add · {key:draw.multi}: multi off')).format(name))
            return self._changed()
        if id in ids:
            was_active = id == self._draw_target()
            ids.remove(id)
            rest = [i for i in ids if self._is_drawing_surface(i)]
            if was_active and rest:
                self._activate(rest[-1])  # the most recently added stays active
            self.notify(keymap.fmt(tr('{0} removed ({1} surface(s)) – {key:draw.multi}: multi off')).format(name, len(rest)))
        else:
            ids.append(id)
            self._activate(id)  # last clicked = active (mouse wheel, [ ], F: color)
            self.notify(keymap.fmt(tr('{0} added ({1} surface(s)) – click again: remove · {key:draw.multi}: multi off')).format(name, len(ids)))
        self._changed()

    def _multi_samples(self, samples):
        """For each screen point (point, id of the surface) of the first hit under the selected
        surfaces; planes count only within their grid. (None, None) in gaps.
        Drawing happens only on visible things: an unselected mesh in front blocks
        (except in X-ray mode). Unselected planes never block."""
        core = self.scene.core
        surfaces = self._multi_surfaces()
        planes = [e for e in (read.drawing_plane(core.objects.get(k)) for k in surfaces) if e is not None]
        endless = len(surfaces) == 1  # a single plane: infinite as in isolation
        meshes = [k for k in surfaces if read.kind(core, k) in ("mesh", "surface")]
        mesh_hits = self._mesh_samples(samples, meshes if self.xray else None)
        out = []
        for pos, (mesh, m_point, m_dist) in zip(samples, mesh_hits):
            if mesh is None:
                best = (None, None, None)
            elif mesh in meshes:
                best = (m_point, mesh, m_dist)
            else:  # unselected mesh in front: only planes in front can still hit
                best = (None, None, m_dist)
            for plane in planes:
                hit, s = self._ray_plane(pos, plane)
                if hit is not None and (endless or plane.contains(hit)) and (best[2] is None or s < best[2]):
                    best = (hit, plane.id, s)
            out.append(best[:2])
        return out

    @staticmethod
    def _split_runs(hits, kinds=False):
        """Split hits [(point, id of the surface)] into lines: new line at a gap or surface change. kinds: additionally per
        line (start, end) as "hit" / "switch" / "gap" (as in multi mode when drawing freehand)."""
        runs, run, surface, out_kinds = [], [], None, []
        start, prev_miss = None, True
        for n, (point, surf) in enumerate(hits):
            if point is None or surf != surface:
                if len(run) > 1:
                    runs.append((run, surface))
                    out_kinds.append((start, "gap" if point is None else "switch"))
                run, surface = [], surf
                start = None if point is None else ("hit" if n == 0 else "gap" if prev_miss else "switch")
            if point is not None:
                run.append(point)
            prev_miss = point is None
        if len(run) > 1:
            runs.append((run, surface))
            out_kinds.append((start, "hit"))
        return (runs, out_kinds) if kinds else runs

    # --- What lies under the cursor ---
    def _line_hit(self, pos, tolerance=PICK_PX, visible=False, only=None, copies=False):
        """Hit (core.selection.Hit) of the line under the cursor or None. visible: lines clearly behind a
                surface do not count (except in X-ray mode)."""
        return selection.line_under(self._vis(), self._cam_projection(), pos.x(), pos.y(), tolerance, only=only,
                                   through=not visible or self.xray, copies=copies)

    def _curve_under(self, pos, tolerance=PICK_PX, snap=False):
        """(reference ("line", object id, line id), 3D point) of the nearest line within tolerance pixels, otherwise
                (None, None).
                snap: only lines at which the magnet snaps (those of the edited objects - with ws.snap_backdrop or
                when none is edited: all). If lines overlap in the image, the front one wins."""
        editing = self._active_strokes() if snap and not self.ws.snap_backdrop else None
        tr = self._line_hit(pos, tolerance, only=editing or None)
        if tr is None:
            return None, None
        return ("line", tr.object, tr.part), tr.point

    def _near_segments(self, pos, items, tolerance):
        """[(distance_px, key, segment_index, t)] - per line the nearest segment, only within tolerance.
                items: [(key, points (N,3))] - for point lists that are not lines of the core (flipbook drawings of the
                paint layer). Lines of the scene are found by core/selection.py."""
        arrays = self._segment_arrays(items)
        if arrays is None:
            return []
        keys, a, b, owner, first = arrays
        sa, oka = self.project(a)
        sb, okb = self.project(b)
        p = np.array([pos.x(), pos.y()])
        ab = sb - sa
        t = np.clip(np.einsum("ij,ij->i", p - sa, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-9), 0, 1)
        d = np.linalg.norm(sa + ab * t[:, None] - p, axis=1)
        d[~(oka & okb) | np.isnan(d)] = np.inf
        near = np.nonzero(d < tolerance)[0]
        best = {}
        for k in near[np.argsort(d[near])]:
            o = int(owner[k])
            if o not in best:
                best[o] = (float(d[k]), keys[o], int(k - first[o]), float(t[k]))
        return list(best.values())

    @staticmethod
    def _segment_arrays(items):
        items = [(k, np.asarray(pts)) for k, pts in items if len(pts) >= 2]
        if not items:
            return None
        counts = np.array([len(pts) - 1 for _, pts in items])
        a = np.vstack([pts[:-1] for _, pts in items])
        b = np.vstack([pts[1:] for _, pts in items])
        owner = np.repeat(np.arange(len(items)), counts)
        first = np.concatenate([[0], np.cumsum(counts)[:-1]])
        return [k for k, _ in items], a, b, owner, first

    def _segment_point(self, pos, a, b, screen_t):
        """3D point on the segment a-b under the cursor: the point nearest to the view ray.
        (Simply transferring the screen parameter to 3D is wrong in perspective –
        for lines running into the depth the point would lie far from the cursor.)"""
        origin, d = self.ray(pos)
        u = b - a
        uu, ud = u @ u, u @ d
        denom = uu - ud * ud  # d has length 1
        if denom < 1e-12 * max(uu, 1e-12):  # segment lies (almost) in the view ray
            return a + u * screen_t
        w0 = a - origin
        s = (ud * (d @ w0) - (u @ w0)) / denom
        return a + u * min(max(s, 0.0), 1.0)

    def _surface_under(self, pos):
        """(id, point) of the nearest plane, mesh or surface under the cursor - (None, None): nothing."""
        plane, p_hit, p_dist = self._plane_under(pos)
        mesh, m_hit, m_dist = self._mesh_under(pos)
        # tie (surface lies exactly on the plane, e.g. a filled rectangle on the ground): the surface
        if mesh is not None and (plane is None or m_dist <= p_dist + 1e-4 * max(p_dist, 1.0)):
            return mesh, m_hit
        return (plane.id if plane is not None else None), p_hit

    def _pick_point(self, pos):
        """3D point under the cursor: first a line, otherwise surface, plane or mesh."""
        tr = self._line_hit(pos)
        return tr.point if tr is not None else self._surface_under(pos)[1]

    def _front_curve(self, pos, tolerance=PICK_PX, exact_over_surface=False):
        """(reference ("line", object id, line id), point, occluded_by) under the cursor: the line only if it does not
        lie clearly behind the visible surface/mesh at this place in space – otherwise (None, None, id of this
        surface). Without a line: (None,
        None, None). Lines on the surface (border, painting) stay hittable. exact_over_surface: if a surface lies under the
        cursor, the click goes to it – unless a line lies exactly beneath (LINE_EXACT_PX)."""
        surface = self._mesh_under(pos)[0]  # drawing surfaces and meshes (planes do not occlude)
        if exact_over_surface and surface is not None:
            tolerance = min(tolerance, LINE_EXACT_PX)
        tr = selection.line_under(self._vis(), self._cam_projection(), pos.x(), pos.y(), tolerance)
        if tr is not None:
            return ("line", tr.object, tr.part), tr.point, None
        if surface is not None and self._line_hit(pos, tolerance) is not None:
            return None, None, surface  # a line lies there, but clearly behind the surface
        return None, None, None

    def _object_under(self, pos):
        """id of the object under a click (None: nothing). Lines take priority – unless they lie clearly behind
        the hit surface in space (seen through tracing paper). Otherwise in dense
        drawings the surface is hardly hittable anymore, because some line runs through behind almost everywhere."""
        # lines only exactly under the cursor: in dense drawings the normal snap radius almost
        # everywhere holds one, and you would no longer reach the surface beneath
        tr = self._line_hit(pos, LINE_EXACT_PX, visible=True)
        if tr is not None:
            return tr.object
        return self._surface_under(pos)[0]
