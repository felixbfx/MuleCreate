"""Camera navigation: fly, focus, views, plane distance, new plane."""
from .common import *  # noqa: F401,F403
from ..i18n import tr
from .. import prefs
from ..core import hierarchy, read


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
            dist = FOCUS_DIST * max(plane.size_u, plane.size_v) / 10.0
            return self.fly_to(plane.origin, dist, view_for_back(back))
        if o.kind == "null":  # the null with everything below it
            boxes = [b for b in (self._extent(core.objects[i]) for i in core.below(o.id)) if b is not None]
            lo = np.min([b[0] for b in boxes] + [o.transform.t], axis=0)
            hi = np.max([b[1] for b in boxes] + [o.transform.t], axis=0)
            size = max(float(np.linalg.norm(hi - lo)), 1.0)
            return self.fly_to((lo + hi) / 2, FOCUS_DIST * size / 10.0, self.cam.rot.copy())
        box = self._extent(o, fl)
        if box is not None:
            size = max(float(np.linalg.norm(box[1] - box[0])), 0.1)
            self.fly_to((box[0] + box[1]) / 2, FOCUS_DIST * size / 10.0, self.cam.rot.copy())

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

    @staticmethod
    def _zoom_sign():
        return -1.0 if prefs.get("zoom_invert") else 1.0

    def home(self):
        self._persp_view = None
        self.cam.ortho = False
        self.fly_to(np.zeros(3), Camera.HOME_DIST, Camera.home_rot())

    def axis_view(self, back):
        """Move into an axis view; remember the free view before it (for Space + 1)."""
        if getattr(self, "_look", None) is not None:  # timing camera: perspective with its focal length – Esc first
            return self.notify(tr("No axis views inside a shot camera – Esc leaves the camera"))
        if self._persp_view is None:
            self._persp_view = self.cam.state()
        self.fly_to(self.cam.target, self.cam.dist, view_for_back(back))
        self._flight_ortho = True  # axis views are orthographic as in Houdini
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

    def perspective_view(self):
        """Space + 1 as in Houdini: back to the free view before the last axis view."""
        self.cam.ortho = False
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
        """New plane perpendicular to the view direction. If lines are selected, it lies at the depth of their
        center (in an axis view one cannot otherwise tell whether front or back is meant);
        otherwise at the point under the cursor (line, plane or mesh), otherwise at orbit distance.
        Size: fixed fraction of the image height. One undo step (core/draw.plane_created; in the shots a flipbook
        plane: core/shots.flipbook_plane_created); it becomes the active drawing plane. -> its id."""
        if pos is None:
            inside = self._last_pos is not None and self.rect().contains(self._last_pos.toPoint())
            pos = self._last_pos if inside else QPointF(self.width() / 2, self.height() / 2)
        from ..core import shots, draw
        sc, core = self.scene, self.scene.core
        origin = None
        if self.edge_selection and self.transform_target is not None:
            lo, hi = self.transform_target.bounds()
            origin = self._ray_plane(pos, read.virtual_plane((lo + hi) / 2, self.cam.right, self.cam.up))[0]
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
        self.selection = []
        self.edge_selection = []  # determined the position; its gizmo would otherwise be in the way when continuing to draw
        self.notify(tr("{0} – draw; wheel or [ ] moves it, click selects it").format(read.name(core, id)))
        self._changed()
        return id
