"""The transform is THE ONE location of an object – of every kind – and also carries the size (package 2b; Felix 28.11.: scaling
whole objects acts on the transform, as in Blender). Without a window.

The scene: one object per kind, each at a location of its own – line object with curve surface (rotated and shifted),
group above it, instance of the line object with size 1.5, own drawing plane, mesh with a skewed matrix. The old program built
it once; it lies as a version 6 file under tests/scenes_alt/lage_alle_arten.mule, where the
old program showed each object, in tests/assets/kern_lage_alt.json (both recorded at state 2e2711c, before the
old scene model was deleted), and once converted in the core format under tests/assets/kern_lage.mule – that is
the starting scene of the other tests.

What is checked:
  - the converter puts the location of line object, null, instance, drawing plane and mesh ONLY into the transform (none of it
    is in the settings any more), and in the core each object is read where the old program showed it
  - moving, rotating, scaling (uniform, non-uniform, mirrored) through the gizmo target write per object
    only the transform: geometry, surfaces, paint layer AND settings stay the same records
  - what is read afterwards is transform × before (lines, nets, plane, mesh, instance); the stroke width grows along
  - file round trip with a stretched transform: bit for bit the same transform; an older core version is rejected
  - undo/redo only set the ref to the transform
  - moving touches no line (world points are derived: computed once per transform, when someone reads)
"""
import json
import os
import tempfile

import numpy as np

from sketch_machine import instances, scenefile
from sketch_machine.core import file, read, model
from sketch_machine.core.gizmo_target import CoreTarget
from sketch_machine.core.model import Transform, Scene, as_tree, from_tree
from sketch_machine.core.session import Session

LEVEL = "core"
TESTS = os.path.dirname(os.path.abspath(__file__))


def _target():
    """Where the old program showed the objects of the scene; the objects are named there after their names (loading an
    old file assigns the ids anew), the lines are in their order in the object."""
    with open(os.path.join(TESTS, "assets", "kern_lage_alt.json"), encoding="utf-8") as f:
        return json.load(f)


def _ids(expected, core):
    """Ids per kind (group, st, inst, plane, mesh) in this scene."""
    after_name = {o.name: o.id for o in core.objects.values()}
    return {k: after_name[name] for k, name in expected["namen"].items()}


def _core():
    """The starting scene in the core -> (target, scene, ids per kind)."""
    expected = _target()
    core = file.open_scene(os.path.join(TESTS, "assets", "kern_lage.mule"))[0].core
    return expected, core, _ids(expected, core)


def _world(core):
    """What the readers read from the core: world points per line (read.points), points of the net per surface (read.net_world)
    – the derived fields themselves, not copied."""
    lines = [o for o in core.objects.values() if o.kind == "lines"]
    return ({t.id: read.points(o, t) for o in lines for t in read.parts(o)},
            {fl.id: read.net_world(o, fl)[0] for o in lines for fl in o.surfaces if read.has_shape(o, fl)})


def test_converter_places_the_location_only_in_the_transform(h=None):
    expected = _target()
    session = file.open_scene(os.path.join(TESTS, "scenes_alt", "lage_alle_arten.mule"))[0]  # (version 6: the converter)
    assert not session.report["missing"], session.report
    core = session.core
    ids = _ids(expected, core)
    o = core.objects
    st_old = expected["linienobjekt"]
    # line object: transform as before; the axes are relative to it and missing when they are those of the transform
    assert np.allclose(o[ids["st"]].transform.a, st_old["a"]) and np.allclose(o[ids["st"]].transform.t, st_old["t"])
    assert "axes" not in o[ids["st"]].settings, "axes in world direction are no second location any more"
    # instance: size in the transform, no longer in the settings
    inst = o[ids["inst"]]
    assert "scale" not in inst.settings["params"] and inst.settings["params"]["source"] == ids["st"]
    assert np.isclose(inst.transform.size, 1.5) and np.allclose(inst.transform.a, 1.5 * np.array(expected["instanz"]["axes"]))
    # plane: columns u, v, normal; middle
    e = o[ids["plane"]]
    assert not {"origin", "achse_u", "achse_v", "axis_u", "axis_v"} & set(e.settings)
    assert np.allclose(e.transform.a, np.column_stack([[0, 1, 0], [0, 0, 1], [1, 0, 0]])) and np.allclose(e.transform.t, [-3, 1, 0.5])
    # mesh: its matrix
    m = o[ids["mesh"]]
    assert "xform" not in m.settings and np.allclose(m.transform.matrix(), expected["mesh"]["xform"])
    assert np.allclose(o[ids["gruppe"]].transform.t, [1, 2, 3])
    # in the core everything is read where the old program showed it
    lines = o[ids["st"]].geo.lines
    p, n = _world(core)
    assert len(lines) == len(expected["lines"]) and n, "not the same lines and surfaces"
    assert all(np.allclose(p[ln.id], q, atol=1e-12) for ln, q in zip(lines, expected["lines"])), "the lines lie elsewhere"
    eb = read.drawing_plane(e)
    assert np.allclose(eb.corners(), expected["plane"]["corners"]) and (eb.size_u, eb.size_v) == (4.0, 6.0)
    assert np.allclose(read.mesh_matrix(m), expected["mesh"]["xform"])
    assert np.allclose(instances.matrix(core, inst), expected["instanz"]["matrix"]), "the instance stands elsewhere"
    assert np.allclose(o[ids["st"]].transform.axes, st_old["axes"]), "axes for the gizmo as in the old program"
    return "line object, group, instance, plane, mesh: location only in the transform, read as in the old program"


def _drag(core, oids, gesture):
    target = CoreTarget(Session(core), oids)
    gesture(target)
    target.end_rigid()


def test_move_writes_at_each_kind_only_the_transform(h=None):
    """Move, rotate, scale uniformly and skewed, mirror – on all object kinds at once: per object the
    transform is M × before, all other parts are the same records; what is read is M × before."""
    _old, core, ids = _core()
    st, plane, mesh = (lambda: core.objects[ids["st"]]), (lambda: core.objects[ids["plane"]]), (lambda: core.objects[ids["mesh"]])
    all_items = [ids[k] for k in ("gruppe", "st", "inst", "plane", "mesh")]
    w = np.radians(40.0)
    rot = np.array([[1, 0, 0], [0, np.cos(w), -np.sin(w)], [0, np.sin(w), np.cos(w)]])
    axes = np.array([[np.cos(w), -np.sin(w), 0], [np.sin(w), np.cos(w), 0], [0, 0, 1]])
    piv = np.array([0.4, -0.2, 1.1])
    handles = {
        "move": (lambda z: z.translate(np.array([1.0, -2.0, 0.5])), np.eye(3), np.array([1.0, -2.0, 0.5])),
        "rotate": (lambda z: z.rotate(rot, piv), rot, piv - rot @ piv),
        "uniform": (lambda z: z.scale(np.full(3, 1.8), np.eye(3), piv), 1.8 * np.eye(3), piv - 1.8 * piv),
        "skewed": (lambda z: z.scale(np.array([2.0, 0.5, 1.2]), axes, piv),
                   axes @ np.diag([2.0, 0.5, 1.2]) @ axes.T, None),
        "mirrored": (lambda z: z.scale(np.array([-1.0, 1.0, 1.0]), np.eye(3), piv), np.diag([-1.0, 1.0, 1.0]), None),
    }
    for name, (handle, m, t) in handles.items():
        t = piv - m @ piv if t is None else t
        prior = {i: core.objects[i].parts() for i in all_items}
        p0, n0 = _world(core)
        corners_0 = read.drawing_plane(plane()).corners()
        mesh0 = np.array(read.mesh_matrix(mesh()))
        inst0 = instances.matrix(core, core.objects[ids["inst"]])
        width_0 = {ln.id: np.array(read.widths(st(), ln), float) for ln in st().geo.lines}
        computed = dict(model.COUNTER)
        _drag(core, all_items, handle)
        for i in all_items:
            o = core.objects[i]
            transform_0 = prior[i][model.PARTS.index("transform")]
            assert np.allclose(o.transform.a, m @ transform_0.a) and np.allclose(o.transform.t, m @ transform_0.t + t), f"{name}: transform of {o.kind}"
            for k, part in zip(model.PARTS, prior[i]):
                assert k == "transform" or getattr(o, k) is part or getattr(o, k) == part, f"{name}: {o.kind} – \"{k}\" was replaced"
        new = {n: c - computed.get(n, 0) for n, c in model.COUNTER.items() if c != computed.get(n, 0)}
        assert not new.get("gitter") and not new.get("nachfuehren"), f"{name}: a surface was computed ({new})"
        image = lambda q: q @ m.T + t
        p1, n1 = _world(core)
        assert all(np.allclose(p1[i], image(p0[i]), atol=1e-9) for i in p0), f"{name}: lines"
        assert n0 and all(np.allclose(n1[i], image(n0[i]), atol=1e-9) for i in n0), f"{name}: surface is not the image of the old one"
        k = abs(np.linalg.det(m)) ** (1 / 3)
        assert all(np.allclose(read.widths(st(), ln), k * width_0[ln.id]) for ln in st().geo.lines), f"{name}: Strichbreite"
        if name != "skewed":  # (skewed: the plane is shown as a rectangle – v perpendicular to u)
            assert np.allclose(read.drawing_plane(plane()).corners(), image(corners_0), atol=1e-9), f"{name}: plane"
        m4 = np.eye(4)
        m4[:3, :3], m4[:3, 3] = m, t
        assert np.allclose(read.mesh_matrix(mesh()), m4 @ mesh0), f"{name}: Mesh"
        # source and instance moved together: the instance keeps showing the source at its own location – M × before
        inst1 = instances.matrix(core, core.objects[ids["inst"]])
        assert np.allclose(inst1 @ m4, m4 @ inst0, atol=1e-9), f"{name}: instance"
    assert len(core._undo) == len(handles), "one gesture = one undo step"
    return ", ".join(handles) + ": per object only the transform, everything shown = transform × before"


def test_only_the_instance_scaled(h=None):
    """Scaling an instance alone concerns only it: its size is in its transform, the source stays."""
    _old, core, ids = _core()
    source_0 = core.objects[ids["st"]].parts()
    settings_0 = core.objects[ids["inst"]].settings
    piv = np.array(core.objects[ids["inst"]].transform.t)
    _drag(core, [ids["inst"]], lambda z: z.scale(np.full(3, 2.0), np.eye(3), piv))
    inst = core.objects[ids["inst"]]
    assert np.isclose(inst.transform.size, 3.0) and np.allclose(inst.transform.t, piv) and inst.settings is settings_0
    assert all(a is b for a, b in zip(core.objects[ids["st"]].parts(), source_0))
    assert "scale" not in read.null_parameter(inst) and np.allclose(np.linalg.norm(inst.transform.axes, axis=0), 1.0)
    return "size 1.5 -> 3.0 in the instance's transform"


def test_file_round_trip_with_stretched_transform(h=None):
    _old, core, ids = _core()
    w = np.radians(20.0)
    axes = np.array([[np.cos(w), 0, np.sin(w)], [0, 1, 0], [-np.sin(w), 0, np.cos(w)]])
    all_items = [ids[k] for k in ("gruppe", "st", "inst", "plane", "mesh")]
    _drag(core, all_items, lambda z: z.scale(np.array([1.9, 0.7, -1.3]), axes, np.array([0.3, 0.2, 0.1])))
    path = os.path.join(tempfile.mkdtemp(prefix="mule_kern_"), "szene.mule")
    tree = as_tree(core.snapshot())
    assert tree["version"] == model.VERSION >= 2
    for d in tree["objects"]:
        # (a line object may have a pivot, "origin" – a point RELATIVE to the object, no second location)
        location = {"xform", "achse_u", "achse_v", "axes"} | ({"origin"} if d["kind"] != "lines" else set())
        assert not location & set(d["settings"]), f"{d['kind']}: location outside the transform in the file"
        assert "scale" not in (d["settings"].get("params") or {}), "size of an instance outside the transform"
    scenefile.write_binary(path, tree)
    new = from_tree(scenefile.read_binary(path))
    for o in core.objects.values():
        q = new.objects[o.id]
        assert np.array_equal(q.transform.a, o.transform.a) and np.array_equal(q.transform.t, o.transform.t), f"{o.kind}: transform different after loading"
        assert np.array_equal(q.geo.P, o.geo.P) and model._same_tree(q.settings, o.settings)
    p0, n0 = _world(core)
    p1, n1 = _world(new)
    assert all(np.array_equal(p1[i], p0[i]) for i in p0) and all(np.allclose(n1[i], n0[i], atol=1e-12) for i in n0)
    # only the current version is read (no layer for older core files)
    try:
        from_tree(dict(tree, version=1))
    except ValueError:
        pass
    else:
        raise AssertionError("a core file of version 1 was read")
    return f"{len(core.objects)} objects, stretched and mirrored: transform bit for bit equal, version 1 rejected"


def test_undo_redo_set_the_transform(h=None):
    _old, core, ids = _core()
    p0, n0 = _world(core)
    transform_0 = core.objects[ids["st"]].transform
    _drag(core, [ids["st"]], lambda z: [z.scale(np.array([1.2, 1.0, 0.9]), np.eye(3), np.zeros(3)) for _ in range(5)])
    transform_1 = core.objects[ids["st"]].transform
    p1, n1 = _world(core)
    assert len(core._undo) == 1 and transform_1 is not transform_0
    assert core.undo() and core.objects[ids["st"]].transform is transform_0
    p, n = _world(core)
    assert all(np.array_equal(p[i], p0[i]) for i in p0) and all(np.array_equal(n[i], n0[i]) for i in n0), "undo: not the snapshot from before"
    assert core.redo() and core.objects[ids["st"]].transform is transform_1
    p, n = _world(core)
    assert all(np.array_equal(p[i], p1[i]) for i in p1) and all(np.array_equal(n[i], n1[i]) for i in n1)
    assert not core.redo()
    return "five mouse movements = one step; back and forth are the same refs"


def test_world_points_are_derived(h=None):
    """Moving touches no line and no net at the core: after the drag, geometry, surfaces and paint layer are
    the same parts, the net relative to the object the same field. World points (read.points) and the net in the world
    (read.net_world) are derived: at the new location, and computed once per transform – whoever reads twice gets
    the same fields."""
    _old, core, ids = _core()
    o = core.objects[ids["st"]]
    geo0, surfaces_0, paint_0, transform_0 = o.geo, o.surfaces, o.paint, o.transform
    p0, n0 = _world(core)
    local_0 = {fl.id: read.net(fl, geo0) for fl in surfaces_0}
    d = np.array([0.0, 4.0, 0.0])
    _drag(core, [ids["st"]], lambda z: z.translate(d))
    o = core.objects[ids["st"]]
    assert o.geo is geo0 and o.surfaces is surfaces_0 and o.paint is paint_0 and o.transform is not transform_0
    assert all(read.net(fl, o.geo) is local_0[fl.id] for fl in o.surfaces), "moving built a net"
    p1, n1 = _world(core)
    assert p1 and all(np.allclose(p1[i], p0[i] + d) for i in p0), "lines: not at the new location"
    assert n1 and all(np.allclose(n1[i], n0[i] + d) for i in n0), "net: not at the new location"
    computed = dict(model.COUNTER)
    p2, n2 = _world(core)
    assert all(p2[i] is p1[i] for i in p1) and all(n2[i] is n1[i] for i in n1), "read twice: different fields"
    assert dict(model.COUNTER) == computed, "read twice: computed once more"
    assert all(np.allclose(o.transform.local(p1[ln.id]), o.geo.P[ln.idx]) for ln in o.geo.lines), "different relative to the object"
    return f"{len(p1)} lines, {len(n1)} net(s): the same parts after the drag, world points once per transform"


def test_transform_computes_correct(h=None):
    w = np.radians(33.0)
    rot = np.array([[np.cos(w), -np.sin(w), 0], [np.sin(w), np.cos(w), 0], [0, 0, 1]])
    transform = Transform(rot @ np.diag([2.0, 0.5, 3.0]), [1.0, 2.0, 3.0])
    p = np.random.default_rng(1).normal(size=(20, 3))
    assert np.allclose(transform.local(transform.world(p)), p) and np.isclose(transform.size, 3.0 ** (1 / 3))
    q = transform.axes
    assert np.allclose(q.T @ q, np.eye(3)) and np.allclose(q, rot), "axes cross without size"
    # normals: stay perpendicular on the stretched surface, length as before
    n, t = np.array([[0.0, 1.0, 0.0]]), np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    nw = transform.direction(n)
    assert np.allclose((t @ transform.a.T) @ nw[0], 0.0) and np.isclose(np.linalg.norm(nw), 1.0)
    skewed = Transform(np.array([[1.0, 0.7, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]), np.zeros(3))
    assert np.allclose((t @ skewed.a.T) @ skewed.direction(n)[0], 0.0)
    assert np.allclose(transform.then(rot, [1, 0, 0]).world(p), transform.world(p) @ rot.T + [1, 0, 0])
    # a flattened transform is not accepted by the scene
    sz = Scene()
    sz.write(1, name="a")
    rev = sz.rev
    try:
        sz.write(1, transform=Transform(np.diag([1.0, 0.0, 1.0]), np.zeros(3)))
    except ValueError:
        pass
    else:
        raise AssertionError("flattened transform accepted")
    assert sz.rev == rev and sz.objects[1].transform is model.ONE
    return "world/local, size, axes cross, normals, flattened rejected"


def test_source_as_whole_moved_instance_stays(h=None):
    """If one moves, rotates or scales the source of an instance AS A WHOLE (a line object – or a group including
    content), the instance stays as it is: the source's transform – location, rotation, size – is not part of what
    the instance shows (as in Blender the object size is not part of the shared data). If instead one drags a child in the
    group on its own, the instance shows it."""
    _old, core, ids = _core()
    gi = core.new_id()
    g = core.objects[ids["gruppe"]]
    core.write(gi, kind="null", name="Gruppe Instanz", transform=g.transform.then(np.eye(3), [0.0, 0.0, 9.0]),
                  settings={"kind": "instance", "params": {"source": ids["gruppe"]}})
    core.step()
    st = lambda: core.objects[ids["st"]]

    def shown(nid):
        m = instances.matrix(core, core.objects[nid])
        return np.vstack([read.points(st(), t) for t in read.parts(st())]) @ m[:3, :3].T + m[:3, 3]

    from_object, from_der_group = shown(ids["inst"]), shown(gi)
    piv = np.array([0.5, 0.5, 0.5])
    w = np.radians(50.0)
    rot = np.array([[np.cos(w), 0, np.sin(w)], [0, 1, 0], [-np.sin(w), 0, np.cos(w)]])
    for handle in (lambda z: z.scale(np.array([2.0, 0.5, 1.5]), np.eye(3), piv), lambda z: z.rotate(rot, piv),
                  lambda z: z.translate(np.array([3.0, 1.0, -2.0]))):
        _drag(core, [ids["gruppe"], ids["st"]], handle)  # the group including its content
        assert np.allclose(shown(ids["inst"]), from_object, atol=1e-9), "instance of the object changed with the source"
        assert np.allclose(shown(gi), from_der_group, atol=1e-9), "instance of the group changed with the source"
    # a child in the group on its own: the instance of the group shows it, that of the object stays
    _drag(core, [ids["st"]], lambda z: z.scale(np.full(3, 2.0), np.eye(3), piv))
    assert np.allclose(shown(ids["inst"]), from_object, atol=1e-9)
    assert not np.allclose(shown(gi), from_der_group, atol=1e-3), "instance of the group does not show the change in the group"
    return "source scaled, rotated, shifted as a whole: instances unchanged; child in the group scaled: visible"


def test_null_transform_is_a_truth(h=None):
    """Review G2, finding 4: a null's location is only in its transform – origin, axes cross and the size of an
    instance are neither in the settings nor in what is read as its settings
    (read.null_parameter), and nothing can be set on the object (writing is through Scene.write);
    instances.py reads only this transform, also a non-uniformly stretched one."""
    _old, core, ids = _core()
    inst = core.objects[ids["inst"]]
    assert not {"origin", "axes", "scale"} & (set(inst.settings) | set(inst.settings["params"]) | set(read.null_parameter(inst))), \
        "origin/axes/size are there a second time"
    assert np.isclose(inst.transform.size, 1.5) and read.null_kind(inst) == "instance"
    for what, write in (("Lage", lambda: setattr(inst, "transform", model.ONE)),
                           ("Ort", lambda: inst.transform.t.__setitem__(0, 9.0)),
                           ("Einstellungen", lambda: read.null_parameter(inst).__setitem__("scale", 2.0))):
        try:
            write()
        except (AttributeError, TypeError, ValueError):
            pass
        else:
            raise AssertionError(f"{what} could be set on the null")
    # stretched transform: instances.frame is exactly the transform
    a = np.diag([2.0, 1.0, 0.5])
    core.write(ids["inst"], transform=Transform(a, [1.0, 2.0, 3.0]))
    assert np.allclose(instances.frame(core.objects[ids["inst"]]), core.objects[ids["inst"]].transform.matrix())
    assert np.allclose(instances.source_frame(core.objects[ids["gruppe"]]), core.objects[ids["gruppe"]].transform.matrix())


def test_normals_in_copies_stretched_objects(h=None):
    """Review G2, K5: normals of paint in copies (symmetry, array, instance) of a stretched object go
    with the inverse transpose and keep their length – they stand perpendicular on the stretched surface. With
    rotation and mirroring nothing changes."""
    from sketch_machine import generators
    n = np.array([[1.0, 1.0, 0.0]]) / np.sqrt(2)  # normal of a surface in which the direction t lies
    t = np.array([1.0, -1.0, 0.0])
    m = np.eye(4)
    m[:3, :3] = np.diag([2.0, 1.0, 1.0])
    (_p, (n2,)), = generators.apply_polyline(np.zeros((2, 3)), [("xf", m)], (np.vstack([n, n]),), normal_slots=(0,))
    t2 = m[:3, :3] @ t
    assert abs(float(n2[0] @ t2)) < 1e-12, "the normal is not perpendicular to the stretched surface"
    assert np.isclose(np.linalg.norm(n2[0]), 1.0), "the normal lost its length"
    w = np.radians(40.0)
    mirror = np.eye(4)
    mirror[:3, :3] = np.array([[np.cos(w), -np.sin(w), 0], [np.sin(w), np.cos(w), 0], [0, 0, 1.0]]) @ np.diag([-1.0, 1, 1])
    (_p, (n3,)), = generators.apply_polyline(np.zeros((2, 3)), [("xf", mirror)], (np.vstack([n, n]),), normal_slots=(0,))
    assert np.allclose(n3[0], mirror[:3, :3] @ n[0]), "rotation/mirroring turns the normal differently than before"
