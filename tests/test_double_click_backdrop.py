"""Double-click into the backdrop (Felix 01.12.): a stray point or a short stroke far away belongs to an object deep in a
null that is not being edited. A double-click a few pixels beside it switches into its object - in every mode - and in
point/edge mode selects the point or edge (Del removes it at once). A single click and the selection rectangle still
take nothing from the backdrop; undo takes the double-click's selection back; no stroke, no scene step."""
import numpy as np
from PySide6.QtCore import QPoint, Qt

from sketch_machine.core import history, read
from tests import core_build as ka
from tests.harness import H, line

BESIDE = QPoint(8, 0)  # the double-click lands this far beside the target


def _scene(h):
    """Object A (a square, edited) and object K under two nulls with a lone point and a short stroke far away.
    -> (a, k, id of the point's line, id of the stroke, world point of the lone point, middle of the stroke)"""
    h.new_scene()
    a = ka.object(h, "A")
    pts = [[0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2], [0, 0, 0]]
    for p, q in zip(pts[:-1], pts[1:]):
        ka.line(h, a, line(p, q, 8))
    n1 = ka.null(h, "Outer", origin=(1.0, 0.0, 0.0))
    n2 = ka.null(h, "Inner", parent=n1, origin=(0.0, 0.0, 0.5))
    k = ka.object(h, "K", parent=n2)
    lone = np.array([7.0, 0.0, 4.0])
    dot = ka.line(h, k, [lone, lone + [0.002, 0, 0]], connect=False)  # a dab: a line of two points 2 mm apart
    stroke = ka.line(h, k, line([-4.0, 0, 4.0], [-3.7, 0, 4.1], 4))
    ka.done(h)
    h.sc.active_object = a
    h.v.selection, h.v.edge_selection, h.v.point_selection, h.v.seg_selection = [], [], [], []
    h.frame([[-4, 0, 0], [7, 0, 4]], back=(0.02, 1, 0.05), margin=1.3)
    h.v._changed()
    o = h.sc.core.objects[k]
    assert np.allclose(read.points(o, o.geo.line(dot))[0], lone), "the dab lies where it was drawn (under the nulls)"
    middle = read.points(o, o.geo.line(stroke)).mean(axis=0)
    return a, k, dot, stroke, lone, middle


def _scene_steps(h):
    return sum(1 for e in h.sc.core._undo if not isinstance(e, history.Pick))


def test_double_click_beside_a_lone_point_selects_it(h: H):
    a, k, dot, stroke, lone, middle = _scene(h)
    h.edit_mode("point")
    assert h.v._active_strokes() == {a}, "start: only A is edited"
    h.v._apply_selection((), (), "replace", pts=[("pt", a, h.sc.core.objects[a].geo.lines[0].id, 0)])
    before = h.v._pick_state()
    steps = _scene_steps(h)
    h.pump(0.35)  # (the set-up selection is its own entry)
    h.dclick(h.scr(lone) + BESIDE)
    assert h.sc.active_object == k, f"double-click beside the lone point: active {h.sc.active_object}"
    assert len(h.v.point_selection) == 1 and h.v.point_selection[0][1:3] == (k, dot),         f"a point of the dab is selected: {h.v.point_selection}"
    assert k not in h.v.selection, "the object itself is not selected (Del would delete all of it)"
    assert k in h.v._active_strokes()
    assert _scene_steps(h) == steps, "double-click made a scene step"
    h.pump(0.35)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert h.v._pick_state() == before, f"undo does not take the selection back: {h.v._pick_state()}"
    # edge mode: Del removes the dab at once
    h.edit_mode("edge")
    h.dclick(h.scr(lone) + BESIDE)
    assert h.v.edge_selection == [("line", k, dot)], f"edge mode: the dab is selected ({h.v.edge_selection})"
    h.key(Qt.Key_Delete)
    o = h.sc.core.objects.get(k)
    assert o is not None and dot not in {ln.id for ln in o.geo.lines}, "Del did not remove the dab"
    assert {ln.id for ln in o.geo.lines} == {stroke}, "Del took more than the dab"


def test_double_click_beside_a_short_stroke_in_every_mode(h: H):
    a, k, dot, stroke, lone, middle = _scene(h)
    for mode in ("edge", "face", "point", "pen", "paint"):
        h.sc.active_object = a
        h.v.selection, h.v.edge_selection, h.v.point_selection, h.v.seg_selection = [], [], [], []
        if mode in ("pen", "paint"):
            h.draw_mode()
            h.v.ws.paint_mode = mode == "paint"
        else:
            h.edit_mode(mode)
        h.v._changed()
        assert h.v._active_strokes() == {a}, f"{mode}: start"
        steps = _scene_steps(h)
        lines = sum(len(o.geo.lines) + len(o.paint) for o in h.sc.core.objects.values() if o.kind == "lines")
        h.dclick(h.scr(middle) + BESIDE)
        assert h.sc.active_object == k, f"{mode}: double-click beside the stroke did not switch into K"
        assert _scene_steps(h) == steps, f"{mode}: scene step"
        assert sum(len(o.geo.lines) + len(o.paint) for o in h.sc.core.objects.values() if o.kind == "lines") == lines, \
            f"{mode}: a stroke was drawn"
        if mode == "edge":
            assert h.v.edge_selection == [("line", k, stroke)] and k not in h.v.selection, \
                f"edge mode: the stroke is selected ({h.v.edge_selection}, {h.v.selection})"
        if mode == "point":
            assert h.v.point_selection and {r[1] for r in h.v.point_selection} == {k}, "point mode: a point of K"
        h.pump(0.35)
    h.v.ws.paint_mode = False


def test_double_click_reaches_paint_strokes(h: H):
    a, k, dot, stroke, lone, middle = _scene(h)
    p = ka.object(h, "P", parent=None)
    spot = np.array([3.0, 0.0, 4.0])
    ka.paint_stroke(h, p, [spot, spot + [0.1, 0, 0.05]])
    ka.done(h)
    h.sc.active_object = a
    h.edit_mode("edge")
    h.dclick(h.scr(spot) + BESIDE)
    assert h.sc.active_object == p, "double-click beside a paint stroke of the backdrop"


def test_click_and_rectangle_take_nothing_from_the_backdrop(h: H):
    """Point and edge mode: a single click and the rectangle stay with the edited objects - only the double-click (and
    Shift-click exactly on a line, _take_along) reaches into the backdrop."""
    a, k, dot, stroke, lone, middle = _scene(h)
    for mode in ("point", "edge"):
        h.sc.active_object = a
        h.v.selection, h.v.edge_selection, h.v.point_selection, h.v.seg_selection = [], [], [], []
        h.edit_mode(mode)
        for target in (lone, middle):
            h.click(h.scr(target))
            h.pump(0.35)  # (no double-click)
            assert h.sc.active_object == a, f"{mode}: a single click switched the object"
            owners = {r[1] for r in (*h.v.point_selection, *h.v.edge_selection, *h.v.seg_selection)}
            assert k not in owners and k not in h.v.selection, f"{mode}: a single click took from the backdrop"
            c = h.scr(target)
            h.stroke([c + QPoint(-25, -25), c + QPoint(25, 25)])
            h.pump(0.35)
            owners = {r[1] for r in (*h.v.point_selection, *h.v.edge_selection, *h.v.seg_selection)}
            assert k not in owners and k not in h.v.selection, f"{mode}: the rectangle took from the backdrop"
            assert h.sc.active_object == a, f"{mode}: the rectangle switched the object"
    # edge mode: the rectangle still takes the edited object's lines; Shift-click exactly on the backdrop takes it along
    h.stroke([h.scr([-0.3, 0, -0.3]), h.scr([2.3, 0, 2.3])])
    h.pump(0.35)
    assert {r[1] for r in h.v.edge_selection} == {a}, f"rectangle over A: {h.v.edge_selection}"
    h.click(h.scr(middle), Qt.ShiftModifier)
    h.pump(0.35)
    assert k in h.v._active_strokes() and a in h.v._active_strokes(), "Shift-click on the backdrop takes it along"
