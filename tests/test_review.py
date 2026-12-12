"""Review mode (review.py): recording of camera, cursor, targets and "Here!" marks; Claude reads them via MCP
(review_read, review_moment) and creates draft notes (review_note) – with an image from the camera of the time, arrow to
the cursor spot, anchor at the part shown, original sentence; accept or discard in the board."""
import json
import os
import shutil
import tempfile
import time
import wave

import numpy as np
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QGraphicsScene

from tests.harness import H
from tests.test_mcp_server import _call
from tests.test_brief_content import _scene
from tests import core_build as ka
from sketch_machine import mcp_server, review
from sketch_machine.core import file, read, notes


def _notes(sc):
    return read.notes(sc)


def _project(sc):
    return read.project_note(sc)


def _first_line(sc):
    """(line object, line) of the first line of the first line object that has lines."""
    o = next(o for o in read.line_objects(sc.core) if o.geo.lines)
    return o, o.geo.lines[0]


def _undo(h):
    h.sc.core.undo()
    h.v._changed()


def _project_board(h, board):
    notes.set_values(h.sc.core, read.PROJECT_NOTE, board=board)
    ka.done(h)


class _SilentAudio:
    """Instead of a microphone: one second of silence as ton.wav (tests never really record)."""

    def __init__(self, path, parent=None):
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\0\0" * 16000)
        self.ok, self.error, self.frames, self.device_name = True, "", 16000, "Test"

    def stop(self):
        pass


def _setup(h):
    base = tempfile.mkdtemp()
    old = review.reviews_dir, review.AudioWriter, h.w.path, h
    review.reviews_dir = lambda: base
    review.AudioWriter = _SilentAudio
    h.w.path = None  # the tests share the window: no path from an earlier test
    return base, old


def _restore(old):
    review.reviews_dir, review.AudioWriter, path, h = old
    h.w.path = path


def _record(h, sc):
    """Record a review: cursor rests on the line, "Here!", then camera rotated and cursor into empty space."""
    o, line = _first_line(sc)
    pts = read.points(o, line)
    h.frame(np.vstack([pts, [[0, 1, 0]]]))
    session = review.ReviewSession(h.w)
    on_line = h.scr(pts[2])
    pos = {"p": h.v.mapToGlobal(on_line)}
    session.cursor = lambda: pos["p"]
    folder = session.start()
    h.pump(0.6)  # cursor rests -> target
    t_mark = session.elapsed()
    assert session.mark() == 1
    pins = h.v.ws.review_pins
    assert len(pins) == 1 and pins[0]["point"] is not None and session.last_mark["hit"], "pin on the line"
    h.grab()  # draws the pin (must not interfere)
    h.pump(0.2)
    from tests.test_notes import _new_note  # own changes during the review: create a note, draw a line
    _new_note(h, "My note", [0.0, 1.0, 0.0], board={"items": [{"kind": "text", "x": 0, "y": 0, "w": 200, "text": "mine"}]})
    ka.line(h, o.id, np.array([[0.0, 0.5, 0.0], [1.0, 0.5, 0.0]]))
    ka.done(h)
    h.pump(0.7)
    h.camera([0.5, 0, 0], 3.0, (0.0, 1.0, 0.2))  # different view
    pos["p"] = h.v.mapToGlobal(QPoint(5, 5))
    h.pump(0.5)
    t_end = session.elapsed()
    session.stop(transcribe=False)
    assert h.v.ws.review_pins == [], "pins only during the review"
    with open(os.path.join(folder, review.TRANSCRIPT), "w", encoding="utf-8") as f:
        json.dump({"language": "de", "model": "test", "segments": [
            {"start": 0.0, "end": round(t_mark + 0.2, 2), "text": "Die Kante hier ist mir zu weich."},
            {"start": round(t_mark + 0.3, 2), "end": round(t_end, 2), "text": "Insgesamt passt die Richtung."}]}, f)
    return folder, line, t_mark


def test_recording_log(h: H):
    """Log: camera on change, mouse, target under the resting cursor, mark with image, review.json."""
    base, old = _setup(h)
    try:
        sc = _scene(h)
        folder, line, t_mark = _record(h, sc)
        events = review.read_log(folder)
        kinds = [e["typ"] for e in events]
        assert kinds[0] == "start" and kinds[-1] == "ende", kinds
        assert kinds.count("kamera") >= 2, "camera changes recorded"
        target = next(e for e in events if e["typ"] == "ziel")
        assert target["curve"] == line.id and target["obj"] == _first_line(sc)[0].id, target
        mark = next(e for e in events if e["typ"] == "marke")
        assert mark["curve"] == line.id and os.path.isfile(os.path.join(folder, mark["bild"])), mark
        assert any(e["typ"] == "notiz_neu" for e in events) and any(e["typ"] == "linien" for e in events), kinds
        meta = json.load(open(os.path.join(folder, review.META), encoding="utf-8"))
        assert meta["marken"] == 1 and meta["ton"]
        m = review.moment(events, t_mark)
        assert m["ziel"]["curve"] == line.id and m["kamera"]["w"] == h.v.width()
        assert review.find_review() == folder and review.find_review(os.path.basename(folder)[:8]) == folder
    finally:
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def test_mcp_review_to_draft(h: H):
    """review_read names text, target (L#) and mark; review_moment renders the view of the time; review_note creates a
    draft (anchor at the line, image with camera, arrow to the cursor spot, original sentence); survives saving;
    the project note gets general points; discard only for drafts; the brief names drafts as open."""
    from sketch_machine import board_links, brief
    from sketch_machine.note_board import StrokeItem, TextBlock, _populate
    base, old = _setup(h)
    server = mcp_server.Server(h.w, port=0).start()
    try:
        sc = _scene(h)
        folder, line, t_mark = _record(h, sc)
        text = _call(h, server, "review_read")["content"][0]["text"]
        assert "Die Kante hier ist mir zu weich." in text and "cursor on L1" in text and "MARK 1" in text, text
        assert "created note N2 „My note“" in text and "drew 1 line(s)" in text, text
        r = _call(h, server, "review_moment", times=[t_mark])
        assert not r["isError"] and r["content"][1]["type"] == "image" and "L1" in r["content"][0]["text"], r
        import base64
        from PySide6.QtGui import QImage
        small = QImage.fromData(base64.b64decode(r["content"][1]["data"]))
        assert max(small.width(), small.height()) <= mcp_server.MOMENT_MAX, "small for checking"
        big = _call(h, server, "review_moment", times=[t_mark], detail=True)["content"][1]["data"]
        big = QImage.fromData(base64.b64decode(big))
        assert max(big.width(), big.height()) > mcp_server.MOMENT_MAX or max(big.width(), big.height()) == max(
            h.v.width(), h.v.height()), "detail: full size"
        r = _call(h, server, "review_note", t=t_mark, text="Kante zu weich\n- deutlich härter", title="Kante",
                  quote="Die Kante hier ist mir zu weich.")
        assert not r["isError"], r
        note = _notes(sc)[-1]
        assert note.title == "Kante" and note.review["quote"].startswith("Die Kante") and note.review["t_end"] > t_mark
        assert note.anchors and note.anchors[0].curve_id == line.id, "anchor at the line shown"
        img = next(i for i in note.board["items"] if i["kind"] == "image")
        assert img.get("view") and read.board_image(sc, img["file"]), "image with camera (double click flies there)"
        g = QGraphicsScene()
        _populate(g, sc, note.board)
        links = [l for l in (board_links.stroke_link(g, s) for s in g.items() if isinstance(s, StrokeItem)) if l]
        assert len(links) == 1 and isinstance(links[0]["source"], TextBlock), links
        _arrow_follows(g)
        g.clear()
        # survives saving
        path = os.path.join(base, "s.sketch.json")
        file.save(sc, path)
        loaded, _ = file.open_scene(path)
        assert read.notes(loaded)[-1].review == note.review
        # brief: draft as open
        data = brief.analyse(sc)
        assert any("Review-Entwurf" in str(p) for p in brief._open_points(data, "de"))
        # project note, without image
        n0 = len(_project(sc).board.get("items", []))
        r = _call(h, server, "review_note", t=t_mark + 0.4, note="project", text="Richtung passt", images=[])
        assert not r["isError"] and len(_project(sc).board["items"]) == n0 + 1, r
        assert "draft" in _project(sc).board["items"][-1]["text"]
        # discard: only drafts
        assert _call(h, server, "review_note", note="N1", discard=True)["isError"], "N1 is not a draft"
        key = brief.index(sc)[1]["nid"][note.id]
        assert not _call(h, server, "review_note", note=key, discard=True)["isError"]
        assert note.id not in [n.id for n in _notes(sc)]
        _undo(h)
        assert any(n.review for n in _notes(sc)), "Ctrl+Z brings it back"
    finally:
        server.stop()
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def _arrow_follows(g):
    """Mule arrow in board g: move and enlarge the image, move the text – the tip stays at the same
    spot in the image, the start at the text; saved and reloaded likewise."""
    from PySide6.QtCore import QPointF
    from sketch_machine import board_links
    from sketch_machine.note_board import ArrowItem, ImageItem, TextBlock, _populate, follow_arrows
    arrow = next(i for i in g.items() if isinstance(i, ArrowItem))
    img, text = arrow.dst, arrow.src
    assert isinstance(img, ImageItem) and isinstance(text, TextBlock), "arrow knows image and text"

    def spot():
        r = img.mapRectToScene(img.image_rect())
        return QPointF(r.left() + r.width() * arrow.uv[0], r.top() + r.height() * arrow.uv[1])
    before = arrow.pts[-1]
    assert abs(before.x() - spot().x()) < 0.2 and abs(before.y() - spot().y()) < 0.2
    img.setPos(img.pos() + QPointF(-300, 450))
    img.setScale(img.scale() * 1.5)
    text.setPos(text.pos() + QPointF(900, -200))
    assert follow_arrows(g) == 1 and follow_arrows(g) == 0, "once anew, then quiet"
    tip, start = arrow.pts[-1] + arrow.pos(), arrow.pts[0] + arrow.pos()
    assert abs(tip.x() - spot().x()) < 0.2 and abs(tip.y() - spot().y()) < 0.2, (tip, spot())
    from sketch_machine.note_board import _rect_gap
    assert _rect_gap(text.sceneBoundingRect(), start) < 20, "start at the text"
    link = board_links.stroke_link(g, arrow)
    assert link["source"] is text and link["target"] is img, "the brief still reads it as an arrow from the text to the image"
    # saved and reloaded: finds text and image again
    items = [i.data() if isinstance(i, ArrowItem) else None for i in g.items()]
    entry = next(e for e in items if e)
    assert entry["arrow"]["to"] == img.file and len(entry["pts"]) == 2
    g2 = QGraphicsScene()
    board = {"items": [{"kind": "image", "x": img.x(), "y": img.y(), "scale": img.scale(), "file": img.file},
                       {"kind": "text", "x": text.x(), "y": text.y(), "text": text.toPlainText()}, entry]}
    _populate(g2, file.empty(), board)
    a2 = next(i for i in g2.items() if isinstance(i, ArrowItem))
    assert isinstance(a2.dst, ImageItem) and isinstance(a2.src, TextBlock)
    g2.clear()


def test_board_accept(h: H):
    """In the board: bar with original sentence for drafts, ✓ Accept makes a normal note (one undo step)."""
    from tests.test_notes import _open_board, _close
    from sketch_machine.core import notes
    note, board = _open_board(h)
    try:
        notes.set_values(h.sc.core, note.id, review={"review": "x", "t": 3.0, "t_end": 5.0, "quote": "Das Fenster ist zu klein."})
        h.sc.core.step()
        h.v._changed()
        board._load(read.note(h.sc, note.id))
        h.pump(0.05)
        assert board.review_bar.isVisible() and "Fenster" in board.review_label.text()
        assert not board.review_play.isEnabled(), "without an audio recording nothing to play"
        board._review_accept()
        assert note.review is None and not board.review_bar.isVisible()
        _undo(h)
        assert read.note(h.sc, note.id).review is not None
    finally:
        _close(h, board)


def test_send_review_toolbar_button(h: H):
    """The Review tab right of Shots (05.12.): its own bar on the left, the note board beside the view, the Review menu.
    A review started anywhere goes into the tab and marks there; outside the tab it records on without marking, the
    red button shows it in every mode."""
    base, old = _setup(h)
    try:
        h.new_scene()
        h.v.set_notes_mode(True)
        h.pump(0.05)
        assert not h.w.review_item.isVisible() and h.w.notes_mode_action.isChecked(), "Notes is only notes now"
        h.w.review_tab_action.trigger()
        h.pump(0.1)
        assert h.v.ws.review_tab and h.w.review_tab_action.isChecked() and not h.w.notes_mode_action.isChecked()
        assert h.w.note_dock.isVisible(), "the note board in the tab"
        assert not h.w.review_item.isVisible() and not h.w.review_send_item.isVisible(),             "nothing runs: no dropdown, no Send Review at the top – the tools are in the rail (05.12.)"
        assert h.w.round_button.isVisible() and h.w.mark_color_buttons[0][0].isVisible(), "its own bar on the left"
        assert not h.w.draw_action.isVisible()
        # the bar looks like the other rails (Felix 05.12.: tiny glyphs, the color dots invisible): drawn icons at the
        # rail's size, color dots that really show
        from PySide6.QtCore import Qt
        for b in [h.w.round_button, h.w.live_button, h.w.mark_rail_button] + [b for b, _ in h.w.mark_color_buttons]:
            assert b.toolButtonStyle() == Qt.ToolButtonIconOnly and not b.icon().isNull(), b.toolTip()
            assert b.iconSize().width() >= 24 and b.width() >= 30, (b.toolTip(), b.size())
        shot = os.environ.get("MULE_RAIL_SHOT")
        if shot:
            h.w.rail.grab().save(shot)
        from PySide6.QtTest import QTest
        QTest.keyClick(h.v, Qt.Key_Escape)
        assert h.v.ws.review_tab, "Esc does not leave the Review tab"
        h.v.set_notes_mode(False)
        h.pump(0.05)
        assert not h.w.review_item.isVisible() and not h.w.round_button.isVisible(), "not while drawing"
        from PySide6.QtCore import QSettings
        QSettings("SketchMachine", "SketchMachine").setValue("whisper_ask_off", True)  # no prompt in the test
        h.w.toggle_review()
        h.pump(0.05)
        assert h.v.ws.review_tab and h.w.review.marking, "a review started while drawing: into the Review tab, marking"
        assert h.w.review_item.isVisible() and h.w.review_send_item.isVisible() and not h.w.review_mark_item.isVisible(),             "a Review Round runs: its red button and Send Review at the top, Mark only in the rail"
        h.v.set_select_mode(True)
        h.pump(0.05)
        assert h.w.review.active and not h.w.review.marking, "Edit: records on, no marking"
        assert h.w.review_item.isVisible() and "●" in h.w.review_button.text(), "running: always visible"
        h.w.review_tab_action.trigger()
        h.pump(0.05)
        assert h.w.review.marking and h.w.round_button.isChecked(), "back in the tab: marking"
        assert "Review-Runde" in h.w.review_button.text(), "the button says which kind runs"
        h.w._fill_review_menu()
        from PySide6.QtWidgets import QWidgetAction
        rows = [a for a in h.w.review_menu.actions() if isinstance(a, QWidgetAction)]
        assert [a.text() for a in rows][:1] == ["Review-Runde beenden"] and not rows[1].isEnabled(),             "while a round runs, the Live Review cannot start (its recording would be lost)"
        h.w.live_panel.toggle()
        assert not h.w.live.active
        h.w.toggle_review()
        h.pump(0.05)
        assert h.w.review_button.text() == "Review" and not h.w.round_button.isChecked()
        assert h.w.review_send_item.isVisible() and not h.w.review_item.isVisible(),             "a stopped round waits for Send Review; the dropdown is gone"
        h.w._round_unsent = False  # (as Send Review does, without transcribing in the test)
        h.w._style_review()
        assert not h.w.review_send_item.isVisible()
        h.w._fill_review_menu()
        texts = [a.text() for a in h.w.review_menu.actions()]
        assert texts[:2] == ["●  Review-Runde starten", "⚡  Live-Review …"] and any("Review-Ordner" in t for t in texts), texts
        assert all(a.isEnabled() for a in h.w.review_menu.actions()[:2])
    finally:
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def test_backup_and_live_in_the_scene(h: H):
    """Before the first draft of a review a backup in review_backups/ (once per review); the drafts go live into
    the open scene, the path stays, nothing is saved; per scene the newest review_keep() stay."""
    from sketch_machine import backup
    base, old = _setup(h)
    server = mcp_server.Server(h.w, port=0).start()
    try:
        sc = _scene(h)
        original = os.path.join(base, "hafen_v006.mule")
        h.w.path = original
        h.w.save_scene()
        before = open(original, "rb").read()
        folder, line, t_mark = _record(h, sc)
        r = _call(h, server, "review_note", t=t_mark, text="Kante zu weich", quote="zu weich")
        assert not r["isError"] and "review_backups" in r["content"][0]["text"], r
        assert h.w.path == original and open(original, "rb").read() == before, "live, not saved"
        found = backup.backups(original, backup.REVIEW_FOLDER)
        assert len(found) == 1 and not any(n.review for n in read.notes(file.open_scene(found[0])[0])), "state before the review"
        _call(h, server, "review_note", t=t_mark, text="Noch ein Punkt", quote="noch")
        assert len(backup.backups(original, backup.REVIEW_FOLDER)) == 1, "once per review"
        for k in range(4):  # limit per scene
            backup.write(sc, original, folder=backup.REVIEW_FOLDER, keep=2, now=1_000_000 + k)
        assert len(backup.backups(original, backup.REVIEW_FOLDER)) == 2
    finally:
        server.stop()
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def test_all_drafts_at_once(h: H):
    """review_notes: several drafts in one call, one undo step; a faulty one is named, the others
    come through anyway."""
    base, old = _setup(h)
    server = mcp_server.Server(h.w, port=0).start()
    try:
        sc = _scene(h)
        folder, line, t_mark = _record(h, sc)
        n0 = len(_notes(sc))
        r = _call(h, server, "review_notes", notes=[
            {"mark": 1, "text": "Kante\n- härter", "quote": "zu weich"},
            {"t": t_mark, "text": "Linie\n- dicker", "quote": "dicker", "anchor": "L1"},
            {"mark": 9, "text": "gibt es nicht"}])
        text = r["content"][0]["text"]
        assert not r["isError"] and text.startswith("2 of 3") and "FAILED" in text, text
        assert len(_notes(sc)) == n0 + 2 and all(n.review for n in _notes(sc)[n0:])
        _undo(h)
        assert len(_notes(sc)) == n0, "one Ctrl+Z takes all back"
    finally:
        server.stop()
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def test_drafts_with_an_open_board_saved_and_opened(h: H):
    """review_notes while the artist has the board of N1 open and just typed on it: the artist's text is a step of its
    own, all drafts (into N1, a new note, a discarded one) are ONE step; saved and opened again, drafts, their
    pictures and the artist's text are in the file."""
    from sketch_machine.note_board import TextBlock, board_for
    base, old = _setup(h)
    server = mcp_server.Server(h.w, port=0).start()
    board = None
    try:
        sc = _scene(h)
        folder, line, t_mark = _record(h, sc)
        r = _call(h, server, "review_note", t=t_mark, text="Wird verworfen", quote="weich")
        gone = next(n for n in _notes(sc) if n.title == "Wird verworfen")
        from sketch_machine import brief
        key = brief.index(sc)[1]["nid"]
        n1 = _notes(sc)[0]
        board = board_for(h.v)
        board.open(h.v, n1.id)
        h.pump(0.05)
        mine = TextBlock("vom Künstler")
        mine.setPos(-400, -400)
        board.gscene.addItem(mine)  # typed, not yet taken over
        n0 = len(_notes(sc))
        r = _call(h, server, "review_notes", notes=[
            {"mark": 1, "text": "Kante härter", "quote": "zu weich", "note": key[n1.id]},
            {"t": t_mark, "text": "Linie\n- dicker", "quote": "dicker", "anchor": "L1"},
            {"note": key[gone.id], "discard": True}])
        assert not r["isError"] and r["content"][0]["text"].startswith("3 of 3"), r
        texts = lambda: [i.get("text", "") for i in read.note(sc, n1.id).board.get("items", [])]
        assert "vom Künstler" in texts() and any("Kante härter" in t for t in texts())
        assert len(_notes(sc)) == n0 and read.note(sc, gone.id) is None
        shown = [t.toPlainText() for t in board.gscene.items() if isinstance(t, TextBlock)]
        assert any("Kante härter" in t for t in shown), "the open board shows the draft at once"
        path = os.path.join(base, "nach_review.mule")
        file.save(sc, path)
        again = file.open_scene(path)[0]
        n1_again = read.note(again, n1.id)
        assert [i.get("text") for i in n1_again.board["items"]] == [i.get("text") for i in read.note(sc, n1.id).board["items"]]
        pics = [i["file"] for n in read.notes(again) for i in n.board.get("items", []) if i["kind"] == "image"]
        assert pics and all(read.board_image(again, f) for f in pics), "the view pictures are in the file"
        assert any(n.review and n.title == "Linie" for n in read.notes(again)) and read.note(again, gone.id) is None
        _undo(h)
        assert "vom Künstler" in texts() and not any("Kante härter" in t for t in texts()), "one step for the drafts"
        assert read.note(sc, gone.id) is not None and not any(n.title == "Linie" for n in _notes(sc))
        _undo(h)
        assert "vom Künstler" not in texts(), "the artist's text: a step of its own"
    finally:
        if board is not None and board.isVisible():
            board.close_board()
        h.v.set_notes_mode(False)
        server.stop()
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def test_send_review(h: H):
    """"Send Review": stop recording, backup, sentence to the clipboard, button "Ready"; when Claude reads the
    review, "AI assistant is working" spins; after review_notes "Send Review" again and a message."""
    from PySide6.QtWidgets import QApplication
    from sketch_machine import backup
    base, old = _setup(h)
    server = mcp_server.Server(h.w, port=0).start()
    keep_mcp = getattr(h.w, "mcp", None)
    try:
        sc = _scene(h)
        h.w.path = os.path.join(base, "szene.mule")
        h.w.save_scene()
        folder, line, t_mark = _record(h, sc)
        sender = h.w.review_sender
        sender.stop_waiting()  # the tests share the window
        sender._done_at = -1e9
        got = []
        sender.done.connect(lambda name, made: got.append((name, made)))
        h.w.send_review()
        name = os.path.basename(folder)
        assert sender.phase == "ready" and name in QApplication.clipboard().text()
        assert "Bereit" in h.w.review_send_button.text() and h.w.review_send_item.isVisible()
        assert len(backup.backups(h.w.path, backup.REVIEW_FOLDER)) == 1
        _call(h, server, "review_read")
        assert sender.phase == "working"
        h.pump(0.2)
        assert "KI-Assistent arbeitet" in h.w.review_send_button.text()
        _call(h, server, "review_notes", notes=[{"mark": 1, "text": "Kante", "quote": "zu weich"}])
        assert sender.phase == "idle" and got == [(name, 1)], got
        assert h.w.review_send_button.text() == "Review absenden"
        assert len(backup.backups(h.w.path, backup.REVIEW_FOLDER)) == 1, "no second backup when creating"
        # re-reading shortly after "done": display stays off
        _call(h, server, "review_read")
        assert sender.phase == "idle", "re-reading does not switch Claude-is-working on again"
        # single drafts (without review_notes): if nothing comes for a while, it is done
        _call(h, server, "review_note", mark=1, text="Einzeln", quote="zu weich")
        assert sender.phase == "working", "a new draft counts"
        _call(h, server, "scene_brief")
        assert time.monotonic() - sender._last_call < 1, "every Mule call keeps the display awake"
        sender._last_call -= review.DRAFT_SETTLE_S + 1
        sender._check_idle()
        assert sender.phase == "idle" and got[-1] == (name, 1), got
        # only read, then nothing more (Claude asks in the chat): off after IDLE_RESET_S, without a message
        sender._done_at -= review.RECHECK_S + 1
        _call(h, server, "review_read")
        assert sender.phase == "working"
        sender._last_call -= review.IDLE_RESET_S + 1
        sender._check_idle()
        assert sender.phase == "idle" and len(got) == 2
        # click on "AI assistant is working": display off
        sender._done_at -= review.RECHECK_S + 1
        _call(h, server, "review_read")
        h.w.send_review()
        assert sender.phase == "idle" and h.w.review_send_button.text() == "Review absenden"
    finally:
        server.stop()
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)

def test_without_pointing_no_arrow(h: H):
    """review_note moves t to the nearest mark or cursor rest; if nothing was pointed at nearby, there is neither an arrow
    nor an anchor at the cursor (better none than a wrong one) – with a part id still a leader line."""
    from sketch_machine import board_links
    from sketch_machine.note_board import StrokeItem, _populate
    base, old = _setup(h)
    server = mcp_server.Server(h.w, port=0).start()
    keep = h.w.path
    try:
        sc = _scene(h)
        folder, line, t_mark = _record(h, sc)
        events = review.read_log(folder)
        cam = [e for e in events if e["typ"] == "kamera"][-1]
        with open(os.path.join(folder, review.LOG), "a", encoding="utf-8") as f:  # later: only navigated
            f.write(json.dumps({**cam, "t": 30.0}) + "\n")
            f.write(json.dumps({"t": 30.2, "typ": "maus", "vp": 0, "x": 0.5, "y": 0.5}) + "\n")
        assert review.pointing_near(review.read_log(folder), 30.5) is None
        assert review.pointing_near(events, t_mark + 3)["typ"] == "marke"
        r = _call(h, server, "review_note", t=30.5, text="Allgemein zu hell", quote="zu hell")
        assert not r["isError"] and "No pointing" in r["content"][0]["text"], r
        note = _notes(sc)[-1]
        assert not note.anchors, "no anchor at the cursor"
        g = QGraphicsScene()
        _populate(g, sc, note.board)
        assert not any(board_links.stroke_link(g, s) for s in g.items() if isinstance(s, StrokeItem)), "no arrow"
        g.clear()
        r = _call(h, server, "review_note", t=30.5, text="Linie zu dünn", quote="dünn", anchor="L1")
        assert _notes(sc)[-1].anchors[0].curve_id == line.id
        r = _call(h, server, "review_note", mark=1, text="An der Marke", quote="hier")
        assert "mark 1" in r["content"][0]["text"] and _notes(sc)[-1].anchors[0].curve_id == line.id, r
    finally:
        h.w.path = keep
        server.stop()
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def _click(widget, local, mods=None):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    lp = QPointF(local)
    for kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
        QApplication.sendEvent(widget, QMouseEvent(kind, lp, widget.mapToGlobal(lp), Qt.LeftButton,
                                                   Qt.LeftButton if kind == QEvent.MouseButtonPress else Qt.NoButton,
                                                   mods if mods is not None else Qt.NoModifier))


def test_mark_tool(h: H):
    """Tool "Mark" (instead of holding F8, 14.11.): on at the start, preview ring at the cursor; every simple click into
    the view sets a mark and does not go to the tool; Alt+click (navigating) passes through; Ctrl+Z takes the
    last mark back, not the scene undo; off: clicks go to the tool; F8/F9 do nothing anymore."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication
    base, old = _setup(h)
    try:
        sc = _scene(h)
        o, line = _first_line(sc)
        pts = read.points(o, line)
        h.frame(np.vstack([pts, [[0, 1, 0]]]))
        session = review.ReviewSession(h.w)
        on_line = h.scr(pts[2])
        session.cursor = lambda: h.v.mapToGlobal(on_line)
        folder = session.start()
        assert session.marking, "Mark is on at the start"
        h.pump(0.4)  # (the ring follows at once; what lies beneath is looked up once the cursor rests AIM_REST_S)
        aim = h.v.ws.review_aim
        assert aim is not None and aim["hit"], "preview ring hits the line"
        n_curves = len(h.curves())
        _click(h.v, on_line)
        h.pump(0.1)
        assert len(h.v.ws.review_pins) == 1, "click sets exactly one mark"
        assert len(h.curves()) == n_curves, "the click draws nothing"
        _click(h.v, on_line, Qt.AltModifier)
        assert len(h.v.ws.review_pins) == 1, "Alt+click navigates, sets no mark"
        for k in (Qt.Key_F8, Qt.Key_F9):
            QApplication.sendEvent(h.v, QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))
            QApplication.sendEvent(h.v, QKeyEvent(QEvent.KeyRelease, k, Qt.NoModifier))
        assert session.active and len(h.v.ws.review_pins) == 1, "F8/F9 do nothing anymore"
        _click(h.v, on_line)
        assert len(h.v.ws.review_pins) == 2
        undo_before = len(sc.core._undo)
        for kind in (QEvent.ShortcutOverride, QEvent.KeyPress, QEvent.KeyRelease):
            QApplication.sendEvent(h.v, QKeyEvent(kind, Qt.Key_Z, Qt.ControlModifier))
        assert [p["n"] for p in h.v.ws.review_pins] == [1], "Ctrl+Z takes the last mark back"
        assert len(sc.core._undo) == undo_before and len(h.curves()) == n_curves, "not the scene undo"
        session.set_marking(False)
        assert h.v.ws.review_aim is None, "off: no ring"
        _click(h.v, on_line)
        assert len(h.v.ws.review_pins) == 1, "off: clicks go to the tool"
        session.set_marking(True)
        session.stop(transcribe=False)
        assert not session.marking
        marks = [e for e in review.read_log(folder) if e["typ"] == "marke"]
        assert [e["n"] for e in marks] == [1] and marks[0]["curve"] == line.id, marks
    finally:
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def test_stroke_and_painted_picture_in_the_review(h: H):
    """Normal review (05.12.): dragging while marking draws a stroke instead of a mark – it stays on the part until
    the end, goes into the log with its points and its picture, draws nothing into the scene; a right click opens the
    picture of the view in a board-like window, Enter adds it, Esc twice throws it away; Ctrl+Z takes both back."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    base, old = _setup(h)
    try:
        sc = _scene(h)
        o, line = _first_line(sc)
        pts = read.points(o, line)
        h.frame(np.vstack([pts, [[0, 1, 0]]]))
        session = review.ReviewSession(h.w)
        path = [h.scr(q).toPoint() if hasattr(h.scr(q), "toPoint") else h.scr(q) for q in pts]
        session.cursor = lambda: h.v.mapToGlobal(path[0])
        folder = session.start()
        n_curves = len(h.curves())
        session.set_mark_color(review.MARK_COLORS[2][0])  # the marker pen: blue …
        session.set_mark_width(4.0)
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QWheelEvent
        wheel = QWheelEvent(QPointF(path[0]), QPointF(h.v.mapToGlobal(path[0])), QPoint(0, 0), QPoint(0, 240),
                            Qt.NoButton, Qt.ControlModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(h.v, wheel)  # … Ctrl+wheel: wider, as with the brush (two notches)
        assert abs(session.mark_width - 4.0 * 1.15 ** 2) < 0.01, session.mark_width
        QTest.mousePress(h.v, Qt.LeftButton, Qt.NoModifier, path[0])
        for q in path[1:]:
            QTest.mouseMove(h.v, q)
        QTest.mouseRelease(h.v, Qt.LeftButton, Qt.NoModifier, path[-1])
        h.pump(0.1)
        pins = h.v.ws.review_pins
        assert len(pins) == 1 and pins[0]["n"] == 1 and len(pins[0]["stroke"]) >= 2, "drag: one stroke"
        assert len(h.curves()) == n_curves, "the stroke draws nothing into the scene"
        assert pins[0]["color"] == review.MARK_COLORS[2][0] and abs(pins[0]["width"] - session.mark_width) < 1e-6
        session.set_mark_color(review.MARK_COLOR)
        board = session.open_sketch(h.v, 0, QPointF(path[1]))
        h.pump(0.2)
        assert board is session.sketch_board and board.isVisible()
        from sketch_machine import note_board
        assert np.allclose(board.pen_color(), np.array(review.MARK_COLOR) / 255), "the pen of the marker pen"
        port = board.view.viewport()
        c = port.rect().center()
        QTest.mousePress(port, Qt.LeftButton, Qt.NoModifier, c)
        for k in range(1, 10):
            QTest.mouseMove(port, c + type(c)(8 * k, 3 * k))
        QTest.mouseRelease(port, Qt.LeftButton, Qt.NoModifier, c + type(c)(80, 30))
        QTest.keyClick(board.view, Qt.Key_Return)
        h.pump(0.2)
        assert session.sketch_board is None and [p["n"] for p in pins] == [1, 2] and pins[1].get("sketch")
        board = session.open_sketch(h.v, 0, QPointF(path[1]))
        h.pump(0.1)
        QTest.keyClick(board.view, Qt.Key_Escape)
        QTest.keyClick(board.view, Qt.Key_Escape)
        h.pump(0.2)
        assert session.sketch_board is None and len(pins) == 2, "Esc twice: thrown away"
        marks = [e for e in review.read_log(folder) if e["typ"] == "marke"]
        assert marks[0].get("strich") and marks[1].get("skizze"), marks
        assert marks[0]["farbe"] == review.hex_color(review.MARK_COLORS[2][0]) and marks[0]["breite"] > 5, marks[0]
        for e in marks:
            assert os.path.isfile(os.path.join(folder, e["bild"])), e
        from PySide6.QtGui import QImage
        img = QImage(os.path.join(folder, marks[0]["bild"]))
        blue = sum(1 for x in range(0, img.width(), 2) for y in range(0, img.height(), 2)
                   if (c := img.pixelColor(x, y)).blue() > 160 and c.red() < 110 and c.green() < 150)
        assert blue > 30, "the stroke in the picture in the color of the marker pen"
        for kind in (QEvent.ShortcutOverride, QEvent.KeyPress, QEvent.KeyRelease):
            QApplication.sendEvent(h.v, QKeyEvent(kind, Qt.Key_Z, Qt.ControlModifier))
        assert [p["n"] for p in h.v.ws.review_pins] == [1], "Ctrl+Z takes the picture back"
        session.stop(transcribe=False)
        assert not h.v.ws.review_pins, "the stroke goes with the review"
    finally:
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def test_spoken_here_points(h: H):
    """The German word "hier" ("here") in the transcript (camera and cursor still) counts as pointing: review_note moves there,
    arrow and anchor at the spot under the cursor; spoken while navigating it does not count."""
    base, old = _setup(h)
    server = mcp_server.Server(h.w, port=0).start()
    try:
        sc = _scene(h)
        folder, line, t_mark = _record(h, sc)
        events = review.read_log(folder)
        cam = [e for e in events if e["typ"] == "kamera"][0]
        on = next(e for e in events if e["typ"] == "ziel")
        with open(os.path.join(folder, review.LOG), "a", encoding="utf-8") as f:  # later: back on the line
            f.write(json.dumps({**cam, "t": 40.0}) + "\n")
            f.write(json.dumps({"t": 40.1, "typ": "maus", "vp": 0, "x": on["x"], "y": on["y"]}) + "\n")
            f.write(json.dumps({**cam, "t": 50.0, "dist": cam["dist"] * 1.1}) + "\n")
        tr_ = {"segments": [{"start": 41.0, "end": 43.0, "text": "Die Kante hier.",
                             "words": [["Die", 41.0, 41.2], ["Kante", 41.2, 41.6], ["hier.", 41.7, 42.0]]},
                            {"start": 49.8, "end": 50.4, "text": "hier", "words": [["hier", 49.9, 50.1]]}]}
        with open(os.path.join(folder, review.TRANSCRIPT), "w", encoding="utf-8") as f:
            json.dump(tr_, f)
        words = review.word_pointings(review.read_log(folder), tr_)
        assert [w["t"] for w in words] == [41.85], "spoken while navigating does not count"
        h.camera([5, 5, 5], 9.0, (1.0, 0.2, 0.0))  # now a completely different view
        r = _call(h, server, "review_note", t=42.5, text="Kante", quote="Die Kante hier.")
        assert not r["isError"] and "spoken „hier“" in r["content"][0]["text"], r
        assert _notes(sc)[-1].anchors and _notes(sc)[-1].anchors[0].curve_id == line.id, "anchor under the cursor at the word"
        assert "said „hier“" in _call(h, server, "review_read")["content"][0]["text"]
    finally:
        server.stop()
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def test_images_from_folders(h: H):
    """insert_images: image files (absolute or relative to the scene) onto the board, with caption and arrow from the text;
    the same file not twice; missing and unreadable ones are named; one undo step."""
    from PySide6.QtGui import QImage, QColor
    from sketch_machine import board_links
    from sketch_machine.note_board import StrokeItem, _populate
    base = tempfile.mkdtemp()
    server = mcp_server.Server(h.w, port=0).start()
    keep = h.w.path
    try:
        sc = _scene(h)
        h.w.path = os.path.join(base, "szene.mule")
        os.makedirs(os.path.join(base, "referenz"))
        img = QImage(120, 80, QImage.Format_RGB32)
        img.fill(QColor(90, 120, 60))
        img.save(os.path.join(base, "referenz", "fels.png"))
        open(os.path.join(base, "kaputt.png"), "wb").write(b"kein Bild")
        r = _call(h, server, "insert_images", note="N1", text="Felswand wie hier",
                  files=[{"path": "referenz/fels.png", "caption": "Abgesprengter Fels", "at": [0.3, 0.6]},
                         {"path": "gibtsnicht.jpg"}, {"path": os.path.join(base, "kaputt.png")}])
        text = r["content"][0]["text"]
        assert not r["isError"] and "1 picture(s)" in text and "gibtsnicht.jpg" in text and "kaputt.png" in text, text
        items = _notes(sc)[0].board["items"]
        pic = next(i for i in items if i["kind"] == "image")
        assert pic["file"].endswith(".png") and pic["caption"] == "Abgesprengter Fels" and "view" not in pic
        g = QGraphicsScene()
        _populate(g, sc, _notes(sc)[0].board)
        links = [l for l in (board_links.stroke_link(g, s) for s in g.items() if isinstance(s, StrokeItem)) if l]
        assert len(links) == 1 and abs(links[0]["uv"][0] - 0.3) < 0.03, links
        g.clear()
        r = _call(h, server, "insert_images", note="N1", files=[{"path": "referenz/fels.png"}])
        assert "Already on that board" in r["content"][0]["text"], r
        _undo(h)
        assert not any(i["kind"] == "image" for i in _notes(sc)[0].board.get("items", [])), "one undo step"
    finally:
        h.w.path = keep
        server.stop()
        shutil.rmtree(base, ignore_errors=True)


def test_set_up_whisper(h: H):
    """Set up transcription: the steps run one after another as separate processes, at the end Mule knows the Python
    (setting whisper_python); a failing step stops; without Python the dialog explains python.org."""
    import sys
    import time
    from PySide6.QtCore import QSettings
    from sketch_machine import whisper_setup

    def done(d, deadline=60.0):
        """Wait until the dialog has run all its steps (separate processes: under load a Python start can take
        seconds – wait for the result, not for a fixed number of frames)."""
        end = time.monotonic() + deadline
        while d.setup is not None and time.monotonic() < end:
            h.pump(0.02)
        assert d.setup is None, f"setup still running after {deadline:.0f} s: {d.step.text()}"
    ok_plan = [("eins", [sys.executable, "-c", "print('a')"]), ("zwei", [sys.executable, "-c", "print('b')"])]
    dlg = whisper_setup.SetupDialog(h.w, python=sys.executable, plan=ok_plan)
    dlg.show()
    dlg._start()
    done(dlg)
    assert dlg.ok and "b" in dlg.log.toPlainText(), dlg.step.text()
    assert QSettings("SketchMachine", "SketchMachine").value("whisper_python") == whisper_setup.venv_python()
    dlg.close()
    bad = whisper_setup.SetupDialog(h.w, python=sys.executable,
                                    plan=[("kaputt", [sys.executable, "-c", "import sys; sys.exit(3)"]), ok_plan[0]])
    bad._start()
    done(bad)
    assert not bad.ok and "kaputt" in bad.step.text() and bad.go.isEnabled(), bad.step.text()
    bad.close()
    none = whisper_setup.SetupDialog(h.w, python="")
    assert "python.org" in none.info.text() and not none.go.isEnabled() and not none.again.isHidden()
    none.close()
    gpu = whisper_setup.steps(sys.executable, gpu=True)[1][1]
    assert len(gpu) > len(whisper_setup.steps(sys.executable, gpu=False)[1][1])


def test_board_mark_image_into_the_note(h: H):
    """Mark: click on an image in the open board (project note as a reference board): board mark with image and spot in the
    image; review_read names it; review_note with refs puts the image into the note for the part, arrow to the spot –
    the same image (no second one in the file), it also stays on the project note."""
    import hashlib
    from PySide6.QtCore import QBuffer, QEvent, QIODevice, QPointF, Qt
    from PySide6.QtGui import QColor, QImage, QKeyEvent, QMouseEvent
    from PySide6.QtWidgets import QApplication
    from sketch_machine import board_links
    from sketch_machine.note_board import ImageItem, StrokeItem, _populate, board_for
    base, old = _setup(h)
    server = mcp_server.Server(h.w, port=0).start()
    board = None
    try:
        sc = _scene(h)
        pic = QImage(200, 100, QImage.Format_RGB32)
        pic.fill(QColor(200, 40, 40))
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        pic.save(buf, "PNG")
        data = bytes(buf.data())
        name = hashlib.sha1(data).hexdigest()[:16] + ".png"
        notes.asset_stored(sc.core, name, data)
        _project_board(h, {"items": [{"kind": "image", "x": 0, "y": 0, "scale": 1.0, "file": name,
                                      "caption": "Tank reference"}]})
        o, line = _first_line(sc)
        pts = read.points(o, line)
        h.frame(np.vstack([pts, [[0, 1, 0]]]))
        session = review.ReviewSession(h.w)
        on_line = h.scr(pts[2])
        pos = {"p": h.v.mapToGlobal(on_line)}
        session.cursor = lambda: pos["p"]
        folder = session.start()
        h.pump(0.3)
        assert session.mark() == 1, "mark at the tank (line)"
        board = board_for(h.v)
        board.open(h.v, _project(sc).id)
        h.pump(0.2)
        item = next(i for i in board.gscene.items() if isinstance(i, ImageItem))
        r = item.image_rect()
        at = item.mapToScene(QPointF(r.left() + 0.25 * r.width(), r.top() + 0.75 * r.height()))
        port = board.view.viewport()
        local = board.view.mapFromScene(at)
        pos["p"] = port.mapToGlobal(local)
        h.pump(0.1)
        _click(port, local)  # tool "Mark" is on
        h.pump(0.1)
        at2 = item.mapToScene(QPointF(r.left() + 0.7 * r.width(), r.top() + 0.3 * r.height()))
        local2 = board.view.mapFromScene(at2)
        pos["p"] = port.mapToGlobal(local2)
        h.pump(0.1)
        _click(port, local2)  # second click on the same picture
        h.pump(0.1)
        assert len(_project(sc).board["items"]) == 1, "the marking click moves and paints nothing on the board"
        t_end = session.elapsed()
        session.stop(transcribe=False)
        board.close_board()
        h.v.set_notes_mode(False)
        bm = [e for e in review.read_log(folder) if e["typ"] == "brettmarke"]
        assert len(bm) == 2 and bm[0]["n"] == 2 and bm[1]["n"] == 3 and bm[0]["datei"] == name, bm
        u, v = bm[0]["uv"]
        assert abs(u - 0.25) < 0.03 and abs(v - 0.75) < 0.03, f"spot in the image {u}, {v}"
        assert bm[0]["brett"] == _project(sc).id and os.path.isfile(os.path.join(folder, bm[0]["bild"]))
        with open(os.path.join(folder, review.TRANSCRIPT), "w", encoding="utf-8") as f:
            json.dump({"language": "de", "model": "test", "segments": [
                {"start": 0.0, "end": round(t_end, 2), "text": "Der Tank soll so aussehen wie hier."}]}, f)
        text = _call(h, server, "review_read")["content"][0]["text"]
        assert "BOARD MARK 2" in text and "Tank reference" in text and "project note" in text, text
        assert "Board marks by picture" in text and "marks 2 @" in text and ", 3 @" in text, text
        assert _call(h, server, "review_note", mark=2, text="x")["isError"], "board mark is not a t"

        def arrows(board_dict):
            g = QGraphicsScene()
            _populate(g, sc, board_dict)
            out = [l for l in (board_links.stroke_link(g, s) for s in g.items() if isinstance(s, StrokeItem)) if l]
            g.clear()
            return out

        n_assets = len(sc.core.objects[0].settings.get("assets") or {})
        r = _call(h, server, "review_note", mark=1, refs=[2], images=[0.2], title="Tank",
                  text="Tank\n- Form wie auf dem Referenzfoto")
        assert not r["isError"], r
        note = _notes(sc)[-1]
        imgs = [i for i in note.board["items"] if i["kind"] == "image"]
        assert len(imgs) == 2 and imgs[1]["file"] == name, imgs
        assert len(sc.core.objects[0].settings.get("assets") or {}) == n_assets + 1, "only the 3D image is new, the reference image already exists"
        assert len(_project(sc).board["items"]) == 1, "stays on the project note"
        assert len(arrows(note.board)) == 2, "arrow to each image"
        # two clicks on the same picture, each with its sentence: ONE copy, two texts, two arrows, no 3D view
        r = _call(h, server, "review_note", refs=[{"mark": 2, "text": "Kante unten"},
                                                  {"mark": 3, "text": "Luke oben"}],
                  title="Tank 2", text="Tank\n- Details")
        assert not r["isError"], r
        assert "2 click(s) -> 2 arrow(s) on 1 picture(s)" in r["content"][0]["text"], r
        note = _notes(sc)[-1]
        imgs = [i for i in note.board["items"] if i["kind"] == "image"]
        assert len(imgs) == 1 and imgs[0]["file"] == name, f"the picture once, no 3D view: {imgs}"
        texts = [i["text"] for i in note.board["items"] if i["kind"] == "text"]
        assert texts == ["Tank\n- Details", "Kante unten", "Luke oben"], texts
        assert len(arrows(note.board)) == 2, "one arrow per click"
        rects = [(i["x"], i["y"]) for i in note.board["items"] if i["kind"] == "text"]
        assert len(set(rects)) == 3, f"texts do not lie on top of each other: {rects}"
        # one statement clicked twice: ONE text with two arrows
        r = _call(h, server, "review_note", refs=[{"marks": [2, 3], "text": "Fenster verzerrt"}],
                  title="Fenster", text="Fenster\n- ungleich gross")
        assert not r["isError"], r
        note = _notes(sc)[-1]
        texts = [i["text"] for i in note.board["items"] if i["kind"] == "text"]
        assert texts == ["Fenster\n- ungleich gross", "Fenster verzerrt"], texts
        assert len(arrows(note.board)) == 2, "one text, an arrow to each spot"
        from sketch_machine.note_board import _distinct_spots
        near = _distinct_spots([("a", (0.5, 0.5)), ("a", (0.52, 0.51)), ("b", (0.5, 0.5)), ("a", (0.9, 0.1))])
        assert near == [("a", (0.5, 0.5)), ("b", (0.5, 0.5)), ("a", (0.9, 0.1))], near
        # clicks on a picture of the board itself: annotated where it lies, nothing copied
        r = _call(h, server, "review_note", note="project", refs=[{"mark": 2, "text": "Kante unten"}, 3],
                  text="Referenz-Notizen")
        assert not r["isError"], r
        items = _project(sc).board["items"]
        assert sum(1 for i in items if i["kind"] == "image") == 1, "no second copy on its own board"
        assert len(arrows(_project(sc).board)) == 2, "two arrows onto the picture where it lies"
    finally:
        if board is not None and board.isVisible():
            board.close_board()
        server.stop()
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def test_chat_sentence_in_the_language_of_mule(h: H):
    """"Send Review" puts a sentence for the chat on the clipboard – in English if Mule speaks English
    (otherwise Claude answers in German)."""
    from sketch_machine import i18n
    sender = review.ReviewSender(h.w, review.ReviewSession(h.w))
    old = i18n.LANG
    try:
        i18n.LANG = "en"
        assert sender.prompt("x/Hafen_2026") == "Review is ready: „Hafen_2026“ – please make drafts from it."
        i18n.LANG = "de"
        assert sender.prompt("x/Hafen_2026").startswith("Review ist da: „Hafen_2026“")
    finally:
        i18n.LANG = old


def test_arrow_follows_in_the_open_board(h: H):
    """Open board: dictated text with an arrow to the image; move the image – the arrow follows without further action
    (gscene.changed) and is stored that way in the note; a painted stroke stays where it is."""
    from PySide6.QtCore import QPointF
    from tests.test_notes import _png, _open_board, _close
    from sketch_machine.note_board import ArrowItem, ImageItem, StrokeItem, add_dictated_text
    note, board = _open_board(h)
    try:
        notes.asset_stored(h.sc.core, "ref.png", _png(200, 100))
        ka.done(h)
        board.gscene.clear()
        from sketch_machine.note_board import _populate
        _populate(board.gscene, h.v.scene, {"items": [
            {"kind": "image", "x": 0, "y": 0, "scale": 1.0, "file": "ref.png"},
            {"kind": "stroke", "pts": [[0, 300], [100, 300]], "w": [2, 2]}]})
        board.commit()
        add_dictated_text(h.v, note, "Ecke hier", [("ref.png", (0.75, 0.25))])
        h.pump(0.05)
        arrow = next(i for i in board.gscene.items() if isinstance(i, ArrowItem))
        img = next(i for i in board.gscene.items() if isinstance(i, ImageItem))
        drawn = next(i for i in board.gscene.items() if type(i) is StrokeItem)
        img.setPos(400, 600)
        h.pump(0.05)
        tip = arrow.pts[-1] + arrow.pos()
        assert abs(tip.x() - 550) < 0.5 and abs(tip.y() - 625) < 0.5, tip
        assert drawn.pts[0] == QPointF(0, 300), "painted stroke stays"
        board.commit()
        entry = next(e for e in note.board["items"] if e.get("arrow"))
        assert entry["pts"][-1] == [550.0, 625.0] and entry["arrow"] == {"to": "ref.png", "uv": [0.75, 0.25]}
    finally:
        _close(h, board)


def _active(h):
    """Key shortcuts of the window only fire in the active window (the test window lies off screen)."""
    from PySide6.QtWidgets import QApplication
    if not h.w.isActiveWindow():
        h.w.activateWindow()
        QApplication.setActiveWindow(h.w)
        h.pump(0.05)
    assert h.w.isActiveWindow()


def test_redo_of_a_draft_from_everywhere(h: H):
    """Felix' hand test 30.11.: a draft from review_note, Ctrl+Z takes it back – Ctrl+Shift+Z and Ctrl+Y bring it back,
    wherever the focus lies: in the viewport, in the panel that shows the draft (it becomes empty on undo, the focus
    leaves it), in the overlay board, in the toolbar. Undo and redo write no step of their own: afterwards the history
    is exactly as long as before, nothing that only reloads or shows cleared redo. Second part: the draft went into
    N1, whose large board is open while the toolbar has the focus – after Ctrl+Z the board shows N1 without the draft,
    and closing it writes nothing (an outdated board brought the undone draft back and cleared redo)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QToolButton
    from sketch_machine import brief
    from sketch_machine.note_board import board_for
    base, old = _setup(h)
    server = mcp_server.Server(h.w, port=0).start()
    board = board_for(h.v)
    try:
        sc = _scene(h)
        folder, line, t_mark = _record(h, sc)
        r = _call(h, server, "review_note", t=t_mark, text="Kante zu weich", title="Kante", quote="zu weich")
        assert not r["isError"], r
        draft = _notes(sc)[-1].id
        steps = len(sc.core._undo)
        h.v.set_notes_mode(True)
        h.v.ws.active_note = draft
        h.v._changed()
        h.pump(0.2)
        assert h.w.note_panel.note_id == draft, "the panel shows the draft"

        def press(mods, key=Qt.Key_Z):
            _active(h)
            QTest.keyClick(QApplication.focusWidget() or h.w, key, mods)
            h.pump(0.6)  # settle timers, ANSTOSS, panel reloads: everything that runs after the key
            return read.note(sc, draft) is not None

        toolbar_button = next(b for b in h.w.findChildren(QToolButton) if b.isVisible() and b.isEnabled())
        places = [("viewport", lambda: h.v), ("panel", lambda: h.w.note_panel.view),
                  ("overlay", lambda: (board.open(h.v, draft), board.view)[1]), ("toolbar", lambda: toolbar_button),
                  ("toolbar, overlay open", lambda: (board.open(h.v, draft), toolbar_button)[1])]
        for where, widget in places:
            for redo_key in ((Qt.ControlModifier | Qt.ShiftModifier, Qt.Key_Z), (Qt.ControlModifier, Qt.Key_Y)):
                _active(h)
                widget().setFocus()
                h.pump(0.1)
                assert not press(Qt.ControlModifier), f"{where}: Ctrl+Z takes the draft back"
                assert len(sc.core._redo) == 1, f"{where}: undo wrote nothing (redo is there)"
                assert not board.isVisible(), f"{where}: the large board of the undone draft is closed"
                assert press(*redo_key), f"{where}: redo {redo_key} brings the draft back"
                assert len(sc.core._undo) == steps and not sc.core._redo, f"{where}: no step of its own"
                h.v.ws.active_note = draft
                h.v._changed()
                h.pump(0.1)

        n1 = _notes(sc)[0]
        key = brief.index(sc)[1]["nid"][n1.id]
        items = lambda: len(read.note(sc, n1.id).board.get("items", []))
        before = items()
        r = _call(h, server, "review_note", t=t_mark, text="Kante zu weich", quote="zu weich", note=key)
        assert not r["isError"] and items() > before, r
        steps = len(sc.core._undo)
        board.open(h.v, n1.id)
        toolbar_button.setFocus()
        h.pump(0.1)
        press(Qt.ControlModifier)
        assert items() == before and len(sc.core._redo) == 1, "Ctrl+Z from the toolbar takes the draft out of N1"
        assert board.isVisible() and board.loaded == (read.note(sc, n1.id).board or {}), "the board shows the core"
        board.close_board()
        h.pump(0.6)
        assert items() == before and len(sc.core._redo) == 1, "closing the board wrote nothing"
        press(Qt.ControlModifier, Qt.Key_Y)
        assert items() > before and len(sc.core._undo) == steps and not sc.core._redo, "Ctrl+Y brings it back"
        # the rule itself: a board that only shows writes nothing, even if it lags behind the core (nobody told it)
        board.open(h.v, n1.id)
        h.pump(0.05)
        notes.set_values(sc.core, n1.id, board={})
        sc.core.step()  # (no _changed: the board does not learn of it)
        steps = len(sc.core._undo)
        board.close_board()
        assert len(sc.core._undo) == steps and items() == 0, "closing an outdated board wrote nothing"
    finally:
        if board.isVisible():
            board.close_board()
        h.v.set_notes_mode(False)
        server.stop()
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def _count(img, test):
    return sum(1 for x in range(0, img.width(), 2) for y in range(0, img.height(), 2) if test(img.pixelColor(x, y)))


_BLUE = lambda c: c.blue() > 160 and c.red() < 110 and c.green() < 150
_RED = lambda c: c.red() > 170 and c.green() < 90 and c.blue() < 90


def test_strokes_in_every_picture_and_the_drafts(h: H):
    """Felix 05.12. (reviews 144927/145916): strokes tell an improvement together – every picture shows all strokes still
    drawn at its moment (marks, a collected picture after a series and at the end, review_moment, the drafts' board
    pictures, the arrow on the stroke); review_read lists the collected pictures and what was taken back."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QImage
    base, old = _setup(h)
    server = mcp_server.Server(h.w, port=0).start()
    try:
        sc = _scene(h)
        o, line = _first_line(sc)
        pts = read.points(o, line)
        h.frame(np.vstack([pts, [[0, 1, 0]]]))
        session = review.ReviewSession(h.w)
        session.cursor = lambda: h.v.mapToGlobal(h.scr(pts[0]).toPoint() if hasattr(h.scr(pts[0]), "toPoint") else h.scr(pts[0]))
        folder = session.start()
        scr = [QPointF(h.scr(q)) for q in pts]
        below = [q + QPointF(0, 40) for q in scr]
        session.set_mark_color(review.MARK_COLORS[2][0])  # blue
        session.set_mark_width(6.0)
        h.pump(0.2)
        assert session.mark_stroke(h.v, 0, scr) == 1
        t1 = session.elapsed()
        h.pump(0.3)
        session.set_mark_color(review.MARK_COLORS[1][0])  # red
        assert session.mark_stroke(h.v, 0, below) == 2
        t2 = session.elapsed()
        pic = lambda n: QImage(os.path.join(folder, f"marke_{n}.jpg"))
        assert _count(pic(1), _BLUE) > 20 and _count(pic(1), _RED) < 5
        assert _count(pic(2), _BLUE) > 20 and _count(pic(2), _RED) > 20, "the second picture has the first stroke, too"
        assert session.mark(h.v, 0, scr[1].toPoint()) == 3
        assert _count(pic(3), _BLUE) > 20 and _count(pic(3), _RED) > 20, "a mark's picture shows the strokes"
        session._series_timer.timeout.emit()  # (a pause after the series)
        raw = review.read_log(folder, raw=True)
        sets = [e for e in raw if e["typ"] == "sammelbild"]
        assert len(sets) == 1 and sets[0]["striche"] == [1, 2] and sets[0]["grund"] == "serie", sets
        assert _count(QImage(os.path.join(folder, sets[0]["bild"])), _RED) > 20
        assert session.undo_mark() == 3 and session.undo_mark() == 2  # the red stroke taken back
        h.pump(0.3)
        t_back = session.elapsed()
        session.stop(transcribe=False)
        raw = review.read_log(folder, raw=True)
        assert [e["n"] for e in review.strokes_at(raw, t2)] == [1, 2] and [e["n"] for e in review.strokes_at(raw, t_back)] == [1]
        assert len([e for e in raw if e["typ"] == "sammelbild"]) == 1, "nothing new since: no second collected picture"
        with open(os.path.join(folder, review.TRANSCRIPT), "w", encoding="utf-8") as f:
            json.dump({"language": "de", "model": "test", "segments": [
                {"start": 0.0, "end": round(t_back, 2), "text": "Diese Kante soll weiter nach außen."}]}, f)
        text = _call(h, server, "review_read")["content"][0]["text"]
        assert "sammel_1.jpg" in text and "1 blue, 2 red" in text, text
        assert "Taken back" in text and "mark 2" in text and "(stroke, blue)" in text, text
        import base64
        moment = lambda t: QImage.fromData(base64.b64decode(
            _call(h, server, "review_moment", times=[t], detail=True)["content"][1]["data"]))
        both, after = moment(t2 + 0.05), moment(t_back + 0.05)
        assert _count(both, _BLUE) > 20 and _count(both, _RED) > 20, "review_moment: the strokes of that moment"
        assert _count(after, _BLUE) > 20 and _count(after, _RED) < 5, "taken back: gone afterwards"
        r = _call(h, server, "review_note", mark=1, text="Kante weiter nach außen", title="Kante")
        assert not r["isError"], r
        note = _notes(sc)[-1]
        imgs = [i for i in note.board["items"] if i["kind"] == "image"]
        assert len(imgs) == 1, "one picture, no clean duplicate"
        board_pic = QImage.fromData(read.board_image(sc, imgs[0]["file"]))
        assert _count(board_pic, _BLUE) > 10 and _count(board_pic, _RED) < 5, "the board picture: the stroke of then"
    finally:
        server.stop()
        _restore(old)
        shutil.rmtree(base, ignore_errors=True)


def test_sound_stays_in_step_with_the_log(h: H):
    """The harbor reviews lost 20–33 s of sound while Mule was busy (each stroke): the sound ran behind the log and
    sentences landed at the wrong marks. Sound that never arrived comes back as silence – in step with the clock."""
    import time as _t
    import wave
    path = os.path.join(tempfile.mkdtemp(), "ton.wav")

    class _IO:
        def __init__(self):
            self.chunks = []

        def readAll(self):
            return self.chunks.pop(0) if self.chunks else b""

    a = review.AudioWriter.__new__(review.AudioWriter)
    from PySide6.QtCore import QObject
    QObject.__init__(a)
    a.rate, a.channels, a.frames, a.padded = 16000, 1, 0, 0.0
    a._float = a._int32 = a._uint8 = False
    a._fh = open(path, "wb")
    a.wav = wave.open(a._fh, "wb")
    a.wav.setnchannels(1)
    a.wav.setsampwidth(2)
    a.wav.setframerate(16000)
    a.io = _IO()
    a._t0 = _t.perf_counter() - 3.0  # three seconds have passed …
    a.io.chunks.append(b"\x01\x00" * 16000)  # … one second of sound arrives (two were lost)
    a._read()
    assert abs(a.frames / 16000 - 3.0) < 0.1 and abs(a.padded - 2.0) < 0.1, (a.frames, a.padded)
    a._t0 = _t.perf_counter() - a.frames / 16000 - 0.1  # normal: just a little behind – nothing added
    a.io.chunks.append(b"\x01\x00" * 1600)
    before = a.padded
    a._read()
    assert a.padded == before
    a.wav.close()
    a._fh.close()
    with wave.open(path) as w:
        assert abs(w.getnframes() / 16000 - a.frames / 16000) < 1e-6


def test_review_tab_panels(h: H):
    """Felix 07.12.: in the Review tab the Live panel is on top (its switches at hand), the note board below it and the
    outliner a tab beside the note board; back in drawing the outliner is on top again, the note board below it."""
    from PySide6.QtWidgets import QDockWidget
    h.new_scene()
    w = h.w
    outliner = w.findChild(QDockWidget, "outliner_dock")
    w.review_tab_action.trigger()

    def settled(ok, seconds=3.0):  # (under load Qt lays the docks out a little later)
        end = time.monotonic() + seconds
        while not ok() and time.monotonic() < end:
            h.pump(0.05)
        return ok()
    assert settled(lambda: w.live_dock.isVisible() and w.note_dock.isVisible()
                   and w.live_dock.geometry().bottom() <= w.note_dock.geometry().top() + 2), "Live on top"
    assert w.live_dock.isVisible() and w.note_dock.isVisible(), "Live and note board are open"
    assert outliner in w.tabifiedDockWidgets(w.note_dock), "the outliner is a tab beside the note board"
    assert w.live_dock.geometry().bottom() <= w.note_dock.geometry().top() + 2, "Live on top, note board below"
    assert not w.note_dock.visibleRegion().isEmpty(), "the note board's tab is the one in front"
    w.draw_mode_action.trigger()
    settled(lambda: not w.tabifiedDockWidgets(outliner) and not w.live_dock.isVisible())
    assert not w.tabifiedDockWidgets(outliner) and outliner.isVisible(), "the outliner on its own again"
    assert not w.live_dock.isVisible(), "no live session: the Live panel goes"
    w.notes_mode_action.trigger()
    settled(lambda: w.note_dock.isVisible() and outliner.geometry().bottom() <= w.note_dock.geometry().top() + 2)
    assert w.note_dock.isVisible() and outliner.geometry().bottom() <= w.note_dock.geometry().top() + 2, \
        "Notes mode: the note board below the outliner as before"
    w.draw_mode_action.trigger()
    h.pump(0.1)
