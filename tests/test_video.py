"""Videos on the note board: picture with playback – arrows as with pictures, file next to the scene, in the brief only on request.

tests/assets/clip.mp4: 3 s, 320 x 180, colour runs from blue to red."""
import json
import os
import shutil
import tempfile
import time

import numpy as np
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtTest import QTest

from tests import core_build as ka
from tests.harness import H, ROOT
from sketch_machine import brief
from sketch_machine.note_board import ImageItem, StrokeItem, TextBlock, VideoItem, board_for
from sketch_machine.core import file as _file, read as _read, notes as _notes

CLIP = os.path.join(ROOT, "tests", "assets", "clip.mp4")


def _board(h: H):
    h.new_scene()
    from tests.test_notes import _new_note
    note = _new_note(h, "Motion", [0.0, 0.0, 0.0])
    h.v.set_notes_mode(True)
    h.v.ws.active_note = note.id
    board = board_for(h.v)
    board.open(h.v, note.id)
    h.pump(0.05)
    return note, board


def _drop(h: H, board, path=CLIP, pos=QPointF(0, 0)):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(path)])
    board.insert_mime(mime, pos)
    h.pump(0.02)
    items = [i for i in board.gscene.items() if isinstance(i, VideoItem)]
    return items[0] if items else None


def _wait(h: H, cond, seconds=4.0):
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        h.pump(0.02)
    return cond()


def _rgb(item):
    img = item.pixmap().toImage()
    c = img.pixelColor(img.width() // 2, img.height() // 4)
    return c.red(), c.green(), c.blue()


def _click(h: H, board, item, local):
    pos = board.view.mapFromScene(item.mapToScene(local))
    QTest.mouseClick(board.view.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
    h.pump(0.02)


def test_dropping_a_video_becomes_a_picture_with_preview(h: H):
    note, board = _board(h)
    item = _drop(h, board)
    assert isinstance(item, ImageItem) and 2500 < item.duration < 3500, item and item.duration
    assert item.pixmap().width() == 320, "preview at original size (smaller than FRAME_MAX)"
    entry = note.board["items"][0]
    assert entry["kind"] == "image" and entry["video"]["path"] == os.path.abspath(CLIP)
    assert _read.board_image(h.sc, entry["file"]), "preview lies in the scene like a picture"


def test_play_pause_and_scrub(h: H):
    """Button plays, the element size stays; the timeline jumps to the spot and stops there."""
    _, board = _board(h)
    item = _drop(h, board)
    size = item.pixmap().size()
    rect = item.sceneBoundingRect()
    center, _ = item._button()
    _click(h, board, item, center)
    assert item.playing and board.video_item is item
    assert _wait(h, lambda: item.position > 800), f"not running: {item.position}"
    assert item.pixmap().size() == size and item.sceneBoundingRect() == rect
    _click(h, board, item, center)
    assert not item.playing
    bar = item._bar()
    _click(h, board, item, QPointF(bar.left() + bar.width() * 0.95, bar.center().y()))
    assert not item.playing and _wait(h, lambda: _rgb(item)[0] > 180 and _rgb(item)[2] < 90), _rgb(item)
    _click(h, board, item, QPointF(bar.left() + 3, bar.center().y()))
    assert _wait(h, lambda: _rgb(item)[2] > 180 and _rgb(item)[0] < 90), f"back at the start, blue: {_rgb(item)}"


def test_only_one_video_plays(h: H):
    _, board = _board(h)
    a = _drop(h, board)
    other = os.path.join(tempfile.mkdtemp(), "second.mp4")
    shutil.copy(CLIP, other)
    b = board.add_video(other, QPointF(500, 0))
    board.toggle_video(a)
    board.toggle_video(b)
    assert board.video_item is b and b.playing and not a.playing
    p = b.position
    assert _wait(h, lambda: b.position > p), "second file runs in the new player"


def test_arrow_and_caption_as_with_the_picture(h: H):
    """Arrow from a text onto the video: connection in the brief, at the same spot even after playing."""
    from sketch_machine import board_links
    note, board = _board(h)
    item = _drop(h, board)
    text = TextBlock("The hinge")
    text.setPos(-420, 40)
    board.gscene.addItem(text)
    r = item.sceneBoundingRect()
    tip = QPointF(r.left() + r.width() * 0.25, r.top() + r.height() * 0.5)
    arrow = StrokeItem([QPointF(-80, 50), QPointF(-30, 60), tip], [2.0] * 3, "pen")
    board.gscene.addItem(arrow)
    link = board_links.stroke_link(board.gscene, arrow)
    assert link["kind"] == "link" and link["target"] is item and abs(link["uv"][0] - 0.25) < 0.01
    board.toggle_video(item)
    assert _wait(h, lambda: item.position > 300)
    board.toggle_video(item)
    assert abs(board_links.stroke_link(board.gscene, arrow)["uv"][0] - 0.25) < 0.01
    from sketch_machine.note_board import set_image_captions
    set_image_captions(h.v, {item.file: "only how the flap opens"})
    assert item.caption and brief.image_captions(h.sc)[item.file].startswith("only how")


def test_saving_copies_next_to_the_scene_and_relative(h: H):
    note, board = _board(h)
    item = _drop(h, board)
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "scene.sketch.json")
    board.commit()
    rev, undo = h.sc.core.rev, len(h.sc.core._undo)
    _file.save(h.sc, path)
    copy = os.path.join(folder, "videos", "clip.mp4")
    assert os.path.getsize(copy) == os.path.getsize(CLIP)
    from sketch_machine import scenefile
    saved = next(d for d in scenefile.read(path)["objects"] if d["kind"] == "note")
    assert saved["settings"]["board"]["items"][0]["video"]["path"] == "videos/clip.mp4", "the file names the copy"
    assert (h.sc.core.rev, len(h.sc.core._undo)) == (rev, undo) and not h.sc.dirty, "saving writes nothing into the core"
    _file.save(h.sc, path)  # second save: no second copy
    assert os.listdir(os.path.join(folder, "videos")) == ["clip.mp4"]
    moved = tempfile.mkdtemp()  # folder passed on together with the scene
    shutil.copytree(folder, os.path.join(moved, "x"))
    scene, _ = _file.open_scene(os.path.join(moved, "x", "scene.sketch.json"))
    assert os.path.isfile(_read.notes(scene)[0].board["items"][0]["video"]["path"])


def test_same_name_different_file_overwrites_nothing(h: H):
    from sketch_machine import video
    folder = tempfile.mkdtemp()
    other = os.path.join(tempfile.mkdtemp(), "clip.mp4")
    with open(other, "wb") as f:
        f.write(b"different")
    first, second = video.adopt(CLIP, folder), video.adopt(other, folder)
    assert first != second and os.path.getsize(first) == os.path.getsize(CLIP) and second.endswith("clip_2.mp4")
    assert video.adopt(first, folder) == first and video.adopt(CLIP, folder) == first


def test_brief_copies_video_and_asks_instead_of_splitting(h: H):
    note, board = _board(h)
    _drop(h, board)
    board.commit()
    target = os.path.join(tempfile.mkdtemp(), "brief")
    files = brief.export(h.sc, h.v, target, "video")
    assert "videos/clip.mp4" in files and "videos/clip_overview.jpg" in files
    frames = [f for f in os.listdir(os.path.join(target, "videos")) if f.endswith((".jpg", ".png"))]
    assert frames == ["clip_overview.jpg"], f"video not split: {frames}"
    from PySide6.QtGui import QImage
    sheet = QImage(os.path.join(target, "videos", "clip_overview.jpg"))
    assert sheet.width() == 320 * 3 and sheet.height() == 180 * 2, "six pictures in a grid"
    with open(os.path.join(target, "brief.md"), encoding="utf-8") as f:
        md = f.read()
    with open(os.path.join(target, "project.md"), encoding="utf-8") as f:
        project = f.read()   # Mule Default (light brief): pictures to open in the project document
    # look at the overview sheet first, note each video in plan.md, ask in the first message before cutting frames;
    # the contract and the shape of the first message carry that question into the first message
    assert "**Videos** (1)" in project and "`videos/*_overview.jpg`" in project and "in `plan.md`" in project
    assert "Ask in your first message which videos need a closer look before you cut frames" in project
    with open(os.path.join(target, "CONTRACT.md"), encoding="utf-8") as f:
        assert "everything `project.md` tells you to propose or ask" in f.read()
    with open(os.path.join(target, "FIRST_MESSAGE.md"), encoding="utf-8") as f:
        assert "which videos need a closer look" in f.read(), "the shape of the first message names the video question"
    assert "`videos/clip.mp4`" in md and "`videos/clip_overview.jpg`" in md
    with open(os.path.join(target, "brief.json"), encoding="utf-8") as f:
        entry = json.load(f)["notes"][0]["videos"][0]
    assert entry["file"] == "videos/clip.mp4" and entry["poster"].startswith("notes/") and entry["seconds"] > 2
    assert entry["poster"] in json.load(open(os.path.join(target, "brief.json"), encoding="utf-8"))["notes"][0]["uncaptioned"]
    ka.task(h.sc, {"recipe": "default"})  # Mule Legacy keeps its own wording
    brief.export(h.sc, h.v, target, "video")
    with open(os.path.join(target, "project.md"), encoding="utf-8") as f:
        legacy = f.read()
    assert "**Videos** (1)" in legacy and "Do not cut a video into frames" in legacy
    ka.task(h.sc, {})


def test_without_video_no_video_step_in_the_brief(h: H):
    _board(h)
    target = os.path.join(tempfile.mkdtemp(), "brief")
    brief.export(h.sc, h.v, target, "without")
    with open(os.path.join(target, "project.md"), encoding="utf-8") as f:
        assert "**Videos**" not in f.read()
    assert not os.path.exists(os.path.join(target, "videos"))


def test_missing_file_stays_a_preview_and_is_named_in_the_brief(h: H):
    gone = os.path.join(tempfile.mkdtemp(), "gone.mp4")
    shutil.copy(CLIP, gone)
    note, board = _board(h)
    item = _drop(h, board, gone)
    board.commit()
    os.remove(gone)
    assert item.absent and item.control_at(item._button()[0]) is None
    folder = tempfile.mkdtemp()
    _file.save(h.sc, os.path.join(folder, "s.sketch.json"))  # saving does not fail
    target = os.path.join(tempfile.mkdtemp(), "brief")
    brief.export(h.sc, h.v, target, "missing")
    with open(os.path.join(target, "brief.md"), encoding="utf-8") as f:
        md = f.read()
    assert "video file(s) not found" in md and "MISSING" in md
    assert not os.path.exists(os.path.join(target, "videos", "gone.mp4"))


def test_broken_file_gives_a_message_instead_of_text(h: H):
    bad = os.path.join(tempfile.mkdtemp(), "broken.mp4")
    with open(bad, "wb") as f:
        f.write(b"no video" * 100)
    note, board = _board(h)
    assert _drop(h, board, bad) is None
    assert not note.board.get("items"), "no element and no text with the path"


def test_still_frame_and_delete_while_playing(h: H):
    note, board = _board(h)
    item = _drop(h, board)
    board.seek_video(item, 0.9)
    assert _wait(h, lambda: _rgb(item)[0] > 180)
    still = board.video_still(item)
    assert still is not None and not isinstance(still, VideoItem) and "clip.mp4 @ 0:03" in still.caption
    assert abs(still.sceneBoundingRect().width() - item.sceneBoundingRect().width()) < 2
    board.toggle_video(item)
    board.gscene.removeItem(item)
    board.commit()
    assert _wait(h, lambda: board.video_item is None), "playback ends with the element"
    board.undo()
    h.pump(0.05)
    assert any(isinstance(i, VideoItem) for i in board.gscene.items()), "undo brings the video back"


def test_switching_board_stops_the_video(h: H):
    note, board = _board(h)
    item = _drop(h, board)
    board.toggle_video(item)
    board.commit()
    from tests.test_notes import _new_note
    second = _new_note(h, "Other", [1.0, 0.0, 0.0])
    board.open(h.v, second.id)
    h.pump(0.1)
    assert board.video_item is None and board._player is None


def test_mcp_reads_only_requested_frames(h: H):
    from sketch_machine import mcp_server
    from tests.test_mcp_server import _call
    note, board = _board(h)
    _drop(h, board)
    board.commit()
    server = mcp_server.Server(h.w, port=0).start()
    try:
        out = _call(h, server, "video_frames", video="videos/clip.mp4", times=[0.2, 2.8])["content"]
        assert [c["type"] for c in out].count("image") == 2 and "at 2.80 s" in " ".join(c.get("text", "") for c in out)
        assert _call(h, server, "video_frames", video="missing.mp4")["isError"]
    finally:
        server.stop()
