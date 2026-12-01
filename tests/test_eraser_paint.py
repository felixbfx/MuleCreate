"""Eraser and painting on a plane above a surface: planes do not occlude – so the depth at which erasing happens
followed the surface far behind, and the eraser could not reach the painting (harbor test 10.11.)."""
import numpy as np
from PySide6.QtCore import QPointF, Qt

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


def test_erasing_many_paint_strokes_costs_only_the_cut_ones(h: H):
    """Radieren-Tempo (01.12.): the eraser drags across 40 paint strokes of one object (and painting of a second object
    on top). Per movement only the cut strokes are new: the eraser keeps what it looks at (checked every movement
    against the old way, VERIFY_POOL), the display keeps the entries of all other strokes (VERIFY_LISTS) and their
    depths - a piece lies at the depth of the stroke it was cut from. One undo step; after it the same image."""
    from sketch_machine import counters
    oid = ka.object(h)
    plane = draw.plane_created(h.sc.core, "Plane", [1.0, 0.0, 1.0], [1.0, 0, 0], [0, 0, 1.0], 10.0)
    for k in range(40):
        x = 0.1 + k * 0.045
        ka.paint_stroke(h, oid, line([x, 0.0, 0.2], [x, 0.0, 1.8], 12), width=0.02, plane=plane, style="brush",
                        color=(0.2 + 0.015 * k, 0.5, 0.7))
    top = ka.object(h)
    for k in range(5):
        ka.paint_stroke(h, top, line([0.3 + 0.3 * k, 0.0, 0.6], [0.3 + 0.3 * k, 0.0, 1.4], 8), width=0.04, plane=plane,
                        style="brush", color=(0.9, 0.3, 0.2))
    ka.done(h)
    h.v.selection = []
    h.camera([1.0, 0.0, 1.0], 4, [0.0, 1.0, 0.0])
    h.v.set_draw_tool("eraser")
    corner = QPointF(5, 5)
    h.move(corner)
    before_img = h.grab()
    n_before = len(h.sc.core.objects[oid].paint)
    undo_before = len(h.sc.core._undo)
    counters.C["strich_objekte"] = counters.C["strich_objekte_malerei"] = counters.C["strich_teil_neu"] = 0
    h.stroke_frames([h.scrf([x, 0.0, 1.0 + 0.05 * np.sin(6 * x)]) for x in np.linspace(0.05, 1.95, 30)])  # an image per movement
    h.grab()
    o = h.sc.core.objects[oid]
    assert len(o.paint) > n_before + 20, f"most strokes cut in two: {n_before} -> {len(o.paint)}"
    assert len(h.sc.core._undo) == undo_before + 1, "the whole drag is one undo step"
    assert counters.C["strich_objekte_malerei"] > 0 and counters.C["strich_objekte"] == 0, \
        f"only the painting was assembled anew, never a whole object: {counters.C['strich_objekte_malerei']} / "         f"{counters.C['strich_objekte']}"
    assert counters.C["strich_teil_neu"] > 0, f"on the graphics card only the cut strokes were processed (VERIFY_STROKES): {dict((k, v) for k, v in counters.C.items() if k.startswith('strich'))}"
    st = h.v._stroke_memo
    keys = sorted(st.rank)
    for a, b in zip(keys[:-1], keys[1:]):  # the depths keep the order of the painting
        assert st.rank[a] < st.rank[b] or (a[0] == b[0] and st.rank[a] == st.rank[b]), (a, b)
    seqs = {}
    for s in o.paint:
        seqs.setdefault(read.order(s), set()).add(st.rank[(read.order(s), s.id)])
    assert all(len(r) == 1 for r in seqs.values()), "the pieces of a stroke lie at its depth"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert len(h.sc.core.objects[oid].paint) == n_before
    h.move(corner)
    assert h.diff(before_img, h.grab(), step=1, threshold=0) == 0, "after undo the same image"
