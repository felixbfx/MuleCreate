"""Moving a surface means: moving all its lines (border, net lines, lines and painting on it). The surface results
from its lines, never the other way round – moved alone it would lie next to them and jump back.
Duplicating takes the same net along: the copy hangs on its own lines."""
import numpy as np

from sketch_machine.core import read, painting
from tests import core_build as ka
from tests.harness import H, line
from tests.test_loft import _F


def _square_with_paint(h):
    """Curve surface 2 × 2 on the ground with two paint strokes on it. -> (object id, _F, [paint stroke ids])"""
    h.new_scene()
    oid = ka.object(h)
    pts = [[0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2], [0, 0, 0]]
    fid = ka.curve_surface(h, oid, [ka.line(h, oid, line(p, q, 8)) for p, q in zip(pts[:-1], pts[1:])])
    core = h.sc.core
    o = core.objects[oid]
    paint = tuple(painting.paint_stroke(o, core.new_id(), line([0.4, 0, z], [1.6, 0, z], 9), 0.05, fid=fid,
                                data={"style": "brush", "seq": k + 1}) for k, z in enumerate((0.6, 1.4)))
    core.write(oid, paint=o.paint + paint)
    ka.done(h)
    return oid, _F(h, oid, fid), [s.id for s in paint]


def _move(h, ids, d, edges=()):
    """Select ids (and edges), move the gizmo target by d – one undo step."""
    h.v.selection, h.v.edge_selection = list(ids), list(edges)
    h.v._changed()
    t = h.v.transform_target
    t.translate(np.asarray(d, float))
    t.end_rigid()
    h.v._changed()


def _paint(h, oid, sid):
    o = h.sc.core.objects[oid]
    return read.points(o, next(s for s in o.paint if s.id == sid))


def test_moving_curve_surface_takes_all_lines_along(h: H):
    oid, patch, paint = _square_with_paint(h)
    on = ka.Ref(h, oid, ka.line(h, oid, line([0.5, 0, 1.0], [1.5, 0, 1.05], 9), on_surface=patch.id))  # real line on it
    ka.done(h)
    border = patch.border()
    before = {c.id: c.points.copy() for c in border + [on]}
    paint0 = {s: _paint(h, oid, s).copy() for s in paint}
    mesh = np.array(patch.fill_mesh()[0])
    d = np.array([0.6, 0.4, -0.3])
    _move(h, [patch.id], d)
    for c in border:
        assert np.allclose(c.points, before[c.id] + d), "border line moves with the surface"
    assert np.allclose(on.points, before[on.id] + d, atol=1e-6), "line on the surface moves along"
    for s in paint:
        assert np.allclose(_paint(h, oid, s), paint0[s] + d, atol=1e-4), "painting moves along"
    assert np.allclose(np.asarray(patch.fill_mesh()[0]), mesh + d, atol=1e-6), "surface lies on its lines again"


def _two_sharing(h):
    """Two curve surfaces side by side with a shared border line (be), in one object. -> (object id, {name: Ref}, [_F])"""
    h.new_scene()
    oid = ka.object(h)
    p = {k: np.array(v, float) for k, v in dict(a=[0, 0, 0], b=[2, 0, 0], c=[4, 0, 0], d=[0, 0, 2], e=[2, 0, 2],
                                                f=[4, 0, 2]).items()}
    names = ("ab", "bc", "de", "ef", "ad", "be", "cf")
    lines = {n: ka.Ref(h, oid, ka.line(h, oid, line(p[n[0]], p[n[1]], 8))) for n in names}
    patches = [_F(h, oid, ka.curve_surface(h, oid, [lines[n].id for n in group]))
               for group in (("ab", "be", "de", "ad"), ("bc", "cf", "ef", "be"))]
    ka.done(h)
    return oid, lines, patches


def test_shared_line_is_moved_only_once(h: H):
    oid, lines, patches = _two_sharing(h)
    before = {n: c.points.copy() for n, c in lines.items()}
    d = np.array([0.0, 1.0, 0.0])
    _move(h, [f.id for f in patches], d)  # both surfaces: the shared line belongs to both
    for n, c in lines.items():
        assert np.allclose(c.points, before[n] + d), f"line {n}: moved exactly once"


def test_surface_and_own_line_selected_moved_once(h: H):
    oid, lines, patches = _two_sharing(h)
    before = {n: c.points.copy() for n, c in lines.items()}
    d = np.array([0.0, 1.0, 0.0])
    h.edit_mode("edge")
    _move(h, [patches[0].id], d, [("line", oid, lines["ab"].id)])
    for n in ("ab", "be", "de", "ad"):
        assert np.allclose(lines[n].points, before[n] + d), f"line {n}: moved exactly once"
    assert np.allclose(lines["cf"].points, before["cf"]), "far edge of the neighboring surface stays"


def test_neighboring_surface_follows_the_shared_line(h: H):
    oid, lines, patches = _two_sharing(h)
    _move(h, [patches[0].id], [0.0, 1.0, 0.0])
    y = np.asarray(patches[1].fill_mesh()[0])[:, 1]
    assert abs(float(y.max()) - 1.0) < 1e-3 and abs(float(y.min())) < 1e-3, "neighbor: up at the shared line, down far away"


def test_duplicating_copies_the_lines_too(h: H):
    oid, patch, paint = _square_with_paint(h)
    core = h.sc.core
    all_items = lambda: [(o, fl) for o in read.line_objects(core) for fl in o.surfaces]
    n_lines = len(h.curves())
    h.v.selection, h.v.edge_selection = [patch.id], []
    h.v._changed()
    assert h.v.duplicate(), "surface duplicated"
    h.v._changed()
    copies = [(o, fl) for o, fl in all_items() if fl.id != patch.id]
    assert len(copies) == 1
    co, dup = copies[0]
    border = read.border_lines(dup)
    assert len(border) == 4 and not set(border) & set(read.border_lines(patch._fl)), "copy has its own border lines"
    assert all(co.geo.line(i) is not None for i in border)
    assert len(h.curves()) == n_lines * 2, "border and painting copied"
    # move the copy: the original stays where it is
    orig = {c.id: c.points.copy() for c in patch.border()}
    mesh = np.array(patch.fill_mesh()[0])
    # as after Ctrl+D: the copy is selected
    assert dup.id in h.v.selection or any(r[2] in border for r in h.v.edge_selection), "copy is selected"
    t = h.v.transform_target
    t.translate(np.array([3.0, 0.0, 0.0]))
    t.end_rigid()
    h.v._changed()
    assert all(np.allclose(c.points, orig[c.id]) for c in patch.border()), "original lines untouched"
    assert np.allclose(np.asarray(patch.fill_mesh()[0]), mesh), "original surface untouched"
    co, dup = next((o, fl) for o, fl in all_items() if fl.id == dup.id)
    assert np.allclose(np.asarray(read.net_world(co, dup)[0])[:, 0].min(), 3.0, atol=1e-4), "copy moved along with its lines"
