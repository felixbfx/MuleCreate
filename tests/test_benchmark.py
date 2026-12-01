"""Yardstick (rebuild plan step 1): what an action touches must not grow with the size of the scene.

The same action on ONE object is run in a small scene and in a scene six times as large; what is compared are the
work counters (sketch_machine/counters.py), not the time – the result is the same on every machine.

KNOWN lists, per action, the counters that still grow with the scene today. That is the work list of the rebuild:
  - If a counter that is NOT in KNOWN grows, the test fails (a walk over the scene has been added).
  - If a counter from KNOWN no longer grows, the test fails as well: remove the entry – the walk is gone.
The scene is built on the core (tests/core_build.py); every action writes through Scene.write like the tools.
"""
import os

import numpy as np
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from sketch_machine import counters
from sketch_machine.core import move
from tests import core_build as ka
from tests.harness import H

SMALL, LARGE = 6, 36
# counters that grow today, per action – empty since the strokes have a region per object on the graphics card and the
# stroke list looks only at the objects the core names as changed (package 9).
KNOWN = {
    "kamera": set(),
    "punkt_ziehen": set(),
    "linie_neu": set(),
    "undo_sichern": set(),
    "objekt_ziehen": set(),
}


def _object(h: H, k):
    """One line object: a square with a fill surface, a free line next to it. The objects stand in a row.
    -> (object id, [line id] of the square)"""
    oid = ka.object(h)
    x0 = 3.0 * k
    pts = [np.array(p, float) for p in ([x0, 0, 0], [x0 + 2, 0, 0], [x0 + 2, 0, 2], [x0, 0, 2])]
    lines = [ka.line(h, oid, np.linspace(pts[i], pts[(i + 1) % 4], 8)) for i in range(4)]
    ka.fill_surface(h, oid, lines, seed=1.0)
    ka.line(h, oid, np.linspace([x0, 0.5, 0], [x0 + 2, 0.5, 2], 8))
    return oid, lines


def _scene(h: H, n):
    h.new_scene()
    objs = [_object(h, k) for k in range(n)]
    ka.done(h)
    h.camera([1.0, 0.0, 1.0], 9, [0.3, 0.8, 0.5])  # view of object 0; the others stand next to it in the scene
    return objs


def _image(h: H):
    QOpenGLWidget.grabFramebuffer(h.v)  # one frame as in the app (h.grab forces a rebuild of all lists)


def _camera(h, objs, i):
    h.v.cam.orbit(3, 1, None)
    h.v.update_view()
    _image(h)


def _point_drag(h, objs, i):
    oid, lines = objs[0]
    core = h.sc.core
    core.write(oid, geo=move.points_dragged(core.objects[oid].geo, [(lines[0], 0)],
                                                  push=np.array([0.0, 0.0, -0.01])))
    h.v._changed()
    _image(h)


def _line_new(h, objs, i):
    oid, lines = objs[0]
    ka.line(h, oid, np.linspace([0.2, 0.8 + 0.05 * i, 0.2], [1.8, 0.8 + 0.05 * i, 1.8], 8))
    h.v._changed()
    _image(h)


def _undo_save(h, objs, i):
    oid, lines = objs[0]
    core = h.sc.core
    core.write(oid, geo=move.lines_dragged(core.objects[oid].geo, [lines[1]], push=np.array([0.0, 0.001, 0.0])))
    core.step()


def _object_drag(h, objs, i):
    v = h.v
    v.transform_target.translate(np.array([0.0, 0.0, 0.01]))
    v.update_transform(v.transform_target.ids)  # like a mouse move of the gizmo drag (Viewport.mouseMoveEvent)
    _image(h)


def _drag_before(h, objs):
    v = h.v
    h.edit_mode("edge")
    v.selection = [objs[0][0]]
    v._changed()
    _image(h)
    assert v.transform_target is not None and v.transform_target.only_transform


def _drag_after(h, objs):
    h.v.transform_target.end_rigid()
    h.v._changed()


ACTIONS = {
    "kamera": (_camera, None, None),
    "punkt_ziehen": (_point_drag, None, None),
    "linie_neu": (_line_new, None, None),
    "undo_sichern": (_undo_save, None, None),
    "objekt_ziehen": (_object_drag, _drag_before, _drag_after),
}


def _count(h: H, name, n):
    fn, before, after = ACTIONS[name]
    objs = _scene(h, n)
    if before:
        before(h, objs)
    for i in range(2):  # warm up: what only happens the first time does not count
        fn(h, objs, i)
    with counters.measure() as got:
        fn(h, objs, 2)
    if after:
        after(h, objs)
    return dict(got)


def _check(h: H, name):
    small, large = _count(h, name, SMALL), _count(h, name, LARGE)
    grows = {k for k in set(small) | set(large) if large.get(k, 0) > 1.5 * small.get(k, 0) + 4}
    text = ", ".join(f"{k} {small.get(k, 0)}→{large.get(k, 0)}" for k in sorted(set(small) | set(large)))
    if os.environ.get("MESSLATTE_ZEIGEN"):
        print(f"\n{name}: {text}\n   grows: {sorted(grows)}", flush=True)
    known = KNOWN[name]
    new = grows - known
    assert not new, f"'{name}' now touches more when the scene is larger: {sorted(new)} ({text})"
    gone = known - grows
    assert not gone, f"'{name}': {sorted(gone)} no longer grows with the scene – remove from KNOWN ({text})"
    return f"still growing: {', '.join(sorted(grows)) or 'nothing'} ({text})"


def test_camera_orbit_does_not_grow_with_the_scene(h: H):
    return _check(h, "kamera")


def test_point_drag_does_not_grow_with_the_scene(h: H):
    return _check(h, "punkt_ziehen")


def test_new_line_does_not_grow_with_the_scene(h: H):
    return _check(h, "linie_neu")


def test_undo_checkpoint_does_not_grow_with_the_scene(h: H):
    return _check(h, "undo_sichern")


def test_object_drag_does_not_grow_with_the_scene(h: H):
    return _check(h, "objekt_ziehen")
