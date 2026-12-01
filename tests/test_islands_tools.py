"""Object islands in operation (on the core): drawing and painting on the surface of another object, surfaces from lines
of two objects, Ctrl+G. From the third review of 12.11. (F1–F3, R1): the normal case is "object B active,
drawing on a surface of A" – switching the canvas does not change the active object. A surface
hangs only on lines of its object: foreign edge lines are duplicated into its object (decision 24.11.)."""
import numpy as np

from sketch_machine.core import read, draw
from sketch_machine.core import tool as wz
from tests import core_build as ka
from tests.harness import H, Qt, line


def _quad(h, oid, x0, z0, size=2.0):
    """Square of four lines with a curve surface in the object -> (line ids, surface id)."""
    pts = [[x0, 0, z0], [x0 + size, 0, z0], [x0 + size, 0, z0 + size], [x0, 0, z0 + size], [x0, 0, z0]]
    lids = [ka.line(h, oid, line(p, q, 8)) for p, q in zip(pts[:-1], pts[1:])]
    fid = ka.curve_surface(h, oid, lids)
    ka.done(h)
    return lids, fid


def _a_with_surface_b_active(h):
    """Object A with a curve surface (2 × 2 on the floor), object B with a line next to it – B is active, drawing
    is on the surface of A. -> (a, b, edge lines of A, surface)"""
    h.new_scene()
    a, b = ka.object(h, "A"), ka.object(h, "B")
    lines, face = _quad(h, a, 0, 0)
    ka.line(h, b, line([5, 0, 0], [6, 0, 0], 6))
    ka.done(h)
    h.v.selection, h.v.edge_selection = [], []
    h.v._changed()
    h.draw_mode()
    h.frame([[0, 0, 0], [2, 0, 2]], back=(0.01, 1, 0.01), margin=1.6)
    sc = h.sc
    sc.active_surface = face
    sc.active_object = b
    h.v._changed()
    assert read.find(sc.core, face)[0].id == a and sc.active_object == b
    return a, b, lines, face


def _o(h, oid):
    return h.sc.core.objects[oid]


def _paint(h, oid):
    return list(_o(h, oid).paint)


def _brush(h, drags):
    h.key(Qt.Key_S)
    try:
        h.v.set_draw_tool("brush")
        h.v.ws.pen_world = 0.1
        for z in drags:
            h.stroke_world(z)
    finally:
        h.v.set_draw_tool("pen")
        if h.v.ws.paint_mode:
            h.key(Qt.Key_S)


def test_painting_on_backdrop_belongs_the_object_the_surface(h: H):
    """B active, A is not edited: a paint stroke on the surface of A lies in A, on the surface (it follows it) –
    paint always follows the surface under the brush (Felix 30.11.; until then the backdrop took no colour,
    Felix 15.11.). The active object stays, the stroke is one undo step."""
    a, b, lines, face = _a_with_surface_b_active(h)
    assert draw.backdrop(h.sc.core, face, h.v._active_strokes())
    steps = len(h.sc.core._undo)
    _brush(h, [[[0.4, 0, 1.0], [1.6, 0, 1.0]]])
    paint = _paint(h, a)
    assert len(paint) == 1 and paint[0].on_surface is not None and paint[0].on_surface[0] == face, "not on the surface of A"
    assert not _paint(h, b), "paint lies in the active object instead of the surface's object"
    assert h.sc.active_object == b and len(h.sc.core._undo) == steps + 1
    h.v.undo()
    assert not _paint(h, a) and not _paint(h, b)


def _a_and_c_side_by_side_b_active(h):
    """As _a_with_surface_b_active, plus object C with a surface directly right of that of A (shared edge at
    x = 2). A is edited too, C is backdrop. -> (a, b, c, surface of A, surface of C)"""
    a, b, lines, face_a = _a_with_surface_b_active(h)
    c = ka.object(h, "C")
    _lines_c, face_c = _quad(h, c, 2, 0)
    h.sc.active_object = b
    h.v.selection = [a]
    h.frame([[0, 0, 0], [4, 0, 2]], back=(0.01, 1, 0.01), margin=1.4)
    h.v._changed()
    edited = h.v._active_strokes()
    assert a in edited and c not in edited and draw.backdrop(h.sc.core, face_c, edited)
    return a, b, c, face_a, face_c


def test_paint_stroke_over_the_border_on_backdrop_becomes_split(h: H):
    """A paint stroke from the surface of A across the shared edge onto the surface of C (backdrop) – in single mode
    (canvas is that of A, the stroke continues onto the neighboring surface) and in multi mode: two pieces, each
    on its surface in its object, nothing in the active B; the whole stroke is ONE undo step (Felix 30.11.)."""
    for multi in (False, True):
        a, b, c, face_a, face_c = _a_and_c_side_by_side_b_active(h)
        h.sc.active_surface = face_a
        if multi:
            h.v.set_multi_mode(True)
            h.sc.multi_ids = [face_a, face_c]
        try:
            steps = len(h.sc.core._undo)
            _brush(h, [[[x, 0, 1.0] for x in np.linspace(0.4, 3.6, 12)]])
            how = "Multimodus" if multi else "Einzelmodus"
            pa, pc = _paint(h, a), _paint(h, c)
            assert len(pa) == 1 and pa[0].on_surface is not None and pa[0].on_surface[0] == face_a, f"{how}: piece on A {pa}"
            assert len(pc) == 1 and pc[0].on_surface is not None and pc[0].on_surface[0] == face_c, f"{how}: piece on C {pc}"
            assert not _paint(h, b), f"{how}: paint in the active object"
            assert len(h.sc.core._undo) == steps + 1, f"{how}: more than one undo step"
            h.v.undo()
            assert not _paint(h, a) and not _paint(h, c), f"{how}: Ctrl+Z does not take back the whole stroke"
        finally:
            if multi:
                h.v.set_multi_mode(False)


def test_line_on_backdrop_floats(h: H):
    """B active, A is not edited: a stroke across the surface of A lies in B, does not hang on the surface
    and not on its edge lines; the lines of A get no node. If the surface deforms, it stays."""
    from sketch_machine.core import move
    a, b, lines, face = _a_with_surface_b_active(h)
    n_b, geo_a = len(_o(h, b).geo.lines), _o(h, a).geo
    h.stroke_world([[0.4, 0, 1.0], [1.6, 0, 1.0]])
    h.stroke_world([[-0.3, 0, 0.5], [2.3, 0, 0.5]])
    new = list(_o(h, b).geo.lines[n_b:])
    assert len(new) >= 2 and _o(h, a).geo is geo_a, f"{len(new)} new in B; A was written"
    assert all(ln.on_surface is None for ln in new), "the line hangs on the backdrop's surface"
    assert h.sc.active_object == b
    before = [_o(h, b).world()[ln.idx].copy() for ln in new]
    core = h.sc.core
    core.write(a, geo=move.lines_dragged(_o(h, a).geo, [lines[0]], push=np.array([0, 0.5, 0.0])))
    ka.done(h)
    assert all(np.allclose(_o(h, b).world()[ln.idx], q) for ln, q in zip(new, before)), "floating line went along"


def test_paint_stroke_on_foreign_surface_and_undo(h: H):
    a, b, lines, face = _a_with_surface_b_active(h)
    h.v.selection = [a]  # A is edited too (outliner, Shift click): no backdrop
    assert not draw.backdrop(h.sc.core, face, h.v._active_strokes())
    _brush(h, [[[0.4, 0, z], [1.6, 0, z]] for z in (0.5, 1.0, 1.5)])
    paint = _paint(h, a)
    assert len(paint) == 3 and all(s.on_surface is not None and s.on_surface[0] == face for s in paint), "paint on the surface"
    assert not _paint(h, b), "paint lies in the object of its surface"
    assert h.sc.active_object == b, "the active object stays"
    for left in (2, 1, 0):
        h.v.undo()
        assert len(_paint(h, a)) == left, f"Ctrl+Z does not take back the paint stroke ({left} expected)"
    h.v.redo()
    assert len(_paint(h, a)) == 1 and not _paint(h, b), "redo puts it back into the surface's object"


def test_line_on_foreign_surface_is_there_connected(h: H):
    """Stroke across the surface of A, from edge to edge, while B is active (A is edited too): it lies in
    A and hangs on both edge lines (shared point) – like a stroke drawn with A active."""
    a, b, lines, face = _a_with_surface_b_active(h)
    h.v.selection = [a]
    n_a, n_b = len(_o(h, a).geo.lines), len(_o(h, b).geo.lines)
    h.stroke_world([[-0.3, 0, 1.0], [2.3, 0, 1.0]])
    o = _o(h, a)
    new = [ln for ln in o.geo.lines if ln.id not in lines][n_a - len(lines):]
    assert new and len(_o(h, b).geo.lines) == n_b, f"the stroke does not lie in A ({len(new)} new in A)"
    assert h.sc.active_object == b
    border = {int(z) for lid in lines for z in o.geo.line(lid).idx}
    mine = {int(z) for ln in new for z in ln.idx}
    assert len(border & mine) >= 2, f"connected to the edge at {len(border & mine)} places instead of 2"


def _three_and_a(h, fourth):
    """Three edge lines in A, the fourth (points fourth) in B -> (a, b, lines of A, the fourth)."""
    h.new_scene()
    a, b = ka.object(h, "A"), ka.object(h, "B")
    q = [[0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2]]
    three = [ka.line(h, a, line(q[i], q[j], 8)) for i, j in ((0, 1), (1, 2), (2, 3))]
    v = ka.line(h, b, fourth)
    ka.done(h)
    h.edit_mode("edge")
    h.v.edge_selection = [("line", a, i) for i in three] + [("line", b, v)]
    h.v._changed()
    return a, b, three, v


def _connected_all_around(o, fl):
    """The outline is closed: at each end of each edge line exactly one other hangs (the same row)."""
    border = [i for e in fl.border for i in (e if isinstance(e, tuple) else (e,))]
    ends = {}
    for lid in border:
        ln = o.geo.line(lid)
        for z in (int(ln.idx[0]), int(ln.idx[-1])):
            ends.setdefault(z, set()).add(lid)
    return len(border) >= 4 and all(len(x) == 2 for x in ends.values()) and len(ends) == len(border)


def test_surface_from_lines_pair_objects_is_after_a_connected_object(h: H):
    """Alt+F with three edge lines in A and the fourth in B: the surface lies in A, the fourth line is duplicated in A
    (remembers its origin) and hangs there on both neighbors; B keeps its original."""
    a, b, three, v = _three_and_a(h, line([0, 0, 2], [0, 0, 0], 8))
    h.v.do_patch()
    o = _o(h, a)
    assert len(o.surfaces) == 1 and not _o(h, b).surfaces
    fl = o.surfaces[0]
    copy = [i for i in kf_border(fl) if i not in three]
    assert len(copy) == 1 and o.geo.line(copy[0]).data.get(wz.ORIGIN) == (b, v), "the fourth is a copy from B"
    assert _connected_all_around(o, fl), "the copy does not hang on both neighbors"
    assert _o(h, b).geo.line(v) is not None, "the original stays in B"


def kf_border(fl):
    return [i for e in fl.border for i in (e if isinstance(e, tuple) else (e,))]


def test_surface_with_gap_over_two_objects(h: H):
    """Three edge lines in A, the fourth in B with gaps at both ends: the line is duplicated in A, then
    the gap rule closes (here: bridges, the gap is larger than 2 % of the shorter line) – in the end connected
    all around (review 12.11.: before, the gap rule deformed the ends without them being connectable)."""
    a, b, three, v = _three_and_a(h, line([0, 0, 1.95], [0, 0, 0.05], 8))
    h.v.do_surface()
    o = _o(h, a)
    assert len(o.surfaces) == 1
    assert _connected_all_around(o, o.surfaces[0]), "the gaps did not become shared points"


def test_strg_g_line_in_two_surfaces_holds_both(h: H):
    """Two surfaces share an edge line; all lines of the first are selected. The shared line also belongs to the
    second (only partly selected) – so everything stays, no empty object is created."""
    h.new_scene()
    a = ka.object(h)
    l1, f1 = _quad(h, a, 0, 0)
    o = _o(h, a)
    middle = next(lid for lid in l1 if np.allclose(o.world()[o.geo.line(lid).idx][:, 0], 2.0))
    new = [ka.line(h, a, line(p, q, 8)) for p, q in (([2, 0, 0], [4, 0, 0]), ([4, 0, 0], [4, 0, 2]), ([4, 0, 2], [2, 0, 2]))]
    f2 = ka.curve_surface(h, a, new + [middle])
    ka.done(h)
    n = len(read.line_objects(h.sc.core))
    h.edit_mode("edge")
    h.v.edge_selection = [("line", a, i) for i in l1]
    h.v.group_selection()
    assert len(read.line_objects(h.sc.core)) == n, "a new (empty) object was created"
    o = _o(h, a)
    assert all(o.geo.line(i) is not None for i in l1) and {f.id for f in o.surfaces} == {f1, f2}


def test_paint_layer_per_object_eye_and_delete(h: H):
    """Paint belongs to the object of its surface and has a row of its own there with its own eye (Felix 11./15.11.):
    hiding takes only the paint strokes out of the image, the lines stay; undo, save/open, delete."""
    from PySide6.QtWidgets import QTreeWidgetItemIterator
    from sketch_machine import outliner as ol
    h.new_scene()
    a = ka.object(h)
    lines, face = _quad(h, a, 0, 0)
    h.v.selection, h.v.edge_selection = [], []
    h.draw_mode()
    h.frame([[0, 0, 0], [2, 0, 2]], back=(0.01, 1, 0.01), margin=1.6)
    h.sc.active_surface = face
    h.sc.active_object = a
    h.v._changed()
    _brush(h, [[[0.4, 0, z], [1.6, 0, z]] for z in (0.5, 1.0)])
    assert len(_paint(h, a)) == 2
    shown = lambda: [t for _o_, t in h.v._shown_lines(include_paint=True) if read.is_paint(t)]
    assert len(shown()) == 2
    h.w.outliner.rebuild()
    rows = []
    it = QTreeWidgetItemIterator(h.w.outliner)
    while it.value():
        if it.value().data(0, ol.PAINT_ROLE) == a:
            rows.append(it.value())
        it += 1
    assert len(rows) == 1, "no \"Paint\" row under the object"
    h.w.outliner._on_clicked(rows[0], ol.EYE)
    assert _o(h, a).settings.get("paint_hidden") and not shown() and len(h.v._shown_lines()) == len(lines)
    h.grab()  # (check modes of the display run along)
    assert ka.reopened(h.sc).core.objects[a].settings.get("paint_hidden"), "is in the file"
    h.v.undo()
    assert not _o(h, a).settings.get("paint_hidden") and len(shown()) == 2
    h.v.delete_paint(a)
    assert not _paint(h, a) and len(_o(h, a).geo.lines) == len(lines)
    h.v.undo()
    assert len(_paint(h, a)) == 2


def test_stroke_end_snaps_not_at_backdrop(h: H):
    """Review 23.11., F1: with "only edited objects" a stroke end does not jump onto a point of the
    backdrop that lies just beside it on release; with the backdrop switched on it takes over its location – without connection (another
    object: it cannot share a point with it)."""
    h.new_scene()
    a, b = ka.object(h, "A"), ka.object(h, "B")
    foreign = ka.line(h, a, line([1.0, 0, 0], [1.0, 0, 2], 8))
    ka.done(h)
    h.sc.active_object = b
    h.v.selection, h.v.edge_selection = [], []
    h.v._changed()
    h.draw_mode()
    h.frame([[-1, 0, -1], [3, 0, 3]], back=(0.01, 1, 0.01), margin=1.2)
    off = 0.02
    assert a not in h.v._active_strokes()
    fa = _o(h, a).world()[_o(h, a).geo.line(foreign).idx]
    h.stroke_world([[-0.5, 0, 1.0], [1.0 - off, 0, 0.0 + off]])
    ob = _o(h, b)
    mine = ob.world()[ob.geo.lines[-1].idx]
    assert np.linalg.norm(mine[-1] - fa[0]) > 1e-6, "end jumped onto the backdrop's point"
    h.v.set_snap_backdrop(True)
    try:
        h.stroke_world([[-0.5, 0, 2.5], [1.0 - off, 0, 2.0 + off]])
        ob = _o(h, b)
        second = ob.world()[ob.geo.lines[-1].idx]
        assert np.linalg.norm(second[-1] - fa[-1]) < 1e-6, "with backdrop: location not taken over"
        assert len(_o(h, a).geo.lines) == 1, "the backdrop was written"
    finally:
        h.v.set_snap_backdrop(False)


def test_eraser_lets_lines_the_backdrop_stand(h: H):
    """B active, A is not edited: the eraser cuts no line of A (Felix 23.11.: "it should be clear,
    we work on the active object"). If A is edited too, it works. Colouring follows the surface since 30.11.
    also on the backdrop (test_tint_on_backdrop); here only the edited A is coloured."""
    a, b, lines, face = _a_with_surface_b_active(h)

    def length():
        o = _o(h, a)
        w = o.world()
        return sum(float(np.linalg.norm(np.diff(w[ln.idx], axis=0), axis=1).sum()) for ln in o.geo.lines)
    before, n = length(), len(_o(h, a).geo.lines)
    across = [[1.0, 0, z] for z in np.linspace(-0.3, 0.3, 6)]  # across the edge line z = 0 of A
    tint = lambda: read.find(h.sc.core, face)[1].settings.get("tint")
    try:
        h.v.set_draw_tool("eraser")
        h.stroke_world(across)
        assert len(_o(h, a).geo.lines) == n and abs(length() - before) < 1e-9, "backdrop was erased"
        h.v.set_draw_tool("pen")
        assert tint() is None
        h.v.selection = [a]  # A is edited too: no backdrop any more
        h.v._changed()
        assert not draw.backdrop(h.sc.core, face, h.v._active_strokes())
        h.v.colorize_surfaces()
        assert tint() is not None, "edited surface cannot be coloured"
        h.v.set_draw_tool("eraser")
        h.stroke_world(across)
        assert length() < before - 0.05, "edited object cannot be erased"
    finally:
        h.v.set_draw_tool("pen")


def test_eraser_on_painting_the_backdrop(h: H):
    """B active, A is not edited: the eraser erases paint on the surface of A (it follows the surface and
    does not change the shape – Felix 30.11.); the lines of A stay. A drag is one undo step."""
    a, b, lines, face = _a_with_surface_b_active(h)
    _brush(h, [[[0.4, 0, 1.0], [1.6, 0, 1.0]]])
    assert len(_paint(h, a)) == 1
    geo_a, steps = _o(h, a).geo, len(h.sc.core._undo)
    try:
        h.v.set_draw_tool("eraser")
        h.stroke_world([[1.0, 0, z] for z in np.linspace(0.7, 1.3, 6)])  # across the paint stroke, far away from the edge
    finally:
        h.v.set_draw_tool("pen")
    assert len(_paint(h, a)) == 2, f"backdrop paint not erased ({len(_paint(h, a))} pieces)"
    assert _o(h, a).geo is geo_a, "backdrop lines were touched"
    assert len(h.sc.core._undo) == steps + 1
    h.v.undo()
    assert len(_paint(h, a)) == 1


def test_tint_on_backdrop(h: H):
    """B active, the canvas belongs to A (backdrop): F colours it, Shift+F takes the colouring back – colouring
    does not change the shape and follows the surface like paint (Felix 30.11.). One undo step each."""
    a, b, lines, face = _a_with_surface_b_active(h)
    assert draw.backdrop(h.sc.core, face, h.v._active_strokes())
    tint = lambda: read.find(h.sc.core, face)[1].settings.get("tint")
    steps = len(h.sc.core._undo)
    h.v.colorize_surfaces()
    assert tint() is not None, "backdrop was not coloured"
    assert len(h.sc.core._undo) == steps + 1 and h.sc.active_object == b
    h.v.colorize_surfaces(reset=True)
    assert tint() is None
    h.v.undo()
    assert tint() is not None


def test_double_click_on_draw_switches_into_the_object_the_backdrop(h: H):
    """Pen and paint mode: a double click on the surface or a line of the backdrop makes its object the
    edited one (the surface becomes the canvas) – without a stroke and without an undo step (Felix 30.11.: "double click
    does not work, only a single click on the red edge works reliably" – a double click arrived as a second click,
    and a click on a surface only makes it the canvas). A single click on the surface does not switch."""
    a, b, lines, face = _a_with_surface_b_active(h)
    core = h.sc.core

    def snapshot():  # scene steps (a selection entry - history.Pick - is allowed) and lines
        from sketch_machine.core import history
        return (sum(1 for e in core._undo if not isinstance(e, history.Pick)),
                sum(len(o.geo.lines) + len(o.paint) for o in core.objects.values() if o.kind == "lines"))
    o = _o(h, a)
    on_line = o.world()[o.geo.line(lines[0]).idx][4]
    for painting in (False, True):
        for where, point in (("Fläche", [1.0, 0, 1.0]), ("Linie", on_line)):
            h.sc.active_object, h.sc.active_surface = b, None
            h.v.selection, h.v.edge_selection = [], []
            h.v._changed()
            if painting:
                h.key(Qt.Key_S)
            try:
                before = snapshot()
                if where == "Fläche":
                    h.click(h.scr(point))
                    assert h.sc.active_object == b, "a single click switched the object"
                    assert h.sc.active_surface == face, "a click on the surface does not make it the canvas"
                h.dclick(h.scr(point))
                what = f"{'Malmodus' if painting else 'Stiftmodus'}, {where}"
                assert h.sc.active_object == a, f"{what}: double click does not switch into the backdrop's object"
                assert h.v._active_strokes() == {a}, f"{what}: edited is {h.v._active_strokes()}"
                assert snapshot() == before, f"{what}: stroke or undo step created ({before} -> {snapshot()})"
                if where == "Fläche":
                    assert h.sc.active_surface == face
                    assert not draw.backdrop(core, face, h.v._active_strokes()), "surface is still backdrop"
            finally:
                if painting:
                    h.key(Qt.Key_S)


def test_double_click_in_multi_mode_lets_the_record_stand(h: H):
    """Multi mode: the first click of a double click puts the surface into the set – the double click takes that back
    and only switches into the object (it leaves nothing of its first click behind)."""
    a, b, lines, face = _a_with_surface_b_active(h)
    h.v.set_multi_mode(True)
    try:
        h.sc.multi_ids = []
        h.dclick(h.scr([1.0, 0, 1.0]))
        assert h.sc.active_object == a
        assert face not in h.sc.multi_ids, f"set changed: {h.sc.multi_ids}"
    finally:
        h.v.set_multi_mode(False)


def test_shift_click_takes_backdrop_to_edit_added(h: H):
    """Point/edge mode: Shift click exactly on a line of the backdrop adds its object to the edited ones; next to it
    (on the surface of the backdrop) that does not happen – the backdrop only counts on an exact hit on the line."""
    a, b, lines, face = _a_with_surface_b_active(h)
    h.edit_mode("edge")
    h.v.selection, h.v.edge_selection = [], []
    h.sc.active_object = b
    h.v._changed()
    assert h.v._active_strokes() == {b}, "start: only B is edited"
    h.click(h.scr([1.0, 0, 1.0]), Qt.ShiftModifier)  # in the middle of the surface of A
    assert a not in h.v._active_strokes(), "click beside the line added the backdrop"
    h.v.selection, h.v.edge_selection = [], []
    h.sc.active_object = b
    h.v._changed()
    o = _o(h, a)
    mid = o.world()[o.geo.line(lines[0]).idx][4]
    h.click(h.scr(mid), Qt.ShiftModifier)  # exactly on an edge line of A
    assert a in h.v._active_strokes(), "Shift click on the line does not add its object"
    assert b in h.v._active_strokes(), "the object edited so far dropped out"
