"""Eraser and painting on a plane above a surface: planes do not occlude – so the depth at which erasing happens
followed the surface far behind, and the eraser could not reach the painting (harbor test 10.11.)."""
import numpy as np
from PySide6.QtCore import Qt

from sketch_machine.core import read, draw
from tests import core_build as ka
from tests.harness import H, line


def _paint_above_surface(h):
    """Curve surface 2 x 2 at y = 0; above it (y = 3) a plane with a paint stroke and a real line next to it, all in
    the one line object. -> (object id, paint stroke id, line id)"""
    oid = ka.object(h)
    pts = [[0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2], [0, 0, 0]]
    ka.curve_surface(h, oid, [ka.line(h, oid, line(p, q, 8)) for p, q in zip(pts[:-1], pts[1:])])
    plane = draw.plane_created(h.sc.core, "Plane", [1.0, 3.0, 1.0], [1.0, 0, 0], [0, 0, 1.0], 10.0)
    paint = ka.paint_stroke(h, oid, line([0.3, 3.0, 1.0], [1.7, 3.0, 1.0], 14), width=0.12, plane=plane, style="brush",
                         color=(0.9, 0.9, 0.9))
    real = ka.line(h, oid, line([0.3, 3.0, 1.5], [1.7, 3.0, 1.5], 14), plane=plane)
    ka.done(h)
    h.v.selection = []
    h.camera([1.0, 0.0, 1.0], 9, [0.05, 1.0, 0.1])
    h.grab()
    return oid, paint, real


def _paint(h, oid):
    return h.sc.core.objects[oid].paint


def _length(h, oid):
    o = h.sc.core.objects[oid]
    return sum(float(np.linalg.norm(np.diff(read.points(o, s), axis=0), axis=1).sum()) for s in o.paint)


def test_eraser_deletes_painting_on_plane_above_surface(h: H):
    oid, paint, real = _paint_above_surface(h)
    before = _length(h, oid)
    h.v.set_draw_tool("eraser")
    h.stroke_world([[1.0, 3.0, z] for z in np.linspace(0.7, 1.25, 8)])  # across the paint stroke
    assert _length(h, oid) < before - 0.05, "paint stroke on the plane was erased"
    assert len(_paint(h, oid)) == 2, "cut through in the middle"
    o = h.sc.core.objects[oid]
    assert o.geo.line(real) is not None and len(o.geo.line(real).idx) == 14, "the line next to it stayed whole"


def test_ctrl_erases_only_lines(h: H):
    oid, paint, real = _paint_above_surface(h)
    stroke = _paint(h, oid)[0]
    h.v.set_draw_tool("eraser")
    h.stroke_world([[1.0, 3.0, z] for z in np.linspace(0.7, 1.7, 10)], mods=Qt.ControlModifier)  # across both
    paint_flag = _paint(h, oid)
    assert len(paint_flag) == 1 and paint_flag[0] is stroke, "Ctrl: painting stays"
    assert h.sc.core.objects[oid].geo.line(real) is None, "Ctrl: the real line was cut"
