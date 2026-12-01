"""Curve net (patchnet): every curve surface – whether created with Alt+F, F or as a loft – is the result of its lines.
Lines from border to border (connected to the border at both ends) are net lines: they form the rest shape (Gordon surface,
without them the Coons surface of the border) and lie on a grid row or column; all other lines bend the
surface in between. Shared points have a position on the surface, derived from the net."""
import numpy as np

from sketch_machine import cage, components
from sketch_machine.core import move, model, draw
from sketch_machine.core import fill_surface as ff
from sketch_machine.core import tool as wz
from tests import core_build as ka
from tests.harness import H, line
from tests.test_loft import _F, _dist_to_mesh, _size


def _square_patch(h: H, size=4.0, n=21):
    """Flat square curve surface (y = 0) made of four border lines. -> (surface, [Ref] of the border)"""
    oid = ka.object(h)
    P = [np.array(p, float) for p in ([0, 0, 0], [size, 0, 0], [size, 0, size], [0, 0, size])]
    lids = [ka.line(h, oid, line(a, b, n)) for a, b in zip(P, P[1:] + P[:1])]
    fid = ka.curve_surface(h, oid, lids)
    ka.done(h)
    return _F(h, oid, fid), [ka.Ref(h, oid, i) for i in lids]


def _on_border(h, c, k, border):
    """Connect line end k of c to the border line it lies on (a knot there, then one point)."""
    core = h.sc.core
    geo = core.objects[c.oid].geo
    k = k % len(c.line.idx)
    p = geo.P[c.pid(k)]
    b = min(border, key=lambda o: float(np.linalg.norm(geo.points(geo.line(o.id)) - p, axis=1).min()))
    geo, kb = wz.node_at(geo, b.id, p, tol=1e-6)
    geo = model.connected(geo, model.row_from(geo, b.id, kb), model.row_from(geo, c.id, k))
    core.write(c.oid, geo=geo)


def _line_on(h: H, surf, border, pts, ends=(0, -1)):
    """Real line on the surface; the given ends connected to the border. -> Ref"""
    c = ka.Ref(h, surf.oid, ka.line(h, surf.oid, np.asarray(pts, float), on_surface=surf.id, connect=False))
    for e in ends:
        _on_border(h, c, e, border)
    ka.done(h)
    return c


def _arch(a, b, height, n=41, axis_up=1):
    t = np.linspace(0, 1, n)
    pts = np.asarray(a, float)[None] * (1 - t[:, None]) + np.asarray(b, float)[None] * t[:, None]
    pts[:, axis_up] += height * np.sin(np.pi * t)
    return pts


def test_cross_line_becomes_net_line_and_shapes_round(h: H):
    """Alt+F surface, a raised line across from border to border: it becomes a net line (grid row), the surface passes
    exactly through it and swings round across it – no tent (before: Coons surface + tight bending)."""
    surf, border = _square_patch(h)
    c = _line_on(h, surf, border, _arch([0, 0, 2.0], [4, 0, 2.0], 1.2))
    assert surf.net and len(surf.net["u"]) + len(surf.net["v"]) == 1, "cross line is a net line"
    verts, tris = (np.asarray(x) for x in surf.fill_mesh()[:2])
    size = _size(verts)
    assert _dist_to_mesh(c.points[::2], verts, tris).max() < 0.002 * size, "surface passes through the line"
    g = surf.grid()
    att = surf.attached[c.id]["uv"]
    if surf.net["u"]:
        row = surf.net["u"][0][1]
        assert np.ptp(att[:, 0]) < 1e-9 and att[0, 0] == row, "line lies on a grid row"
        prof = g[:, g.shape[1] // 2]
    else:
        row = surf.net["v"][0][1]
        assert np.ptp(att[:, 1]) < 1e-9 and att[0, 1] == row, "line lies on a grid column"
        prof = g[g.shape[0] // 2]
    k = components.kink_deg(prof[row::-1], prof[row:])
    # round: from 0 to 1.2 and back over 2 + 2 units – a parabola has no kink at the top
    assert k < 12, f"tent: {k:.0f}° kink at the line"


def test_net_in_both_directions(h: H):
    """One line across and one lengthwise, crossing at a shared point: both are net lines, the grid
    follows both (row and column), the surface passes through both."""
    surf, border = _square_patch(h)
    a = _line_on(h, surf, border, _arch([0, 0, 2.0], [4, 0, 2.0], 1.0))
    b = _line_on(h, surf, border, _arch([2.0, 0, 0], [2.0, 0, 4], 1.0))
    core = h.sc.core
    geo, n = draw.crossed(core.objects[surf.oid].geo, b.id, a.id, 1e-3)
    assert n == 1
    core.write(surf.oid, geo=geo)
    ka.done(h)
    assert surf.net and len(surf.net["u"]) == 1 and len(surf.net["v"]) == 1, (surf.net["u"], surf.net["v"])
    verts, tris = (np.asarray(x) for x in surf.fill_mesh()[:2])
    size = _size(verts)
    for c in (a, b):
        assert _dist_to_mesh(c.points[::2], verts, tris).max() < 0.002 * size, f"surface passes through line {c.id}"
    uv = {c.id: surf.attached[c.id]["uv"] for c in (a, b)}
    assert any(np.ptp(u[:, 0]) < 1e-9 for u in uv.values()) and any(np.ptp(u[:, 1]) < 1e-9 for u in uv.values()), \
        "one line on a row, the other on a column"


def test_shared_point_on_the_border_read_exactly(h: H):
    """A free line ends at a border point (only one end at the border – not a net line). If this point is dragged, the
    surface still lies exactly at it and at the line end: the position of the point on the surface comes from the net, not from
    what the line remembered while it was drawn."""
    surf, border = _square_patch(h)
    c = _line_on(h, surf, border, _arch([0, 0, 1.3], [2.5, 0, 1.6], 0.0), ends=(0,))  # drawn on the surface
    assert not (surf.net["u"] or surf.net["v"]), "free line, not a net line"
    o = h.sc.core.objects[surf.oid]
    b, kb = next((lid, j) for lid, j in o.geo.user()[c.pid(0)] if lid != c.id)
    h.sc.core.write(o.id, geo=move.points_dragged(o.geo, [(b, kb)], push=np.array([0.0, 0.8, 0.3])))
    ka.done(h)
    verts, tris = (np.asarray(x) for x in surf.fill_mesh()[:2])
    size = _size(verts)
    b = ka.Ref(h, surf.oid, b)
    for name, pts in (("border point", b.points[kb:kb + 1]), ("line", c.points[::2])):
        d = _dist_to_mesh(pts, verts, tris).max()
        assert d < 0.003 * size, f"{name}: surface {d / size:.2%} off"


def test_new_net_line_everything_stays_in_place(h: H):
    """When a net line is added, the grid is laid out again – a free line on it keeps its place and the surface
    still lies on it."""
    surf, border = _square_patch(h)
    free = _line_on(h, surf, border, _arch([0.6, 0, 0.8], [1.6, 0, 1.0], 0.0), ends=())
    before = free.points.copy()
    _line_on(h, surf, border, _arch([0, 0, 2.6], [4, 0, 2.6], 0.8))
    assert surf.net["u"] or surf.net["v"]
    assert np.array_equal(free.points, before), "lines never move the surface"
    verts, tris = (np.asarray(x) for x in surf.fill_mesh()[:2])
    assert _dist_to_mesh(free.points[::2], verts, tris).max() < 0.003 * _size(verts), "surface lies on the free line"


def test_old_curve_surfaces_become_net(h: H):
    """Older scene (the artist's topology test): all curve surfaces with a complete border get their net on loading
    and lie on all their lines."""
    h.load("tests/scenes/topology.mule")
    from sketch_machine.core import curve_surface, read
    core = h.sc.core
    patches = [(o, fl) for o in read.line_objects(core) for fl in o.surfaces if fl.kind == curve_surface.KIND]
    assert patches and all(read.has_shape(o, fl) for o, fl in patches)
    for o, fl in patches:
        verts, tris = (np.asarray(x) for x in read.net_world(o, fl)[:2])
        size = _size(verts)
        for ln in [o.geo.line(i) for i in read.border_lines(fl)] + list(o.geo.on_surface(fl.id)):
            if ln is None:
                continue
            d = _dist_to_mesh(read.points(o, ln)[::4], verts, tris).max()
            assert d < 0.01 * size, f"{fl.name}: line {ln.id} {d / size:.2%} off"


def _l_fill(h: H):
    """Flat L-shaped fill surface (y = 0) made of six border lines (F makes a fill surface for it)."""
    oid = ka.object(h)
    P = [np.array(p, float) for p in ([0, 0, 0], [6, 0, 0], [6, 0, 2], [2, 0, 2], [2, 0, 6], [0, 0, 6])]
    lids = [ka.line(h, oid, line(a, b, 25)) for a, b in zip(P, P[1:] + P[:1])]
    fid = ka.fill_surface(h, oid, lids)
    ka.done(h)
    return _F(h, oid, fid), [ka.Ref(h, oid, i) for i in lids]


def test_fill_surface_net_line_shapes_round(h: H):
    """L-shaped fill surface, a raised line from border to border (both ends connected): it shapes the surface like
    a net line – exactly through it and round across it (no tent like before with tightness)."""
    surf, border = _l_fill(h)
    c = _line_on(h, surf, border, _arch([4.0, 0, 0], [4.0, 0, 2], 0.0, n=21))  # across the short arm
    core = h.sc.core
    o = core.objects[surf.oid]
    pts = c.points.copy()
    pts[:, 1] = 0.8 * np.sin(np.linspace(0, np.pi, len(pts)))
    rows = c.line.idx[1:-1]
    core.write(o.id, geo=model.offset(o.geo, rows, o.transform.local(pts[1:-1])))
    ka.done(h)
    o = core.objects[surf.oid]
    fl = o.surface(surf.id)
    assert c.id in ff._net_ids(fl, o.geo), "line from border to border is a net line"
    verts, tris = (np.asarray(x) for x in surf.fill_mesh()[:2])
    d, size = _dist_to_mesh(c.points[::2], verts, tris), _size(verts)
    assert d.max() < 0.003 * size, f"surface {d.max() / size:.2%} off the line"
    # profile along the arm (across the line) at z = 1: round, no kink at the line
    xs = np.linspace(2.4, 5.6, 33)
    uv = cage.bind(np.stack([xs, np.zeros_like(xs), np.ones_like(xs)], 1),
                   cage.build(ff.outline(fl, o.geo), list(fl.data["counts"])), fl.data["rest"])
    prof = o.transform.world(ff.evaluate(fl, o.geo, uv))
    k = int(np.argmin(np.abs(xs - 4.0)))
    kink = components.kink_deg(prof[k::-1], prof[k:])
    assert prof[k, 1] > 0.75, f"surface does not reach the line ({prof[k, 1]:.2f})"
    assert kink < 15, f"tent at the line: {kink:.0f}° kink"  # with tightness (before): 19°, pure sheet: 11°
