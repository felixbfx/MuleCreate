"""Drawing a stroke on the core (sketch_machine/core/draw.py) – without a window, compared with the old
program: the same strokes once went through the connection rule of the old viewport (SnapMixin._resolve_stroke on
a stand-in without a window: fixed camera, WPP world units per pixel); what came out is in
tests/assets/kern_zeichnen_alt.json (recorded at state a1efa89, before the old rule was deleted – wave 3b).
Compared are the points, widths and nodes of each line and the topology (which node is the same point as
which; key figures as network._stats)."""
import json
import os

import numpy as np

from sketch_machine.core import draw as zn
from sketch_machine.core.model import Geo, with_line, row_from
from sketch_machine.core.tool import node
from sketch_machine.vp.common import SNAP_PX, end_snap_px

LEVEL = "core"
WPP = 0.004  # world units per pixel of the stand-in on which the old state arose
OLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "kern_zeichnen_alt.json")
PLANE = 1  # id of the drawing plane the strokes lie on (data["plane"])


def states(steps, array="lines"):
    """Recorded states of the old program (per step the lines under feld; points and widths are only there where
    they changed since the previous step) -> [(step, [line])]; per line id, points, widths, nodes,
    closed, point id per node (at the seam that of the start) – the format for _compare."""
    last, out = {}, []
    for s in steps:
        lines = []
        for ln in s[array]:
            if "points" in ln:
                last[ln["id"]] = (np.array(ln["points"], float), np.array(ln["breiten"], float))
            p, w = last[ln["id"]]
            lines.append(dict(ln, points=p, breiten=w, pids={int(k): v for k, v in ln["pids"].items()}))
        out.append((s, lines))
    return out


def _alter_snapshot():
    """Per stroke the recorded state of the old program: [(name, without length, [line])]."""
    with open(OLD, encoding="utf-8") as f:
        d = json.load(f)
    return [(s["name"], s["ohne_laenge"], lines) for s, lines in states(d["schritte"])]


def strokes_in_core(extra=()):
    """The strokes from STROKES (and extra: [(points, width)]) one after another with the connection rule of the core into
    ONE object -> Geo. Ids as in the recorded state."""
    tol_point, tol_line = end_snap_px() * WPP, SNAP_PX * WPP
    geo, before = Geo(), set()
    states = _alter_snapshot()
    for (_name, points, width), (_n, _o, old) in zip(STROKES, states):
        new = [c["id"] for c in old if c["id"] not in before]
        lid = new[0] if new else 10 ** 6
        geo, _b = zn.stroke(geo, lid, points, width, magnet=(tol_point, tol_line), radius=tol_line,
                            cross=zn.cross_candidates(geo, plane=PLANE), data={"plane": PLANE})
        before = {c["id"] for c in old}
    lid = max(ln.id for ln in geo.lines) + 1
    for points, width in extra:
        geo, _b = zn.stroke(geo, lid, points, width, magnet=(tol_point, tol_line), radius=tol_line,
                            cross=zn.cross_candidates(geo, plane=PLANE), data={"plane": PLANE})
        lid += 1
    return geo


def _division(pairs):
    """[(key, mark)] -> set of the groups of keys with the same mark (without singles)."""
    groups = {}
    for key, mark in pairs:
        groups.setdefault(mark, set()).add(key)
    return {frozenset(g) for g in groups.values() if len(g) > 1}


def _compare(old, geo, where):
    assert [c["id"] for c in old] == [ln.id for ln in geo.lines], f"{where}: other lines"
    geo.check(strict=True)
    pairs_old, pairs_new = [], []
    for c, ln in zip(old, geo.lines):
        p = geo.points(ln)
        assert p.shape == c["points"].shape, f"{where}: line {c['id']} has {len(p)} instead of {len(c['points'])} points"
        d = float(np.abs(p - c["points"]).max())
        assert d < 1e-12, f"{where}: line {c['id']} deviates by {d:.3g}"
        assert np.allclose(ln.width, c["breiten"], atol=1e-12), f"{where}: widths of line {c['id']}"
        assert node(ln) == c["node"], f"{where}: nodes of line {c['id']}: {node(ln)} instead of {c['node']}"
        assert bool(ln.closed) == c["closed"], f"{where}: line {c['id']} closed {ln.closed}"
        for k in c["node"]:
            pairs_old.append(((c["id"], k), c["pids"][k]))
            pairs_new.append(((c["id"], k), int(ln.idx[k])))
    assert _division(pairs_old) == _division(pairs_new), \
        f"{where}: other connections\n old {sorted(map(sorted, _division(pairs_old)))}\n new {sorted(map(sorted, _division(pairs_new)))}"
    # key figures as network._stats (seam of the closed lines counted as one point as above)
    lines_at = {}
    for (cid, _k), pid in pairs_old:
        lines_at.setdefault(pid, set()).add(cid)
    free = sum(1 for c in old if not c["closed"] for k in (0, len(c["points"]) - 1)
               if len(lines_at[c["pids"][k]]) == 1)
    expected = {"points": len(lines_at), "shared": sum(1 for s in lines_at.values() if len(s) > 1), "free_ends": free}
    assert zn.topology(geo) == expected, f"{where}: key figures {zn.topology(geo)} instead of {expected}"
    return expected


def _arc(a, b, up, n=40):
    """Slightly bent stroke from a to b in the drawing plane (y = 0)."""
    t = np.linspace(0, 1, n)[:, None]
    a, b = np.asarray(a, float), np.asarray(b, float)
    across = np.cross(b - a, [0, 1.0, 0])
    across /= max(np.linalg.norm(across), 1e-12)
    return a + t * (b - a) + np.sin(np.pi * t) * up * across


def _angle(a, corner, b, n=30):
    return np.vstack([np.linspace(a, corner, n)[:-1], np.linspace(corner, b, n)]).astype(float)


STROKES = [
    ("Gerade", _arc([0, 0, 0], [4, 0, 0], 0.0, 30), 0.03),
    ("Ende rastet an einen Endpunkt, Ecke wird Knoten", _angle([4.02, 0, 0.01], [4, 0, 2], [2, 0, 2.5]), 0.03),
    ("Ende rastet auf die Mitte einer Linie (T-Stoß)", _arc([1.3, 0, 1.5], [1.31, 0, 0.02], 0.1), 0.03),
    ("Kreuzt zwei Linien", _arc([0.6, 0, -1], [3.4, 0, 2.6], 0.2, 60), 0.03),
    ("Geschlossen: das Ende rastet an den eigenen Anfang", np.array(
        [[6 + np.cos(w), 0, np.sin(w)] for w in np.linspace(0, 2 * np.pi - 0.02, 50)]), 0.03),
    ("Kreuzt den Kreis zweimal und endet frei", _arc([4.6, 0, -0.3], [7.6, 0, 0.4], 0.05, 50), 0.03),
    ("Beide Enden rasten: Punkt und Linie", _arc([2.01, 0, 2.52], [0.02, 0, 0.01], -0.3), 0.03),
    ("Kreuzung dicht an einem vorhandenen Knoten", _arc([3.7, 0, 1.992], [4.3, 0, 1.992], 0.0, 20), 0.03),
    ("Ecke des Strichs geht in der Kreuzung auf", _angle([2.6, 0, -0.8], [2.6, 0, 0.012], [3.3, 0, 0.9]), 0.03),
    ("Zwei lose Enden treffen sich neben einer Linie", _arc([7.6, 0, 0.42], [7.02, 0, 0.12], 0.0, 20), 0.03),
    ("Strich ohne Länge", np.array([[9, 0, 9], [9, 0, 9.00000001]]), 0.03),
    ("Dicker Strich streift eine Linie", _arc([0.2, 0, 0.05], [1.1, 0, -0.05], 0.0, 30), 0.12),
]


def test_strokes_how_in_old_program(h=None):
    """Twelve strokes one after another into the same object – after each, points, nodes and connections match."""
    tol_point, tol_line = end_snap_px() * WPP, SNAP_PX * WPP
    geo = Geo()
    history, before = [], set()
    states = _alter_snapshot()
    assert [n for n, _o, _l in states] == [n for n, _p, _b in STROKES], "the strokes do not match the recorded state"
    for (name, points, width), (_n, without_length, old) in zip(STROKES, states):
        new = [c["id"] for c in old if c["id"] not in before]
        lid = new[0] if new else 10 ** 6
        geo, report = zn.stroke(geo, lid, points, width, magnet=(tol_point, tol_line), radius=tol_line,
                                 cross=zn.cross_candidates(geo, plane=PLANE), data={"plane": PLANE})
        assert (report is None) == without_length, f"{name}: stroke without length"
        history.append((name, _compare(old, geo, name)))
        before = {c["id"] for c in old}
    end = history[-1][1]
    assert end["shared"] >= 10, f"the strokes hardly connected: {end}"
    assert any(ln.closed for ln in geo.lines)
    return f"{len(geo.lines)} lines, {end['points']} points, of which {end['shared']} shared, {end['free_ends']} free ends – as in the old program"


def test_defaults_of_caller(h=None):
    """What the mouse snapped to is given by the caller: location and line. The end moves exactly there; on the
    middle of a line a point arises that both share. Without magnet and without a given target nothing connects – except
    a node exactly on an existing point."""
    g = with_line(Geo(), 1, np.linspace([0, 0, 0], [4, 0, 0], 2))
    g, b = zn.stroke(g, 2, np.linspace([1, 0, 1], [1.5, 0, 0.2], 12), ends=(None, (np.array([1.5, 0, 0.0]), 1)))
    g.check(strict=True)
    ln1, ln2 = g.line(1), g.line(2)
    assert b["ends"] == [None, 1] and ln2.idx[-1] in ln1.idx, "the end does not hang on the line"
    assert np.array_equal(g.points(ln2)[-1], [1.5, 0, 0]), "the end does not lie exactly on the given location"
    k = [int(r) for r in ln1.idx].index(int(ln2.idx[-1]))
    assert k in ln1.node and 0 < k < len(ln1.idx) - 1, "no node arose on the line there"
    assert len(ln1.idx) > 24, "the pieces next to the new node are not finely subdivided (soft dragging)"
    d = np.abs(g.points(ln1)[:, [1, 2]]).max()
    assert d == 0.0, "the line changed its shape when inserting"
    # without magnet: an end beside stays free, an end exactly on a point is connected
    g2, _ = zn.stroke(g, 3, np.linspace([4.001, 0, 0], [5, 0, 1], 8))
    assert row_from(g2, 3, 0) != row_from(g2, 1, len(g2.line(1).idx) - 1)
    g3, _ = zn.stroke(g, 3, np.linspace([4.0, 0, 0], [5, 0, 1], 8))
    assert row_from(g3, 3, 0) == row_from(g3, 1, len(g3.line(1).idx) - 1), "node on an existing point: not the same point"
    # drawn closed: one row at the seam
    circle = np.array([[np.cos(w), 0, np.sin(w)] for w in np.linspace(0, 2 * np.pi, 33)])
    circle[-1] = circle[0]
    g4, b4 = zn.stroke(Geo(), 5, circle)
    assert b4["closed"] and len(g4.P) == 32 and g4.line(5).idx[0] == g4.line(5).idx[-1]


def test_drawn_on_a_surface(h=None):
    """The stroke on a surface: the caller names only the surface (empty uv), following binds. Crossings
    arise with the edge and the lines on the surface, not with others."""
    from sketch_machine import loft
    from sketch_machine.core import curve_surface as kf
    from sketch_machine.core.model import Scene
    from tests.test_core import quad
    sz = Scene()
    obj, fl, ids = quad(sz, net=False)
    g = obj.grid(fl)
    far = sz.new_id()  # a line of the object that does NOT lie on the surface but pierces it
    sz.write(obj.id, geo=with_line(obj.geo, far, np.linspace([1.0, -1, 0.9], [1.0, 1, 0.9], 9)))
    empty = np.zeros((0, 2))
    a = sz.new_id()
    geo, _ = zn.stroke(obj.geo, a, loft.evaluate_grid(np.stack([np.linspace(6, 30, 30), np.full(30, 12.0)], 1), g, False),
                       on_surface=(fl.id, empty), cross=zn.cross_candidates(obj.geo, obj.surfaces, fid=fl.id))
    sz.write(obj.id, geo=geo)
    assert obj.geo.line(a).on_surface[1].shape == (30, 2), "the stroke is not bound"
    b = sz.new_id()
    across = loft.evaluate_grid(np.stack([np.full(40, 18.0), np.linspace(-0.0, 38.0, 40)], 1), obj.grid(obj.surfaces[0]), False)
    cand = zn.cross_candidates(obj.geo, obj.surfaces, fid=fl.id)
    assert a in cand and far not in cand and set(kf.border_ids(fl)) <= set(cand)
    geo, report = zn.stroke(obj.geo, b, across, on_surface=(fl.id, empty), cross=cand, radius=0.05)
    sz.write(obj.id, geo=geo)
    obj.geo.check(strict=True)
    assert report["crossings"] == 1, report
    la, lb = obj.geo.line(a), obj.geo.line(b)
    shared = set(int(r) for r in la.idx) & set(int(r) for r in lb.idx)
    assert len(shared) == 1, "the two strokes share no point"
    assert not (set(int(r) for r in obj.geo.line(far).idx) & set(int(r) for r in lb.idx)), "connected to the foreign line"
    assert la.on_surface is not None and len(la.on_surface[1]) == len(la.idx) and len(lb.on_surface[1]) == len(lb.idx), "no longer bound after the crossing"


def test_stroke_over_the_border_becomes_split(h=None):
    """Wave 3b: a stroke on a surface that runs beyond its edge line is split there (in the old
    program SnapMixin._split_over_borders): the piece on the surface stays bound, the piece beside lies on
    nothing, both share a point of the edge line, the edge line stays whole. A piece that hardly goes beyond the edge
    (under 1.5 % of the surface size) falls away. Without a surface or entirely on it the stroke stays one line."""
    from sketch_machine.core.model import Scene
    from tests.test_core import quad
    sz = Scene()
    obj, fl, ids = quad(sz, net=False)  # square 0..2 in x and z, flat (y = 0)
    empty = np.zeros((0, 2))
    border_a = obj.geo.line(ids["a"])  # z = 0, from x = 0 to 2
    # from inside (z = 1) over the edge a (z = 0) out to z = -0.6, flat on in the plane of the surface
    t = np.linspace(0, 1, 40)[:, None]
    beyond = np.array([1.0, 0, 1.0]) + t * np.array([0.1, 0, -1.6])
    lid = sz.new_id()
    geo, _b = zn.stroke(obj.geo, lid, beyond, 0.02, on_surface=(fl.id, empty),
                        cross=zn.cross_candidates(obj.geo, obj.surfaces, fid=fl.id))
    geo, pieces = zn.over_den_border(geo, obj.surfaces, lid, fl.id, sz.new_id)
    assert len(pieces) == 2 and pieces[0] == lid, f"not split into two pieces: {pieces}"
    sz.write(obj.id, geo=geo)
    obj = sz.objects[obj.id]
    g = obj.geo
    g.check(strict=True)
    inner, outer = g.line(pieces[0]), g.line(pieces[1])
    assert inner.on_surface is not None and inner.on_surface[0] == fl.id and len(inner.on_surface[1]) == len(inner.idx), "the piece on the surface is not bound"
    assert outer.on_surface is None, "the piece beside the surface lies on it"
    assert inner.idx[-1] == outer.idx[0] and int(inner.idx[-1]) in set(g.line(ids["a"]).idx.tolist()), \
        "the pieces share no point of the edge line"
    assert abs(g.P[inner.idx[-1]][2]) < 1e-9 and g.line(ids["a"]) is not None, "the edge point does not lie on the edge"
    assert np.abs(g.points(g.line(ids["a"]))[:, [1, 2]]).max() == 0.0, "the edge line changed its shape"
    assert np.all(g.points(outer)[:, 2] <= 1e-9) and np.all(g.points(inner)[:, 2] >= -1e-9)
    # hardly beyond the edge: the piece outside falls away
    sz2 = Scene()
    obj2, fl2, ids2 = quad(sz2, net=False)
    tight = np.array([1.0, 0, 1.0]) + t * np.array([0.0, 0, -1.02])  # 0.02 out = 0.7 % of the size (2.83)
    lid2 = sz2.new_id()
    geo2, _b = zn.stroke(obj2.geo, lid2, tight, 0.02, on_surface=(fl2.id, empty),
                         cross=zn.cross_candidates(obj2.geo, obj2.surfaces, fid=fl2.id))
    geo2, st2 = zn.over_den_border(geo2, obj2.surfaces, lid2, fl2.id, sz2.new_id)
    assert st2 == [lid2] and len([ln for ln in geo2.lines if ln.id not in ids2.values()]) == 1, f"the short piece is not gone: {st2}"
    geo2.check(strict=True)
    # entirely on the surface: stays one line
    lid3 = sz2.new_id()
    inside = np.array([0.5, 0, 0.5]) + t * np.array([1.0, 0, 1.0])
    geo3, _b = zn.stroke(obj2.geo, lid3, inside, 0.02, on_surface=(fl2.id, empty))
    assert zn.over_den_border(geo3, obj2.surfaces, lid3, fl2.id, sz2.new_id)[1] == [lid3]
