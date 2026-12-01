"""Open note boards and the scene (review G5): the backup reads what a board shows without committing it – no undo
step mid-word, no rebuild of the display (B2); undo/redo of the window first commits the open boards (otherwise the
next commit would write over what was undone); closing the window ends a running gesture before the boards are
committed (their step stays the gesture's own)."""
import os
import tempfile

from PySide6.QtCore import QPointF
from PySide6.QtTest import QTest

from tests.harness import H


def _texts(h, nid):
    from sketch_machine.core import read
    note = read.note(h.sc, nid)
    if note is None:
        return []
    return [it.get("text") for it in (note.board or {}).get("items", []) if it.get("kind") == "text"]


def test_backup_reads_the_boards_without_committing(h: H):
    """Typing "Hal" on the board, the backup timer fires: the backup holds "Hal", the scene does not, no undo step
    is added, the display is not rebuilt, the text stays in editing."""
    from tests.test_notes import _open_board
    from sketch_machine import backup, scenefile
    from sketch_machine.core import file, read
    note, board = _open_board(h)
    core = h.sc.core
    h.sc.path = os.path.join(tempfile.mkdtemp(prefix="mule_backup_"), "scene.mule")
    try:
        board.add_text(QPointF(0, 200), edit=True)
        QTest.keyClicks(board.view, "Hal")
        steps, rev = len(core._undo), core.rev
        rebuilt = []
        real_changed = h.v._changed
        h.v._changed = lambda *a, **k: rebuilt.append(1) or real_changed(*a, **k)
        try:
            for wait in (False, True):
                h.w._backup_hash = None
                h.w.auto_backup(wait=wait)
                h.pump(0.3)
                scenefile.WRITER.wait()
                h.pump(0.5)
        finally:
            del h.v._changed
        assert len(core._undo) == steps and core.rev == rev, "the backup wrote into the scene"
        assert not rebuilt, "the backup rebuilt the display"
        assert board.view.editing(), "the text is no longer in editing"
        assert "Hal" not in _texts(h, note.id)
        found = backup.backups(h.sc.location)
        assert found, "no backup written"
        copy, _data = file.open_scene(found[0])
        texts = [it.get("text") for it in (read.note(copy, note.id).board or {}).get("items", [])]
        assert "Hal" in texts, texts
        QTest.keyClicks(board.view, "lo")
        board.commit()
        assert len(core._undo) == steps + 1
        board.undo()
        assert "Hal" not in _texts(h, note.id) and "Hallo" not in _texts(h, note.id), "undo cut the word"
    finally:
        board.close_board()


def test_window_undo_commits_the_open_boards_first(h: H):
    """A board with a change not committed yet (here: a text block written without focus), undo from the Edit menu
    while the viewport has the focus: the change is committed first and is what undo takes back; redo brings it."""
    from tests.test_notes import _open_board
    note, board = _open_board(h)
    try:
        block = board.add_text(QPointF(0, 200))
        block.setPlainText("Hal")
        assert board.edited()
        h.v.setFocus()
        h.pump(0.05)
        h.w.history()
        assert "Hal" not in _texts(h, note.id) and not board.edited(), "undo did not take back the board change"
        h.w.history(redo=True)
        assert "Hal" in _texts(h, note.id), "redo lost the board change"
    finally:
        board.close_board()


def test_close_ends_the_gesture_before_committing_the_boards(h: H):
    """Closing the window mid-drag with a changed board: the drag ends taken over as its own undo step, the board
    change is a step of its own after it (before, the board's commit closed the drag's open step)."""
    from tests.test_gesture_end import _half_drag, _scene
    from tests.test_notes import _new_note
    from sketch_machine.note_board import board_for
    oid, target = _scene(h)
    core = h.sc.core
    nid = _new_note(h, "Seat", [0.0, 0.8, 0.0]).id
    board = board_for(h.v)
    board.open(h.v, nid)
    h.pump(0.05)
    try:
        block = board.add_text(QPointF(0, 200))
        block.setPlainText("Hal")
        h.v.setFocus()
        h.pump(0.05)
        steps = len(core._undo)
        _half_drag(h, target)
        moved = core.objects[oid].transform
        h.w._confirm_discard = lambda: False  # (the window stays open)
        h.w.close()
        assert h.v._mode is None and not core.open, "the drag still runs"
        assert len(core._undo) == steps + 2, "drag and board change are not two steps"
        assert "Hal" in _texts(h, nid)
        h.v.undo()
        assert "Hal" not in _texts(h, nid) and core.objects[oid].transform is moved, "undo took more than the board"
    finally:
        del h.w._confirm_discard
        board.close_board()
