"""C4 – rebuild surfaces on the core, without a window (core/rebuild.py): helper surface (freeze, thaw). Every command
is ONE undo step, undo brings back the same blocks, redo the same as after the command; Scene.check(strict)
runs through after every step, saving and opening bring the same snapshot."""
import os
import tempfile

import numpy as np

from sketch_machine.core import file, gizmo_target, painting, model, rebuild
from sketch_machine.core import fill_surface as ff
from sketch_machine.core.model import Geo, Scene, with_line, offset, row_from
from sketch_machine.core.session import Session
from tests.test_core import N, quad

LEVEL = "core"


def _snapshot(core):
    return {i: o.parts() for i, o in core.objects.items()}


def _equal(a, b):
    return a.keys() == b.keys() and all(all(x is y for x, y in zip(a[i], b[i])) for i in a)


def _undo_redo(core, prior, after):
    """Undo brings exactly the blocks from before, redo those from after (the same objects)."""
    assert core.undo() and _equal(_snapshot(core), prior), "undo does not bring the same blocks"
    core.check(strict=True)
    assert core.redo() and _equal(_snapshot(core), after), "redo does not bring the same blocks"
    core.check(strict=True)


def _reopened(core):
    """Save and open (the file as Mule writes it) -> core scene."""
    path = os.path.join(tempfile.mkdtemp(), "umbau.mule")
    file.save(Session(core), path)
    new = file.open_scene(path)[0].core
    new.check(strict=True)
    return new


def _shape(o, fl):
    g = model.grid(fl, o.geo)
    return np.asarray(g[0] if isinstance(g, tuple) else g, float).reshape(-1, 3)


def _fill_quad(sz, size=2.0):
    """Object with a fill surface over a square of four lines. -> (object, surface, ids)"""
    q = [np.array(p, float) for p in ([0, 0, 0], [size, 0, 0], [size, 0, size], [0, 0, size])]
    ids = [sz.new_id() for _ in range(4)]
    g = Geo()
    for k, lid in enumerate(ids):
        users = {0: row_from(g, ids[k - 1], N - 1)} if k else {}
        if k == 3:
            users[N - 1] = row_from(g, ids[0], 0)
        g = with_line(g, lid, np.linspace(q[k], q[(k + 1) % 4], N), users=users)
    fl = ff.create(g, sz.new_id(), "Fill", [(lid, False) for lid in ids])
    o = sz.write(sz.new_id(), name="Fill", geo=g, surfaces=(fl,))
    return o, o.surfaces[0], ids


def _corner_up(sz, o, lid, k, dy):
    """Raise point k of line lid by dy (everything that hangs on it goes along)."""
    z = row_from(o.geo, lid, k)
    return sz.write(o.id, geo=offset(o.geo, [z], [o.geo.P[z] + [0, dy, 0]]))


def test_helper_surface_follows_none_line(h=None):
    """Helper surface on (curve surface and fill surface): it keeps its shape – a dragged-away edge corner and a line
    drawn on it afterwards do not change it; material and bindings stay put. One undo step."""
    for build in (lambda sz: quad(sz), _fill_quad):
        sz = Scene()
        o, fl, ids = build(sz)
        border = ids["a"] if isinstance(ids, dict) else ids[0]
        sz.step()
        before = _shape(o, fl).copy()
        prior = _snapshot(sz)
        assert rebuild.helper_surface_set(sz, [fl.id], True) == {fl.id: "frozen"}
        sz.step()
        sz.check(strict=True)
        after = _snapshot(sz)
        o = sz.objects[o.id]
        fl = o.surface(fl.id)
        assert model.helper_surface(fl) and model.frozen(fl)
        assert o.geo is prior[o.id][5], "freezing touches no line"
        _undo_redo(sz, prior, after)
        # drag an edge corner away: the helper surface stays as it was
        o = _corner_up(sz, sz.objects[o.id], border, 0, 0.7)
        sz.step()
        sz.check(strict=True)
        assert np.array_equal(_shape(o, o.surface(fl.id)), before), "the helper surface follows an edge line"
        assert o.surface(fl.id) is fl, "the frozen surface became another record"
        # save and open: frozen, the same shape
        new = _reopened(sz)
        fl2 = new.objects[o.id].surface(fl.id)
        assert model.frozen(fl2) and np.array_equal(_shape(new.objects[o.id], fl2), before)


def test_draw_and_paint_on_the_helper_surface(h=None):
    """What is drawn or painted on a helper surface lies only on it (data["surface"]) – it does not bind and
    shapes nothing. Paint that hung on it before keeps its location as its own points when freezing; when thawing
    (lines unchanged) it hangs on it again, a line that was drawn on the frozen one is free."""
    sz = Scene()
    o, fl, ids = quad(sz)
    pts = np.array([[0.5, 0.2, 0.5], [1.0, 0.3, 1.0], [1.5, 0.2, 1.2]])
    pts = o.transform.local(pts)
    b = painting.bound(fl, o.geo, pts)
    pts = model.KINDS[fl.kind].evaluate(fl, o.geo, b[0])  # exactly on the surface
    s = painting.paint_stroke(o, sz.new_id(), pts, 0.03, fid=fl.id, data={"style": "brush", "seq": 1})
    assert s.on_surface is not None
    o = sz.write(o.id, paint=(s,))
    sz.step()
    pts = o.stroke_points(o.paint[0])  # where the paint is now
    rebuild.helper_surface_set(sz, [fl.id], True)
    sz.step()
    sz.check(strict=True)
    o = sz.objects[o.id]
    m = o.paint[0]
    assert m.on_surface is None and m.data["surface"] == fl.id and np.allclose(m.points, pts, atol=1e-9), \
        "the paint lost its location when freezing"
    # paint on the frozen one: lies only on it
    s2 = painting.paint_stroke(o, sz.new_id(), pts[::-1], 0.03, fid=fl.id, data={"style": "brush", "seq": 2})
    assert s2.on_surface is None and s2.data["surface"] == fl.id
    # a line on it (like Viewport._write_strokes: data["surface"], no binding) shapes nothing
    before = _shape(o, o.surface(fl.id)).copy()
    lid = sz.new_id()
    o = sz.write(o.id, geo=with_line(o.geo, lid, np.linspace([0.4, 1.0, 0.4], [1.6, 1.0, 1.6], 7), data={"surface": fl.id}),
                    paint=o.paint + (s2,))
    sz.step()
    sz.check(strict=True)
    assert np.array_equal(_shape(o, o.surface(fl.id)), before)
    # thaw: lines unchanged -> on them again; paint bound, the line free
    prior = _snapshot(sz)
    assert rebuild.helper_surface_set(sz, [fl.id], False) == {fl.id: "connected"}
    sz.step()
    sz.check(strict=True)
    after = _snapshot(sz)
    o = sz.objects[o.id]
    f2 = o.surface(fl.id)
    assert not model.frozen(f2) and not model.helper_surface(f2)
    assert all(st.on_surface is not None and st.on_surface[0] == fl.id for st in o.paint), "the paint does not hang on the surface again"
    assert "surface" not in o.geo.line(lid).data and o.geo.line(lid).on_surface is None, "the line is not free"
    assert np.allclose(_shape(o, f2), before, atol=1e-9), "thawing changed the shape"
    _undo_redo(sz, prior, after)
    # on the lines again: an edge corner up, the surface follows
    o = _corner_up(sz, sz.objects[o.id], ids["a"], 0, 0.5)
    assert np.abs(_shape(o, o.surface(fl.id)) - before).max() > 0.4, "the surface does not follow its corner again"


def test_thaw_after_move_stays_fixed(h=None):
    """If the lines no longer lie where they lay when freezing (or the helper surface itself was moved), the
    surface stays in its shape when thawing: again with material, but frozen – nothing jumps."""
    sz = Scene()
    o, fl, ids = quad(sz)
    rebuild.helper_surface_set(sz, [fl.id], True)
    sz.step()
    before = _shape(sz.objects[o.id], fl).copy()
    _corner_up(sz, sz.objects[o.id], ids["c"], 0, 0.4)
    sz.step()
    assert rebuild.helper_surface_set(sz, [fl.id], False) == {fl.id: "fixed"}
    sz.step()
    sz.check(strict=True)
    o = sz.objects[o.id]
    f2 = o.surface(fl.id)
    assert not model.helper_surface(f2) and model.frozen(f2) and np.array_equal(_shape(o, f2), before)
    # moved (gizmo) and back to the old lines: even then it stays where it is now
    sz = Scene()
    o, fl, ids = quad(sz)
    rebuild.helper_surface_set(sz, [fl.id], True)
    sz.step()
    target = gizmo_target.CoreTarget(Session(sz), [], parts={o.id: ([], [], [], [fl.id])})
    target.translate(np.array([0, 0.5, 0]))
    target.end_rigid()
    assert rebuild.helper_surface_set(sz, [fl.id], False) == {fl.id: "fixed"}


def test_gizmo_moved_only_the_helper_surface(h=None):
    """The gizmo on a selected helper surface moves its shape, its lines stay put – one undo step;
    saved and opened it stands at the new location. Also in a rotated, stretched object."""
    transform = model.Transform(np.diag([2.0, 1.0, 1.0]) @ np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1.0]]), np.array([1.0, 2.0, 3.0]))
    sz = Scene()
    o, fl, ids = quad(sz, transform=transform)
    rebuild.helper_surface_set(sz, [fl.id], True)
    sz.step()
    o = sz.objects[o.id]
    world = o.transform.world(_shape(o, o.surface(fl.id)).reshape(-1, 3))
    prior = _snapshot(sz)
    target = gizmo_target.CoreTarget(Session(sz), [], parts={o.id: ([], [], [], [fl.id])})
    lo, hi = target.bounds()
    assert np.allclose(lo, world.min(axis=0)) and np.allclose(hi, world.max(axis=0)), "the gizmo is not at the surface"
    target.translate(np.array([0, 0.25, 0]))
    target.translate(np.array([0, 0.25, 0]))
    target.end_rigid()
    sz.check(strict=True)
    after = _snapshot(sz)
    o = sz.objects[o.id]
    assert o.geo is prior[o.id][5], "the lines of the helper surface moved"
    assert np.allclose(o.transform.world(_shape(o, o.surface(fl.id)).reshape(-1, 3)), world + [0, 0.5, 0], atol=1e-9)
    assert len(sz._undo) == 2, "a drag is not ONE undo step"
    _undo_redo(sz, prior, after)
    new = _reopened(sz)
    o2 = new.objects[o.id]
    assert np.allclose(o2.transform.world(_shape(o2, o2.surface(fl.id)).reshape(-1, 3)), world + [0, 0.5, 0], atol=1e-9)


def test_surface_delete_detaches_what_on_its_lies(h=None):
    """If a helper surface is deleted, what lay only on it (data["surface"]) lies on nothing any more."""
    from sketch_machine.core import delete
    sz = Scene()
    o, fl, ids = quad(sz)
    rebuild.helper_surface_set(sz, [fl.id], True)
    lid = sz.new_id()
    o = sz.write(o.id, geo=with_line(sz.objects[o.id].geo, lid, np.linspace([0.4, 1, 0.4], [1.6, 1, 1.6], 5),
                                        data={"surface": fl.id}))
    sz.step()
    delete.deleted(sz, surfaces=[(o.id, fl.id)])
    sz.step()
    sz.check(strict=True)
    assert "surface" not in sz.objects[o.id].geo.line(lid).data


# --- hang surfaces on their lines again (cleanup) ---

def _without_line(sz, o, lid):
    from sketch_machine.core import delete
    delete.deleted(sz, lines=[(o.id, lid)])
    sz.step()
    return sz.objects[o.id]


def test_curve_surface_again_at_its_border(h=None):
    """A curve surface is missing an edge line (deleted – the surface keeps its rest shape). If a line lies exactly on
    the edge (also as two pieces), "relink" hangs the surface on it: edge names it, the surface follows it
    again. If none lies there, the side stays open. One undo step, save/open."""
    for pieces in (1, 2):
        sz = Scene()
        o, fl, ids = quad(sz, net=False)
        sz.step()
        old = np.array(o.geo.points(o.geo.line(ids["c"])))
        o = _without_line(sz, o, ids["c"])
        assert o.surface(fl.id).data.get("shape") is not None, "test setup: the surface keeps its shape"
        assert rebuild.new_linked(sz, [fl.id]) == [], "without a line on the edge: nothing to link"
        new_items, geo = [], o.geo
        for part in np.array_split(np.arange(len(old)), pieces):
            lid = sz.new_id()
            sl = slice(part[0] - (1 if part[0] else 0), part[-1] + 1)
            geo = with_line(geo, lid, old[sl])
            new_items.append(lid)
        o = sz.write(o.id, geo=geo)
        sz.step()
        prior = _snapshot(sz)
        assert rebuild.new_linked(sz, [fl.id]) == [fl.id]
        sz.step()
        sz.check(strict=True)
        after = _snapshot(sz)
        o = sz.objects[o.id]
        f2 = o.surface(fl.id)
        assert set(kf_ids(f2)) == {ids["a"], ids["b"], ids["d"], *new_items} and "shape" not in f2.data
        _undo_redo(sz, prior, after)
        # the surface follows the new edge line
        before = _shape(o, f2).copy()
        g = sz.objects[o.id].geo
        rows = np.unique(np.concatenate([g.line(i).idx for i in new_items]))
        o = sz.write(o.id, geo=offset(g, rows, g.P[rows] + [0, 0.5, 0]))
        assert np.abs(_shape(o, o.surface(fl.id)) - before).max() > 0.4, "the surface does not follow the new edge line"
        sz.step()
        _reopened(sz)


def kf_ids(fl):
    from sketch_machine.core import curve_surface as kf
    return kf.border_ids(fl)


def test_curve_surface_r_t_not(h=None):
    """If the line no longer lies exactly on the edge (raised), the side stays open."""
    sz = Scene()
    o, fl, ids = quad(sz, net=False)
    old = np.array(o.geo.points(o.geo.line(ids["c"])))
    o = _without_line(sz, o, ids["c"])
    o = sz.write(o.id, geo=with_line(o.geo, sz.new_id(), old + [0, 0.2, 0]))
    sz.step()
    assert rebuild.new_linked(sz, [fl.id]) == []


def test_fill_surface_again_at_its_outline(h=None):
    """A fill surface whose outline is interrupted (a line deleted) keeps its shape. If a line lies exactly
    there, "relink" links the outline anew: the surface follows it again; paint on it stays where it is,
    and follows it afterwards. One undo step, save/open."""
    sz = Scene()
    o, fl, ids = _fill_quad(sz)
    pts = np.array([[0.5, 0.0, 0.5], [1.0, 0.0, 1.0], [1.5, 0.0, 1.2]])
    s = painting.paint_stroke(o, sz.new_id(), pts, 0.03, fid=fl.id, data={"style": "brush", "seq": 1})
    o = sz.write(o.id, paint=(s,))
    sz.step()
    paint_site = o.stroke_points(o.paint[0]).copy()
    old = np.array(o.geo.points(o.geo.line(ids[2])))
    o = _without_line(sz, o, ids[2])
    assert o.surface(fl.id).data.get("shape") is not None, "test setup: the surface keeps its shape"
    assert np.allclose(o.stroke_points(o.paint[0]), paint_site, atol=1e-9), "paint lost on the held shape"
    lid = sz.new_id()
    o = sz.write(o.id, geo=with_line(o.geo, lid, old[::-1]))  # (drawn the other way round)
    sz.step()
    prior = _snapshot(sz)
    assert rebuild.new_linked(sz, [fl.id]) == [fl.id]
    sz.step()
    sz.check(strict=True)
    after = _snapshot(sz)
    o = sz.objects[o.id]
    f2 = o.surface(fl.id)
    assert lid in kf_ids(f2) and "shape" not in f2.data
    assert np.allclose(o.stroke_points(o.paint[0]), paint_site, atol=1e-6), "the paint slipped while linking"
    _undo_redo(sz, prior, after)
    before = _shape(o, f2).copy()
    g = o.geo
    rows = np.asarray(g.line(lid).idx)[3:-3]  # (the middle: the ends do not hang on the neighbors – welding does that)
    o = sz.write(o.id, geo=offset(g, rows, g.P[rows] + [0, 0.5, 0]))
    assert np.abs(_shape(o, o.surface(fl.id)) - before).max() > 0.3, "the surface does not follow the new outline"
    sz.step()
    _reopened(sz)


# --- split loft (Alt+D) ---

def _tube(sz, ring=False):
    """Object with a tube (or a ring) through three (four) circles -> (object, surface, section ids)."""
    from sketch_machine.core import surfaces
    t = np.linspace(0, 2 * np.pi, 33)
    geo, ids = Geo(), []
    transforms = [(0.0, 1.0), (2.0, 1.4), (4.0, 0.9)] if not ring else None
    circles = []
    if ring:
        for k in range(4):
            a = k * np.pi / 2
            middle = np.array([3 * np.cos(a), 0.0, 3 * np.sin(a)])
            u, w = np.array([np.cos(a), 0.0, np.sin(a)]), np.array([0.0, 1.0, 0.0])
            circles.append(middle + np.outer(np.cos(t), u) * 0.8 + np.outer(np.sin(t), w) * 0.8)
    else:
        circles = [np.stack([r * np.cos(t), r * np.sin(t), np.full_like(t, z)], axis=1) for z, r in transforms]
    for p in circles:
        p = p.copy()
        p[-1] = p[0]
        lid = sz.new_id()
        geo = with_line(geo, lid, p)
        ids.append(lid)
    geo, fl, text = surfaces.loft(geo, sz.new_id(), "Loft", [[i] for i in ids], sz.new_id, wrap=ring)
    assert fl is not None, text
    o = sz.write(sz.new_id(), name="Röhre", geo=geo, surfaces=(fl,))
    return o, o.surface(fl.id), ids


def test_loft_split_tube_and_ring(h=None):
    """Alt+D on a tube: in every segment a new section exactly on the surface, a real line and source
    of the loft, joined to the longitudinal lines; the shape stays (almost – the loft now runs through one section
    more). A line on the loft keeps its location. On the ring also the segment from the last to the first section.
    One undo step, save/open."""
    from sketch_machine.core import loft_surface as lf
    for ring in (False, True):
        sz = Scene()
        o, fl, ids = _tube(sz, ring)
        assert fl.kind == lf.KIND
        sz.step()
        before = _shape(o, fl).copy()
        k = len(fl.data["sources"])
        grid_rows = rebuild.loft_rows(fl, o.geo)
        assert [r for r in grid_rows] == [{i} for i in ids]
        prior = _snapshot(sz)
        span = list(range(k)) if ring else list(range(k - 1))
        assert rebuild.loft_split(sz, [(fl.id, span)]) == len(span)
        sz.step()
        sz.check(strict=True)
        after = _snapshot(sz)
        o = sz.objects[o.id]
        f2 = o.surface(fl.id)
        assert len(f2.data["sources"]) == k + len(span) and "shape" not in f2.data
        new_items = [i for i in kf_ids(f2) if i not in ids and i not in {x for ri, _c in f2.data["rails"] for x in kf_ids_entry(f2, ri)}]
        assert len(new_items) == len(span)
        for lid in new_items:  # a shared point at each longitudinal line
            rows = set(int(z) for z in o.geo.line(lid).idx)
            for ri, _c in f2.data["rails"]:
                rail = {int(z) for i in kf_ids_entry(f2, ri) for z in o.geo.line(i).idx}
                assert rows & rail, f"new section {lid} not joined to the longitudinal line"
        size = float(np.linalg.norm(np.ptp(before, axis=0)))
        d = _distance_to_net(o, f2, before[::11])
        assert d < 0.01 * size, f"the shape changes ({d / size:.2%})"
        _undo_redo(sz, prior, after)
        _reopened(sz)


def kf_ids_entry(fl, i):
    from sketch_machine.core import curve_surface as kf
    return kf.members(fl.border[i])


def _distance_to_net(o, fl, pts):
    """Largest distance of the points (relative to the object) from the surface's triangle net (per triangle the plane, otherwise
    the nearest edge)."""
    from sketch_machine.core import read
    verts, tris = read.net(fl, o.geo)[:2]
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    n = np.cross(b - a, c - a)
    nn = np.maximum(np.einsum("ij,ij->i", n, n), 1e-18)

    def segment(p, u, v):
        t = np.clip(np.einsum("ij,ij->i", p - u, v - u) / np.maximum(np.einsum("ij,ij->i", v - u, v - u), 1e-18), 0, 1)
        return np.linalg.norm(u + (v - u) * t[:, None] - p, axis=1)
    out = 0.0
    for p in np.asarray(pts, float):
        dot = np.einsum("ij,ij->i", p - a, n)
        q = p - n * (dot / nn)[:, None]
        w0 = np.einsum("ij,ij->i", np.cross(c - b, q - b), n) / nn
        w1 = np.einsum("ij,ij->i", np.cross(a - c, q - c), n) / nn
        d = np.where((w0 >= 0) & (w1 >= 0) & (1 - w0 - w1 >= 0), np.abs(dot) / np.sqrt(nn), np.inf)
        pp = np.broadcast_to(p, a.shape)
        d = np.minimum(d, np.minimum(segment(pp, a, b), np.minimum(segment(pp, b, c), segment(pp, c, a))))
        out = max(out, float(d.min()))
    return out


def test_loft_split_open_loft(h=None):
    """Open loft (curve surface): between two cross rows a new net line from edge to edge, joined to the edge;
    the shape stays. One undo step."""
    from sketch_machine.core import surfaces
    from sketch_machine.core import curve_surface as kf
    sz = Scene()
    t = np.linspace(0, np.pi, 25)
    geo, ids = Geo(), []
    for z, r in ((0.0, 1.0), (2.0, 1.5), (4.0, 1.0)):
        lid = sz.new_id()
        geo = with_line(geo, lid, np.stack([r * np.cos(t), r * np.sin(t), np.full_like(t, z)], axis=1))
        ids.append(lid)
    geo, fl, text = surfaces.loft(geo, sz.new_id(), "Loft", [[i] for i in ids], sz.new_id)
    assert fl is not None and fl.kind == kf.KIND, text
    o = sz.write(sz.new_id(), name="Bahn", geo=geo, surfaces=(fl,))
    sz.step()
    fl = o.surface(fl.id)
    before = _shape(o, fl).copy()
    n_u = len(fl.data["net"]["u"])
    prior = _snapshot(sz)
    assert rebuild.loft_split(sz, [(fl.id, [0])]) == 1
    sz.step()
    sz.check(strict=True)
    after = _snapshot(sz)
    o = sz.objects[o.id]
    f2 = o.surface(fl.id)
    assert len(f2.data["net"]["u"]) == n_u + 1, "the new line is not a net line"
    size = float(np.linalg.norm(np.ptp(before, axis=0)))
    d = _distance_to_net(o, f2, before[::7])
    assert d < 0.005 * size, f"the shape changes ({d / size:.2%})"
    _undo_redo(sz, prior, after)
    _reopened(sz)


# --- Ctrl+Del on a point at the surface edge ---

def _across_over_the_corner(sz, o, fl, a, d, on_surface=True):
    """A line on the surface that cuts off the corner between the edge lines a (start at the corner) and d (end at the corner)
    – joined to both edge lines (inserted nodes). -> (object, id)"""
    from sketch_machine.core import tool as wz
    geo = o.geo
    pa = geo.points(geo.line(a))[2]
    pd = geo.points(geo.line(d))[-3]
    geo, ka = wz.node_at(geo, a, pa)
    geo, kd = wz.node_at(geo, d, pd)
    lid = sz.new_id()
    geo = with_line(geo, lid, np.linspace(pa, pd, 7), users={0: row_from(geo, a, ka), 6: row_from(geo, d, kd)},
                    on_surface=(fl.id, np.zeros((0, 2))) if on_surface else None)
    return sz.write(o.id, geo=geo), lid


def _covers(o, fl, p):
    """Does the point p (relative to the object, in the plane of the surface) lie on it? (via the triangle net, in xz)"""
    from sketch_machine.core import read
    v, t = read.net(fl, o.geo)[:2]
    a, b, c = (v[t[:, i]][:, [0, 2]] for i in range(3))
    q = np.asarray(p, float)[[0, 2]]

    def side(u, w):
        return (w[:, 0] - u[:, 0]) * (q[1] - u[:, 1]) - (w[:, 1] - u[:, 1]) * (q[0] - u[:, 0])
    s1, s2, s3 = side(a, b), side(b, c), side(c, a)
    return bool((((s1 >= 0) & (s2 >= 0) & (s3 >= 0)) | ((s1 <= 0) & (s2 <= 0) & (s3 <= 0))).any())


def test_corner_delete_bridge(h=None):
    """Ctrl+Del on a corner of a curve surface without lines on it: the pieces at the corner go, a straight
    bridge connects the neighboring points and closes the outline – the surface loses the corner, the rest stays. One
    undo step, save/open."""
    from sketch_machine.core import delete
    from sketch_machine.core import tool as wz
    sz = Scene()
    o, fl, ids = quad(sz, net=False)
    # nodes at the neighbors of the corner so that only one piece per line goes
    geo = o.geo
    geo, _k = wz.node_at(geo, ids["a"], geo.points(geo.line(ids["a"]))[3])
    geo, _k = wz.node_at(geo, ids["d"], geo.points(geo.line(ids["d"]))[-4])
    o = sz.write(o.id, geo=geo)
    sz.step()
    prior = _snapshot(sz)
    assert delete.points_deleted(sz, [(o.id, ids["a"], 0)]) == (1, 1, 0)
    sz.step()
    sz.check(strict=True)
    after = _snapshot(sz)
    o = sz.objects[o.id]
    f2 = o.surface(fl.id)
    assert "shape" not in f2.data and model.result(f2, o.geo) is not None, "the surface holds instead of taking the outline"
    bridge = [ln for ln in o.geo.lines if len(ln.idx) == delete.BRIDGE_POINTS]
    assert len(bridge) == 1 and bridge[0].id in kf_ids(f2), "the bridge is not edge"
    assert not _covers(o, f2, [0.1, 0, 0.1]) and _covers(o, f2, [1.5, 0, 1.5]), "the corner is not gone or the rest is missing"
    _undo_redo(sz, prior, after)
    _reopened(sz)


def test_corner_delete_outline_over_line(h=None):
    """Curve and fill surface with a line on it that cuts off the corner: Ctrl+Del on the corner – the outline
    runs over the line, no bridge; the surface afterwards follows the line as its edge. One undo step, save/open."""
    from sketch_machine.core import delete
    for build, a, d in ((lambda sz: quad(sz, net=False), "a", "d"), (_fill_quad, 0, 3)):
        sz = Scene()
        o, fl, ids = build(sz)
        a, d = (ids[a], ids[d])
        o, across = _across_over_the_corner(sz, o, fl, a, d)
        sz.step()
        n = len(o.geo.lines)
        prior = _snapshot(sz)
        assert delete.points_deleted(sz, [(o.id, a, 0)]) == (1, 0, 0)
        sz.step()
        sz.check(strict=True)
        after = _snapshot(sz)
        o = sz.objects[o.id]
        f2 = o.surface(fl.id)
        assert across in kf_ids(f2) and o.geo.line(across).on_surface is None, "the line did not become edge"
        assert len(o.geo.lines) == n, "a bridge or a piece too many"
        assert not _covers(o, f2, [0.1, 0, 0.1]) and _covers(o, f2, [1.5, 0, 1.5])
        _undo_redo(sz, prior, after)
        # the surface follows its new edge
        g = sz.objects[o.id].geo
        middle = row_from(g, across, 3)
        o = sz.write(o.id, geo=offset(g, [middle], [g.P[middle] + [0, 0.4, 0]]))
        assert np.abs(_shape(o, o.surface(fl.id))[:, 1]).max() > 0.2, "the surface does not follow the new edge"
        sz.step()
        _reopened(sz)


def test_corner_delete_rest_the_path_line_stays_bound(h=None):
    """The path of the new outline takes up only part of a line on the surface: it is split, the piece on the
    path becomes edge, the rest still lies on the surface (bound) and shapes it."""
    from sketch_machine.core import delete
    from sketch_machine.core import tool as wz
    sz = Scene()
    o, fl, ids = quad(sz, net=False)
    geo = o.geo
    pa, pd = geo.points(geo.line(ids["a"]))[2], geo.points(geo.line(ids["d"]))[-3]
    geo, ka = wz.node_at(geo, ids["a"], pa)
    geo, kd = wz.node_at(geo, ids["d"], pd)
    x = (pa + pd) / 2
    l1, l2 = sz.new_id(), sz.new_id()
    empty = (fl.id, np.zeros((0, 2)))
    geo = with_line(geo, l1, np.vstack([np.linspace(pa, x, 5)[:-1], np.linspace(x, [1.0, 0, 1.0], 5)]), node=(0, 4, 8),
                    users={0: row_from(geo, ids["a"], ka)}, on_surface=empty)
    geo = with_line(geo, l2, np.linspace(x, pd, 5), users={0: row_from(geo, l1, 4), 4: row_from(geo, ids["d"], kd)}, on_surface=empty)
    o = sz.write(o.id, geo=geo)
    sz.step()
    assert delete.points_deleted(sz, [(o.id, ids["a"], 0)]) == (1, 0, 0)
    sz.step()
    sz.check(strict=True)
    o = sz.objects[o.id]
    f2 = o.surface(fl.id)
    border = set(kf_ids(f2))
    assert l1 in border and l2 in border, "the path is not edge"
    rest = [ln for ln in o.geo.lines if ln.id not in border and ln.id not in ids.values()]
    assert len(rest) == 1 and rest[0].on_surface is not None and rest[0].on_surface[0] == fl.id, "the rest of the line no longer lies on the surface"
