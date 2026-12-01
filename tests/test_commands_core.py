"""Wave 3c – commands that were closed in the prototype until here, with a real window over the core: reading happens
only at the core (h.sc.core), never at objects of the read view. ONE undo step per gesture."""
import numpy as np
from PySide6.QtCore import Qt

from tests import core_build as ka
from tests.harness import H, line
from sketch_machine.core import hierarchy


def _quad(h: H, y=0.0, x0=0.0, size=2.0):
    """Square of four connected lines with a fill surface -> (object id, line ids, surface id)."""
    oid = ka.object(h)
    pts = [np.array(p, float) for p in ([x0, y, 0], [x0 + size, y, 0], [x0 + size, y, size], [x0, y, size])]
    lids = [ka.line(h, oid, np.linspace(pts[k], pts[(k + 1) % 4], 12)) for k in range(4)]
    fid = ka.fill_surface(h, oid, lids, seed=1.0)
    ka.done(h)
    return oid, lids, fid


def _panel(h: H, k):
    """The panel of the options row of k (expanded)."""
    o = h.w.outliner
    o.rebuild()
    row = o._rows[k]
    row.setExpanded(True)
    h.pump(0.02)
    return o.itemWidget(o._opt[k], 0)


def test_panel_slider_a_drag_a_step(h: H):
    """A drag on the slider (transparency) is ONE undo step, the panel stays the same meanwhile (it is not rebuilt,
    the drag does not end); a click beside it is a step of its own. Undo brings the value from before the drag."""
    from PySide6.QtWidgets import QSlider
    oid, _lids, fid = _quad(h)
    core = h.sc.core
    box = _panel(h, fid)
    transp = box.findChildren(QSlider)[0]
    n = len(core._undo)
    transp.setSliderDown(True)
    for v in (10, 30, 55, 70):
        transp.setValue(v)
        h.pump(0.01)
        assert h.w.outliner.itemWidget(h.w.outliner._opt[fid], 0) is box, "panel rebuilt in the middle of the drag"
    transp.setSliderDown(False)  # (release: sliderReleased)
    fl = hierarchy.find(core, fid)[1]
    assert abs(fl.settings["opacity"] - 0.3) < 1e-9 and len(core._undo) == n + 1, "one drag = one step"
    transp.setValue(80)  # without a drag (key, click)
    assert len(core._undo) == n + 2
    h.key(Qt.Key_Z, Qt.ControlModifier)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert "opacity" not in hierarchy.find(core, fid)[1].settings
    h.pump(0.02)
    box = h.w.outliner.itemWidget(h.w.outliner._opt[fid], 0)
    assert box.findChildren(QSlider)[0].value() == 0, "the panel shows the core's value"


def test_material_binding_null_color(h: H):
    """Material (all selected surfaces), bindingness on the null and on the surface, colour of the null – at the core."""
    oid, _lids, fid = _quad(h)
    oid2, _l2, fid2 = _quad(h, y=3.0)
    core = h.sc.core
    nid = core.new_id()
    core.write(nid, kind="null", name="Null", settings={"kind": "null"})
    ka.done(h)
    h.v.set_selection([fid, fid2])
    h.pump(0.02)
    h.w.outliner._set_material(fid, "wood")
    assert all(hierarchy.find(core, k)[1].settings["material"] == "wood" for k in (fid, fid2))
    h.v.set_binding([nid, fid], "fixed")
    assert core.objects[nid].settings["binding"] == "fixed" and hierarchy.find(core, fid)[1].settings["binding"] == "fixed"
    h.v.set_null_color([nid], (10, 200, 30))
    assert tuple(core.objects[nid].settings["color"]) == (10, 200, 30)
    for _ in range(3):
        h.key(Qt.Key_Z, Qt.ControlModifier)
    assert "color" not in core.objects[nid].settings and "binding" not in core.objects[nid].settings
    assert hierarchy.find(core, fid)[1].settings.get("material") != "wood"
    return "material, bindingness, colour: one step each"


def _lines(h, oid, corners, to=True, n=12):
    pts = [np.array(p, float) for p in corners]
    pairs = list(zip(pts, pts[1:] + pts[:1])) if to else list(zip(pts, pts[1:]))
    return [ka.line(h, oid, np.linspace(p, q, n)) for p, q in pairs]


def test_f_curve_surface_fill_surface_gaps(h: H):
    """F: square -> curve surface; L shape (folds) -> fill surface; Alt+F; short gap -> one point, long -> bridge;
    lines from two objects -> the foreign ones are duplicated. One undo step each, undo leaves nothing behind."""
    from sketch_machine.core import fill_surface as ff
    from sketch_machine.core import curve_surface as kf
    core = h.sc.core
    oid = ka.object(h)
    quad = _lines(h, oid, [[0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2]])
    ell = _lines(h, oid, [[4, 0, 0], [7, 0, 0], [7, 0, 1], [5, 0, 1], [5, 0, 3], [4, 0, 3]])
    ka.done(h)
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, i) for i in quad]
    n = len(core._undo)
    fid = h.v.do_surface()
    fl = core.objects[oid].surface(fid)
    assert fl.kind == kf.KIND and core.objects[oid].grid(fl) is not None and len(core._undo) == n + 1
    h.v.edge_selection = [("line", oid, i) for i in ell]
    fid2 = h.v.do_surface()
    assert core.objects[oid].surface(fid2).kind == ff.KIND, "L shape: fill surface"
    h.v.edge_selection = [("line", oid, i) for i in ell]
    fid3 = h.v.do_patch()
    assert core.objects[oid].surface(fid3).kind == kf.KIND, "Alt+F: always curve surface"
    for _ in range(3):
        h.key(Qt.Key_Z, Qt.ControlModifier)
    assert not core.objects[oid].surfaces
    # gaps: a short one (becomes a point), a long one (bridge)
    b = ka.object(h)
    l1 = ka.line(h, b, line([0, 0, 5], [2, 0, 5]))
    l2 = ka.line(h, b, line([2.01, 0, 5], [2, 0, 7]))
    l3 = ka.line(h, b, line([2, 0, 7], [0, 0, 7]))
    ka.done(h)
    h.v.edge_selection = [("line", b, i) for i in (l1, l2, l3)]
    rows = len(core.objects[b].geo.P)
    fid = h.v.do_surface()
    o = core.objects[b]
    assert len(o.geo.lines) == 4 and len(o.geo.P) == rows - 1, "short gap: one point; long: a bridge"
    assert o.surface(fid) is not None and o.geo.check()
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert len(core.objects[b].geo.lines) == 3
    # two objects: the lines of the smaller one are duplicated into the larger
    c = ka.object(h)
    m = _lines(h, c, [[0, 0, 9], [2, 0, 9], [2, 0, 11], [0, 0, 11]], to=False)
    d = ka.object(h)
    rest = ka.line(h, d, line([0, 0, 11], [0, 0, 9]))
    ka.done(h)
    h.v.edge_selection = [("line", c, i) for i in m] + [("line", d, rest)]
    fid = h.v.do_surface()
    oc, od = core.objects[c], core.objects[d]
    assert oc.surface(fid) is not None and len(oc.geo.lines) == 4 and len(od.geo.lines) == 1, "foreign line duplicated"
    copy = [ln for ln in oc.geo.lines if ln.id not in m][0]
    assert tuple(copy.data["origin"]) == (d, rest)
    assert len(oc.geo.P) == 4 * 11, "the copy hangs on the corners (one point per corner)"
    return "F, Alt+F, gaps, foreign lines: one step each"


def test_loft_open_tube_piece(h: H):
    """Shift+F: two open sections -> curve surface with two side lines (they share the corners with the sections);
    three circles -> tube with longitudinal lines; a selected segment is exactly this piece; one undo step each."""
    from tests.harness import circle
    from sketch_machine.core import curve_surface as kf
    from sketch_machine.core import loft_surface as lf
    core = h.sc.core
    oid = ka.object(h)
    a = ka.line(h, oid, line([0, 0, 0], [2, 0, 0], 20))
    m = ka.line(h, oid, np.array([[x, 0.6 * np.sin(x / 2 * np.pi), 1] for x in np.linspace(0, 2, 20)]))
    b = ka.line(h, oid, line([0, 0, 2], [2, 0, 2], 20))
    ka.done(h)
    h.edit_mode("edge")
    for lid in (a, m, b):  # (order of the selection)
        h.v.edge_selection = h.v.edge_selection + [("line", oid, lid)]
        h.v._track_pick_order()
    n = len(core._undo)
    fid = h.v.do_loft()
    o = core.objects[oid]
    fl = o.surface(fid)
    assert fl.kind == kf.KIND and len(fl.border) == 4 and len(core._undo) == n + 1, "open loft: curve surface"
    assert o.geo.line(m).on_surface is not None and o.geo.line(m).on_surface[0] == fid, "the middle section lies on it"
    g = o.grid(fl)
    assert g is not None and np.ptp(g[..., 1]) > 0.3, "the middle section shapes it (no tent)"
    assert o.geo.check() and len(o.geo.lines) == 5
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert not core.objects[oid].surfaces and len(core.objects[oid].geo.lines) == 3
    # tube from three circles
    r = ka.object(h)
    rings = [ka.line(h, r, circle([5, y, 0], 1.0 + 0.2 * y, 32)) for y in (0, 1, 2)]
    ka.done(h)
    h.v.edge_selection = [("line", r, i) for i in rings]
    fid = h.v.do_loft()
    o = core.objects[r]
    fl = o.surface(fid)
    assert fl.kind == lf.KIND and fl.data["closed"] and len(fl.data["rails"]) >= 3 and o.grid(fl) is not None
    assert o.geo.check(strict=True)
    # a segment as a cross section: only this piece
    s = ka.object(h)
    l1 = ka.line(h, s, line([0, 3, 0], [3, 3, 0], 31))
    l2 = ka.line(h, s, line([0, 3, 2], [3, 3, 2], 31))
    ka.done(h)
    from sketch_machine.core.tool import node_inserted
    geo = core.objects[s].geo
    for lid in (l1, l2):
        for st in (20, 10):
            geo, _k = node_inserted(geo, lid, st, 0.5)
    core.write(s, geo=geo)
    ka.done(h)
    kn = lambda lid: [k for k in core.objects[s].geo.line(lid).node]
    k1, k2 = kn(l1), kn(l2)
    h.v.edge_selection = []
    h.v.seg_selection = [("seg", s, l1, k1[1], k1[2]), ("seg", s, l2, k2[1], k2[2])]
    fid = h.v.do_loft()
    o = core.objects[s]
    assert o.surface(fid) is not None and len(o.geo.lines) == 2 * 3 + 2, "every line split in three, two side lines"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert len(core.objects[s].geo.lines) == 2, "one step: splitting also goes back"
    return "open, tube, segment"
