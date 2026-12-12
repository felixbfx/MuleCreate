"""Timing mode in the viewport (prototype; records in timing.py, read at the core with core/read.py, written with
core/shots.py; control panels in timing_ui.py). The current frame is handling of the session (Session.image).

- Flipbook drawings of all frames live in their own renderer buffer (_flip_draw_data, rebuilt only after update());
  a frame change only selects which ranges are drawn (_flip_frame) – nothing is re-uploaded.
- Looking through a timing camera: the viewport takes on its pose including focal length and jumps along when playing.
  Orbit/pan/zoom only move the view; only ⟲ (change pose) or ➜ (new pose from here) adopt it.
- Camera symbols (pyramids) and viewfinder as QPainter overlay – never in clean images (clean_image).
"""
from .common import *  # noqa: F401,F403
from .. import keymap
from ..i18n import tr
from ..core import model, painting, read, shots
from ..core import notes as core_notes
from ..core.gizmo_target import CoreTarget

timing = timing_mod


class FlipbookTarget(CoreTarget):
    """Gizmo in timing: the flipbook plane together with the line object of its drawings (all frames) - one fixed
    object. Pivot and axes are those of the plane; it is scaled in its own two axes. The drawings are shown in world
    points (their own buffer), so every move of the drag rebuilds the draw lists (only_transform is False)."""
    scale_axes = (0, 1)
    only_transform = False


def _seg_dist(p, a, b):
    """Distance of the image point p to the segment a-b (pixels)."""
    ab = b - a
    t = float(np.clip((p - a) @ ab / max(float(ab @ ab), 1e-12), 0.0, 1.0))
    return float(np.linalg.norm(a + ab * t - p))


SHOT_WIDTH = 420  # camera images on the board this wide (board units)
SHOT_GAP = 30  # distance between the images of a camera (side by side)
SHOT_ROW = 110  # space below an image row (for the settings underneath)


def _shot_scale(width_px):
    return round(min(1.0, SHOT_WIDTH / max(width_px, 1)), 4)


def _shot_entry(cam_id, pose, file, x, y, scale):
    return {"kind": "image", "x": round(x, 1), "y": round(y, 1), "scale": scale, "file": file,
            "view": timing.pose_view(pose), "shot": {"cam": cam_id, "pose": pose.id}}


def _entry_size(scene, e):
    """(Width, height) of a board entry in board units (rough, for choosing placement)."""
    if e.get("kind") == "image":
        data = read.board_image(scene, e.get("file", ""))
        img = QImage.fromData(data) if data else None
        w, h = (img.width(), img.height()) if img is not None and not img.isNull() else (160, 110)
        s = float(e.get("scale", 1.0))
        return w * s, h * s + (SHOT_ROW if e.get("shot") else 0)
    if e.get("kind") == "stroke":
        pts = e.get("pts") or [[0, 0]]
        return max(q[0] for q in pts) - min(q[0] for q in pts), max(q[1] for q in pts) - min(q[1] for q in pts)
    if e.get("kind") == "backdrop":
        return float(e.get("w", 0)), float(e.get("h", 0))
    text = e.get("text", "")
    return float(e.get("w", 340)), 30.0 * max(1, text.count("\n") + 1 + len(text) // 40)


def _entry_width(scene, e):
    return _entry_size(scene, e)[0]


def _content_bottom(scene, items):
    """Bottom edge of a board's content (+ gap) – the row of a new camera starts there."""
    bottoms = []
    for e in items:
        if e.get("kind") == "stroke":
            y = min(q[1] for q in (e.get("pts") or [[0, 0]]))
        else:
            y = float(e.get("y", 0))
        bottoms.append(y + _entry_size(scene, e)[1])
    return round(max(bottoms) + 40.0, 1) if bottoms else 0.0


GHOST_ALPHA = 80  # poses that do not apply right now: pale
GATE_DIM = QColor(0, 0, 0, 110)  # viewfinder: darkened outside the image format


class TimingViewMixin:
        # --- Mode ------------------------------------------------------------
    def set_timing_mode(self, on):
        """Fourth basic state timing: paint flipbook planes, set up timing cameras, timeline."""
        on, ws = bool(on), self.ws
        if on == ws.timing_mode:
            return
        if on:
            if self.notes_mode:
                self._leave_notes()
            ws.review_tab = False
            ws.select_mode = False
            ws.free_draw = False  # free mode draws real lines – in timing there is only painting
            ws.multi_mode = False
            sc = self.scene
            ws.timing_saved = (sc.active_plane, sc.active_surface, sc.active_object)
            ws.timing_mode = True
            for vp in ws.viewports:  # gizmo only with T/R/E (the tool from edit stays remembered there)
                vp._edit_tool, vp.gizmo.tool = vp.gizmo.tool, None
            if ws.draw_tool not in ("pen", "brush", "eraser"):
                ws.draw_tool = "brush"
            self._timing_pick_layer()
            self.notify(keymap.fmt(tr('Shots: {key:view.new_plane} creates a flipbook layer · double-click: shot '
            'note · {key:shots.prev_frame}/{key:shots.next_frame} frame · '
            '{key:shots.next_key}/{key:shots.prev_key} drawing · {key:shots.play} play')))
        else:
            self._leave_timing()
        self.toggles_changed.emit()
        self.ws.timing_changed.emit()
        self._changed()

        # --- Shot notes (like in the Notes tab, own list) ----------------
    def _shots(self):
        """The shots of the scene (timing.Timing, derived at the core - read only)."""
        return read.shots(self.scene)

    def note_list(self):
        """Notes that the viewport shows and edits [read.Note]: in shots the shot notes, otherwise the normal ones."""
        return self._shots().notes if self.ws.timing_mode else read.notes(self.scene)

    @property
    def notes_active(self):
        """Click and edit notes: in notes mode and in shots (there you keep painting next to them)."""
        return self.notes_mode or self.ws.timing_mode

    def _shot_note_hit(self, pos):
        """Shots: does this click go to a shot note (heading, buttons, anchor) instead of painting?"""
        tool = self.notes_tool
        return (tool.editor is not None or (tool.drag is not None and tool.drag["kind"] == "rotate")
                or tool.hit(pos) is not None)

    def _shot_anchor_target(self, pos):
        """Target of a hint line in shots (notes.anchor): a stroke of the currently shown drawing of a flipbook plane
        (ends do not snap – the drawing changes, after all), otherwise a point on a flipbook plane, otherwise None."""
        from .. import notes
        core = self.scene.core
        planes = {e.id: e for e in read.flipbook_planes(core) if not e.hidden}
        shown = self._flip_state()[3]
        items = {s.id: read.points(o, s) for o in read.line_objects(core) if o.settings.get("flipbook") in planes
                 for s in read.parts(o) if read.image(s) is not None and shown.get(read.plane(s)) == read.image(s)}
        found = self._near_segments(pos, list(items.items()), PICK_PX) if items else []
        if found:
            _d, sid, i, t = min(found, key=lambda f: f[0])
            pts = items[sid]
            point = self._segment_point(pos, pts[i], pts[i + 1], t)
            return core_notes.anchor(point, sid, notes.curve_param(pts, point)[1])
        origin, d = self.ray(pos)
        best = None
        for e in planes.values():
            denom = float(d @ e.normal)
            if abs(denom) < 1e-9:
                continue
            dist = float((e.origin - origin) @ e.normal) / denom
            hit = origin + d * dist
            if dist > 0 and e.contains(hit) and (best is None or dist < best[0]):
                best = (dist, hit)
        return core_notes.anchor(best[1]) if best is not None else None


    def _leave_timing(self):
        ws, sc = self.ws, self.scene
        for vp in ws.viewports:
            vp.leave_camera()
            vp.gizmo.tool = getattr(vp, "_edit_tool", vp.gizmo.tool)
        ws.timing_mode = False
        ws.playing = False
        plane, surface, object = getattr(ws, "timing_saved", None) or (None, None, None)
        if self._is_flip(sc.active_plane):  # the previous drawing surface again (never a flipbook plane)
            sc.active_plane = None if self._is_flip(plane) else plane  # (None: the first fixed plane)
            sc.active_surface = surface
        if self._is_flip(sc.active_object):
            sc.active_object = None if self._is_flip(object) else object

    def _timing_pick_layer(self):
        """On entering: if no flipbook plane is active, the first one."""
        sc = self.scene
        if not self._is_flip(sc.active_plane) or sc.active_surface is not None:
            planes = read.flipbook_planes(sc.core)
            if planes:
                self.activate_flipbook(planes[0].id)

    def activate_flipbook(self, ident):
        """Paint on this flipbook plane, into the line object of its drawings (the first stroke creates it)."""
        sc = self.scene
        sc.active_plane, sc.active_surface = ident, None
        fb = painting.flipbook_object(sc.core, ident)
        sc.active_object = fb.id if fb is not None else None
        self.ws.timing_changed.emit()
        self.update_view(all_views=True)

    def _timing_gizmo_target(self):
        """Gizmo target in timing: with T/R/E (tool on) the active flipbook plane together with all drawings – not when
        looking through a camera. The same target as long as plane and line object are the same (a drag keeps it)."""
        sc, ident = self.scene, self._timing_flip_target()
        o = sc.core.objects.get(ident) if ident is not None else None
        if self.gizmo.tool is None or self._look is not None or o is None or not o.visible:
            return None
        fb = painting.flipbook_object(sc.core, ident)
        key = (id(sc), ident, fb.id if fb is not None else None)
        cached = getattr(self, "_flip_gizmo", None)
        if cached is None or cached[0] != key:
            def location():
                e = read.drawing_plane(sc.core.objects.get(ident))
                return (np.array(e.origin), np.column_stack([e.axis_u, e.axis_v, e.normal]), True) if e is not None else None
            cached = self._flip_gizmo = (key, FlipbookTarget(sc, [i for i in key[1:] if i is not None], override=location))
        return cached[1]

    def set_timing_tool(self, tool):
        """T/R/E in timing: gizmo on the active flipbook plane (same key again: off)."""
        if self._timing_flip_target() is None:
            return self.notify(keymap.fmt(tr('First pick a flipbook layer (name in the timeline) or create one '
            '({key:view.new_plane})')))
        self.gizmo.tool = None if self.gizmo.tool == tool else tool
        self.toggles_changed.emit()
        self.update_view(all_views=True)

    def _is_flip(self, ident):
        """A flipbook plane or the line object with its drawings?"""
        o = self.scene.core.objects.get(ident)
        return o is not None and (o.kind == "plane" and bool(o.settings.get("flipbook"))
                                  or o.kind == "lines" and o.settings.get("flipbook") is not None)

    def _flip_locked(self, ident):
        """Flipbook plane or its stroke object outside timing: locked (select, delete, rename, gizmo)."""
        return self._is_flip(ident) and not self.ws.timing_mode

    def _timing_allows(self, ident):
        """Flipbook planes (and their stroke object) only in timing – in timing only they."""
        if ident is None:
            return True
        flip = self._is_flip(ident)
        return flip if self.ws.timing_mode else not flip

    def _timing_can_draw(self):
        """Left click in timing: drawing only on a flipbook plane (otherwise a hint)."""
        if self.ws.draw_tool == "eraser":
            return True
        sc = self.scene
        ident = sc.canvas
        if not self._is_flip(ident) or not sc.core.objects[ident].visible:
            self.notify(keymap.fmt(tr('Shots: you only paint on flipbook layers – {key:view.new_plane} creates one, '
            'the timeline picks it')))
            return False
        fb = painting.flipbook_object(sc.core, ident)  # (if it is missing, the first painting stroke creates it)
        if fb is not None:
            sc.active_object = fb.id
        return True

        # --- Continue painting -------------------------------------------------
    def _timing_flip_target(self):
        """id of the flipbook plane painted on in the shots - or None (not in timing, no flipbook plane active)."""
        if not self.ws.timing_mode or self._draw_surface() is not None:
            return None
        plane = self._draw_plane()
        return plane.id if plane.flipbook else None

    def _timing_needs_copy(self, ident):
        """Painting/erasing at a frame without its own drawing: first copy the applicable one here."""
        return self.scene.image not in read.drawing_images(self.scene.core).get(ident, [])

    def _timing_copy_key(self, ident):
        """New drawing at the current frame as a copy of the applicable one (before the first: empty) – written into
        the core (core/painting.drawing_copied), in the undo step of the caller.
        -> {id of the old painting stroke: that of its copy}"""
        sc, t = self.scene, self.scene.image
        held = timing.held_key(read.drawing_images(sc.core).get(ident, []), t)
        return painting.drawing_copied(sc.core, ident, held, t) if held is not None else {}

    def _flip_state(self):
        """(Session, frame, {plane: frames of the drawings}, {plane: applicable drawing}) – determined once per frame
        and state of the core."""
        ws, sc = self.ws, self.scene
        t, keys = sc.image, read.drawing_images(sc.core)
        c = ws.flip_cache
        if c is None or c[0] is not sc or c[1] != t or c[2] is not keys:
            c = ws.flip_cache = (sc, t, keys, {pid: timing.held_key(fr, t) for pid, fr in keys.items()})
        return c

    def _flip_draw_data(self):
        """(Entries, {(plane, frame): (first entry, count)}, fingerprint) of all flipbook drawings – sorted by
        plane and frame, so that a frame only draws contiguous ranges of the buffer. Points and widths in the world."""
        core = self.scene.core
        planes = {e.id for e in read.flipbook_planes(core)}
        if not planes or not self.ws.layers_visible["paint"]:
            return None
        hidden = self._hidden_ids()
        planes -= hidden
        items = [(o, s) for o in read.line_objects(core) if o.paint and o.id not in hidden for s in read.parts(o)
                 if read.image(s) is not None and read.plane(s) in planes and not read.part_hidden(s)]
        if not items:
            return None
        # depth of the painting by paint order over all flipbook strokes: per plane only one drawing applies
        rank = lambda os: (read.order(os[1]), os[1].id)
        order = {s.id: (k + 1) / (len(items) + 1) for k, (_o, s) in enumerate(sorted(items, key=rank))}
        items.sort(key=lambda os: (read.plane(os[1]), int(read.image(os[1])), *rank(os)))
        entries, groups, key = [], {}, []
        for o, s in items:
            plane, frame = read.plane(s), int(read.image(s))
            brush = read.style(s) == "brush" and read.color(s) is not None
            color = (*theme.display_rgb(read.color(s)), 1.0) if brush else tuple(QColor(STROKE_COLOR).getRgbF())
            points = read.points(o, s)
            widths = model.derived(s, "flip.breite", (s.width, o.transform), lambda: read.widths(o, s))
            normals = self._paint_normals(o, s)
            g = groups.setdefault((plane, frame), [len(entries), 0])
            g[1] += 1
            entries.append((points, widths, color, 2.0 if brush else 1.0, [plane], (normals, order[s.id])))
            key.append((s.id, id(points), id(widths), id(normals), color, frame, order[s.id]))
        return entries, {g: tuple(v) for g, v in groups.items()}, tuple(key)

    def _flip_frame(self):
        """For this image: (entries, fingerprint, groups, [(group, opacity)]) – the applicable drawing per
        plane, in timing plus the previous and next one pale (onion skin; not when playing, never in the clean image)."""
        data = getattr(self, "_flip_data", None)
        if not data:
            return None
        entries, groups, key = data
        _, t, keys, shown = self._flip_state()
        onion = (self.ws.timing_mode and self._shots().onion and not self.ws.playing
                 and not getattr(self, "_clean_frame", False))
        jobs = []
        for pid, frames in keys.items():
            if onion:  # previous drawing clearly (what has changed?), next only hinted
                for k, fade in zip(timing.neighbor_keys(frames, t), (timing.ONION_FADE, timing.ONION_NEXT_FADE)):
                    if k is not None and (pid, k) in groups:
                        jobs.append(((pid, k), fade))
            k = shown.get(pid)
            if k is not None and (pid, k) in groups:
                jobs.append(((pid, k), 1.0))
        return entries, key, groups, jobs

        # --- Frames -----------------------------------------------------------
    def set_frame(self, frame):
        """Current frame (all viewports). Only the selection in the flipbook buffer and the timing cameras change –
        no rebuild of the draw lists. False: aborted (keep unsaved camera view)."""
        sc = self.scene
        frame = self._shots().clamp(frame)
        if frame == sc.image:
            return True
        for vp in self.ws.viewports:
            if vp._look is not None and vp.look_modified() and not vp._confirm_discard():
                return False
        sc.image = frame
        for vp in self.ws.viewports:
            if vp._look is not None:
                vp._apply_look()
            vp._frame_painted = False
            vp._whole_image = True
            QOpenGLWidget.update(vp)
        self.ws.frame_changed.emit(frame)
        return True

    def step_frame(self, delta):
        return self.set_frame(self.scene.image + int(delta))

    def jump_key(self, direction):
        """↑/↓: to the next/previous drawing of the active flipbook plane (without an active one: of all planes)."""
        sc, t = self.scene, self.scene.image
        keys = self._flip_state()[2]
        plane = sc.active_plane if self._is_flip(sc.active_plane) else None
        frames = sorted(set(keys.get(plane, [])) if plane is not None else {f for fr in keys.values() for f in fr})
        target = (next((f for f in frames if f > t), None) if direction > 0
                  else next((f for f in reversed(frames) if f < t), None))
        if target is not None:
            self.set_frame(target)

        # --- Looking through a timing camera --------------------------------
    def _look_cam(self):
        return self._shots().camera_by_id(self._look) if getattr(self, "_look", None) is not None else None

    def look_through(self, cam_id):
        """Double click on a camera: the viewport takes on its pose at the current frame including focal length."""
        cam = self._shots().camera_by_id(cam_id)
        if cam is None:
            return
        if self._look is not None and self._look != cam_id and self.look_modified() and not self._confirm_discard():
            return
        if self._flight is not None:
            self._stop_flight()
        self._look = cam.id
        self.ws.timing_cam = cam.id
        self._apply_look()
        self.toggles_changed.emit()
        self.ws.timing_changed.emit()
        self.update_view()

    def _apply_look(self):
        cam = self._look_cam()
        if cam is None:
            self._look, self._cam_tan = None, None
            return
        pose = timing.pose_at(cam, self.scene.image)
        self.cam.ortho = False
        self._flight_ortho = None
        self.cam.set_state(*pose.state())
        self._cam_tan = timing.mm_to_tan(pose.mm)

    def look_modified(self):
        """View moved in the camera but not yet adopted?"""
        cam = self._look_cam()
        if cam is None:
            return False
        return not timing.pose_at(cam, self.scene.image).matches(self.cam.state())

    def _confirm_discard(self):
        """Discard unsaved camera view? (without asking when playing)"""
        if self.ws.playing:
            return True
        from PySide6.QtWidgets import QMessageBox
        cam = self._look_cam()
        answer = QMessageBox.question(
            self, tr("View changed"),
            tr("The view in {0} was moved but not taken over. Discard?").format(cam.name if cam else ""),
            QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel)
        return answer == QMessageBox.Discard

    def leave_camera(self):
        """Esc: out of the camera – the viewport keeps the position, the focal length becomes the fixed one again."""
        if getattr(self, "_look", None) is None:
            return
        self._look, self._cam_tan = None, None
        self.toggles_changed.emit()
        self.ws.timing_changed.emit()
        self.update_view()

    def discard_view(self):
        """Discard: back to the pose."""
        if self._look is not None:
            self._apply_look()
            self.update_view()

    def _shot_boards(self, cam):
        """The open boards of the note of this camera - they adopt their state before the cameras are written."""
        from ..note_board import open_boards
        note = self._shots().note_of(cam)
        boards = open_boards(self, note.id) if note is not None else []
        for b in boards:
            b.commit()
        return boards

    def _shot_written(self):
        """A camera action is written (cameras and the board with their images): one undo step."""
        core = self.scene.core
        shots.matched(core)
        core.step()
        self._timing_changed()

    def commit_pose(self, new, cam=None, pose=None):
        """⟲ (new=False): the pose (at a camera image; otherwise the applicable one) gets the view through which you
        look – no animation. ➜ (new=True): new pose from the current frame (move), with its own image on the board.
        Only from inside, i.e. when looking through this camera (in any viewport)."""
        from ..note_board import shot_edit, shot_image
        cam = cam or self._look_cam()
        view = next((v for v in self.ws.viewports if cam is not None and v._look == cam.id), None)
        if view is None:
            return self.notify(tr("Look through the camera first (double-click its picture), then set the position"))
        sc, core = self.scene, self.scene.core
        frame, state = sc.image, view.cam.state()
        note = self._shots().note_of(cam)

        def edit(items):
            if new:
                d = shots.pose_created(core, cam.id, frame, state)
            else:
                d = shots.pose_set(core, cam.id, (pose or timing.pose_at(cam, frame)).id, state=state)
            p = timing.pose_from(d)
            name, w, h = shot_image(self, cam, p)
            refs = [k for k, e in enumerate(items) if timing.shot_ref(e) == (cam.id, p.id)]
            if refs:  # image of this pose anew
                for k in refs:
                    items[k] = {**items[k], "file": name, "view": timing.pose_view(p)}
            else:  # new pose: image to the right of the camera's last image
                own = [e for e in items if (timing.shot_ref(e) or (None,))[0] == cam.id]
                last = max(own, key=lambda e: float(e.get("x", 0))) if own else None
                scale = _shot_scale(w)
                x = float(last["x"]) + _entry_width(sc, last) + SHOT_GAP if last else 0.0
                y = float(last["y"]) if last else _content_bottom(sc, items)
                items.append(_shot_entry(cam.id, p, name, x, y, scale))
            return p

        p = shot_edit(self, note.id, edit, checkpoint=False)
        view._apply_look()
        self.notify(tr("{0}: new position from {1}").format(cam.name, timing.frame_label(p.frame)) if new
                    else tr("{0}: position from {1} changed").format(cam.name, timing.frame_label(p.frame)))
        self._shot_written()

    def begin_focal(self, cam):
        """Focal length slider touched: open boards adopt their state; the drag then writes into one undo step, which
        end_focal closes."""
        self._shot_boards(cam)

    def set_cam_focal(self, cam, mm, keep_framing=True, pose=None):
        """Focal length slider: changes the pose (otherwise the one applicable at this frame), live in the viewport when
        looking through this camera at this pose. keep_framing: the target point stays, the distance is recalculated so
        that the subject there stays the same size (only the perspective changes); otherwise a pure zoom. Written into
        the open undo step; the image on the board is renewed by end_focal, which closes the step. -> focal length"""
        t = self.scene.image
        pose = pose or timing.pose_at(cam, t)
        mm = timing.clamp_mm(mm)
        dist = timing.focal_dist(pose.dist, pose.mm, mm) if keep_framing else pose.dist
        shots.pose_set(self.scene.core, cam.id, pose.id, mm=mm, distance=dist)
        for vp in self.ws.viewports:
            if vp._look == cam.id and timing.pose_at(cam, t).id == pose.id:
                if keep_framing:
                    vp.cam.dist = timing.focal_dist(vp.cam.dist, pose.mm, mm)
                vp._cam_tan = timing.mm_to_tan(mm)
                vp.update_view()
        self._timing_changed(full=False)
        return mm

    def end_focal(self, cam, pose):
        """Slider released: the image of this pose on the board shows the new focal length (belongs to the same step)."""
        self._refresh_pose_image(cam.id, pose.id)

    def _refresh_pose_image(self, cam_id, pose_id):
        """A fresh image of this pose on the board of its camera's note - and the open undo step is closed."""
        from ..note_board import shot_edit, shot_image
        tm = self._shots()
        cam = tm.camera_by_id(cam_id)
        pose = timing.pose_by_id(cam, pose_id) if cam is not None else None
        note = tm.note_of(cam)
        if note is not None and pose is not None:
            def edit(items):
                name, _w, _h = shot_image(self, cam, pose)
                for k, e in enumerate(items):
                    if timing.shot_ref(e) == (cam.id, pose.id):
                        items[k] = {**e, "file": name, "view": timing.pose_view(pose)}
            shot_edit(self, note.id, edit, checkpoint=False)
        self._shot_written()

    def set_cam_props(self, cam, **props):
        """Name, color or symbol size of a camera (one undo step)."""
        boards = self._shot_boards(cam)
        core = self.scene.core
        shots.camera_set(core, cam.id, **props)
        core.step()
        for b in boards:
            b.refresh_shot_rows()
        self._timing_changed()

    def move_pose(self, cam, pose, frame):
        """Change the frame of a pose (right click on "from F…" or drag in the timeline). If a
        pose of this camera already lies there: not moved. The image then shows the drawings of the new frame."""
        frame = self._shots().clamp(frame)
        if any(p.frame == frame and p.id != pose.id for p in cam.poses):
            return self.notify(tr("{0} already has a position at {1} – not moved").format(
                cam.name, timing.frame_label(frame)))
        self._shot_boards(cam)
        shots.pose_set(self.scene.core, cam.id, pose.id, image=frame)
        for v in self.ws.viewports:
            if v._look == cam.id:
                v._apply_look()
        self._refresh_pose_image(cam.id, pose.id)

        # --- Create cameras, images -----------------------------------------
    def new_timing_camera(self, note):
        """Camera button on the board of a shot note (or on the note in the viewport): always a new camera in this
        note, from what you currently see (free: with the viewport focal length; in a camera: as a variant of it),
        its first pose as an image on the board (below the previous content). -> the camera (timing.TimingCam)"""
        from ..note_board import shot_edit, shot_image
        if note is None:
            return None
        sc, core = self.scene, self.scene.core
        tm, t = self._shots(), sc.image
        inside = self._look_cam()
        mm = timing.pose_at(inside, t).mm if inside is not None else timing.tan_to_mm(math.tan(self.fov / 2))
        if self.cam.ortho:
            self.cam.ortho = False
        state = self.cam.state()

        def edit(items):
            cam = timing.cam_from(shots.camera_created(
                core, timing.unique_cam_name(tm), t, state, mm, note.id,
                color=inside.color if inside is not None else None, size=inside.size if inside is not None else 1.0))
            name, w, _h = shot_image(self, cam, cam.poses[0])
            left = min((float(e.get("x", 0)) for e in items), default=0.0)
            items.append(_shot_entry(cam.id, cam.poses[0], name, left, _content_bottom(sc, items), _shot_scale(w)))
            return cam

        cam = shot_edit(self, note.id, edit, checkpoint=False)
        self.ws.timing_cam = cam.id
        self.ws.active_note = note.id
        self.notify(tr("{0} created in “{1}” – picture on the board, its settings below it").format(cam.name, note.title or "Global"))
        self._shot_written()
        return cam

    def camera_jpeg(self, cam, frame=None, pose=None):
        """JPEG bytes through the camera at frame (image format GATE, without controls); pose: this pose instead of the
        one applicable at frame."""
        from ..note_board import snapshot
        sc = self.scene
        frame = sc.image if frame is None else frame
        pose = pose or timing.pose_at(cam, frame)
        saved = (self.cam.state(), self.cam.ortho, self._cam_tan, sc.image)
        try:
            sc.image = frame
            self.cam.set_state(*pose.state())
            self.cam.ortho = False
            self._cam_tan, self._cam_exact = timing.mm_to_tan(pose.mm), True
            return snapshot(self, aspect=timing.GATE)[0]
        finally:
            self._cam_exact = False
            state, self.cam.ortho, self._cam_tan, sc.image = saved
            self.cam.set_state(*state)
            self.update_view()

    def _timing_changed(self, full=True):
        """Timing data changed: update panel/timeline, redraw viewports."""
        self.ws.timing_changed.emit()
        if full:
            self._changed()
        else:
            self.update_view(all_views=True)

        # --- Keys -----------------------------------------------------------
    def _timing_key(self, e):
        """Fixed keys in Shots (Esc; Enter/Esc while a shot note rotates). True: handled. The changeable keys
        (tools, frames, play, onion) come from the keymap: vp/key_actions.py."""
        k = e.key()
        tool = self.notes_tool
        if tool.drag is not None and tool.drag["kind"] == "rotate":
            return tool.key(e)
        if k == Qt.Key_Escape:
            if self.gizmo.tool is not None:  # first remove the gizmo, then out of the camera, then deselect the note
                self.gizmo.tool = None
                self.toggles_changed.emit()
                self.update_view(all_views=True)
            elif self._look is not None:
                self.leave_camera()
            else:
                self.notes_tool.key(e)
            return True
        return False

    def toggle_onion(self):
        """Onion skin on/off (a step of its own)."""
        on, core = not self._shots().onion, self.scene.core
        shots.set_values(core, onion=on)
        core.step()
        self.notify(tr("Onion skin on") if on else tr("Onion skin off"))
        self.ws.timing_changed.emit()
        self.update_view(all_views=True)

        # --- Clicking cameras in the viewport -----------------------------------
    def _cam_under(self, pos, tol=7.0):
        """(Camera, pose) of the camera symbol under the cursor (edges of the pyramid, also pale poses) or
        None – the nearest wins."""
        tm = self._shots()
        p = np.array([pos.x(), pos.y()], float)
        best, best_d = None, tol
        view_eye = self.cam.eye
        for _, cam in tm.cameras():
            if cam.id == self._look:
                continue
            for pose in cam.poses:
                size = timing.base_size(pose) * tm.cam_size * cam.size
                eye, corners = timing.frustum(pose, size)
                if float(np.linalg.norm(eye - view_eye)) < size * 1.5:
                    continue
                pts = np.array([eye] + corners)
                screen, ok = self.project(pts)
                segs = [(0, 1), (0, 2), (0, 3), (0, 4), (1, 2), (2, 3), (3, 4), (4, 1)]
                for a, b in segs:
                    if not (ok[a] and ok[b]):
                        continue
                    d = _seg_dist(p, screen[a], screen[b])
                    if d < best_d:
                        best, best_d = (cam, pose), d
        return best

    def _pick_cam(self, cam, pose):
        """Click on the camera symbol: select camera (and its note); a pale pose jumps to its frame."""
        self.ws.timing_cam = cam.id
        note = self._shots().note_of(cam)
        if note is not None:
            self.ws.active_note = note.id  # the Shots panel shows its note
        if pose is not timing.pose_at(cam, self.scene.image):
            self.set_frame(pose.frame)
        self.ws.timing_changed.emit()
        self.update_view(all_views=True)

        # --- Overlay: camera symbols and viewfinder --------------------------------
    def _draw_timing(self, p):
        tm, t = self._shots(), self.scene.image
        for note, cam in tm.cameras():
            if cam.id == self._look:
                continue  # the one you look through does not show itself
            self._draw_cam_symbol(p, cam, t, tm)
        if self._look is not None:
            self._draw_viewfinder(p)

    def _draw_cam_symbol(self, p, cam, t, tm):
        col = QColor.fromRgbF(*cam.rgb)
        chosen = self.ws.timing_cam == cam.id
        current = timing.pose_at(cam, t)
        eyes = []
        view_eye = self.cam.eye
        for pose in cam.poses:
            size = timing.base_size(pose) * tm.cam_size * cam.size
            eye, corners = timing.frustum(pose, size)
            eyes.append(eye)
            if float(np.linalg.norm(eye - view_eye)) < size * 1.5:  # you stand exactly there (e.g. just left it)
                continue
            c = QColor(col)
            if pose is not current:
                c.setAlpha(GHOST_ALPHA)
            p.setPen(QPen(c, (2.4 if chosen else 1.5) if pose is current else 1.0))
            for corner in corners:
                self.draw_polyline(p, np.array([eye, corner]))
            self.draw_polyline(p, np.array(corners + corners[:1]))
            up = np.asarray(pose.rot, float)[:, 1]
            top = (corners[2] + corners[3]) / 2  # small triangle at the top: where up is
            self.draw_polyline(p, np.array([corners[3], top + up * size * 0.25, corners[2]]))
        if len(eyes) > 1:  # intended move: dashed (Mule does not move the camera along there)
            c = QColor(col)
            c.setAlpha(150)
            p.setPen(QPen(c, 1.2, Qt.DashLine))
            self.draw_polyline(p, np.array(eyes))
        labels = [(timing.pose_at(cam, t) is pose, pose, eye) for pose, eye in zip(cam.poses, eyes)]
        for is_cur, pose, eye in labels:
            screen, ok = self.project(np.asarray(eye, float)[None])
            if not ok[0]:
                continue
            text = cam.name + ("" if not timing.is_move(cam) else f" · {timing.frame_label(pose.frame)}")
            if not is_cur and not timing.is_move(cam):
                continue
            self._label_at(p, screen[0], text, col if is_cur else QColor(col.red(), col.green(), col.blue(), 120))

    def _label_at(self, p, at, text, color):
        font = QFont(self.font())
        font.setPointSize(8)
        w = QFontMetricsF(font).horizontalAdvance(text) + 8

        def draw(q):
            q.setFont(font)
            q.setPen(color)
            q.drawText(QRectF(0, 0, w, 16), Qt.AlignLeft | Qt.AlignVCenter, text)
        self._raster(p, at[0] + 6, at[1] - 18, w, 16, draw)

    def _draw_viewfinder(self, p):
        """Viewfinder: darkened outside the image format, frame in camera color, tag with name, focal length, frame."""
        cam = self._look_cam()
        if cam is None:
            return
        t = self.scene.image
        pose = timing.pose_at(cam, t)
        _, (x, y, gw, gh) = timing.gate_fit(self._cam_tan, self.width(), self.height())
        w, h = self.width(), self.height()
        p.setPen(Qt.NoPen)
        p.setBrush(GATE_DIM)
        for r in (QRectF(0, 0, w, y), QRectF(0, y + gh, w, h - y - gh), QRectF(0, y, x, gh), QRectF(x + gw, y, w - x - gw, gh)):
            if r.width() > 0.5 and r.height() > 0.5:
                p.drawRect(r)
        col = QColor.fromRgbF(*cam.rgb)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(col, 3))
        p.drawRect(QRectF(x + 1.5, y + 1.5, gw - 3, gh - 3))
        text = f"{cam.name} · {pose.mm:.0f} mm · {timing.frame_label(t)}"
        if timing.is_move(cam):
            text += "  " + tr("(position from {0})").format(timing.frame_label(pose.frame))
        modified = self.look_modified()
        hint = tr("View changed: ⟲ change position · ➜ new position from here · Esc leaves the camera") if modified else ""
        font = QFont(self.font())
        font.setPointSize(9)
        font.setBold(True)
        fm = QFontMetricsF(font)
        bw = max(fm.horizontalAdvance(text), fm.horizontalAdvance(hint) if hint else 0) + 16
        bh = 22 + (18 if hint else 0)

        def draw(q):
            q.setPen(Qt.NoPen)
            q.setBrush(QColor(col.red(), col.green(), col.blue(), 230))
            q.drawRoundedRect(QRectF(0, 0, bw, bh), 4, 4)
            q.setFont(font)
            q.setPen(QColor(255, 255, 255))
            q.drawText(QRectF(8, 0, bw - 8, 22), Qt.AlignLeft | Qt.AlignVCenter, text)
            if hint:
                f2 = QFont(font)
                f2.setBold(False)
                f2.setPointSize(8)
                q.setFont(f2)
                q.drawText(QRectF(8, 20, bw - 8, 18), Qt.AlignLeft | Qt.AlignVCenter, hint)
        self._raster(p, x + 8, y + 8, bw, bh, draw)
