"""Tests of the new core (sketch_machine/core) – without a window.   Call:  python tests/run.py test_core

They back up the target picture from PLAN_2.md on one kind of surface (curve surface, with Mule's compute kernels):
move, deform, connect/separate, undo, file – and the comparison with what Mule computes today.
"""
import os
import sys
import tempfile
import time

import numpy as np

from sketch_machine import loft, scenefile

LEVEL = "core"

from sketch_machine.core import fill_surface as ff
from sketch_machine.core import curve_surface as kf
from sketch_machine.core.model import (ONE, COUNTER, Geo, Transform, Stroke, Scene, as_tree, from_tree, separated, with_line, without_line, connected,
                     offset, row_from)

N = 9  # points per line


def segment(a, b, n=N):
    return np.linspace(np.asarray(a, float), np.asarray(b, float), n)


def quad(sz, corner=(0, 0, 0), net=True, size=2.0, transform=ONE):
    """Object with a curve surface: four edge lines that share the corner points; with net, plus a transverse and
    a longitudinal line from edge to edge that cross at a shared point. -> (object, surface, ids)"""
    o = np.asarray(corner, float)
    q = [o, o + [size, 0, 0], o + [size, 0, size], o + [0, 0, size]]
    ids = {k: sz.new_id() for k in ("a", "b", "c", "d", "quer", "laengs", "f", "o")}
    g = with_line(Geo(), ids["a"], segment(q[0], q[1]))
    g = with_line(g, ids["b"], segment(q[1], q[2]), users={0: row_from(g, ids["a"], N - 1)})
    g = with_line(g, ids["c"], segment(q[2], q[3]), users={0: row_from(g, ids["b"], N - 1)})
    g = with_line(g, ids["d"], segment(q[3], q[0]), users={0: row_from(g, ids["c"], N - 1), N - 1: row_from(g, ids["a"], 0)})
    fl = kf.create(g, ids["f"], "Kurvenfläche", [ids[k] for k in "abcd"])
    assert fl is not None
    if net:
        m = N // 2
        empty = np.zeros((0, 2))
        middle = (q[0] + q[2]) / 2 + [0, 0.5, 0]  # the crossing lies above the plane: the net arches the surface
        across = np.vstack([segment((q[3] + q[0]) / 2, middle, m + 1)[:-1], segment(middle, (q[1] + q[2]) / 2, m + 1)])
        g = with_line(g, ids["quer"], across, node=(0, m, N - 1), on_surface=(fl.id, empty),
                      users={0: row_from(g, ids["d"], m), N - 1: row_from(g, ids["b"], m)})
        lengthwise = np.vstack([segment((q[0] + q[1]) / 2, middle, m + 1)[:-1], segment(middle, (q[2] + q[3]) / 2, m + 1)])
        g = with_line(g, ids["laengs"], lengthwise, node=(0, m, N - 1), on_surface=(fl.id, empty),
                      users={0: row_from(g, ids["a"], m), m: row_from(g, ids["quer"], m), N - 1: row_from(g, ids["c"], m)})
    obj = sz.write(ids["o"], name="Quadrat", geo=g, surfaces=(fl,), transform=transform)
    obj.geo.check()
    return obj, obj.surfaces[0], ids


def test_create_places_the_net(h=None):
    sz = Scene()
    obj, fl, ids = quad(sz)
    net = fl.data["net"]
    assert [i for e, _ in net["u"] + net["v"] for i in e] in ([ids["quer"], ids["laengs"]], [ids["laengs"], ids["quer"]]), \
        "both lines are recognized as net lines – solely because they share rows with the edge and with each other"
    g = obj.grid(fl)
    assert g.shape == (net["r"], net["m"], 3) and not g.flags.writeable
    # the grid passes exactly through the crossing (shared row of the two net lines)
    cross = obj.geo.P[row_from(obj.geo, ids["quer"], N // 2)]
    assert np.allclose(g[net["u"][0][1], net["v"][0][1]], cross, atol=1e-9)
    # the net lines know their location on the surface (stored on the line)
    uv = obj.geo.line(ids["quer"]).on_surface[1]
    assert uv.shape == (N, 2) and np.allclose(loft.evaluate_grid(uv, g, False), obj.geo.points(obj.geo.line(ids["quer"])), atol=1e-6)


def test_move_is_only_the_transform(h=None):
    sz = Scene()
    obj, fl, ids = quad(sz)
    other, _f2, _i2 = quad(sz, corner=(10, 0, 0))
    g0, geo0, nr = obj.grid(fl), obj.geo, sz.rev
    COUNTER.clear()
    w = np.radians(30)
    a = np.array([[np.cos(w), 0, np.sin(w)], [0, 1, 0], [-np.sin(w), 0, np.cos(w)]])
    sz.write(obj.id, transform=obj.transform.then(a, [5.0, 1.0, 0.0]))
    assert obj.geo is geo0 and obj.surfaces[0] is fl, "geometry and surface are the same parts"
    assert obj.grid(fl) is g0, "the grid still applies"
    assert COUNTER["gitter"] == 0 and COUNTER["nachfuehren"] == 0, f"a surface was touched while moving: {dict(COUNTER)}"
    assert np.allclose(obj.world(), geo0.P @ a.T + [5.0, 1.0, 0.0])
    assert obj.world() is obj.world(), "the world view is computed once"
    changed, gone = sz.changed_since(nr)
    assert changed == [obj] and not gone, "exactly the moved object is reported"
    assert sz.changed_since(sz.rev) == ([], [])
    assert other.rev <= nr


def test_deform_hits_only_the_affected_surface(h=None):
    sz = Scene()
    obj, fl, ids = quad(sz, net=False)
    # second surface in the SAME object, without a shared line
    geo = obj.geo
    q = np.array([[5, 0, 0], [7, 0, 0], [7, 0, 2], [5, 0, 2]], float)
    j = [sz.new_id() for _ in range(5)]
    geo = with_line(geo, j[0], segment(q[0], q[1]))
    geo = with_line(geo, j[1], segment(q[1], q[2]), users={0: row_from(geo, j[0], N - 1)})
    geo = with_line(geo, j[2], segment(q[2], q[3]), users={0: row_from(geo, j[1], N - 1)})
    geo = with_line(geo, j[3], segment(q[3], q[0]), users={0: row_from(geo, j[2], N - 1), N - 1: row_from(geo, j[0], 0)})
    f2 = kf.create(geo, j[4], "Zweite", j[:4])
    sz.write(obj.id, geo=geo, surfaces=obj.surfaces + (f2,))
    fl, f2 = obj.surfaces
    g1, g2 = obj.grid(fl), obj.grid(f2)
    sz.step()
    COUNTER.clear()
    # raise a corner of the first surface: ONE row of the point table – both edge lines at the corner go along
    corner = row_from(obj.geo, ids["a"], N - 1)
    assert corner == row_from(obj.geo, ids["b"], 0), "connected means: the same row"
    sz.write(obj.id, geo=offset(obj.geo, [corner], [[2, 1.0, 0]]))
    la, lb = obj.geo.line(ids["a"]), obj.geo.line(ids["b"])
    assert np.array_equal(obj.geo.points(la)[-1], [2, 1.0, 0]) and np.array_equal(obj.geo.points(lb)[0], [2, 1.0, 0])
    assert obj.surfaces[1] is f2 and obj.grid(f2) is g2, "the uninvolved surface is the same record with the same grid"
    assert obj.surfaces[0] is not fl, "the affected surface is a new record"
    assert COUNTER["gitter"] == 1, f"computed {COUNTER['gitter']} times instead of once"
    g_new = obj.grid(obj.surfaces[0])
    assert not np.allclose(g_new, g1) and np.abs(g_new - [2, 1.0, 0]).sum(axis=-1).min() < 1e-9, "the grid passes through the new corner"
    # the old record kept its old grid (undo needs to compute nothing anew)
    assert sz.undo() and obj.surfaces[0] is fl and obj.grid(fl) is g1 and COUNTER["gitter"] == 1


def test_line_on_the_surface_shapes_it(h=None):
    """As in Mule: a line on the curve surface shapes it. Its location in the surface parameter (uv) is stored on the line and
    stays when it is moved – that is where the surface meets it. The surface never moves a point of a line."""
    sz = Scene()
    obj, fl, ids = quad(sz)
    g = obj.grid(fl)
    net = fl.data["net"]
    lid = sz.new_id()
    uv0 = np.stack([np.linspace(4, 12, 7), np.linspace(5, 9, 7)], 1)
    on_surface = loft.evaluate_grid(uv0, g, False)
    sz.write(obj.id, geo=with_line(obj.geo, lid, on_surface, on_surface=(fl.id, np.zeros((0, 2)))))
    ln = obj.geo.line(lid)
    assert ln.on_surface[1].shape == (7, 2) and np.allclose(ln.on_surface[1], uv0, atol=1e-3), "the line is bound (uv is stored on the line)"
    d = float(np.abs(obj.grid(obj.surfaces[0]) - g).max())
    assert d < 5e-3, f"a line lying on the surface deforms it (by {d:.2g} at edge length 2)"
    # raise a point of the line: the surface follows it at its uv, the line stays where it is put
    row = row_from(obj.geo, lid, 3)
    target = obj.geo.P[row] + [0, 0.3, 0]
    P_before = obj.geo.P
    sz.write(obj.id, geo=offset(obj.geo, [row], [target]))
    g2 = obj.grid(obj.surfaces[0])
    assert np.array_equal(obj.geo.P[row], target) and np.array_equal(np.delete(obj.geo.P, row, 0), np.delete(P_before, row, 0)),         "the surface moved points of lines"
    assert np.array_equal(obj.geo.line(lid).on_surface[1], ln.on_surface[1]), "the line's uv stayed"
    hit = loft.evaluate_grid(ln.on_surface[1][3:4], g2, False)[0]
    assert np.linalg.norm(hit - target) < 0.05 and hit[1] - loft.evaluate_grid(ln.on_surface[1][3:4], g, False)[0][1] > 0.25,         f"the surface did not follow the raised point ({hit} instead of {target})"
    # raise the crossing of the net lines: the same net, the surface passes exactly through the point
    cross = row_from(obj.geo, ids["quer"], N // 2)
    top = obj.geo.P[cross] + [0, 0.8, 0]
    sz.write(obj.id, geo=offset(obj.geo, [cross], [top]))
    g3 = obj.grid(obj.surfaces[0])
    assert obj.surfaces[0].data["net"]["u"] == net["u"] and g3.shape == g.shape, "the same net, just laid out anew"
    assert np.allclose(g3[net["u"][0][1], net["v"][0][1]], top, atol=1e-6), "the surface passes through the dragged net point"
    # come to rest: writing once more without a change computes nothing
    COUNTER.clear()
    sz.write(obj.id, geo=Geo(obj.geo.P, obj.geo.lines))
    assert COUNTER["gitter"] == 0, "same inputs, computed anew anyway"
    # session and file show the same
    new = from_tree(as_tree(sz.snapshot())).objects[obj.id]
    assert np.array_equal(new.grid(new.surfaces[0]), g3)
    # delete a line: its binding is gone with it – nothing to clean up on the surface – and the surface relaxes
    sz.write(obj.id, geo=without_line(obj.geo, lid))
    obj.geo.check()
    assert all(x.id != lid for x in obj.geo.on_surface(fl.id))
    assert not np.allclose(obj.grid(obj.surfaces[0]), g3)


def test_t_joint_goes_with(h=None):
    """Finding 24.11. (harbour, harbour_sketch_006): in the old core a line stayed behind that joins in the middle of a moved
    line – only the line ends were searched. Here there is nothing to search: moving a line as a whole
    means shifting its rows, and whoever names one of those rows goes along – at the end or in the middle."""
    g = with_line(Geo(), 1, [[0, 0, 0], [1, 0, 0], [2, 0, 0]], node=(0, 1, 2))
    g = with_line(g, 2, [[1, 0, 0], [1, 0, 1], [1, 0, 2]], users={0: row_from(g, 1, 1)})  # ends at the MIDDLE point
    g = with_line(g, 3, [[5, 0, 0], [6, 0, 0]])  # unbeteiligt
    rows = [int(r) for r in g.line(1).idx]
    g2 = offset(g, rows, g.P[rows] + [0, 1.0, 0])
    g2.check()
    assert np.array_equal(g2.points(g2.line(2))[0], [1, 1.0, 0]), "the line joined at the intermediate point stayed behind"
    assert np.array_equal(g2.points(g2.line(2))[1:], [[1, 0, 1], [1, 0, 2]]), "its other points stay"
    assert np.array_equal(g2.points(g2.line(3)), g.points(g.line(3)))
    assert row_from(g2, 2, 0) == row_from(g2, 1, 1), "a point id cannot be in two places: it is one row"


def test_fill_surface(h=None):
    """The second kind of surface on the same model: the outline carries the net, a line on the surface shapes it, the
    last shape stays when the outline tears – and move, undo, file apply as with the curve surface."""
    sz = Scene()
    q = np.array([[0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2]], float)
    j = [sz.new_id() for _ in range(7)]
    geo = with_line(Geo(), j[0], segment(q[0], q[1]))
    geo = with_line(geo, j[1], segment(q[1], q[2]), users={0: row_from(geo, j[0], N - 1)})
    geo = with_line(geo, j[2], segment(q[2], q[3]), users={0: row_from(geo, j[1], N - 1)})
    geo = with_line(geo, j[3], segment(q[3], q[0]), users={0: row_from(geo, j[2], N - 1), N - 1: row_from(geo, j[0], 0)})
    fl = ff.create(geo, j[4], "Füllfläche", [(j[0], False), (j[1], False), (j[2], False), (j[3], False)])
    assert fl is not None and fl.data["rest"].shape[1] == 2
    obj = sz.write(j[5], geo=geo, surfaces=(fl,))
    sz.step()
    fl = obj.surfaces[0]
    pts, tris, uv = obj.grid(fl)
    assert len(pts) > 100 and np.abs(pts[:, 1]).max() < 1e-9, "flat outline, flat net"
    # move: nothing is touched
    COUNTER.clear()
    sz.write(obj.id, transform=Transform(np.eye(3), [1, 2, 3]))
    assert obj.surfaces[0] is fl and obj.grid(fl)[0] is pts and COUNTER["gitter"] == 0
    # raise a corner: the net follows the outline
    corner = row_from(obj.geo, j[0], N - 1)
    sz.write(obj.id, geo=offset(obj.geo, [corner], [[2, 0.6, 0]]))
    p2 = obj.grid(obj.surfaces[0])[0]
    assert p2.shape == pts.shape and p2[:, 1].max() > 0.5
    # put a line on the surface (free, without connection to the outline) and raise it in the middle: it shapes the net
    sz.write(obj.id, geo=with_line(obj.geo, j[6], segment([0.5, 0.05, 1.5], [1.2, 0.2, 0.8], 5), on_surface=(fl.id, np.zeros((0, 2)))))
    ln = obj.geo.line(j[6])
    assert len(ln.on_surface[1]) == 5, "the line is bound to the cage"
    before = obj.grid(obj.surfaces[0])[0]
    middle = row_from(obj.geo, j[6], 2)
    sz.write(obj.id, geo=offset(obj.geo, [middle], [obj.geo.P[middle] + [0, 0.4, 0]]))
    after = obj.grid(obj.surfaces[0])[0]
    assert float(np.abs(after - before).max()) > 0.2, "the raised line does not shape the net"
    # move the line: for the fill surface it is then bound anew to the cage (its location moves with it,
    # so does the bump) – unlike the curve surface, where the uv stays
    uv_before = obj.geo.line(j[6]).on_surface[1]
    rows = [int(r) for r in obj.geo.line(j[6]).idx]
    sz.write(obj.id, geo=offset(obj.geo, rows, obj.geo.P[rows] + [0.1, 0, 0.05]))
    assert not np.allclose(obj.geo.line(j[6]).on_surface[1], uv_before), "the moved line was not bound anew"
    after = obj.grid(obj.surfaces[0])[0]
    # file: the same net after loading
    new = from_tree(scenefile.read_binary(_saved(sz))).objects[obj.id]
    assert np.array_equal(new.grid(new.surfaces[0])[0], after), "session and file do not show the same"
    # the outline tears (an edge line gone): the last shape stays – in the record
    sz.step()
    sz.write(obj.id, geo=without_line(obj.geo, j[2]))
    assert "shape" in obj.surfaces[0].data and np.array_equal(obj.grid(obj.surfaces[0])[0], after)
    new = from_tree(scenefile.read_binary(_saved(sz))).objects[obj.id]
    assert np.array_equal(new.grid(new.surfaces[0])[0], after)
    assert sz.undo() and "shape" not in obj.surfaces[0].data and obj.grid(obj.surfaces[0])[0] is after


def _saved(sz):
    path = os.path.join(tempfile.mkdtemp(prefix="mule_kern_"), "szene.mule")
    scenefile.write_binary(path, as_tree(sz.snapshot()))
    return path


def test_painting_follows_the_surface_without_that_someone_it_touches(h=None):
    """A paint stroke on a surface only carries its location on the surface. If the surface deforms, its
    points lie on the new shape by themselves – the paint layer is afterwards THE SAME object. A free stroke carries its
    points. Both are in the file."""
    sz = Scene()
    obj, fl, ids = quad(sz)
    uv = np.stack([np.linspace(5, 30, 12), np.linspace(8, 25, 12)], 1)
    on_surface = Stroke(sz.new_id(), np.full(12, 0.05), (fl.id, uv), None, {"style": "brush", "color": (0.8, 0.2, 0.1), "seq": 1})
    free = Stroke(sz.new_id(), np.full(3, 0.05), None, [[0, 1, 0], [1, 1, 0], [2, 1, 0]], {"style": "brush", "seq": 2})
    sz.write(obj.id, paint=(on_surface, free))
    sz.step()
    paint = obj.paint
    before = obj.stroke_points(on_surface)
    assert np.allclose(before, loft.evaluate_grid(uv, obj.grid(obj.surfaces[0]), False)) and obj.stroke_points(free) is free.points
    cross = row_from(obj.geo, ids["quer"], N // 2)
    sz.write(obj.id, geo=offset(obj.geo, [cross], [obj.geo.P[cross] + [0, 0.8, 0]]))
    assert obj.paint is paint, "the paint layer was touched"
    after = obj.stroke_points(on_surface)
    assert float(np.abs(after - before).max()) > 0.1, "the stroke did not follow the surface"
    assert np.array_equal(after, loft.evaluate_grid(uv, obj.grid(obj.surfaces[0]), False))
    new = from_tree(scenefile.read_binary(_saved(sz))).objects[obj.id]
    assert [s.id for s in new.paint] == [on_surface.id, free.id] and new.paint[0].data["color"] == (0.8, 0.2, 0.1)
    assert np.array_equal(new.stroke_points(new.paint[0]), after) and np.array_equal(new.paint[1].points, free.points)
    assert sz.undo() and np.array_equal(obj.stroke_points(on_surface), before)
    # the surface no longer exists: the stroke has no location (what then happens to it is decided by the tool)
    sz.write(obj.id, surfaces=())
    assert obj.stroke_points(on_surface) is None


def test_connect_and_separate(h=None):
    g = with_line(Geo(), 1, segment([0, 0, 0], [1, 0, 0], 5))
    g = with_line(g, 2, segment([1, 0, 0], [1, 0, 1], 5))  # lies at the same location, but is NOT connected
    a, b = row_from(g, 1, 4), row_from(g, 2, 0)
    assert a != b and len(g.P) == 10
    g1 = offset(g, [a], [[1, 1, 0]])
    assert np.array_equal(g1.points(g1.line(2))[0], [1, 0, 0]), "unconnected: the other line stays"
    # connect = merge rows
    g2 = connected(g, a, b)
    g2.check()
    assert len(g2.P) == 9 and row_from(g2, 1, 4) == row_from(g2, 2, 0)
    assert len(g2.user()[row_from(g2, 1, 4)]) == 2
    g3 = offset(g2, [row_from(g2, 1, 4)], [[1, 1, 0]])
    assert np.array_equal(g3.points(g3.line(1))[-1], [1, 1, 0]) and np.array_equal(g3.points(g3.line(2))[0], [1, 1, 0]), \
        "connected: whoever drags takes along – without matching"
    # separate = duplicate row
    g4 = separated(g3, 2, 0)
    g4.check()
    assert len(g4.P) == 10 and row_from(g4, 1, 4) != row_from(g4, 2, 0)
    g5 = offset(g4, [row_from(g4, 2, 0)], [[5, 5, 5]])
    assert np.array_equal(g5.points(g5.line(1))[-1], [1, 1, 0]), "separated: the other line stays"
    assert separated(g4, 2, 0) is g4, "a point that nobody else hangs on: nothing to separate"
    # closed line: the seam is one row, not a doubled point
    t = np.linspace(0, 2 * np.pi, 13)
    circle = np.stack([np.cos(t), np.zeros(13), np.sin(t)], 1)
    circle[-1] = circle[0]
    g6 = with_line(Geo(), 7, circle)
    assert g6.line(7).closed and len(g6.P) == 12 and len(g6.user()[0]) == 1
    g7 = offset(g6, [0], [[2, 0, 0]])
    p = g7.points(g7.line(7))
    assert np.array_equal(p[0], p[-1]), "the seam stays closed without anyone following"
    # fields are read-only: nobody changes anything in place
    try:
        g7.P[0, 0] = 1.0
    except ValueError:
        pass
    else:
        raise AssertionError("the point table could be changed in place")


def test_undo_sets_refs_back(h=None):
    sz = Scene()
    obj, fl, ids = quad(sz)
    second, _f, _i = quad(sz, corner=(10, 0, 0))
    sz.step()
    snapshot_0 = (obj.parts(), second.parts(), tuple(sz.objects))
    g0 = obj.grid(fl)
    # step 1: deform
    cross = row_from(obj.geo, ids["quer"], N // 2)
    sz.write(obj.id, geo=offset(obj.geo, [cross], [obj.geo.P[cross] + [0, 1, 0]]))
    sz.step()
    snapshot_1 = obj.parts()
    # step 2: move and delete the second object (one action)
    sz.write(obj.id, transform=Transform(np.eye(3), [3, 0, 0]))
    sz.remove(second.id)
    sz.step()
    assert len(sz._undo) == 3 and len(sz._undo[-1][0]) == 2 and len(sz._undo[-2][0]) == 1, "a step only remembers what it touched"
    COUNTER.clear()
    nr = sz.rev
    assert sz.undo()
    assert all(a is b for a, b in zip(obj.parts(), snapshot_1)) and second.id in sz.objects
    assert tuple(sz.objects) == snapshot_0[2], "the order in the outliner is the old one again"
    assert {o.id for o in sz.changed_since(nr)[0]} == {obj.id, second.id}, "undo reports what it reset"
    assert sz.undo()
    assert all(a is b for a, b in zip(obj.parts(), snapshot_0[0])), "after undo they are THE SAME parts as before"
    assert obj.grid(obj.surfaces[0]) is g0 and COUNTER["gitter"] == 0, "undo made a surface compute anew"
    assert sz.redo() and all(a is b for a, b in zip(obj.parts(), snapshot_1))
    assert sz.redo() and second.id not in sz.objects and np.array_equal(obj.transform.t, [3, 0, 0])
    assert sz.changed_since(nr)[1] == [second.id]
    assert not sz.redo()
    assert COUNTER["gitter"] == 0
    # take back creating
    while sz.undo():
        pass
    assert not sz.objects


def test_file_is_the_storage_model(h=None):
    sz = Scene()
    w = np.radians(40)
    a = np.array([[np.cos(w), -np.sin(w), 0], [np.sin(w), np.cos(w), 0], [0, 0, 1]])
    obj, fl, ids = quad(sz, transform=Transform(a, [1, 2, 3]))
    cross = row_from(obj.geo, ids["quer"], N // 2)
    sz.write(obj.id, geo=offset(obj.geo, [cross], [obj.geo.P[cross] + [0, 0.7, 0]]))
    fl = obj.surfaces[0]
    g = obj.grid(fl)
    tree = as_tree(sz.snapshot())
    text = scenefile.to_text(tree)
    assert "gitter" not in text and "ergebnis" not in text and "welt" not in text, "derived data is in the file"
    path = os.path.join(tempfile.mkdtemp(prefix="mule_entwurf_"), "szene.mule")
    scenefile.write_binary(path, tree)
    new = from_tree(scenefile.read_binary(path))
    o2 = new.objects[obj.id]
    assert o2.id == obj.id and [ln.id for ln in o2.geo.lines] == [ln.id for ln in obj.geo.lines], "ids stay"
    assert np.array_equal(o2.geo.P, obj.geo.P) and o2.geo.P.dtype == np.float64, "the point table is bit-identical"
    assert all(np.array_equal(x.idx, y.idx) and x.node == y.node for x, y in zip(o2.geo.lines, obj.geo.lines))
    assert np.array_equal(o2.transform.a, obj.transform.a) and np.array_equal(o2.transform.t, obj.transform.t)
    f2 = o2.surfaces[0]
    assert f2.data["net"]["u"] == fl.data["net"]["u"] and f2.border == fl.border
    COUNTER.clear()
    g2 = o2.grid(f2)
    assert COUNTER["gitter"] == 1 and np.array_equal(g2, g), "the grid is rebuilt bit-identically after loading"
    # and save once more: the same content
    again = scenefile.pack(as_tree(new.snapshot()))
    assert again.digest() == scenefile.pack(tree).digest(), "saving twice does not give the same file"
    # keep working after loading: new ids do not collide with old ones, deforming works
    assert new.new_id() > max(ids.values())
    new.write(o2.id, geo=offset(o2.geo, [cross], [o2.geo.P[cross] + [0, 0.1, 0]]))
    assert not np.allclose(o2.grid(o2.surfaces[0]), g)


def test_audit_connection_is_input(h=None):
    """From the review (A1, A5, A6): the surface also depends on how its lines are connected – what the
    session shows, the loaded file shows too. A deleted edge line crashes nothing. Records cannot
    be changed in place."""
    sz = Scene()
    obj, fl, ids = quad(sz)

    def how_loaded():
        new = from_tree(as_tree(sz.snapshot())).objects[obj.id]
        return new.grid(new.surfaces[0])

    # connect a foreign line (does not lie on the surface) to an edge point: a grid point snaps in there
    border = row_from(obj.geo, ids["a"], 2)
    sz.write(obj.id, geo=with_line(obj.geo, sz.new_id(), segment(obj.geo.P[border], [0.5, -1, -1], 5), users={0: border}))
    assert np.array_equal(obj.grid(obj.surfaces[0]), how_loaded()), "connected line: session and file differ"
    # separate a net line from the edge (same location, other row): it is no longer a net line
    sz.write(obj.id, geo=separated(obj.geo, ids["quer"], 0))
    assert ids["quer"] not in [i for k in "uv" for e, _ in obj.surfaces[0].data["net"][k] for i in e]
    assert np.array_equal(obj.grid(obj.surfaces[0]), how_loaded()), "separated net line: session and file differ"
    # delete an edge line: no crash; the last shape stays – in the record, so also in the file
    sz.step()
    nr, last = sz.rev, obj.grid(obj.surfaces[0])
    sz.write(obj.id, geo=without_line(obj.geo, ids["c"]))
    obj.geo.check()
    assert np.array_equal(obj.grid(obj.surfaces[0]), last) and sz.changed_since(nr)[0] == [obj]
    assert np.array_equal(how_loaded(), last), "the last shape is not in the file"
    sz.step()
    assert sz.undo() and "shape" not in obj.surfaces[0].data and obj.grid(obj.surfaces[0]) is last
    # records cannot be changed in place
    for attempt in (lambda: obj.surfaces[0].settings.__setitem__("color", "blau"), lambda: obj.surfaces[0].data.__setitem__("net", None)):
        try:
            attempt()
        except (TypeError, AttributeError):
            pass
        else:
            raise AssertionError("a record could be changed in place")
    source = np.zeros((4, 3))
    g = with_line(Geo(), 1, source)
    source[0, 0] = 9.0
    assert g.P[0, 0] == 0.0, "the point table still hangs on the caller's field"


def test_second_audit(h=None):
    """Cases from the second review (25.11.): whatever depends on the before is computed by following from the geometry before
    – never from derived data. That is why a running session and a freshly loaded scene follow equally."""
    def loaded(sz):
        return from_tree(scenefile.read_binary(_saved(sz)))

    # S1: delete an edge line in a freshly loaded scene (nobody ever asked for the shape): the shape stays
    sz = Scene()
    obj, fl, ids = quad(sz)
    last = obj.grid(fl)
    new = loaded(sz)
    o2 = new.objects[obj.id]
    new.write(o2.id, geo=without_line(o2.geo, ids["c"]))
    assert "shape" in o2.surfaces[0].data and np.array_equal(o2.grid(o2.surfaces[0]), last), "loaded: the shape is gone"
    # S2: a foreign line (not on the surface) hangs at the node of a free line on the surface. If the foreign
    #     line is bent, the stiffness changes there – the surface must recompute, session and file show the same
    sz = Scene()
    obj, fl, ids = quad(sz, net=False)
    g = obj.grid(fl)
    lid, foreign = sz.new_id(), sz.new_id()
    on_surface = loft.evaluate_grid(np.stack([np.linspace(8, 30, 9), np.linspace(10, 28, 9)], 1), g, False)
    geo = with_line(obj.geo, lid, on_surface, node=(0, 4, 8), on_surface=(fl.id, np.zeros((0, 2))))
    geo = with_line(geo, foreign, np.vstack([on_surface[4] + [-0.5, 0.6, 0], on_surface[4], on_surface[4] + [0.5, 0.6, 0]]), node=(0, 1, 2),
                    users={1: row_from(geo, lid, 4)})
    sz.write(obj.id, geo=geo)
    sz.write(obj.id, geo=offset(obj.geo, [row_from(obj.geo, lid, 4)], [obj.geo.P[row_from(obj.geo, lid, 4)] + [0, 0.3, 0]]))
    end = row_from(obj.geo, foreign, 2)
    sz.write(obj.id, geo=offset(obj.geo, [end], [obj.geo.P[end] + [0, -1.2, 0]]))
    o2 = loaded(sz).objects[obj.id]
    d = float(np.abs(obj.grid(obj.surfaces[0]) - o2.grid(o2.surfaces[0])).max())
    assert d == 0.0, f"foreign line bent: session and file differ by {d:.3g}"
    # S3: a net line is added, the surface lays out its grid anew – the free line keeps its LOCATION on the surface
    sz = Scene()
    obj, fl, ids = quad(sz, net=False)
    lid = sz.new_id()
    on_surface = loft.evaluate_grid(np.stack([np.linspace(6, 14, 7), np.linspace(25, 33, 7)], 1), obj.grid(fl), False)
    sz.write(obj.id, geo=with_line(obj.geo, lid, on_surface, on_surface=(fl.id, np.zeros((0, 2)))))
    m = N // 2
    across = segment(obj.geo.P[row_from(obj.geo, ids["d"], m)], obj.geo.P[row_from(obj.geo, ids["b"], m)])
    across[1:-1, 1] += 0.4 * np.sin(np.linspace(0, np.pi, N))[1:-1]
    sz.write(obj.id, geo=with_line(obj.geo, sz.new_id(), across, on_surface=(fl.id, np.zeros((0, 2))),
                                      users={0: row_from(obj.geo, ids["d"], m), N - 1: row_from(obj.geo, ids["b"], m)}))
    fl2 = obj.surfaces[0]
    assert fl2.data["net"]["u"] or fl2.data["net"]["v"], "the new line is recognized as a net line"
    ln = obj.geo.line(lid)
    distance = float(np.abs(loft.evaluate_grid(ln.on_surface[1], obj.grid(fl2), False) - obj.geo.points(ln)).max())
    assert distance < 0.02, f"after the new layout the free line lies {distance:.3f} beside its place on the surface"
    o2 = loaded(sz).objects[obj.id]
    assert np.array_equal(obj.grid(fl2), o2.grid(o2.surfaces[0]))
    # M6: even deep inside the record nothing can be changed in place
    try:
        fl2.data["net"]["r"] = 3
    except TypeError:
        pass
    else:
        raise AssertionError("daten['netz'] could be changed in place")
    # M4: taking back a removal restores the order
    sz = Scene()
    a = sz.write(sz.new_id(), name="a").id
    b = sz.write(sz.new_id(), name="b").id
    c = sz.write(sz.new_id(), name="c").id
    sz.step()
    sz.remove(a)
    sz.step()
    assert sz.undo() and tuple(sz.objects) == (a, b, c), tuple(sz.objects)
    # M5: after a new write there is nothing left to redo – nothing is lost
    assert sz.redo() and a not in sz.objects and sz.undo()
    sz.write(b, name="neu")
    assert not sz.redo() and sz.objects[b].name == "neu" and a in sz.objects


def _mule_quad(rotated=False, net=False):
    """The same surface (square) in the old program (Scene, net matching, create_patch, sync_lofts), from unrotated
    world lines or world lines rotated with LAGE_ALT -> (grid in world points, did it recognize both net lines?). Recorded
    in tests/assets/kern_quadrat_alt.json at state 2e2711c, before the old scene model was deleted."""
    import json
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "kern_quadrat_alt.json"), encoding="utf-8") as f:
        d = json.load(f)[f"{'gedreht' if rotated else 'fest'}_{'netz' if net else 'ohne'}"]
    return np.array(d["gitter"]), d["netz_u_v"]


def test_same_grid_how_mule(h=None):
    """The draft computes with Mule's kernels – and arrives at the same grid as today's program."""
    out = []
    for net in (False, True):
        g_mule, both_net_lines = _mule_quad(net=net)
        sz = Scene()
        obj, fl, ids = quad(sz, net=net)
        g = obj.grid(fl)
        if net:
            assert both_net_lines, "precondition: Mule also recognized both net lines"
        assert g.shape == g_mule.shape, f"net {net}: grid size {g.shape} instead of {g_mule.shape}"
        d = float(np.abs(g - g_mule).max())
        assert d < 1e-9, f"net {net}: largest deviation {d:.3g}"
        out.append(d)
    return f"deviation without net lines {out[0]:.1e}, with {out[1]:.1e}"


def test_rotated_object_computes_in_its_coordinates(h=None):
    """The surface is relative to the object: rotating does not change its shape – its grid, placed in the world, is the
    rotated grid of the unrotated object. Mule today lays out the surface from the rotated world lines; if a net
    line lies exactly in the middle (position 19.5), the computation noise rounds it to column 19 or 20 depending on the rotation
    (patchnet.place) – hence the deviation measured here. The compute kernels themselves are rotation-proof."""
    w = np.radians(37)
    a = np.array([[np.cos(w), 0, np.sin(w)], [0, 1, 0], [-np.sin(w), 0, np.cos(w)]]) @         np.array([[1, 0, 0], [0, np.cos(0.5), -np.sin(0.5)], [0, np.sin(0.5), np.cos(0.5)]])
    transform = Transform(a, [4.0, -2.0, 7.0])
    import json
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "kern_quadrat_alt.json"), encoding="utf-8") as f:
        readonly = json.load(f)["transform"]
    assert np.array_equal(transform.a, readonly["a"]) and np.array_equal(transform.t, readonly["t"]), "not the transform Mule computed with"
    out = []
    for net in (False, True):
        g_fixed, _n = _mule_quad(net=net)  # Mule, ungedreht
        g_mule, _n = _mule_quad(rotated=True, net=net)  # Mule, from rotated world lines (the same transform)
        sz = Scene()
        obj, fl, ids = quad(sz, transform=transform, net=net)
        d = float(np.abs(transform.world(obj.grid(fl)) - transform.world(g_fixed)).max())
        assert d < 1e-9, f"net {net}: the draft deviates from the rotated grid ({d:.3g})"
        out.append(float(np.abs(transform.world(g_fixed) - g_mule).max()))
    assert out[0] < 1e-9, "without net lines Mule computes the same rotated"
    return f"Mule today, recomputed rotated: without net lines {out[0]:.1e}, WITH net lines {out[1]:.3f} (at edge length 2)"


def test_size(h=None):
    """An object with 200 surfaces and 1,200 lines (order of magnitude of a hero object of the harbour scene): what does
    moving cost, what deforming ONE surface, what undo?"""
    sz = Scene()
    obj, fl, ids = quad(sz)
    geo, surfaces, first = obj.geo, list(obj.surfaces), ids
    for k in range(1, 200):
        o = np.array([(k % 20) * 3.0, 0, (k // 20) * 3.0])
        q = [o, o + [2, 0, 0], o + [2, 0, 2], o + [0, 0, 2]]
        j = [sz.new_id() for _ in range(7)]
        geo = with_line(geo, j[0], segment(q[0], q[1]))
        geo = with_line(geo, j[1], segment(q[1], q[2]), users={0: row_from(geo, j[0], N - 1)})
        geo = with_line(geo, j[2], segment(q[2], q[3]), users={0: row_from(geo, j[1], N - 1)})
        geo = with_line(geo, j[3], segment(q[3], q[0]), users={0: row_from(geo, j[2], N - 1), N - 1: row_from(geo, j[0], 0)})
        geo = with_line(geo, j[5], segment(q[0] + [0.3, 0, 0.3], q[2] - [0.3, 0, 0.3]))
        geo = with_line(geo, j[6], segment(q[1] + [-0.3, 0, 0.3], q[3] + [0.3, 0, -0.3]))
        surfaces.append(kf.create(geo, j[4], f"F{k}", j[:4]))
    t = time.perf_counter()
    sz.write(obj.id, geo=geo, surfaces=tuple(surfaces))
    build = time.perf_counter() - t
    for f in obj.surfaces:
        obj.grid(f)
    sz.step()
    assert len(obj.surfaces) == 200 and len(obj.geo.lines) >= 1200
    COUNTER.clear()
    t = time.perf_counter()
    for i in range(100):
        sz.write(obj.id, transform=Transform(np.eye(3), [0.01 * i, 0, 0]))
        obj.world()
    move = (time.perf_counter() - t) / 100
    sz.step()
    assert COUNTER["gitter"] == 0 and COUNTER["nachfuehren"] == 0
    corner = row_from(obj.geo, first["a"], N - 1)
    t = time.perf_counter()
    for i in range(20):
        sz.write(obj.id, geo=offset(obj.geo, [corner], [[2, 0.05 * (i + 1), 0]]))
    deform = (time.perf_counter() - t) / 20
    sz.step()
    assert COUNTER["gitter"] == 20, f"per deformation computed {COUNTER['gitter'] / 20:.1f} times instead of once"
    t = time.perf_counter()
    sz.undo(); sz.undo(); sz.redo(); sz.redo()
    undo = (time.perf_counter() - t) / 4
    assert COUNTER["gitter"] == 20, "undo/redo computed"
    return (f"200 surfaces, {len(obj.geo.lines)} lines, {len(obj.geo.P)} points: build {build * 1000:.0f} ms, move "
            f"{move * 1e6:.0f} µs, deforming one corner {deform * 1000:.1f} ms (one surface computed, 199 only compared), "
            f"Undo/Redo {undo * 1e6:.0f} µs")
