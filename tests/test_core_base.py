"""The foundation of the core (package 2e) – without a window. One test per finding of review R that shows the error beforehand:

  - A drag writes from the start (R-A1): the result does not depend on the number of mouse movements; if the outline and
    a line of a fill surface are dragged together, the surface goes along instead of deforming.
  - Connections are a part of their own in the geometry block (R-C1): whoever only shifts points does not rebuild an index.
  - One compute result per surface and block (R-C2, B5): a curve surface is computed ONCE per mouse movement –
    following, grid and display (stiffness) read the same result.
  - Change mask per write (R-C1, finding 4): a write says what changed; a surface that is not
    named in it is not touched. No value comparison per surface any more. Counter-check on real scenes with random
    gestures: after every write each surface shows the same as the freshly loaded file.
  - net_multi (S_core_steps, finding 4): a curve surface missing an edge line keeps following the lines that
    lie on it – only its rest shape is held.
  - Drawing (R-A4, A5): a stroke that starts at a shared node and closes there does not move the
    node; a very short stroke next to a node does not collapse and does not become a mini loop.
  - Deleting (R-A6, section D): removing a surface dissolves the bindings of lines and paint; an object takes along what
    stands under it; a loft loses the section whose line was deleted.
"""
import glob
import os
import numpy as np

from sketch_machine import netsurf, patchnet
from sketch_machine.core import move as bw
from sketch_machine.core import fill_surface as ff
from sketch_machine.core import read
from sketch_machine.core.session import Session
from sketch_machine.core.gizmo_target import CoreTarget
from sketch_machine.core import file, model
from sketch_machine.core import tool as wz
from sketch_machine.core import draw as zn
from sketch_machine.core.model import (PARTS, COUNTER, Geo, Transform, Lines, Stroke, Scene, as_tree, from_tree, separated, with_line, without_line,
                                        connected, offset, row_from)

LEVEL = "core"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
N = 9


def segment(a, b, n=N):
    return np.linspace(np.asarray(a, float), np.asarray(b, float), n)


def fill_quad(sz=None, parent=None):
    """Object with a fill surface: four edge lines that share the corners; on the surface a line from edge to
    edge (joined to the outline at both ends, raised in the middle – it arches the surface) and a free line.
    sz: into this scene (otherwise a new one), parents: under this null. -> (scene, object, ids)"""
    sz = sz if sz is not None else Scene()
    q = np.array([[0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2]], float)
    ids = {k: sz.new_id() for k in ("a", "b", "c", "d", "f", "o", "quer", "frei")}
    g = with_line(Geo(), ids["a"], segment(q[0], q[1]))
    g = with_line(g, ids["b"], segment(q[1], q[2]), users={0: row_from(g, ids["a"], N - 1)})
    g = with_line(g, ids["c"], segment(q[2], q[3]), users={0: row_from(g, ids["b"], N - 1)})
    g = with_line(g, ids["d"], segment(q[3], q[0]), users={0: row_from(g, ids["c"], N - 1), N - 1: row_from(g, ids["a"], 0)})
    fl = ff.create(g, ids["f"], "Füllfläche", [(ids[k], False) for k in "abcd"])
    m = N // 2
    middle = np.array([1.0, 0.4, 1.0])
    across = np.vstack([segment(q[3] / 2, middle, m + 1)[:-1], segment(middle, (q[1] + q[2]) / 2, m + 1)])
    empty = np.zeros((0, 2))
    g = with_line(g, ids["quer"], across, node=(0, m, N - 1), on_surface=(fl.id, empty),
                  users={0: row_from(g, ids["d"], m), N - 1: row_from(g, ids["b"], m)})
    g = with_line(g, ids["frei"], segment([0.4, 0.1, 0.4], [1.5, 0.15, 0.5], 5), on_surface=(fl.id, empty))
    obj = sz.write(ids["o"], name="Füllquadrat", geo=g, surfaces=(fl,), parent=parent)
    sz.step()
    assert all(len(obj.geo.line(ids[k]).on_surface[1]) == len(obj.geo.line(ids[k]).idx) for k in ("quer", "frei")), "not bound"
    return sz, obj, ids


def _net(obj):
    return obj.grid(obj.surfaces[0])[0]


def test_fill_surface_goes_with_if_outline_and_line_shared_drag(h=None):
    """R-A1, first half: dragging all lines of an object (edge mode, everything selected) shifts the outline and lines on
    the fill surface in the same write. The surface is afterwards the shifted or rotated old one – before, the
    following searched for the new location of the lines in the cage BEFORE and deformed the surface (measured: 33 % of its size)."""
    w = np.radians(30.0)
    rot = np.array([[np.cos(w), -np.sin(w), 0], [np.sin(w), np.cos(w), 0], [0, 0, 1]])
    piv = np.array([0.3, 0.2, -0.5])
    d = np.array([0.7, 0.3, -0.4])
    out = []
    for name, motion, image in (("schieben", dict(push=d), lambda p: p + d),
                                 ("drehen", dict(rotate=(rot, piv)), lambda p: piv + (p - piv) @ rot.T)):
        sz, obj, ids = fill_quad()
        g0 = _net(obj)
        uv0 = {k: obj.geo.line(ids[k]).on_surface[1] for k in ("quer", "frei")}
        assert g0[:, 1].max() > 0.2, "the raised line arches the surface"
        sz.write(obj.id, geo=bw.lines_dragged(obj.geo, [ln.id for ln in obj.geo.lines], **motion))
        ab = float(np.abs(_net(obj) - image(g0)).max()) / float(np.linalg.norm(np.ptp(g0, axis=0)))
        assert ab < 1e-6, f"{name}: the surface is not the moved old one (deviation {ab:.1%} of its size)"
        for k, uv in uv0.items():
            assert np.allclose(obj.geo.line(ids[k]).on_surface[1], uv, atol=1e-9), f"{name}: the location of the line \"{k}\" in the surface changed"
        out.append(f"{name} {ab:.1e}")
    return "deviation from the moved old surface: " + ", ".join(out)


def test_drag_hangs_not_at_the_number_the_mouse_moves(h=None):
    """R-A1, second half: a drag writes every mouse movement from the start (Scene.discard, then write with the whole
    path). In one or in ten mouse movements: the same geometry, the same bindings, the same net – bit for bit –
    and ONE undo step that brings back all records from before the drag."""
    m = N // 2
    d = np.array([0.3, 0.5, -0.2])
    handles = {
        "node at the outline that the line hangs on": lambda geo, ids, gone: bw.points_dragged(geo, [(ids["d"], m)], push=gone),
        "node of the line on the surface": lambda geo, ids, gone: bw.points_dragged(geo, [(ids["quer"], m)], push=gone),
        "whole line on the surface": lambda geo, ids, gone: bw.lines_dragged(geo, [ids["quer"]], push=gone),
        "free line on the surface": lambda geo, ids, gone: bw.lines_dragged(geo, [ids["frei"]], push=gone),
    }
    for name, handle in handles.items():
        snapshot = {}
        for n in (1, 10):
            sz, obj, ids = fill_quad()
            parts_0, g0, steps_0 = obj.parts(), _net(obj), len(sz._undo)
            for i in range(1, n + 1):
                sz.discard()
                assert obj.parts() == parts_0, f"{name}: discard does not bring back the records from the start"
                sz.write(obj.id, geo=handle(obj.geo, ids, d * (i / n)))
            sz.step()
            snapshot[n] = (obj.geo.P, [ln.on_surface[1] for ln in obj.geo.lines if ln.on_surface is not None], _net(obj))
            assert not np.array_equal(snapshot[n][2], g0), f"{name}: the drag did not shape the surface"
            assert len(sz._undo) == steps_0 + 1, f"{name}: the drag is not ONE undo step"
            assert sz.undo() and obj.parts() == parts_0 and _net(obj) is g0, f"{name}: undo does not bring back the snapshot before the drag"
        (p1, uv1, g1), (p10, uv10, g10) = snapshot[1], snapshot[10]
        assert np.array_equal(p1, p10), f"{name}: points depend on the number of mouse movements"
        assert all(np.array_equal(a, b) for a, b in zip(uv1, uv10)), f"{name}: bindings depend on the number of mouse movements"
        assert np.array_equal(g1, g10), f"{name}: the net depends on the number of mouse movements"
    return f"{len(handles)} gestures: 1 mouse movement = 10 mouse movements, one undo step each"


def test_gizmo_writes_the_transform_from_begin(h=None):
    """The gizmo target remembers the whole movement since the grab and writes per mouse movement transform-from-start × whole
    movement: in the open step, after every mouse movement the transform from before the drag stands as "before", a cancelled
    drag leaves nothing behind, a finished one is one undo step."""
    sz, obj, _ids = fill_quad()
    sz.write(obj.id, transform=Transform(np.eye(3), [1.0, 2.0, 3.0]))
    sz.step()
    session = Session(sz)
    transform_0, steps_0 = obj.transform, len(sz._undo)
    w = np.radians(4.0)
    rot = np.array([[np.cos(w), 0, np.sin(w)], [0, 1, 0], [-np.sin(w), 0, np.cos(w)]])
    piv = np.array([0.5, 0.0, 0.5])
    target = CoreTarget(session, [obj.id])
    for _ in range(10):
        target.translate(np.array([0.1, 0.0, -0.05]))
        target.rotate(rot, piv)
        assert sz._open[obj.id][PARTS.index("transform")] is transform_0, "the open step does not hold the transform from the start of the drag"
    whole_a, whole_t = np.eye(3), np.zeros(3)
    for _ in range(10):
        whole_a, whole_t = rot @ whole_a, rot @ (whole_t + [0.1, 0.0, -0.05]) + piv - rot @ piv
    expected = transform_0.then(whole_a, whole_t)
    assert np.allclose(obj.transform.a, expected.a, atol=1e-12) and np.allclose(obj.transform.t, expected.t, atol=1e-12)
    target.cancel()
    assert obj.transform is transform_0 and len(sz._undo) == steps_0 and not sz._open, "a cancelled drag leaves something behind"
    target.translate(np.array([1.0, 0.0, 0.0]))
    target.translate(np.array([1.0, 0.0, 0.0]))
    target.end_rigid()
    assert np.allclose(obj.transform.t, transform_0.t + [2.0, 0.0, 0.0]) and len(sz._undo) == steps_0 + 1
    target.translate(np.array([0.0, 1.0, 0.0]))  # the next gesture of the same target starts at the new snapshot
    target.end_rigid()
    assert np.allclose(obj.transform.t, transform_0.t + [2.0, 1.0, 0.0]) and len(sz._undo) == steps_0 + 2
    assert sz.undo() and sz.undo() and obj.transform is transform_0


def test_foreign_writer_waits_until_the_drag_ends(h=None):
    """Review G3, K1: the open step belongs to the drag. A foreign writer (MCP tool, timer of the
    note board) writes in the middle of the drag through Scene.when_idle – it waits until no step is open any more, and then writes
    in its own step. Three movements by +1 give x = 3 (not 4) and exactly ONE undo step for
    the drag; the note is a step of its own. G4, N3: whoever closes the step is the same – the core nudges
    the waiting ones (model.TRIGGER: after the current input), nobody has to call free() after their input."""
    geo = with_line(Geo(), 11, segment([0, 0, 0], [2, 0, 0], 5))
    sz = Scene.from_objects([model.Object(0, kind="scene"), model.Object(1, name="L", geo=geo),
                             model.Object(2, kind="note", name="N")], next=20)
    target = CoreTarget(Session(sz), [1])
    written, triggered = [], []

    def foreign():
        sz.write(2, settings={"board": {"items": [1]}})
        sz.step()  # (a foreign writer closes its step itself – it is its own)
        written.append(sz.objects[1].transform.t[0])
    before, model.TRIGGER = model.TRIGGER, triggered.append
    try:
        for i in range(3):
            target.translate(np.array([1.0, 0, 0]))
            if i == 0:
                sz.when_idle(foreign)
                assert not written, "the foreign writer wrote into the open step of the drag"
                sz.free()  # (free in the middle of the drag: the step is still open, nothing happens)
                assert not written
        assert sz.objects[1].transform.t[0] == 3.0, sz.objects[1].transform.t[0]
        triggered.clear()  # (every movement writes from the start: discard nudges, the drag opens again right away)
        target.end_rigid()
        assert sz.objects[1].transform.t[0] == 3.0 and not written, "the waiting one wrote in the middle of closing"
        assert len(triggered) == 1, "the end of the drag does not nudge the waiting ones"
        triggered.pop()()  # (handling: after the input that closed the step)
    finally:
        model.TRIGGER = before
    assert written == [3.0] and sz.objects[2].settings["board"]["items"] == (1,)
    assert len(sz._undo) == 2 and not sz.open
    sz.undo()
    assert sz.objects[1].transform.t[0] == 3.0 and "board" not in sz.objects[2].settings, "the note is not a step of its own"
    sz.undo()
    assert sz.objects[1].transform.t[0] == 0.0, "the drag is not ONE undo step"
    sz.when_idle(foreign)  # without an open step: immediately
    assert len(written) == 2


def test_connections_hang_at_lines_part(h=None):
    """R-C1: who hangs on which row, the index by id, who lies on which surface and which nodes
    are the same point, depends on the lines, not on the locations. A write that only shifts points carries on the same
    lines part and rebuilds nothing of it – before, everything was rebuilt on every write over every spot of the
    object."""
    sz, obj, ids = fill_quad()
    lines = obj.geo.lines
    assert type(lines) is Lines
    user, across = obj.geo.user(), obj.geo.line(ids["quer"])
    row = row_from(obj.geo, ids["a"], 2)  # a point of the outline that nothing else hangs on
    assert user[row] == [(ids["a"], 2)] and len(user[row_from(obj.geo, ids["a"], 0)]) == 2
    g0 = _net(obj)
    COUNTER.clear()
    for i in range(1, 6):
        sz.discard()
        sz.write(obj.id, geo=offset(obj.geo, [row], [obj.geo.P[row] + [0.0, 0.05 * i, 0.0]]))
        assert obj.geo.lines is lines, "a write that only shifts points replaced the lines part"
        assert obj.geo.user() is user and obj.geo.line(ids["quer"]) is across
    assert not np.array_equal(_net(obj), g0), "the surface did not follow the outline"
    built = {k: COUNTER[k] for k in ("nutzer", "verzeichnis", "on_surface", "knoten_an", "zahl") if COUNTER[k]}
    assert not built, f"rebuilt while shifting points: {built}"
    # other lines: a new part, with its own indexes
    g2 = with_line(obj.geo, sz.new_id(), segment([5, 0, 0], [6, 0, 0]))
    assert g2.lines is not lines and len(g2.user()) == len(g2.P) and len(user) == len(obj.geo.P)


def test_a_computation_per_surface_and_block(h=None):
    """R-C2/B5: when dragging an edge corner a curve surface was fully computed three times per mouse movement – once at the
    snapshot BEFORE (only to get the curves of the net), once anew, and a third time to "listen in" on the stiffness of the
    net lines. Now: ONE compute result per surface and block (grid, stiffness, net, curves); the snapshot
    before is not computed again, the display reads the stiffness from the same result (read.hard_rows)."""
    from tests.test_core import N as NQ
    from tests.test_core import quad
    sz = Scene()
    obj, fl, ids = quad(sz)
    sz.step()
    e0 = model.result(fl, obj.geo)
    g0, (rows, _cols, hard_u, _hard_v, _fis) = e0.shape, e0.hardness
    assert len(hard_u) == len(rows) and g0 is obj.grid(fl)
    counted = {"build": 0, "solve": 0}
    real = patchnet.build, netsurf.solve

    def build(*a, **kw):
        counted["build"] += 1
        return real[0](*a, **kw)

    def solve(*a, **kw):
        counted["solve"] += 1
        return real[1](*a, **kw)

    patchnet.build, netsurf.solve = build, solve
    try:
        for i in range(1, 6):
            sz.discard()
            sz.write(obj.id, geo=bw.points_dragged(obj.geo, [(ids["a"], NQ - 1)], push=[0.0, 0.1 * i, 0.0]))
            e = model.result(obj.surfaces[0], obj.geo)  # what display and export read: grid and stiffness
            g = e.shape
            read.hard_rows(obj.surfaces[0], obj.geo), read.net(obj.surfaces[0], obj.geo)
            assert g is obj.grid(obj.surfaces[0]) and e.hardness is not None
    finally:
        patchnet.build, netsurf.solve = real
    assert not np.array_equal(g, g0)
    assert counted == {"build": 5, "solve": 5}, f"computed in 5 mouse movements: {counted} (expected once each)"
    return "5 mouse movements at an edge corner: 5× rest shape, 5× deformation (before, 15 each)"


def test_write_costs_what_itself_changes(h=None):
    """R finding 4: every write cost as much as the object is large – every surface compared its inputs by
    value (in loops over every spot of its lines), even when the shifted point touched no surface. Now the
    write says what changed, and only touched surfaces are asked at all: two curve surfaces on a
    shared edge and a loose line – if the loose line is dragged, no surface is touched and nothing about
    their inputs is rebuilt; if a point of one surface is dragged, only it computes."""
    from tests.test_core import N as NQ
    from tests.test_core import quad
    sz = Scene()
    obj, fl, ids = quad(sz)
    # a second surface that shares the edge b with the first (as in tests/test_core), and a line off to the side
    j = [sz.new_id() for _ in range(5)]
    g = obj.geo
    g = with_line(g, j[0], segment([2, 0, 0], [4, 0, 0], NQ), users={0: row_from(g, ids["b"], 0)})
    g = with_line(g, j[1], segment([4, 0, 0], [4, 0, 2], NQ), users={0: row_from(g, j[0], NQ - 1)})
    g = with_line(g, j[2], segment([4, 0, 2], [2, 0, 2], NQ), users={0: row_from(g, j[1], NQ - 1), NQ - 1: row_from(g, ids["b"], NQ - 1)})
    f2 = model.KINDS["curve_surface"].create(g, j[3], "zweite", [j[0], j[1], j[2], ids["b"]])
    g = with_line(g, j[4], segment([7, 0, 0], [8, 1, 0], NQ))
    sz.write(obj.id, geo=g, surfaces=obj.surfaces + (f2,))
    sz.step()
    f1, f2 = obj.surfaces
    g1, g2 = obj.grid(f1), obj.grid(f2)
    loose, inner, edge = row_from(obj.geo, j[4], 3), row_from(obj.geo, ids["d"], 2), row_from(obj.geo, ids["b"], 3)
    # 1. drag the loose line: no surface is touched (what a surface depends on stands after the first
    #    mouse movement at the lines part – once per lines part, not per write)
    for i in range(0, 6):
        sz.discard()
        sz.write(obj.id, geo=offset(obj.geo, [loose], [obj.geo.P[loose] + [0.0, 0.1 * i + 0.05, 0.0]]))
        assert obj.surfaces == (f1, f2) and obj.grid(f1) is g1 and obj.grid(f2) is g2
        if i == 0:
            COUNTER.clear()
    assert not COUNTER["gitter"] and not COUNTER["nachfuehren"] and not COUNTER["eingaben"], \
        f"a point that touches no surface cost surfaces: {dict(COUNTER)}"
    sz.step()
    # 2. a point at the edge of the first surface that the second does not know: only the first computes
    COUNTER.clear()
    sz.write(obj.id, geo=offset(obj.geo, [inner], [obj.geo.P[inner] + [0.0, 0.3, 0.0]]))
    assert obj.surfaces[0] is not f1 and obj.surfaces[1] is f2 and obj.grid(f2) is g2
    assert COUNTER["nachfuehren"] == 1 and COUNTER["gitter"] == 1, dict(COUNTER)
    sz.step()
    # 3. a point of the shared edge: both
    COUNTER.clear()
    sz.write(obj.id, geo=offset(obj.geo, [edge], [obj.geo.P[edge] + [0.0, 0.3, 0.0]]))
    assert obj.surfaces[1] is not f2 and COUNTER["nachfuehren"] == 2 and COUNTER["gitter"] == 2, dict(COUNTER)
    sz.step()
    g_2_new = obj.grid(obj.surfaces[1])
    # undo over all three steps: the old blocks still carry their results – nothing is computed
    COUNTER.clear()
    assert sz.undo() and sz.undo() and sz.undo()
    assert obj.surfaces == (f1, f2) and obj.grid(f1) is g1 and obj.grid(f2) is g2 and not COUNTER["gitter"]
    assert obj.id in sz.objects and sz.redo() and sz.redo() and sz.redo() and not sz.redo()
    assert obj.grid(obj.surfaces[1]) is g_2_new and not COUNTER["gitter"], "undo/redo made a surface compute"


def _shape(o, fl):
    g = o.grid(fl)
    return None if g is None else np.asarray(g[0] if fl.kind == ff.KIND else g)


def test_change_against_fresh_loaded_file(h=None):
    """Counter-check of the change mask on real scenes: random gestures (shift point, add and remove line,
    separate, connect, insert point and node, dissolve node). After EVERY write each surface in the
    session shows bit for bit the same as the same scene fresh from the file – there every surface is computed anew, in the
    session only whom the change touched. A surface wrongly treated as untouched would show up here.
    The gestures are raw functions of the block, not commands (removing an edge line without the surface
    keeping its shape) – hence without the check switch (model.CHECK), which checks the whole scene after every command."""
    check, model.CHECK = model.CHECK, False
    try:
        return _change_against_file()
    finally:
        model.CHECK = check


def _change_against_file():
    rng = np.random.default_rng(7)
    total = {"Handgriffe": 0, "abgewiesen": 0, "unberührt": 0, "nachgeführt": 0}
    error = {}
    for name in ("topology.mule", "watering_can.mule", "net_fill_cross.mule", "teacup.mule", "net_multi_v002.mule", "loft_v002.mule"):
        sz = file.open_scene(os.path.join(ROOT, "tests", "scenes", name))[0].core  # (version 6: through the converter)
        for o in [o for o in sz.objects.values() if o.kind == "lines" and o.surfaces]:
            for fl in o.surfaces:
                o.grid(fl)
            size = float(np.linalg.norm(np.ptp(o.geo.P, axis=0)))
            for nr in range(30):
                geo = o.geo
                ln = geo.lines[int(rng.integers(len(geo.lines)))]
                k = int(rng.integers(len(ln.idx)))
                what = ("point", "point", "point", "linie+", "linie-", "trennen", "verbinden", "punkt+", "knoten+", "knoten-")[int(rng.integers(10))]
                try:
                    if what == "point":
                        row = int(ln.idx[k])
                        new = offset(geo, [row], [geo.P[row] + rng.normal(size=3) * 0.01 * size])
                    elif what == "linie+":
                        a, b = int(ln.idx[k]), int(rng.integers(len(geo.P)))
                        users = {0: a, 4: b} if a != b and rng.random() < 0.7 else {0: a}
                        new = with_line(geo, sz.new_id(), np.linspace(geo.P[a], geo.P[b] + [0, 0.02 * size, 0], 5), users=users)
                    elif what == "linie-":
                        new = without_line(geo, ln.id)
                    elif what == "trennen":
                        new = separated(geo, ln.id, k)
                    elif what == "verbinden":
                        new = connected(geo, int(ln.idx[k]), int(rng.integers(len(geo.P))))
                    elif what == "punkt+":
                        new = wz.point_pasted(geo, ln.id, min(k, len(ln.idx) - 2), 0.4, node=False)[0]
                    elif what == "knoten+":
                        new = wz.node_inserted(geo, ln.id, min(k, len(ln.idx) - 2), 0.5)[0]
                    else:
                        inner = [x for x in ln.node if 0 < x < len(ln.idx) - 1]
                        new = wz.node_dissolved(geo, ln.id, inner[0]) if inner else None
                    if new is None or new is geo:
                        continue
                    prior = o.surfaces
                    sz.write(o.id, geo=new)
                    sz.step()
                except (ValueError, AssertionError, RuntimeError, TypeError) as exc:  # (rejected: the scene stands as before)
                    total["abgewiesen"] += 1
                    error[f"{what}: {type(exc).__name__}"] = error.get(f"{what}: {type(exc).__name__}", 0) + 1
                    assert o.geo is geo, "a rejected write changed the scene"
                    continue
                total["Handgriffe"] += 1
                equal = sum(a is b for a, b in zip(prior, o.surfaces))
                total["unberührt"] += equal
                total["nachgeführt"] += len(o.surfaces) - equal
                fresh = from_tree(as_tree(sz.snapshot())).objects[o.id]
                for fl, f2 in zip(o.surfaces, fresh.surfaces):
                    a, b = _shape(o, fl), _shape(fresh, f2)
                    assert (a is None and b is None) or (a is not None and b is not None and np.array_equal(a, b)), \
                        f"{name}, {o.name}, gesture {nr} ({what} at line {ln.id}): \"{fl.name}\" shows something different in the session than the file"
    assert total["unberührt"] > 100 and total["nachgeführt"] > 100, total
    return ", ".join(f"{k} {v}" for k, v in total.items()) + (f"; abgewiesen: {error}" if error else "")


def test_surface_without_border_line_follows_its_lines(h=None):
    """net_multi (S_core_steps, finding 4), decided in package 2e: if a curve surface is missing an edge line,
    its last REST SHAPE stays (in the record) – the lines lying on it keep shaping it, because it is
    bound to them. Before, the whole shape stayed, and a dragged line detached from its surface (the old
    program kept shaping here; the core now does too, with the same result – bench/core_steps.py, net_multi)."""
    from sketch_machine import loft
    from tests.test_core import quad
    sz = Scene()
    obj, fl, ids = quad(sz)
    free = sz.new_id()
    on_its = loft.evaluate_grid(np.stack([np.linspace(4, 12, 7), np.linspace(22, 34, 7)], 1), obj.grid(fl), False)
    sz.write(obj.id, geo=with_line(obj.geo, free, on_its, on_surface=(fl.id, np.zeros((0, 2)))))
    sz.step()
    assert len(obj.geo.line(free).on_surface[1]) == 7
    g0, fl0 = obj.grid(obj.surfaces[0]), obj.surfaces[0]
    # an edge line gone: the shape stays, bit for bit – the rest shape is held, the lines shape as before
    sz.write(obj.id, geo=without_line(obj.geo, ids["c"]))
    sz.step()
    held = obj.surfaces[0]
    assert "shape" in held.data and np.array_equal(obj.grid(held), g0), "the last shape did not stay"
    assert np.array_equal(held.data["shape"], model.result(fl0, sz._undo[-1][0][obj.id][PARTS.index("geo")]).basis),         "the record does not hold the rest shape from before"
    # raise the line on the surface: the surface follows it
    middle = row_from(obj.geo, free, 3)
    target = obj.geo.P[middle] + [0.0, 0.3, 0.0]
    sz.write(obj.id, geo=offset(obj.geo, [middle], [target]))
    sz.step()
    g1 = obj.grid(obj.surfaces[0])
    assert obj.surfaces[0] is held, "the record (the held rest shape) changed"
    location = loft.evaluate_grid(obj.geo.line(free).on_surface[1][3:4], g1, False)[0]
    assert float(np.abs(g1 - g0).max()) > 0.2 and float(np.linalg.norm(location - target)) < 0.02,         f"the surface does not follow the line it is bound to (distance {np.linalg.norm(location - target):.3f})"
    # drag a remaining edge line: the rest shape stays (it cannot be computed from the lines)
    corner = row_from(obj.geo, ids["a"], 4)
    sz.write(obj.id, geo=offset(obj.geo, [corner], [obj.geo.P[corner] + [0.0, 0.5, 0.0]]))
    sz.step()
    assert np.array_equal(obj.grid(obj.surfaces[0]), g1)
    # session = file; undo back before the deletion: the same records, nothing is computed
    new = from_tree(as_tree(sz.snapshot())).objects[obj.id]
    assert np.array_equal(new.grid(new.surfaces[0]), g1), "session and file do not show the same"
    COUNTER.clear()
    assert sz.undo() and sz.undo() and sz.undo() and obj.surfaces[0] is fl0 and obj.grid(fl0) is g0 and not COUNTER["gitter"]
    assert "shape" not in obj.surfaces[0].data


def _angle_at_node():
    """Two lines that share the node K = (1, 0, 0). -> (geo, ids, row of K)"""
    g = with_line(Geo(), 1, segment([0, 0, 0], [1, 0, 0]))
    g = with_line(g, 2, segment([1, 0, 0], [1, 0, 1]), users={0: row_from(g, 1, N - 1)})
    return g, row_from(g, 1, N - 1)


def test_stroke_on_shared_node_shifts_it_not(h=None):
    """R-A4: a stroke starts exactly on a node K that two lines already hang on, runs a loop and ends
    0.03 beside K. The end comes to K – before, the START (with K and both lines) moved to the end."""
    g, k = _angle_at_node()
    w = np.linspace(0, 2 * np.pi, 60)
    loop = np.stack([1 + 0.5 * np.sin(w), 0.5 * (1 - np.cos(w)), np.zeros(60)], 1)
    loop[0], loop[-1] = [1, 0, 0], [1, 0.03, 0]
    prior = {i: g.points(g.line(i)).copy() for i in (1, 2)}
    new, report = zn.stroke(g, 3, loop, magnet=(0.1, 0.1))
    new.check(strict=True)
    for i in (1, 2):
        assert np.array_equal(new.points(new.line(i)), prior[i]), f"line {i} at the node was distorted"
    ln = new.line(3)
    assert report["closed"] and ln.closed and np.array_equal(new.P[int(ln.idx[0])], [1, 0, 0])
    assert {lid for lid, _ in new.user()[int(ln.idx[0])]} == {1, 2, 3}, "the stroke does not hang on the node"


def test_very_short_stroke_beside_a_node(h=None):
    """R-A5: a very short stroke whose two ends are both within magnet range of the same node. Before: from 2
    points a ValueError ("would collapse onto one point"), from 3 or 5 points a tiny closed loop
    through the node. Now one end snaps in, the other stays free – an open, short line at the node."""
    for n in (2, 3, 5):
        g, k = _angle_at_node()
        short = np.linspace([1.02, 0.01, 0.0], [1.05, 0.02, 0.0], n)
        new, report = zn.stroke(g, 3, short, magnet=(0.1, 0.1))
        new.check(strict=True)
        ln = new.line(3)
        assert not ln.closed and len(set(ln.idx.tolist())) == n, f"{n} points: {ln.idx.tolist()}"
        assert int(ln.idx[0]) == k and len(new.user()[int(ln.idx[-1])]) == 1, f"{n} points: one end at the node, the other free"
        assert np.array_equal(new.P[k], [1, 0, 0])
    # a stroke that really runs a round and ends beside its start still closes
    g, k = _angle_at_node()
    w = np.linspace(0, 2 * np.pi, 40)
    round = np.stack([1.02 + 0.3 * np.sin(w), 0.01 + 0.3 * (1 - np.cos(w)), np.zeros(40)], 1)
    round[-1] = [1.03, 0.02, 0.0]
    new, report = zn.stroke(g, 3, round, magnet=(0.1, 0.1))
    assert report["closed"] and new.line(3).closed and np.array_equal(new.P[k], [1, 0, 0])


def test_surface_remove_detaches_the_bindings(h=None):
    """R-A6: after write(oid, surfaces=()) the lines still carried on = (surface id, uv) of a surface that no
    longer exists, and paint strokes on it silently vanished from the display but stayed in the file. Now the
    write dissolves the bindings: the lines lie on nothing any more, the paint strokes stay as free paint at the location
    they last had on the surface; undo brings everything back."""
    from tests.test_core import quad
    sz = Scene()
    obj, fl, ids = quad(sz)
    uv = np.stack([np.linspace(3, 9, 6), np.linspace(20, 30, 6)], 1)
    sz.write(obj.id, paint=(Stroke(sz.new_id(), np.full(6, 0.05), on_surface=(fl.id, uv)),
                             Stroke(sz.new_id(), np.full(3, 0.05), points=np.eye(3))))
    sz.step()
    location = obj.stroke_points(obj.paint[0])
    assert location is not None and obj.geo.line(ids["quer"]).on_surface[0] == fl.id
    parts_0 = obj.parts()
    sz.write(obj.id, surfaces=())
    sz.step()
    assert all(ln.on_surface is None for ln in obj.geo.lines), "a line names a surface that no longer exists"
    assert obj.paint[0].on_surface is None and np.array_equal(obj.paint[0].points, location), "the paint stroke did not keep its location"
    assert obj.paint[1] is parts_0[PARTS.index("paint")][1] and np.array_equal(obj.stroke_points(obj.paint[0]), location)
    new = from_tree(as_tree(sz.snapshot())).objects[obj.id]
    assert not new.surfaces and all(ln.on_surface is None for ln in new.geo.lines) and np.array_equal(new.paint[0].points, location)
    assert sz.undo() and obj.parts() == parts_0


def test_object_remove_takes_with_what_under_it_stands(h=None):
    """Removing a null takes along everything inside it (also deeper), in ONE undo step; an instance of a
    removed object stays. Before, the children stayed behind with a ref to a parent that does not exist."""
    sz = Scene()
    group, inner, inst, free = (sz.new_id() for _ in range(4))
    sz.write(group, kind="null", name="Gruppe")
    sz.write(inner, kind="null", name="innen", parent=group)
    a, _f, _i = fill_quad_in(sz, parent=inner)
    b, _f, _i = fill_quad_in(sz, parent=group)
    sz.write(inst, kind="null", name="Instanz", settings={"modus": "instance", "params": {"source": group}})
    c, _f, _i = fill_quad_in(sz)
    sz.step()
    order, steps = tuple(sz.objects), len(sz._undo)
    nr = sz.rev
    gone = sz.remove(group)
    sz.step()
    assert set(gone) == {group, inner, a.id, b.id} and set(sz.objects) == {inst, c.id}
    assert all(o.parent is None or o.parent in sz.objects for o in sz.objects.values()), "a child refers to a parent that does not exist"
    assert set(sz.changed_since(nr)[1]) == set(gone) and len(sz._undo) == steps + 1
    assert sz.undo() and tuple(sz.objects) == order and sz.objects[a.id].parent == inner
    assert sz.redo() and set(sz.objects) == {inst, c.id}


def fill_quad_in(sz, parent=None):
    """A fill square (like fill_quad) in an existing scene, under a null."""
    _sz, obj, ids = fill_quad(sz, parent)
    return obj, obj.surfaces[0], ids


def test_loft_loses_the_cut_whose_line_deleted_was(h=None):
    """Review R, section D: if the line of a cross section is deleted, the loft loses that section and
    runs through the remaining ones (as in the old program) – before, the last shape stayed in the core, with the section as a
    ghost. What lies on the loft keeps its location. If only one section remains, the last shape stands."""
    from sketch_machine import loft
    from tests.test_core_shared import pipe
    d, sz, obj = pipe()
    secs = d["kreise"]
    fl = obj.surfaces[0]
    g0 = obj.grid(fl)
    assert len(fl.data["sources"]) == 3 and "shape" not in fl.data
    uv = np.stack([np.linspace(2, 6, 5), np.linspace(3, 9, 5)], 1)
    sz.write(obj.id, paint=(Stroke(sz.new_id(), np.full(5, 0.05), on_surface=(fl.id, uv)),))
    sz.step()
    location_0 = obj.stroke_points(obj.paint[0])
    sz.write(obj.id, geo=without_line(obj.geo, secs[1]))
    sz.step()
    f2 = obj.surfaces[0]
    g1 = obj.grid(f2)
    assert len(f2.data["sources"]) == 2 and "shape" not in f2.data and len(f2.border) == len(fl.border) - 1, "the section did not fall"
    assert g1.shape[0] < g0.shape[0] and all(obj.geo.line(i) is not None for e in f2.border for i in kf_members(e))
    for circle, row in ((secs[0], g1[0]), (secs[2], g1[-1])):
        d = np.linalg.norm(row[:, None] - obj.geo.points(obj.geo.line(circle))[None], axis=2).min(axis=1).max()
        assert d < 0.05, f"the loft no longer runs through its remaining sections ({d:.3f})"
    # the paint stays where it was – as far as the new surface still lies there (the tube is without the middle circle
    # derselbe Zylinder)
    assert float(np.abs(obj.stroke_points(obj.paint[0]) - location_0).max()) < 0.02, "the paint on the loft moved"
    new = from_tree(as_tree(sz.snapshot())).objects[obj.id]
    assert np.array_equal(new.grid(new.surfaces[0]), g1), "session and file do not show the same"
    # another section gone: only one would remain – the last shape stands
    sz.write(obj.id, geo=without_line(obj.geo, secs[2]))
    assert "shape" in obj.surfaces[0].data and np.array_equal(obj.grid(obj.surfaces[0]), g1)
    assert sz.undo() and sz.undo() and obj.surfaces[0] is fl and obj.grid(fl) is g0


def kf_members(entry):
    from sketch_machine.core import curve_surface as kf
    return kf.members(entry)


def test_only_what_the_shape_determines_leads_after(h=None):
    """A surface is only followed when an input changes that really determines its shape (Felix 29.11.,
    report 11; Lines.inputs, KINDS[kind].shapes). At the harbour silo the core followed 7 surfaces in the edge drag, of
    which 4 did not change their grid: a line that only touched its EDGE counted as a neighbor – but its kink
    enters the shape only for lines ON the surface. Likewise a frozen surface hangs on no line and
    a held one (an edge line is missing) no longer on its edge. Per case: dragging an edge point or the
    nudged line does not compute the surface, record and compute result stay the same."""
    from tests.test_core import N as NQ
    from tests.test_core import quad
    from sketch_machine.core import rebuild

    def drag(sz, o, row, dy=0.3):
        COUNTER.clear()
        sz.write(o.id, geo=offset(o.geo, [row], [o.geo.P[row] + [0.0, dy, 0.0]]))
        sz.step()
        return COUNTER["nachfuehren"]

    # 1. a line that touches a corner of the edge: dragging its other end does not compute the surface …
    sz = Scene()
    o, fl, ids = quad(sz, net=False)
    j = sz.new_id()
    sz.write(o.id, geo=with_line(o.geo, j, segment([0, 0, 0], [-1, 0.5, -1], NQ), users={0: row_from(o.geo, ids["a"], 0)}))
    sz.step()
    fl, g = o.surfaces[0], o.grid(o.surfaces[0])
    assert drag(sz, o, row_from(o.geo, j, NQ - 1)) == 0 and o.surfaces[0] is fl and o.grid(fl) is g, \
        "a line that only touches the edge makes the surface compute"
    # … a line at the node of a line ON the surface does: its kink there is the stiffness with which that
    # line shapes the surface
    sz = Scene()
    o, fl, ids = quad(sz)
    k = sz.new_id()
    middle = row_from(o.geo, ids["quer"], NQ // 2)
    sz.write(o.id, geo=with_line(o.geo, k, np.linspace(o.geo.P[middle], o.geo.P[middle] + [0.4, 0.6, 0.3], 5), users={0: middle}))
    sz.step()
    fl = o.surfaces[0]
    assert drag(sz, o, row_from(o.geo, k, 4)) == 1 and o.surfaces[0] is not fl
    # 2. frozen: no line is an input – dragging an edge corner computes nothing
    sz = Scene()
    o, fl, ids = quad(sz)
    sz.step()
    assert rebuild.helper_surface_set(sz, [fl.id], True) == {fl.id: "frozen"}
    sz.step()
    o = sz.objects[o.id]
    fl, g = o.surface(fl.id), o.grid(o.surface(fl.id))
    own, all_items, ids_fl = o.geo.lines.inputs(fl)
    assert not len(own) and not len(all_items) and ids_fl, "a frozen surface names lines as input of its shape"
    assert drag(sz, o, row_from(o.geo, ids["a"], 0)) == 0 and o.surface(fl.id) is fl and o.grid(fl) is g
    # 3. held (an edge line is missing): the remaining edge determines nothing. For the curve surface (the rest shape
    #    is held) the net lines hold their row, a free line on it keeps shaping; the fill surface holds its
    #    whole shape
    from sketch_machine import loft
    for build in ("curve_surface", "fill_surface"):
        sz = Scene()
        if build == "curve_surface":
            o, fl, ids = quad(sz)
            free = sz.new_id()
            on_its = loft.evaluate_grid(np.stack([np.linspace(4, 12, 7), np.linspace(22, 34, 7)], 1), o.grid(fl), False)
            sz.write(o.id, geo=with_line(o.geo, free, on_its, on_surface=(fl.id, np.zeros((0, 2)))))
            gone, corner, net, on_surface = ids["c"], (ids["a"], 0), (ids["quer"], NQ // 2), (free, 3)
        else:
            sz, o, ids = fill_quad()
            gone, corner, net, on_surface = ids["c"], (ids["a"], 0), (ids["quer"], N // 2), None
        sz.step()
        sz.write(o.id, geo=without_line(o.geo, gone))
        sz.step()
        fl = o.surfaces[0]
        g = o.grid(fl)
        assert ("shape" in fl.data) and g is not None, f"{build}: does not hold its shape"
        assert drag(sz, o, row_from(o.geo, *corner)) == 0 and o.surfaces[0] is fl and o.grid(fl) is g, \
            f"{build}: a held surface computes when its remaining edge is dragged"
        assert drag(sz, o, row_from(o.geo, *net)) == 0 and o.surfaces[0] is fl and o.grid(fl) is g, \
            f"{build}: a held surface computes when a net line is dragged"
        if on_surface is not None:
            assert drag(sz, o, row_from(o.geo, *on_surface)) == 1 and not np.array_equal(o.grid(o.surfaces[0]), g), \
                f"{build}: the line on the held surface no longer shapes it"
        new = from_tree(as_tree(sz.snapshot())).objects[o.id]
        assert np.array_equal(_shape(new, new.surfaces[0]), _shape(o, o.surfaces[0])), f"{build}: session and file do not show the same"
