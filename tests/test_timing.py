"""Shots (prototype, internally “Timing”): flipbook planes with drawings per frame, shot notes like notes (Shots panel),
cameras as images on their boards, saving/undo, frame changes without rebuilding the draw lists. Everything is read at
the core (core/read/) and written through it (core/shots.py, core/notes.py)."""
import os

import numpy as np
from PySide6.QtCore import Qt

from tests.harness import H, OUT
from sketch_machine import timing
from sketch_machine.core import file, read, painting, notes, shots



def _flip_scene(h: H):
    """New scene in Timing with a flipbook plane in front of the camera -> id of the plane."""
    h.new_scene()
    h.camera((0, 0, 0), 12.0, (0, 0, 1))
    h.v.set_timing_mode(True)
    h.v.set_draw_tool("brush")
    h.v.new_plane()
    plane = h.sc.active_plane
    assert _plane(h, plane).flipbook, "Space+N in Timing creates a flipbook plane"
    h.pump(0.05)
    return plane


def _plane(h: H, id):
    """The plane as it is read now (read.plane)."""
    return read.drawing_plane(h.sc.core.objects.get(id))


def _tm(h: H):
    return read.shots(h.sc)


def _cam(h: H, cid):
    """The camera as it is read now (timing.TimingCam) - or None."""
    return _tm(h).camera_by_id(cid)


def _keys(h: H, plane):
    return read.drawing_images(h.sc.core)[plane]


def _at(h: H, plane, frame):
    """The painting strokes of the drawing of the plane at frame."""
    return [s for _oid, s in painting.drawings(h.sc.core, plane).get(frame, [])]


def _flip(h: H):
    """All strokes of flipbook drawings (tests.core_build.Ref)."""
    return [c for c in h.curves() if read.image(c.line) is not None]


def _shown(h: H, c):
    return h.v._layer_visible(c.line)


def _on_plane(h: H, plane, pts2d):
    e = _plane(h, plane)
    return np.array([e.origin + x * e.axis_u + y * e.axis_v for x, y in pts2d])


def _draw(h: H, plane, frame, pts2d):
    h.v.set_frame(frame)
    before = {c.id for c in h.curves()}
    h.stroke_world(_on_plane(h, plane, pts2d))
    new = [c for c in h.curves() if c.id not in before]
    assert new, f"no stroke was created at {frame}"
    return new


def _leave(h: H):
    if h.v.ws.timing_mode:
        h.v.set_select_mode(False)


def _shot_note(h: H, plane=None, title="Shot 1", text=""):
    """Shot note on the flipbook plane (leader line to the plane), clicked -> its id."""
    origin = np.array(_plane(h, plane).origin) if plane is not None else np.zeros(3)
    board = {"items": [{"kind": "text", "x": 0.0, "y": 0.0, "w": 340.0, "text": text}]} if text else {}
    core = h.sc.core
    nid = notes.created(core, title, origin + np.array([0, 2.0, 0]),
                           anchors=[notes.anchor(origin)] if plane is not None else [], shot=True, board=board)
    core.step()
    h.v.ws.active_note = nid
    h.v._changed()
    return nid


def _shot_images(h: H, cid):
    """Board entries (of all shot notes) that are images of this camera."""
    return [e for n in _tm(h).all_notes() for e in n.board.get("items", [])
            if (timing.shot_ref(e) or (None,))[0] == cid]


def _add_pose(h: H, cid, frame, state, mm=None):
    """Pose with its image on the board (like ➜, without looking through the camera) -> the pose (timing.Pose)."""
    from sketch_machine.note_board import shot_edit, shot_image
    from sketch_machine.vp.timing_view import _shot_entry
    core, cam = h.sc.core, _cam(h, cid)

    def edit(items):
        d = shots.pose_created(core, cid, frame, state)
        if mm is not None:
            d = shots.pose_set(core, cid, d["id"], mm=mm)
        p = timing.pose_from(d)
        name, _w, _h = shot_image(h.v, cam, p)
        items.append(_shot_entry(cid, p, name, 500.0 * (len(cam.poses) + 1), 0.0, 0.3))
        return p
    p = shot_edit(h.v, _tm(h).note_of(cam).id, edit)
    h.v._timing_changed()
    return p


def test_drawings_hold_until_the_next(h: H):
    """Painting at a frame creates a drawing there; it holds until the next drawing of the same plane."""
    plane = _flip_scene(h)
    try:
        a = _draw(h, plane, 1010, [(-2, 0), (0, 1), (2, 0)])
        b = _draw(h, plane, 1015, [(-2, -1), (0, -2), (2, -1)])
        assert all(read.image(c.line) == 1010 and read.is_paint(c.line) for c in a)
        assert all(read.image(c.line) == 1015 for c in b)
        assert _keys(h, plane) == [1010, 1015]
        for frame, want_a, want_b in ((1001, False, False), (1010, True, False), (1013, True, False), (1015, False, True),
                                      (1090, False, True)):
            h.v.set_frame(frame)
            assert _shown(h, a[0]) == want_a and _shown(h, b[0]) == want_b, f"at {frame}"
        # visible in the image: at 1001 the plane is empty, at 1012 it is not
        shots.set_values(h.sc.core, onion=False)
        h.sc.core.step()
        h.v.set_frame(1001)
        empty = h.grab()
        h.v.set_frame(1012)
        drawn = h.grab()
        assert h.diff(empty, drawn) > 50, "the drawing of 1010 applies at 1012"
        h.v.set_frame(1003)
        assert h.diff(empty, h.grab()) == 0, "before the first drawing the plane is empty"
    finally:
        _leave(h)


def test_frame_change_does_not_rebuild_draw_lists(h: H):
    """Performance: a frame change only selects ranges in the flipbook buffer – no recomputation of the stroke list,
    no new upload."""
    plane = _flip_scene(h)
    try:
        for k, frame in enumerate(range(1002, 1030, 3)):
            _draw(h, plane, frame, [(-2 + k * 0.2, 0), (0, 1 + k * 0.1), (2, 0)])
        from PySide6.QtOpenGLWidgets import QOpenGLWidget
        paint = lambda: QOpenGLWidget.grabFramebuffer(h.v)  # a frame like paintGL, without forcing a rebuild
        h.v.set_frame(1001)
        h.grab()  # build everything once
        paint()
        r = h.v.renderer
        calls = []
        orig = h.v._scene_stroke_list
        h.v._scene_stroke_list = lambda: calls.append(1) or orig()
        rev, key = r._stroke_rev, r._flip_key
        try:
            for frame in range(1001, 1040):
                h.v.set_frame(frame)
                paint()
                assert r._flip_jobs, f"at {frame} the applicable drawing is drawn"

        finally:
            del h.v._scene_stroke_list
        assert not calls, f"stroke list rebuilt {len(calls)}×"
        assert r._stroke_rev == rev, f"strokes uploaded again ({rev} -> {r._stroke_rev})"
        assert r._flip_key is key, "flipbook buffer prepared again"
    finally:
        _leave(h)


def test_flipbook_locked_outside_timing(h: H):
    """Outside Timing: flipbook plane cannot be activated, its drawings cannot be erased; in Timing painting happens only on
    flipbook planes."""
    plane = _flip_scene(h)
    a = _draw(h, plane, 1005, [(-2, 0), (2, 0)])
    _leave(h)
    assert not _plane(h, h.sc.active_plane).flipbook, "on leaving, the previous drawing surface becomes active again"
    h.v._activate(plane)
    assert h.sc.active_plane != plane
    h.v.set_draw_tool("eraser")
    pts = h.scr(_on_plane(h, plane, [(0, 0)])[0])
    h.v.set_frame(1005)
    from PySide6.QtCore import QPointF
    h.stroke([QPointF(pts.x() - 5, pts.y() - 20), QPointF(pts.x() + 5, pts.y() + 20)])
    assert {c.id for c in a} <= {c.id for c in h.curves()}, "eraser outside Timing left the flipbook alone"
    h.v.set_draw_tool("pen")
    # in Timing on a normal plane: no stroke
    h.v.set_timing_mode(True)
    try:
        h.sc.active_plane = next(e.id for e in read.planes(h.sc.core) if e.preset)
        n = len(h.curves())
        h.stroke_world(np.array([[-1, 0, 0], [1, 0.5, 0]]))
        assert len(h.curves()) == n, "in Timing one does not paint on normal planes"
    finally:
        _leave(h)


def test_undo_of_a_new_drawing(h: H):
    plane = _flip_scene(h)
    try:
        _draw(h, plane, 1020, [(-1, 0), (1, 0)])
        assert _keys(h, plane) == [1020]
        h.v.undo()
        assert _keys(h, plane) == []
        assert h.sc.image == 1020, "undo does not change the frame"
    finally:
        _leave(h)


def test_continue_painting_erase_blank_drawing_move(h: H):
    """Painting/erasing at a frame without a drawing first copies the applicable one there (the earlier one stays); blank
    drawing, move, delete – each one undo step."""
    plane = _flip_scene(h)
    tl = h.w.timeline
    core = h.sc.core
    try:
        a = _draw(h, plane, 1010, [(-2, 0), (2, 0)])
        b = _draw(h, plane, 1013, [(-2, 1.5), (2, 1.5)])
        assert _keys(h, plane) == [1010, 1013]
        at13 = _at(h, plane, 1013)
        assert len(at13) == len(b) == len(a) + 1, "the pose of 1010 is still there at 1013 (continue painting)"
        assert np.allclose(at13[0].points, a[0].line.points) and at13[0].id != a[0].id
        assert [s.id for s in _at(h, plane, 1010)] == [c.id for c in a], "1010 stays as it was"
        # erase at 1016 (1013 applies there): copy to 1016, erased in it
        h.v.set_frame(1016)
        h.v.set_draw_tool("eraser")
        from PySide6.QtCore import QPointF
        mid = h.scrf(_on_plane(h, plane, [(0, 0)])[0])
        h.stroke([QPointF(mid.x() - 3, mid.y() - 25), QPointF(mid.x() + 3, mid.y() + 25)])
        h.v.set_draw_tool("brush")
        assert _keys(h, plane) == [1010, 1013, 1016]
        assert len(_at(h, plane, 1013)) == len(at13), "1013 stays intact when erasing at 1016"
        assert len(_at(h, plane, 1016)) == len(at13) + 1, "at 1016 the lower line is cut in two"
        h.v.set_frame(1020)
        tl._blank()
        assert _keys(h, plane) == [1010, 1013, 1016, 1020]
        h.v.set_frame(1022)
        assert not any(_shown(h, c) for c in _flip(h)), "after the blank drawing: nothing"
        # drag the drawing of 1013 to 1014 in the timeline
        strip = tl.strip
        strip._drag = ("key", plane, 1013, 1014)
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        strip.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, QPointF(0, 0), QPointF(0, 0), Qt.LeftButton,
                                            Qt.NoButton, Qt.NoModifier))
        assert _keys(h, plane) == [1010, 1014, 1016, 1020] and h.sc.image == 1014
        assert all(s.data["frame"] == 1014 for s in _at(h, plane, 1014)) and len(_at(h, plane, 1014)) == len(at13)
        h.v.undo()
        assert _keys(h, plane) == [1010, 1013, 1016, 1020], "moving a drawing is one undo step"
        h.v.redo()
        h.v.set_frame(1012)
        tl._delete_key()  # at 1012, 1010 applies
        assert _keys(h, plane) == [1014, 1016, 1020]
        h.v.set_frame(1021)
        tl._delete_key()  # the blank drawing
        assert _keys(h, plane) == [1014, 1016] and not _plane(h, plane).blank_keys
        h.v.undo()
        h.v.undo()
        assert _keys(h, plane) == [1010, 1014, 1016, 1020], "deleting a drawing is one undo step"
        assert not core._open, "no open undo step is left behind"
    finally:
        _leave(h)


def test_range_and_settings_are_undo_steps(h: H):
    """Range, frame rate, camera size and onion skin are content of the scene: written into the core, one undo step
    each; the current frame stays inside the range (it is handling, not content)."""
    _flip_scene(h)
    tl = h.w.timeline
    try:
        h.v.set_frame(1090)
        tl.start_spin.setValue(1010)
        tl.end_spin.setValue(1050)
        tl.fps_spin.setValue(12)
        tl._range_edited()
        tm = _tm(h)
        assert (tm.start, tm.end, tm.fps) == (1010, 1050, 12) and h.sc.image == 1050
        h.v.undo()
        tm = _tm(h)
        assert (tm.start, tm.end, tm.fps) == (timing.START, timing.END, timing.FPS) and h.sc.image == 1090
        tl.refresh()
        assert tl.end_spin.value() == timing.END, "the timeline shows the state after undo"
        tl.cam_size.setValue(250)
        assert abs(_tm(h).cam_size - 2.5) < 1e-9
        h.key(Qt.Key_O)
        assert not _tm(h).onion
        tl.refresh()
        assert not tl.onion_box.isChecked()
        h.v.undo()
        assert _tm(h).onion and abs(_tm(h).cam_size - 2.5) < 1e-9
        h.v.undo()
        assert abs(_tm(h).cam_size - 1.0) < 1e-9
    finally:
        _leave(h)


def test_clicking_camera_in_viewport(h: H):
    """Clicking the camera symbol selects camera and note, double-click looks through it, a faded pose jumps to its frame."""
    plane = _flip_scene(h)
    try:
        note = _shot_note(h, plane)
        h.camera((0, 0, 0), 10.0, (0.6, 0.3, 0.75))
        cid = h.v.new_timing_camera(read.note(h.sc, note)).id
        p0 = _cam(h, cid).poses[0]
        _add_pose(h, cid, 1030, (p0.target, p0.dist * 1.5, p0.rot))
        h.v.ws.timing_cam = h.v.ws.active_note = None
        h.camera((0, 0, 0), 40.0, (0.2, 0.5, 0.85))
        h.v.set_frame(1001)
        cam = _cam(h, cid)
        eye, corners = timing.frustum(cam.poses[0], timing.base_size(cam.poses[0]))
        at = h.scrf((corners[0] + corners[1]) / 2)
        h.click(at)
        assert h.v.ws.timing_cam == cid and h.v.ws.active_note == note, "click selects camera and its note"
        eye2, corners2 = timing.frustum(cam.poses[1], timing.base_size(cam.poses[1]))
        h.click(h.scrf((corners2[1] + corners2[2]) / 2))
        assert h.sc.image == 1030, "click on the faded pose jumps to its frame"
        h.dclick(h.scrf((corners2[1] + corners2[2]) / 2))
        assert h.v._look == cid
        assert not _flip(h), "clicks on cameras paint nothing"
        h.v.leave_camera()
    finally:
        _leave(h)


def test_camera_poses_only_from_inside(h: H):
    """Camera from the view; ⟲ changes the applicable pose (no move), ➜ creates a new one from the frame on; when
    looking through, the viewport jumps along; new poses inherit the focal length. Every action is one undo step."""
    _flip_scene(h)
    core = h.sc.core
    try:
        h.v.set_frame(1001)
        n0 = len(core._undo)
        cid = h.v.new_timing_camera(_tm(h).global_note).id
        assert len(core._undo) == n0 + 1 and not core._open, "new camera: one undo step"
        cam = lambda: _cam(h, cid)
        assert len(cam().poses) == 1 and len(_shot_images(h, cid)) == 1, "new camera: one pose, its image on the board"
        assert cam().color is None, "new cameras have the default color"
        h.v.commit_pose(False, cam=cam())  # not inside: nothing happens
        assert len(cam().poses) == 1 and len(core._undo) == n0 + 1
        h.v.look_through(cid)
        assert h.v._look == cid and h.v._cam_tan is not None
        h.v.begin_focal(cam())
        h.v.set_cam_focal(cam(), 60.0)
        h.v.set_cam_focal(cam(), 80.0)
        h.v.end_focal(cam(), cam().poses[0])
        assert abs(cam().poses[0].mm - 80.0) < 1e-6 and len(core._undo) == n0 + 2, "a slider drag is one undo step"
        h.v.set_frame(1010)
        h.v.cam.orbit(40, 0)
        assert h.v.look_modified()
        h.v.commit_pose(False)
        assert len(cam().poses) == 1, "⟲ makes no move"
        assert not h.v.look_modified()
        first = cam().poses[0].state()
        h.v._confirm_discard = lambda: True
        h.v.set_frame(1020)
        h.v.cam.orbit(-60, 0)
        h.v.commit_pose(True)
        assert [p.frame for p in cam().poses] == [1001, 1020] and abs(cam().poses[1].mm - 80.0) < 1e-6
        assert len(_shot_images(h, cid)) == 2, "➜: new pose with its own image"
        assert {timing.shot_ref(e)[1] for e in _shot_images(h, cid)} == {p.id for p in cam().poses}
        h.v.undo()
        assert [p.frame for p in cam().poses] == [1001] and len(_shot_images(h, cid)) == 1, "➜ is one undo step"
        h.v.redo()
        assert [p.frame for p in cam().poses] == [1001, 1020]
        h.v.set_frame(1005)
        assert np.allclose(h.v.cam.rot, first[2]), "jumps to the first pose at 1005"
        h.v.set_frame(1040)
        assert np.allclose(h.v.cam.rot, cam().poses[1].rot)
        # focal length: keep the framing -> subject size at the target point stays
        p = cam().poses[1]
        before = p.dist * timing.mm_to_tan(p.mm)
        h.v.begin_focal(cam())
        h.v.set_cam_focal(cam(), 35.0)
        h.v.end_focal(cam(), cam().poses[1])
        p = cam().poses[1]
        assert abs(p.dist * timing.mm_to_tan(p.mm) - before) < 1e-5 and abs(p.mm - 35.0) < 1e-9
        # name, color, frame of a pose
        h.v.set_cam_props(cam(), name="Totale", color=(0.78, 0.3, 0.25))
        assert cam().name == "Totale" and np.allclose(cam().color, (0.78, 0.3, 0.25))
        h.v.move_pose(cam(), cam().poses[1], 1001)
        assert [q.frame for q in cam().poses] == [1001, 1020], "a pose does not move onto another one"
        h.v.move_pose(cam(), cam().poses[1], 1033)
        assert [q.frame for q in cam().poses] == [1001, 1033]
        h.v.undo()
        assert [q.frame for q in cam().poses] == [1001, 1020], "moving a pose is one undo step"
        h.v.undo()
        assert cam().name != "Totale"
        h.v.leave_camera()
        assert h.v._look is None and h.v._cam_tan is None
        # delete the image of a pose from the board: the pose is gone
        from sketch_machine.note_board import shot_edit
        gid = _tm(h).global_note.id
        shot_edit(h.v, gid, lambda items: items.pop(next(
            k for k, e in enumerate(items) if timing.shot_ref(e) == (cid, cam().poses[1].id))))
        assert [q.frame for q in cam().poses] == [1001], "image deleted -> pose deleted"
        shot_edit(h.v, gid, lambda items: items.clear())
        assert cam() is None, "last image deleted -> camera deleted"
        assert shots.matched(core) and not shots.snapshot(core)["cams"], "the core holds no camera without an image"
        core.step()
    finally:
        del h.v._confirm_discard
        _leave(h)


def test_camera_image_in_image_format(h: H):
    plane = _flip_scene(h)
    try:
        _draw(h, plane, 1003, [(-2, 0), (2, 1)])
        cid = h.v.new_timing_camera(_tm(h).global_note).id
        from PySide6.QtGui import QImage
        img = QImage.fromData(read.board_image(h.sc, _shot_images(h, cid)[0]["file"]))
        assert abs(img.width() / img.height() - timing.GATE) < 0.02, "camera images in 16:9 format"
        img.save(os.path.join(OUT, "timing_kamerabild.png"))
    finally:
        _leave(h)


def test_save_and_load(h: H):
    plane = _flip_scene(h)
    try:
        _draw(h, plane, 1004, [(-2, 0), (2, 0)])
        note = _shot_note(h, plane, text="Explosion")
        h.v.set_frame(1002)
        cid = h.v.new_timing_camera(read.note(h.sc, note)).id
        _add_pose(h, cid, 1030, h.v.cam.state())
        shots.empty_drawing(h.sc.core, plane, 1040)
        h.sc.core.step()
        h.v.set_frame(1007)
        path = os.path.join(OUT, "timing_test.mule")
        h.save(path)
        from sketch_machine import timing_export
        sc, _data = file.open_scene(path)
        p2 = read.flipbook_planes(sc.core)[0]
        assert p2.blank_keys == (1040,)
        assert read.drawing_images(sc.core)[p2.id] == [1004, 1040]
        assert not read.notes(sc), "shot notes are not normal notes"
        tm = read.shots(sc)
        n2 = tm.notes[0]
        assert n2.title == "Shot 1" and [e.id for e in read.note_planes(sc.core, n2)] == [p2.id]
        assert timing_export.note_text(n2) == "Explosion"
        c2 = tm.cams_of(n2)[0]
        assert [p.frame for p in c2.poses] == [1002, 1030]
        entries = [e for e in n2.board["items"] if (timing.shot_ref(e) or (None,))[0] == c2.id]
        assert len(entries) == 2 and all(read.board_image(sc, e["file"]) for e in entries), "camera images in the file"
        assert painting.flipbook_object(sc.core, p2.id) is not None
        assert sc.image == 1007, "the current frame is saved with the file"
    finally:
        _leave(h)


def test_old_scene_without_timing_stays_the_same(h: H):
    h.new_scene()
    scene = next(d for d in file.tree(file.save_copy(h.sc), OUT)["objects"] if d["kind"] == "scene")
    assert "timing" not in scene["settings"], "scenes without timing save no timing"


def test_panel_and_playback(h: H):
    """Shots panel shows the board of the clicked shot note (empty without one, Global on a button), under each camera image
    its settings; playback runs frame by frame (none is skipped) and stops."""
    from sketch_machine.note_board import ImageItem
    plane = _flip_scene(h)
    panel = h.w.shots_panel
    try:
        _draw(h, plane, 1002, [(-1, 0), (1, 0)])
        h.v.set_frame(1001)
        h.v.ws.active_note = None
        h.w._sync_shots_panel()
        assert panel.note_id is None, "nothing clicked: panel empty"
        note = _shot_note(h, plane)
        h.w._sync_shots_panel()
        assert panel.note_id == note
        panel.add_snapshot()  # camera button on the board: new camera
        cam = _tm(h).cams_of(read.note(h.sc, note))[0]
        rows = [i.row for i in panel.gscene.items() if isinstance(i, ImageItem) and i.shot]
        assert len(rows) == 1 and not rows[0].buttons["add"].isEnabled(), "⟲/➜ only from inside"
        assert rows[0].name.text() == cam.name
        rows[0]._action("look")
        h.pump(0.05)
        assert h.v._look == cam.id
        panel.refresh_shot_rows()
        rows = [i.row for i in panel.gscene.items() if isinstance(i, ImageItem) and i.shot]
        assert rows[0].buttons["add"].isEnabled()
        h.v.leave_camera()
        h.w._set_shot_scope("global")
        assert panel.note_id == _tm(h).global_note.id
        h.w._set_shot_scope("local")
        assert h.w.note_panel.note_id != note, "shot notes not in the Note panel"
        seen = []
        h.v.ws.frame_changed.connect(seen.append)
        h.w.timeline.set_playing(True)
        for _ in range(40):
            h.v.repaint()
            h.v._frame_painted = True  # the test window is off-screen: the frame counts as painted
            h.pump(0.03)
        h.w.timeline.set_playing(False)
        h.v.ws.frame_changed.disconnect(seen.append)
        tm = _tm(h)
        assert len(seen) >= 5, f"only {len(seen)} frames played"
        assert all(b - a == 1 or (a == tm.end and b == tm.start) for a, b in zip(seen, seen[1:])), "no frame skipped"
        assert not h.v.ws.playing
    finally:
        _leave(h)


def _two_pose_camera(h: H, plane):
    """Shot note with camera: pose at 1001 (24 mm) and 1020 (50 mm, other direction) -> (note id, camera id)."""
    note = _shot_note(h, plane, text="Explosion grows")
    h.camera((0, 0, 0), 12.0, (0.3, 0.2, 0.9))
    h.v.set_frame(1001)
    cid = h.v.new_timing_camera(read.note(h.sc, note)).id
    h.camera((0, 0, 0), 15.0, (-0.6, 0.3, 0.7))
    _add_pose(h, cid, 1020, h.v.cam.state(), mm=50.0)
    return note, cid


def test_usd_cameras_stepped_and_linear(h: H):
    """Timing cameras in scene.usd: stepped holds each pose until the next, linear lies in between; view direction
    and focal length are right."""
    from pxr import Usd, UsdGeom
    from sketch_machine import usd_export
    plane = _flip_scene(h)
    try:
        _draw(h, plane, 1005, [(-1, 0), (1, 0)])
        note, cid = _two_pose_camera(h, plane)
        p0, p1 = _cam(h, cid).poses
        eye = lambda p: p.target + p.dist * p.rot[:, 2]
        for interp in ("step", "linear"):
            shots.set_values(h.sc.core, interp=interp)
            h.sc.core.step()
            path = os.path.join(OUT, f"timing_{interp}.usda")
            usd_export.write(h.sc, path)
            stage = Usd.Stage.Open(path)
            assert stage.GetStartTimeCode() == _tm(h).start and stage.GetTimeCodesPerSecond() == 24
            prim = next(p for p in stage.Traverse() if p.GetTypeName() == "Camera")
            assert str(prim.GetPath()).startswith("/sketch/shots/")
            xf = UsdGeom.Xformable(prim)
            focal = UsdGeom.Camera(prim).GetFocalLengthAttr()

            def at(t):
                m = np.array(xf.ComputeLocalToWorldTransform(t))
                return m[3, :3], m[:3, :3]  # row vectors: row 3 = position, rows 0..2 = right, up, back
            pos, rows = at(1001)
            assert np.allclose(pos, eye(p0), atol=1e-4) and np.allclose(rows[2], p0.rot[:, 2], atol=1e-4), "pose 1"
            assert abs(focal.Get(1001) - p0.mm) < 1e-3
            pos, rows = at(1020)
            assert np.allclose(pos, eye(p1), atol=1e-4) and np.allclose(rows[2], p1.rot[:, 2], atol=1e-4), "pose 2"
            assert abs(focal.Get(1030) - 50.0) < 1e-3
            mid = at(1010)[0]
            if interp == "step":
                assert np.allclose(mid, eye(p0), atol=1e-4) and np.allclose(at(1019)[0], eye(p0), atol=1e-4), "stepped holds"
                assert abs(focal.Get(1019) - p0.mm) < 1e-3
            else:
                assert not np.allclose(mid, eye(p0), atol=1e-3) and not np.allclose(mid, eye(p1), atol=1e-3), "linear in between"
    finally:
        _leave(h)


def test_brief_with_timing(h: H):
    """Sketch Brief: Timing section (shots, cameras with poses, flipbook drawings), brief.json → timing,
    fresh images per camera at poses and drawing changes."""
    import json
    import shutil
    from sketch_machine import brief
    plane = _flip_scene(h)
    try:
        _draw(h, plane, 1005, [(-1, 0), (1, 0)])
        _draw(h, plane, 1012, [(-1, 1), (1, 1)])
        h.v.set_frame(1030)
        h.w.timeline._blank()
        notes.set_values(h.sc.core, _tm(h).global_note.id, board={"items": [
            {"kind": "text", "x": 0.0, "y": 0.0, "w": 340.0, "text": "A small explosion at the engine"}]})
        h.sc.core.step()
        note, cid = _two_pose_camera(h, plane)
        folder = os.path.join(OUT, "timing_brief")
        shutil.rmtree(folder, ignore_errors=True)
        brief.export(h.sc, h.v, folder, "timing")
        md = open(os.path.join(folder, "brief.md"), encoding="utf-8").read()
        assert "## Shots – what happens when" in md and "A small explosion at the engine" in md
        assert "S1 – Shot 1" in md and "camera move" in md and "Explosion grows" in md
        assert f"layers: {_plane(h, plane).name}" in md
        data = json.load(open(os.path.join(folder, "brief.json"), encoding="utf-8"))["shots"]
        assert data["notes"][0]["board"] and os.path.isfile(os.path.join(folder, data["notes"][0]["board"])), \
            "board of the shot note as an image"
        assert data["camera_interpolation"] == "step"
        lay = data["layers"][0]
        assert lay["drawings"] == [1005, 1012] and lay["empty"] == [1030]
        c = data["notes"][0]["cameras"][0]
        assert [p["frame"] for p in c["poses"]] == [1001, 1020] and c["poses"][0]["holds_until"] == 1019
        frames = [i["frame"] for i in c["images"]]
        assert {1001, 1005, 1012, 1020, 1030} <= set(frames), frames
        assert all(os.path.isfile(os.path.join(folder, i["file"])) for i in c["images"])
        assert "Flipbook" not in json.dumps(json.load(open(os.path.join(folder, "brief.json"), encoding="utf-8"))["lines"]), \
            "flipbook strokes are not in the lines"
    finally:
        _leave(h)


def test_brief_without_timing_content_without_section(h: H):
    """Without action no timing in the brief: empty notes, unpainted flipbook planes do not count; in the section
    only notes with content and planes with drawings appear; without cameras no cameras in the USD."""
    import json
    import shutil
    from sketch_machine import brief, timing_export
    plane = _flip_scene(h)
    try:
        _shot_note(h, plane, title="Empty")
        assert not timing_export.has_timing(h.sc), "empty note and empty plane: no timing"
        folder = os.path.join(OUT, "timing_brief_leer")
        shutil.rmtree(folder, ignore_errors=True)
        brief.export(h.sc, h.v, folder, "leer")
        assert "## Shots" not in open(os.path.join(folder, "brief.md"), encoding="utf-8").read()
        assert "shots" not in json.load(open(os.path.join(folder, "brief.json"), encoding="utf-8"))
        assert not os.path.isdir(os.path.join(folder, "shots"))
        assert "/shots" not in open(os.path.join(folder, "scene.usd"), "rb").read().decode("latin-1")
        h.v.new_plane()  # second, unpainted plane
        h.v.activate_flipbook(plane)
        _draw(h, plane, 1004, [(-1, 0), (1, 0)])
        assert timing_export.has_timing(h.sc)
        data = timing_export.brief_data(h.sc)
        assert data["notes"] == [] and [l["name"] for l in data["layers"]] == [_plane(h, plane).name]
        assert timing_export.usd_lines(h.sc, 1) == [] and timing_export.usd_header(h.sc) == []
    finally:
        _leave(h)


def test_flipbook_plane_move_only_with_gizmo(h: H):
    """Flipbook planes are fixed objects: mouse wheel/[ ] do not move them; T/R/E in Timing shows the gizmo, dragging moves
    the plane with the drawings of all frames (one undo step); Esc removes the gizmo."""
    from PySide6.QtCore import QPointF
    plane = _flip_scene(h)
    core = h.sc.core
    try:
        _draw(h, plane, 1003, [(-1, 0), (1, 0)])
        _draw(h, plane, 1008, [(-1, 1), (1, 1)])
        flip = _flip(h)
        origin = np.array(_plane(h, plane).origin)
        h.v.scene.active_plane = plane
        h.v._shift_plane(1.0)
        assert np.allclose(_plane(h, plane).origin, origin), "mouse wheel/[ ] do not move flipbook planes"
        assert h.v.gizmo_target is None, "without T/R/E no gizmo"
        h.key(Qt.Key_T)
        target = h.v.gizmo_target
        assert target is not None and target.ids == [plane, painting.flipbook_object(core, plane).id], \
            "plane with the line object of all drawings"
        assert np.allclose(target.pivot(), origin) and tuple(target.scale_axes) == (0, 1)
        # real dragging on the gizmo: find a handle next to the pivot
        c = h.scrf(origin)
        grab = next((QPointF(c.x() + dx, c.y() + dy) for r in range(12, 160, 3) for dx, dy in ((r, 0), (0, -r), (-r, 0), (0, r))
                     if h.v.gizmo.hit(QPointF(c.x() + dx, c.y() + dy), target)), None)
        assert grab is not None, "gizmo handle found"
        before = [np.array(cv.points) for cv in flip]
        n_undo = len(core._undo)
        h.stroke([grab, QPointF(grab.x() + 60, grab.y() + 40)])
        moved = _plane(h, plane).origin - origin
        assert np.linalg.norm(moved) > 1e-3, "plane moved"
        for cv, old in zip(flip, before):
            assert np.allclose(cv.points - old, moved, atol=1e-6), "drawings of all frames move along"
        assert {c.id for c in _flip(h)} == {c.id for c in flip}, "no stroke was created"
        assert len(core._undo) == n_undo + 1 and not core._open, "the drag is one undo step"
        h.v.set_frame(1003)
        img = h.grab()
        h.v.undo()
        assert np.allclose(_plane(h, plane).origin, origin) and np.allclose(flip[0].points, before[0])
        assert h.diff(img, h.grab()) > 20, "the image follows the plane and its drawings"
        h.v.redo()
        # rotate and scale via the target (same paths as the gizmo)
        from sketch_machine.camera import rot_axis
        t2 = h.v.gizmo_target
        t2.rotate(rot_axis(np.array([0, 1.0, 0]), 0.5), t2.pivot())
        t2.end_rigid()
        size = _plane(h, plane).size_u
        t2.scale(np.array([2.0, 2.0, 1.0]), t2.local_axes(), t2.pivot())
        t2.end_rigid()
        h.v._changed()
        e = _plane(h, plane)
        assert abs(e.size_u - 2 * size) < 1e-9, "scaling scales the plane"
        assert all(np.abs((cv.points - e.origin) @ e.normal).max() < 1e-6 for cv in flip), "drawings stay in the plane"
        h.key(Qt.Key_Escape)
        assert h.v.gizmo.tool is None and h.v.gizmo_target is None
    finally:
        _leave(h)


def test_shot_notes_like_notes(h: H):
    """Shots: double-click creates a shot note (on a drawing: pinned to it) – own list, not with the
    normal notes; a simple stroke keeps painting; deleting the note takes its cameras along; in the Notes tab
    shot notes are not visible."""
    plane = _flip_scene(h)
    try:
        a = _draw(h, plane, 1003, [(-2, 0), (2, 0)])
        normal = len(read.notes(h.sc))
        h.dclick(h.scrf(a[0].points[len(a[0].points) // 2]))
        h.v.notes_tool.finish_edit()
        assert len(_tm(h).notes) == 1 and len(read.notes(h.sc)) == normal, "shot note in its own list"
        note = _tm(h).notes[0]
        assert note.anchors and note.anchors[0].curve_id == a[0].id, "pinned to the drawing"
        assert [e.id for e in read.note_planes(h.sc.core, note)] == [plane]
        assert h.v.ws.active_note == note.id
        n = len(h.curves())
        _draw(h, plane, 1003, [(-2, -2), (2, -2.5)])
        assert len(h.curves()) == n + 1, "painting continues next to the note"
        cam = h.v.new_timing_camera(read.note(h.sc, note.id))
        assert _tm(h).note_of(_cam(h, cam.id)).id == note.id
        h.v.notes_tool.delete(note.id)
        assert not _tm(h).notes and not _tm(h).cams, "note deleted -> its cameras too"
        h.v.undo()
        assert len(_tm(h).notes) == 1 and len(_tm(h).cams) == 1, "undo brings back note and camera"
        _leave(h)
        h.v.set_notes_mode(True)
        assert [n.id for n in h.v.note_list()] == [n.id for n in read.notes(h.sc)]
        assert h.v.notes_tool.hit(h.scrf(_tm(h).notes[0].pos)) is None, "no shot notes in the Notes tab"
        h.v.set_notes_mode(False)
    finally:
        _leave(h)


def test_flipbook_locked_everywhere_outside(h: H):
    """Outside Timing: outliner shows flipbook only greyed out (not selectable), delete/rename/reparent and
    edit gizmo have no effect; in Timing deleting the plane takes its drawings along. In a timing camera no
    axis view."""
    plane = _flip_scene(h)
    core = h.sc.core
    _draw(h, plane, 1002, [(-1, 0), (1, 0)])
    stroke = painting.flipbook_object(core, plane).id
    cam = h.v.new_timing_camera(_tm(h).global_note)
    h.v.look_through(cam.id)
    h.v.axis_view(np.array([0, 1.0, 0]))
    h.pump(0.4)
    assert not h.v.cam.ortho and h.v._look == cam.id, "no axis view in the camera"
    h.v.leave_camera()
    _leave(h)
    h.v.set_selection([plane, stroke])
    assert h.v.selection == [], "outliner does not select flipbook outside Timing"
    h.w.outliner.rebuild()
    from PySide6.QtWidgets import QTreeWidgetItemIterator
    from sketch_machine import outliner as ol
    rows = {}
    it = QTreeWidgetItemIterator(h.w.outliner)
    while it.value():
        rows[it.value().data(0, ol.ID_ROLE)] = it.value().flags()
        it += 1
    assert not rows[plane] & Qt.ItemIsSelectable and not rows[stroke] & Qt.ItemIsSelectable
    name = _plane(h, plane).name
    h.v.delete_objects([plane, stroke])
    h.v.rename(plane, "Other")
    assert plane in core.objects and stroke in core.objects and _plane(h, plane).name == name
    h.v.set_select_mode(True)
    h.v.selection = [plane]  # e.g. brought back via undo
    h.v.gizmo.tool = "translate"
    assert h.v.gizmo_target is None, "edit gizmo does not move a flipbook plane"
    h.v.selection = []
    h.v.set_select_mode(False)
    h.v.set_timing_mode(True)
    try:
        h.w.outliner.rebuild()
        h.v.delete_objects([plane])
        assert plane not in core.objects and painting.flipbook_object(core, plane) is None, \
            "deleting the flipbook plane takes its drawings along"
        assert not _flip(h)
    finally:
        _leave(h)


def test_fully_erased_stays_blank_drawing(h: H):
    """Everything erased (here with Ctrl+Shift: whole strokes) – the frame stays a blank drawing, the previous one
    does not come back; afterwards the new pose is painted there."""
    from PySide6.QtCore import QPointF
    plane = _flip_scene(h)
    try:
        _draw(h, plane, 1010, [(-2, 0), (2, 0)])
        h.v.set_frame(1014)
        h.v.set_draw_tool("eraser")
        mid = h.scrf(_on_plane(h, plane, [(0, 0)])[0])
        h.stroke([QPointF(mid.x() - 3, mid.y() - 15), QPointF(mid.x() + 3, mid.y() + 15)],
                 mods=Qt.ControlModifier | Qt.ShiftModifier)
        h.v.set_draw_tool("brush")
        assert _keys(h, plane) == [1010, 1014] and 1014 in _plane(h, plane).blank_keys
        assert not _at(h, plane, 1014), "at 1014 the drawing is blank"
        assert len(_at(h, plane, 1010)) == 1, "1010 stays"
        assert not any(_shown(h, c) for c in _flip(h)), "nothing comes back"
        new = _draw(h, plane, 1014, [(-1, 2), (1, 2)])
        assert all(read.image(c.line) == 1014 for c in new) and len(_at(h, plane, 1014)) == 1, \
            "new pose at 1014, without a copy of the old one"
    finally:
        _leave(h)


def test_save_takes_what_is_typed_in_the_shots_panel(h: H):
    """Text typed in the Shots panel, not yet adopted: Ctrl+S saves it with the file, and a writer from outside (MCP,
    review backup: commit_open_boards) adopts it first – all boards go through one list, note_board._open_boards; the
    Shots panel was missing there."""
    from PySide6.QtCore import QPointF
    from PySide6.QtTest import QTest
    from tests.test_notes import _typed_and_saved
    from sketch_machine.note_board import commit_open_boards
    plane = _flip_scene(h)
    try:
        note = _shot_note(h, plane)
        h.w._sync_shots_panel()
        panel = h.w.shots_panel
        assert panel.note_id == note
        texts = _typed_and_saved(h, panel, note)
        assert any("Getippt, nicht uebernommen" in t for t in texts), texts
        panel.view.setFocus()
        panel.add_text(QPointF(-600, -600), edit=True)
        QTest.keyClicks(panel.view, "Fuer MCP")
        h.pump(0.05)
        commit_open_boards(h.v)
        assert any("Fuer MCP" in i.get("text", "") for i in read.note(h.sc, note).board["items"]),             "commit_open_boards adopts the Shots panel"
    finally:
        _leave(h)
