"""Operations of the core from which the tools are built (sketch_machine/core/tool.py) – without a window."""
import numpy as np

from sketch_machine import loft
from sketch_machine.core import curve_surface as kf
from sketch_machine.core import tool as wz
from sketch_machine.core.model import Geo, Transform, Scene, with_line, offset, row_from

LEVEL = "core"
N = 9


def segment(a, b, n=N):
    return np.linspace(np.asarray(a, float), np.asarray(b, float), n)


def quad(sz, corner=(0, 0, 0), transform=None, without=()):
    """Object with four edge lines a–d (shared corner points); without: leave out these sides. -> (object, ids)"""
    o = np.asarray(corner, float)
    q = [o, o + [2, 0, 0], o + [2, 0, 2], o + [0, 0, 2]]
    ids = {k: sz.new_id() for k in ("a", "b", "c", "d", "o")}
    g, ends = Geo(), {}
    for k, (i, j) in zip("abcd", ((0, 1), (1, 2), (2, 3), (3, 0))):
        if k in without:
            continue
        users = {pos: ends[e] for pos, e in ((0, i), (N - 1, j)) if e in ends}
        g = with_line(g, ids[k], segment(q[i], q[j]), users=users)
        ends[i], ends[j] = row_from(g, ids[k], 0), row_from(g, ids[k], N - 1)
    return sz.write(ids["o"], name="Quadrat", geo=g, **({"transform": transform} if transform is not None else {})), ids


def test_point_paste_and_split_hold_the_surface(h=None):
    """Insert a point into an edge line: the shape stays. Split the edge line: the surface afterwards names the chain of
    the two pieces and keeps its shape – without a list "who was made from what" on the scene."""
    sz = Scene()
    obj, ids = quad(sz)
    fl = kf.create(obj.geo, sz.new_id(), "F", [ids[k] for k in "abcd"])
    sz.write(obj.id, surfaces=(fl,))
    g0 = obj.grid(obj.surfaces[0])
    geo, position = wz.point_pasted(obj.geo, ids["a"], 3, 0.25)
    sz.write(obj.id, geo=geo)
    obj.geo.check()
    assert len(obj.geo.line(ids["a"]).idx) == N + 1 and position in obj.geo.line(ids["a"]).node
    d = float(np.abs(obj.grid(obj.surfaces[0]) - g0).max())
    assert d < 1e-9, f"an inserted point changed the surface by {d:.2g}"
    new = sz.new_id()
    geo, repl = wz.split(obj.geo, ids["a"], position, new)
    sz.write(obj.id, geo=geo, surfaces=wz.surfaces_with_replacement(obj.surfaces, repl))
    obj.geo.check()
    assert obj.surfaces[0].border[0] == (ids["a"], new), obj.surfaces[0].border
    assert row_from(obj.geo, ids["a"], position) == row_from(obj.geo, new, 0), "the pieces stay connected"
    # (at the cut two lines now meet: a grid point snaps in there – as at every connection point)
    d = float(np.abs(obj.grid(obj.surfaces[0]) - g0).max())
    assert d < 0.02, f"splitting the edge line changed the surface by {d:.2g}"
    # the intersection point is now a point that can be dragged: both pieces and the surface go along
    cut = row_from(obj.geo, new, 0)
    sz.write(obj.id, geo=offset(obj.geo, [cut], [obj.geo.P[cut] + [0, 0.5, 0]]))
    assert float(np.abs(obj.grid(obj.surfaces[0]) - g0).max()) > 0.3
    sz.step()
    assert sz.undo() and not sz.objects


def test_binding_drags_with_if_the_line_a_point_gets(h=None):
    """A line on the surface gets a point: its binding moves along over the location, the surface stays as it
    is (second review M2: before, the line detached from the surface)."""
    sz = Scene()
    obj, ids = quad(sz)
    fl = kf.create(obj.geo, sz.new_id(), "F", [ids[k] for k in "abcd"])
    sz.write(obj.id, surfaces=(fl,))
    lid = sz.new_id()
    on_surface = loft.evaluate_grid(np.stack([np.linspace(8, 30, 7), np.linspace(10, 28, 7)], 1), obj.grid(obj.surfaces[0]), False)
    sz.write(obj.id, geo=with_line(obj.geo, lid, on_surface, on_surface=(fl.id, np.zeros((0, 2)))))
    middle = row_from(obj.geo, lid, 3)
    sz.write(obj.id, geo=offset(obj.geo, [middle], [obj.geo.P[middle] + [0, 0.3, 0]]))
    g1 = obj.grid(obj.surfaces[0])
    geo, _position = wz.point_pasted(obj.geo, lid, 1, 0.5, node=False)
    sz.write(obj.id, geo=geo)
    ln = obj.geo.line(lid)
    assert ln.on_surface is not None and len(ln.on_surface[1]) == 8, "the line detached from the surface"
    d = float(np.abs(obj.grid(obj.surfaces[0]) - g1).max())
    assert d < 0.02, f"the inserted point shifted the surface by {d:.3f}"


def test_foreign_border_line_double_and_objects_merge(h=None):
    """Felix 24.11.: whoever creates a surface with the edge line of another object gets a copy of the line in the
    object of the surface. The copy remembers its origin, but does not follow the original. If the objects are
    merged and both still lie congruent, they become one line again; if one is deformed, both stay."""
    for deform in (False, True):
        sz = Scene()
        w = np.radians(25)
        turn = np.array([[np.cos(w), 0, np.sin(w)], [0, 1, 0], [-np.sin(w), 0, np.cos(w)]])
        a, ia = quad(sz, without=("d",), transform=Transform(turn, [3, 0, 1]))  # three sides; the fourth lies in the other object
        b = sz.write(sz.new_id(), name="B", transform=Transform(np.eye(3), [-1, 2, 0]))
        foreign = sz.new_id()
        p_world = a.transform.world(segment([0, 0, 2], [0, 0, 0]))
        sz.write(b.id, geo=with_line(with_line(b.geo, foreign, b.transform.local(p_world)), sz.new_id(),
                                        b.transform.local(np.array([p_world[0], p_world[0] + [0, 1, 0]])),
                                        users={0: 0}))  # in B a second line still hangs on the start of the foreign one
        # duplicate: the copy lies in the object of the surface at the same place in space
        copy = sz.new_id()
        geo = wz.doubled(b, foreign, a, copy)
        geo = kf.model.connected(geo, row_from(geo, ia["c"], N - 1), row_from(geo, copy, 0))
        geo = kf.model.connected(geo, row_from(geo, ia["a"], 0), row_from(geo, copy, N - 1))
        fl = kf.create(geo, sz.new_id(), "F", [ia["a"], ia["b"], ia["c"], copy])
        assert fl is not None
        sz.write(a.id, geo=geo, surfaces=(fl,))
        assert a.geo.line(copy).data[wz.ORIGIN] == (b.id, foreign)
        assert np.allclose(a.transform.world(a.geo.points(a.geo.line(copy))), p_world, atol=1e-12)
        # move the original: the copy (and the surface) stay – what is not in one object does not move together
        g_before = a.grid(a.surfaces[0])
        sz.write(b.id, transform=b.transform.then(np.eye(3), [0, 5, 0]))
        assert a.grid(a.surfaces[0]) is g_before
        sz.write(b.id, transform=b.transform.then(np.eye(3), [0, -5, 0]))
        if deform:
            z = row_from(a.geo, copy, 4)
            sz.write(a.id, geo=offset(a.geo, [z], [a.geo.P[z] + [0, 0.4, 0]]))
        world_before = a.transform.world(a.grid(a.surfaces[0]))
        sz.step()
        parts, report = wz.merged(a, b)
        sz.write(a.id, **parts)
        sz.remove(b.id)
        a.geo.check()
        if deform:
            assert report["merged"] == 0 and report["deformed"] == [(copy, foreign)], report
            assert a.geo.line(copy) is not None and a.geo.line(foreign) is not None, "deformed: both lines stay"
        else:
            assert report == {"merged": 1, "deformed": []}, report
            assert a.geo.line(copy) is None and a.surfaces[0].border[3] == foreign, "the surface hangs on the original"
            end = row_from(a.geo, foreign, 0)
            assert len({lid for lid, _ in a.geo.user()[end]}) == 3, "edge of the surface, original and the line from B share the point"
        d = float(np.abs(a.transform.world(a.grid(a.surfaces[0])) - world_before).max())
        assert d < 1e-9, f"merging changed the surface by {d:.2g}"
        sz.step()
        assert sz.undo() and b.id in sz.objects, "merging is an undo step"
