"""Surface table (render/common.SURF_DATA): all surfaces in one draw call, the values per surface from a data texture.
Here with an artificially small table (render/common.SURF_ROWS = 4), so that the wrap into the next column group is
checked too."""
import numpy as np

from sketch_machine import counters, renderer
from sketch_machine.render import common as render_common
from tests.harness import H
from tests.test_material import _square

COLORS = [(0.9, 0.1, 0.1), (0.1, 0.8, 0.1), (0.1, 0.1, 0.9), (0.9, 0.8, 0.1), (0.8, 0.1, 0.8), (0.1, 0.8, 0.8),
          (0.9, 0.5, 0.1), (0.5, 0.1, 0.9), (0.3, 0.3, 0.3), (0.6, 0.9, 0.3)]


def _row(h: H):
    """Ten squares in a row, each its own line object with a fill surface in its own tint. -> [(object id, surface id)]"""
    h.new_scene()
    surfaces = [_square(h, x0=3.0 * k, size=2.0, tint=color) for k, color in enumerate(COLORS)]
    h.v._changed()
    h.frame(np.array([[0.0, 0.0, 0.0], [3.0 * len(COLORS) - 1.0, 0.0, 2.0]]), back=(0.0, 1.0, 0.05), margin=1.25)
    return surfaces


def _color(h: H, img, k):
    return np.array(h.pixel(img, h.scr([3.0 * k + 1.0, 0.0, 1.0])), float) / 255.0


def _other(a, b):
    return sum(abs(x - y) for x, y in zip(a, b))


def test_every_surface_gets_its_own_values(h: H):
    """Ten surfaces, each tinted differently, the table wraps after four rows: each shows its own color (not that of
    another row), and the whole image needs one draw call per pass."""
    render_common.SURF_ROWS = 4
    try:
        _row(h)
        with counters.measure() as got:
            img = h.grab()
    finally:
        render_common.SURF_ROWS = 4096
    assert 0 < got["zeichenaufrufe"] <= 5, f"surfaces drawn individually? {got['zeichenaufrufe']} calls"
    seen = [_color(h, img, k) for k in range(len(COLORS))]
    for k, color in enumerate(COLORS):
        c = seen[k]
        if max(color) - min(color) > 0.2:
            assert int(np.argmax(c)) == int(np.argmax(color)), f"surface {k} does not show its tint {color}: {c.round(2)}"
        others = [np.abs(c - seen[j]).max() for j in range(len(COLORS)) if j != k]
        assert min(others) > 0.05, f"surface {k} looks like another one ({c.round(2)})"
    normal = h.grab()  # the same scene with the usual table: the same image
    assert h.diff(img, normal) == 0, "with the table wrapped the image looks different than without"


def test_carried_surface_moves_via_the_table(h: H):
    """Moving a whole object only sets its transform: its surface (row 9, third column group) is not re-uploaded – it
    appears displaced through the transform table, its neighbor stays."""
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    render_common.SURF_ROWS = 4
    v = h.v
    try:
        surfaces = _row(h)
        h.edit_mode("edge")
        v.selection = [surfaces[9][0]]
        v.edge_selection = []
        v._changed()
        before = h.grab()
        t = v.transform_target
        assert t.only_transform
        try:
            t.translate(np.array([0.0, 0.0, 4.0]))
            v.update_transform(t.ids)  # (like a mouse move of the gizmo drag)
            with counters.measure() as got:
                QOpenGLWidget.grabFramebuffer(v)
            in_drag = h.grab()
        finally:
            t.end_rigid()
            v._changed()
    finally:
        render_common.SURF_ROWS = 4096
    assert not got["flaechen_upload"] and got["lage_tabelle"], f"in a rigid drag only the transform table is written ({dict(got)})"
    old = h.scr([28.0, 0.0, 1.0])
    assert _other(h.pixel(before, old), h.pixel(in_drag, old)) > 30, "the dragged surface is still at its old place"
    neighbor = h.scr([25.0, 0.0, 1.0])
    assert _other(h.pixel(before, neighbor), h.pixel(in_drag, neighbor)) < 12, "the neighboring surface changed during the drag"
