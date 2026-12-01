"""Extrude (X) on the core (core/extrude.py): side surfaces like a loft, split at hard points; extruding surfaces
in surface mode. The tool writes every mouse move from the start; confirming is one undo step, cancelling leaves
nothing."""
import numpy as np

from tests import core_build as ka
from tests.harness import H, QPointF, Qt, circle, line
from sketch_machine.core import curve_surface as kf
from sketch_machine.core import read, loft_surface as lf


def _rect(h: H, size=2.0, n=21):
    """Rectangle of four connected lines on the ground -> (object id, [line ids])."""
    h.new_scene()
    oid = ka.object(h)
    c = [[0, 0, 0], [size, 0, 0], [size, 0, size], [0, 0, size]]
    lids = [ka.line(h, oid, line(a, b, n)) for a, b in zip(c, c[1:] + c[:1])]
    ka.done(h)
    return oid, lids


def _across(h: H, oid, lids, fid):
    """A line across the surface from border to border (z = 1), its ends connected to the border -> line id."""
    from sketch_machine.core import tool as wz
    core = h.sc.core
    geo = core.objects[oid].geo
    for lid, p in ((lids[3], [0, 0, 1.0]), (lids[1], [2, 0, 1.0])):  # a knot on each side, where the line ends
        geo = wz.node_at(geo, lid, np.array(p))[0]
    core.write(oid, geo=geo)
    return ka.line(h, oid, line([0, 0, 1.0], [2, 0, 1.0], 21), on_surface=fid)


def _select_lines(h: H, oid, lids):
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, lid) for lid in lids]
    h.v._changed()


def _extrude(h: H, length=1.0, axis="y"):
    v = h.v
    v.start_extrude()
    assert v._mode == "extrude", "extrusion is running"
    v._extrude_set_axis(axis)
    v._extrude["length"] = length
    v._extrude_write()
    v.finish_extrude(True)
    assert v._mode is None


def _surfaces(h: H):
    """[(object, surface)] of all line objects."""
    return [(o, fl) for o in h.sc.core.objects.values() if o.kind == "lines" for fl in o.surfaces]


def _lines(h: H):
    """[(object, line)] of all line objects."""
    return [(o, ln) for o in h.sc.core.objects.values() if o.kind == "lines" for ln in o.geo.lines]


def _mesh(h: H, o, fl):
    m = read.net_world(o, fl)
    assert m is not None, f"{fl.name} has a shape"
    return m


def _flat(h: H, o, fl):
    v = _mesh(h, o, fl)[0]
    p = v - v.mean(axis=0)
    return np.linalg.svd(p, full_matrices=False)[1][2] < 1e-6 * max(1.0, np.ptp(v, axis=0).max())


def test_rectangle_gives_four_flat_walls(h: H):
    oid, lids = _rect(h)
    h.frame([[0, 0, 0], [2, 0, 2]])
    _select_lines(h, oid, lids)
    steps = len(h.sc.core._undo)
    _extrude(h)
    walls = _surfaces(h)
    assert len(walls) == 4, f"{len(walls)} surfaces instead of 4 (one per side)"
    assert all(fl.kind == kf.KIND for _o, fl in walls), [fl.kind for _o, fl in walls]
    assert all(_flat(h, o, fl) for o, fl in walls), "walls are flat (angular box)"
    assert len(h.sc.core._undo) == steps + 1, "one undo step"
    assert len(h.v.edge_selection) == 4, "the copy stays selected"
    h.sc.core.objects[oid].geo.check(strict=True)
    h.save_image("extrude_rechteck.png")
    h.v.undo()
    assert not _surfaces(h) and len(_lines(h)) == 4, "Ctrl+Z: as before"


def test_x_mouse_click_and_esc(h: H):
    """X, mouse along the normal, click: one undo step; X and Esc: nothing changed, no open step."""
    oid, lids = _rect(h)
    h.camera([1, 0.5, 1], 8, [0.3, 0.4, 1.0])
    _select_lines(h, oid, lids)
    core = h.sc.core
    steps = len(core._undo)
    p0 = QPointF(600, 400)
    h.move(p0)
    h.key(Qt.Key_X)
    assert h.v._mode == "extrude"
    for y in (390, 360, 330):
        h.move(QPointF(600, y))
    assert len(_surfaces(h)) == 4 and h.v._extrude["length"] > 0.05, "the scene shows the extrusion while dragging"
    h.click(QPointF(600, 330).toPoint())
    assert h.v._mode != "extrude" and len(core._undo) == steps + 1 and not core._open, "click: one undo step"
    n = len(_lines(h))
    h.key(Qt.Key_X)
    h.move(QPointF(600, 300))
    assert len(_lines(h)) > n, "second extrusion running"
    h.key(Qt.Key_Escape)
    assert h.v._mode is None and len(_lines(h)) == n and not core._open, "Esc: nothing stays"
    assert len(core._undo) == steps + 1


def test_circle_gives_a_tube(h: H):
    h.new_scene()
    oid = ka.object(h)
    lid = ka.line(h, oid, circle([0, 0, 0], 1.0, 65))
    ka.done(h)
    _select_lines(h, oid, [lid])
    _extrude(h)
    s = _surfaces(h)
    assert len(s) == 1 and s[0][1].kind == lf.KIND and s[0][1].data["closed"], [fl.kind for _o, fl in s]
    assert len(s[0][1].data["rails"]) == 4, "the four connecting lines are its longitudinal lines"


def test_l_profile_two_surfaces_and_soft_corner_one(h: H):
    for hard, expect in ((None, 2), (0.0, 1)):
        h.new_scene()
        oid = ka.object(h)
        pts = np.vstack([line([0, 0, 0], [2, 0, 0], 20), line([2, 0, 0], [2, 0, 2], 20)[1:]])
        lid = ka.line(h, oid, pts, node=(0, 19, len(pts) - 1))
        ka.done(h)
        if hard is not None:  # make the corner soft (K rounds it): one continuous surface
            h.edit_mode("point")
            h.v.point_selection = [("pt", oid, lid, 19)]
            h.v.set_hardness(hard)
        _select_lines(h, oid, [lid])
        _extrude(h)
        assert len(_surfaces(h)) == expect, f"hardness {hard}: {len(_surfaces(h))} surfaces instead of {expect}"


def test_without_surfaces_only_lines(h: H):
    oid, lids = _rect(h)
    _select_lines(h, oid, lids)
    h.v.ws.extrude_surface = False
    try:
        _extrude(h)
    finally:
        h.v.ws.extrude_surface = True
    assert not _surfaces(h)
    assert len(_lines(h)) == 4 + 4 + 4, len(_lines(h))  # original, copy, four connecting lines


def test_extruding_surface_moves_up(h: H):
    oid, lids = _rect(h)
    fid = ka.curve_surface(h, oid, lids, material="wood")
    ka.done(h)
    h.frame([[0, 0, 0], [2, 0, 2]])
    h.edit_mode("face")
    h.v.selection = [fid]
    h.v._changed()
    _extrude(h, 1.5)
    o = h.sc.core.objects[oid]
    face = o.surface(fid)
    v = _mesh(h, o, face)[0]
    assert np.allclose(v[:, 1], 1.5, atol=1e-6), f"surface is on top (y {v[:, 1].min():.3f} .. {v[:, 1].max():.3f})"
    walls = [fl for _o, fl in _surfaces(h) if fl.id != fid]
    assert len(walls) == 4, f"{len(walls)} side walls"
    assert all(fl.settings.get("material") == "wood" for fl in walls), "walls take over the material"
    w = o.world()
    low = [ln for ln in o.geo.lines if np.allclose(w[ln.idx][:, 1], 0)]
    top = [ln for ln in o.geo.lines if np.allclose(w[ln.idx][:, 1], 1.5)]
    assert len(low) == 4 and len(top) == 4, f"bottom ring stays ({len(low)}), upper copy ({len(top)})"
    assert set(kf.border_ids(face)) == {ln.id for ln in top}, "the surface hangs on the upper copy"
    assert h.v.selection == [fid], "the surface stays selected"
    o.geo.check(strict=True)
    h.save_image("extrude_flaeche.png")


def test_inner_line_moves_with_the_surface(h: H):
    oid, lids = _rect(h)
    fid = ka.curve_surface(h, oid, lids)
    inner = _across(h, oid, lids, fid)
    ka.done(h)
    o = h.sc.core.objects[oid]
    assert o.geo.line(inner).on_surface is not None and o.geo.line(inner).on_surface[0] == fid, "line on the surface"
    assert all(len(o.geo.user()[int(o.geo.line(inner).idx[k])]) > 1 for k in (0, -1)), "ends on the border"
    h.edit_mode("face")
    h.v.selection = [fid]
    h.v._changed()
    _extrude(h, 1.0)
    o = h.sc.core.objects[oid]
    ln = o.geo.line(inner)
    assert np.allclose(o.world()[ln.idx][:, 1], 1.0, atol=1e-6), "inner line moved along"
    user = o.geo.user()
    for k in (0, len(ln.idx) - 1):
        hang = [i for i, _k in user[int(ln.idx[k])] if i != inner]
        assert hang and all(np.allclose(o.world()[o.geo.line(i).idx][:, 1], 1.0) or len(o.geo.line(i).idx) == 2
                            for i in hang), "ends stay connected to the (upper) border"


def test_delete_point_surface_follows_the_bridge(h: H):
    """Ctrl+Del on a lifted point of a line across the surface: the neighbouring points are connected straight, and the
    surface settles onto this straight line (as if the line had been straight before)."""
    from dataclasses import replace
    from sketch_machine.core import move, delete
    oid, lids = _rect(h)
    fid = ka.curve_surface(h, oid, lids)
    inner = _across(h, oid, lids, fid)
    core = h.sc.core
    o = core.objects[oid]
    geo = o.geo.__class__(o.geo.P, tuple(replace(x, node=(0, 5, 10, 15, 20)) if x.id == inner else x
                                         for x in o.geo.lines), o.geo.A)
    core.write(oid, geo=geo)
    o = core.objects[oid]
    core.write(oid, geo=move.points_dragged(o.geo, [(inner, 10)], push=np.array([0, 0.8, 0])))
    ka.done(h)
    o = core.objects[oid]
    assert read.grid_world(o, o.surface(fid))[..., 1].max() > 0.6, "surface follows the lifted point"
    assert delete.points_deleted(core, [(oid, inner, 10)]) == (1, 1, 0)
    ka.done(h)
    o = core.objects[oid]
    bridge = [x for x in o.geo.lines if len(x.idx) == delete.BRIDGE_POINTS]
    assert bridge and bridge[0].on_surface is not None and bridge[0].on_surface[0] == fid, "bridge shapes the surface"
    v = _mesh(h, o, o.surface(fid))[0]
    near = v[np.linalg.norm(v[:, [0, 2]] - [1.0, 1.0], axis=1) < 0.08]
    assert len(near) and np.abs(near[:, 1]).max() < 0.08, f"surface lies on the straight line (y {near[:, 1].max():.3f})"


def test_soft_connecting_line_is_a_net_line(h: H):
    """Open arc extruded: the soft connecting line in the middle (original -> copy, two points) runs from border to
    border of the wall and is its net line – it shapes the surface exactly."""
    from sketch_machine.core import move
    from tests.test_loft import _dist_to_mesh, _size
    h.new_scene()
    oid = ka.object(h)
    t = np.linspace(0, np.pi, 49)
    lid = ka.line(h, oid, np.stack([2 * np.cos(t), np.zeros_like(t), 2 * np.sin(t)], 1))
    ka.done(h)
    _select_lines(h, oid, [lid])
    _extrude(h)
    (o, wall), = _surfaces(h)
    assert wall.kind == kf.KIND and wall.data["net"] and len(wall.data["net"]["v"]) + len(wall.data["net"]["u"]) == 1, \
        wall.data.get("net")
    w = o.world()
    mid = next(ln for ln in o.geo.lines if len(ln.idx) == 2 and abs(w[ln.idx[0], 0]) < 0.1)
    core = h.sc.core
    core.write(oid, geo=move.points_dragged(o.geo, [(mid.id, 1)], push=np.array([0, 0, 0.6])))
    core.step()
    o = core.objects[oid]
    wall = o.surface(wall.id)
    verts, tris = _mesh(h, o, wall)[:2]
    a, b = o.world()[o.geo.line(mid.id).idx]
    pts = a + np.linspace(0, 1, 9)[:, None] * (b - a)
    assert _dist_to_mesh(pts, verts, tris).max() < 0.003 * _size(verts), "wall passes through the connecting line"


def _kink_line(h: H, deg):
    """Open line of two straight pieces with a knot in the middle that kinks by deg -> (object id, line id)."""
    h.new_scene()
    oid = ka.object(h)
    a = np.linspace([-2.0, 0, 0], [0.0, 0, 0], 21)
    t = np.radians(deg)
    b = np.linspace([0.0, 0, 0], [2 * np.cos(t), 0, 2 * np.sin(t)], 21)[1:]
    lid = ka.line(h, oid, np.vstack([a, b]), node=(0, 20, 40))
    ka.done(h)
    return oid, lid


def _verticals(h: H):
    out = 0
    for o, ln in _lines(h):
        p = o.world()[ln.idx]
        d = p[-1] - p[0]
        if np.linalg.norm(d) > 1e-6 and abs(d[1]) > 0.99 * np.linalg.norm(d):
            out += 1
    return out


def test_node_rule_5_and_15_degrees(h: H):
    """Knot below 5°: no connecting line; from 5°: line, surface stays one; from 15°: line and split."""
    for deg, rails, faces in ((3.0, 2, 1), (10.0, 3, 1), (20.0, 3, 2)):
        oid, lid = _kink_line(h, deg)
        h.frame(h.sc.core.objects[oid].world())
        _select_lines(h, oid, [lid])
        _extrude(h)
        assert _verticals(h) == rails, f"{deg}°: {_verticals(h)} connecting lines instead of {rails}"
        assert len(_surfaces(h)) == faces, f"{deg}°: {len(_surfaces(h))} surfaces instead of {faces}"


def test_extrude_saved_and_opened(h: H):
    """The extrusion is ordinary geometry: after saving and opening the same lines and surfaces."""
    oid, lids = _rect(h)
    _select_lines(h, oid, lids)
    _extrude(h, 0.7)
    again = ka.reopened(h.sc)
    a, b = h.sc.core.objects[oid], again.core.objects[oid]
    assert len(a.geo.lines) == len(b.geo.lines) and len(a.surfaces) == len(b.surfaces) == 4
    for fl in a.surfaces:
        va, vb = read.net_world(a, fl)[0], read.net_world(b, b.surface(fl.id))[0]
        assert va.shape == vb.shape and np.abs(va - vb).max() < 1e-9, fl.name
