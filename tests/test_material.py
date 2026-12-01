"""Surfaces as objects with material (display): choose material, tint, save; surfaces cover lines. Built on the core
(tests/core_build.py), read from the core."""
import os
import tempfile

import numpy as np

from tests import core_build as ka
from tests.harness import H, Qt
from sketch_machine.core import file, hierarchy, read, model, rebuild



def _find(o, sid):
    """Entry of an object anywhere in the outliner (surfaces are under their line object)."""
    from PySide6.QtWidgets import QTreeWidgetItemIterator
    it = QTreeWidgetItemIterator(o)
    while it.value() is not None:
        if it.value().data(0, Qt.UserRole) == sid:
            return it.value()
        it += 1
    return None


def _under(root, sid):
    stack = [root.child(i) for i in range(root.childCount())]
    while stack:
        x = stack.pop()
        if x.data(0, Qt.UserRole) == sid:
            return True
        stack += [x.child(i) for i in range(x.childCount())]
    return False

def _square(h: H, y=0.0, x0=0.0, size=2.0, **settings):
    """Square of four connected lines with a fill surface -> (id of the line object, id of the surface)."""
    oid = ka.object(h)
    pts = [np.array(p, float) for p in ([x0, y, 0], [x0 + size, y, 0], [x0 + size, y, size], [x0, y, size])]
    lids = [ka.line(h, oid, np.linspace(pts[k], pts[(k + 1) % 4], 12)) for k in range(4)]
    # fixed texture offset: spots and tone steps are the same in every run (pixel comparisons)
    help = settings.pop("helper_surface", False)
    fid = ka.fill_surface(h, oid, lids, seed=1.0, **settings)
    ka.done(h)
    if help:  # (a helper surface is frozen: model.helper_surface)
        rebuild.helper_surface_set(h.sc.core, [fid], True)
        ka.done(h)
    return oid, fid


def _fl(h, fid):
    """The surface's record as it stands in the core RIGHT NOW."""
    return read.find(h.sc.core, fid)[1]


def _net(h, fid):
    """(Points, triangles) of the net that the display shows (world)."""
    o, fl = read.find(h.sc.core, fid)
    v, t = read.net_world(o, fl, h.v.ws.display_res, h.v.ws.auto_res)[:2]
    return np.array(v), np.array(t)


def _line_behind(h, width):
    """A line in an object of its own under y = 0 -> its world points."""
    oid = ka.object(h)
    ka.line(h, oid, np.linspace([0.0, 0.0, 0.5], [1.0, 0.0, 0.5], 10), width=width)
    ka.done(h)
    return ka.world(h, oid)[0]


def _mesh(h, name, verts, tris):
    """An imported mesh as an object of the core (its triangles in the block) -> id."""
    from sketch_machine.geometry import Geometry
    core = h.sc.core
    mid = core.new_id()
    core.write(mid, kind="mesh", name=name, geo=model.Geo(net=Geometry(verts, np.asarray(tris))), settings={"path": ""})
    return mid


def _corrugated_and_quad(h):
    """An arched curve surface and a square with fill surface, one of whose edge lines is raised (a flat
    fill surface shows only its edge: there is nothing finer or coarser to set on it) -> (curve surface, fill surface)."""
    core = h.sc.core
    oid = ka.object(h)
    t = np.linspace(0, 1, 16)
    sides = [np.stack([t * 4, 0.8 * np.sin(t * np.pi), t * 0], 1), np.stack([np.full_like(t, 4), 0.8 * np.sin(t * np.pi), t * 4], 1),
             np.stack([4 - t * 4, 0.8 * np.sin(t * np.pi), np.full_like(t, 4)], 1), np.stack([t * 0, 0.8 * np.sin(t * np.pi), 4 - t * 4], 1)]
    patch = ka.curve_surface(h, oid, [ka.line(h, oid, sd) for sd in sides])
    oid2, fill_s = _square(h, y=0.0, x0=6.0, size=3.0)
    o = core.objects[oid2]
    ln = o.geo.lines[0]
    w = np.array(o.world()[ln.idx])
    w[len(w) // 2] += [0.0, 0.6, 0.0]
    core.write(oid2, geo=model.offset(o.geo, ln.idx[1:-1], o.transform.local(w[1:-1])))
    ka.done(h)
    return patch, fill_s


def test_f_tints_the_active_surface(h: H):
    """Draw mode: F tints the active surface in the current colour, Shift+F resets; one undo step each."""
    _oid, fid = _square(h)
    h.camera([1, 0, 1], 5, [0.1, 1, 0.2])
    h.draw_mode()
    h.v._activate(fid)
    h.v.set_paint_color((0.8, 0.3, 0.2))
    tint = lambda: None if _fl(h, fid).settings.get("tint") is None else tuple(_fl(h, fid).settings["tint"])
    h.key(Qt.Key_F)
    assert tint() == (0.8, 0.3, 0.2)
    h.key(Qt.Key_F, Qt.ShiftModifier)
    assert tint() is None
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert tint() == (0.8, 0.3, 0.2), "undo brings the tint back"


def test_material_in_the_outliner(h: H):
    """The material column of the surface (painted like a dropdown, no widget per row – speed) shows its material,
    the menu sets it."""
    from sketch_machine.outliner import BRIEF_ROLE, MATERIAL
    _oid, fid = _square(h)
    h.pump(0.05)
    o = h.w.outliner
    o.rebuild()
    item = _find(o, fid)
    assert o.itemWidget(item, MATERIAL) is None, "no embedded widget per row"
    assert item.data(MATERIAL, BRIEF_ROLE)[0] == "Papier"
    o._set_material(fid, "wood")  # what the menu calls on click
    assert _fl(h, fid).settings["material"] == "wood"
    h.pump(0.05)
    item = _find(o, fid)
    assert item.data(MATERIAL, BRIEF_ROLE)[0] == "Holz"


def test_outliner_panels_only_on_expanding(h: H):
    """Surface options (sliders) are only created on expanding – not on every rebuild for all surfaces."""
    _oid, fid = _square(h)
    h.pump(0.05)
    o = h.w.outliner
    o.rebuild()
    item = _find(o, fid)
    assert o.itemWidget(item.child(0), 0) is None, "collapsed: no panel yet"
    item.setExpanded(True)
    h.pump(0.05)
    item = _find(o, fid)
    assert o.itemWidget(item.child(0), 0) is not None, "expanded: panel there"
    assert item.child(0).isFirstColumnSpanned(), "panel across the full width"
    o.rebuild()  # stays expanded, panel is built again
    item = _find(o, fid)
    assert item.isExpanded() and o.itemWidget(item.child(0), 0) is not None


def test_material_colour_offset_are_saved(h: H):
    _oid, fid = _square(h)
    hierarchy.settings_set(h.sc.core, fid, material="fabric", tint=(0.2, 0.4, 0.6), seed=123.4)
    ka.done(h)
    path = os.path.join(tempfile.mkdtemp(), "mat.mule")
    h.save(path)
    e = read.find(file.open_scene(path)[0].core, fid)[1].settings
    assert (e["material"], tuple(e["tint"]), e["seed"]) == ("fabric", (0.2, 0.4, 0.6), 123.4)


def test_surface_hides_line_behind_it(h: H):
    """Surfaces cover: a line behind a surface cannot be seen, a line on it can."""
    _square(h, y=1.0, x0=-1.0, size=3.0)
    behind = _line_behind(h, 0.05)  # under the surface
    h.v.set_planes_visible(False)
    try:
        h.camera([0.5, 0.5, 0.5], 5, [0.0, 1.0, 0.02])  # from above: the surface lies between camera and line
        img = h.grab()
        mid = h.scr(behind[5])
        r, g, b = h.pixel(img, mid)[:3]
        beside = h.pixel(img, h.scr(behind[5] + np.array([0.0, 0.0, 0.8])))[:3]  # next to it, no line behind
        assert abs((r + g + b) - sum(beside)) < 40, f"line behind the surface shows through: {(r, g, b)} instead of {beside}"
    finally:
        h.v.set_planes_visible(True)


def test_large_mesh_hides_small_line_close_behind_it(h: H):
    """Meshes cover independently of their size: under the top of a 60 m cube a line 0.3 m deeper
    cannot be seen (before: tolerance of 2 % of the mesh diagonal), a line drawn on it can."""
    v = np.array([[x, y, z] for x in (-30, 30) for y in (-60, 0) for z in (-30, 30)], float)
    f = [[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [1, 5, 7], [1, 7, 3],
         [0, 2, 6], [0, 6, 4]]
    mesh = _mesh(h, "Cube", v, f)
    oid = ka.object(h)
    ka.line(h, oid, np.linspace([0.0, -0.3, 0.5], [1.0, -0.3, 0.5], 10), width=0.05)
    ka.line(h, oid, np.linspace([0.0, 0.0, -0.5], [1.0, 0.0, -0.5], 10), width=0.05, plane=mesh)
    ka.done(h)
    behind, on = ka.world(h, oid)
    h.v.set_planes_visible(False)
    try:
        h.camera([0.5, 0.0, 0.0], 5, [0.0, 1.0, 0.02])  # from above onto the top
        img = h.grab()
        lum = lambda p: sum(h.pixel(img, h.scr(p))[:3])
        hidden = abs(lum(behind[5]) - lum(behind[5] + np.array([0.0, 0.0, 0.3])))
        shown = lum(on[5] + np.array([0.0, 0.0, 0.3])) - lum(on[5])
        assert hidden < 40, f"line under the mesh top shows through ({hidden})"
        assert shown > 100, f"line drawn on the mesh is not visible ({shown})"
    finally:
        h.v.set_planes_visible(True)


def test_mesh_edges_do_not_let_the_surface_behind_show_through(h: H):
    """At depth edges of a mesh (a block stands on a plate) the plate also covers directly next to the block:
    a surface below does not show through as speckles along the edge (check opacity only at the pixel itself)."""
    def box(lo, hi):
        v = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], float)
        f = [[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [1, 5, 7],
             [1, 7, 3], [0, 2, 6], [0, 6, 4]]
        return v, np.array(f)

    (v1, f1), (v2, f2) = box((-3, -0.1, -3), (4, 0.0, 4)), box((0.2, 0.0, -2), (1.2, 0.6, 3))
    _mesh(h, "Plate with block", np.vstack([v1, v2]), np.vstack([f1, f2 + 8]))
    _oid, fid = _square(h, y=-0.4, x0=-1.0, size=3.0)  # surface under the plate
    h.v.set_planes_visible(False)
    try:
        h.camera([0.5, 0.0, 0.5], 5, [-0.35, 1.0, 0.1])  # slanted from above: the block creates a depth edge
        a = h.grab()
        h.v.set_hidden(fid, True)
        b = h.grab()
        n = h.diff(a, b, threshold=30)
        assert n < 5, f"surface under the plate shows through at {n} pixels along the block edge"
    finally:
        h.v.set_planes_visible(True)


def test_transparent_surface_lets_line_show_through(h: H):
    """Transparency slider: behind a half-transparent surface a line can be seen, weaker than when free."""
    _oid, fid = _square(h, y=1.0, x0=-1.0, size=3.0)
    behind = _line_behind(h, 0.08)
    h.v.set_planes_visible(False)
    h.camera([0.5, 0.5, 0.5], 5, [0.0, 1.0, 0.02])
    mid = h.scr(behind[5])
    beside = h.scr(behind[5] + np.array([0.0, 0.0, 0.8]))
    lum = lambda img, p: sum(h.pixel(img, p)[:3])
    img = h.grab()
    hidden = abs(lum(img, mid) - lum(img, beside))
    h.v.set_surface_opacity(fid, 0.5)
    img = h.grab()
    half = lum(img, beside) - lum(img, mid)
    h.v.set_surface_opacity(fid, 0.0)
    img = h.grab()
    free = lum(img, beside) - lum(img, mid)
    h.v.set_planes_visible(True)
    assert hidden < 40, f"opaque: line hidden ({hidden})"
    assert 60 < half < free - 60, f"half transparent: line visible more weakly ({half} instead of free {free})"


def test_resolution_changes_net_not_shape(h: H):
    """Resolution slider: curve surface and fill surface get a finer or coarser net, the shape stays."""
    from sketch_machine.viewport import _dist_to_triangles_fast
    patch, fill_s = _corrugated_and_quad(h)
    for fid in (patch, fill_s):
        name = _fl(h, fid).name
        v1, t1 = _net(h, fid)
        h.v.set_surface_resolution(fid, 4.0)
        v4, t4 = _net(h, fid)
        h.v.set_surface_resolution(fid, 0.25)
        vq, tq = _net(h, fid)
        assert len(t4) > 8 * len(t1) and len(tq) * 4 < len(t1), (name, len(tq), len(t1), len(t4))
        size = float(np.linalg.norm(np.ptp(v1, axis=0)))
        probe = v4[np.linspace(0, len(v4) - 1, 300).astype(int)]
        assert _dist_to_triangles_fast(probe, v1[t1]).max() < 0.01 * size, f"{name}: fine, shape stays"
        h.v.set_surface_resolution(fid, 1.0)
        assert len(_net(h, fid)[1]) == len(t1)
    path = os.path.join(tempfile.mkdtemp(), "res.mule")
    h.v.set_surface_resolution(patch, 2.0)
    h.v.set_surface_opacity(patch, 0.4)
    h.save(path)
    e = read.find(file.open_scene(path)[0].core, patch)[1].settings
    assert (e["resolution"], e["opacity"]) == (2.0, 0.4)


def test_global_resolution_multiplies_and_returns_exactly(h: H):
    """Viewport quality (global slider): multiplies the slider of every surface; when reset, the net is exactly
    the old one again – coarser and finer again leaves no corners (the shape is never built from the coarse net)."""
    patch, fill_s = _corrugated_and_quad(h)
    before = {fid: _net(h, fid) for fid in (patch, fill_s)}
    try:
        h.v.set_display_resolution(0.25)
        h.grab()
        # (the viewport quality scales the grids of curve surfaces and lofts; the net of a fill surface is its shape and
        # follows its own slider only)
        assert len(_net(h, patch)[1]) * 4 < len(before[patch][1]), "curve surface: coarser"
        h.v.set_surface_resolution(patch, 4.0)  # own slider × global: 4 × 0.25 = as before
        assert len(_net(h, patch)[1]) == len(before[patch][1]), "sliders multiply"
        h.v.set_surface_resolution(patch, 1.0)
        h.v.set_display_resolution(1.0)
        for fid in (patch, fill_s):
            v, tr = _net(h, fid)
            assert np.array_equal(tr, before[fid][1]) and np.allclose(v, before[fid][0]), f"{_fl(h, fid).name}: exactly back"
    finally:
        h.v.set_display_resolution(1.0)


def test_free_mode_over_surface_without_crash(h: H):
    """Free mode: mouse over a surface – the start point is looked up while moving (not while drawing the frame,
    there the GPU picking would confuse the GL context); a stroke starts on the surface."""
    from PySide6.QtCore import QPointF
    _square(h, y=0.0, x0=-1.0, size=3.0)
    h.camera([0.5, 0, 0.5], 6, [0.2, 1.0, 0.4])
    h.draw_mode()
    h.v.set_free_draw(True)
    try:
        start = h.scrf([0.5, 0.0, 0.5])
        for k in range(5):
            h.move(start + QPointF(k * 3, 0))
            h.pump(0.02)
        assert h.v._free_hover is not None and abs(h.v._free_hover[1]) < 1e-3, "start point on the surface"
        n = len(h.curves())
        h.stroke([start, start + QPointF(60, -40), start + QPointF(120, -60)])
        assert len(h.curves()) == n + 1, "free stroke is created"
        assert np.linalg.norm(h.curves()[-1].points[0] - [0.5, 0.0, 0.5]) < 0.05, "starts on the surface"
    finally:
        h.v.set_free_draw(False)


def test_helper_surface_hides_nothing_and_belongs_to_the_drawing_aids(h: H):
    """A helper surface (setting helper surface): a line behind it is visible, drawing aids off hides it, it is saved."""
    _oid, fid = _square(h, y=1.0, x0=-1.0, size=3.0, helper_surface=True)
    behind = _line_behind(h, 0.08)
    h.camera([0.5, 0.5, 0.5], 5, [0.0, 1.0, 0.02])
    mid, beside = h.scr(behind[5]), h.scr(behind[5] + np.array([0.0, 0.0, 0.8]))
    lum = lambda img, p: sum(h.pixel(img, p)[:3])
    img = h.grab()
    assert lum(img, beside) - lum(img, mid) > 60, "line behind the helper surface is visible"
    assert any(fl.id == fid for _o, fl in h.v._visible_surfaces())
    h.v.set_planes_visible(False)
    assert not any(fl.id == fid for _o, fl in h.v._visible_surfaces()), "drawing aids off: helper surface gone"
    h.v.set_planes_visible(True)
    path = os.path.join(tempfile.mkdtemp(), "aid.mule")
    h.save(path)
    assert model.helper_surface(read.find(file.open_scene(path)[0].core, fid)[1]), "helper surface stays on loading"


def test_surface_switch_top_right(h: H):
    _square(h)
    _square(h, x0=3.0, helper_surface=True)
    h.v.set_layer_visible("surfaces", False)
    try:
        assert [bool(model.helper_surface(fl)) for _o, fl in h.v._visible_surfaces()] == [True], \
            "surfaces hidden; helper surfaces belong to the drawing aids, not to the surface switch"
    finally:
        h.v.set_layer_visible("surfaces", True)
    assert "surfaces" in h.w.layer_checks


def test_outliner_surface_options_collapsed(h: H):
    """Transparency/resolution/helper surface are under the surface, collapsed; expanded, it stays on rebuild."""
    _oid, fid = _square(h)
    o = h.w.outliner
    o.rebuild()
    item = lambda: _find(o, fid)
    assert item().childCount() == 1 and not item().isExpanded(), "options collapsed"
    item().setExpanded(True)
    o.rebuild()
    assert item().isExpanded(), "stays expanded"


def test_helper_surface_is_with_the_planes(h: H):
    _oid, fid = _square(h)
    o = h.w.outliner
    planes = lambda: _under(o.planes_root, fid)
    o.rebuild()
    assert _find(o, fid) is not None and not planes()
    rebuild.helper_surface_set(h.sc.core, [fid], True)
    ka.done(h)
    o.rebuild()
    assert planes(), "helper surface under planes"
    h.v.undo()
    o.rebuild()
    assert _find(o, fid) is not None and not planes()


def test_surface_is_under_its_line_object(h: H):
    """In the outliner, surfaces are under the line object of their border lines (fewer entries)."""
    from sketch_machine.outliner import INFO
    oid, fid = _square(h)
    o = h.w.outliner
    o.rebuild()
    item = _find(o, fid)
    parent = item.parent()
    assert parent is not None and parent.data(0, Qt.UserRole) == oid, "surface hangs under its line object"
    assert item.text(INFO) == ""
