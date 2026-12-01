"""Painting and erasing on the core (sketch_machine/core/painting.py), removing and deleting points
(core/delete.points_removed, points_deleted) – without a window."""
import numpy as np

from sketch_machine.core import delete, painting
from sketch_machine.core.model import Geo, Transform, Scene, with_line, row_from

LEVEL = "core"


def _straight(a, b, n=11):
    return np.linspace(np.asarray(a, float), np.asarray(b, float), n)


def test_paint_stroke_on_the_surface_follows_its(h=None):
    """A paint stroke on a surface of the object carries only its location on it – if the surface is dragged, it goes along;
    beside it (on no surface) it carries its points and normals relative to the object. Undo takes it back."""
    from tests.test_core import quad
    sz = Scene()
    obj, fl, ids = quad(sz, net=False)
    sz.step()
    on_surface = np.array([[0.5, 0, 0.5], [1.0, 0, 1.0], [1.5, 0, 1.2]])
    s = painting.paint_stroke(obj, sz.new_id(), on_surface, 0.03, fid=fl.id, data={"style": "brush", "seq": 1})
    assert s.on_surface is not None and s.on_surface[0] == fl.id and s.points is None, "the stroke is not bound to the surface"
    plane = sz.new_id()
    sz.write(plane, kind="plane", name="Ebene")
    free = painting.paint_stroke(obj, sz.new_id(), [[5, 0, 5], [6, 0, 5]], 0.03, data={"plane": plane},
                           normals=[[0, 1, 0], [0, 1, 0]])
    assert free.on_surface is None and free.data["plane"] == plane and free.data["normals"].shape == (2, 3)
    sz.write(obj.id, paint=obj.paint + (s, free))
    sz.step()
    obj = sz.objects[obj.id]
    assert np.allclose(obj.stroke_points(obj.paint[0]), on_surface, atol=1e-9), "the location on the surface is not the stroke"
    assert painting.next_order(sz) == 2
    # raise the surface (all edge points up by 1): the stroke goes along
    sz.write(obj.id, geo=Geo(obj.geo.P + [0, 1.0, 0], obj.geo.lines, obj.geo.A))
    obj = sz.objects[obj.id]
    assert np.allclose(obj.stroke_points(obj.paint[0]), on_surface + [0, 1, 0], atol=1e-6), "the paint does not follow the surface"
    assert np.array_equal(obj.stroke_points(obj.paint[1]), [[5, 0, 5], [6, 0, 5]])
    sz.step()
    sz.undo()
    sz.undo()
    assert not sz.objects[obj.id].paint
    # normals into a stretched object: with aᵀ, length 1 stays
    transform = Transform(np.diag([2.0, 1.0, 1.0]) @ np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1.0]]), np.zeros(3))
    n = painting.normals_local(transform, [[1.0, 1.0, 0.0]])
    assert np.allclose(np.linalg.norm(n), np.sqrt(2)) and np.allclose(transform.direction(n), [[1, 1, 0]]), "normals converted wrongly"


def test_erase(h=None):
    """Erasing cuts a line into pieces: points at whole spots are the old rows (whoever hung there keeps
    hanging), cut spots get their own; each piece a new id. A paint stroke is cut likewise –
    on a surface with its location on it."""
    g = with_line(Geo(), 1, _straight([0, 0, 0], [10, 0, 0]), node=(0, 5, 10))
    g = with_line(g, 2, _straight([5, 0, -1], [5, 0, 1], 3), users={1: row_from(g, 1, 5)})  # crosses at point 5
    ids = iter(range(100, 200))
    g2, new_items = painting.erased_line(g, 1, [np.array([0, 1, 2, 2.5]), np.array([3.5, 4, 5, 6, 7, 8, 9, 10])], lambda: next(ids))
    g2.check(strict=True)
    assert g2.line(1) is None and new_items == [100, 101]
    a, b = g2.line(100), g2.line(101)
    assert np.allclose(g2.points(a)[-1], [2.5, 0, 0]) and np.allclose(g2.points(b)[0], [3.5, 0, 0])
    assert int(b.idx[2]) == row_from(g2, 2, 1), "the crossing no longer hangs on the piece"
    assert 2 in b.node and b.node[0] == 0 and b.node[-1] == len(b.idx) - 1
    # gone entirely
    g3, new_items = painting.erased_line(g, 1, [], lambda: next(ids))
    assert g3.line(1) is None and not new_items
    # paint stroke
    sz = Scene()
    from tests.test_core import quad
    obj, fl, _ids = quad(sz, net=False)
    s = painting.paint_stroke(obj, sz.new_id(), _straight([0.2, 0, 1], [1.8, 0, 1]), 0.03, fid=fl.id, data={"seq": 1})
    pieces = painting.erased_stroke(obj, s, [np.array([0, 1, 2, 3.5]), np.array([6.5, 7, 8, 9, 10])], sz.new_id)
    assert len(pieces) == 2 and all(x.on_surface is not None and x.on_surface[0] == fl.id for x in pieces)
    sz.write(obj.id, paint=pieces)
    obj = sz.objects[obj.id]
    assert np.allclose(obj.stroke_points(obj.paint[0])[-1], [0.2 + 1.6 * 0.35, 0, 1], atol=1e-6)


def test_flipbook_drawing_copy(h=None):
    """Continuing to paint in a new image: the current drawing is copied as a new drawing (new ids, image
    of the target); the old one stays."""
    sz = Scene()
    eb = sz.new_id()
    sz.write(eb, kind="plane", settings={"flipbook": True})
    fb = sz.new_id()
    s = painting.paint_stroke(sz.write(fb, kind="lines", settings={"flipbook": eb}), sz.new_id(), [[0, 0, 0], [1, 0, 0]], 0.02,
                        data={"plane": eb, "frame": 1, "seq": 1})
    sz.write(fb, paint=(s,))
    idmap = painting.drawing_copied(sz, eb, 1, 5)
    z = painting.drawings(sz, eb)
    assert set(z) == {1, 5} and idmap == {s.id: z[5][0][1].id} and z[5][0][1].id != s.id
    assert painting.flipbook_object(sz, eb).id == fb


def test_points_remove_and_delete(h=None):
    """Shift+Del: the point disappears, the line runs anew between the neighbors (same point count); at two
    ends the lines first become one. Ctrl+Del: the pieces at the point disappear up to the neighboring points, with
    two pieces a bridge connects the neighbors. On the corner of a surface without lines on it: the bridge
    closes its outline (core/rebuild.outline_after_delete; more in test_core_rebuild). No node: rejected."""
    sz = Scene()
    oid = sz.new_id()
    angle = np.vstack([_straight([0, 0, 0], [1, 0, 1])[:-1], _straight([1, 0, 1], [2, 0, 0])])
    g = with_line(Geo(), 1, angle, node=(0, 10, 20))
    sz.write(oid, geo=g)
    assert delete.points_removed(sz, [(oid, 1, 10)]) == (1, 0)
    o = sz.objects[oid]
    ln = o.geo.line(1)
    assert ln.node == (0, 20) and len(ln.idx) == 21, "the corner is still there or the point count is different"
    assert o.geo.P[ln.idx[10]][2] < 0.9, "the line does not run anew (the tip is still there)"
    # Ctrl+Del in the middle of a line with three nodes: two pieces gone, bridge between the neighbors
    sz2 = Scene()
    oid2 = sz2.new_id()
    g = with_line(Geo(), 1, _straight([0, 0, 0], [4, 0, 0], 21), node=(0, 5, 10, 15, 20))
    sz2.write(oid2, geo=g)
    made, bridges, rejected = delete.points_deleted(sz2, [(oid2, 1, 10)])
    o2 = sz2.objects[oid2]
    o2.geo.check(strict=True)
    assert (made, bridges, rejected) == (1, 1, 0)
    assert len(o2.geo.lines) == 3, [ln.id for ln in o2.geo.lines]
    br = o2.geo.lines[-1]
    assert np.allclose(o2.geo.points(br)[[0, -1]], [[1, 0, 0], [3, 0, 0]]) and len(br.idx) == delete.BRIDGE_POINTS
    assert all(int(br.idx[k]) in {int(r) for ln in o2.geo.lines[:2] for r in ln.idx} for k in (0, -1)), "the bridge does not hang"
    # corner of a surface: bridge as new edge; a point that is no node: rejected
    from tests.test_core import quad
    sz3 = Scene()
    obj, fl, ids = quad(sz3, net=False)
    assert delete.points_deleted(sz3, [(obj.id, ids["a"], 4)])[2] == 1
    assert delete.points_deleted(sz3, [(obj.id, ids["a"], 0)]) == (1, 1, 0)
    sz3.check(strict=True)
    o3 = sz3.objects[obj.id]
    br = [ln.id for ln in o3.geo.lines if len(ln.idx) == delete.BRIDGE_POINTS]
    assert br and br[0] in [i for e in o3.surface(fl.id).border for i in (e if isinstance(e, tuple) else (e,))]


def test_binding_to_a_fine_grid_is_the_same_with_the_search_tree(h=None):
    """loft.bind on a grid with many triangles takes its candidates from a search tree over the boxes of the triangles
    (painting binds every stroke to its surface when it is put down): exactly the same (row, column) and on/off as the
    full comparison of every point with every triangle - also beside and beyond the border. A stroke that lies on its
    surface never asks for normals (a function: computed only for a stroke that carries its points)."""
    from sketch_machine import loft
    u, v = np.meshgrid(np.linspace(0, 6, 60), np.linspace(0, 3, 30), indexing="ij")
    g = np.stack([u, 0.3 * np.sin(2 * u) * np.cos(3 * v), v], axis=2)  # wavy, 3422 triangles
    rng = np.random.default_rng(7)
    pts = g.reshape(-1, 3)[rng.integers(0, g.shape[0] * g.shape[1], 500)] + rng.normal(0, 0.02, (500, 3))
    pts = np.vstack([pts, [[-1.0, 0, 1], [7.0, 0.2, 2], [3, 2.0, 1.5]]])  # beyond the border, far above
    results = []
    old = loft.BIND_TREE_MIN
    try:
        for limit in (10 ** 9, 0):  # full comparison, search tree
            loft.BIND_TREE_MIN = limit
            loft._BIND_TRIANGLES.clear()
            results.append(loft.bind(pts, None, False, 0.01, g=g))
            results.append(loft.bind(pts, None, False, 0.01, g=g))  # (second time: the remembered triangles)
    finally:
        loft.BIND_TREE_MIN = old
        loft._BIND_TRIANGLES.clear()
    for uv, on in results[1:]:
        assert np.array_equal(uv, results[0][0]) and np.array_equal(on, results[0][1]), "bind differs"
    assert 0 < results[0][1].sum() < len(pts)
    from tests.test_core import quad
    sz = Scene()
    obj, fl, ids = quad(sz, net=False)
    asked = []
    s = painting.paint_stroke(obj, sz.new_id(), [[0.5, 0, 0.5], [1.0, 0, 1.0]], 0.03, fid=fl.id,
                              normals=lambda: asked.append(1) or [[0, 1, 0], [0, 1, 0]])
    assert s.on_surface is not None and not asked, "a stroke on its surface asked for normals"
    s = painting.paint_stroke(obj, sz.new_id(), [[5, 0, 5], [6, 0, 5]], 0.03, fid=fl.id,
                              normals=lambda: asked.append(1) or [[0, 1, 0], [0, 1, 0]])
    assert s.on_surface is None and asked and s.data["normals"].shape == (2, 3)
