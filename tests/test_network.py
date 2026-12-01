"""Curve net (F3): points with identity - snapping connects, proximity does not; copies are their own points.
Connected is what names the same row of the point table of an object (tests/core_build.py)."""
import numpy as np

from sketch_machine.core import move, read, model, draw
from sketch_machine.core import tool as wz
from tests import core_build as ka
from tests.harness import H, Qt, line


def _ground(h: H):
    """A line on the ground plane in its own line object -> core_build.Ref."""
    from tests import core_build as ka
    from sketch_machine.core import read
    oid = ka.object(h)
    a = ka.Ref(h, oid, ka.line(h, oid, line([0, 0, 0], [2, 0, 0], 12), plane=read.planes(h.sc.core)[0].id))
    ka.done(h)
    h.camera([1, 0, 1], 6, [0, 1, 0.01])
    return a


def _point(r, k):
    """The point at place k of the line r: (object, row) - connected is what names the same row of the same object."""
    return r.oid, r.pid(k)


def _points(r):
    return {_point(r, k) for k in range(len(r.line.idx))}


def _grad(h, r, k):
    """How many line pieces meet at the point at place k of r (an end counts once, a passing line twice)."""
    o = h.sc.core.objects[r.oid]
    return sum(1 if s in (0, len(o.geo.line(lid).idx) - 1) else 2 for lid, s in o.geo.user()[r.pid(k)])


def test_snapping_at_the_end_connects(h: H):
    a = _ground(h)
    h.stroke_world([[2, 0, 0], [2, 0, 0.7], [2, 0, 1.5]])
    b = h.curves()[-1]
    assert np.allclose(b.points[0], a.points[-1]), "stroke snaps to the line end"
    assert _point(a, -1) == _point(b, 0), "shared point"


def test_proximity_does_not_connect(h: H):
    a = _ground(h)
    h.v.ws.magnet = False  # without snapping: ends just beside it
    try:
        h.stroke_world([[2.0005, 0, 0.0005], [2, 0, 0.7], [2, 0, 1.5]])
    finally:
        h.v.ws.magnet = True
    b = h.curves()[-1]
    assert _point(a, -1) != _point(b, 0)


def test_snapping_mid_line_does_not_split(h: H):
    a = _ground(h)
    h.stroke_world([[1.0, 0, 0], [1.0, 0, 0.7], [1.0, 0, 1.5]])
    curves = h.curves()
    assert len(curves) == 2, f"{len(curves)} lines - the line stays whole, the new stroke is added"
    b = curves[-1]
    a = curves[0]
    ks = a.node()
    mid = [k for k in ks[1:-1] if np.linalg.norm(a.points[k] - b.points[0]) < 1e-6]
    assert mid, "knot at the snap location"
    assert _point(a, mid[0]) == _point(b, 0), "T-junction is a shared point"
    assert _grad(h, b, 0) == 3


def test_corners_while_drawing(h: H):
    """A stroke with a sharp bend: the bend becomes a point (knot) of the line, right at the corner."""
    h.camera([1, 0, 1], 6, [0, 1, 0.01])
    h.v.ws.magnet = False
    try:
        h.stroke_world([[0, 0, 0], [1, 0, 0], [2, 0, 0], [2, 0, 1], [2, 0, 2]])
    finally:
        h.v.ws.magnet = True
    c = h.curves()[-1]
    ks = c.node()
    assert len(ks) == 3, f"one corner detected ({ks})"
    assert np.linalg.norm(c.points[ks[1]] - [2, 0, 0]) < 0.05, "the corner is at the bend"


def test_connection_display(h: H):
    a = _ground(h)
    h.stroke_world([[2, 0, 0], [2, 0, 0.7], [2, 0, 1.5]])
    h.edit_mode("point")
    shared, free, plain = h.v._net_marks()
    assert len(shared) == 1 and len(free) == 2, (len(shared), len(free), len(plain))
    h.save_image("netz_punkte.png")


def test_loop_up_to_the_t_junction_and_fill(h: H):
    """Rectangle with a centre line (T-junctions top and bottom): double-click on the left side selects the left half -
    up to the shared points; F fills exactly that (only then are the lines split)."""
    sc = h.sc
    h.camera([1, 0, 1], 6, [0, 1, 0.01])
    for a, b in (([0, 0, 0], [2, 0, 0]), ([2, 0, 0], [2, 0, 2]), ([2, 0, 2], [0, 0, 2]), ([0, 0, 2], [0, 0, 0])):
        h.stroke_world([a, (np.array(a) + np.array(b)) / 2, b])
    h.stroke_world([[1, 0, 0], [1, 0, 1], [1, 0, 2]])
    assert len(h.curves()) == 5, "centre line does not split the rectangle sides"
    h.edit_mode("edge")
    h.v.select_loop(h.scrf([0, 0, 1.0]), "replace")
    assert len(h.v.edge_selection) == 2 and len(h.v.seg_selection) == 2, (h.v.edge_selection, h.v.seg_selection)
    h.key(Qt.Key_F)
    from sketch_machine.core import read
    o = next(o for o in read.line_objects(sc.core) if o.surfaces)
    verts = np.asarray(read.net_world(o, o.surfaces[-1])[0])
    assert np.allclose(verts.max(axis=0), [1, 0, 2], atol=1e-3) and np.allclose(verts.min(axis=0), [0, 0, 0], atol=1e-3)


def _patch_square(h: H, **settings):
    """Curve surface from four slightly arched boundary lines on the ground (like the artist's test: outline -> surface),
    active as drawing surface. -> (object id, surface id, [Ref] of the border)"""
    t = np.linspace(0, 1, 16)
    sides = [np.stack([t * 4, 0.3 * np.sin(t * np.pi), t * 0], 1), np.stack([np.full_like(t, 4), 0.3 * np.sin(t * np.pi), t * 4], 1),
             np.stack([4 - t * 4, 0.3 * np.sin(t * np.pi), np.full_like(t, 4)], 1), np.stack([t * 0, 0.3 * np.sin(t * np.pi), 4 - t * 4], 1)]
    oid = ka.object(h)
    lids = [ka.line(h, oid, sd) for sd in sides]
    fid = ka.curve_surface(h, oid, lids, **settings)
    ka.done(h)
    h.camera([2, 0.2, 2], 9, [0.05, 1, 0.05])
    h.v._activate(fid)
    return oid, fid, [ka.Ref(h, oid, i) for i in lids]


def test_stroke_over_the_surface_edge_ends_on_the_boundary_line(h: H):
    oid, ps, lines = _patch_square(h)
    h.stroke_world([[2.0, 0.3, 2.0], [3.0, 0.3, 2.0], [3.8, 0.3, 2.0], [4.6, 0.0, 2.0], [5.2, 0.0, 2.0]])
    c = h.curves()[-1]
    assert read.plane(c.line) == ps and c.oid == oid
    right = lines[1]
    assert c.pid(-1) in set(right.line.idx.tolist()), "end is a shared point of the boundary line"
    assert len([x for x in h.curves() if not read.is_paint(x.line)]) == 5, "boundary line stays one stroke"


def test_crossing_on_the_same_plane_becomes_a_point(h: H):
    h.camera([1, 0, 1], 6, [0, 1, 0.01])
    h.v.ws.magnet = False
    try:
        h.stroke_world([[0, 0, 1], [1, 0, 1], [2, 0, 1]])
        h.stroke_world([[1, 0, 0], [1, 0, 1], [1, 0, 2]])
    finally:
        h.v.ws.magnet = True
    a, b = h.curves()
    shared = _points(a) & _points(b)
    assert len(shared) == 1, "one shared crossing"
    k = next(k for k in range(len(a.line.idx)) if _point(a, k) in shared)
    assert _grad(h, a, k) == 4 and len(h.curves()) == 2


def test_merely_apparent_crossing_stays_separate(h: H):
    floor = read.planes(h.sc.core)[0].id
    oid = ka.object(h)
    ka.line(h, oid, line([0, 0, 1], [2, 0, 1], 20), plane=floor)
    ka.done(h)
    h.camera([1, 0, 1], 6, [0, 1, 0.01])
    lifted = np.array([[1, 1.0, 0], [1, 1.0, 2]])  # 1 above the ground: seen from above it crosses
    # (the path of drawing: DrawingMixin._write_strokes – crossings are computed by core/draw.stroke in space)
    h.v._write_strokes([(list(np.linspace(lifted[0], lifted[1], 20)), floor)], None, None)
    o = h.sc.core.objects[oid]
    a, b = o.geo.lines[-2:]
    assert not set(a.idx.tolist()) & set(b.idx.tolist()), "an only apparent crossing was connected"


def test_cleanup_crossings_between_planes(h: H):
    from tests import core_build as ka
    from sketch_machine.core import read
    planes = read.planes(h.sc.core)
    oid = ka.object(h)
    a = ka.Ref(h, oid, ka.line(h, oid, line([0, 0, 1], [2, 0, 1], 20), plane=planes[0].id))  # on the ground
    b = ka.Ref(h, oid, ka.line(h, oid, line([1, -1, 1], [1, 1, 1], 20), plane=planes[2].id))  # vertical, through it
    ka.done(h)
    h.v.set_cleanup_global(True)
    try:
        h.v.run_cleanup("crossings")
    finally:
        h.v.set_cleanup_global(False)
    assert _points(a) & _points(b), "crossing in space connected"


def test_welding_connects_ends_lying_on_each_other(h: H):
    from tests import core_build as ka
    oid = ka.object(h)
    a = ka.Ref(h, oid, ka.line(h, oid, line([0, 0, 0], [1, 0, 0], 10)))
    b = ka.Ref(h, oid, ka.line(h, oid, line([1, 0, 0], [1, 0, 1], 10), connect=False))  # own point, but lies exactly on it
    ka.done(h)
    assert a.pid(-1) != b.pid(0)
    h.camera([0.5, 0, 0.5], 4, [0, 1, 0.01])
    h.v.set_cleanup_global(True)
    try:
        h.v.run_cleanup("weld")
    finally:
        h.v.set_cleanup_global(False)
    assert a.pid(-1) == b.pid(0), "welded = connected"


def test_v_snapping_connects(h: H):
    """V while dragging: the dragged end is set exactly onto another point (end or middle of a line) – there it becomes
    one point with it (CoreTarget.connect_at, the same undo step)."""
    from sketch_machine.core.gizmo_target import CoreTarget
    oid = ka.object(h)
    a = ka.Ref(h, oid, ka.line(h, oid, line([0, 0, 0], [1, 0, 0], 10)))
    b = ka.Ref(h, oid, ka.line(h, oid, line([1.0, 0, 0.5], [1, 0, 1], 10)))
    ka.done(h)
    target = CoreTarget(h.sc, [], {oid: ([b.id], [], [])})
    target.translate(np.array([0.0, 0.0, -0.5]))  # like a V drag: end exactly onto the other end
    target.connect_at(a.points[-1])
    target.end_rigid()
    assert a.pid(-1) == b.pid(0)
    d = ka.Ref(h, oid, ka.line(h, oid, line([0.5, 0, 0.6], [0.5, 0, 1.5], 10)))
    ka.done(h)
    target = CoreTarget(h.sc, [], {oid: ([d.id], [], [])})
    target.translate(np.array([0.0, 0.0, -0.6]))  # onto the middle of the line
    target.connect_at(d.points[0])
    target.end_rigid()
    assert d.pid(0) in set(a.line.idx.tolist()), "line middle gets a shared point"


def test_crossing_on_fill_surface_stays_one_point(h: H):
    """The artist's scene (new_topology_v002): second stroke over a fill surface, crosses the first and runs past the
    edge. The outer line gets new points in the process, the surface follows it - the crossing must still remain a
    shared point, and drawing must not throw errors in the image (coloured boxes)."""
    h.load("tests/scenes/net_fill_cross.mule")
    from sketch_machine.core import read
    sc = h.sc
    surf = next(fl.id for o in read.line_objects(sc.core) for fl in o.surfaces)
    h.v._activate(surf)
    a, b = np.array([0.12, 0, -9.19]), np.array([2.54, 0, 2.95])
    d = (b - a) / np.linalg.norm(b - a)
    h.stroke_frames([h.scrf(p) for p in [a + t * (b - a) for t in np.linspace(0.02, 0.98, 30)] + [b + d * 0.6]])
    new = h.curves()[-1]
    first = next(c for c in h.curves() if read.plane(c.line) == surf and c.id != new.id)
    assert _points(first) & _points(new), "crossing is a shared point"
    assert len(new.line.width) == len(new.points) and len(first.line.width) == len(first.points)
    h.edit_mode("point")
    h.save_image("netz_fuellflaeche_kreuz.png")


def _surfaces(h):
    return {fl.id: (o.id, fl) for o in read.line_objects(h.sc.core) for fl in o.surfaces}


def _net(h, fid):
    oid, fl = _surfaces(h)[fid]
    return np.array(read.net_world(h.sc.core.objects[oid], fl)[0])


def _copied(h, fid):
    """Only the surface selected (surface mode), copied and pasted -> id of the pasted surface."""
    h.edit_mode("face")
    h.v.selection = [fid]
    h.v.edge_selection = []
    assert h.v.copy_selection()
    before = set(_surfaces(h))
    h.v.paste()
    new = [f for f in _surfaces(h) if f not in before]
    assert len(new) == 1, f"{len(new)} pasted surfaces"
    return new[0]


def _shifted(h, d):
    """The pasted items are selected with the translate gizmo: move them by d (one undo step)."""
    target = h.v.transform_target
    target.translate(np.asarray(d, float))
    target.end_rigid()
    h.v._changed()


def test_copying_a_surface_as_a_subgraph(h: H):
    """Copy only the surface (surface mode) and paste: the copy takes its net along - boundary lines and a line
    on it -, is internally connected like the original, but not with the original; material and tint come along.
    Moved, the whole copy moves, the original stays."""
    oid, ps, lines = _patch_square(h, material="wood", tint=(0.8, 0.3, 0.2))
    h.stroke_world([[-0.5, 0.3, 2.0], [2.0, 0.3, 2.0], [4.5, 0.3, 2.0]])  # real line across the surface
    across = h.curves()[-1]
    assert read.plane(across.line) == ps
    n_lines = len(h.curves())
    before = {c.id: c.points.copy() for c in h.curves()}
    copy_s = _copied(h, ps)
    coid, cfl = _surfaces(h)[copy_s]
    ofl = _surfaces(h)[ps][1]
    assert cfl.kind == ofl.kind, "copy is a curve surface again"
    assert len(h.curves()) == n_lines + 5, f"{len(h.curves()) - n_lines} new lines instead of 5 (edge + line on it)"
    assert cfl.settings.get("material") == "wood" and tuple(cfl.settings.get("tint")) == (0.8, 0.3, 0.2), \
        "material and tint copied along"
    co = h.sc.core.objects[coid]
    border = read.border_lines(cfl)
    assert len(border) == 4 and not set(border) & {c.id for c in lines}, "edge of the copy = copied lines"
    new_across = list(co.geo.on_surface(copy_s))
    assert len(new_across) == 1, "line on the surface belongs to the copy"
    rows = lambda o, ids: {int(r) for i in ids for r in o.geo.line(i).idx}
    if coid == oid:
        assert not rows(co, border + [new_across[0].id]) & rows(co, [c.id for c in lines] + [across.id]), \
            "not connected to the original"
    ends = {int(new_across[0].idx[0]), int(new_across[0].idx[-1])}
    assert ends <= rows(co, border), "internally connected like the original"
    _shifted(h, [6.0, 0, 0])
    for c in h.curves():
        if c.id in before:
            assert np.allclose(c.points, before[c.id]), "original stays"
    assert _net(h, copy_s)[:, 0].min() > 5.9, "copy moved along completely"


def test_copying_fill_surface_and_tube_as_a_subgraph(h: H):
    """Fill surface (L shape) and tube copied alone: outline or cross-sections and rails come along, the copy
    follows its own lines (not the original)."""
    from sketch_machine.core import loft_surface as lf
    oid = ka.object(h)
    poly = [[0, 0], [4, 0], [4, 1.5], [1.5, 1.5], [1.5, 4], [0, 4]]
    pts = [np.array([x, 0.0, z]) for x, z in poly]
    outline = [ka.line(h, oid, np.linspace(pts[i], pts[(i + 1) % len(pts)], 20)) for i in range(len(pts))]
    fill_s = ka.fill_surface(h, oid, outline)
    t = np.linspace(0, 2 * np.pi, 33)
    rings = [ka.line(h, oid, np.stack([8 + np.cos(t), np.full_like(t, y), np.sin(t)], 1)) for y in (0.0, 2.0, 3.0)]
    ka.done(h)
    h.v.set_select_mode(True)
    h.v.ws.component = "edge"
    h.v.edge_selection = [("line", oid, i) for i in rings]
    h.v._pick_rank = {i: k for k, i in enumerate(rings)}
    h.v._track_pick_order = lambda: None
    tube = h.v.do_loft()
    del h.v._track_pick_order
    o = h.sc.core.objects[oid]
    assert o.surface(tube).kind == lf.KIND, "three rings: a tube"
    for s in (fill_s, tube):
        o = h.sc.core.objects[oid]
        fl = o.surface(s)
        n = len(o.geo.lines.inputs(fl)[2])
        before = len(h.curves())
        mesh0 = _net(h, s).copy()
        c = _copied(h, s)
        assert _surfaces(h)[c][1].kind == fl.kind
        assert len(h.curves()) == before + n, f"{fl.name}: {len(h.curves()) - before} new lines instead of {n}"
        _shifted(h, [0, 0, 10.0])
        assert _net(h, c)[:, 2].min() > mesh0[:, 2].min() + 9.9, f"{fl.name}: copy follows its lines"
        assert np.allclose(_net(h, s), mesh0), f"{fl.name}: original stays"


def test_inserted_point_on_boundary_line_is_connected(h: H):
    """Ctrl+click on a boundary line: the new point lies in the middle of the line and is displayed as connected (filled),
    not as an open or light point."""
    oid, ps, lines = _patch_square(h)
    h.edit_mode("point")
    before = len(h.v._net_marks()[0])
    p = lines[0].points[len(lines[0].points) // 3]
    h.click(h.scr(p), Qt.ControlModifier)
    shared, free, plain = h.v._net_marks()
    assert len(shared) == before + 1 and not plain, (before, len(shared), len(plain))
    assert min(np.linalg.norm(np.array(shared) - p, axis=1)) < 0.05, "the new point is filled"


def test_dragging_a_whole_line_connected_only_via_point_id(h: H):
    """Drag a whole line: a line connected at its end (same row) goes along; one whose end merely happens to lie in the
    same place stays (connected is what shares a point - never the position)."""
    for joined in (True, False):
        h.new_scene()
        oid = ka.object(h)
        a = ka.Ref(h, oid, ka.line(h, oid, line([0, 0, 0], [2, 0, 0], 21)))
        b = ka.Ref(h, oid, ka.line(h, oid, line([2, 0, 0], [2, 0, 2], 21), connect=joined))
        ka.done(h)
        assert (a.pid(-1) == b.pid(0)) == joined
        before = b.points.copy()
        core = h.sc.core
        core.write(oid, geo=move.lines_dragged(core.objects[oid].geo, [a.id], push=np.array([0.0, 1.0, 0.0])))
        ka.done(h)
        moved = float(np.linalg.norm(b.points[0] - before[0]))
        if joined:
            assert moved > 0.99 and np.allclose(b.points[-1], before[-1]), "connected line goes along (soft, end stays)"
        else:
            assert moved == 0.0, "merely lying on top of each other: stays put"


def test_stroke_through_two_nearly_identical_points_connects_both(h: H):
    """Random sequence 3: Two lines each have their own point at almost the same place, a new stroke crosses both. Its
    one point connects all three - formerly the second connection tore the first one off again."""
    oid = ka.object(h)
    first = ka.Ref(h, oid, ka.line(h, oid, line([0, 0, 0], [4, 0, 0], 41)))
    second = ka.Ref(h, oid, ka.line(h, oid, line([2.001, 0, -1], [2.001, 0, 1], 21)))
    stroke = ka.Ref(h, oid, ka.line(h, oid, line([1, 0, -1], [3, 0, 1], 41)))
    core = h.sc.core
    geo = core.objects[oid].geo
    geo, _ = wz.node_at(geo, first.id, [2.0, 0, 0])
    geo, _ = wz.node_at(geo, second.id, [2.001, 0, -0.001])
    tol = 0.0125
    geo, _ = draw.crossed(geo, stroke.id, second.id, tol, 0.2)
    geo, _ = draw.crossed(geo, stroke.id, first.id, tol, 0.2)
    core.write(oid, geo=geo)
    ka.done(h)
    a = min(first.node(), key=lambda k: np.linalg.norm(first.points[k] - [2.0, 0, 0]))
    b = min(second.node(), key=lambda k: np.linalg.norm(second.points[k] - [2.001, 0, 0]))
    shared = set(stroke.line.idx.tolist())
    assert first.pid(a) in shared and second.pid(b) in shared, "all three at the same point"
    assert first.pid(a) == second.pid(b)


def test_old_drag_detaches_explicitly_and_keeps_point_attributes(h: H):
    """Alt drag: the dragged line explicitly detaches (own row), the other stays put; rotation and
    size of the point (point attributes) go along instead of disappearing at the detached part. Without Alt it stays connected."""
    oid = ka.object(h)
    a = ka.Ref(h, oid, ka.line(h, oid, line([0, 0, 0], [2, 0, 0], 9)))
    b = ka.Ref(h, oid, ka.line(h, oid, line([2, 0, 0], [2, 0, 2], 9)))
    core = h.sc.core
    pid = b.pid(0)
    assert pid == a.pid(-1)
    core.write(oid, geo=model.with_attribute(core.objects[oid].geo, pid, (1.0, 0.0, 0.0, 0.0, 2.5)))
    ka.done(h)
    geo = lambda: core.objects[oid].geo
    end = a.points[-1].copy()
    # without Alt: drag whole line b – the end of a comes along
    core.write(oid, geo=move.lines_dragged(geo(), [b.id], push=np.array([0.0, 0.5, 0.0])))
    ka.done(h)
    assert b.pid(0) == a.pid(-1) and np.allclose(a.points[-1], end + [0, 0.5, 0])
    # with Alt: b detaches, a stays
    end = a.points[-1].copy()
    core.write(oid, geo=move.lines_dragged(geo(), [b.id], push=np.array([0.0, 0.0, 1.0]), separate=True))
    ka.done(h)
    assert np.array_equal(a.points[-1], end), "Alt: the other line stays put"
    new = b.pid(0)
    assert new != pid and a.pid(-1) == pid
    assert tuple(geo().attribute(new))[4] == 2.5, "size of the point was lost when separating"
    assert tuple(geo().attribute(pid))[4] == 2.5
    # drag the point alone with Alt
    c = ka.Ref(h, oid, ka.line(h, oid, line([0, 0, 0], [0, 0, 3], 9)))
    ka.done(h)
    assert c.pid(0) == a.pid(0)
    start = a.points[0].copy()
    core.write(oid, geo=move.points_dragged(geo(), [(c.id, 0)], push=np.array([0.3, 0.0, 0.0]), separate=True))
    ka.done(h)
    assert np.array_equal(a.points[0], start) and c.pid(0) != a.pid(0)


def test_whole_line_takes_along_what_is_attached_mid_line(h: H):
    """Felix 24.11.: a whole line also takes along when dragged what is attached in the middle of it (T joint) –
    before, only the ends came along, the T joint tore off."""
    oid = ka.object(h)
    base = ka.Ref(h, oid, ka.line(h, oid, line([0, 0, 0], [4, 0, 0], 41)))
    core = h.sc.core
    geo, k = wz.node_at(core.objects[oid].geo, base.id, [2.0, 0, 0])
    core.write(oid, geo=geo)
    stem = ka.Ref(h, oid, ka.line(h, oid, line([2, 0, 0], [2, 0, 2], 21)))
    ka.done(h)
    assert base.pid(k) == stem.pid(0)
    far = stem.points[-1].copy()
    core.write(oid, geo=move.lines_dragged(core.objects[oid].geo, [base.id], push=np.array([0.0, 0.7, 0.0])))
    ka.done(h)
    assert base.pid(k) == stem.pid(0), "T joint torn off"
    assert np.allclose(stem.points[0], [2.0, 0.7, 0.0])
    assert np.allclose(stem.points[-1], far), "the free end of the attached line stays"
