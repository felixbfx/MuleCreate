"""Selection: click, double click, selection and undo (selecting is no undo step), speed of the double click on
surfaces."""
import time

import numpy as np

from sketch_machine.core import read
from tests import core_build as ka
from tests.harness import H, Qt, line


def _line(h, oid, pts, **more):
    """A line in the object oid -> core_build.Ref (reads the core on every access)."""
    return ka.Ref(h, oid, ka.line(h, oid, pts, **more))


def _three_lines(h: H):
    oid = ka.object(h)
    plane = read.planes(h.sc.core)[0].id
    out = [_line(h, oid, line([k, 0, 0], [k, 0, 2], 10), plane=plane) for k in range(3)]
    ka.done(h)
    h.camera([1, 0, 1], 6, [0, 1, 0.01])
    return out


def _edge_ids(h: H):
    return sorted(r[2] for r in h.v.edge_selection)


def test_click_and_shift_click(h: H):
    lines = _three_lines(h)
    h.edit_mode("edge")
    h.click(h.scr(lines[0].points[5]))
    assert _edge_ids(h) == [lines[0].id], _edge_ids(h)
    h.click(h.scr(lines[1].points[5]), Qt.ShiftModifier)
    assert _edge_ids(h) == sorted([lines[0].id, lines[1].id])
    h.click(h.scr(lines[0].points[5]), Qt.ControlModifier)
    assert _edge_ids(h) == [lines[1].id]


def test_undo_of_an_operation_brings_the_line_back(h: H):
    """Delete a selected line, Ctrl+Z: the line is back. The selection is operating state, not part of the history
    (decision 4c: no undo step, also not restored with an operation)."""
    lines = _three_lines(h)
    h.edit_mode("edge")
    h.click(h.scr(lines[1].points[5]))
    assert _edge_ids(h) == [lines[1].id]
    h.key(Qt.Key_Delete)
    assert len(h.curves()) == 2 and not h.v.edge_selection
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert len(h.curves()) == 3 and read.line(h.sc.core, lines[1].id) is not None
    assert all(read.line(h.sc.core, r[2]) is not None for r in h.v.edge_selection), "no stale selection"


def test_selection_in_undo(h: H):
    """A selection change is its own light entry in the undo history: Ctrl+Z / Ctrl+Shift+Z bring the selection back;
    the scene is not written."""
    lines = _three_lines(h)
    h.edit_mode("edge")
    h.click(h.scr(lines[0].points[5]))
    a = _edge_ids(h)
    core = h.sc.core
    rev = core.rev
    from sketch_machine.core import history
    old, history.MERGE = history.MERGE, 0.0  # two separate clicks (the test clicks faster than a hand)
    try:
        h.click(h.scr(lines[1].points[5]), Qt.ShiftModifier)
    finally:
        history.MERGE = old
    b = _edge_ids(h)
    assert b != a
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert _edge_ids(h) == a, "undo goes back to the first click, no scene step needed"
    h.key(Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
    assert _edge_ids(h) == b, "redo restores the selection"
    assert core.rev == rev, "the scene was not written"


def test_selection_undo_merges_and_keeps_redo(h: H):
    from sketch_machine.core.history import Pick
    lines = _three_lines(h)
    h.edit_mode("edge")
    h.click(h.scr(lines[0].points[5]))
    core = h.sc.core
    steps = len(core._undo)
    for k in range(60):
        h.click(h.scr(lines[k % 3].points[5]))
    assert len(core._undo) <= steps + 1 and isinstance(core._undo[-1], Pick), "clicking through is one entry"
    h.key(Qt.Key_Delete)  # scene step
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert len(h.curves()) == 3 and core._redo
    h.click(h.scr(lines[0].points[5]))
    assert core._redo, "a new selection does not discard redo"
    h.key(Qt.Key_Z, Qt.ControlModifier)  # the selection
    h.key(Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)  # selection again
    h.key(Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)  # the delete
    assert len(h.curves()) == 2


def test_selection_undo_drops_deleted_objects(h: H):
    lines = _three_lines(h)
    h.edit_mode("edge")
    h.click(h.scr(lines[1].points[5]))
    h.key(Qt.Key_Delete)  # scene step: the selection is empty
    h.click(h.scr(lines[0].points[5]))  # pick entry
    h.key(Qt.Key_Z, Qt.ControlModifier)  # back to the empty selection
    h.key(Qt.Key_Z, Qt.ControlModifier)  # delete undone
    h.key(Qt.Key_Z, Qt.ControlModifier)  # the first pick: selection empty before it
    h.key(Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
    assert all(read.line(h.sc.core, r[2]) is not None for r in h.v.edge_selection)
    # a selection pointing at lines that no longer exist is cut down to the existing ones
    h.v._pick_apply((tuple(h.v.selection), (("line", 1, 99999),), (), ()))
    h.v._changed()
    assert not h.v.edge_selection


def test_double_click_on_surface_fast(h: H):
    """Curve surface with a dense net, plus a lot of bound net of a neighboring surface nearby (as in the
    Skyscraper, where a double click took 59 s)."""
    oid = ka.object(h)
    t = np.linspace(0, 1, 16)
    sides = [np.stack([t * 4, 0.6 * np.sin(t * np.pi), t * 0], 1),
             np.stack([np.full_like(t, 4), 0.6 * np.sin(t * np.pi), t * 4], 1),
             np.stack([4 - t * 4, 0.6 * np.sin(t * np.pi), np.full_like(t, 4)], 1),
             np.stack([t * 0, 0.6 * np.sin(t * np.pi), 4 - t * 4], 1)]
    lids = [ka.line(h, oid, sd) for sd in sides]
    ka.done(h)
    h.v.set_select_mode(True)
    h.v.ws.component = "edge"
    h.v.edge_selection = [("line", oid, i) for i in lids]
    patch = h.v.do_patch()
    ka.fill_surface(h, oid, lids)
    ka.done(h)
    o, fl = read.find(h.sc.core, patch)
    verts = np.asarray(read.net_world(o, fl)[0])
    h.frame(verts, back=[0.2, 0.9, 0.3])
    h.edit_mode("face")
    centre = verts[np.argmin(np.linalg.norm(verts - verts.mean(axis=0), axis=1))]
    t0 = time.perf_counter()
    h.v.select_loop(h.scrf(centre), "replace")
    dt = time.perf_counter() - t0
    assert dt < 1.0, f"double click took {dt:.2f} s"
    return f"{dt * 1000:.0f} ms"


def _ids(h: H):
    return {r[2] for r in h.v.edge_selection} | {r[2] for r in h.v.seg_selection}


def test_l_shift_l_only_via_point_ids(h: H):
    """L: connected within the own object; never through the transform – an end that is only just beside a line on the screen
    (a gap) does not count (before: 12 px screen proximity). Shift+L used to reach across object boundaries; with the
    object islands there is no connection there any more – the line of another object at the same location does not come along."""
    a = ka.object(h)
    square = [([0, 0, 0], [1, 0, 0]), ([1, 0, 0], [1, 0, 1]), ([1, 0, 1], [0, 0, 1]), ([0, 0, 1], [0, 0, 0])]
    own = [_line(h, a, line(p, q, 8)) for p, q in square]
    b = ka.object(h)
    other = _line(h, b, line([1, 0, 1], [2, 0, 2], 8))  # other object, connected at the corner
    near = _line(h, ka.object(h), line([1.01, 0, 0], [2, 0, -1], 8))  # gap: only nearby
    ka.done(h)
    h.camera([1, 0, 0.5], 12, [0.0, 1.0, 0.02])  # far away: the gap is < 12 px on the screen
    h.edit_mode("edge")
    start = ("line", a, own[0].id)
    h.v.edge_selection = [start]
    h.v.select_linked("object")
    assert _ids(h) == {c.id for c in own}, "L: exactly its own connected square"
    h.v.edge_selection = [start]
    h.v.select_linked("all")
    assert _ids(h) == {c.id for c in own}, "Shift+L: the line in the other object lies only at the corner, it is not connected"
    assert near.id not in _ids(h) and other.id not in _ids(h)


def test_ctrl_l_loop_by_net_flow(h: H):
    """Ctrl+L: straight on at crossings (4 edges), ends at T-junctions (3)."""
    st = ka.object(h)
    row = [_line(h, st, line([x, 0, 1], [x + 1, 0, 1], 8)) for x in range(3)]
    for x in range(4):  # vertical lines in two pieces, butting against the row
        for z0, z1 in ((0, 1), (1, 2)):
            ka.line(h, st, line([x, 0, z0], [x, 0, z1], 8))
    ka.done(h)
    h.edit_mode("edge")
    h.v.edge_selection = [("line", st, row[1].id)]
    h.key(Qt.Key_L, Qt.ControlModifier)  # via the keyboard like the artist (used to do nothing)
    assert _ids(h) == {c.id for c in row}, f"loop: the whole row, nothing vertical ({len(_ids(h))} lines)"


def test_double_click_loop_without_screen_proximity(h: H):
    """Double-click loop takes only truly connected lines: an open square with a gap that is smaller than
    12 px on the screen gives no loop across the gap."""
    st = ka.object(h)
    pts = [[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1], [0, 0, 0.01]]
    lines = [_line(h, st, line(p, q, 8)) for p, q in zip(pts[:-1], pts[1:])]
    ka.done(h)
    h.camera([0.5, 0, 0.5], 12, [0.0, 1.0, 0.02])
    h.edit_mode("edge")
    first = lines[-4]
    h.v.select_loop(h.scrf(first.points[4]), "replace")
    assert _ids(h) == {first.id}, f"no loop across the gap ({len(_ids(h))} lines selected)"


def test_double_click_surface_marks_stroke_object_in_outliner(h: H):
    """Edit, edge mode: double click on a surface selects its lines – the outliner then marks the stroke object
    they belong to."""
    from sketch_machine.outliner import ID_ROLE
    from PySide6.QtWidgets import QTreeWidgetItemIterator
    st = ka.object(h)
    pts = [[0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2], [0, 0, 0]]
    lines = [_line(h, st, line(p, q, 8)) for p, q in zip(pts[:-1], pts[1:])]
    ka.done(h)
    h.v.edge_selection = [("line", st, c.id) for c in lines]
    h.v.do_patch()
    h.v._changed()
    h.camera([1, 0, 1], 5, [0.1, 1.0, 0.1])
    h.edit_mode("edge")
    h.dclick(h.scr([1.0, 0.0, 1.0]))
    h.pump(0.05)
    assert {r[2] for r in h.v.edge_selection} == {c.id for c in lines}, "the four border lines selected"
    marked = set()
    it = QTreeWidgetItemIterator(h.w.outliner)
    while it.value() is not None:
        if it.value().isSelected():
            marked.add(it.value().data(0, ID_ROLE))
        it += 1
    assert st in marked, "outliner marks the stroke object of the selected lines"
