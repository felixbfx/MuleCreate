"""Step 5 – instances and origin: an instance shows an object or a group once more, with its own transform;
whoever changes the source changes every instance, it becomes independent only on command (Alt+C). On the core (wave 3c,
core/objects.py): the instance is a null of kind "instance" with params.source; what is shown is the source with
    transform of the instance × (transform of the source)⁻¹
(instances.source_transform: for a line object the rotation of its transform at the location of its origin). Reading is done at the core."""
import os
import tempfile

import numpy as np
from PySide6.QtCore import QPointF

from tests import core_build as ka
from tests.harness import H, line
from sketch_machine import instances
from sketch_machine.core import file, gizmo_target, model, objects
from sketch_machine.core.gizmo_target import CoreTarget


def _rot(axis, angle):
    axis = np.asarray(axis, float) / np.linalg.norm(axis)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * k @ k


def _k(h):
    return h.sc.core


def _object(h, at=(0.0, 0.0, 0.0)):
    oid = ka.object(h, parent=None)
    o = np.asarray(at, float)
    ka.line(h, oid, line(o + [0, 0, 0], o + [1, 0, 0], 6))
    ka.line(h, oid, line(o + [1, 0, 0], o + [1, 1, 0.5], 6))
    ka.done(h)
    return oid


def _square_in_null(h):
    """Square with curve surface in a null -> (object, surface, null)."""
    oid = ka.object(h, parent=None)
    pts = [[0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2], [0, 0, 0]]
    lids = [ka.line(h, oid, line(p, q, 8)) for p, q in zip(pts[:-1], pts[1:])]
    fid = ka.curve_surface(h, oid, lids)
    ka.done(h)
    h.v.selection = [oid]
    nid = h.v.create_null("null")
    h.v.selection = [nid]
    return oid, fid, nid


def _source(core, nid):
    return instances.source_of(core, core.objects[nid])


def _matrix(h, inst):
    """4×4 with which the source is shown for this instance."""
    core = _k(h)
    return instances.matrix(core, core.objects[inst])


def _apply(m, pts):
    return np.asarray(pts) @ m[:3, :3].T + m[:3, 3]


def _drag(h, ids, fn):
    """Move whole objects with the gizmo target (one gesture = one undo step)."""
    z = CoreTarget(h.sc, ids)
    fn(z)
    z.end_rigid()
    h.v._changed()


def _instances(h):
    return [o.id for o in _k(h).objects.values() if o.kind == "null" and o.settings.get("kind") == "instance"]


def _origin(h, oid):
    o = _k(h).objects[oid]
    u = o.settings.get("origin")
    return None if u is None else o.transform.world(np.asarray(u, float)[None])[0]


def test_instance_has_own_transform_and_follows_the_source(h: H):
    st = _object(h, at=(2.0, 0.0, 1.0))
    h.v.selection = [st]
    made = h.v.create_instance()
    assert made and len(made) == 1 and made == _instances(h)
    inst = made[0]
    assert _origin(h, st) is not None, "the source did not get a fixed origin"
    assert np.allclose(_matrix(h, inst), np.eye(4)), "fresh instance does not lie on its source"
    _drag(h, [inst], lambda z: (z.translate(np.array([0.0, 3.0, 0.0])), z.rotate(_rot([0, 0, 1], 0.5), z.pivot())))
    shown = _apply(_matrix(h, inst), ka.world(h, st)[0])
    # move the source: the instance stays put
    _drag(h, [st], lambda z: (z.translate(np.array([5.0, -1.0, 2.0])), z.rotate(_rot([1, 0, 0], 0.9), np.array([1.0, 1.0, 1.0]))))
    assert np.allclose(_apply(_matrix(h, inst), ka.world(h, st)[0]), shown, atol=1e-9), "instance moved along with the source"
    # change the source: the instance changes with it
    core = _k(h)
    o = core.objects[st]
    ln = o.geo.lines[0]
    core.write(st, geo=model.offset(o.geo, [ln.idx[2]], [o.geo.P[ln.idx[2]] + [0.0, 0.0, 0.25]]))
    ka.done(h)
    shown2 = _apply(_matrix(h, inst), ka.world(h, st)[0])
    assert not np.allclose(shown2, shown) and np.allclose(shown2[0], shown[0], atol=1e-9)
    h.grab()
    screen, ok = h.v.project(shown2[2:4].mean(axis=0)[None])
    if ok[0]:  # click on the shown instance selects it
        hit = h.v._instance_line_under(QPointF(float(screen[0][0]), float(screen[0][1])))
        assert hit == inst


def test_instance_a_group_with_surface(h: H):
    st, fid, null = _square_in_null(h)
    inst = h.v.create_instance()[0]
    assert _source(_k(h), inst).id == null
    _drag(h, [inst], lambda z: z.translate(np.array([0.0, 0.0, 4.0])))
    m = _matrix(h, inst)
    assert np.allclose(m[:3, 3], [0, 0, 4.0]) and np.allclose(m[:3, :3], np.eye(3))
    before = [w.copy() for w in ka.world(h, st)]
    _drag(h, [inst], lambda z: z.scale(np.array([2.0, 2.0, 2.0]), np.eye(3), z.pivot()))
    assert abs(float(np.cbrt(np.linalg.det(_matrix(h, inst)[:3, :3]))) - 2.0) < 1e-9, "size is in the instance's transform"
    assert all(np.array_equal(a, b) for a, b in zip(ka.world(h, st), before)), "scaling the instance changed the source"
    h.grab()


def test_standalone_make(h: H):
    st = _object(h)
    n_lines = len(_k(h).objects[st].geo.lines)
    h.v.selection = [st]
    inst = h.v.create_instance()[0]
    _drag(h, [inst], lambda z: (z.translate(np.array([3.0, 0.0, 0.0])),
                                z.scale(np.array([2.0, 2.0, 2.0]), np.eye(3), z.pivot())))
    m = _matrix(h, inst)
    want = [_apply(m, w) for w in ka.world(h, st)]
    source = [w.copy() for w in ka.world(h, st)]
    h.v.selection = [inst]
    assert h.v.make_instances_real()
    assert inst not in _k(h).objects and not _instances(h)
    new = [o.id for o in _k(h).objects.values() if o.kind == "lines" and o.id != st and o.geo.lines]
    assert len(new) == 1 and len(_k(h).objects[new[0]].geo.lines) == n_lines
    for w, v in zip(ka.world(h, new[0]), want):
        assert np.allclose(w, v, atol=1e-9), "real copy does not lie where the instance was seen"
    assert all(np.array_equal(a, b) for a, b in zip(ka.world(h, st), source)), "source was changed"
    h.v.undo()
    assert len(_instances(h)) == 1, "undo does not bring the instance back"


def test_instance_survives_save_and_load(h: H):
    st = _object(h)
    _k(h).write(st, name="Stuhl")
    ka.done(h)
    _drag(h, [st], lambda z: z.translate(np.array([1.0, 2.0, 3.0])))
    h.v.selection = [st]
    inst = h.v.create_instance()[0]
    _drag(h, [inst], lambda z: z.translate(np.array([0.0, 0.0, 2.0])))
    m = _matrix(h, inst)
    u = _origin(h, st)
    path = os.path.join(tempfile.mkdtemp(prefix="mule_inst_"), "szene.mule")
    file.save(h.sc, path)
    h.v.set_scene(file.open_scene(path)[0])
    core = _k(h)
    assert _source(core, inst).name == "Stuhl", "source of the instance lost after loading"
    assert np.allclose(_origin(h, st), u, atol=1e-12)
    assert np.allclose(_matrix(h, inst), m, atol=1e-9)


def test_deleted_source_and_circle(h: H):
    st, fid, null = _square_in_null(h)
    inst = h.v.create_instance()[0]
    h.v.set_parent([inst], null)  # put the instance into its own source: shows nothing (no circle)
    assert _source(_k(h), inst) is None
    h.v.set_parent([inst], None)
    assert _source(_k(h), inst).id == null
    h.v.delete_objects([null])
    assert inst in _k(h).objects and _source(_k(h), inst) is None, "instance stays and shows nothing"
    h.grab()


def test_origin_belongs_the_object(h: H):
    """Axes mode (Alt+A) on a line object: the gizmo sets its origin (and rotates its axes), the
    geometry stays put; a drag is one undo step. Afterwards the object rotates around its origin, and the
    origin moves with it."""
    st = _object(h)
    h.v.set_select_mode(True)
    h.v.selection = [st]
    h.v.set_axis_mode(True)
    try:
        before = ka.world(h, st)
        steps = len(_k(h)._undo)
        target = h.v.transform_target
        start = target.pivot().copy()
        target.translate(np.array([0.0, -1.0, 0.0]))
        target.translate(np.array([2.0, 0.0, 0.0]))
        target.rotate(_rot([0, 1, 0], 0.5), target.pivot())
        target.end_rigid()
        assert len(_k(h)._undo) == steps + 1, "one drag: one undo step"
        assert np.allclose(_origin(h, st), start + [2.0, -1.0, 0.0]), "the origin is where the axis was dragged"
        assert all(np.array_equal(a, b) for a, b in zip(ka.world(h, st), before)), "the geometry stays put"
        assert np.allclose(gizmo_target.axes(_k(h).objects[st]), _rot([0, 1, 0], 0.5)), "the axes rotate along"
    finally:
        h.v.set_axis_mode(False)
    u = _origin(h, st)
    h.v.ws.target_cache = (None, None)
    target = h.v.transform_target
    assert np.allclose(target.pivot(), u), "the gizmo is at the origin"
    rot = _rot([0, 0, 1], 0.8)
    target.rotate(rot, target.pivot())
    target.end_rigid()
    assert np.allclose(_origin(h, st), u), "rotated around the origin: it stays"
    assert np.allclose(ka.world(h, st)[0], (before[0] - u) @ rot.T + u)
    h.v.undo()
    h.v.undo()
    assert _origin(h, st) is None, "Ctrl+Z: without origin again"


def test_instance_with_source_scale(h: H):
    """Review 24.11., finding 2: source and instance scaled together – the instance becomes as large as the source,
    not twice."""
    st = _object(h)
    h.v.selection = [st]
    inst = h.v.create_instance()[0]
    _drag(h, [inst], lambda z: z.translate(np.array([4.0, 0.0, 0.0])))
    size = lambda pts: float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)))
    shown0 = size(_apply(_matrix(h, inst), ka.world(h, st)[0]))
    at = _k(h).objects[inst].transform.t.copy()
    _drag(h, [st, inst], lambda z: z.scale(np.array([2.0, 2.0, 2.0]), np.eye(3), np.zeros(3)))
    assert abs(size(ka.world(h, st)[0]) - 2 * shown0) < 1e-9
    assert abs(size(_apply(_matrix(h, inst), ka.world(h, st)[0])) - 2 * shown0) < 1e-9, "instance is scaled twice"
    assert np.allclose(_k(h).objects[inst].transform.t, 2 * at, atol=1e-9), "location of the instance does not scale around the pivot"


def test_standalone_with_surface_and_origin(h: H):
    """Review 24.11., finding 3: the real copy has the surfaces of the source and its origin with it."""
    st, fid, null = _square_in_null(h)
    h.v.selection = [st]
    inst = h.v.create_instance()[0]
    _drag(h, [inst], lambda z: (z.translate(np.array([5.0, 0.0, 0.0])),
                                z.scale(np.array([2.0, 2.0, 2.0]), np.eye(3), z.pivot())))
    m = _matrix(h, inst)
    want = [_apply(m, w) for w in ka.world(h, st)]
    want_origin = _apply(m, _origin(h, st)[None])[0]
    h.v.selection = [inst]
    assert h.v.make_instances_real()
    new = [o.id for o in _k(h).objects.values() if o.kind == "lines" and o.id != st and o.geo.lines]
    assert len(new) == 1
    for w, v in zip(ka.world(h, new[0]), want):
        assert np.allclose(w, v, atol=1e-9)
    o = _k(h).objects[new[0]]
    assert len(o.surfaces) == 1 and o.grid(o.surfaces[0]) is not None, "the surface of the source is missing in the real copy"
    assert o.parent == null, "the copy lies where the instance lay"
    assert np.allclose(_origin(h, new[0]), want_origin, atol=1e-9), "origin of the copy stayed with the source"
    h.grab()


def test_origin_offset_lets_instances_stand(h: H):
    st = _object(h)
    h.v.set_select_mode(True)
    h.v.selection = [st]
    h.v.place_axis("bottom")


def test_duplicate_in_outliner_yields_a_instance(h: H):
    """Felix's specification (PLAN.md): copies of whole objects and groups are first of all instances; lines in edit mode stay
    real copies. Double click on the instance jumps into its source."""
    st, fid, null = _square_in_null(h)
    lines = lambda: sum(len(o.geo.lines) for o in _k(h).objects.values() if o.kind == "lines")
    n_lines = lines()
    h.v.selection = [null]
    assert h.v.duplicate("objects")
    insts = _instances(h)
    assert len(insts) == 1 and _source(_k(h), insts[0]).id == null, "duplicating did not create an instance"
    assert lines() == n_lines, "it was copied"
    assert h.v.selection == insts
    h.v.selection = [null]
    assert h.v.duplicate("objects", real=True)
    assert lines() == 2 * n_lines, "real copy missing"
    assert len(_instances(h)) == 1
    h.edit_mode("edge")
    h.v.selection = []
    h.v.edge_selection = [("line", st, _k(h).objects[st].geo.lines[0].id)]
    assert h.v.duplicate("elements")
    assert lines() == 2 * n_lines + 1 and len(_instances(h)) == 1
    inst = insts[0]
    _drag(h, [inst], lambda z: z.translate(np.array([0.0, 0.0, 5.0])))
    h.v.selection, h.v.edge_selection = [], []
    h.v.ws.target_cache = (None, None)
    h.frame([[0, 0, 0], [2, 0, 7]], back=(0.3, 1, 0.2), margin=1.5)
    h.grab()
    w0 = ka.world(h, st)[0]
    spot = _apply(_matrix(h, inst), w0[len(w0) // 2][None])[0]
    assert h.v.jump_to_object(QPointF(h.scrf(spot)), "replace"), "double click on the instance does not jump"
    assert h.v.selection == [null], "what is edited is not the source"


def test_instance_scale_with_child_the_source(h: H):
    """Second review 24.11.: child of the source group + instance moved in the same drag (the group itself not selected)
    – not twice: what the instance shows moves exactly like the child (scale, shift, rotate, around a
    pivot off to the side, also on a rotated instance); a drag is one undo step."""
    st, fid, null = _square_in_null(h)
    inst = h.v.create_instance()[0]
    _drag(h, [inst], lambda z: (z.rotate(_rot([0, 1, 0], 0.7), np.zeros(3)), z.translate(np.array([6.0, 0.0, 0.0]))))
    pivot = np.array([1.0, 0.3, 4.0])
    for name, fn, m in (
            ("skalieren", lambda z: z.scale(np.array([2.0, 2.0, 2.0]), np.eye(3), pivot), (2.0 * np.eye(3), pivot - 2.0 * pivot)),
            ("schieben", lambda z: z.translate(np.array([0.5, 1.0, -2.0])), (np.eye(3), np.array([0.5, 1.0, -2.0]))),
            ("drehen", lambda z: z.rotate(_rot([1, 1, 0], 0.4), pivot), (_rot([1, 1, 0], 0.4), pivot - _rot([1, 1, 0], 0.4) @ pivot))):
        kind0, shown0 = ka.world(h, st)[0], _apply(_matrix(h, inst), ka.world(h, st)[0])
        steps = len(_k(h)._undo)
        _drag(h, [st, inst], fn)
        moved = lambda p: p @ m[0].T + m[1]
        assert np.allclose(ka.world(h, st)[0], moved(kind0), atol=1e-9), name
        assert np.allclose(_apply(_matrix(h, inst), ka.world(h, st)[0]), moved(shown0), atol=1e-9), f"{name}: doubled"
        assert len(_k(h)._undo) == steps + 1, name


def test_copy_a_group_with_instance_shows_the_copied_source(h: H):
    """Second review 24.11.: group with line object A and an instance of A really copied – the copied instance
    shows the copied A."""
    st, fid, null = _square_in_null(h)
    h.v.selection = [st]
    inst = h.v.create_instance()[0]
    h.v.set_parent([inst], null)
    _drag(h, [inst], lambda z: z.translate(np.array([0.0, 0.0, 4.0])))
    h.v.selection = [null]
    assert h.v.duplicate("objects", real=True)
    insts = _instances(h)
    assert len(insts) == 2
    twin = next(n for n in insts if n != inst)
    src = _source(_k(h), twin)
    assert src is not None and src.id != st and src.kind == "lines", "copied instance still shows the original"


def test_duplicate_repeat_with_instances(h: H):
    st = _object(h)
    h.v.set_select_mode(True)
    h.v.selection = [st]
    assert h.v.duplicate("objects")
    first = _instances(h)[0]
    target = h.v.transform_target
    target.translate(np.array([3.0, 0.0, 0.0]))
    target.end_rigid()
    h.v._changed()
    h.v.duplicate_repeat("objects")
    insts = _instances(h)
    assert len(insts) == 2, "repeating duplicate did not create another instance"
    second = next(n for n in insts if n != first)
    d = _k(h).objects[second].transform.t - _k(h).objects[first].transform.t
    assert np.allclose(d, [3.0, 0.0, 0.0], atol=1e-9), "second instance not shifted by the same step"


def test_axis_set_middle_bottom_selection(h: H):
    st = _object(h, at=(1.0, 2.0, 3.0))
    h.v.set_select_mode(True)
    h.v.selection = [st]
    h.v.place_axis("bottom")
