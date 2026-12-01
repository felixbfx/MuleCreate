"""Ctrl+G and surfaces on the core: surfaces follow their lines. If ALL lines of a surface move into the new object,
it belongs to it afterwards (with its painting); if only some move, it stays. Merging whole line objects: all their
surfaces are in the one object afterwards – even if the surfaces were selected too."""
import numpy as np

from sketch_machine.core import read
from tests import core_build as ka
from tests.harness import H, line


def _quad(h, oid, x0, z0):
    """Quad of four lines in the object, as a curve surface -> (line ids, surface id)."""
    pts = [[x0, 0, z0], [x0 + 1, 0, z0], [x0 + 1, 0, z0 + 1], [x0, 0, z0 + 1], [x0, 0, z0]]
    lids = [ka.line(h, oid, line(p, q, 6)) for p, q in zip(pts[:-1], pts[1:])]
    return lids, ka.curve_surface(h, oid, lids)


def _two_objects(h):
    """Two line objects A and B, each with two separate quads including a surface."""
    h.new_scene()
    a, b = ka.object(h, name="A"), ka.object(h, name="B")
    qa1, qa2 = _quad(h, a, 0, 0), _quad(h, a, 3, 0)
    qb1, qb2 = _quad(h, b, 0, 5), _quad(h, b, 3, 5)
    ka.done(h)
    h.edit_mode("edge")
    h.v.selection, h.v.edge_selection = [], []
    h.v._changed()
    return a, b, qa1, qa2, qb1, qb2


def _owner(h, fid):
    hit = read.find(h.sc.core, fid)
    return hit[0].id if hit is not None else None


def _lines(h, oid):
    return [ln.id for ln in h.sc.core.objects[oid].geo.lines]


def _line_objects(h):
    return [o.id for o in h.sc.core.objects.values() if o.kind == "lines"]


def test_one_quad_each_from_two_objects_into_a_third(h: H):
    a, b, qa1, qa2, qb1, qb2 = _two_objects(h)
    core = h.sc.core
    nulls = len([o for o in core.objects.values() if o.kind == "null"])
    h.v.edge_selection = [("line", a, i) for i in qa1[0]] + [("line", b, i) for i in qb1[0]]
    h.v.selection = [qa1[1], qb1[1]]  # the surfaces selected too
    h.v.group_selection()
    new = _line_objects(h)[-1]
    assert new not in (a, b) and len(_lines(h, new)) == 8, "third object with the lines of both quads"
    assert _owner(h, qa1[1]) == new and _owner(h, qb1[1]) == new, "both fully described surfaces belong to the new object"
    assert _owner(h, qa2[1]) == a and _owner(h, qb2[1]) == b, "the other surfaces stay"
    assert len(_lines(h, a)) == 4 and len(_lines(h, b)) == 4, "the originals remain"
    assert len([o for o in core.objects.values() if o.kind == "null"]) == nulls, "surfaces in the selection create no null"
    h.v.undo()
    assert len(_line_objects(h)) == 2, "one undo step"


def test_surface_moves_even_without_being_selected(h: H):
    a, b, qa1, qa2, qb1, qb2 = _two_objects(h)
    h.v.edge_selection = [("line", a, i) for i in qa1[0]]
    h.v.group_selection()
    new = _line_objects(h)[-1]
    assert _owner(h, qa1[1]) == new, "all four lines moved: the surface belongs to the new object"
    assert _owner(h, qa2[1]) == a


def test_partially_selected_the_surface_stays(h: H):
    a, b, qa1, qa2, qb1, qb2 = _two_objects(h)
    h.v.edge_selection = [("line", a, i) for i in qa1[0][:3]]  # three of four lines
    h.v.selection = [qa1[1]]
    n = len(_line_objects(h))
    h.v.group_selection()
    assert len(_line_objects(h)) == n, "only part of the lines of a surface: nothing moves, no new object"
    assert all(i in _lines(h, a) for i in qa1[0]) and _owner(h, qa1[1]) == a, "surface and its lines stay with A"


def test_painting_of_the_surface_moves_along(h: H):
    from sketch_machine.core import painting
    a, b, qa1, qa2, qb1, qb2 = _two_objects(h)
    core = h.sc.core
    o = core.objects[a]
    sid = core.new_id()
    s = painting.paint_stroke(o, sid, o.transform.local(line([0.2, 0, 0.5], [0.8, 0, 0.5], 6)), 0.02, fid=qa1[1],
                        data={"seq": painting.next_order(core)})
    assert s.on_surface is not None, "painted on the surface"
    core.write(a, paint=o.paint + (s,))
    ka.done(h)
    h.v.edge_selection = [("line", a, i) for i in qa1[0]]
    h.v.group_selection()
    new = _line_objects(h)[-1]
    st = next((x for x in core.objects[new].paint if x.id == sid), None)
    assert st is not None and st.on_surface[0] == qa1[1], "painting on the surface moves into the new object too"


def test_merge_whole_objects_also_with_selected_surfaces(h: H):
    a, b, qa1, qa2, qb1, qb2 = _two_objects(h)
    faces = [q[1] for q in (qa1, qa2, qb1, qb2)]
    h.v.edge_selection = []
    h.v.selection = [a, b] + faces
    h.v.group_selection()
    core = h.sc.core
    assert a in core.objects and b not in core.objects and len(_lines(h, a)) == 16, "one object with all lines"
    assert all(_owner(h, f) == a for f in faces), "all surfaces are in the one object"
    assert all(np.isfinite(read.net_world(core.objects[a], read.find(core, f)[1])[0]).all() for f in faces)
