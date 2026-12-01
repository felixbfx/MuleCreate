"""Tools of wave 5 on the core (window): move plane, line thickness, delete all lines … – every drag
is ONE undo step and writes from the start, one notch of the mouse wheel is one step."""
import numpy as np
from PySide6.QtCore import QPoint, QPointF
from PySide6.QtTest import QTest

from tests import core_build as ka
from tests.harness import H, Qt, line
from sketch_machine.core import read


def _rdrag(h, a, b, mods=Qt.NoModifier, steps=12):
    """Drag with the right mouse button from a to b (screen points)."""
    a, b = QPointF(a), QPointF(b)
    h.move(a, mods=mods)
    QTest.mousePress(h.v, Qt.RightButton, mods, a.toPoint())
    h.app.processEvents()
    for k in range(1, steps + 1):
        h.move(a + (b - a) * (k / steps), Qt.RightButton, mods)
    QTest.mouseRelease(h.v, Qt.RightButton, mods, b.toPoint())
    h.pump(0.02)


def _plane(h):
    return read.drawing_plane(h.sc.core.objects[h.sc.active_plane])


def _two_lines(h):
    oid = ka.object(h)
    a = ka.line(h, oid, line([0, 0, 0], [1, 0, 0], 6), width=0.02)
    b = ka.line(h, oid, line([1, 0, 0], [1, 1, 0], 6), width=0.04)
    ka.done(h)
    return oid, a, b


def test_plane_shift(h: H):
    """Mouse wheel and [ ]: the active plane by one step along its normal, to smooth heights, one undo
    step per notch; Shift+right drag: continuous, the whole drag one step. (Since 30.11. the mouse wheel moves the plane only
    when it is chosen so in the settings – default: zoom.)"""
    from sketch_machine import prefs
    prefs.put("wheel_mode", "plane")
    try:
        _plane_shift(h)
    finally:
        prefs.reset("wheel_mode")


def _plane_shift(h: H):
    core = h.sc.core
    h.draw_mode()
    e0 = _plane(h)
    o0, n = e0.origin.copy(), e0.normal
    step = h.v._plane_step()
    steps = len(core._undo)
    h.wheel(1)
    d = float((_plane(h).origin - o0) @ n)
    assert abs(d - step) < 1e-9 and np.allclose(np.cross(_plane(h).origin - o0, n), 0), d
    assert len(core._undo) == steps + 1, "one notch: one undo step"
    o1, step = _plane(h).origin.copy(), h.v._plane_step()  # (the step grows with the distance to the camera)
    h.key(Qt.Key_BracketLeft)
    assert np.allclose(_plane(h).origin, o1 - n * step) and len(core._undo) == steps + 2
    o2 = _plane(h).origin.copy()
    c = QPointF(h.v.width() / 2, h.v.height() / 2)
    _rdrag(h, c, c + QPointF(0, -57), Qt.ShiftModifier)
    d = float((_plane(h).origin - o2) @ n)
    assert d > 0.5 * step and np.allclose(np.cross(_plane(h).origin - o2, n), 0), d
    assert len(core._undo) == steps + 3, "the drag: one undo step"
    h.v.undo()
    assert np.allclose(_plane(h).origin, o2), "Ctrl+Z takes back the whole drag"


def test_line_width(h: H):
    """Edge mode, selected line: Ctrl+mouse wheel × 1.1 per notch (one step), Ctrl+right drag from the start (one
    step); proportions within the line stay, the other line stays, points stay."""
    oid, a, b = _two_lines(h)
    core = h.sc.core
    width = lambda lid: np.array(core.objects[oid].geo.line(lid).width)
    p0, ba, bb = np.array(core.objects[oid].geo.P), width(a), width(b)
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, a)]
    h.v._changed()
    steps = len(core._undo)
    h.wheel(1, Qt.ControlModifier)
    assert np.allclose(width(a), ba * 1.1) and np.allclose(width(b), bb), "only the selected line"
    assert len(core._undo) == steps + 1
    c = QPointF(h.v.width() / 2, h.v.height() / 2)
    _rdrag(h, c, c + QPointF(30, -20), Qt.ControlModifier)
    assert np.allclose(width(a), ba * 1.1 * np.exp(0.5)), width(a) / ba
    assert len(core._undo) == steps + 2, "the drag: one undo step"
    assert np.array_equal(core.objects[oid].geo.P, p0), "the shape stays"
    h.v.undo()
    assert np.allclose(width(a), ba * 1.1)
    h.draw_mode()


def test_all_lines_delete(h: H):
    """Context menu "Delete all lines": all lines and paint strokes gone, the objects stay; one undo step."""
    oid, a, b = _two_lines(h)
    core = h.sc.core
    ka.paint_stroke(h, oid, line([0, 1, 0], [1, 2, 0], 5))
    ka.done(h)
    steps = len(core._undo)
    h.v.clear_all_curves()
    o = core.objects[oid]
    assert o.kind == "lines" and not o.geo.lines and not o.paint
    assert len(core._undo) == steps + 1
    h.v.undo()
    assert len(core.objects[oid].geo.lines) == 2 and len(core.objects[oid].paint) == 1
