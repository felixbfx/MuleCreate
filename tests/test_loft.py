"""Lofts (Shift+F) as a curve surface: robustness of the shape and the grid (feedback loft_test).

An open loft becomes a curve surface (border: first cross section, side line, last cross section, side line);
the middle cross sections are lines on it. The expected shape is that of a loft: across the cross sections smooth
curves through all cross sections (blended circular arcs), no tent between them – also after editing.
"""
import numpy as np

from tests import core_build as ka
from tests.harness import H
from sketch_machine import components, loft
from sketch_machine.core import move, file, read, model
from sketch_machine.core import curve_surface as kf


class _F:
    """A surface at the core through its ids (reads the state of right now): grid and net in the world, net lines,
    bindings – what the tests read from the old surface object."""

    def __init__(self, h, oid, fid):
        self.h, self.oid, self.id = h, oid, fid

    @property
    def _o(self):
        return self.h.sc.core.objects[self.oid]

    @property
    def _fl(self):
        return self._o.surface(self.id)

    def grid(self):
        return read.grid_world(self._o, self._fl)

    def base_grid(self):
        return self._o.transform.world(np.asarray(model.result(self._fl, self._o.geo).basis, float).reshape(-1, 3)) \
            .reshape(np.shape(self.grid()))

    def fill_mesh(self):
        return read.net_world(self._o, self._fl)

    @property
    def net(self):
        return self._fl.data.get("net")

    @property
    def attached(self):
        return {ln.id: {"uv": ln.on_surface[1]} for ln in self._o.geo.on_surface(self.id)}

    def border(self):
        return [ka.Ref(self.h, self.oid, i) for e in self._fl.border for i in kf.members(e)]

    def net_lines(self):
        """The lines of the transverse net lines (e.g. middle cross sections) as ref."""
        return [ka.Ref(self.h, self.oid, i) for ids, _row in self.net["u"] for i in ids]

    @property
    def name(self):
        return self._fl.name


def _lofts(h):
    """The curve surfaces of the scene that arose as a loft (with transverse net lines)."""
    return [_F(h, o.id, fl.id) for o in read.line_objects(h.sc.core) for fl in o.surfaces
            if fl.kind == kf.KIND and fl.data.get("net") and fl.data["net"]["u"]]


def _step(h, oid, **drag):
    """Drag parts through the core (core/move.points_dragged; shift in the world) – one undo step."""
    core = h.sc.core
    o = core.objects[oid]
    drag["push"] = o.transform.inv @ np.asarray(drag["push"], float)
    core.write(oid, geo=move.points_dragged(o.geo, **drag))
    ka.done(h)


def _arc(center, rx, ry, z, n=40, flat=False, a0=0.0, a1=np.pi):
    """Arc in the plane z (upright) or on the ground (flat: in XZ, apex in +z)."""
    t = np.linspace(a0, a1, n)
    cx, cy = center
    if flat:
        return np.stack([cx + rx * np.cos(t), np.zeros(n), z + ry * np.sin(t)], axis=1)
    return np.stack([cx + rx * np.cos(t), cy + ry * np.sin(t), np.full(n, z)], axis=1)


def _loft_from(h: H, sections, node=None):
    """Draw cross sections as lines (core) and loft them like the artist (Shift+F in edge mode, in this order).
    -> (object id, surface id, line ids)"""
    oid = ka.object(h)
    lids = [ka.line(h, oid, np.asarray(pts, float)) if node is None else
            ka.line(h, oid, np.asarray(pts, float), node=node) for pts in sections]
    ka.done(h)
    h.v.set_select_mode(True)
    h.v.ws.component = "edge"
    h.v.edge_selection = [("line", oid, i) for i in lids]
    h.v._pick_rank = {i: k for k, i in enumerate(lids)}
    h.v._track_pick_order = lambda: None
    fid = h.v.do_loft()
    del h.v._track_pick_order
    return oid, fid, lids


def _make_loft(h: H, sections):
    oid, fid, lids = _loft_from(h, sections)
    fl = h.sc.core.objects[oid].surface(fid)
    assert fl is not None and fl.kind == kf.KIND, f"open loft is {getattr(fl, 'kind', None)}, not a curve surface"
    return _F(h, oid, fid), [ka.Ref(h, oid, i) for i in lids]


def _net_row(surf, k=0):
    """Grid row of the k-th cross net line (e.g. middle cross section)."""
    return surf.net["u"][k][1]


def _row_hard(surf, k=1):
    """Hardness along the k-th cross net line (0: bottom border) – from the compute result of the surface."""
    return np.asarray(model.result(surf._fl, surf._o.geo).hardness[2][k], float)


def _size(g):
    return float(np.linalg.norm(np.ptp(np.asarray(g).reshape(-1, 3), axis=0)))


def _seg_dist(p, a, b):
    ab = b - a
    t = np.clip(np.einsum("ij,ij->i", p - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-18), 0, 1)
    return np.linalg.norm(a + ab * t[:, None] - p, axis=1)


def _dist_to_mesh(pts, verts, tris):
    """Distance of each point to the triangle mesh (exact: inside the face, otherwise nearest edge)."""
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    n = np.cross(b - a, c - a)
    nn = np.maximum(np.einsum("ij,ij->i", n, n), 1e-18)
    out = []
    for p in np.asarray(pts, float):
        dot = np.einsum("ij,ij->i", p - a, n)
        q = p - n * (dot / nn)[:, None]
        w0 = np.einsum("ij,ij->i", np.cross(c - b, q - b), n) / nn
        w1 = np.einsum("ij,ij->i", np.cross(a - c, q - c), n) / nn
        inside = (w0 >= 0) & (w1 >= 0) & (1 - w0 - w1 >= 0)
        d = np.where(inside, np.abs(dot) / np.sqrt(nn), np.inf)
        pp = np.broadcast_to(p, a.shape)
        d = np.minimum(d, np.minimum(_seg_dist(pp, a, b), np.minimum(_seg_dist(pp, b, c), _seg_dist(pp, c, a))))
        out.append(float(d.min()))
    return np.array(out)


def _ideal(lines):
    """This is what the loft would look like: smooth curves through the (current) cross sections."""
    secs, _ = loft.prepare([c.points for c in lines])
    return loft.grid(secs)


def _deviation(surf, ideal, inner=0.15):
    """Largest distance of the surface from the ideal loft shape (without the border strips at the side lines)."""
    m = ideal.shape[1]
    lo, hi = int(m * inner), int(m * (1 - inner))
    verts, tris = surf.fill_mesh()[:2]
    pts = ideal[:, lo:hi + 1:3].reshape(-1, 3)
    return float(_dist_to_mesh(pts, verts, tris).max()) / _size(ideal)


UNEVEN = [_arc((0, 0), 1.0, 1.0, 0.0), _arc((0.4, 0), 2.2, 2.8, 1.4, n=55), _arc((0, 0), 1.2, 0.8, 4.0, n=31)]
FLAT_HIGH_FLAT = [_arc((0, 0), 4.0, 3.0, 0.0, flat=True), _arc((0, 0), 4.0, 5.0, 4.0), _arc((0, 0), 4.0, 3.0, 8.0, flat=True)]


def test_loft_shape_smooth_through_uneven_arcs(h: H):
    """Three uneven arcs (size, point count, distance): the surface swings round through all three like a loft."""
    surf, lines = _make_loft(h, UNEVEN)
    dev = _deviation(surf, _ideal(lines))
    assert dev < 0.01, f"surface deviates {dev:.1%} from the loft shape (tent instead of rounding?)"


def test_loft_shape_flat_ends_high_middle_arc(h: H):
    """Like the artist's curve surface 4: first and last arc lie on the ground, the middle one stands high – seen from
    the side a round arc, not a pyramid."""
    surf, lines = _make_loft(h, FLAT_HIGH_FLAT)
    dev = _deviation(surf, _ideal(lines))
    assert dev < 0.01, f"surface deviates {dev:.1%} from the loft shape (tent instead of rounding?)"


def test_loft_grid_follows_the_cross_sections(h: H):
    """Topology: the middle cross section lies on a grid row whose ends sit exactly on the points of the
    side lines; the grid rows do not cross it obliquely."""
    surf, lines = _make_loft(h, UNEVEN)
    g = surf.grid()
    att = surf.attached[lines[1].id]
    rows = np.asarray(att["uv"])[:, 0]
    assert np.ptp(rows) < 0.05, f"middle cross section runs obliquely through the grid (rows {rows.min():.2f} … {rows.max():.2f})"
    row = int(round(rows.mean()))
    ends = lines[1].points[[0, -1]]
    corner = np.array([g[row, 0], g[row, -1]])
    gap = min(np.linalg.norm(corner - ends, axis=1).max(), np.linalg.norm(corner - ends[::-1], axis=1).max())
    assert gap < 1e-3 * _size(g), f"grid row ends {gap:.4f} beside the points of the side lines"


def test_loft_raising_middle_arc_stays_loft(h: H):
    """Raise the middle arc as an edge: the side lines go along at their points, the surface stays on the
    arc and side lines and keeps swinging round (no tent, no gap to the outer line)."""
    surf, lines = _make_loft(h, FLAT_HIGH_FLAT)
    mid = lines[1]
    _step(h, surf.oid, pieces=[(mid.id, 0, len(mid.points) - 1)], push=[0.0, 3.0, 0.0])
    rails = [c for c in surf.border() if c.id not in (lines[0].id, lines[2].id)]
    assert len(rails) == 2
    for r in rails:
        assert min(np.linalg.norm(r.points - p, axis=1).min() for p in mid.points[[0, -1]]) < 1e-6, "side line goes along"
    verts, tris = surf.fill_mesh()[:2]
    size = _size(verts)
    for c in [mid] + rails:
        d = _dist_to_mesh(c.points, verts, tris).max()
        assert d < 0.005 * size, f"surface detaches from line {c.id} ({d / size:.2%})"
    # stay round: no kink at the (soft) cross section across it – the surface goes through cross sections and the
    # softly co-dragged side lines (the difference from the pure loft is distributed smoothly across the width)
    # (compared with the pure loft through the cross sections at the same subdivision: a tight rounding is not a tent)
    g = surf.grid()
    rows = [0, _net_row(surf), g.shape[0] - 1]
    secs, _ = loft.prepare([c.points for c in lines])
    ref = loft.interp_rows(secs, rows)
    row = rows[1]
    for f in (0.25, 0.5, 0.75):
        col, cr = int(round(f * (g.shape[1] - 1))), int(round(f * (ref.shape[1] - 1)))
        k = components.kink_deg(g[row::-1, col], g[row:, col])
        k_ref = components.kink_deg(ref[row::-1, cr], ref[row:, cr])
        assert k < k_ref + 8, f"tent at the cross section: {k:.0f}° kink, loft {k_ref:.0f}° (column {col})"


def _point_pasted(h, surf, ref, position):
    """Ctrl+click: insert a point on the line (core/tool: insert node) -> spot."""
    from sketch_machine.core import tool as wz
    core = h.sc.core
    geo, k = wz.node_inserted(core.objects[surf.oid].geo, ref.id, position, 0.5)
    core.write(surf.oid, geo=geo)
    ka.done(h)
    return k


def test_loft_insert_point_and_slide_changes_nothing(h: H):
    """Insert a point on the middle arc and let it slide (S): the line keeps its shape – so does the surface."""
    surf, lines = _make_loft(h, UNEVEN)
    sc = h.sc
    mid = lines[1]
    before = surf.grid().copy()
    k = _point_pasted(h, surf, mid, len(mid.points) // 2)
    after_insert = surf.grid()
    d = float(np.abs(after_insert - before).max()) / _size(before)
    assert d < 1e-3, f"inserting a point changes the surface ({d:.2%})"
    h.v.point_selection = [("pt", surf.oid, mid.id, k)]
    h.frame(before.reshape(-1, 3))
    start = h.scrf(mid.points[k])
    h.v._begin_slide(start)
    for dx in (6, 14, 25, 40, 25, -10, -30):
        h.v._slide_update(type(start)(start.x() + dx, start.y()))
        g = surf.grid()
        d = float(np.abs(g - before).max()) / _size(before)
        assert d < 2e-3, f"sliding by {dx} px moves the surface by {d:.2%}"
    h.v.finish_slide(True)


def test_loft_dragging_point_shapes_softly(h: H):
    """Drag an inserted point on the middle arc: the surface follows the arc, the grid does not fold."""
    surf, lines = _make_loft(h, UNEVEN)
    mid = lines[1]
    k = _point_pasted(h, surf, mid, len(mid.points) // 3)
    _step(h, surf.oid, points=[(mid.id, k)], push=[0.0, 0.8, 0.3])
    verts, tris = surf.fill_mesh()[:2]
    size = _size(verts)
    d = _dist_to_mesh(mid.points, verts, tris).max()
    assert d < 0.005 * size, f"surface lies {d / size:.2%} beside the dragged arc"
    g = surf.grid()
    for axis in (0, 1):  # neighbouring cell edges never point against each other (no fold)
        e = np.diff(g, axis=axis)
        dots = np.einsum("...i,...i->...", e[:-1] if axis == 0 else e[:, :-1], e[1:] if axis == 0 else e[:, 1:])
        assert dots.min() > 0, f"grid folds (direction {axis})"


def test_loft_save_load_stays_loft(h: H):
    """Saving and loading: the curve surface still knows it is a loft (same shape, cross sections shape it)."""
    import os, tempfile
    surf, lines = _make_loft(h, UNEVEN)
    g = surf.grid().copy()
    path = os.path.join(tempfile.mkdtemp(), "loft.mule")
    h.save(path)
    core = file.open_scene(path)[0].core
    o = core.objects[surf.oid]
    s2 = o.surface(surf.id)
    assert s2.kind == kf.KIND and s2.data["net"] and len(s2.data["net"]["u"]) == 1, "cross section known after loading"
    s2 = type("S", (), {"grid": lambda self: read.grid_world(o, o.surface(surf.id))})()
    d = float(np.abs(s2.grid() - g).max()) / _size(g)
    assert d < 1e-3, f"shape different after loading ({d:.2%})"


def test_loft_old_scene_is_recognized(h: H):
    """The artist's loft_test (saved before v0.99.4, without loft_rows): the lofts are recognized on loading and swing round
    through their middle arc. (Their side lines are saved lines – with the loft shape of that time; the surface
    follows them, so no comparison with a freshly computed loft shape here.)"""
    import os
    path = os.path.join(os.path.dirname(__file__), "scenes", "loft_old.mule")
    h.load(path)
    lofts = _lofts(h)
    assert len(lofts) == 4, f"{len(lofts)} of 4 lofts recognized"
    for s in lofts:
        verts, tris = s.fill_mesh()[:2]
        size = _size(verts)
        for c in [b.points for b in s.net_lines() + s.border()]:
            d = _dist_to_mesh(c, verts, tris).max() / size
            assert d < 0.005, f"{s.name}: {d:.1%} beside one of its lines"
        g = s.grid()
        row = _net_row(s)
        bend = max(components.kink_deg(g[row::-1, c], g[row:, c]) for c in range(2, g.shape[1] - 2, 4))
        # the saved side lines still have the Catmull-Rom shape (before v0.99.14): blended with the circular-arc loft
        # a slight kink remains at the arc (up to ~15°); freshly created lofts: see below (< 5°)
        assert bend < 20, f"{s.name}: kinks at the middle arc ({bend:.0f}°) instead of passing round through it"


def test_loft_fresh_round_through_the_middle_arc(h: H):
    """Freshly created loft (the artist's profiles: flat, high, flat): the surface runs through the middle cross
    section without a kink (circular arcs blended; with Catmull-Rom it was ~19°)."""
    for sections in (FLAT_HIGH_FLAT, UNEVEN):
        h.new_scene()
        surf, _ = _make_loft(h, sections)
        g = surf.grid()
        row = _net_row(surf)
        bend = max(components.kink_deg(g[row::-1, c], g[row:, c]) for c in range(2, g.shape[1] - 2, 4))
        assert bend < 5, f"kinks at the middle cross section ({bend:.1f}°)"


def test_loft_delete_cross_section(h: H):
    """Delete the middle cross section: the surface loses it and stays on all remaining lines (border), nothing
    breaks."""
    surf, lines = _make_loft(h, UNEVEN)
    h.v.edge_selection = [("line", surf.oid, lines[1].id)]
    h.v.selection = []
    h.v.delete_selection()
    assert surf._fl is not None and surf.net is not None and not surf.net["u"]
    g = surf.grid()
    assert np.isfinite(g).all()
    verts, tris = surf.fill_mesh()[:2]
    size = _size(verts)
    for c in surf.border():
        d = _dist_to_mesh(c.points, verts, tris).max()
        assert d < 0.005 * size, f"surface detaches from border line {c.id} ({d / size:.2%})"


def test_loft_raise_undo(h: H):
    """Raise and undo: the same shape as before."""
    surf, lines = _make_loft(h, FLAT_HIGH_FLAT)
    before = surf.grid().copy()
    _step(h, surf.oid, pieces=[(lines[1].id, 0, len(lines[1].points) - 1)], push=[0.0, 2.0, 1.0])
    h.v.undo()
    d = float(np.abs(surf.grid() - before).max()) / _size(before)
    assert d < 1e-6, f"after undo {d:.2%} different"


def test_line_on_surface_slide_changes_nothing(h: H):
    """An ordinary line on the surface (lengthwise, from cross section to cross section): insert a point and slide – the
    surface stays as it is (the line keeps its shape)."""
    surf, lines = _make_loft(h, UNEVEN)
    g = surf.grid()
    col = g[:, g.shape[1] // 3].copy()
    lid = ka.line(h, surf.oid, col, on_surface=surf.id, connect=False)
    ka.done(h)
    assert lid in surf.attached
    line = ka.Ref(h, surf.oid, lid)
    before = surf.grid().copy()
    k = _point_pasted(h, surf, line, len(line.points) // 2)
    h.v.point_selection = [("pt", surf.oid, lid, k)]
    h.frame(before.reshape(-1, 3))
    start = h.scrf(line.points[k])
    h.v._begin_slide(start)
    for dy in (5, 12, 20, -8):
        h.v._slide_update(type(start)(start.x(), start.y() + dy))
        d = float(np.abs(surf.grid() - before).max()) / _size(before)
        assert d < 2e-3, f"sliding by {dy} px moves the surface by {d:.2%}"
    h.v.finish_slide(True)


def test_loft_hard_cross_section_kinks_the_surface(h: H):
    """Set the middle cross section hard (edge mode, Shift+K): the side lines kink at it, the loft is split there
    – the surface has a fold exactly at the cross section and stays on all lines. Soft (Alt+K): round again."""
    surf, lines = _make_loft(h, UNEVEN)
    mid = lines[1]

    def kink():
        g = surf.grid()
        col, row = g.shape[1] // 2, _net_row(surf)
        return components.kink_deg(g[row::-1, col], g[row:, col])
    soft_kink = kink()
    # coarse grid, strong rounding: a few degrees between two grid pieces are not a kink (hard only from 15°)
    assert soft_kink < 12 and not _row_hard(surf).any(), f"round at first ({soft_kink:.0f}°)"
    h.frame(surf.grid().reshape(-1, 3))
    h.edit_mode("edge")
    h.v.edge_selection = [("line", surf.oid, mid.id)]
    before = mid.points.copy()
    h.v.set_hardness(1.0)
    assert np.array_equal(mid.points, before), "the cross section itself stays"
    # fully hard = both sides straight towards the point; how hard that is, the angle tells (a flat side line
    # kinks only ~31° -> 0.55), proportionally across the cross section
    assert _row_hard(surf).max() > 0.99 and _row_hard(surf).min() > 0.5, "cross section is hard"
    assert kink() > 30, f"fold at the cross section ({kink():.0f}°)"
    verts, tris = surf.fill_mesh()[:2]
    size = _size(verts)
    for c in [mid] + surf.border():
        d = _dist_to_mesh(c.points, verts, tris).max()
        assert d < 0.005 * size, f"surface detaches from line {c.id} ({d / size:.2%})"
    h.v.set_hardness(0.0)
    assert not _row_hard(surf).any() and kink() < 12, f"round again ({kink():.0f}°)"


def test_loft_raise_cross_section_as_whole_line(h: H):
    """loft_test_v002: select the middle cross section as a whole line (edge mode) and raise it with the gizmo – the
    side lines run through its ends and must go along (same points stay connected), the surface
    stays on all lines."""
    surf, lines = _make_loft(h, FLAT_HIGH_FLAT)
    mid = lines[1]
    ends = [mid.pid(0), mid.pid(-1)]
    h.edit_mode("edge")
    h.v.edge_selection = [("line", surf.oid, mid.id)]
    target = h.v.transform_target
    for _ in range(3):  # like the gizmo: in steps
        target.translate(np.array([0.0, 1.0, 0.3]))
    target.end_rigid()
    assert [mid.pid(0), mid.pid(-1)] == ends, "ends stay the same points"
    user = h.sc.core.objects[surf.oid].geo.user()
    for z in ends:
        assert len(user[z]) >= 2, "side line went along (same point)"
    verts, tris = surf.fill_mesh()[:2]
    size = _size(verts)
    for c in [mid] + surf.border():
        d = _dist_to_mesh(c.points, verts, tris).max()
        assert d < 0.005 * size, f"surface detaches from line {c.id} ({d / size:.2%})"


def test_fold_gets_hard_light(h: H):
    """Light normals per triangle corner: at a fold (kink from 45°) each side gets its own normal, a
    smooth rounding stays smooth (as averaged)."""
    from sketch_machine import renderer
    u, v = np.meshgrid(np.linspace(-1, 1, 21), np.linspace(0, 1, 11), indexing="ij")
    roof = np.stack([u, 0.8 * (1 - np.abs(u)), v], axis=2)  # roof: 77° kink in the middle
    tube = np.stack([np.cos(u * 1.5), np.sin(u * 1.5), v], axis=2)  # smooth rounding
    for grid, folded in ((roof, True), (tube, False)):
        verts, tris, _ = loft.build(None, False, g=grid)
        corner, split = renderer._corner_normals(verts, tris)
        smooth = renderer._smooth_normals(verts, tris)[tris]
        dev = np.degrees(np.arccos(np.clip(np.einsum("tki,tki->tk", corner, smooth), -1, 1)))
        if folded:
            on_ridge = np.abs(verts[tris][..., 0]) < 1e-9
            a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
            own = np.cross(b - a, c - a)
            own = np.repeat((own / np.linalg.norm(own, axis=1, keepdims=True))[:, None], 3, axis=1)
            off = np.degrees(np.arccos(np.clip(np.einsum("tki,tki->tk", corner, own), -1, 1)))
            assert off[on_ridge].max() < 1.0 and dev[on_ridge].min() > 20, "at the fold: normal of its own side"
            assert split[on_ridge].min() > 0.3 and dev[~on_ridge].max() < 1e-3, (split[on_ridge].min(), dev[~on_ridge].max())
        else:
            assert dev.max() < 0.5 and split.max() < 1e-9, "smooth stays smooth"


def test_loft_hard_cross_section_with_lengthwise_line(h: H):
    """loft_test_v002: hard cross section, above it a line lengthwise from cross section to cross section, connected at the
    crossing. The cross-section row stays exactly on the cross section (no bulge between support points), and
    raising the crossing point deforms the surface softly – no needle, the surface stays on all lines. The cross section
    has more points than support points are taken (as in the scene)."""
    from sketch_machine.core import tool as wz
    surf, lines = _make_loft(h, [FLAT_HIGH_FLAT[0], _arc((0, 0), 4.0, 5.0, 4.0, n=60), FLAT_HIGH_FLAT[2]])
    mid = lines[1]
    h.frame(surf.grid().reshape(-1, 3))
    h.edit_mode("edge")
    h.v.edge_selection = [("line", surf.oid, mid.id)]
    h.v.set_hardness(1.0)
    g = surf.grid()
    c0 = g.shape[1] // 2 + 3
    col = g[:, c0].copy()  # lengthwise, crosses the cross section
    lid = ka.line(h, surf.oid, col, on_surface=surf.id, connect=False)
    core = h.sc.core
    o = core.objects[surf.oid]
    cross = o.transform.local(g[_net_row(surf), c0])
    core.write(surf.oid, geo=wz.connected_at(o.geo, cross, 1e-3 * _size(g) / o.transform.size))
    ka.done(h)
    line = ka.Ref(h, surf.oid, lid)
    g, b = surf.grid(), surf.base_grid()
    size = _size(g)
    row = _net_row(surf)
    dev = float(np.linalg.norm(g[row] - b[row], axis=1).max()) / size
    assert dev < 1e-3, f"cross-section row deviates {dev:.2%}"
    shared = {line.pid(j) for j in line.node()} & {mid.pid(j) for j in mid.node()}
    assert len(shared) == 1, "crossing is a shared point"
    k = next(j for j in line.node() if line.pid(j) in shared)
    top = g[..., 1].max()
    _step(h, surf.oid, points=[(lid, k)], push=[0.0, 1.0, 0.0])
    g = surf.grid()
    assert g[..., 1].max() < top + 1.0 + 0.02 * size, f"needle: surface rises {g[..., 1].max() - top:.2f} instead of 1"
    verts, tris = surf.fill_mesh()[:2]
    for c in [mid, line] + surf.border():
        d = _dist_to_mesh(c.points[::2], verts, tris).max()
        assert d < 0.01 * size, f"surface detaches from line {c.id} ({d / size:.2%})"


def test_loft_v002_cross_section_row_without_bulge(h: H):
    """The artist's loft_test_v002 (hard cross section with 53 points, lengthwise line above it): the cross-section row lies exactly
    on the cross section – before, a grid point between two support points bulged out by 0.39."""
    import os
    h.load(os.path.join(os.path.dirname(__file__), "scenes", "loft_v002.mule"))
    s = _lofts(h)[0]
    g, b = s.grid(), s.base_grid()
    row = _net_row(s)
    dev = float(np.linalg.norm(g[row] - b[row], axis=1).max())
    assert dev < 0.01, f"cross-section row deviates {dev:.3f}"


def test_stroke_over_hard_cross_section(h: H):
    """Stroke with the mouse over a loft with a hard cross section (the artist's procedure): every point of the stroke gets
    its own position on the surface – also on the outer side of the fold, where the perpendicular projection falls beside both
    adjacent triangles (before: nearest grid point, several points on the same spot, surface distorted)."""
    surf, lines = _make_loft(h, FLAT_HIGH_FLAT)
    mid = lines[1]
    h.frame(surf.grid().reshape(-1, 3))
    h.edit_mode("edge")
    h.v.edge_selection = [("line", surf.oid, mid.id)]
    h.v.set_hardness(1.0)
    h.v.edge_selection = []
    h.draw_mode()
    h.v._activate(surf.id)
    h.frame(surf.grid().reshape(-1, 3), back=(0.15, 1.0, 0.1), margin=1.4)
    g = surf.grid()
    col = g[:, g.shape[1] // 2 + 4]
    before = {c.id for c in h.curves()}
    h.stroke_world(np.vstack([(col[0] + (col[0] - col[2]) * 0.6)[None], col, (col[-1] + (col[-1] - col[-3]) * 0.6)[None]]))
    new = [c for c in h.curves() if c.id not in before and c.id in surf.attached]
    assert new, "stroke lies on the surface"
    size = _size(surf.grid())
    for c in new:
        uv = surf.attached[c.id]["uv"]
        dup = len(uv) - len(np.unique(np.round(uv, 6), axis=0))
        assert dup == 0, f"{dup} points share one spot of the surface"
        dev = np.linalg.norm(loft.evaluate_grid(uv, surf.grid(), False) - c.points, axis=1).max() / size
        assert dev < 0.002, f"stroke {dev:.2%} beside the surface"


def test_loft_divide_on_curve_surface(h: H):
    """Alt+D on an open loft (curve surface): whole surface selected -> one new cross line between every pair of
    neighbouring cross sections, exactly on the surface, connected as a net line; the shape stays. Two neighbouring cross
    sections selected -> only between them. Each one undo step (core/rebuild.loft_split)."""
    from tests.harness import Qt
    from sketch_machine.core import rebuild
    surf, lines = _make_loft(h, UNEVEN)
    core = h.sc.core
    before = surf.grid().copy()
    h.edit_mode("face")
    h.v.selection = [surf.id]
    h.v.edge_selection = []
    n = len(core._undo)
    h.v.divide_loft()
    assert len(surf.net["u"]) == 3, f"{len(surf.net['u'])} cross lines instead of 3"
    assert len(core._undo) == n + 1
    core.check(strict=True)
    verts, tris = surf.fill_mesh()[:2]
    dev = float(_dist_to_mesh(before.reshape(-1, 3)[::7], verts, tris).max()) / _size(before)
    assert dev < 0.005, f"shape changes ({dev:.2%})"
    h.edit_mode("edge")
    h.v.selection = []
    rows = rebuild.loft_rows(surf._fl, surf._o.geo)
    h.v.edge_selection = [("line", surf.oid, lines[1].id)] + [("line", surf.oid, i) for i in sorted(rows[3])]
    h.v.divide_loft()
    assert len(surf.net["u"]) == 4, f"{len(surf.net['u'])} cross lines instead of 4"
    core.check(strict=True)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert len(surf.net["u"]) == 1 and np.allclose(surf.grid(), before, atol=1e-9), "Ctrl+Z: not the loft from before"


def test_fold_stays_with_finer_net(h: H):
    """Net resolution finer/coarser (also odd factors): the fold at a hard cross section stays exactly on one
    grid row (before, resampling rounded it off when no new row lay on it)."""
    surf, lines = _make_loft(h, UNEVEN)
    mid = lines[1]
    h.frame(surf.grid().reshape(-1, 3))
    h.edit_mode("edge")
    h.v.edge_selection = [("line", surf.oid, mid.id)]
    h.v.set_hardness(1.0)
    g = surf.grid()
    found = {}
    for factor in (1.0, 1.7, 0.7):  # the net of the surface at this resolution (outliner slider), evenly sampled
        o = surf._o
        mesh = read.net(surf._fl, o.geo, factor, fine=False)
        verts = o.transform.world(mesh[0])
        m2 = int(round((g.shape[1] - 1) * factor)) + 1
        g2 = verts.reshape(-1, m2, 3)
        col = m2 // 2
        found[factor] = max(components.kink_deg(g2[i::-1, col], g2[i:, col]) for i in range(2, len(g2) - 2))
        dist = _dist_to_mesh(mid.points[::3], verts, mesh[1]).max() / _size(verts)
        assert dist < 0.003, f"net x{factor}: surface {dist:.2%} beside the cross section"
    assert found[1.0] > 30, found
    for factor in (1.7, 0.7):
        assert found[factor] > 0.8 * found[1.0], f"net x{factor}: fold {found[factor]:.0f}° instead of {found[1.0]:.0f}°"


def test_loft_lengthwise_lines_at_knots_from_5_degrees(h: H):
    """Cross sections with a point in the middle: kink 3° -> only the side edges, one surface; 10° -> a
    lengthwise line there too, one surface; 20° -> lengthwise line and split along it into two curve surfaces."""
    for deg, rails, faces in ((3.0, 2, 1), (10.0, 3, 1), (20.0, 3, 2)):
        h.new_scene()
        t = np.radians(deg)
        secs = []
        for z in (0.0, 2.0):
            a = np.linspace([-2.0, 0, z], [0.0, 0, z], 21)
            b = np.linspace([0.0, 0, z], [2 * np.cos(t), 2 * np.sin(t), z], 21)[1:]
            secs.append(np.vstack([a, b]))
        oid, _fid, _lids = _loft_from(h, secs, node=(0, 20, 40))
        o = h.sc.core.objects[oid]
        w = o.world()
        along = [ln for ln in o.geo.lines if abs((w[ln.idx[-1]] - w[ln.idx[0]])[2]) > 1.9]
        assert len(along) == rails, f"{deg}°: {len(along)} lengthwise lines instead of {rails}"
        assert len(o.surfaces) == faces, f"{deg}°: {len(o.surfaces)} surfaces instead of {faces}"
        assert all(f.kind == kf.KIND for f in o.surfaces)


def test_loft_square_four_surfaces_circle_one_tube(h: H):
    """Closed: square cross sections (corners 90°) -> four curve surfaces; circles without a hard point -> one tube."""
    from tests.harness import circle
    for shape, faces in (("square", 4), ("circle", 1)):
        h.new_scene()
        secs = []
        for y in (0.0, 2.0):
            if shape == "square":
                q = [[0, y, 0], [1, y, 0], [1, y, 1], [0, y, 1], [0, y, 0]]
                secs.append(np.vstack([np.linspace(a, b, 11)[:-1] for a, b in zip(q, q[1:])] + [np.array([q[0]], float)]))
            else:
                secs.append(circle([0, y, 0], 1.0, 65))
        oid, _fid, _lids = _loft_from(h, secs)
        o = h.sc.core.objects[oid]
        assert len(o.surfaces) == faces, f"{shape}: {len(o.surfaces)} surfaces instead of {faces}"
        if shape == "square":
            for f in o.surfaces:
                v = read.net_world(o, f)[0]
                p = v - v.mean(axis=0)
                assert np.linalg.svd(p, full_matrices=False)[1][2] < 1e-4, f"wall {f.name} not flat"


def _rings_with_points(h: H):
    """Two rings (closed lines) with points at every quarter, like the hull rings of the harbor submarine."""
    oid = ka.object(h)
    t = np.linspace(0, 2 * np.pi, 121)
    rings = []
    for z, r in ((0.0, 1.0), (2.0, 1.6)):
        pts = np.stack([r * np.cos(t), r * np.sin(t), np.full_like(t, z)], axis=1)
        pts[-1] = pts[0]  # (closed)
        rings.append(ka.Ref(h, oid, ka.line(h, oid, pts, node=(0, 30, 60, 90, 120))))
    ka.done(h)
    h.v.set_select_mode(True)
    h.v.ws.component = "edge"
    return oid, rings


def test_loft_through_selected_pieces_takes_only_the_pieces(h: H):
    """Artist 2026-11-24 (harbor, recording 15:49): one piece each of two rings selected, Shift+F – the loft took both
    whole rings and filled a twisted cone. A selected piece is the cross-section: the surface spans only between the
    two pieces. One Ctrl+Z takes back the surface and the split."""
    core = h.sc.core
    st, rings = _rings_with_points(h)
    lines_before = len(core.objects[st].geo.lines)
    h.v.edge_selection = []
    h.v.seg_selection = [("seg", st, c.id, 30, 60) for c in rings]  # the quarter from 90° to 180°: x <= 0, y >= 0
    h.v.do_loft()
    o = core.objects[st]
    assert len(o.surfaces) == 1, "one loft"
    verts = read.net_world(o, o.surfaces[0])[0]
    assert verts[:, 0].max() < 0.02 and verts[:, 1].min() > -0.02, \
        f"surface leaves the selected quarter: x up to {verts[:, 0].max():.2f}, y down to {verts[:, 1].min():.2f}"
    assert verts[:, 0].min() < -1.5 and verts[:, 1].max() > 1.5, "surface reaches over the whole piece"
    assert np.ptp(verts[:, 2]) > 1.99, "from ring to ring"
    h.v.undo()
    o = core.objects[st]
    assert not o.surfaces and len(o.geo.lines) == lines_before, "one undo step: surface gone, rings whole again"


def test_loft_that_fails_leaves_the_lines_unsplit(h: H):
    """A single selected piece is no loft (two cross-sections needed): the line it belongs to stays whole."""
    core = h.sc.core
    st, rings = _rings_with_points(h)
    ids = [ln.id for ln in core.objects[st].geo.lines]
    undo = len(core._undo)
    seg = ("seg", st, rings[0].id, 30, 60)
    h.v.edge_selection = []
    h.v.seg_selection = [seg]
    h.v.do_loft()
    assert not core.objects[st].surfaces
    assert [ln.id for ln in core.objects[st].geo.lines] == ids, "lines unchanged"
    assert len(core._undo) == undo and not core._open, "no undo step left behind"
    assert h.v.seg_selection == [seg], "selection as before"
