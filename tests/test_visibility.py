"""Hide/show: layer switches (lines, colour lines, paint), H / Shift+H / Alt+H, eye in the outliner."""
import numpy as np

from tests.harness import H, Qt, line


def _scene(h: H):
    from tests import core_build as ka
    sc = h.sc
    oid = ka.object(h)
    for k in range(3):  # (the first as a colour line)
        ka.line(h, oid, line([k, 0, 0], [k, 0, 2], 10), plane=sc.active_plane,
                 **({"style": "brush", "color": (0.8, 0.2, 0.1)} if k == 0 else {}))
    ka.done(h)
    sc = h.sc
    h.camera([1, 0, 1], 7, [0.1, 1, 0.3])
    return sc


def test_switches_hide_and_lock(h: H):
    sc = _scene(h)
    base = h.grab()
    for name in ("lines", "brush"):
        h.w.layer_checks[name].setChecked(False)
        h.pump(0.02)
        assert h.w.layers_action.isChecked(), "button lights up as long as something is missing"
        assert h.diff(base, h.grab()) > 0, f"{name}: image changes"
        h.w.layer_checks[name].setChecked(True)
        h.pump(0.02)
    assert h.diff(base, h.grab()) == 0 and not h.w.layers_action.isChecked()
    h.w.layer_checks["lines"].setChecked(False)
    h.edit_mode("edge")
    assert h.v._curve_under(h.scrf(h.curves()[1].points[5]), 8)[0] is None, "hidden line not selectable"
    h.w.layer_checks["lines"].setChecked(True)


def test_eraser_leaves_hidden_lines(h: H):
    sc = _scene(h)
    h.w.layer_checks["lines"].setChecked(False)
    from sketch_machine.core import read
    before = [c.points.copy() for c in h.curves() if read.style(c.line) != "brush"]
    h.v.set_draw_tool("eraser")
    h.stroke_world([[x, 0, 1.0] for x in np.linspace(-0.5, 2.5, 10)])
    h.w.layer_checks["lines"].setChecked(True)
    after = [c.points for c in h.curves() if read.style(c.line) != "brush"]
    assert len(after) == len(before) and all(np.array_equal(a, b) for a, b in zip(after, before)), \
        "hidden lines stay"
    h.v.set_draw_tool("pen")


def test_h_shift_h_old_h_and_eye(h: H):
    """H, Shift+H, Alt+H and the eye – read at the core (core/hierarchy.py); one undo step per gesture."""
    from tests import core_build as ka
    sc = _scene(h)
    core = h.sc.core
    oid = next(o.id for o in core.objects.values() if o.kind == "lines")
    second = ka.object(h)
    ka.line(h, second, line([0, 1, 0], [1, 1, 0], 10))
    ka.done(h)
    visible = lambda i: core.objects[i].visible
    h.edit_mode("edge")
    h.v.set_selection([oid])
    h.key(Qt.Key_H)
    assert not visible(oid) and visible(second) and h.v.selection == []
    h.key(Qt.Key_H, Qt.AltModifier)
    assert visible(oid)
    h.v.set_selection([oid])
    h.key(Qt.Key_H, Qt.ShiftModifier)
    assert visible(oid) and not visible(second), "Shift+H: only the selection"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert visible(second), "one undo step"
    # single line (edit, edge mode): H hides the line, the object stays
    lid = core.objects[oid].geo.lines[1].id
    h.v.set_selection([])
    h.v.edge_selection = [("line", oid, lid)]
    h.key(Qt.Key_H)
    assert visible(oid) and core.objects[oid].geo.line(lid).data.get("hidden")
    h.key(Qt.Key_H, Qt.AltModifier)
    assert not core.objects[oid].geo.line(lid).data.get("hidden")
    from sketch_machine.outliner import EYE
    o = h.w.outliner
    o.rebuild()
    row = o._rows[oid]
    o._on_clicked(row, EYE)
    assert not visible(oid), "eye hides"
    o._on_clicked(row, EYE)
    assert visible(oid)
