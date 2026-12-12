"""3D viewport: OpenGL for meshes and planes, QPainter overlay for strokes and gizmos.

Navigation like Houdini, axis gizmo like Blender. Drawing happens on the active
drawing surface: a plane (analytic ray intersection) or a mesh (GPU picking).
Several viewports share one workspace (scene, selection, settings); each has
its own camera, perspective or orthographic (axis views).

Structure: this file holds state, Qt events (mouse, keys, tablet), paintGL and the status line. The remaining
tasks live as mixins in sketch_machine/vp/ (shared imports, constants and helpers in vp/common.py):
  selection       selection, pivot, rectangle, loop and connected selection
  picking         projection, rays, what lies under the cursor
  component_edit  edit mode points/edges: find, insert, convert, point marks
  free_draw       free mode (Q)
  snapping        snapping
  cleanup_ops     weld, fuse, cleanup
  surface_ops     loft, curve surface, fill, split; delete, rename, planes
  navigation      camera: fly, focus, views, new plane
  visibility      drawing aids, X-ray, plane switches, hide, paint mode
  drawing         pen, smoothing, pressure, tool choice, straight lines and shapes
  edit_ops        undo/redo, set scene, copy/paste, group
  eraser          eraser
  overlay         QPainter overlay: gizmos, light buttons, markers
  display_lists   lists for the renderer: strokes, surfaces, planes, meshes
"""
from .vp.common import *  # noqa: F401,F403
from .vp.selection import SelectionMixin
from .vp.picking import PickingMixin
from .vp.component_edit import ComponentEditMixin
from .vp.free_draw import FreeDrawMixin
from .vp.snapping import SnapMixin
from .vp.cleanup_ops import CleanupMixin
from .vp.surface_ops import SurfaceOpsMixin
from .vp.navigation import NavigationMixin
from .vp.visibility import VisibilityMixin
from .vp.drawing import DrawingMixin
from .vp.edit_ops import EditOpsMixin
from .vp.eraser import EraserMixin
from .vp.value_tools import ValueToolsMixin
from .vp.extrude_tool import ExtrudeMixin
from .vp.bevel_tool import BevelMixin
from .vp.overlay import OverlayMixin
from .vp.display_lists import DisplayListMixin
from .vp.nulls import NullMixin
from .vp.timing_view import TimingViewMixin
from .vp import key_actions
from . import atmosphere, i18n, keymap, pictures, prefs
from .i18n import tr
from .core import read, model
from PySide6.QtCore import QObject
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QWidget

NAV_MODES = ("orbit", "pan", "dolly")  # mouse camera modes: change only the view, never the scene


class Viewport(SelectionMixin, PickingMixin, ComponentEditMixin, FreeDrawMixin, ValueToolsMixin, ExtrudeMixin, BevelMixin,
               SnapMixin,
               CleanupMixin,
               SurfaceOpsMixin, NavigationMixin, VisibilityMixin, DrawingMixin, EditOpsMixin, EraserMixin,
               OverlayMixin, DisplayListMixin, NullMixin, TimingViewMixin, QOpenGLWidget):
    def __init__(self, workspace=None):
        super().__init__()
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.CompatibilityProfile)  # allows line widths > 1
        fmt.setDepthBufferSize(24)
        self.setFormat(fmt)  # the renderer does MSAA itself, Qt does not pass it through here
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)

        # State shared by all viewports (scene, selection, pen, modes), see workspace.py
        self.ws = workspace if workspace is not None else Workspace()
        self.ws.viewports.append(self)
        if self.ws.current is None:
            self.ws.current = self
        self.status_changed = self.ws.status_changed
        self.scene_changed = self.ws.scene_changed
        self.toggles_changed = self.ws.toggles_changed
        self.area = None  # ViewArea that shares/closes this viewport (None: single viewport)
        self.notes_tool = NotesTool(self)  # notes mode (N)

        self.fov = 2 * math.atan(12.0 / prefs.get("focal_mm"))  # Preferences → Viewport (default: 45°)
        self.cam = Camera()
        self.gizmo = TransformGizmo(self)
        self.renderer = None
        self._gl_error = None
        self._pen_feedback_until = 0.0
        self._feedback_depth = 10.0  # depth under the cursor when adjusting the pen size (world units)
        self._tip = None  # smoothed pen tip (screen) while drawing
        self._erase_filter = None  # eraser: None = everything, "lines" (Ctrl: no painting)
        self._erase_whole = False  # Shift when starting: delete touched lines entirely
        self._erase_last = None
        self._select_hover = None  # (ref, points) of the edge/point under the cursor in S mode
        self._free_plane = None  # free stroke running: the imagined view plane it is drawn on (read.Plane)
        self._free_multi = False  # ... and whether multi mode was on before it (back afterwards)
        self._single_saved = False  # multi with only one surface: like isolation during the stroke
        self._free_hover = None  # free mode: start point under the cursor (3D) or None
        self._pressure = None  # pen pressure (0..1) at the last tablet event, None = mouse
        self._pressure_at = 0.0
        self._pressure_trace = []  # pressure curve of the running stroke (for the stroke width)
        self._free_start = None  # free stroke: (start point, on a line?) - a node arises there
        self._band_end = None  # corner of the selection rectangle while dragging
        self._slide_key = False  # S held: points slide along their line
        self._val = None  # running hardness/smoothing (vp/value_tools.py)
        self._slide = None  # running slide (S held)
        self._extrude = None  # running extrusion (vp/extrude_tool.py)
        self._bevel = None  # running rounding (vp/bevel_tool.py)
        self._last_extrude = None  # ({(object id, line id) of the copy}, direction): X on the copy continues the same pull
        self._fill_last = (None, 0)  # (most recently double-clicked line, loop index) for cycling through

        self.current = None  # points of the stroke currently being drawn
        self._segments = []  # multi mode: already finished pieces [(points, surface)]
        self._current_surface = None  # multi mode: surface of the running piece
        self._straight = False
        self._shape = None  # recognized shape (holding still at the stroke end), readjusted until release
        self._penetrate = False  # P held: straight line on mesh as a real 3D line
        self._ctrl = False  # Ctrl held: gizmo and straight lines snap
        self._ctrl_used = False  # ... not while it is still held from inserting a point (_insert_drag)
        self._shift = False  # with Ctrl: fine steps (tenths)
        self._free_move = False  # Alt mid-drag: move without welding
        self._drag_start = None  # (grip, start point, pivot) of the running gizmo drag
        self._look_sun = None  # (azimuth, height) for one image without controls (clean_image look) instead of the scene's sun
        self._vsnap = False  # V held: pivot snaps to points in axis mode
        self._snap_dot = None  # 3D point where the pen would snap right now (green dot)
        self._arc_end_snap = None  # (point, on_line): snapped end of a recognized arc
        self._paste_restore = None  # (tool before pasting,): gizmo after pasting only temporarily
        self._dup_last = None  # (selection key, center when pasting) of the most recently pasted
        self._dup_step = None  # offset for repeating duplicate
        self._draw_snaps = []  # [(point, on_line)] snapped start/end of the running stroke
        self._draw_ended = False  # stroke has left the mesh
        self._miss_start = None  # cursor position since which the stroke misses the surface
        self._hold_anchor = None
        self._hold_timer = QTimer(self, singleShot=True, interval=HOLD_MS)
        self._hold_timer.timeout.connect(self._straighten)

        self._last_pos = None
        self._press_pos = None
        self._press_hit = None
        self._press_handle = None  # handle of the gizmo under the press in edit mode
        self._press_how = "replace"  # selection on click: replace | add (Shift) | remove (Ctrl)
        self._before_click = None  # what the last click while drawing changed it from (_draw_click, _draw_double_click)
        self._mode = None  # pending | draw | orbit | pan | dolly | plane | gizmo | transform (… – _gesture)
        self._press_button = Qt.LeftButton  # the button of the last press (gesture_end: the release that went missing)
        self._in_input = 0  # a handler of this viewport is running (_in_input): what it opens takes nothing from it
        self._withdrawal = _Withdrawal(self)
        QApplication.instance().applicationStateChanged.connect(self._app_active)
        self._space = False
        self._gizmo_hover = None

        self._flight = None  # (start_state, end_state, start_time)
        # Timing (vp/timing_view.py): look through this camera (id), its field of view; flipbook buffer of this viewport
        self._look, self._cam_tan, self._cam_exact = None, None, False
        self._flip_data, self._frame_painted = None, True
        self._flight_ortho = None  # at the end of the flight orthographic (True) / perspective (False)
        self._persp_view = None  # free view before the jump into an axis view
        self._nav_point = None  # the camera drag turns around this point or zooms towards it
        self._flight_timer = QTimer(self, interval=15)
        self._flight_timer.timeout.connect(self._step_flight)

    def tabletEvent(self, e):
        """Graphics tablet (Wacom): only remember the pressure; do not accept the event - Qt turns it into the
        usual mouse events, all tools work as with the mouse."""
        self._pressure = float(e.pressure())
        self._pressure_at = time.monotonic()
        e.ignore()

    def event(self, e):
        """Alt+letter of the keymap belongs to the viewport (Alt+F curve surface, Alt+D split loft, Alt+A axis mode),
        not to the menu mnemonics of the menu bar (Alt+D = File ...). Ctrl+Z/Y also: undo and redo of the window (Edit menu)
        reach the viewport through its own keyPressEvent – a running tool (bevel, extrude) decides what they do."""
        if e.type() == QEvent.ShortcutOverride and e.modifiers() & Qt.AltModifier and \
                e.key() in keymap.qt_keys_with("Alt"):
            e.accept()
            return True
        if e.type() == QEvent.ShortcutOverride and \
                {"edit.undo", "edit.redo"} & set(keymap.matches(e, self.key_mode())):  # (keys from the keymap)
            e.accept()
            return True
        result = super().event(e)
        return result

    def focusNextPrevChild(self, forward):
        return False  # Tab switches the mode, not the focus

    def update(self):
        """Redraw - in all viewports, since all show the same scene. Something has changed: the
        draw lists (strokes, surfaces) are rebuilt."""
        self.ws.flip_cache = None
        for vp in self.ws.viewports:
            vp._lists_dirty = vp._whole_image = True
            QOpenGLWidget.update(vp)

    def update_live(self):
        """Redraw, only the stroke currently being created has changed: lines and surfaces of the scene stay
        as in the last frame (no surface reconciliation, no re-upload of all strokes) - only the live part is
        rebuilt (_live_draw_list). If the scene does change in the process, it calls update() as usual. The renderer
        then draws only the running stroke onto the image of the scene it kept (renderer.render: live_only) - every
        other request of an image (update, update_view, ...) asks for a whole one (_whole_image)."""
        for vp in self.ws.viewports:
            QOpenGLWidget.update(vp)

    def update_transform(self, ids):
        """Redraw, only the placement of these objects has changed (a gizmo drag of whole objects on the core): The draw
        lists hold points relative to the object and stay as in the last frame - the renderer gets the new matrices
        (Lage table), nothing is rebuilt or uploaded. Meshes: their entries name triangles and matrix, the mesh list
        looks again (per mesh its entry, O(meshes) - the renderer puts the new matrices into its block table, the
        triangles stay where they are). Copies under generators and instances are the exception: they
        depend on where an object stands relative to its generator - the lists look again (and find the same
        operations in the object's coordinates when a group moves as a whole: nothing is rebuilt then either)."""
        ids = set(ids)
        for vp in self.ws.viewports:
            if ids & getattr(vp, "_under_copies", frozenset()):
                vp._lists_dirty = True
            vp._meshes_dirty = True
            vp._whole_image = True
            QOpenGLWidget.update(vp)

    def update_hover(self):
        """Redraw, only the highlight under the mouse has changed (_draw_lists builds the stroke list alone)."""
        self._hover_dirty = self._whole_image = True
        QOpenGLWidget.update(self)

    def update_view(self, all_views=False):
        """Redraw, only the camera of this viewport has moved: strokes and surfaces stay as they are
        (draw lists from the last frame) - as in Blender/Houdini, rotating then costs almost only the GPU.
        all_views: also the other viewports (an overlay like a note has changed)."""
        for vp in (self.ws.viewports if all_views else [self]):
            vp._whole_image = True
            QOpenGLWidget.update(vp)

    def grabFramebuffer(self):
        self._lists_dirty = self._whole_image = True  # image for saving/checking: always from the current state
        return super().grabFramebuffer()

    def clean_image(self, select=(), lines=(), aspect=None, look=None, faint=(), faint_lines=(), ids=False, fog=False):
        """Image of the view as it currently looks (light, X-ray, planes), but without controls: no gizmo,
        no selection, no notes, no drawing aids (planes, helper surfaces, axis crosses), no bars (camera button of the notes). select: these
        objects and surfaces (ids) highlighted as selected, lines: these lines (line ids) colored like selected
        edges (Sketch Brief: the object or line a note points at), faint/faint_lines: likewise, only weaker (the arms of the
        note octopus: parts also meant). aspect: aspect ratio (width/height) of the image - the same
        vertical field of view as a viewport of this format, without changing the window (wider: field of view
        widened and cropped top/bottom, narrower: cropped left/right). look: display for this
        image only - {"xray": opacity or None, "wire": opacity or None, "sun": (azimuth, height) = light on}.
        ids: (image, color ID) - plus per pixel the id of the frontmost mesh/surface (renderer.id_map, -1 =
        nothing), row 0 at the top, cropped the same way. fog: with the atmosphere if it is on (never in pictures for the
        agents: they must see the shapes)."""
        ws = self.ws
        self._clean_fog = bool(fog)
        if look:
            shown = (ws.xray, ws.xray_opacity, ws.wireframe, ws.wire_opacity, ws.light_on)
            ws.xray, ws.wireframe = bool(look.get("xray")), bool(look.get("wire"))
            ws.xray_opacity = float(look.get("xray") or ws.xray_opacity)
            ws.wire_opacity = float(look.get("wire") or ws.wire_opacity)
            if look.get("sun") is not None:
                ws.light_on, self._look_sun = True, tuple(float(x) for x in look["sun"])  # (the scene's sun stays)
        wide = aspect is not None and aspect > self.width() / max(self.height(), 1)
        self._fov_zoom = aspect * self.height() / max(self.width(), 1) if wide else 1.0
        self._want_ids, self._id_map = ids, None
        try:
            img = self._clean_grab(select, lines, faint, faint_lines)
        finally:
            self._fov_zoom, self._want_ids, self._clean_fog = 1.0, False, False
            if look:
                ws.xray, ws.xray_opacity, ws.wireframe, ws.wire_opacity, ws.light_on = shown
                self._look_sun = None
                self.update()
        idm = None
        if ids:
            idm = self._id_map[::-1] if self._id_map is not None else np.full((img.height(), img.width()), -1.0)
            self._id_map = None
        if aspect is not None:
            w, h = img.width(), img.height()
            cw, ch = (w, round(w / aspect)) if wide else (round(h * aspect), h)
            x0, y0 = (w - cw) // 2, (h - ch) // 2
            img = img.copy(x0, y0, cw, ch)
            if idm is not None:
                idm = idm[y0:y0 + ch, x0:x0 + cw]
        return (img, idm) if ids else img

    def _clean_grab(self, select, lines, faint=(), faint_lines=()):
        ws = self.ws
        saved = (ws.select_mode, ws.notes_mode, ws.selection, ws.edge_selection, ws.point_selection,
                 ws.seg_selection, ws.active_note, ws.notes_visible, ws.planes_visible)
        ws.planes_visible = False  # drawing aids (planes, helper surfaces, axis crosses) never in the image
        ws.select_mode, ws.notes_mode = bool(select), False
        ws.selection, ws.edge_selection, ws.point_selection, ws.seg_selection = list(select), [], [], []
        ws.active_note, ws.notes_visible = None, False
        self._clean_frame = True
        weak = QColor(STROKE_COLOR)  # weakly highlighted: between stroke and selection color
        weak.setRgbF(*(a + (b - a) * FAINT_MIX for a, b in zip(QColor(STROKE_COLOR).getRgbF()[:3],
                                                                QColor(SELECTED_STROKE_COLOR).getRgbF()[:3])))
        core = self.scene.core
        self._extra_tint = {("line", o.id, lid): weak for lid in faint_lines for o in [read.owner(core, lid)]
                            if o is not None}
        self._extra_tint.update({("line", o.id, lid): SELECTED_STROKE_COLOR for lid in lines
                                 for o in [read.owner(core, lid)] if o is not None})
        self._faint = set(faint) - set(select)
        try:
            return self.grabFramebuffer()
        finally:
            self._clean_frame, self._extra_tint, self._faint = False, {}, set()
            (ws.select_mode, ws.notes_mode, ws.selection, ws.edge_selection, ws.point_selection, ws.seg_selection,
             ws.active_note, ws.notes_visible, ws.planes_visible) = saved
            self.update()

    def _draw_lists(self):
        """(strokes of the scene, live strokes, surfaces, meshes) for this image. After update() the lists look at
        what has changed (per object: its parts in the core and its view state, vp/display_lists.py) - what is the
        same stays the same list, the same entries; otherwise (rotating, drawing, a drag of whole objects) nobody
        looks at all. The live part (running stroke) every time."""
        # Camera modes show the same lists as without a key: starting and releasing rotate/pan rebuilds nothing;
        # likewise the stroke while it is being created (it is itself in the live part)
        mode = None if self._mode in NAV_MODES + ("pending", "draw") else self._mode
        guard = (self.scene, mode, self.select_mode, self._ctrl, self._shift)
        cached = getattr(self, "_lists_cache", None)
        fresh = cached is None or cached[0][0] is not guard[0] or cached[0][1:] != guard[1:]
        if getattr(self, "_lists_dirty", True) or fresh:
            surfaces, strokes, meshes = self._surface_draw_list(), self._scene_stroke_list(), self._mesh_draw_list()
            if not fresh and len(meshes) == len(cached[3]) and all(a[0] is b[0] and a[1] == b[1] for a, b in zip(meshes, cached[3])):
                meshes = cached[3]
            if fresh or strokes is not cached[1] or surfaces is not cached[2] or meshes is not cached[3]:
                cached = self._lists_cache = (guard, strokes, surfaces, meshes)
            self._flip_data = self._flip_draw_data()  # flipbook drawings of all frames (the frame only selects ranges)
            self._lists_dirty = False
        else:
            if getattr(self, "_meshes_dirty", False):  # placement of whole objects (update_transform): the meshes look again
                meshes = self._mesh_draw_list()
                if len(meshes) != len(cached[3]) or not all(a[0] is b[0] and a[1] == b[1] for a, b in zip(meshes, cached[3])):
                    cached = self._lists_cache = (guard, cached[1], cached[2], meshes)
            if getattr(self, "_hover_dirty", False):  # only the highlight under the mouse: the strokes look again
                strokes = self._scene_stroke_list()
                if strokes is not cached[1]:
                    cached = self._lists_cache = (guard, strokes, cached[2], cached[3])
        self._hover_dirty = self._meshes_dirty = False
        return cached[1], self._live_draw_list(), cached[2], cached[3]

    def _resolve_pending_paste(self, force=False):
        """A pasted/duplicated copy of lines only counts once it has been moved. If one turns to something else while
        it still lies exactly on the original – the kern has not changed since the paste –, it disappears again (no
        duplicate lines): the paste step is taken back."""
        pending = self.ws.pending_paste
        if not pending or self._mode == "transform":
            return
        refs, rev = pending
        if not force and self.select_mode and set(self.edge_selection) == set(refs):
            return
        self.ws.pending_paste = None
        core = self.scene.core
        if core.rev != rev or core._open:
            return  # moved (or something else happened since): the copy stays
        core.undo(picks=False)
        self.edge_selection = [r for r in self.edge_selection if r not in refs]
        self._changed()
        self.notify(tr("Copy not moved – it lay exactly on the original and was removed again"))

    def _changed(self):
        """The scene has changed."""
        self.ws.flip_cache = None  # drawings of the flipbook planes may have changed
        # (There is nothing to reconcile and nothing to update: every reader reads the core, what it derives from it
        # hangs on its parts.)
        core = self.scene.core
        self._rev_reported = (core, core.rev)
        self.ws.points_cache = None
        self.selection = [i for i in self.selection if read.find(core, i) is not None]
        if self.edge_selection or self.point_selection or self.seg_selection:
            # What is selected must still exist and be visible: one look into the core per reference (core/selection.py)
            # – not even across all lines of the scene
            from .core import selection
            si = self._vis()
            self.edge_selection = [r for r in self.edge_selection if selection.line_shown(si, r[1], r[2])]
            self.point_selection = [r for r in self.point_selection if selection.point_valid(si, r[1], r[2], r[3])]
            self.seg_selection = [r for r in self.seg_selection if selection.piece_valid(si, r[1], r[2], r[3], r[4])]
        self.scene_changed.emit()
        self.emit_status()
        self.update()

    def _cancelled(self, pressed=False):
        """A gesture ends prematurely – an error occurred in the middle of it: whatever was begun (running stroke, drag) is discarded, and what the gesture
        has already written into the core is taken back (Scene.discard) – nothing is left half-way in the open
        undo step and merges with the next gesture. pressed: the mouse button is still down – its
        release belongs to this discarded command (always for a running drag, even if a key aborted it)."""
        self._hold_timer.stop()
        self.current, self._segments, self._straight, self._shape = None, [], False, None
        self._draw_snaps, self._snap_dot, self._tip = [], None, None
        self._val = self._slide = self._extrude = self._bevel = None
        if self.gizmo.dragging:
            self.gizmo.cancel()
            self.gizmo.point_snap, self._drag_start = None, None
            self._free_move = False
            pressed = True
        core = self.scene.core
        if core.open:
            core.discard()
        if getattr(self, "_rev_reported", None) != (core, core.rev):  # the core is another state than last announced
            self._changed()
        if self._mode not in NAV_MODES:
            self._mode = "consumed" if pressed else None

    # --- The gesture has the input (review G4, N3) --------------------------------------------------------------
    # Rule: a gesture ends cleanly when the input is withdrawn from it – the viewport loses it to another
    # window, a dialog or another widget (focus, click, menu shortcut), the application becomes inactive (Alt+Tab),
    # or a drag sees its mouse button no longer pressed (its release was lost). It then ends the way it
    # ends by itself: committed – a drag as on release, a modal tool as on the confirming click. As in
    # Blender only its own end confirms and only Esc/right-click cancels; a withdrawal is no cancellation, what
    # was dragged stays as the artist last saw it and is one undo step (Ctrl+Z takes it back –
    # discarded work cannot be brought back). Afterwards no step is open: MCP and note board write.
    @property
    def _mode(self):
        return self.__dict__.get("_modus")

    @_mode.setter
    def _mode(self, value):
        self.__dict__["_modus"] = value
        self._watch()

    def _gesture(self):
        """What is running? None – or "modal": a tool that follows the mouse without a pressed button until click or
        Enter (extrude, bevel, hardness/smooth, rotate note); "drag": everything that began with a pressed button
        (gizmo, stroke, eraser, camera ...). "consumed" (the press is used up, only the
        release is awaited) is none of them."""
        m = self._mode
        if m is None or m == "consumed":
            return None
        if (m in ("extrude", "bevel") or m == "value" and not (self._val or {}).get("pressed")
                or m == "note" and self.notes_tool.rotates):
            return "modal"
        return "drag"

    def _watch(self):
        """While a gesture is running, the viewport watches the input of the whole application (_withdrawal) – otherwise
        not: no event outside a gesture costs Python anything."""
        watch = self.__dict__.get("_withdrawal")
        if watch is None:
            return
        users = self._gesture() is not None
        if users != watch.users:
            watch.users = users
            app = QApplication.instance()
            app.installEventFilter(watch) if users else app.removeEventFilter(watch)

    def _app_active(self, state):
        if state != Qt.ApplicationActive:  # Alt+Tab, another program: the input is gone
            self.withdrawn()

    def withdrawn(self):
        """From outside (the application, another widget): the input is withdrawn from the gesture. Not while a
        handler of this viewport is running – a dialog that the gesture opens itself withdraws nothing from it."""
        if not self._in_input:
            self.gesture_end()

    def gesture_end(self):
        """The running gesture ends committed (rule above)."""
        if self._gesture() is None:
            return
        m = self._mode
        try:
            if m == "extrude":
                self.finish_extrude(True)
            elif m == "bevel":
                self._finish_bevel(True)
            elif m == "value":
                self.finish_value(True)
            elif m == "note" and self.notes_tool.rotates:
                self.notes_tool._end_rotate(True)
            else:  # a drag: its release, at the last mouse position
                pos = QPointF(self._last_pos if self._last_pos is not None else
                              self._press_pos if self._press_pos is not None else
                              QPointF(self.width() / 2, self.height() / 2))
                self.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, pos, QPointF(self.mapToGlobal(pos)),
                                                   self._press_button, Qt.NoButton, Qt.NoModifier))
        except Exception:
            self._cancelled()
            raise
        finally:
            if self._gesture() is not None:  # (a tool that does not report its own end)
                self._mode = None
        self.update()

    # --- Drawing on the active surface ----------------------------------
    def _surface_hit(self, pos):
        """Point on the active drawing surface under the cursor or None."""
        mesh = self._draw_surface()
        if mesh is None:
            return self._ray_plane(pos, self._draw_plane())[0]
        hit_mesh, point, _ = self._mesh_under(pos, [mesh])  # only the target surface: nothing in front blocks it
        return point if hit_mesh == mesh else None

    # --- Display ------------------------------------------------------
    def initializeGL(self):
        try:
            self.renderer = Renderer(moderngl.create_context(), self.context().functions())
        except Exception as exc:  # e.g. driver without OpenGL 3.3
            self.renderer, self._gl_error = None, str(exc)

    def _occlusion(self, ask, listen):
        """(N,) bool: which of these points the surfaces and meshes of the image just rendered do not cover
        (renderer.points_visible). Reading back stalls the frame until the graphics card is done - so it is asked only
        when the answer can be another: the coverage depends on the camera, the state of the core (its counter), the
        lists the image was drawn from (surfaces, meshes: listen) and the X-ray setting; the answer also on the
        points. All the same as last time -> the last answer. In a drag (a step of the core is open) the counter does
        not count – every move gives a new one –, the answer from before holds for the same number of points as long as
        camera, image size, core and display are the same (G4, N5: zooming with the wheel during a modal tool asks
        again); after the release the counter is another and it is asked again. ask: {who asks (point marks, notes): points} - each keeps its own answer; what has to be asked is
        read back in ONE pass (every read back waits for the graphics card). -> {who: (N,) bool}"""
        r, core = self.renderer, self.scene.core
        state = (r._frame_vp.tobytes(), tuple(r._frame_size), core, core.rev, self.surface_opacity,
                 self.xray_opacity if self.xray else None)
        remember = self.__dict__.setdefault("_verdeckt", {})
        without_counter = lambda s: s[:3] + s[4:]
        out, open = {}, []
        for kind, points in ask.items():
            pts = np.ascontiguousarray(points, dtype="f4").reshape(-1, 3)
            last = remember.get(kind)
            if last is not None and len(last[3]) == len(pts) and (
                    core.open and without_counter(last[0]) == without_counter(state)
                    or last[0] == state and all(a is b for a, b in zip(last[1], listen)) and np.array_equal(last[2], pts)):
                out[kind] = last[3]
            else:
                open.append((kind, pts))
        if open:
            vis = r.points_visible(np.concatenate([p for _a, p in open]))
            at = 0
            for kind, pts in open:
                out[kind] = vis[at:at + len(pts)]
                at += len(pts)
                remember[kind] = (state, tuple(listen), pts, out[kind])
        return out

    def paintGL(self):
        core = self.scene.core
        self._track_pick_order()
        p = QPainter(self)
        if self.renderer is not None:
            # native GL between begin/endNativePainting, otherwise moderngl's GL state disturbs the QPainter
            p.beginNativePainting()
            fbo = self.renderer.ctx.detect_framebuffer(self.defaultFramebufferObject())
            opacity = self.surface_opacity
            # orthographic: light from far behind along the view direction (parallel like the view)
            light = self.cam.eye + self.cam.back * (1e4 if self.cam.ortho else 0.0)
            sun = self._look_sun or read.sun(core)
            real = (look_mod.uniforms(look_mod.settings(core), sun)
                    if self.ws.light_on and look_mod.real(core) and not getattr(self, "_clean_frame", False) else None)
            self.renderer.hdri_back = (*real["back"], real["exposure"]) if real and real.get("back") else None
            self.renderer.light = (dict(dir=real["dir"] if real and "dir" in real else light_mod.direction(sun), col=light_mod.color(sun), sky=light_mod.SKY_TINT,
                                        away=light_mod.AWAY_DARK, shadow=light_mod.SHADOW_DARK, dome=light_mod.DOME,
                                        bands=read.light_steps(core),
                                        real=real)
                                   if self.ws.light_on else None)
            self.renderer.material_scale = self.ws.material_scale
            clean = getattr(self, "_clean_frame", False)
            self.renderer.sky_sun = sun  # (sky mode: the background follows the scene's sun, light on or off)
            self.renderer.fog = (atmosphere.uniforms(atmosphere.settings(core), sun)
                                 if self.ws.fog_on and (not clean or getattr(self, "_clean_fog", False)) else None)
            # (not for images without controls - brief, MCP: they set light and sun themselves)
            self.renderer.shadow_hold = (self._mode == "transform" and self.gizmo.dragging
                                         and not getattr(self, "_clean_frame", False))
            strokes, live, surfaces, meshes = self._draw_lists()  # meshes: the same list when rotating (view-frustum test)
            # while a stroke is being drawn (and while the pen hovers, ready to touch down) the renderer keeps the image
            # of the scene; an image that only update_live asked for draws just the running stroke onto it
            drawing = self._mode in ("pending", "draw") and not getattr(self, "_clean_frame", False)
            ready = drawing or (self._mode is None and not self.select_mode and not self.notes_mode
                                and not getattr(self, "_clean_frame", False))
            self.renderer.transforms = self._transforms()  # (placement per object as a matrix, from the core)
            self.renderer.pictures = [] if getattr(self, "_clean_frame", False) else \
                pictures.draw_list(self.scene, self.planes_visible)
            self.renderer.outlines = {} if getattr(self, "_clean_frame", False) else self.ws.live_outline
            self.renderer.render(fbo, self.cam, self._projection(), self._focal(), light, meshes,
                                 self._plane_draw_list(), strokes, opacity, live=live,
                                 min_px=self.devicePixelRatioF(), surfaces=surfaces,
                                 view_tan=self._tan_half(),
                                 infinite=self._infinite_plane(), xray=self.xray_opacity if self.xray else None,
                                 wire=self.ws.wire_opacity if self.ws.wireframe else None,
                                 flip=self._flip_frame(), keep=ready,
                                 live_only=drawing and not getattr(self, "_whole_image", True))
            self._whole_image = False
            if not ready and self._mode not in NAV_MODES:
                self.renderer.drop_scene_image()
            self._frame_painted = True  # playback: the next frame only after this image (do not lose frames)
            self._frame_marks = None
            if getattr(self, "_want_ids", False):  # clean_image(ids=True): color ID of this image
                self._id_map = self.renderer.id_map()
                fbo.use()
                self.renderer.ctx.viewport = (0, 0, *fbo.size)
            # points in edit: do not show those occluded by surfaces (X-ray: all) - the GPU checks them in the
            # coverage map of this image, then they are drawn into the image again; notes and their connection lines:
            # parts occluded by geometry as with any line (X-ray: all). Both in one read back (_occlusion).
            ask = {}
            marks = self._net_marks() if self.select_mode and self.ws.component in ("point", "edge") else None
            if marks is not None and not self.xray:
                ask["marken"] = np.array(marks[0] + marks[1], float).reshape(-1, 3)
            notes = None
            if self.ws.notes_visible and self.note_list() and not self.xray:
                notes = self.notes_tool.samples()
                if len(notes[0]):
                    ask["notizen"] = notes[0]
            vis = self._occlusion(ask, (surfaces, meshes)) if ask else {}
            if ask:
                fbo.use()
                self.renderer.ctx.viewport = (0, 0, *fbo.size)
            if marks is not None:
                shared, free, _ = marks
                v_m = vis.get("marken", np.ones(len(shared) + len(free), bool))
                n = len(shared)
                self._frame_marks = ([q for q, v in zip(shared, v_m[:n]) if v], [q for q, v in zip(free, v_m[n:]) if v])
            self.notes_tool.occlusion = None
            if notes is not None:
                self.notes_tool.occlusion = self.notes_tool.distribute(vis.get("notizen"), notes[1], notes[2])
            self.renderer.release_unused(self._mesh_geometries())
            self._unbind_vao()
            p.endNativePainting()
        p.setRenderHint(QPainter.Antialiasing)
        if self.renderer is None:
            p.fillRect(self.rect(), theme.ERROR_BG)
            p.setPen(theme.ERROR_FG)
            p.drawText(self.rect(), Qt.AlignCenter, tr("OpenGL 3.3 not available:\n{0}").format(self._gl_error))
        self._draw_world_axes(p)
        if getattr(self, "_clean_frame", False):  # clean image (clean_image): no controls
            p.end()
            return
        self._draw_nulls(p)
        self._draw_active_outline(p)
        self._draw_plane_spot(p)
        self.notes_tool.draw(p)  # in Shots the shot notes (vp.note_list)
        self._draw_review_pins(p)
        if self.ws.timing_mode:  # Shots: plus camera symbols and viewfinder
            self._draw_timing(p)

        target = self.gizmo_target
        if target is not None:
            self.gizmo.draw(p, target)
            self._draw_pivot(p, target)
        self._draw_axis_gizmo(p)
        self._draw_light_strip(p)
        self._draw_pen_feedback(p)
        if self._mode == "band" and self._band_end is not None:
            p.setPen(QPen(theme.BAND_PEN, 1, Qt.DashLine))
            p.setBrush(theme.BAND_FILL)
            p.drawRect(QRectF(self._press_pos, self._band_end).normalized())
        self._draw_smooth_string(p)
        self._draw_eraser(p)
        self._draw_snap_marks(p)
        self._draw_free(p)
        self._draw_surface_snaps(p)
        self._draw_value_hud(p)
        self._draw_tool_bar(p)
        self._draw_view_label(p)
        p.end()

    # --- Context menu ------------------------------------------------------
    def _chosen_styles(self):
        """The styles ("pencil", "brush") of the selected lines: edges, partial pieces (each the whole line) and the
        lines of selected line objects."""
        core = self.scene.core
        lines = [(r[1], r[2]) for r in list(self.edge_selection) + list(self.seg_selection)]
        chosen = [ln for oid, lid in dict.fromkeys(lines) for o in [core.objects.get(oid)]
                  if o is not None and o.kind == "lines" for ln in [o.geo.line(lid)] if ln is not None]
        chosen += [ln for k in self.selection for o in [core.objects.get(k)] if o is not None and o.kind == "lines"
                   for ln in o.geo.lines]
        return {read.style(ln) for ln in chosen}

    def _context_menu(self, pos, global_pos):
        core = self.scene.core
        chosen_ids = [k for k in self.selection if read.find(core, k) is not None]
        surface_chosen = any(read.kind(core, k) == "surface" for k in chosen_ids)
        menu = QMenu(self)
        if self.select_mode:  # edit: the most important first
            menu.addAction(tr("Selection to New Object") + "\t" + keymap.label("object.to_new_object"),
                           self.group_selection).setEnabled(
                bool(self.edge_selection or self.seg_selection or self.point_selection))
            styles = self._chosen_styles()
            menu.addAction(tr("Convert to brush stroke (current color)"), lambda: self.convert_lines("brush")).setEnabled(
                bool(styles - {"brush"}))
            menu.addAction(tr("Convert to pencil"), lambda: self.convert_lines("pencil")).setEnabled(
                "brush" in styles)
            menu.addSeparator()
        menu.addAction(tr("New Plane") + "\t" + keymap.label("view.new_plane"), lambda: self.new_plane(pos))
        menu.addAction(tr("New Stroke") + "\t" + keymap.label("view.new_stroke"), self.new_stroke)
        if not self.select_mode:
            menu.addAction(tr("Selection to New Object") + "\t" + keymap.label("object.to_new_object"),
                           self.group_selection).setEnabled(bool(self.edge_selection))
        menu.addAction(tr("Loft (points: smooth line)") + "\t" + keymap.label("surface.loft"), self.do_loft_key).setEnabled(
            bool(self.edge_selection or self.seg_selection) or surface_chosen or len(self.point_selection) > 1)
        menu.addAction(tr("Straight Loft (points: straight line)") + "\t" + keymap.label("surface.loft_straight"),
                       lambda: self.do_loft_key(straight=True)).setEnabled(
            bool(self.edge_selection or self.seg_selection) or surface_chosen or len(self.point_selection) > 1)
        aid = menu.addAction(tr("Helper surface (for drawing on only)"), self.toggle_surface_aid)
        aid.setEnabled(surface_chosen)
        menu.addAction(tr("Delete all lines"), self.clear_all_curves)
        menu.addSeparator()
        world = menu.addAction(tr("Pen size in world units"))
        world.setCheckable(True)
        world.setChecked(self.pen_world_mode)
        world.toggled.connect(lambda on: prefs.put("pen_world_mode", on))  # (saved; the main window applies it)
        ext = menu.addAction(tr("Extruding creates surfaces"))
        ext.setCheckable(True)
        ext.setChecked(self.ws.extrude_surface)
        ext.toggled.connect(lambda on: prefs.put("extrude_surface", on))
        upright = menu.addAction(tr("Free mode: upright plane (instead of facing the camera)"))
        upright.setCheckable(True)
        upright.setChecked(bool(getattr(self.ws, "free_upright", False)))
        upright.setToolTip(keymap.fmt(tr('{key:draw.free}: the imagined plane through the start point stands upright '
        '(turned towards the camera) – dragging up draws truly vertical, even when '
        'looking down at an angle')))
        upright.toggled.connect(lambda on: prefs.put("free_upright", on))
        menu.addAction(tr("Preferences: Drawing …"), lambda: self.window().open_settings(prefs.DRAWING))
        menu.addAction(tr("Preferences: Snapping …"), lambda: self.window().open_settings(prefs.INPUT))
        axis = menu.addAction(tr("Axis Mode") + "\t" + keymap.label("edit.axis_mode"))
        axis.setCheckable(True)
        axis.setChecked(self.ws.axis_mode)
        axis.toggled.connect(self.set_axis_mode)
        menu.addAction(tr("Reset axis"), self.reset_pivot).setEnabled(self.has_custom_pivot())
        menu.addSeparator()
        deletable = [k for k in chosen_ids if not (core.objects.get(k) is not None and core.objects[k].kind == "plane"
                                                   and core.objects[k].settings.get("preset"))]
        menu.addAction(tr("Delete Selection") + "\t" + keymap.label("edit.delete"), self.delete_selection).setEnabled(
            bool(deletable or self.edge_selection or self.seg_selection or self.point_selection))
        if any(self._selection_key()):
            menu.addAction(tr("Focus") + "\t" + keymap.label("view.focus"), self.focus_selection)
            menu.addAction(tr("Facing the selection") + "\t" + keymap.label("view.selection"), self.selection_view)
        if self.area is not None:
            menu.addSeparator()
            menu.addAction(tr("Split left/right"), lambda: self.area.split(self, Qt.Horizontal))
            menu.addAction(tr("Split top/bottom"), lambda: self.area.split(self, Qt.Vertical))
            maximized = self.area.is_maximized()
            menu.addAction((tr("Show all viewports") if maximized else tr("Maximize")) + "\t" + keymap.label("view.maximize"),
                           lambda: self.area.toggle_maximize(self)).setEnabled(self.area.count() > 1)
            menu.addAction(tr("Close viewport"), lambda: self.area.close_viewport(self)).setEnabled(self.area.count() > 1)
        menu.exec(global_pos)

    # --- Input ----------------------------------------------------------
    def mousePressEvent(self, e):
        if self.notes_tool.editor is not None or self.notes_tool.dismiss_click:
            self.notes_tool.dismiss_click = False  # tapping a heading: a click beside it only ends the typing
            self.notes_tool.finish_edit()
            self._mode = "consumed"
            return
        self.setFocus()
        self._stop_flight()
        self._before_click = None  # (only a double-click right after a click while drawing takes that click back)
        pos = e.position()
        pressure = self._current_pressure()
        self._pressure_trace = [pressure] if pressure is not None else []
        self._press_tablet = pressure is not None  # pen: larger click tolerance (wobbles when tapping)
        self._press_time = time.monotonic()
        self._last_pos = self._press_pos = pos
        self._lazy_start = False  # stroke starts only where it reaches the active surface
        b, mods = e.button(), e.modifiers()
        self._press_button = b
        navigating = self._nav_held(mods)  # Alt and/or Space (Preferences → Input & Navigation)
        target = self.gizmo_target

        if self._mode == "extrude":  # running extrusion: left click confirms, right click cancels
            self.finish_extrude(b == Qt.LeftButton)
            self._mode = "consumed"
            self.update()
            return
        if self._mode == "bevel":  # rounding: left click confirms, right click cancels
            self._finish_bevel(b == Qt.LeftButton)
            self._mode = "consumed"
            self.update()
            return
        if self._mode == "value":  # hardness/smoothing: right click cancels, left confirms on release (dragging works)
            if b == Qt.RightButton:
                self.finish_value(False)
                self._mode = "consumed"
            else:
                self._val["pressed"] = True
            self.update()
            return
        if b == Qt.RightButton and not navigating and self._light_hit(pos) == "fog":
            self._mode = "consumed"
            return self.show_atmosphere(e.globalPosition().toPoint())
        if b == Qt.RightButton and not navigating and self._light_hit(pos) in ("light", "sun"):
            self._mode = "consumed"
            return self.show_light_bands(e.globalPosition().toPoint())
        hit = self._light_hit(pos) if b == Qt.LeftButton and not navigating else None
        if hit == "light":
            self._mode = "consumed"
            return self.set_light(not self.ws.light_on)
        if hit == "fog":  # atmosphere on/off (display only)
            self._mode = "consumed"
            return self.set_fog(not self.ws.fog_on)
        if hit == "sun":  # toggle sun editing on/off (operation, writes nothing)
            self._mode = "consumed"
            return self.set_sun_edit(not self.ws.sun_edit)
        if hit == "disc":  # sky disc: drag the sun of the scene – a drag is one undo step (release)
            self._mode = "sun"
            self._sun_from_disc(pos)
            return
        if b == Qt.LeftButton and not navigating and self._over_close(pos):  # X at the top right
            self._mode = "consumed"
            self.area.close_viewport(self)
            return
        if ((self.notes_mode or self.ws.timing_mode and self._shot_note_hit(pos)) and not navigating
                and b in (Qt.LeftButton, Qt.RightButton) and self.notes_tool.press(e)):
            self._mode = "note"
            self.update()
            return
        if b == Qt.LeftButton and self.erase_mode and not navigating:  # eraser (Alt stays camera)
            self._mode = "erase"
            self._erase_whole = bool(mods & Qt.ShiftModifier and mods & Qt.ControlModifier)  # Ctrl+Shift: delete entirely
            self._erase_last = None  # depth of the frontmost hit (sphere), anew on every drag
            self._erase_warned = False
            self._erase_filter = self._erase_filter_for(mods)
            self._erase(pos, pos)  # (written into the core; the release closes the undo step)
        elif navigating:
            self._mode = self._nav_mode(b, mods)
            self._nav_point = (self._orbit_point(pos) if self._mode == "orbit" else
                               self._zoom_point(pos) if self._mode == "dolly" else None)
            return self.update_view()  # only the camera moves right away: no rebuild at the start
        elif b == Qt.RightButton and mods & Qt.ControlModifier and (widths := self._width_targets(mods)):
            # Ctrl + RMB drag in edge mode: thickness of the selected lines; Ctrl + Shift in drawing: of all lines
            self._mode = "linewidth"
            self._width_set, self._width_total = widths, 1.0
        elif b == Qt.RightButton and mods & Qt.ControlModifier:
            self._mode = "pensize"  # Ctrl + RMB drag: pen size (prepared for the Wacom pen)
        elif b == Qt.RightButton and mods & Qt.ShiftModifier:
            self._mode = "plane" if self._movable_plane() is not None else "consumed"  # Shift + RMB drag: move the plane
            self._plane_total = 0.0
        elif b == Qt.RightButton:
            self._context_menu(pos, e.globalPosition().toPoint())
        elif b == Qt.LeftButton and self.select_mode and self.ws.value_tool and not navigating:
            self._mode = "valpending"  # a click selects as usual, dragging sets the value
            self._press_how = self._how(mods)
        elif (b == Qt.LeftButton and self._slide_key and self.select_mode and self.ws.component == "point"
              and self._valid_points()):
            self._begin_slide(pos)
        elif b == Qt.LeftButton and target is not None and (handle := self.gizmo.hit(pos, target)):
            if self.select_mode:
                self._mode, self._press_handle = "selpending", handle  # a drag moves it, a click selects what lies beneath
                self._press_how = self._how(mods)
            else:
                self._begin_transform(handle, pos, target)
        elif b == Qt.LeftButton and self._in_gizmo(pos):
            self._mode = "gizmo"
        elif b == Qt.LeftButton and self.select_mode:
            self._mode, self._press_handle = "selpending", None
            self._press_how = self._how(mods)
        elif b == Qt.LeftButton and self.ws.timing_mode and (cam_hit := self._cam_under(pos)) is not None:
            self._mode = "consumed"  # timing: click on the camera symbol selects the camera (no stroke)
            self._pick_cam(*cam_hit)
        elif b == Qt.LeftButton and self.ws.timing_mode and not self._timing_can_draw():
            self._mode = "consumed"  # timing: drawing only on flipbook planes (the notice comes from there)
        elif b == Qt.LeftButton:
            # (a click selects the drawing surface or the object, a dragged stroke is written into the core on release:
            # DrawingMixin._write_strokes / _write_paint_strokes)
            self._mode = "pending"
            self._press_how = self._how(mods)
            if self._free_pen() and self._press_how == "replace":
                anchor, on_line = self._free_anchor(pos, with_kind=True)
                if anchor is not None:
                    self._begin_free(anchor)
                    self._free_start = (anchor, on_line)
            elif self.multi_mode and len(self._multi_surfaces()) == 1:
                # only one surface in the set: the stroke arises exactly as in isolation (shapes in the plane etc.)
                only = self._multi_surfaces()[0]
                if only != self._draw_target():
                    self._activate(only)
                self._single_saved = True
                self.ws.multi_mode = False
            # multi mode: (point, surface), the drag may also start in a gap (the view ray in the core, no pick image)
            self._press_hit = self._multi_samples([pos])[0] if self.multi_mode else self._surface_hit(pos)
            if self._free_plane is None and not self._single_saved:
                return self.update_live()  # touching down changes nothing in the scene: the image kept while hovering
            return self.update_view()
        self.update()

    def _begin_transform(self, handle, pos, target, grab=None):
        """A drag of the transform gizmo begins at this handle - or at a point of the selection itself (grab, Gizmo.begin).
        (No undo step beforehand: the core remembers the references on the first write, end_rigid closes it.)"""
        self._ctrl_used = False
        self._drag_start = (handle, QPointF(pos), self.ws.selection_pivot)
        self.gizmo.begin(handle, pos, target, grab)
        self._mode = "transform"

    def _hover_key(self):
        """What a mouse move without a key can change in strokes/surfaces: the highlighted edge or line
        (snap points, cursor rings, gizmo hover are overlays and need no new draw lists)."""
        return self._mode, self._select_hover

    def mouseMoveEvent(self, e):
        if e.buttons() == Qt.NoButton and self._gesture() == "drag":
            # A drag without a pressed button: its release was lost (Alt+Tab in the middle of dragging, released outside the
            # window). It ends here, as on release – nothing follows the mouse without a button. (A drag
            # without a button like G/R/S in Blender does not exist: moving always begins at the gizmo, with a pressed button.)
            return self.gesture_end()
        if e.buttons() == Qt.NoButton and self._mode == "consumed":
            self._mode = None  # (the awaited release was lost: without this the keys stayed dead until the next click)
        before = self._hover_key() if self._mode is None else None
        pos = e.position()
        d = pos - self._last_pos if self._last_pos is not None else QPointF()
        moved = self._press_pos is not None and (pos - self._press_pos).manhattanLength() >= self._click_px()
        self._prev_pos, self._last_pos = self._last_pos, pos
        self._ctrl = bool(e.modifiers() & Qt.ControlModifier)
        self._ctrl_used = self._ctrl_used and self._ctrl
        self._shift = bool(e.modifiers() & Qt.ShiftModifier)
        if self._mode in ("pending", "draw"):
            pressure = self._current_pressure()
            if pressure is not None:
                self._pressure_trace.append(pressure)
        if self._mode == "sun":  # sky disc: drag the sun
            self._sun_from_disc(pos)
            return
        if self.notes_mode and self._mode in (None, "note") or self.ws.timing_mode and self._mode == "note":
            if self._mode is None:
                self._gizmo_hover = self._gizmo_hit(pos)
            self.notes_tool.move(e)
            self.update_view(all_views=True)  # notes, leader lines and drag preview are overlays
            return
        if self.ws.timing_mode and self._mode is None:  # Shots: buttons on the shot note under the cursor
            before = (self.notes_tool.hover, self.notes_tool.sticky and self.notes_tool.sticky[0])
            self.notes_tool.move(e)
            if before != (self.notes_tool.hover, self.notes_tool.sticky and self.notes_tool.sticky[0]):
                self.update_view(all_views=True)

        if self._mode == "pending" and moved and self._free_pen() and self._free_plane is None:
            self.notify(keymap.fmt(tr('Free mode: start the stroke on a line or a surface ({key:draw.free}: off)')))
            self._mode = "consumed"
        if (self._mode == "pending" and moved and self._press_hit is None and not self.multi_mode
                and not self._free_pen()):
            # started beside/behind the active surface: the stroke begins where it reaches it
            hit = self._surface_hit(pos)
            if hit is not None:
                # exactly where the stroke reaches the surface (sampled finely between the mouse positions)
                entry = self._edge_point(pos, self._prev_pos) if self._prev_pos is not None else None
                self._press_hit, self._press_pos = (entry if entry is not None else hit), QPointF(pos)
                self._lazy_start = True
        if self._mode == "pending" and moved and (self.multi_mode or self._press_hit is not None):
            self._mode = "draw"
            if self.multi_mode:
                self._multi_start(self._press_hit)
            else:
                self._under_seen = {}  # (surfaces the points are hits on: _seen_on)
                self._segments, self.current, self._exit = [], [self._seen_on(self._press_hit, self._draw_surface())], None
            # snapping at the start: nearby line end or point on a line
            if self._free_plane is not None and self._free_start is not None:
                snap, on_line = self._free_start  # free mode: exactly at the start point (on a line: node)
            elif self._lazy_start:
                snap, on_line = None, False  # started outside: begins exactly at the border (the connection rule connects)
            else:
                snap, on_line = self._draw_snap(self._press_pos)
            self._draw_snaps = []
            self._start_snapped = snap is not None
            if snap is not None and self.current:
                self.current[0] = snap
                self._draw_snaps.append((snap, on_line))
            self._straight = False
            self._shape = None
            self._draw_ended = False
            self._miss_start = None
            self._tip = QPointF(self._press_pos)
            self._hold_anchor = pos
            self._hold_timer.start()
        idle = self._mode is None and not (self.select_mode or self.erase_mode)
        if self._free_plane is not None and self._mode == "draw":  # free stroke: points/lines at any depth
            shape = self._shape
            self._snap_dot = (self._free_end_snap(pos)[0] if shape is None or shape["kind"] == "arc" and not self._ctrl
                              else None)
        elif self._free_pen():
            self._snap_dot = None  # the ring shows when starting (_free_hover)
        else:
            self._snap_dot = self._end_snap(pos) if idle or self._mode == "draw" and self._shape is None else None
        if self._mode == "selpending" and moved:
            # a handle of the gizmo, a new point in a line (Ctrl) or a point itself - from empty space the rectangle
            if self._press_handle is not None:
                self._begin_transform(self._press_handle, self._press_pos, self.gizmo_target)
            elif not self._insert_drag(self._press_pos) and not self._point_drag(self._press_pos):
                self._mode = "band"
        if self._mode == "draw":
            if self._straight:
                self._update_straight(pos)  # the straight line follows the cursor directly
            else:
                self._pull_tip(pos)
                self._freehand_add(self._tip)
            if not self._straight and (pos - self._hold_anchor).manhattanLength() > HOLD_PX:
                self._hold_anchor = pos
                self._hold_timer.start()  # restart: holding still counts from here
        elif self._mode == "transform":
            alt = bool(e.modifiers() & Qt.AltModifier)
            if alt != self._free_move:  # also detect Alt when the key arrived elsewhere
                self._set_free_move(alt)
            self._drag_snap(pos)
            self.gizmo.update(pos, snap=self._snap_step())
            self.emit_status()
            goal = self.gizmo._drag["target"] if self.gizmo.dragging else None
            if getattr(goal, "only_transform", False):  # whole objects on the core: only their placement is new
                return self.update_transform(goal.ids)
        elif self._mode == "erase":
            self._erase_filter = self._erase_filter_for(e.modifiers())  # can also be switched mid-drag
            self._erase(pos - d, pos)
        elif self._mode == "orbit" or (self._mode == "gizmo" and moved):
            self.cam.orbit(d.x(), d.y(), self._nav_point if self._mode == "orbit" else None)
            self.cam.ortho = False  # rotating leaves the axis view
            self._persp_view = None  # freely rotated: this is now the perspective view
        elif self._mode == "pan":
            self.cam.pan(d.x(), d.y(), 2 * math.atan(self._tan_half()), self.height())
        elif self._mode == "dolly":
            self._zoom((d.x() - d.y()) * 0.006, self._nav_point)
        if self._mode in ("orbit", "pan", "dolly"):
            return self.update_view()  # only the camera: strokes and surfaces stay
        if self._mode == "pensize":
            self._scale_pen(math.exp((d.x() - d.y()) * 0.01))
        elif self._mode == "value":
            self._value_move(pos)
        elif self._mode == "slide":
            self._slide_update(pos)
        elif self._mode == "extrude":
            self._extrude_update(pos)
        elif self._mode == "bevel":
            self._bevel_update(pos)
        elif self._mode == "valpending" and moved:
            hover = self._component_hover(self._press_pos)
            if hover is not None and hover[0] not in (self.point_selection + self.seg_selection + self.edge_selection):
                self._component_click(self._press_pos, "replace")  # under the cursor, not yet selected: select
            self._value_tool_start(self._press_pos)
            if self._mode == "value":
                self._value_move(pos)
        elif self._mode == "linewidth":
            self._width_total *= math.exp((d.x() - d.y()) * 0.01)
            self._scale_widths(self._width_set, self._width_total, drag=True)
        elif self._mode == "plane":
            self._plane_total -= d.y() / PIXELS_PER_STEP * self._plane_step()
            self._shift_plane(self._plane_total, drag=True)
        elif self._mode == "band":
            self._band_end = pos
        elif self._mode is None and self.select_mode:
            self._select_hover = self._component_hover(pos)
            self._snap_dot = self._insert_preview(pos)
            target = self.transform_target
            self.gizmo.hover = self.gizmo.hit(pos, target) if target is not None else None
        elif self._mode is None:
            self._gizmo_hover = self._gizmo_hit(pos)
            self.gizmo.hover = None  # draw mode: no transform gizmo
            # Look for the start point here, never when painting the image: the search on surfaces uses GPU picking, and that
            # in the middle of paintGL confuses the GL context (crash)
            self._free_hover = self._free_anchor(pos) if self._free_pen() else None
        if before is not None and self._hover_key() == before:
            return self.update_view()  # only snap point/cursor moved: strokes and surfaces stay
        if before is not None and before[0] is None and self._mode is None and self.select_mode:
            # only the highlighted line has changed: rebuild only the stroke list, with the preparatory work from the last
            # frame - surfaces, edge lines and owners stay (artist 12.11.: every new line under the mouse rebuilt all
            # lists, 0.2-0.5 s; that hit exactly the moment when you start to rotate)
            return self.update_hover()
        if self._mode in ("pending", "draw") and not self.multi_mode:
            return self.update_live()  # only the running stroke (multi: the target surface can change mid-stroke)
        self.update()

    def mouseReleaseEvent(self, e):
        pos = e.position()
        if self._mode == "sun":  # sun dragged: the drag is one step
            self._mode = None
            return self.drag_end()
        if self._mode == "note":
            self.notes_tool.release(e)
            self._mode = "note" if self.notes_tool.rotates else None  # (rotating runs until the click)
            self._press_pos = None
            self._changed()
            return
        if self._mode in NAV_MODES:  # camera released: nothing has changed in the scene
            self._mode = None
            self._hold_timer.stop()
            return self.update_view()
        clicked = self._press_pos is not None and (pos - self._press_pos).manhattanLength() < self._click_px()
        if self._mode == "draw" and not self._straight:
            self._finish_line(pos)
            self._trim_exit()
        tip = self._tip  # smoothing: pen tip at the end of the string (the stroke ends there)
        self._tip = None
        free = self._free_plane is not None
        painting = self._mode == "draw" and self._painting()  # paint stroke: does not snap, does not split lines
        free_target = None  # free mode: snapped end -> stroke onto the plane through start and target
        if self._mode == "draw" and free and self._shape is None and not self._draw_ended:
            # free mode: end snaps to points/lines at any depth (own logic, _free_span)
            last = self.current if self.current else (self._segments[-1][0] if self._segments else None)
            snap, on_line = self._free_end_snap(pos)
            if snap is not None and last:
                free_target = snap
                self._draw_snaps.append((snap, on_line))
        if self._mode == "draw" and free and self._shape is not None and self._shape["kind"] == "arc" \
                and self._arc_end_snap:
            self._draw_snaps.append(self._arc_end_snap)
            free_target = self._arc_end_snap[0]
        runs = self._finished_runs() if self._mode == "draw" else []
        # all other strokes: how each piece begins/ends (on the surface, change, gap) - the connections
        # themselves are then set by a single rule on the finished geometry (core/draw.stroke)
        kinds = self._stroke_kinds(runs, pos) if runs and not free and not painting else None
        hint = self._cursor_point(pos) if runs and not free and not painting and self.smooth > 0 else None
        if runs and getattr(self, "_press_tablet", False) and self._shape is None:  # pen tapped: no mini stroke
            pts = np.vstack([np.asarray(r, float) for r, _ in runs])
            screen, ok = self.project(pts)
            if ok.any() and float(np.ptp(screen[ok], axis=0).max()) < TABLET_MIN_STROKE_PX:
                runs = []
                self._draw_click(pos, self._press_how)  # a tap is a click
        if free and free_target is not None and runs:
            self._free_span(runs[-1][0], free_target)
        elif runs and not free and not painting and self._shape is None and kinds and kinds[-1][1] == "hit":
            # ended on the surface: the end exactly onto the point below (the connection rule makes it shared)
            last = np.asarray(runs[-1][0][-1], float) if len(runs[-1][0]) else None
            screen, ok = self.project(last[None]) if last is not None else (None, [False])
            end = self._end_snap(QPointF(*screen[0])) if ok[0] else None  # from the stroke end, not from the cursor
            if end is not None:
                runs[-1][0][-1] = end
        if free:  # imaginary view plane away again: the stroke is written without a drawing surface
            self._end_free()
            runs = [(points, None) for points, _ in runs]
        if self._single_saved:  # multi with one surface: stroke is finished, a click collects surfaces again
            self._single_saved = False
            self.ws.multi_mode = True
        if runs and painting:
            self._write_paint_strokes(runs)
        elif runs:
            self._write_strokes(runs, kinds, hint)
        elif self._mode == "pending" and clicked:
            self._draw_click(pos, self._press_how)  # (session operation – no undo step, not in the core)
        elif self._mode in ("extrude", "bevel"):  # mouse button released: continues until the click
            return
        elif self._mode == "value":
            if self._val is not None and self._val["pressed"]:
                self.finish_value(True)
            return
        elif self._mode == "valpending" and clicked:
            hover = self._component_hover(pos)
            chosen = self.point_selection + self.seg_selection + self.edge_selection
            if hover is not None and hover[0] in chosen and self._press_how == "replace":
                self.set_value_tool(None)  # clicked on the selection again: tool off, selection stays
            else:
                self._component_click(pos, self._press_how)
        elif self._mode == "slide":
            self.finish_slide(True)
        elif self._mode in ("erase", "linewidth", "plane"):
            self.scene.core.step()  # the whole drag (erase, line thickness, move plane): one undo step
        elif self._mode == "band":
            self._band_select(QRectF(self._press_pos, pos).normalized(), self._press_how)
            self._band_end = None
        elif self._mode == "selpending" and clicked and (self._press_handle is None or self._beneath_gizmo(pos)):
            self._before_click = self._operation_state()  # (a double-click that follows decides from before it)
            self._component_click(pos, self._press_how)
        elif self._mode == "gizmo" and clicked:
            axis = self._gizmo_hit(pos)
            if axis is not None:
                self.axis_view(axis)
        elif self._mode == "transform":
            target = self.gizmo._drag["target"]
            if self.gizmo.point_snap is not None and hasattr(target, "connect_at"):
                target.connect_at(self.gizmo.point_snap[1])  # V: snapped means connected (within the object)
            self.gizmo.end()  # (CoreTarget.end_rigid: the gesture is one undo step)
            self.gizmo.point_snap = None
            self._drag_start = None
            self._free_move = False
        self._hold_timer.stop()
        self._end_free()
        if self._single_saved:
            self._single_saved = False
            self.ws.multi_mode = True
        self.current = None
        self._under_seen = None
        self._segments = []
        self._straight = False
        self._shape = None
        self._draw_snaps = []
        self._snap_dot = None
        self._mode = None
        self._changed()

    def mouseDoubleClickEvent(self, e):
        if self.ws.timing_mode and e.button() == Qt.LeftButton and not (e.modifiers() & Qt.AltModifier):
            hit = self._cam_under(e.position())
            if hit is not None:  # double-click on the camera symbol: look through the camera
                self._mode = "consumed"
                self.look_through(hit[0].id)
                return
        if ((self.notes_mode or self.ws.timing_mode) and e.button() == Qt.LeftButton
                and not (e.modifiers() & Qt.AltModifier) and self.notes_tool.double_click(e)):
            self._mode = "note"  # the following release only ends (notes branch, no click)
            return
        if self.select_mode and e.button() == Qt.LeftButton and not (e.modifiers() & Qt.AltModifier):
            how = self._how(e.modifiers())
            self._take_back_click()  # (its first click has already acted)
            # every mode: double-click on another object (backdrop too) jumps there, on the edited one selects the loop
            if not self.jump_to_object(e.position(), how):
                self.select_loop(e.position(), how)
                if self.ws.component != "face":  # point/edge mode: the same as points or edges
                    self._convert_selection(self.ws.component)
            self._mode = "consumed"  # do not count the following release as a click
            self._changed()
            return
        if (e.button() == Qt.LeftButton and self._before_click is not None and not self.ws.timing_mode
                and not (e.modifiers() & Qt.AltModifier) and not self._space):
            # drawing: the double-click follows a click (_draw_click) - it jumps into the object under it and is never
            # the start of a stroke (Felix 30.11.: before, it reached mousePressEvent as a second click)
            self._draw_double_click(e.position(), self._how(e.modifiers()))
            self._mode = "consumed"  # the following release is neither a click nor a stroke
            self._changed()
            return
        super().mouseDoubleClickEvent(e)

    def enterEvent(self, e):
        """Shortcuts act in the viewport under the mouse (as in Houdini) - unless someone is typing elsewhere."""
        focus = QApplication.focusWidget()
        if isinstance(focus, Viewport) and focus is not self and focus._gesture() is not None:
            pass  # a running tool (extrusion …) keeps the input: crossing into another viewport does not end it
        elif focus is None or isinstance(focus, Viewport):
            # held keys (Space, P) travel along, otherwise the tool ends at the viewport edge
            held = None
            if isinstance(focus, Viewport) and focus is not self:
                held = (focus._space, focus._penetrate)
            self.setFocus()
            if held and any(held):
                self._space, self._penetrate = held
                self.emit_status()
        super().enterEvent(e)

    def focusInEvent(self, e):
        self.ws.current = self
        self.update_view(all_views=True)  # only the frame of the active viewport changes
        super().focusInEvent(e)

    def leaveEvent(self, _):
        self._last_pos = None
        self._gizmo_hover = None
        self._snap_dot = None
        self.update_view()

    def wheelEvent(self, e):
        steps = (e.angleDelta().y() or e.angleDelta().x()) / 120  # with Shift some systems deliver horizontally
        mods = e.modifiers()
        if self._mode == "value":  # hardness/smoothing: mouse wheel adjusts finely
            return self._value_nudge(steps * 0.05)
        if self._mode is None and self.select_mode and self.ws.value_tool:
            return self._value_tool_wheel(steps)
        if mods & Qt.ControlModifier:
            widths = self._width_targets(mods)
            if widths:  # edge mode: selected lines, drawing + Shift: all lines thicker/thinner (a notch: one undo step)
                return self._scale_widths(widths, 1.1 ** steps)
            self._scale_pen(1.15 ** steps)
            return
        if (prefs.get("wheel_mode") == "plane") != bool(mods & Qt.ShiftModifier):  # Shift: the other function
            self._shift_plane(steps * self._plane_step())
            self.update()
            return
        self._stop_flight()
        self._zoom(steps * WHEEL_ZOOM, self._zoom_point(e.position()))  # the mouse wheel zooms (default since 30.11.)
        self.update_view()

    def key_mode(self):
        """The mode the keymap looks the keys up in: draw | edit | notes | shots."""
        return "shots" if self.ws.timing_mode else "notes" if self.notes_mode else "edit" if self.select_mode else "draw"

    def keyPressEvent(self, e):
        """Keys come from the keymap (keymap.py; what they do: vp/key_actions.py). Fixed here: Space (navigation and
        prefix), Ctrl, Alt, Esc/Enter and the keys of a running tool (extrude, round, hardness/smoothing)."""
        k = e.key()
        if k == Qt.Key_Space:
            if not e.isAutoRepeat():
                self._space = True
            return
        if k == Qt.Key_Control:
            return self._set_ctrl(True)
        if k == Qt.Key_Alt:
            if self._mode == "transform":
                self._set_free_move(True)
            if self._mode in ("selpending", "transform"):  # (the drag about to begin reads Alt itself)
                e.accept()
                return
            return super().keyPressEvent(e)
        mode = self.key_mode()
        found = keymap.matches(e, mode, space=self._space)
        if "hold.penetrate" in found:  # (also in the middle of a running tool)
            return key_actions.HANDLERS["hold.penetrate"](self, e)
        if self._mode == "value" and self._value_key(e):
            return
        if k == Qt.Key_Escape and self._mode in ("selpending", "transform", "band"):  # Esc cancels the drag, as with every tool
            if self._mode == "transform" and self._drag_start is not None:
                self.ws.selection_pivot = self._drag_start[2]
            self._band_end = None
            self._cancelled(True)
            self.ws.target_cache = (None, None)
            return self._changed()
        if self._mode == "extrude":  # running extrusion: axis keys, Esc cancels; nothing else in between
            if k in (Qt.Key_X, Qt.Key_Y, Qt.Key_Z, Qt.Key_N):
                self._extrude_set_axis({Qt.Key_X: "x", Qt.Key_Y: "y", Qt.Key_Z: "z", Qt.Key_N: "n"}[k])
            elif k == Qt.Key_Escape:
                self.finish_extrude(False)
            return
        if self._mode == "bevel":  # running rounding: F round/straight, Esc cancels; nothing else in between
            if k == Qt.Key_F:
                self.toggle_bevel_flat()
            elif k == Qt.Key_Escape:
                self._finish_bevel(False)
            return
        if self._space:  # Space held: camera, new plane, maximize …
            for aid in found:
                if aid in key_actions.SPACE:
                    key_actions.SPACE[aid](self, e)
                    break
            return
        if mode == "notes" and self.notes_tool.key(e):  # Esc, Enter while rotating
            return
        if mode == "shots" and self._mode is None and self._timing_key(e):  # Esc: gizmo, camera, note
            return
        for aid in found:
            handler = key_actions.HANDLERS.get(aid)
            if handler is not None and handler(self, e) is not False:
                return
        if k == Qt.Key_Escape and mode in ("draw", "edit"):
            if self._mode == "slide":
                return self.finish_slide(False)
            return self.edit_escape() if self.select_mode else None
        if found and e.isAutoRepeat():
            return  # held key (repeat) of a bound action: nothing
        return super().keyPressEvent(e)  # Ctrl+S/O/I etc. go to the main window

    def _set_penetrate(self, on):
        self._penetrate = on
        if self._mode == "draw" and self._straight and self._last_pos is not None:
            self._update_straight(self._last_pos)
            self.update()

    def _snap_step(self):
        """Fraction of the snap step: 0 without Ctrl, 1 with Ctrl, 0.1 with Ctrl+Shift (fine)."""
        if not self._ctrl or self._ctrl_used:
            return 0
        return 0.1 if self._shift or QApplication.keyboardModifiers() & Qt.ShiftModifier else 1

    def _set_free_move(self, on):
        """Alt mid-drag: only the selection moves – it comes loose from everything else that hangs at its points (and
        the other way round on release). The gizmo target writes every mouse move from the beginning of the drag
        (core/gizmo_target.py) and asks for this switch each time: the drag is simply written again, the other way."""
        if self._free_move == on:
            return
        self._free_move = on
        if self._mode != "transform" or not self.gizmo.dragging or self._last_pos is None:
            return
        if getattr(self.gizmo._drag["target"], "only_transform", True):
            return  # whole objects: nothing hangs on them that could come loose
        self.gizmo.update(self._last_pos, snap=self._snap_step())
        self.notify(tr("Alt: only the selection moves – welded lines stay in place") if on
                    else tr("Welded lines follow again"))
        self.update()

    def _set_ctrl(self, on):
        """Pressing/releasing Ctrl takes effect immediately, even without mouse movement (straight line or gizmo drag)."""
        if self._ctrl == on:
            return
        self._ctrl = on
        self._ctrl_used = self._ctrl_used and on
        if self._last_pos is None:
            return
        if self._mode == "draw" and self._straight:
            self._update_straight(self._last_pos)
        elif self._mode == "transform":
            self.gizmo.update(self._last_pos, snap=self._snap_step())
            self.emit_status()
        elif self._mode == "extrude":
            self._extrude_update(self._last_pos)
        elif self._mode == "bevel":
            self._bevel_update(self._last_pos)
        elif self._mode is None and self.select_mode:
            self._snap_dot = self._insert_preview(self._last_pos)
            return self.update_view()
        self.update()

    def _set_vsnap(self, on):
        """V held: when moving, the grabbed point of the selection snaps to points (takes effect immediately, also
        mid-drag)."""
        self._vsnap = on
        if self._mode == "transform" and self._last_pos is not None:
            self._drag_snap(self._last_pos)
            self.gizmo.update(self._last_pos, snap=self._snap_step())
            self.update()

    def set_pen_max_world(self, value):
        from .workspace import PEN_MAX_WORLD_LIMIT
        self.pen_max_world = max(0.01, min(PEN_MAX_WORLD_LIMIT, float(value)))
        if self.pen_world > self.pen_max_world:  # the pen shrinks along if the limit lies below it
            self.pen_world = self.pen_max_world
            self.emit_status()

    def _toggle_space(self):
        self.gizmo.space = {"world": "local", "local": "view"}.get(self.gizmo.space, "world")
        self.toggles_changed.emit()
        self._changed()

    def set_transform_tool(self, tool):
        """Toolbar in selection mode: move/rotate/scale (like T/R/E), None = no gizmo."""
        self.gizmo.tool = tool
        self._paste_restore = None
        if tool is not None and not self.select_mode:
            self.set_select_mode(True)
        self.toggles_changed.emit()
        self._changed()

    def set_local_space(self, on):
        if on or self.gizmo.space == "local":
            self.gizmo.space = "local" if on else "world"
        self.toggles_changed.emit()
        self._changed()

    def set_view_space(self, on):
        if on or self.gizmo.space == "view":
            self.gizmo.space = "view" if on else "world"
        self.toggles_changed.emit()
        self._changed()

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space = False
        elif e.key() == Qt.Key_Control:
            self._set_ctrl(False)
        elif e.key() == Qt.Key_Alt and self._free_move:
            self._set_free_move(False)
            e.accept()
        elif not e.isAutoRepeat() and (held := keymap.released(e)):
            for aid in held:  # hold keys of the keymap (P through everything, V snap, slide points)
                key_actions.RELEASE[aid](self)
        else:
            super().keyReleaseEvent(e)

    def focusOutEvent(self, e):
        # held keys end here (e.g. mouse moved into another viewport)
        self._space = False
        self._ctrl = False
        self._penetrate = False
        self._slide_key = False
        key_actions.RELEASE["hold.seethrough"](self)
        self._vsnap = False
        if self._mode is None:
            self._snap_dot = None
        self.update()
        super().focusOutEvent(e)

    def notify(self, text):
        """Short notice in the status line that stays for NOTICE_S seconds (otherwise the status display
        overwrites it immediately on the next click)."""
        self.ws.notice = (text, time.monotonic())
        self.status_changed.emit(text)
        QTimer.singleShot(int(NOTICE_S * 1000) + 50, self.emit_status)

    def emit_status(self):
        if self.ws.axis_mode:
            tool = TOOLS.get(self.gizmo.tool, "–")
            self.status_changed.emit(
                keymap.fmt(tr('AXIS MODE – gizmo moves only the pivot ({0})  |  {key:edit.translate}: move · '
                '{key:edit.rotate}: rotate axes · hold {key:hold.vsnap}: snap to line ends/midpoints '
                'and plane corners · Ctrl: steps · right-click → reset axis · {key:edit.axis_mode}: '
                'back')).format(tool))
            return
        notice = self.ws.notice
        if notice is not None and time.monotonic() - notice[1] < NOTICE_S:
            self.status_changed.emit(notice[0])  # short notice takes priority for a few seconds
            return
        if self.ws.review_tab:
            self.status_changed.emit(tr('REVIEW  |  left: Review Round (●) or Live Review (⚡) · while it records: a click '
                                        'marks, dragging draws a stroke, right click paints on a picture of the view, a '
                                        'click on a picture in the note board marks it · Ctrl+wheel: width of the marker '
                                        'pen · Alt or Space: navigate'))
            return
        if self.notes_mode:
            self.status_changed.emit(
                keymap.fmt(tr('NOTES ({0})  |  double-click: new note (on a line: attached to it) · drag: move '
                '(Shift: vertical only) · drag at the ring or with Ctrl: another leader line · '
                'double-click: heading · {key:notes.rotate}: rotate · right-click: size, alignment · '
                '⤢: note board large · {key:notes.delete}: delete · '
                'Esc/{key:mode.notes}: back')).format(len(read.notes(self.scene))))
            return
        if self._extrude is not None:
            self.status_changed.emit(self._extrude_status())
            return
        if self._bevel is not None:
            self.status_changed.emit(self._bevel_status())
            return
        if self.erase_mode:
            self.status_changed.emit(
                keymap.fmt(tr('ERASER – {0:.0f} px  |  drag: erase lines and paint (only at the depth of the nearest '
                'hit; hold {key:hold.penetrate}: through everything) · Ctrl: lines only · Ctrl+Shift: '
                'delete whole lines · Ctrl + wheel / Ctrl + RMB: size · {key:tool.pen}: pen · '
                '{key:mode.edit}: Edit')).format(self.eraser_px))
            return
        if self.select_mode:
            comp = self.ws.component
            en = i18n.LANG == "en"
            parts = [(len(self.point_selection), tr("Point"), "s" if en else "e"), (len(self.edge_selection) + len(self.seg_selection), tr("Edge"), "s" if en else "n"),
                     (len(self.selection), tr("Object"), "s" if en else "e")]
            what = ", ".join(f"{n} {name}{plural if n != 1 else ''}" for n, name, plural in parts if n) or tr("nothing")
            tool = TOOLS.get(self.gizmo.tool, keymap.fmt(tr('no gizmo – '
            '{key:edit.translate}/{key:edit.rotate}/{key:edit.scale}')))
            hint = {"point": keymap.fmt(tr('Click: point · drag a point: move it · Ctrl + click on a line: insert point (drag on: move it) · '
            '{key:surface.fill}: connect · {key:surface.loft}: smooth line · {key:surface.loft_straight}: straight line')),
                    "edge": keymap.fmt(tr('Click: edge · double-click: loop or lines of the surface · '
                    '{key:surface.fill}: fill · {key:surface.extrude}: extrude')),
                    "face": tr("Click: surface · double-click: surface with its lines")}[comp]
            self.status_changed.emit(
                keymap.fmt(tr('EDIT {0} ({key:comp.point}/{key:comp.edge}/{key:comp.face}) – {1} selected · gizmo: '
                '{2}  |  {3} · {key:select.linked}: connected · Shift: add · Ctrl: deselect · drag: '
                'rectangle · Esc: clear the selection · {key:mode.edit}: back to drawing')).format(
                    COMPONENT_NAMES[comp].upper(), what, tool, hint))
            return
        core = self.scene.core
        surface = self._draw_surface()
        if surface is None:
            plane = self._draw_plane()
            where = tr("Plane: {0} (offset {1:+.2f})").format(plane.name, plane.origin @ plane.normal)
        else:
            where = f"{tr('Surface') if read.kind(core, surface) == 'surface' else 'Mesh'}: {read.name(core, surface)}"
        if self._free_pen():
            where = keymap.fmt(tr('FREE ({key:draw.free}) – start the stroke on a line or a surface, draws in the '
            'camera-facing plane through that point'))
        elif self.multi_mode and len(self._multi_surfaces()) > 1:
            n = len(self._multi_surfaces())
            where = keymap.fmt(tr('MULTI – {0} surfaces – click a surface: add/remove · {key:draw.multi}: multi off')).format(n)
        elif self.multi_mode:
            where = "MULTI – " + where + keymap.fmt(tr(' – click more surfaces: add · {key:draw.multi}: multi off'))
        else:
            where += keymap.fmt(tr(' (click switches the surface · {key:draw.multi}: multi – on several surfaces at '
            'once)'))
        tool = TOOLS.get(self.gizmo.tool, tr("Selection"))
        space = {"world": tr("World"), "local": tr("Local")}.get(self.gizmo.space, tr("Camera"))
        stroke = read.name(core, self.scene.active_object) if self.scene.active_object is not None else "–"
        pen = f"{self.pen_world:.3g} m" if self.pen_world_mode else f"{self.pen_px:.0f} px"
        self.status_changed.emit(
            keymap.fmt(tr('{0}  |  Stroke: {1}  |  Pen: {2}  |  Selection: {3}  |  Tool: {4} [{5}]  |  '
            '{key:tool.pen} pen · {key:tool.eraser} eraser · {key:draw.colorize}: color surface · '
            '{key:mode.edit}: Edit · {key:mode.notes}: notes · Ctrl: snap · {key:hold.penetrate} '
            'straight through the mesh')).format(where, stroke, pen, len(self.selection), tool, space)
        )


for _name in SHARED:
    setattr(Viewport, _name, _shared(_name))


class _Withdrawal(QObject):
    """Watches the input of the application as long as a gesture is running in the viewport (Viewport._watch): a click
    or the focus goes to a widget outside the viewport (a panel, a dialog, another window) or a
    menu shortcut triggers a command -> the gesture ends committed (Viewport.gesture_end) BEFORE the event
    takes effect: another command never closes the open step of a gesture that would keep writing afterwards (the gap
    of the modal tools from G3_fixes, K1)."""
    OTHER = (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick, QEvent.TabletPress, QEvent.FocusIn)

    def __init__(self, vp):
        super().__init__(vp)
        self.vp, self.users = vp, False

    def eventFilter(self, obj, e):
        t = e.type()
        if t == QEvent.Shortcut or (t in self.OTHER and isinstance(obj, QWidget) and obj is not self.vp
                                    and not self.vp.isAncestorOf(obj)):
            self.vp.withdrawn()
        return False


def _caught(fn, pressed):
    """Input handling that takes back the begun gesture after an error. (Waiting foreign writers
    run as soon as the step is closed – the core triggers them: Scene._free_become.)"""
    def handle(self, e):
        self._in_input += 1
        try:
            return fn(self, e)
        except Exception as exc:
            # Review R, A8: an error in the middle of a gesture (updating a surface fails, a line
            # would collapse to a point ...) takes the gesture back – the core is as before, no open
            # step remains. The error itself goes on (log, error dialog), the status line names it.
            self._cancelled(pressed if pressed is not None else e.buttons() != Qt.NoButton)
            self.notify(tr("Action cancelled, nothing changed: {0}").format(f"{type(exc).__name__}: {exc}"))
            raise
        finally:
            self._in_input -= 1
    handle.__name__ = fn.__name__
    return handle


# Waiting foreign writers (MCP, note board timer – Scene.when_idle) run after the input that closed the step
# – whether viewport, panel or menu
model.TRIGGER = lambda fn: QTimer.singleShot(0, fn)


for _name, _pressed in (("mousePressEvent", True), ("mouseMoveEvent", None), ("mouseDoubleClickEvent", True),
                          ("mouseReleaseEvent", False), ("wheelEvent", False), ("keyPressEvent", False),
                          ("keyReleaseEvent", False)):
    setattr(Viewport, _name, _caught(getattr(Viewport, _name), _pressed))
