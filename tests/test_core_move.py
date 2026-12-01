"""Moving points and edges on the core (sketch_machine/core/move.py, tool.py, model.py) – without a window.
The dragging is compared with the old program: the same scene (the twelve strokes from test_core_draw and an
angle off to the side), the same gestures. What the old program did there (components.ComponentGroup / edges.EdgeGroup,
then network.sync) is in tests/assets/kern_bewegen_alt.json – recorded at state 2e2711c, before the old
scene model was deleted. After every gesture all points and all connections match."""
import json
import os

import numpy as np

from sketch_machine import loft
from sketch_machine.core import move as bw, tool as wz
from sketch_machine.core.model import (Geo, Scene, as_tree, from_tree, opened, separated, with_attribute, with_line, connected, offset,
                                        row_from)
from tests.test_core_draw import _compare, states, strokes_in_core

LEVEL = "core"
ANGLE = (np.vstack([np.linspace([20, 0, 0], [22, 0, 0], 30)[:-1], np.linspace([22, 0, 0], [22, 0, 2], 30)]), 0.03)
OLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "kern_bewegen_alt.json")


def _old():
    with open(OLD, encoding="utf-8") as f:
        return json.load(f)


def _scene():
    """The scene from the test strokes (test_core_draw) and an angle off to the side (a corner that nothing else
    hangs on), drawn with the core's rule – it gives exactly the state that the old drawing built
    (test_strokes_how_in_old_program); the old program's scene arose from it. -> Geo"""
    return strokes_in_core([ANGLE])


def _handle(g):
    """Movement from the recorded step -> keywords for move.points_dragged/lines_dragged."""
    if "schieben" in g:
        return dict(push=np.array(g["schieben"]))
    if "drehen" in g:
        return dict(rotate=(np.array(g["drehen"][0]), np.array(g["drehen"][1])))
    s, axes, piv = g["skalieren"]
    return dict(scale=(np.array(s), np.array(axes), np.array(piv)))


def test_drag_how_in_old_program(h=None):
    """Drag point (soft, with everything hanging on the point), rotate, scale, drag partial edge and whole line, Alt
    separates – in the core, compared after every gesture with what the old program did at the same spot."""
    steps = states(_old()["schritte"], "stand")
    geo = _scene()
    (_s, output), rest = steps[0], steps[1:]
    _compare(output, geo, "Ausgang")
    for s, old in rest:
        separate = s.get("trennen", False)
        if s["kind"] == "points":
            geo = bw.points_dragged(geo, [tuple(x) for x in s["points"]], [tuple(x) for x in s["edges"]],
                                    mode=s["modus"], separate=separate, **_handle(s["griff"]))
        else:
            geo = bw.lines_dragged(geo, s["lines"], separate=separate, **_handle(s["griff"]))
        expected = _compare(old, geo, s["name"])
        if s["name"] == "Alt separates (point)":
            before = steps[steps.index((s, old)) - 1][1]
            c = s["points"][0][0]
            assert all(np.array_equal(geo.points(geo.line(ln["id"])), ln["points"]) for ln in before if ln["id"] != c), \
                "Alt: another line moved"
    return f"{len(rest)} gestures equal to the old program; at the end {expected}"


def test_drag_hangs_not_at_the_number_the_images(h=None):
    """The core computes a drag from the geometry at the start and the whole movement – the old program summed up
    the images (recorded: the same drag in 20 images). The difference is measured here (deliberately different)."""
    drag = _old()["zug_in_20_bildern"]
    c, k = drag["point"]
    d = np.array(drag["gone"])
    once = bw.points_dragged(_scene(), [(c, k)], push=d)
    old = {int(i): np.array(p) for i, p in drag["points"].items()}
    ab = max(float(np.abs(once.points(once.line(i)) - p).max()) for i, p in old.items())
    assert np.allclose(once.points(once.line(c))[k], old[c][k], atol=1e-12), "the dragged point itself lies the same"
    # (in the old program each image measures the share along the already distorted piece anew: the points before the fixed
    # neighbor node move along further with every image, a kink arises there that a drag in one image does not have)
    assert 0.01 < ab < 0.5, f"deviation {ab:.3f} – different from measured (0.30)"
    return f"drag by {np.linalg.norm(d):.2f} in 20 images (old) versus in one (core): largest deviation {ab:.3f} in the soft fade-out"


def _lines():
    g = with_line(Geo(), 1, np.linspace([0, 0, 0], [4, 0, 0], 9), width=np.linspace(0.02, 0.1, 9), node=(0, 4, 8))
    g = with_line(g, 2, np.linspace([2, 0, 0], [2, 0, 3], 7), users={0: row_from(g, 1, 4)})  # hangs on the middle node
    return with_line(g, 3, np.linspace([4, 0, 0], [4, 0, 3], 7), users={0: row_from(g, 1, 8)})


def test_connect_inside_a_line(h=None):
    """Review A9: connecting within ONE line. Connecting ends closes it (as in the old program: ends at the
    same point = closed) – and it can be opened again. Adjacent spots become one spot, no piece
    of length zero. If the line would collapse onto a point, it is rejected. Nodes, widths and binding match."""
    t = np.linspace(0, 1.9 * np.pi, 20)
    arc = np.stack([np.cos(t), np.zeros(20), np.sin(t)], 1)
    uv = np.stack([np.arange(20.0), np.arange(20.0) * 2], 1)
    g = with_line(Geo(), 1, arc, width=np.linspace(0.01, 0.2, 20), node=(0, 7, 19), on_surface=(99, uv))
    g = with_line(g, 2, [[1, 0, 0], [3, 0, 0]], users={0: row_from(g, 1, 0)})  # hangs at the start
    # connect ends: closed, one row at the seam
    to = connected(g, row_from(g, 1, 0), row_from(g, 1, 19))
    to.check(strict=True)
    ln = to.line(1)
    assert ln.closed and len(ln.idx) == 20 and len(to.P) == len(g.P) - 1
    assert np.array_equal(to.points(ln)[-1], arc[0]) and ln.node == (0, 7, 19) and np.array_equal(ln.width, g.line(1).width)
    assert np.array_equal(ln.on_surface[1], uv)
    assert bw.welded(g, [(1, 0), (1, 19)]).line(1).closed, "welding both ends closes the line"
    # … and open again: the end gets a point of its own; whoever hung on the seam stays at the start
    on_surface = opened(to, 1)
    on_surface.check(strict=True)
    la = on_surface.line(1)
    assert not la.closed and la.idx[0] != la.idx[-1] and np.array_equal(on_surface.points(la)[0], on_surface.points(la)[-1])
    assert row_from(on_surface, 2, 0) == row_from(on_surface, 1, 0) and opened(on_surface, 1) is on_surface
    gone = offset(on_surface, [row_from(on_surface, 1, 19)], [[2, 0, -1]])
    assert np.array_equal(gone.points(gone.line(1))[0], arc[0]) and np.array_equal(gone.points(gone.line(2))[0], arc[0])
    # adjacent spots: one spot less, node/width/binding go along
    near = connected(g, row_from(g, 1, 7), row_from(g, 1, 8))
    near.check(strict=True)
    ln = near.line(1)
    assert len(ln.idx) == 19 and ln.node == (0, 7, 18) and len(ln.width) == 19 and ln.on_surface[1].shape == (19, 2)
    assert np.array_equal(ln.on_surface[1], np.delete(uv, 8, 0)) and np.array_equal(near.points(ln)[7], arc[7])
    # not adjacent: the line touches itself (a loop) – allowed, stays open
    loop = connected(g, row_from(g, 1, 3), row_from(g, 1, 12))
    loop.check(strict=True)
    assert not loop.line(1).closed and len(loop.line(1).idx) == 20
    # a line of two points: connecting ends would leave only one point
    try:
        connected(g, row_from(g, 2, 0), row_from(g, 2, 1))
    except ValueError:
        pass
    else:
        raise AssertionError("a line collapsed onto a point")
    # connecting across a third line keeps the same rule
    g3 = _lines()
    g3 = connected(g3, row_from(g3, 1, 4), row_from(g3, 1, 5))
    g3.check(strict=True)
    assert len(g3.line(1).idx) == 8 and row_from(g3, 2, 0) == row_from(g3, 1, 4)


def test_separate_weld_dissolve(h=None):
    g = _lines()
    g = with_attribute(g, row_from(g, 1, 4), (0.0, 1.0, 0.0, 0.0, 2.5))
    # Alt separates = separated/detached before shifting
    ab = bw.detached(g, [(1, 4)])
    ab.check(strict=True)
    assert row_from(ab, 1, 4) != row_from(ab, 2, 0) and len(ab.P) == len(g.P) + 1
    assert ab.attribute(row_from(ab, 1, 4)) == ab.attribute(row_from(ab, 2, 0)) == (0.0, 1.0, 0.0, 0.0, 2.5), "rotation/size go along"
    assert bw.detached(ab, [(1, 4)]) is ab, "if nobody else hangs on the point, the block stays the same"
    gz = bw.points_dragged(g, [(1, 4)], push=[0, 1, 0], separate=True)
    assert np.array_equal(gz.points(gz.line(2)), g.points(g.line(2))) and gz.points(gz.line(1))[4][1] == 1.0
    # two selected spots of the same point stay connected to each other
    both = bw.detached(g, [(1, 8), (3, 0)])
    assert both is g, "all that hang on the point are selected: nothing to separate"
    # without Alt: whoever hangs on the point goes along – also at the intermediate point – and fades out softly
    with_ = bw.points_dragged(g, [(1, 4)], push=[0, 1, 0])
    with_.check(strict=True)
    p2 = with_.points(with_.line(2))
    assert np.array_equal(p2[0], [2, 1, 0]) and np.array_equal(p2[-1], [2, 0, 3]) and 0 < p2[3][1] < 1
    p1 = with_.points(with_.line(1))
    assert np.array_equal(p1[0], [0, 0, 0]) and np.array_equal(p1[8], [4, 0, 0]) and 0 < p1[2][1] < 1
    assert with_.line(1).node == (0, 4, 8) and np.array_equal(with_.line(1).width, g.line(1).width)
    # rotating takes the point's rotation along, scaling its size
    w = np.radians(90)
    turn = np.array([[np.cos(w), -np.sin(w), 0], [np.sin(w), np.cos(w), 0], [0, 0, 1]])
    gd = bw.points_dragged(g, [(1, 4)], rotate=(turn, g.P[row_from(g, 1, 4)]))
    q = np.array(gd.attribute(row_from(gd, 1, 4))[:4])
    assert not np.allclose(q, [0, 1, 0, 0]) and abs(np.linalg.norm(q) - 1) < 1e-12 and gd.attribute(row_from(gd, 1, 4))[4] == 2.5
    gs = bw.points_dragged(g, [(1, 4)], scale=([2, 2, 2], np.eye(3), g.P[row_from(g, 1, 4)]))
    assert abs(gs.attribute(row_from(gs, 1, 4))[4] - 5.0) < 1e-12
    # welding = pull to the middle and connect; the point with the most hanging on it stays
    loose = with_line(g, 4, np.linspace([2.2, 0, 3.1], [3, 0, 4], 6))
    vs = bw.welded(loose, [(2, 6), (4, 0)])
    vs.check(strict=True)
    assert row_from(vs, 2, 6) == row_from(vs, 4, 0) and np.allclose(vs.points(vs.line(4))[0], [2.1, 0, 3.05])
    assert len(vs.P) == len(loose.P) - 1 and np.array_equal(vs.points(vs.line(4))[-1], [3, 0, 4])
    # dissolve point: the node disappears, the shape stays; ends and connections cannot be dissolved
    g5 = with_line(Geo(), 5, np.array([[0, 0, 0], [1, 0, 0], [1, 0, 1], [2, 0, 1]], float), node=(0, 1, 2, 3))
    g6 = wz.node_dissolved(g5, 5, 1)
    g6.check(strict=True)
    assert g6.line(5).node == (0, 2, 3) and np.array_equal(g6.P, g5.P)
    assert wz.node_dissolved(g5, 5, 0) is None and wz.node_dissolved(g6, 5, 1) is None
    assert wz.node_dissolved(g, 1, 4) is None, "another line hangs on the node: it is the connection"
    assert separated(g, 2, 0).line(1).node == (0, 4, 8)


def test_seam_relocate(h=None):
    """Relocate the seam of a closed line: the same points, widths, nodes and connections, only the
    line starts elsewhere – compared with the
    recorded components.roll_closed of the old program. If it lies on a surface, the surface stays as
    it is, in the session as after loading."""
    t = np.linspace(0, 2 * np.pi, 25)
    circle = np.stack([np.cos(t), np.zeros(25), np.sin(t)], 1)
    circle[-1] = circle[0]
    width = np.linspace(0.02, 0.1, 25)
    width[-1] = width[0]
    g = with_line(Geo(), 1, circle, width=width, node=(0, 5, 11, 24))
    g = with_line(g, 2, [[1, 0, 0], [2, 0, 0]], users={0: row_from(g, 1, 0)})  # hangs on the old seam
    g = with_line(g, 3, [circle[11], circle[11] * 2], users={0: row_from(g, 1, 11)})
    for old in _old()["seam"]:  # (one after the other, as in the old program: each seam from the state before)
        g2 = bw.seam_relocated(g, 1, old["start"])
        g2.check(strict=True)
        ln = g2.line(1)
        assert ln.closed and np.array_equal(g2.points(ln), old["points"]) and np.array_equal(ln.width, old["breiten"])
        assert wz.node(ln) == old["node"], (wz.node(ln), old["node"])
        assert np.array_equal(g2.P, g.P), "the point table is the same: nothing moves"
        assert np.array_equal(g2.points(g2.line(2))[0], circle[0]) and row_from(g2, 3, 0) in ln.idx
        g = g2
    # on a curve surface
    from tests.test_core import quad
    sz = Scene()
    obj, fl, ids = quad(sz, net=False)
    grid = obj.grid(fl)
    uv = np.stack([20 + 8 * np.cos(t), 20 + 8 * np.sin(t)], 1)
    uv[-1] = uv[0]
    lid = sz.new_id()
    sz.write(obj.id, geo=with_line(obj.geo, lid, loft.evaluate_grid(uv, grid, False), on_surface=(fl.id, np.zeros((0, 2)))))
    middle = row_from(obj.geo, lid, 6)
    sz.write(obj.id, geo=offset(obj.geo, [middle], [obj.geo.P[middle] + [0, 0.3, 0]]))
    before = obj.grid(obj.surfaces[0])
    sz.write(obj.id, geo=bw.seam_relocated(obj.geo, lid, 9))
    obj.geo.check(strict=True)
    ln = obj.geo.line(lid)
    assert ln.closed and ln.on_surface is not None and len(ln.on_surface[1]) == 25
    d = float(np.abs(obj.grid(obj.surfaces[0]) - before).max())
    assert d < 1e-3, f"relocating the seam changed the surface by {d:.2g}"
    new = from_tree(as_tree(sz.snapshot())).objects[obj.id]
    assert np.array_equal(new.grid(new.surfaces[0]), obj.grid(obj.surfaces[0])), "session and file differ"
    return f"surface after relocating the seam: deviation {d:.1e}"


def test_surface_follows_the_drag(h=None):
    """Dragging is a write like any other: the object's surfaces see from the geometry before what has
    happened. Dragging an edge corner softly shapes the surface; the dragged corner lies on it."""
    from tests.test_core import N, quad
    sz = Scene()
    obj, fl, ids = quad(sz)
    g0 = obj.grid(fl)
    sz.write(obj.id, geo=bw.points_dragged(obj.geo, [(ids["a"], N - 1)], push=[0, 0.6, 0]))
    obj.geo.check(strict=True)
    g1 = obj.grid(obj.surfaces[0])
    corner = obj.geo.P[row_from(obj.geo, ids["a"], N - 1)]
    assert np.array_equal(corner, [2, 0.6, 0]) and np.abs(g1 - corner).sum(axis=-1).min() < 1e-9 and not np.allclose(g1, g0)
    assert np.array_equal(obj.geo.points(obj.geo.line(ids["b"]))[0], corner), "the second edge line at the corner did not go along"
    # drag a whole edge line: the net line that ends in the middle of it goes along
    sz.write(obj.id, geo=bw.lines_dragged(obj.geo, [ids["d"]], push=[-0.4, 0, 0]))
    obj.geo.check(strict=True)
    across = obj.geo.points(obj.geo.line(ids["quer"]))
    assert abs(across[0][0] + 0.4) < 1e-12, "the net line at the intermediate point of the dragged edge line stayed behind"
    new = from_tree(as_tree(sz.snapshot())).objects[obj.id]
    assert np.array_equal(new.grid(new.surfaces[0]), obj.grid(obj.surfaces[0])), "session and file differ"
