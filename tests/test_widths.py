"""Stroke width of automatically generated lines (loft rails, extrude edges ...): at the connected points the
actual, current width of the lines there, proportional in between - not the mean of all lines."""
import numpy as np

from tests import core_build as ka
from tests.harness import H, line
from tests.test_extrude import _extrude, _select_lines
from tests.test_loft import _arc
from sketch_machine.core import read


def test_loft_rails_take_the_width_of_the_cross_sections(h: H):
    """Thin cross-section in front, thicker behind: the rail starts thin and ends thick."""
    h.new_scene()
    thin, thick = 0.01, 0.05
    oid = ka.object(h)
    a = ka.line(h, oid, _arc((0, 0), 1.0, 0.6, 0.0), width=thin)
    b = ka.line(h, oid, _arc((0, 0), 1.0, 0.6, 3.0), width=thick)
    ka.done(h)
    h.v.set_select_mode(True)
    h.v.ws.component = "edge"
    h.v.edge_selection = [("line", oid, a), ("line", oid, b)]
    h.v._pick_rank = {a: 0, b: 1}
    h.v._track_pick_order = lambda: None
    h.v.do_loft()
    del h.v._track_pick_order
    o = h.sc.core.objects[oid]
    assert o.surfaces, "a loft"
    rails = [ln for ln in o.geo.lines if ln.id not in (a, b) and abs(np.ptp(o.world()[ln.idx][:, 2])) > 2.5]
    assert len(rails) == 2, f"{len(rails)} rails instead of 2"
    for r in rails:
        pts = o.world()[r.idx]
        w = read.widths(o, r)
        w = w if pts[0, 2] < pts[-1, 2] else w[::-1]
        assert abs(w[0] - thin) < 1e-6 and abs(w[-1] - thick) < 1e-6, f"rail {w[0]:.3f} ... {w[-1]:.3f}"
        assert np.all(np.diff(w) >= -1e-9), "width runs proportionally in between"


def test_extrude_edges_take_the_width_of_the_profile_there(h: H):
    """Profile that runs from thin to thick: each edge as wide as the profile at its root."""
    h.new_scene()
    oid = ka.object(h)
    profile = ka.line(h, oid, line([0, 0, 0], [2, 0, 0], 20), width=np.linspace(0.01, 0.05, 20))
    ka.done(h)
    _select_lines(h, oid, [profile])
    h.v.ws.extrude_surface = False
    try:
        _extrude(h, length=1.0)
    finally:
        h.v.ws.extrude_surface = True
    o = h.sc.core.objects[oid]
    w = o.world()
    edges = [ln for ln in o.geo.lines if len(ln.idx) == 2 and np.ptp(w[ln.idx][:, 1]) > 0.9]
    assert len(edges) == 2, f"{len(edges)} edges instead of 2"
    for e in edges:
        x = w[e.idx[0], 0]
        want = 0.01 if x < 1 else 0.05
        assert np.allclose(read.widths(o, e), want, atol=1e-6), f"edge at x={x:.1f}: {read.widths(o, e)} instead of {want}"
