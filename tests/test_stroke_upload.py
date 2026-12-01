"""Strokes per object on the graphics card (renderer._Spur): an object whose lines change writes only its region; with
the same layout only the strokes that are others are processed again. The harness checks every upload against the full
processing (Renderer.VERIFY_STROKES) – here: that the path is taken at all and the image is the same."""
import numpy as np

from sketch_machine import counters, renderer
from sketch_machine.core import move
from sketch_machine.core import tool as wz
from tests import core_build as ka
from tests.harness import H, line


def _scene(h):
    """Six lines in one line object, one line in a second -> (object id, line ids, second object id)."""
    h.new_scene()
    oid = ka.object(h)
    lids = [ka.line(h, oid, line([0, 0, 0.3 * k], [2, 0.2, 0.3 * k], 12)) for k in range(6)]
    other = ka.object(h)
    ka.line(h, other, line([0, 1, 0], [2, 1, 0], 10))
    ka.done(h)
    h.camera([1.0, 0.0, 0.8], 5, [0.2, 0.8, 0.5])
    h.grab()
    return oid, lids, other


def _write(h, oid, fn):
    core = h.sc.core
    core.write(oid, geo=fn(core.objects[oid].geo))
    ka.done(h)


def test_one_stroke_moved_only_it_is_re_prepared(h: H):
    oid, lids, other = _scene(h)
    r = h.v.renderer
    assert renderer.Renderer.VERIFY_STROKES, "the harness checks partial uploads"
    region, region_other = r._lines.ranges[oid], r._lines.ranges[other]
    with counters.measure() as got:
        _write(h, oid, lambda g: move.lines_dragged(g, [lids[2]], push=np.array([0.0, 0.3, 0.0])))
        part = h.grab()
    assert r._lines.ranges[oid] is region, "same layout: written into its region instead of a new one"
    assert r._lines.ranges[other] is region_other, "the other object is not touched"
    assert got["strich_upload"] == 1, f"one stroke processed, not {got['strich_upload']}"
    r._lines.empty()  # full rebuild of the same state
    r._stroke_list = None
    h.v.update()
    full = h.grab()
    assert h.diff(part, full, threshold=2) == 0, "partial upload shows the same image as the full one"


def test_different_layout_rebuilds(h: H):
    oid, lids, other = _scene(h)
    r = h.v.renderer
    region, region_other = r._lines.ranges[oid], r._lines.ranges[other]
    ka.line(h, oid, line([0, 0.5, 0], [2, 0.5, 0], 9))
    ka.done(h)
    h.grab()
    new = r._lines.ranges[oid]
    assert new is not region, "one more stroke: new layout"
    assert (new.v0, new.i0, new.e0) == (region.v0, region.i0, region.e0), "it fits into the air of its region"
    assert r._lines.ranges[other] is region_other, "the other object keeps its region"
    _write(h, oid, lambda g: wz.point_pasted(g, lids[0], 3, 0.5)[0])
    h.grab()
    assert r._lines.ranges[oid] is not new, "different point count: new layout"
    many = [line([0, 0.6 + 0.05 * k, 0], [2, 0.6 + 0.05 * k, 0], 30) for k in range(20)]
    for pts in many:
        ka.line(h, oid, pts)
    ka.done(h)
    before = h.grab()
    assert r._lines.ranges[oid].vn > region.vn, "grown beyond its air: a larger region"
    r._lines.empty()
    r._stroke_list = None
    h.v.update()
    assert h.diff(before, h.grab(), threshold=2) == 0, "regions show the same image as a full rebuild"


def test_nothing_changed_no_new_state(h: H):
    _scene(h)
    r = h.v.renderer
    rev = r._stroke_rev
    h.v.update()
    h.grab()
    assert r._stroke_rev == rev, "same strokes: nothing uploaded (shadow map stays)"


def test_width_write_uploads_only_widths(h: H):
    """A write of widths (width drag, Ctrl+Shift+RMB) keeps the points of the lines: only the width buffer of the strokes
    is written, the shape buffer stays as it is - and the image (with light: the shadow of the lines from the same
    buffers) is the one of a full rebuild."""
    from sketch_machine.core import hierarchy, read
    oid, lids, other = _scene(h)
    h.v.ws.light_on = True
    h.v._changed()
    h.grab()
    r = h.v.renderer
    region = r._lines.ranges[oid]
    o = h.sc.core.objects[oid]
    shape = np.frombuffer(r._lines.bufs.pts.read(size=region.shape.nbytes, offset=region.v0 * renderer.SHAPE_FLOATS * 4), "f4").copy()
    points = [read.local(o, ln) for ln in o.geo.lines]
    with counters.measure() as got:
        hierarchy.widths_scaled(h.sc.core, [(oid, ln.id, np.ones(len(ln.width), bool)) for ln in o.geo.lines], 2.5, 1e9)
        ka.done(h)
        part = h.grab()
    o = h.sc.core.objects[oid]
    assert all(read.local(o, ln) is p for ln, p in zip(o.geo.lines, points)), "a write of widths keeps the points"
    assert r._lines.ranges[oid] is region, "same layout: its region"
    assert got["strich_breite"] == len(lids) and got["strich_upload"] == len(lids), f"only the widths: {dict(got)}"
    after = np.frombuffer(r._lines.bufs.pts.read(size=region.shape.nbytes, offset=region.v0 * renderer.SHAPE_FLOATS * 4), "f4")
    assert np.array_equal(after, shape), "the shape buffer is not written"
    r._lines.empty()  # full rebuild of the same state
    r._stroke_list = None
    r._shadow_key = None
    h.v.update()
    full = h.grab()
    assert h.diff(part, full, threshold=2) == 0, "width buffer written alone shows the same image as the full rebuild"
    h.v.ws.light_on = False
