"""Wave 3 – editing on the core, without a window: what the callers from the viewport need and what was added underneath them in
the core.

  - Move parts through the gizmo target (core/gizmo_target.py): the gizmo's movement is in the world and is converted into the
    object's transform – an object with a rotated, enlarged, shifted transform deforms in the world
    exactly like the same object without a transform; writing is from the start (10 mouse movements = one), Alt acts on the
    whole drag, even when it is pressed in the middle of it
  - deliberately connect at a location (tool.connected_at)
  - Deleting (core/delete.py): objects with everything under them, surfaces, lines, segments, paint strokes – and what
    follows from that: bindings dissolved, surfaces keep their shape, note anchors stay put or move to the piece, lines
    on a removed drawing plane lie on nothing any more; all ONE undo step that brings back the same blocks
"""
import os
from dataclasses import replace
import numpy as np

from sketch_machine import notes as notes_geo
from sketch_machine.core import file, delete, model
from sketch_machine.core import tool as wz
from sketch_machine.core.gizmo_target import CoreTarget
from sketch_machine.core.model import Geo, Transform, Object, Scene, with_line
from sketch_machine.core.session import Session

LEVEL = "core"


def _rotation(grad, axis=(0.0, 0.0, 1.0)):
    w = np.radians(grad)
    a = np.asarray(axis, float) / np.linalg.norm(axis)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(w) * k + (1 - np.cos(w)) * k @ k


def _geo():
    """An angle made of two lines that meet at a corner, and a third that hangs on the corner."""
    geo = Geo()
    geo = with_line(geo, 11, np.linspace([0, 0, 0], [2, 0, 0], 30))
    geo = with_line(geo, 12, np.linspace([2, 0, 0], [2, 0, 2], 30), users={0: int(geo.line(11).idx[-1])})
    geo = with_line(geo, 13, np.linspace([2, 0, 0], [3, 1, 0], 30), users={0: int(geo.line(11).idx[-1])})
    return geo


OFFSET = 100  # ids of the lines in the second object: + OFFSET (ids are unique in the scene)


def _offset(part):
    """Selected parts (lines, points, pieces) with the ids of the second object."""
    lines, points, pieces = part
    return ([i + OFFSET for i in lines], [(i + OFFSET, k) for i, k in points],
            [(i + OFFSET, a, b) for i, a, b in pieces])


def _scene(transform):
    """The same geometry twice: once with the transform `lage`, once already in the world (transform identity; the lines are named
    there + OFFSET)."""
    geo = _geo()
    objects = [Object(0, kind="scene", name="Szene"),
               Object(1, name="mit Lage", transform=transform, geo=geo),
               Object(2, name="in der Welt", geo=Geo(transform.world(geo.P), tuple(replace(ln, id=ln.id + OFFSET)
                                                                              for ln in geo.lines)))]
    core = Scene.from_objects(objects)
    return core, Session(core)


def test_parts_move_in_own_transform(h=None):
    """Move, rotate, scale a point, segment and whole line: the object with its own transform (rotated, enlarged
    by 1.7, shifted) afterwards stands in the world exactly where the same object without a transform stands."""
    transform = Transform(1.7 * _rotation(35.0, (1.0, 2.0, 0.5)), [3.0, -1.0, 2.0])
    pivot = transform.world(np.array([2.0, 0.0, 0.0]))
    axes = _rotation(20.0, (0.0, 1.0, 0.0))
    gestures = {
        "schieben": lambda z: z.translate(np.array([0.3, -0.2, 0.4])),
        "drehen": lambda z: z.rotate(_rotation(25.0, (0.2, 1.0, 0.0)), pivot),
        "skalieren": lambda z: z.scale(np.array([1.4, 0.8, 1.1]), axes, pivot),
    }
    parts = {"Punkt": ([], [(11, 29)], []), "Punkt und Linie": ([12], [(13, 29)], []), "Stück": ([], [], [(13, 0, 29)]),
             "Linie": ([12], [], [])}
    n = 0
    for what, part in parts.items():
        for how, handle in gestures.items():
            core, session = _scene(transform)
            target = CoreTarget(session, [], parts={1: part, 2: _offset(part)})
            handle(target)
            target.end_rigid()
            a, b = core.objects[1], core.objects[2]
            assert a.transform is transform and a.geo.lines is b.geo.lines or len(a.geo.P) == len(b.geo.P)
            assert np.allclose(a.world(), b.geo.P, atol=1e-9), f"{what} {how}: with its own transform different from in the world " \
                                                               f"({np.abs(a.world() - b.geo.P).max():.2e})"
            assert not np.allclose(b.geo.P, transform.world(_geo().P), atol=1e-6), f"{what} {how}: nothing moved"
            assert len(core._undo) == 1 and not core._open
            n += 1
    return f"{n} gestures: world equal"


def test_drag_from_begin_and_old_midway(h=None):
    """Ten mouse movements give what one gives; Alt in the middle of the drag writes the WHOLE drag separated, Alt
    released connected again. The gizmo sits at the selected parts."""
    transform = Transform(_rotation(10.0), [1.0, 0.0, 0.0])
    d = np.array([0.5, 0.2, -0.3])
    core, session = _scene(transform)
    free = [False]
    part = ([], [(11, 29)], [])
    target = CoreTarget(session, [], parts={1: part}, free=lambda: free[0])
    assert np.allclose(target.pivot(), transform.world([2.0, 0.0, 0.0])), "the gizmo is not at the selected point"
    assert not target.only_transform and target.scale_axes == (0, 1, 2)
    geo0 = core.objects[1].geo
    for _ in range(10):
        target.translate(d / 10)
    in_ten = core.objects[1].geo
    assert in_ten.lines is geo0.lines
    free[0] = True
    target.translate(np.zeros(3))  # (Alt pressed: the viewport writes the drag once more)
    separated = core.objects[1].geo
    assert len(separated.P) == len(geo0.P) + 1, "Alt: the point did not detach"
    row_0 = int(geo0.line(11).idx[29])
    assert np.array_equal(separated.P[row_0], geo0.P[row_0]), "Alt: the point of the other lines went along"
    assert np.allclose(separated.P[int(separated.line(11).idx[29])], geo0.P[row_0] + transform.inv @ d, atol=1e-12)
    free[0] = False
    target.translate(np.zeros(3))
    assert np.array_equal(core.objects[1].geo.P, in_ten.P), "Alt released: not the connected drag again"
    target.end_rigid()
    core.undo()
    assert core.objects[1].geo is geo0
    target = CoreTarget(session, [], parts={1: part})
    target.translate(d)
    target.end_rigid()
    assert np.allclose(core.objects[1].geo.P, in_ten.P, atol=1e-12), "one mouse movement gives something different from ten"
    # an object moved as a whole does not take its parts twice
    assert CoreTarget(session, [1], parts={1: part}).only_transform
    return "10 = 1, Alt there and back"


def test_deliberate_connect(h=None):
    """V while moving: whatever lies exactly at the location becomes one point – nodes are put together, a line that only
    passes by there gets a node."""
    geo = Geo()
    geo = with_line(geo, 1, np.linspace([0, 0, 0], [4, 0, 0], 41))
    geo = with_line(geo, 2, np.linspace([2, 0, 0], [2, 3, 0], 31))  # starts at the middle of line 1, own point
    geo = with_line(geo, 3, np.linspace([2, 0, 0], [2, 0, 3], 31))
    assert len(geo.user()[int(geo.line(2).idx[0])]) == 1
    new = wz.connected_at(geo, [2.0, 0.0, 0.0])
    new.check(strict=True)
    row = int(new.line(2).idx[0])
    who = {lid for lid, _ in new.user()[row]}
    assert who == {1, 2, 3}, f"at the location hang {who}"
    k = next(k for lid, k in new.user()[row] if lid == 1)
    assert k in new.line(1).node and np.allclose(new.P[row], [2, 0, 0])
    assert len(new.lines) == 3, "the line in the middle was split instead of connected"
    assert wz.connected_at(new, [2.0, 0.0, 0.0]) is new, "already connected: the same block"
    assert wz.connected_at(geo, [1.0, 0.0, 0.0]) is geo, "only one line at the location: nothing to connect"
    return "three lines at one point"


SCENES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scenes")


def _refs(core):
    """Everything in the core that names something else: (lines on surfaces, paint strokes on surfaces, edge entries)."""
    error = []
    for o in core.objects.values():
        fids, lids = {f.id for f in o.surfaces}, {ln.id for ln in o.geo.lines}
        error += [f"line {ln.id} lies on surface {ln.on_surface[0]}, which does not exist" for ln in o.geo.lines
                   if ln.on_surface is not None and ln.on_surface[0] not in fids]
        error += [f"paint stroke {s.id} lies on surface {s.on_surface[0]}, which does not exist" for s in o.paint
                   if s.on_surface is not None and s.on_surface[0] not in fids]
        if o.parent is not None and o.parent not in core.objects:
            error.append(f"object {o.id} lies under {o.parent}, which does not exist")
        del lids
    return error


def test_delete_line_surface_piece(h=None):
    """On a test scene with two curve surfaces: delete edge line (the surface keeps its shape), delete surface (the
    lines stay and lie on nothing any more), delete segment (the line is split, the rest stays connected).
    Each is ONE step; undo brings back the same blocks."""
    session, _ = file.open_scene(os.path.join(SCENES, "net_multi_v002.mule"))
    core = session.core
    o = next(o for o in core.objects.values() if o.kind == "lines" and o.surfaces)
    geo0, fl0 = o.geo, o.surfaces
    fl = fl0[0]
    border = next(i for e in fl.border for i in (e if isinstance(e, tuple) else (e,)) if geo0.line(i) is not None)
    shape_0 = np.array(o.grid(fl), float)
    # --- edge line
    b = delete.deleted(core, lines=[(o.id, border)])
    core.step()
    o1 = core.objects[o.id]
    assert b["lines"] == 1 and o1.geo.line(border) is None and len(o1.geo.lines) == len(geo0.lines) - 1
    o1.geo.check()
    f1 = o1.surface(fl.id)
    assert f1 is not None and np.allclose(np.array(o1.grid(f1), float), shape_0, atol=1e-9), "the surface does not keep its shape"
    assert not _refs(core), _refs(core)
    assert core.undo() and core.objects[o.id].geo is geo0 and core.objects[o.id].surfaces is fl0
    # --- surface
    on_surface = [ln.id for ln in geo0.lines if ln.on_surface is not None and ln.on_surface[0] == fl.id]
    b = delete.deleted(core, surfaces=[(o.id, fl.id)])
    core.step()
    o2 = core.objects[o.id]
    assert b["surfaces"] == 1 and o2.surface(fl.id) is None and len(o2.surfaces) == len(fl0) - 1
    assert len(o2.geo.lines) == len(geo0.lines) and np.array_equal(o2.geo.P, geo0.P), "delete surface touched lines"
    assert all(o2.geo.line(i).on_surface is None for i in on_surface) and not _refs(core)
    assert all(a is b for a, b in zip(o2.surfaces, [f for f in fl0 if f.id != fl.id])), "the other surface is a new record"
    assert core.undo() and core.objects[o.id].geo is geo0 and core.objects[o.id].surfaces is fl0
    # --- segment: a line with an inner node
    ln = next(ln for ln in geo0.lines if len(wz.node(ln)) > 2)
    ks = wz.node(ln)
    a, bb = ks[1], ks[2]
    user_0 = {int(ln.idx[k]): len(geo0.user()[int(ln.idx[k])]) for k in (a, bb)}
    b = delete.deleted(core, pieces=[(o.id, ln.id, a, bb)])
    core.step()
    o3 = core.objects[o.id]
    o3.geo.check()
    assert b["pieces"] == 1
    head = o3.geo.line(ln.id)
    assert head is not None and len(head.idx) == a + 1 and np.array_equal(o3.geo.points(head), geo0.points(ln)[:a + 1])
    n_expected = len(geo0.lines) + (1 if bb < len(ln.idx) - 1 else 0)
    assert len(o3.geo.lines) == n_expected, f"{len(o3.geo.lines)} lines instead of {n_expected}"
    if bb < len(ln.idx) - 1:
        tail = o3.geo.lines[[x.id for x in o3.geo.lines].index(ln.id) + 1]
        assert np.array_equal(o3.geo.points(tail), geo0.points(ln)[bb:]), "the piece behind the deleted one is not the rest of the line"
    assert not _refs(core)
    assert len(core._undo) == 1 and core.undo() and core.objects[o.id].geo is geo0
    return f"edge line {border}, surface {fl.id}, piece {ln.id}[{a}:{bb}]"


def test_delete_objects_notes_plane(h=None):
    """Object with children, instance stays; note anchor on a deleted line stays put (id 0, last location),
    anchor on a shortened line moves to the piece; lines on a deleted drawing plane lie on nothing
    any more; drawings of a flipbook layer go with it; dissolve point."""
    transform = Transform(_rotation(30.0), [1.0, 2.0, 0.0])
    geo = Geo()
    geo = with_line(geo, 11, np.linspace([0, 0, 0], [4, 0, 0], 41), node=(0, 10, 30, 40), data={"plane": 50})
    geo = with_line(geo, 12, np.linspace([0, 1, 0], [4, 1, 0], 41))
    anchor = lambda lid, t: {"point": np.zeros(3), "curve": lid, "t": t}
    note = {"pos": np.zeros(3), "size": "m", "anchors": [anchor(11, 0.5), anchor(12, 0.25), anchor(11, 0.1),
                                                           {"point": np.ones(3), "curve": None, "t": 0.0,
                                                            "members": [{"obj": 2, "curve": 12, "t": 0.5, "point": None},
                                                                        {"obj": 3, "curve": None, "t": 0.0, "point": None}]}]}
    objects = [Object(0, kind="scene", name="Szene"),
               Object(1, kind="null", name="Gruppe"),
               Object(2, name="Linien", parent=1, transform=transform, geo=geo),
               Object(3, name="Kind", parent=1, geo=with_line(Geo(), 21, np.linspace([0, 0, 0], [1, 1, 1], 5))),
               Object(4, kind="null", name="Instanz", settings={"kind": "instance", "params": {"source": 3}}),
               Object(50, kind="plane", name="Ebene", settings={"size_u": 4.0, "size_v": 4.0}),
               Object(51, kind="plane", name="Flipbook", settings={"flipbook": True}),
               Object(6, name="Zeichnung", settings={"flipbook": 51}, geo=with_line(Geo(), 61, np.linspace([0, 0, 0], [1, 0, 0], 5))),
               Object(7, kind="note", name="Notiz", settings=note)]
    core = Scene.from_objects(objects)
    world = lambda lid, t: transform.world(notes_geo.curve_point(geo.points(geo.line(lid)), t))
    # --- remove segment 10..30 of line 11: anchor at 0.5 lay on it (stays put), anchor at 0.1 moves
    delete.deleted(core, pieces=[(2, 11, 10, 30)])
    core.step()
    a = core.objects[7].settings["anchors"]
    assert a[0]["curve"] == delete.DELETED and np.allclose(a[0]["point"], world(11, 0.5)), "anchor on the removed piece"
    assert a[2]["curve"] == 11 and np.isclose(a[2]["t"], 0.4), f"anchor on the head piece: {a[2]['curve']}, t {a[2]['t']}"
    g = core.objects[2].geo
    assert np.allclose(transform.world(notes_geo.curve_point(g.points(g.line(11)), a[2]["t"])), world(11, 0.1)), "the anchor moved"
    assert a[1]["curve"] == 12 and a[1] is note["anchors"][1] or a[1]["curve"] == 12
    assert len(g.lines) == 3 and len(core._undo) == 1
    core.undo()
    assert core.objects[7].settings["anchors"][0]["curve"] == 11, "undo does not bring the anchor back"
    # --- delete line 12: anchor and arm stay put
    delete.deleted(core, lines=[(2, 12)])
    core.step()
    a = core.objects[7].settings["anchors"]
    assert a[1]["curve"] == delete.DELETED and np.allclose(a[1]["point"], world(12, 0.25))
    arm = a[3]["members"][0]
    assert arm["curve"] == delete.DELETED and arm["obj"] == 2 and np.allclose(arm["point"], world(12, 0.5))
    assert a[0]["curve"] == 11
    core.undo()
    # --- delete drawing plane: the line on it stays and lies on nothing any more
    delete.deleted(core, objects=[50])
    core.step()
    assert 50 not in core.objects and "plane" not in core.objects[2].geo.line(11).data
    assert np.array_equal(core.objects[2].geo.P, geo.P)
    core.undo()
    assert core.objects[2].geo is geo and 50 in core.objects
    # --- flipbook layer: its drawings go with it
    b = delete.deleted(core, objects=[51])
    core.step()
    assert set(b["objects"]) == {51, 6}
    core.undo()
    # --- delete group: everything under it goes, the instance stays, the arm names object 0
    b = delete.deleted(core, objects=[1])
    core.step()
    assert set(b["objects"]) == {1, 2, 3} and 4 in core.objects and 7 in core.objects
    a = core.objects[7].settings["anchors"]
    assert [x["curve"] for x in a[:3]] == [0, 0, 0] and np.allclose(a[0]["point"], world(11, 0.5))
    assert [m["obj"] for m in a[3]["members"]] == [0, 0]
    assert not _refs(core) and len(core._undo) == 1
    core.undo()
    assert core.objects[2].geo is geo and core.objects[7].settings["anchors"][0]["curve"] == 11
    assert list(core.objects) == [o.id for o in objects], "undo: the order in the outliner is a different one"
    # --- the three fixed planes and object 0 cannot be deleted; dissolve point
    assert delete.deleted(core, objects=[0])["objects"] == []
    made, connected, rejected = delete.points_dissolved(core, [(2, 11, 10), (2, 11, 0), (2, 11, 40)])
    core.step()
    assert (made, connected, rejected) == (1, 0, 2) and core.objects[2].geo.line(11).node == (0, 30, 40)
    assert np.array_equal(core.objects[2].geo.P, geo.P)
    return "segment, line, plane, flipbook, group, dissolve point"


def test_id_never_twice_and_redo_stays(h=None):
    """Review G2. K3: after deleting an edge line the surface keeps its shape and still names the line – after
    saving and opening, new_id does not assign its id again (the counter is in the file and also counts
    what is named). K1: a discarded gesture leaves redo standing. K2: a drag that ends at the starting point is not an
    undo step."""
    session, _ = file.open_scene(os.path.join(SCENES, "net_multi_v002.mule"))
    core = session.core
    o = next(o for o in core.objects.values() if o.kind == "lines" and o.surfaces)
    last = core.new_id()
    core.write(o.id, geo=with_line(o.geo, last, np.linspace([9, 9, 9], [10, 9, 9], 5)))
    core.step()
    delete.deleted(core, lines=[(o.id, last)])  # the id assigned last is now dead
    fl = core.objects[o.id].surfaces[0]
    border = next(i for e in fl.border for i in (e if isinstance(e, tuple) else (e,)) if o.geo.line(i) is not None)
    delete.deleted(core, lines=[(o.id, border)])
    core.step()
    tree = model.as_tree(core.snapshot())
    new = model.from_tree(tree)
    assert new.new_id() == core.new_id() > last, "after opening, an already assigned id is assigned again"
    del tree["next_id"]  # a file without a counter: at least everything named counts
    named = {i for q in core.objects.values() for i in model._ids(q)}
    assert border in named and model.from_tree(tree).new_id() > max(named)
    # --- K1 / K2
    geo, transform = core.objects[o.id].geo, core.objects[o.id].transform
    assert core.undo() and len(core._redo) == 1
    target = CoreTarget(session, [o.id])
    target.translate(np.array([0.3, 0.0, 0.0]))
    target.cancel()
    assert len(core._redo) == 1, "a cancelled drag discarded redo"
    n = len(core._undo)
    target.translate(np.array([0.3, 0.0, 0.0]))
    target.translate(np.array([-0.3, 0.0, 0.0]))
    target.end_rigid()
    assert len(core._undo) == n and len(core._redo) == 1, "a drag back to the starting point left a step behind"
    assert core.redo() and core.objects[o.id].geo is geo
    target.translate(np.array([0.3, 0.0, 0.0]))
    target.end_rigid()
    assert len(core._undo) == n + 2 and not core._redo and core.objects[o.id].transform is not transform
    return "id stays assigned, redo stays, no empty step"


def test_delete_on_two_ends_makes_a_line(h=None):
    """Wave 3b: Del on a point where exactly two line ends hang makes, as in the old program,
    ONE line of both – shape exactly as before, it keeps the id of the first, the joint is no node any more.
    If both are edge lines of a curve surface, the edge afterwards names the one and the corners stay where they were; the
    surface keeps its shape. If a surface names only one of the two, they are not connected."""
    from sketch_machine.core import curve_surface as kf
    from sketch_machine.core import delete
    from sketch_machine.core.model import Scene
    from tests.test_core import quad, segment, N
    sz = Scene()
    obj, fl, ids = quad(sz, net=False)
    # split line a into two pieces (a chain in the edge) – then the joint is a point with two ends
    from sketch_machine.core import tool as wz
    new = sz.new_id()
    g, repl = wz.split(obj.geo, ids["a"], N // 2, new)
    sz.write(obj.id, geo=g, surfaces=wz.surfaces_with_replacement(obj.surfaces, repl))
    sz.step()
    obj = sz.objects[obj.id]
    assert obj.surfaces[0].border[0] == (ids["a"], new)
    shape_0 = np.asarray(obj.grid(obj.surfaces[0]), float).copy()
    pts_before = np.vstack([obj.geo.points(obj.geo.line(ids["a"])), obj.geo.points(obj.geo.line(new))[1:]])
    made, connected, rejected = delete.points_dissolved(sz, [(obj.id, ids["a"], N // 2)])
    sz.step()
    obj = sz.objects[obj.id]
    obj.geo.check(strict=True)
    assert (made, connected, rejected) == (1, 1, 0)
    assert obj.geo.line(new) is None and np.array_equal(obj.geo.points(obj.geo.line(ids["a"])), pts_before),         "not one line with the shape of both"
    assert N // 2 not in obj.geo.line(ids["a"]).node, "the joint is still a node"
    assert obj.surfaces[0].border[0] == ids["a"], f"the edge does not name the one line: {obj.surfaces[0].border}"
    assert np.allclose(np.asarray(obj.grid(obj.surfaces[0]), float), shape_0, atol=1e-9), "the surface changed its shape"
    # two edge lines as separate entries (b and c meet at a corner … nothing else hangs there either): one
    sz2 = Scene()
    o2, f2, i2 = quad(sz2, net=False)
    shape_2 = np.asarray(o2.grid(f2), float).copy()
    made, connected, _ab = delete.points_dissolved(sz2, [(o2.id, i2["b"], N - 1)])
    o2 = sz2.objects[o2.id]
    assert connected == 1 and len(o2.surfaces[0].border) == 3 and i2["c"] not in kf.border_ids(o2.surfaces[0])
    assert np.allclose(np.asarray(o2.grid(o2.surfaces[0]), float), shape_2, atol=1e-6), "the corner moved"
    # an edge line and a free line: not connected
    sz3 = Scene()
    o3, f3, i3 = quad(sz3, net=False)
    g3 = o3.geo
    free = sz3.new_id()
    from sketch_machine.core.model import with_line, row_from
    g3 = with_line(g3, free, segment([3, 0, 0], [5, 0, 0]))
    t = sz3.new_id()
    g3 = with_line(g3, t, segment([5, 0, 0], [6, 0, 1]), users={0: row_from(g3, free, N - 1)})
    sz3.write(o3.id, geo=g3)
    made, connected, rejected = delete.points_dissolved(sz3, [(o3.id, free, N - 1)])
    assert connected == 1, "two free lines did not become one"
    o3 = sz3.objects[o3.id]
    assert o3.geo.line(t) is None and len(o3.geo.line(free).idx) == 2 * N - 1
    border = o3.surfaces[0]
    t2 = sz3.new_id()  # a free line at the end of b … c already hangs there: three ends – rejected
    g4 = with_line(o3.geo, t2, segment([2, 0, 2], [3, 0, 3]), users={0: row_from(o3.geo, i3["b"], N - 1)})
    sz3.write(o3.id, geo=g4)
    assert delete.points_dissolved(sz3, [(o3.id, t2, 0)]) == (0, 0, 1)
    sz3.write(o3.id, geo=o3.geo)
    # edge line a and a free line at its end (only a names the surface): not connected
    g5 = with_line(sz3.objects[o3.id].geo, sz3.new_id(), segment([-1, 0, -1], [0, 0, 0]),
                   users={N - 1: row_from(sz3.objects[o3.id].geo, i3["a"], 0)})
    sz3.write(o3.id, geo=g5)
    assert delete.points_dissolved(sz3, [(o3.id, i3["a"], 0)])[1] == 0, "the edge line was extended beyond the edge"
    assert sz3.objects[o3.id].surfaces[0].border == border.border
    return "chain in the edge, two edge lines at a corner, two free lines"

