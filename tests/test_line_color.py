"""Coloring in edit mode: choosing a color changes nothing; “Apply” in the color picker colors selected surfaces and brush lines,
pencil stays; convert via right-click."""
import numpy as np

from sketch_machine.i18n import tr
from sketch_machine.core import read
from tests import core_build as ka
from tests.harness import H


class _Line(ka.Ref):
    """A line of the core with style and colour as read NOW (read.style, read.color)."""

    @property
    def color(self):
        return read.color(self.line)

    @property
    def style(self):
        return read.style(self.line)


def _two_lines(h: H):
    h.new_scene()
    oid = ka.object(h)
    brush = _Line(h, oid, ka.line(h, oid, np.linspace([0, 0, 0], [1, 0, 0], 8), style="brush", color=(0.8, 0.1, 0.1)))
    pencil = _Line(h, oid, ka.line(h, oid, np.linspace([0, 0, 1], [1, 0, 1], 8)))
    ka.done(h)
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, brush.id), ("line", oid, pencil.id)]
    return brush, pencil


def test_apply_colors_selected_brush_lines_pencil_stays(h: H):
    brush, pencil = _two_lines(h)
    msgs = []
    h.v.status_changed.connect(msgs.append)
    try:
        h.w._use_color((0.1, 0.2, 0.9), remember=False, persist=False)
        h.w._use_color((0.1, 0.3, 0.9), remember=False, persist=False)  # dragging in the color wheel
        assert brush.color == (0.8, 0.1, 0.1), "choosing a color alone recolors nothing"
        assert h.v.apply_color((0.1, 0.3, 0.9))
        assert brush.color == (0.1, 0.3, 0.9) and pencil.color is None and pencil.style == "pencil"
        assert any(tr("pencil").lower() in m.lower() for m in msgs), msgs
        h.v.undo()
        assert brush.color == (0.8, 0.1, 0.1), "one undo step for the recoloring"
    finally:
        h.v.status_changed.disconnect(msgs.append)


def test_apply_colors_selected_surfaces_and_lines_in_one_step(h: H):
    h.new_scene()
    oid = ka.object(h)
    sq = [[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1], [0, 0, 0]]
    lids = [ka.line(h, oid, np.linspace(p, q, 6)) for p, q in zip(sq[:-1], sq[1:])]
    sq2 = [[2, 0, 0], [3, 0, 0], [3, 0, 1], [2, 0, 1], [2, 0, 0]]
    lids2 = [ka.line(h, oid, np.linspace(p, q, 6)) for p, q in zip(sq2[:-1], sq2[1:])]
    fids = [ka.curve_surface(h, oid, lids), ka.curve_surface(h, oid, lids2)]
    line_ = _Line(h, oid, ka.line(h, oid, np.linspace([0, 0, 2], [1, 0, 2], 8), style="brush", color=(0.8, 0.1, 0.1)))
    other = _Line(h, oid, ka.line(h, oid, np.linspace([0, 0, 3], [1, 0, 3], 8)))
    ka.done(h)
    core = h.sc.core
    tint = lambda fid: read.find(core, fid)[1].settings.get("tint")
    geo0 = core.objects[oid].geo
    h.edit_mode("face")
    h.v.selection = list(fids)
    h.v.edge_selection = [("line", oid, line_.id), ("line", oid, other.id)]
    h.v._changed()
    assert h.v.apply_color((0.2, 0.5, 0.7))
    assert all(tuple(tint(f)) == (0.2, 0.5, 0.7) for f in fids), "both surfaces colored"
    assert line_.color == (0.2, 0.5, 0.7) and other.color is None, "brush line yes, pencil no"
    assert np.array_equal(core.objects[oid].geo.P, geo0.P), "the shape stays untouched"
    h.v.undo()
    assert all(tint(f) is None for f in fids), "one undo step for everything"
    assert line_.color == (0.8, 0.1, 0.1)


def test_apply_without_selection_does_nothing(h: H):
    brush, pencil = _two_lines(h)
    h.v.edge_selection = []
    n = len(h.sc.core._undo)
    assert not h.v.apply_color((0.1, 0.2, 0.9))
    assert len(h.sc.core._undo) == n and brush.color == (0.8, 0.1, 0.1)


def test_button_in_color_picker_only_in_edit(h: H):
    brush, pencil = _two_lines(h)
    h.w._open_color_popup()
    pop = h.w._color_popup
    try:
        assert pop.apply_button.isVisible(), "Edit: “Apply” button under the color wheel"
        pop.wheel.set_rgb((0.1, 0.3, 0.9))
        pop.apply_button.click()
        assert max(abs(a - b) for a, b in zip(brush.color, (0.1, 0.3, 0.9))) < 0.01, "click colors the selected brush line"
    finally:
        pop.hide()
    h.draw_mode()
    h.w._open_color_popup()
    try:
        assert not pop.apply_button.isVisible(), "Draw: no button"
    finally:
        pop.hide()


def test_color_in_draw_mode_recolors_nothing(h: H):
    brush, pencil = _two_lines(h)
    h.draw_mode()
    h.w._use_color((0.1, 0.2, 0.9), remember=False, persist=False)
    assert brush.color == (0.8, 0.1, 0.1)


def test_right_click_converts_pencil_to_brush_and_back(h: H):
    brush, pencil = _two_lines(h)
    h.v.set_paint_color((0.2, 0.6, 0.3))
    rows = pencil.line.idx.copy()
    pts = pencil.points.copy()
    h.v.convert_lines("brush")
    assert pencil.style == "brush" and pencil.color == (0.2, 0.6, 0.3)
    assert brush.color == (0.8, 0.1, 0.1), "already brush: keeps its color"
    assert np.array_equal(pencil.points, pts) and np.array_equal(pencil.line.idx, rows), "shape and points stay"
    h.v.convert_lines("pencil")
    assert pencil.style == brush.style == "pencil" and pencil.color is None and brush.color is None
    h.v.undo()
    assert {brush.style, pencil.style} == {"brush"}
