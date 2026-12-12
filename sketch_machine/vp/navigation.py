"""Camera navigation: fly, focus, views, plane distance, new plane."""
from .common import *  # noqa: F401,F403
from ..i18n import tr
from .. import prefs
from ..core import hierarchy, read


ZOOM_NEAR_PX = 60  # zooming over empty space: a line this near the cursor gives the depth
STRAIGHT = 1e-3  # best-fit plane: thinner than this part of its length is a straight line
FOCUS_LEAST = 0.05  # a single point: this part of its object's extent is framed


class NavigationMixin:
    # --- Camera moves ----------------------------------------------------
    def fly_to(self, target, dist, rot):
        self._flight = (self.cam.state(), (np.asarray(target, float), float(dist), rot), time.monotonic())
        self._flight_timer.start()

    def _step_flight(self):
        start, end, t0 = self._flight
        t = min(1.0, (time.monotonic() - t0) / FLIGHT_SECONDS)
        self.cam.set_state(*Camera.interpolate(start, end, t))
        if t >= 1.0:
            self._stop_flight()
        self.update_view()  # camera only

    def _stop_flight(self):
        self._flight_timer.stop()
        self._flight = None
        if self._flight_ortho is not None:  # axis view reached: now orthographic
            self.cam.ortho = self._flight_ortho
            self._flight_ortho = None

    def _frame_dist(self, size):
        """Distance at which something of this size fits into the image - also into one that is narrower than high."""
        return FOCUS_DIST * size / 10.0 * max(1.0, self.height() / max(self.width(), 1))

    def focus(self, id):
        """Fly to the object or surface with this id: a plane head-on; a null with everything below it; a line
        object, a surface or a mesh at its extent."""
        core = self.scene.core
        hit = read.find(core, id) if id is not None else None
        if hit is None:
            return
        o, fl = hit
        if o.kind == "plane":
            plane = read.drawing_plane(o)
            n = plane.normal
            back = n if n @ self.cam.back >= 0 else -n
            return self.fly_to(plane.origin, self._frame_dist(max(plane.size_u, plane.size_v)), view_for_back(back))
        if o.kind == "null":  # the null with everything below it
            boxes = [b for b in (self._extent(core.objects[i]) for i in core.below(o.id)) if b is not None]
            lo = np.min([b[0] for b in boxes] + [o.transform.t], axis=0)
            hi = np.max([b[1] for b in boxes] + [o.transform.t], axis=0)
            size = max(float(np.linalg.norm(hi - lo)), 1.0)
            return self.fly_to((lo + hi) / 2, self._frame_dist(size), self.cam.rot.copy())
        box = self._extent(o, fl)
        if box is not None:
            size = max(float(np.linalg.norm(box[1] - box[0])), 0.1)
            self.fly_to((box[0] + box[1]) / 2, self._frame_dist(size), self.cam.rot.copy())

    def focus_selection(self):
        """Fly to what is selected: one object or surface (focus), several, or the selected points and edges - their
        frame, but no closer than a small part of the object they belong to. Nothing selected: the drawing surface."""
        parts = self.point_selection + self.edge_selection + self.seg_selection
        if len(self.selection) == 1 and not parts:
            return self.focus(self.selection[0])
        if self.transform_target is None:
            return self.focus(self._draw_target())
        self.fly_to(*self._selection_view(), self.cam.rot.copy())

    def _selection_view(self):
        """(middle, distance) at which the selection fills the image - a single point or a tiny part of an object no closer
        than a small part of that object."""
        parts = self.point_selection + self.edge_selection + self.seg_selection
        lo, hi = self.transform_target.bounds()
        objects = self.scene.core.objects
        around = [e for e in (self._extent(objects[i]) for i in {r[1] for r in parts} if i in objects) if e is not None]
        least = max((FOCUS_LEAST * float(np.linalg.norm(b - a)) for a, b in around), default=0.1)
        return (lo + hi) / 2, self._frame_dist(max(float(np.linalg.norm(hi - lo)), least))

    def _selection_plane(self):
        """Best-fit plane of the selection: (middle, axes, sizes) - axes: rows from the longest to the shortest extent, the
        last one is the normal. None: nothing selected."""
        target = self.transform_target
        pts = target.points() if target is not None else ()
        if not len(pts):
            return None
        middle = pts.mean(axis=0)
        d = pts - middle
        sizes, axes = np.linalg.eigh(d.T @ d / len(pts))
        return middle, axes.T[::-1], np.sqrt(np.maximum(sizes[::-1], 0.0))

    def selection_view(self):
        """Space + 5: look straight at the selection - perpendicular to its best-fit plane, orthographic; a straight line
        has no plane, the view only turns until it lies parallel to the screen. Space + 1 goes back."""
        if self._look is not None:
            return self._no_axis_view()
        plane = self._selection_plane()
        if plane is None or plane[2][0] < 1e-9:
            return self.notify(tr("Look at the selection: first select lines, points or a surface (at least two points)"))
        _middle, (along, _across, back), sizes = plane
        if sizes[1] < STRAIGHT * sizes[0]:
            back = self.cam.back - (self.cam.back @ along) * along
            if np.linalg.norm(back) < 1e-3:  # looking along the line: from above if possible
                back = self.cam.up - (self.cam.up @ along) * along
        self._fly_ortho(*self._selection_view(), back if back @ self.cam.back >= 0 else -back)

    def _extent(self, o, fl=None):
        """(lowest, highest corner) in the world of a line object (its lines and painting; fl: of this surface of it:
        its net) or of an imported mesh - None: nothing there."""
        if o.kind == "mesh":
            if read.mesh_missing(o):
                return None
            lo, hi = read.mesh_frame(o)
            pts = read.with_copies(self.scene.core, o.id, np.array([[x, y, z] for x in (lo[0], hi[0])
                                                                    for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]))
            return (pts.min(axis=0), pts.max(axis=0)) if len(pts) else None
        if o.kind != "lines":
            return None
        if fl is not None:
            net = read.net_world(o, fl, self.ws.display_res, self.ws.auto_res) if read.has_shape(o, fl) else None
            parts = [net[0]] if net is not None and len(net[0]) else []
        else:
            parts = [p for p in [o.world()] + [read.points(o, s) for s in o.paint] if p is not None and len(p)]
        if not parts:
            return None
        pts = read.with_copies(self.scene.core, fl.id if fl is not None else o.id, np.vstack(parts))  # (with its copies)
        if not len(pts):
            return None
        return pts.min(axis=0), pts.max(axis=0)

    # --- navigation preferences (Preferences → Input & Navigation) ---
    def _nav_held(self, mods):
        """Navigating with the mouse: Alt and/or Space held."""
        how = prefs.get("nav_keys")
        old = bool(mods & Qt.AltModifier) and how in ("both", "alt")
        space = self._space and how in ("both", "space")
        return old or space

    def _nav_mode(self, button, mods):
        """Navigating: left orbit, middle pan, right zoom; with the 3-button emulation Shift/Ctrl + left pan/zoom."""
        if button == Qt.LeftButton and prefs.get("emulate_3button"):
            if mods & Qt.ShiftModifier:
                return "pan"
            if mods & Qt.ControlModifier:
                return "dolly"
        return {Qt.LeftButton: "orbit", Qt.MiddleButton: "pan", Qt.RightButton: "dolly"}.get(button)

    def _orbit_point(self, pos):
        """What the camera turns around: the point under the cursor, the selection or the middle of the image."""
        how = prefs.get("orbit_around")
        if how == "center":
            return None
        if how == "selection":
            ids = [k for k in self.selection if read.find(self.scene.core, k) is not None]
            if ids:
                lo, hi = hierarchy.box(self.scene.core, ids)
                return (np.asarray(lo, float) + np.asarray(hi, float)) / 2
        return self._pick_point(pos)

    def _zoom_point(self, pos):
        """What the zoom runs towards: the point in space that stays under the cursor. None: the middle of the image
        (preference off; in a shot camera, so that its framing is not pushed aside)."""
        if not prefs.get("zoom_to_cursor") or self._look is not None:
            return None
        hit = self._zoom_hit(pos)
        if hit is not None:
            return hit
        depth = self._zoom_depth(pos)
        origin, d = self.ray(pos)
        return origin + d * ((depth - origin) @ self.cam.back) / (d @ self.cam.back)

    def _zoom_hit(self, pos):
        """The thing under the cursor: a selected point (also one that shows through a surface), otherwise the visible
        line, surface or mesh (drawing: also a plane) - None over empty space."""
        if self.select_mode and self.point_selection and self.ws.component == "point":
            ref = self._point_under(pos)
            if ref is not None and self._is_chosen_point(ref):
                return self._point_pos(ref)
        line = self._line_hit(pos, visible=True)
        if line is not None:
            return line.point
        return (self._mesh_under(pos) if self.select_mode else self._surface_under(pos))[1]

    def _zoom_depth(self, pos):
        """Over empty space: a point at the depth to zoom to - the selection (if it is in the image), otherwise a line
        near the cursor, otherwise the depth looked at so far. So a zoom just beside something far away gets there."""
        target = self.transform_target if self.select_mode else None
        if target is not None:
            pivot = target.pivot()
            (xy,), (shown,) = self.project(np.asarray(pivot, float)[None])
            if shown and 0 <= xy[0] <= self.width() and 0 <= xy[1] <= self.height():
                return pivot
        line = self._line_hit(pos, ZOOM_NEAR_PX, visible=True)
        return line.point if line is not None else self.cam.target

    def _zoom(self, amount, point):
        self.cam.dolly(-amount if prefs.get("zoom_invert") else amount, point)

    def home(self):
        self._persp_view = None
        self.cam.ortho, self._flight_ortho = False, None
        self.fly_to(np.zeros(3), Camera.HOME_DIST, Camera.home_rot())

    # --- Lens (View → Camera → Lens) ---------------------------------------
    def lens_mm(self):
        """Focal length of this viewport, full frame (24 mm image height)."""
        return 12.0 / math.tan(self.fov / 2)

    def set_lens(self, mm, keep_framing=True):
        """Another lens for this viewport. keep_framing: the camera moves so that the subject at the pivot stays the same
        size - only the perspective changes (100 mm: flatter, graphic; 24 mm: deep). Becomes the lens of new viewports.
        Not inside a shot camera (its pose has its own focal length) -> the focal length set, or None."""
        if self._look is not None:
            self.notify(tr("Inside a shot camera its own focal length applies – Esc leaves the camera"))
            return None
        lo, hi = prefs.BY_KEY["focal_mm"].lo, prefs.BY_KEY["focal_mm"].hi
        mm = min(max(float(mm), lo), hi)
        before = math.tan(self.fov / 2)
        self.fov = 2 * math.atan(12.0 / mm)
        if keep_framing:
            k = before / math.tan(self.fov / 2)
            self.cam.dist *= k
            if self._flight is not None:  # still flying somewhere: arrive with the same framing
                start, end, t0 = self._flight
                self._flight = ((start[0], start[1] * k, start[2]), (end[0], end[1] * k, end[2]), t0)
        prefs.put("focal_mm", mm)
        self.notify(tr("Lens: {0} mm").format(f"{mm:.0f}" if abs(mm - round(mm)) < 0.05 else f"{mm:.1f}"))
        self.update_view()
        return mm

    def axis_view(self, back):
        """Move into an axis view; remember the free view before it (for Space + 1)."""
        if self._look is not None:
            return self._no_axis_view()
        self._fly_ortho(self.cam.target, self.cam.dist, back)
        plane = self._draw_plane()
        single = not self.multi_mode or self._multi_surfaces() == [plane.id]
        if self._draw_surface() is None and plane.preset and single:
            # only a ground plane was active: the ground plane that looks into this view (own ones stay active)
            facing = max((e for e in read.planes(self.scene.core) if e.preset), key=lambda pl: abs(float(pl.normal @ back)))
            if facing.id != plane.id:
                self.scene.active_plane, self.scene.active_surface = facing.id, None
                if self.multi_mode:
                    self.scene.multi_ids = [facing.id]
                self.notify(tr("Drawing on: {0}").format(facing.name))

    def _no_axis_view(self):
        """A shot camera is perspective with its focal length: Esc leaves it first."""
        self.notify(tr("No axis views inside a shot camera – Esc leaves the camera"))

    def _fly_ortho(self, target, dist, back):
        """Into an orthographic view along -back (as in Houdini); the free view before it is remembered (Space + 1)."""
        if self._persp_view is None:
            self._persp_view = self.cam.state()
        self.fly_to(target, dist, view_for_back(back))
        self._flight_ortho = True

    def perspective_view(self):
        """Space + 1 as in Houdini: back to the free view before the last axis view (also while still flying there)."""
        self.cam.ortho, self._flight_ortho = False, None
        if self._persp_view is not None:
            self.fly_to(*self._persp_view)
            self._persp_view = None

    def _plane_distance(self):
        """Distance of the camera to the active plane (to the nearest point of the plane), otherwise the orbit distance.
        Mouse wheel and [ ] follow it – not the camera's pivot, which may lie elsewhere."""
        plane = self._draw_plane()
        if self._draw_surface() is not None or plane is None:
            return self.cam.dist
        eye = self.cam.eye
        rel = eye - plane.origin
        u = np.clip(rel @ plane.axis_u, -plane.size_u / 2, plane.size_u / 2)
        w = np.clip(rel @ plane.axis_v, -plane.size_v / 2, plane.size_v / 2)
        return max(float(np.linalg.norm(eye - (plane.origin + u * plane.axis_u + w * plane.axis_v))), NEAR)

    def _plane_step(self):
        """Step for moving the plane: grows with the camera distance, but is always a round
        number (… 0.1, 0.2, 0.5, 1, 2, 5 …) – so the plane lands on smooth heights like 3.0 instead of 2.87."""
        raw = PLANE_STEP * self._plane_distance() / Camera.HOME_DIST
        base = 10 ** math.floor(math.log10(max(raw, 1e-6)))
        return min((m * base for m in (1, 2, 5, 10)), key=lambda x: abs(math.log(x / raw)))

    # --- Actions ---------------------------------------------------------
    def new_plane(self, pos=None):
        """New plane perpendicular to the view direction. If lines, points or surfaces are selected, it goes through the
        middle of their best-fit plane (in an axis view one cannot otherwise tell whether front or back is meant; after
        Space + 5 it lies exactly in that plane);
        otherwise at the point under the cursor (line, plane or mesh), otherwise at orbit distance.
        Size: fixed fraction of the image height. One undo step (core/draw.plane_created; in the shots a flipbook
        plane: core/shots.flipbook_plane_created); it becomes the active drawing plane. -> its id."""
        if pos is None:
            inside = self._last_pos is not None and self.rect().contains(self._last_pos.toPoint())
            pos = self._last_pos if inside else QPointF(self.width() / 2, self.height() / 2)
        from ..core import shots, draw
        sc, core = self.scene, self.scene.core
        if self._flight is not None:  # (Space + 5, Space + N in one go: the view as it will be)
            self.cam.set_state(*self._flight[1])
            self._stop_flight()
        origin = None
        target = self.transform_target
        if target is not None and target.has_parts and (plane := self._selection_plane()) is not None:
            origin = self._ray_plane(pos, read.virtual_plane(plane[0], self.cam.right, self.cam.up))[0]
        if origin is None:
            origin = self._pick_point(pos)
        if origin is None:
            origin = self._ray_plane(pos, read.virtual_plane(self.cam.target, self.cam.right, self.cam.up))[0]
        if origin is None:
            origin = self.cam.target
        depth = max((origin - self.cam.eye) @ -self.cam.back, NEAR)
        size = _round_nice(NEW_PLANE_VIEW_FRACTION * self._world_per_px(depth) * self.height())
        if self.ws.timing_mode:  # in timing: always a flipbook plane (own type, with its own stroke object)
            id, sc.active_object = shots.flipbook_plane_created(core, origin, self.cam.right, self.cam.up, size)
        else:
            id = draw.plane_created(core, tr("Plane"), origin, self.cam.right, self.cam.up, size)
        core.step()
        sc.active_plane, sc.active_surface = id, None
        if not self.ws.timing_mode:
            sc.last_plane = id
        # only active, not selected: otherwise a gizmo would sit exactly where one is about to keep drawing (the
        # plane appears under the cursor). Moving works via mouse wheel / [ ], click selects it.
        # (the selection determined the position; its gizmo would otherwise be in the way when continuing to draw)
        self.selection, self.edge_selection, self.point_selection, self.seg_selection = [], [], [], []
        self.notify(tr("{0} – draw; [ ] moves it, click selects it").format(read.name(core, id)))
        self._changed()
        return id
