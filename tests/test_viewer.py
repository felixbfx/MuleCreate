"""Mule on the data core (PLAN_2.md): the scene is the session (core/session.py) – its content lives in the core
(scene.core), read through core/read.py, written through core.write.

What is checked:
  a) every scene under tests/scenes shows the same image as the old program
     (references tests/_baseline/betrachter_*.png – created once with the old path, state etappe-2-schritt-a)
  b) moving objects and groups (gizmo target): lines AND surfaces end up at the new location, the core's geometry and
     surface records are the same objects as before – only the transform is new
  c) undo restores image and core, redo reapplies
  d) saving in the core format and opening: same image, same ids
  e) closed tools change nothing in the core and do not crash
  … and the gestures that write through the core (move parts, draw, delete, cleanup, paint, erase)
"""
import glob
import os

import numpy as np
from PySide6.QtGui import QImage

from tests.harness import H, OUT, QPoint, QPointF, Qt, ROOT, SCENES, expected_failure
from sketch_machine import scenefile
from sketch_machine.core import file, hierarchy, read, model
from sketch_machine.core.session import Session

BASELINE = os.path.join(ROOT, "tests", "_baseline")
TOLERANCE = 40  # deviating sampled pixels that still count as equal (like tests/test_render.py)
# Painting on surfaces: in the core a paint stroke only carries its location on the surface, its points follow it. The old
# program kept the points as they were painted until the surface deformed the next time – the strokes shift
# on conversion by the binding accuracy onto the surface (STAND.md, "paint layer"). Only topology.mule carries paint.
PAINTING = {"topology": 120}


def _open_scene(h: H, name, program=False):
    """Open a scene from tests/scenes (core/file.open_scene – version 6 files through the converter), camera from the file
    as when the reference images were created. program: via MainWindow.load_path (also restores the split of the
    views)."""
    path = os.path.join(SCENES, f"{name}.mule")
    h.w.viewport.scene.dirty = False
    if h.v.select_mode:
        h.v.set_select_mode(False)
    h.v.gizmo.tool = None
    if program:
        h.w.load_path(path)
    else:
        scene, data = file.open_scene(path)
        h.v.set_scene(scene)
        views = (data.get("views") or {}).get("children") or []
        if views and views[0].get("camera"):
            cam = views[0]["camera"]
            h.v.cam.set_state(np.array(cam["target"]), cam["dist"], np.array(cam["rot"]))
    h.v._changed()
    h.pump(0.05)
    return h.sc


def _without_new_buttons(h, ref, img):
    """img with the buttons that came after the old program (atmosphere, v0.99.343) taken from ref: the comparison is about
    the scene, not the controls."""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QPainter
    from sketch_machine.vp.common import LIGHT_BUTTON
    c = h.v._light_buttons()["fog"]
    r = int(LIGHT_BUTTON + 3)
    box = QRect(int(c.x()) - r, int(c.y()) - r, 2 * r, 2 * r)
    out = img.copy()
    p = QPainter(out)
    p.drawImage(box, ref, box)
    p.end()
    return out


def test_a_image_how_so_far(h: H):
    """Every test scene: the same image as with the old program."""
    notes, bad = [], []
    for path in sorted(glob.glob(os.path.join(SCENES, "*.mule"))):
        name = os.path.splitext(os.path.basename(path))[0]
        sc = _open_scene(h, name)
        assert isinstance(sc, Session) and isinstance(sc.core, model.Scene)
        assert not read.without_shape(sc.core) and not sc.report.get("missing"), f"{name}: {read.without_shape(sc.core)} {sc.report}"
        img = h.save_image(f"betrachter_{name}.png")
        ref = QImage(os.path.join(BASELINE, f"betrachter_{name}.png"))
        n = h.diff(ref, _without_new_buttons(h, ref, img))
        notes.append(f"{name} {n}")
        if n < 0 or n > PAINTING.get(name, TOLERANCE):
            bad.append(f"{name} ({n})")
    assert not bad, "Bild weicht vom alten Programm ab: " + ", ".join(bad) + " – Bilder in tests/_out"
    return ", ".join(notes)


# --- Guides: read state, drive the gizmo target -------------------------------------------------------------

def _points(sc):
    """{id: world points} of all lines and paint strokes."""
    return {t.id: np.array(read.points(o, t), float) for o in read.line_objects(sc.core) for t in read.parts(o)}


def _surfaces(core):
    """[(line object, surface)] of all surfaces that have a shape."""
    return [(o, fl) for o in read.line_objects(core) for fl in o.surfaces if read.has_shape(o, fl)]


def _nets(sc):
    """{id: net points in the world} of all surfaces, as the display draws them."""
    return {fl.id: np.array(read.net_world(o, fl)[0], float) for o, fl in _surfaces(sc.core)}


def _own(o):
    """Ids of the lines, paint strokes and surfaces of the line object o."""
    return {t.id for t in read.parts(o)} | {fl.id for fl in o.surfaces}


def _frame(o):
    """(smallest, largest corner) of the object's lines and paint strokes in the world."""
    pts = np.vstack([read.points(o, t) for t in read.parts(o)])
    return pts.min(axis=0), pts.max(axis=0)


def _largest_surface(core):
    """(line object, surface, net points in the world) of the surface with the largest net."""
    o, fl = max(_surfaces(core), key=lambda of: len(read.net_world(*of)[0]))
    return o, fl, np.asarray(read.net_world(o, fl)[0], float)


def _core_parts(core):
    return {o.id: (o.transform, o.geo, o.surfaces, o.paint) for o in core.objects.values()}


def _drag(h: H, ids, gesture):
    """Ein Handgriff am Gizmo-Ziel (Ziel holen, bewegen, loslassen)."""
    v = h.v
    h.edit_mode("edge")
    v.selection = list(ids)
    v._changed()
    h.grab()
    target = v.transform_target
    assert target is not None, "no gizmo target for the selection"
    target.in_drag = True
    gesture(target)
    h.grab()
    target.in_drag = False
    target.end_rigid()
    v._changed()
    h.grab()
    return target


def _with_surfaces(sc):
    """The line object (core object, current snapshot) with the most surfaces."""
    return max(read.line_objects(sc.core), key=lambda o: sum(read.has_shape(o, fl) for fl in o.surfaces))


def test_b_object_move(h: H):
    """Moving and rotating an object: lines and surfaces end up at the new location, in the core ONLY the transform is new –
    geometry block and surface records are the same objects."""
    sc = _open_scene(h, "watering_can")
    core = sc.core
    st = _with_surfaces(sc)
    o = core.objects[st.id]
    own = _own(st)
    assert o.surfaces and len(own) > len(o.surfaces)
    p0, n0, parts_0 = _points(sc), _nets(sc), _core_parts(core)
    geo0, fl0, transform_0, rev0 = o.geo, o.surfaces, o.transform, core.rev
    d = np.array([0.7, 0.25, -0.4])
    _drag(h, [st.id], lambda z: [z.translate(d / 4) for _ in range(4)])
    o = core.objects[st.id]
    assert o.geo is geo0 and o.surfaces is fl0 and all(a is b for a, b in zip(o.surfaces, fl0)), \
        "moving replaced geometry or surfaces of the core"
    assert o.transform is not transform_0 and np.allclose(o.transform.t - transform_0.t, d) and np.allclose(o.transform.a, transform_0.a)
    assert all(core.objects[i].transform is t[0] for i, t in parts_0.items() if i != st.id), "another object was moved"
    assert len(core._undo) == 1 and core.rev > rev0, "one gesture = one undo step"
    p1, n1 = _points(sc), _nets(sc)
    for i in p0:
        assert np.allclose(p1[i], p0[i] + (d if i in own else 0), atol=1e-9), f"line {i} is not at the new location"
    for i in n0:
        assert np.allclose(n1[i], n0[i] + (d if i in own else 0), atol=1e-9), f"surface {i} is not at the new location"
    # rotate around a point: transform and surfaces follow rigidly
    w = np.radians(35.0)
    rot = np.array([[np.cos(w), 0, np.sin(w)], [0, 1, 0], [-np.sin(w), 0, np.cos(w)]])
    piv = np.array([0.3, 0.1, 0.2])
    _drag(h, [st.id], lambda z: z.rotate(rot, piv))
    o = core.objects[st.id]
    assert o.geo is geo0 and o.surfaces is fl0, "rotating replaced geometry or surfaces of the core"
    p2, n2 = _points(sc), _nets(sc)
    for i in own & set(p1):
        assert np.allclose(p2[i], piv + (p1[i] - piv) @ rot.T, atol=1e-9), f"line {i} after rotating"
    for i in own & set(n1):
        assert np.allclose(n2[i], piv + (n1[i] - piv) @ rot.T, atol=1e-9), f"surface {i} after rotating"
    assert len(core._undo) == 2
    return f"{len(o.surfaces)} surfaces, {len(o.geo.lines)} lines: only the transform is new"


def test_b_group_move(h: H):
    """A null with two objects below it: the null's gizmo target sets its transform and that of the objects below."""
    sc = _open_scene(h, "watering_can")
    core = sc.core
    a, b, *rest = [o.id for o in read.line_objects(core)]
    nid = core.new_id()
    core.write(nid, kind="null", name="Gruppe", transform=model.Transform(np.eye(3), [0.0, 1.0, 0.0]), settings={"kind": "null", "params": {}})
    core.write(a, parent=nid)
    core.write(b, parent=nid)
    core.step()
    h.v._changed()
    below = set(read.descendants(core, nid))
    assert below >= {a, b}, "the group is not in the hierarchy"
    assert all(fl.id in below for i in (a, b) for fl in core.objects[i].surfaces if read.has_shape(core.objects[i], fl)), \
        "surfaces are not attached to their object in the group"
    p0, n0, parts_0 = _points(sc), _nets(sc), _core_parts(core)
    in_group = _own(core.objects[a]) | _own(core.objects[b])
    d = np.array([-1.5, 0.0, 2.0])
    _drag(h, [nid], lambda z: z.translate(d))
    for i in (a, b):
        o = core.objects[i]
        assert o.geo is parts_0[i][1] and o.surfaces is parts_0[i][2] and np.allclose(o.transform.t - parts_0[i][0].t, d)
    assert np.allclose(core.objects[nid].transform.t, [-1.5, 1.0, 2.0]), "the null's transform goes along"
    assert all(core.objects[i].transform is parts_0[i][0] for i in rest), "objects outside the group stay put"
    p1, n1 = _points(sc), _nets(sc)
    for i in p0:
        assert np.allclose(p1[i], p0[i] + (d if i in in_group else 0), atol=1e-9)
    for i in n0:
        assert np.allclose(n1[i], n0[i] + (d if i in in_group else 0), atol=1e-9)
    assert len(core._undo) == 2, "create group and drag group: two steps"
    h.v.undo()
    assert all(core.objects[i].transform is parts_0[i][0] for i in (a, b)) and np.allclose(_points(h.sc)[next(iter(in_group & set(p0)))],
                                                                                   p0[next(iter(in_group & set(p0)))])
    return "null with two objects: transform of the null and of the objects below"


def test_b_scale(h: H):
    """Scaling a whole object acts on the TRANSFORM (Felix 28.11., as in Blender) – uniform as well as non-uniform:
    in the core only the transform is new, geometry, surfaces and paint layer are the same records; nothing is computed.
    What you see is the stretched image of the old one: every line and every net exactly transform × before, the stroke
    width in the world grows with the mean size. Undo and redo only set the ref to the transform."""
    sc = _open_scene(h, "teacup")
    core = sc.core
    st = _with_surfaces(sc)
    o = core.objects[st.id]
    geo0, fl0, paint_0, transform_0 = o.geo, o.surfaces, o.paint, o.transform
    own = _own(st)
    p0, n0 = _points(sc), _nets(sc)
    b0 = {t.id: np.array(read.widths(st, t), float) for t in read.parts(st)}
    lo, hi = _frame(st)
    piv = (lo + hi) / 2
    computed = dict(model.COUNTER)
    # uniform, in two mouse movements
    _drag(h, [st.id], lambda z: [z.scale(np.full(3, 2.0 ** 0.5), np.eye(3), piv) for _ in range(2)])
    o = core.objects[st.id]
    assert o.geo is geo0 and o.surfaces is fl0 and o.paint is paint_0, "scaling replaced geometry, surfaces or paint layer"
    assert o.transform is not transform_0 and np.allclose(o.transform.a, 2.0 * transform_0.a) and np.isclose(o.transform.size, 2.0 * transform_0.size)
    sc = h.sc
    p1, n1 = _points(sc), _nets(sc)
    for i in p0:
        assert np.allclose(p1[i], piv + (p0[i] - piv) * 2.0 if i in own else p0[i], atol=1e-9), f"line {i}"
    for i in n0:
        assert np.allclose(n1[i], piv + (n0[i] - piv) * 2.0 if i in own else n0[i], atol=1e-9), f"surface {i}"
    for t in read.parts(o):
        assert np.allclose(read.widths(o, t), 2.0 * b0[t.id]), "the stroke width in the world grows along"
    assert len(core._undo) == 1
    # non-uniform, skewed to the axes: the surface is the stretched image of the old one (not recomputed from stretched
    # lines)
    w = np.radians(25.0)
    axes = np.array([[np.cos(w), -np.sin(w), 0], [np.sin(w), np.cos(w), 0], [0, 0, 1]])
    f = np.array([1.7, 0.6, 1.0])
    m = axes @ np.diag(f) @ axes.T
    transform_1 = o.transform
    _drag(h, [st.id], lambda z: z.scale(f, axes, piv))
    o = core.objects[st.id]
    assert o.geo is geo0 and o.surfaces is fl0 and all(x is y for x, y in zip(o.surfaces, fl0))
    assert np.allclose(o.transform.a, m @ transform_1.a) and np.allclose(o.transform.t, m @ (transform_1.t - piv) + piv)
    sc = h.sc
    p2, n2 = _points(sc), _nets(sc)
    for i in own & set(p1):
        assert np.allclose(p2[i], piv + (p1[i] - piv) @ m.T, atol=1e-9), f"line {i} after stretching"
    for i in own & set(n1):
        assert np.allclose(n2[i], piv + (n1[i] - piv) @ m.T, atol=1e-9), f"surface {i} is not the stretched image of the old one"
    k = float(np.cbrt(np.prod(f)))
    for t in read.parts(o):
        assert np.allclose(read.widths(o, t), 2.0 * k * b0[t.id])
    new = {n: c - computed.get(n, 0) for n, c in model.COUNTER.items() if c != computed.get(n, 0)}
    assert not new.get("gitter") and not new.get("nachfuehren"), f"a surface was computed while scaling: {new}"
    assert len(core._undo) == 2
    h.v.undo()
    assert core.objects[st.id].transform is transform_1 and core.objects[st.id].geo is geo0, "undo resets the ref to the transform"
    assert np.allclose(_nets(h.sc)[next(iter(own & set(n1)))], n1[next(iter(own & set(n1)))])
    h.v.undo()
    assert core.objects[st.id].transform is transform_0
    h.v.redo()
    h.v.redo()
    assert core.objects[st.id].transform is o.transform, "redo reapplies the stretched transform"
    assert np.allclose(_points(h.sc)[next(iter(own & set(p2)))], p2[next(iter(own & set(p2)))])
    return "uniformly and skewed stretched: only the transform, lines and nets = transform × before, undo/redo through refs"


def test_b_gizmo_with_the_mouse(h: H):
    """The same path with a real mouse: object selected, dragged at the gizmo's axis arrow, released; Ctrl+Z, Ctrl+Y."""
    sc = _open_scene(h, "teacup")
    core, v = sc.core, h.v
    st = _with_surfaces(sc)
    h.edit_mode("edge")
    h.key(Qt.Key_T)
    v.selection = [st.id]
    v._changed()
    h.grab()
    target = v.gizmo_target
    assert target is not None and v.gizmo.tool == "translate"
    piv, axes = target.pivot(), v.gizmo.axes(target)
    handle = None
    for share in (0.75, 0.6, 0.9, 0.5):
        pos = h.scrf(piv + axes[:, 0] * v.gizmo._length(piv) * share)
        if v.gizmo.hit(pos, target):
            handle = pos
            break
    assert handle is not None, "gizmo axis arrow not hit"
    geo0, fl0, transform_0, rev0 = core.objects[st.id].geo, core.objects[st.id].surfaces, core.objects[st.id].transform, core.rev
    n0 = _nets(sc)
    aside = QPointF(6, v.height() - 6)  # (the mouse over the gizmo highlights the handle: aside for the image)
    h.move(aside)
    image_0 = h.grab()
    further = h.scrf(piv + axes[:, 0] * v.gizmo._length(piv) * 2.5)
    h.stroke([handle, further])
    o = core.objects[st.id]
    assert core.rev > rev0 and o.transform is not transform_0, "the drag with the mouse moved nothing"
    assert o.geo is geo0 and o.surfaces is fl0 and len(core._undo) == 1
    push = o.transform.t - transform_0.t
    assert np.linalg.norm(push) > 1e-3 and abs(push @ axes[:, 0]) > 0.99 * np.linalg.norm(push), "not along the axis"
    n1 = _nets(h.sc)
    for q, fl in _surfaces(core):
        assert np.allclose(n1[fl.id], n0[fl.id] + (push if q.id == st.id else 0), atol=1e-9)
    h.move(aside)
    image_1 = h.grab()
    assert h.diff(image_0, image_1) > TOLERANCE, "the image does not show the movement"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert core.objects[st.id].transform is transform_0, "Ctrl+Z does not restore the transform"
    n = h.diff(image_0, h.grab())
    assert n <= TOLERANCE, f"Ctrl+Z: the image is not the one from before ({n})"
    h.key(Qt.Key_Y, Qt.ControlModifier)
    assert np.allclose(core.objects[st.id].transform.t, transform_0.t + push) and h.diff(image_1, h.grab()) <= TOLERANCE, "Strg+Y"
    return f"dragged at the arrow: {np.linalg.norm(push):.2f} units, one step"


def test_c_undo_redo(h: H):
    """Undo restores image and core (the same refs), redo reapplies."""
    sc = _open_scene(h, "horse_head")
    core = sc.core
    st = _with_surfaces(sc)
    h.edit_mode("edge")
    h.v.selection = [st.id]
    h.v._changed()
    image_0, parts_0, p0, n0 = h.grab(), _core_parts(core), _points(sc), _nets(sc)
    d = np.array([0.5, 0.3, 0.2])
    _drag(h, [st.id], lambda z: z.translate(d))
    image_1, parts_1, n1 = h.grab(), _core_parts(core), _nets(sc)
    assert h.diff(image_0, image_1) > TOLERANCE
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert all(a is b for i in parts_0 for a, b in zip(_core_parts(core)[i], parts_0[i])), "undo: not the same parts as before"
    assert all(np.array_equal(_points(h.sc)[i], p0[i]) for i in p0) and all(np.array_equal(_nets(h.sc)[i], n0[i]) for i in n0)
    assert h.diff(image_0, h.grab()) <= TOLERANCE, "undo: the image is not the one from before"
    h.key(Qt.Key_Y, Qt.ControlModifier)
    assert all(a is b for i in parts_1 for a, b in zip(_core_parts(core)[i], parts_1[i])), "redo: not the same parts"
    assert all(np.allclose(_nets(h.sc)[i], n1[i]) for i in n1) and h.diff(image_1, h.grab()) <= TOLERANCE, "Redo: Bild"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    h.key(Qt.Key_Z, Qt.ControlModifier)  # nothing left: no error
    assert h.diff(image_0, h.grab()) <= TOLERANCE
    return "image and refs of the core as before"


def _ids(core):
    return {(o.id, o.kind, o.name, o.parent, tuple(ln.id for ln in o.geo.lines), tuple(f.id for f in o.surfaces),
             tuple(s.id for s in o.paint)) for o in core.objects.values()}


def test_d_save_and_open(h: H):
    """Saving in the core format (also after a drag) and opening: same image, same ids, same transforms."""
    notes = []
    for name in ("topology", "watering_can", "net_multi_v002"):
        sc = _open_scene(h, name, program=True)
        core = sc.core
        st = _with_surfaces(sc)
        _drag(h, [st.id], lambda z: z.translate(np.array([0.2, 0.0, 0.1])))
        h.v.set_select_mode(False)
        h.v.selection = []
        h.v._changed()
        image = h.grab()
        assert h.w.path is None and sc.location == os.path.join(SCENES, f"{name}_kern.mule"),             "a converted scene does not overwrite its old file, it stands for <Name>_kern.mule"
        assert sc.dirty
        path = os.path.join(OUT, f"betrachter_{name}_kern.mule")
        h.w.path = path
        assert h.w.save_scene(quiet=True) and not sc.dirty
        tree = scenefile.read(path)
        assert tree["format"] == model.FORMAT and "views" in tree, "file is not in the core format with views"
        h.w.load_path(path)
        h.pump(0.2)
        new = h.sc
        assert new is not sc and h.w.path == path and new.core is not core
        assert _ids(new.core) == _ids(core), "ids differ after saving and opening"
        for o in core.objects.values():
            q = new.core.objects[o.id]
            assert np.array_equal(q.transform.a, o.transform.a) and np.array_equal(q.transform.t, o.transform.t) and np.array_equal(q.geo.P, o.geo.P)
        assert set(_nets(new)) == set(_nets(sc)) and set(_points(new)) == set(_points(sc))
        if h.v.select_mode:
            h.v.set_select_mode(False)
        h.v._changed()
        n = h.diff(image, h.grab())
        assert 0 <= n <= TOLERANCE, f"{name}: image differs after saving and opening ({n})"
        # the opened core scene can be moved further and saved again (now under its name)
        _drag(h, [st.id], lambda z: z.translate(np.array([0.0, 0.3, 0.0])))
        assert new.dirty and h.w.save_scene(quiet=True) and not new.dirty
        notes.append(f"{name} {n}")
    return ", ".join(notes)


def _error_middle_inside(v):
    """Alt+D (split loft) fails for this test with an error – like a command that breaks in the middle of a gesture
    (following up a surface fails …): Viewport._cancelled takes the gesture back."""
    def to():
        raise RuntimeError("Test")
    v.divide_loft = to


def test_f_view_and_select(h: H):
    """What the viewer must be able to do, with real input: switch modes, click lines/points/surfaces, rectangle,
    double click, connected, view notes, light, x-ray, camera, outliner – none of it writes into the core,
    nothing crashes (errors in Qt callbacks are counted by the test run)."""
    sc = _open_scene(h, "topology", program=True)
    h.pump(0.2)
    sc = h.sc
    core, v = sc.core, h.v
    rev = core.rev
    assert len(read.notes(sc)) == 7 and len(h.w.outliner.findItems("", Qt.MatchContains | Qt.MatchRecursive)) > 5, "Outliner leer"
    st = _with_surfaces(sc)
    world = read.points(st, st.geo.lines[0])
    surface = next(fl for fl in st.surfaces if read.has_shape(st, fl))
    on_line = h.scr(world[len(world) // 2])
    on_surface = h.scr(np.asarray(read.net_world(st, surface)[0]).mean(axis=0))
    middle = QPoint(v.width() // 2, v.height() // 2)
    h.click(on_surface)  # draw mode: click selects the canvas (session, no writing)
    for comp, key in (("edge", Qt.Key_2), ("point", Qt.Key_1), ("face", Qt.Key_3)):
        h.edit_mode(comp)
        h.key(key)
        h.click(on_line)
        h.click(on_surface, Qt.ShiftModifier)
        h.dclick(on_line)
        h.key(Qt.Key_L)
        h.stroke([middle + QPoint(-260, -160), middle + QPoint(240, 170)])  # Rechteck aufziehen
        h.move(QPointF(on_line))
        h.grab()
    assert v.selection or v.edge_selection or v.point_selection, "the selection stayed empty"
    for key in (Qt.Key_T, Qt.Key_R, Qt.Key_E):
        h.key(key)
        h.grab()
        assert v.gizmo_target is not None, "no gizmo for the selection"
    h.key(Qt.Key_Escape)
    h.key(Qt.Key_N)  # Notizen
    assert v.notes_mode
    note = read.notes(sc)[0]
    h.click(h.scr(note.pos))
    h.move(QPointF(h.scr(note.pos)) + QPointF(8, -6))
    h.grab()
    h.key(Qt.Key_N)
    v.set_light(True)
    h.grab()
    v.set_light(False)
    v.set_xray(True)
    h.grab()
    v.set_xray(False)
    h.wheel(0)  # (no step: nothing)
    h.stroke([middle, middle + QPoint(90, 40)], mods=Qt.AltModifier)  # Kamera drehen
    h.grab()
    h.w.outliner.rebuild()
    tree = h.w.outliner
    for k in range(12):  # click rows of the outliner
        # (searched anew for each click: a selection rebuilds the outliner, and since v0.99.303 it releases the old rows
        # in the process – a list fetched beforehand pointed at deleted rows)
        rows = tree.findItems("", Qt.MatchContains | Qt.MatchRecursive)
        if k >= len(rows):
            break
        tree.setCurrentItem(rows[k])
        h.pump(0.01)
    h.grab()
    from sketch_machine.core.history import Pick
    assert core.rev == rev and all(isinstance(e, Pick) for e in core._undo) and not core._open, "viewing and selecting wrote into the core"
    h.draw_mode()
    v.selection, v.edge_selection, v.point_selection = [], [], []
    v._changed()
    return f"{len(_points(sc))} lines, {len(_nets(sc))} surfaces, {len(read.notes(sc))} notes: only read"


def test_g_scenes_data_in_core(h: H):
    """Review R, finding 3: task and clarified answers of the brief, sun and camera interpolation are content of the
    scene – they live in the core, are written only there and survive saving and opening. Brief data is not an undo step. What is active and the current image are handling:
    not in the core, but saved with the file."""
    sc = _open_scene(h, "watering_can", program=True)
    core = sc.core
    e0 = core.objects[0].settings
    assert not {"active_plane", "active_mesh", "active_stroke", "brief_task", "brief_clarified"} & set(e0), \
        "handling or brief are in the scene's settings"
    assert "frame" not in (e0.get("timing") or {}), "the current image is in the core"
    st = _with_surfaces(sc)
    transform_0 = core.objects[st.id].transform
    _drag(h, [st.id], lambda z: z.translate(np.array([0.3, 0.0, 0.0])))  # a gesture before it (undo step)
    steps = len(core._undo)
    task = {"task": "Build a watering can", "kind": "build"}
    hierarchy.write_brief(core, task=task)
    from sketch_machine import mcp_server
    answer = mcp_server.Tools(h.w).write_clarified([{"question": "Material?", "answer": "Blech"}], summary="Kanne")
    assert "saved in the scene" in answer[0]["text"]
    assert read.brief(core) == (task, read.brief(core)[1]) and         read.brief(core)[1]["answers"] == [{"question": "Material?", "answer": "Blech"}]
    assert not hasattr(sc, "brief_task") and not hasattr(sc, "brief_clarified"), "the session holds a copy"
    assert len(core._undo) == steps and not core._open, "brief data became an undo step"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert core.objects[st.id].transform is transform_0, "Ctrl+Z takes back the gesture before it"
    assert read.brief(core)[0] == task and read.brief(core)[1]["summary"] == "Kanne",         "Ctrl+Z took back the brief data"
    core.write(0, settings=dict(core.objects[0].settings, timing={"start": 1, "end": 48, "fps": 24}))  # (scene with timing)
    core.step()
    h.w._set_timing_interp("linear")
    assert read.shots(sc).interp == "linear" and core.objects[0].settings["timing"]["interp"] == "linear"
    sc.active_object = st.id  # handling: set on the session, no writing into the core
    sc.image = 7
    assert sc.dirty
    path = os.path.join(OUT, "betrachter_szenendaten_kern.mule")
    h.w.path = path
    assert h.w.save_scene(quiet=True) and not sc.dirty
    h.w.load_path(path)
    h.pump(0.1)
    new = h.sc
    assert new is not sc and not new.dirty
    assert read.brief(new.core) == read.brief(core) and read.brief(new.core)[0] == task,         "brief data gone after saving and opening"
    assert read.shots(new).interp == "linear", "camera interpolation gone after saving and opening"
    assert new.active_object == st.id and new.image == 7, "handling not saved"
    return "brief, interpolation in the core; handling in the file; Ctrl+Z leaves the brief alone"


def test_h_a_source_for_ids(h: H):
    """Only the core assigns ids (Scene.new_id). What the readers name themselves (project note, shot note
    "Global") is derived and negative – the core's next ids hit nothing that is read. The core's
    counter also starts above the ids in the settings (shot notes, cameras)."""
    notes = []
    for name in ("watering_can", "topology", "loft_v002"):
        sc = _open_scene(h, name)
        core = sc.core
        in_core = {i for o in core.objects.values() for i in model._ids(o)}
        loaded = (set(core.objects) | set(_points(sc)) | {fl.id for o in read.line_objects(core) for fl in o.surfaces}
                   | {e.id for e in read.planes(core)} | {n.id for n in read.all_notes(sc)})
        own = loaded - in_core
        assert all(i < 0 for i in own), f"{name}: Leser vergeben eigene Kennungen: {sorted(i for i in own if i >= 0)[:6]}"
        new = {core.new_id() for _ in range(400)}
        assert not new & (loaded | in_core), f"{name}: the core assigns ids that already exist: {sorted(new & loaded)[:6]}"
        notes.append(f"{name} {len(own)} abgeleitet")
    sz = model.Scene()
    sz.write(0, kind="scene", settings={"timing": {"notes": [{"id": 777, "title": "Shot"}], "cams": [{"id": 900, "poses": []}]}})
    new = model.from_tree(model.as_tree(sz.snapshot()))
    assert new.new_id() == 901, "ids in the settings do not count toward the maximum"
    return ", ".join(notes)


def _handle(h: H, target):
    """-> (image point on the gizmo's x arrow, image point far behind it along the arrow)."""
    v = h.v
    piv, axes = target.pivot(), v.gizmo.axes(target)
    for share in (0.75, 0.6, 0.9, 0.5):
        pos = h.scrf(piv + axes[:, 0] * v.gizmo._length(piv) * share)
        if v.gizmo.hit(pos, target):
            return pos, h.scrf(piv + axes[:, 0] * v.gizmo._length(piv) * 2.5)
    raise AssertionError("gizmo axis arrow not hit")


def _select(h: H, comp, **selection):
    v = h.v
    h.edit_mode(comp)
    v.selection, v.edge_selection, v.point_selection, v.seg_selection = [], [], [], []
    for name, value in selection.items():
        setattr(v, name, value)
    v._changed()
    h.grab()
    target = v.gizmo_target
    assert target is not None, f"{comp}: no gizmo for the selection {selection}"
    return target


def _save_open(h: H, name):
    """Save the scene in the core format and open it again -> (core before, core after). Point tables, lines and
    ids must be the same."""
    core = h.sc.core
    path = os.path.join(OUT, f"betrachter_{name}_kern.mule")
    h.w.path = path
    assert h.w.save_scene(quiet=True) and not h.sc.dirty
    h.w.load_path(path)
    h.pump(0.1)
    new = h.sc.core
    assert new is not core and _ids(new) == _ids(core), "ids differ after saving and opening"
    for o in core.objects.values():
        q = new.objects[o.id]
        assert np.array_equal(q.geo.P, o.geo.P) and len(q.geo.lines) == len(o.geo.lines) and len(q.paint) == len(o.paint)
        assert all(np.array_equal(a.idx, b.idx) and a.node == b.node for a, b in zip(q.geo.lines, o.geo.lines))
        assert [f.id for f in q.surfaces] == [f.id for f in o.surfaces]
    return core, new


def test_i_parts_move(h: H):
    """Wave 3: drag points, edges (whole lines) and surfaces with the gizmo – through the core (CoreTarget with parts,
    move.points_dragged/lines_dragged), written from the start of the drag. The gizmo sits at the selected parts;
    the object stays where it is (its transform is the same), its geometry is a new one, the surfaces follow. A drag
    is ONE undo step; Alt separates; save and open afterwards."""
    from sketch_machine.core.tool import node
    sc = _open_scene(h, "net_multi_v002")
    core, v = sc.core, h.v
    st = _with_surfaces(sc)
    o0 = core.objects[st.id]
    geo0, transform_0 = o0.geo, o0.transform
    user = geo0.user()
    # a line with a node that a second one hangs on (for "whoever drags takes along" and Alt)
    line, position = next((ln, k) for ln in geo0.lines for k in node(ln)
                         if len({i for i, _ in user[int(ln.idx[k])]}) > 1)
    surface = next(f for f in o0.surfaces if line.id in geo0.lines.inputs(f)[2])
    row = int(line.idx[position])
    h.key(Qt.Key_T)
    notes = []

    # --- point: the gizmo sits at the point, the drag shifts it, the line fades out softly -----------------------
    target = _select(h, "point", point_selection=[("pt", st.id, line.id, position)])
    assert not target.only_transform and np.allclose(target.pivot(), o0.world()[row], atol=1e-9), "the gizmo is not at the selected point"
    net_0 = _nets(sc)[surface.id]
    handle, further = _handle(h, target)
    h.stroke([handle, further])
    o1 = core.objects[st.id]
    assert o1.transform is transform_0 and o1.geo is not geo0, "drag point: transform instead of geometry changed (or nothing)"
    assert len(core._undo) == 1 and not core._open, "drag point is not ONE undo step"
    assert o1.geo.lines is geo0.lines, "drag point rebuilt the lines (only locations may change)"
    d = o1.geo.P[row] - geo0.P[row]
    axis = transform_0.inv @ v.gizmo.axes(target)[:, 0]
    assert np.linalg.norm(d) > 0.05 and np.allclose(d / np.linalg.norm(d), axis / np.linalg.norm(axis), atol=1e-6), \
        "the point did not go along the handle"
    moved = (o1.geo.P != geo0.P).any(axis=1)
    other = {i for i, _ in user[row]} - {line.id}
    assert all(moved[o1.geo.line(i).idx].any() for i in other), "whatever hangs on the point did not go along"
    assert not moved.all() and int(moved.sum()) > 1, "soft dragging: only the point moved – or everything"
    assert not np.allclose(_nets(h.sc)[surface.id], net_0, atol=1e-9), "the surface at the dragged point did not follow"
    geo1 = o1.geo
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert core.objects[st.id].geo is geo0, "Ctrl+Z after drag point"
    h.key(Qt.Key_Y, Qt.ControlModifier)
    assert core.objects[st.id].geo is geo1, "Ctrl+Y after drag point"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    notes.append(f"point {np.linalg.norm(d):.2f}")

    # --- edge (whole line): all its points move equally far, connected parts fade out softly --------------------
    target = _select(h, "edge", edge_selection=[("line", st.id, line.id)])
    assert not target.only_transform
    lo, hi = o0.world()[line.idx].min(axis=0), o0.world()[line.idx].max(axis=0)
    assert np.allclose(target.pivot(), (lo + hi) / 2, atol=1e-9), "the gizmo is not at the selected line"
    handle, further = _handle(h, target)
    h.stroke([handle, further])
    o2 = core.objects[st.id]
    dl = o2.geo.P[line.idx] - geo0.P[line.idx]
    assert o2.transform is transform_0 and np.linalg.norm(dl[0]) > 0.05 and np.allclose(dl, dl[0], atol=1e-9), "the line did not move as a whole"
    assert len(core._undo) == 1
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert core.objects[st.id].geo is geo0

    # --- surface: all its lines go along, the surface is the shifted old one ------------------------------
    target = _select(h, "face", selection=[surface.id])
    assert not target.only_transform
    own = geo0.lines.inputs(surface)[0]
    handle, further = _handle(h, target)
    h.stroke([handle, further])
    o3 = core.objects[st.id]
    df = o3.geo.P[own] - geo0.P[own]
    assert o3.transform is transform_0 and np.linalg.norm(df[0]) > 0.05 and np.allclose(df, df[0], atol=1e-9), "the surface's lines did not move as a whole"
    n0, n3 = net_0, _nets(h.sc)[surface.id]
    assert n3.shape == n0.shape and np.allclose(n3 - n0, transform_0.a @ df[0], atol=2e-3 * float(np.ptp(n0, axis=0).max())), \
        "the surface is not the shifted old one"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert core.objects[st.id].geo is geo0 and not core._undo

    # --- Alt separates: pressed in the middle of the drag, the drag is written differently from the start -------------
    target = _select(h, "point", point_selection=[("pt", st.id, line.id, position)])
    target.in_drag = True
    target.translate(np.array([0.05, 0.0, 0.0]))
    assert len(core.objects[st.id].geo.P) == len(geo0.P)
    v._free_move = True
    target.translate(np.array([0.05, 0.0, 0.0]))
    o4 = core.objects[st.id]
    assert len(o4.geo.P) == len(geo0.P) + 1, "Alt: the dragged point did not detach"
    new = int(o4.geo.line(line.id).idx[position])
    assert new != row and np.array_equal(o4.geo.P[row], geo0.P[row]), "Alt: the point of the other lines went along"
    assert np.allclose(transform_0.a @ (o4.geo.P[new] - geo0.P[row]), [0.1, 0, 0], atol=1e-9), "Alt: not the whole movement since the start"
    v._free_move = False
    target.translate(np.array([0.05, 0.0, 0.0]))  # Alt losgelassen: wieder verbunden gezogen, ganze Bewegung
    o5 = core.objects[st.id]
    assert o5.geo.lines is geo0.lines and np.allclose(transform_0.a @ (o5.geo.P[row] - geo0.P[row]), [0.15, 0, 0], atol=1e-9)
    target.in_drag = False
    target.end_rigid()
    v._changed()
    assert len(core._undo) == 1 and not core._open

    # --- whole object selected plus one of its edges: the object moves its transform, nothing counts twice -----
    target = _select(h, "edge", selection=[st.id], edge_selection=[("line", st.id, line.id)])
    assert target.only_transform
    geo5 = core.objects[st.id].geo
    handle, further = _handle(h, target)
    h.stroke([handle, further])
    assert core.objects[st.id].geo is geo5 and core.objects[st.id].transform is not transform_0 and len(core._undo) == 2

    # --- save and open -----------------------------------------------------------------------------------
    h.v.set_select_mode(False)
    h.v.selection, h.v.edge_selection, h.v.point_selection, h.v.seg_selection = [], [], [], []
    h.v._changed()
    image = h.grab()
    _save_open(h, "parts")
    h.v._changed()
    n = h.diff(image, h.grab())
    assert 0 <= n <= TOLERANCE, f"image differs after saving and opening ({n})"
    return ", ".join(notes) + "; edge, surface, Alt, undo/redo, save/open"


def test_j_cancelled_drag(h: H):
    """Review R, A7: if a command triggered by a key fails in the middle of a gizmo drag, the half drag is
    taken back – before, it stayed in the open undo step and merged with the next gesture
    (one Ctrl+Z then took back both). Afterwards the viewport is free, the next drag is a step of its own."""
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    sc = _open_scene(h, "teacup")
    core, v = sc.core, h.v
    st = _with_surfaces(sc)
    h.key(Qt.Key_T)
    target = _select(h, "edge", selection=[st.id])
    transform_0, p0 = core.objects[st.id].transform, _points(sc)
    handle, further = _handle(h, target)
    h.move(handle)
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, QPoint(int(handle.x()), int(handle.y())))
    h.app.processEvents()
    for k in range(1, 9):
        h.move(handle + (further - handle) * (k / 16), Qt.LeftButton)
    assert core.objects[st.id].transform is not transform_0 and core._open, "the half drag wrote nothing"
    v.ws.notice = None
    from tests.harness import QT_ERRORS
    _error_middle_inside(v)
    try:  # fails: the gesture aborts, the status line names the error, the error itself goes on
        h.key(Qt.Key_D, Qt.AltModifier)
    except RuntimeError as exc:
        assert "Test" in str(exc), exc
    assert v.ws.notice is not None and v.ws.notice[0].startswith("Handgriff abgebrochen"), v.ws.notice
    QT_ERRORS.clear()  # (the error is intended here)
    assert not v.gizmo.dragging and not core._open and not core._undo, "the half drag is still in the open step"
    assert core.objects[st.id].transform is transform_0, "the half drag was not taken back"
    assert all(np.array_equal(_points(h.sc)[i], p0[i]) for i in p0), "the lines are still in the half drag"
    for k in range(9, 17):  # the mouse keeps dragging and releases: belongs to the cancelled command
        h.move(handle + (further - handle) * (k / 16), Qt.LeftButton)
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, QPoint(int(further.x()), int(further.y())))
    h.pump(0.02)
    assert core.objects[st.id].transform is transform_0 and v._mode is None and not core._undo
    h.grab()
    handle, further = _handle(h, v.gizmo_target)
    h.stroke([handle, further])  # the next gesture: a step of its own
    transform_1 = core.objects[st.id].transform
    assert transform_1 is not transform_0 and len(core._undo) == 1
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert core.objects[st.id].transform is transform_0
    h.key(Qt.Key_Y, Qt.ControlModifier)
    assert core.objects[st.id].transform is transform_1, "Ctrl+Y: not the whole second drag"
    return "half drag taken back, next drag a step of its own"


def test_k_drag_loads_nothing_up(h: H):
    """Transform as a matrix per object in the display (package 2b, PLAN_2 step D): in the drag of a whole object – move
    and non-uniform scale, with real mouse events – no stroke and no surface is uploaded again and
    no draw list rebuilt; per image only the transform table is written. The image shows the movement all the same.
    (World points in the drag: test_k_drag_computes_no_world_points.)"""
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    from PySide6.QtTest import QTest
    from sketch_machine import counters
    sc = _open_scene(h, "watering_can")
    core, v = sc.core, h.v
    st = _with_surfaces(sc)
    h.edit_mode("edge")
    notes = []
    for key, tool in ((Qt.Key_T, "translate"), (Qt.Key_E, "scale")):
        h.key(key)
        v.selection = [st.id]
        v.gizmo.tool = tool
        v._changed()
        h.grab()
        target = v.gizmo_target
        piv, axes = target.pivot(), v.gizmo.axes(target)
        handle = next((pos for pos in (h.scrf(piv + axes[:, 0] * v.gizmo._length(piv) * a) for a in (0.75, 0.6, 0.9, 0.5, 1.0))
                      if v.gizmo.hit(pos, target)), None)
        assert handle is not None, f"{tool}: gizmo handle not hit"
        transform_0, geo0 = core.objects[st.id].transform, core.objects[st.id].geo
        h.move(handle)
        image_0 = h.grab()
        QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, handle.toPoint())
        h.app.processEvents()
        h.move(QPointF(handle.x() + 5, handle.y() - 3), buttons=Qt.LeftButton)
        h.grab()  # (the first image of the drag: handle highlighted)
        c0 = dict(counters.C)
        for k in range(2, 8):
            # (the second half of the images without the list check mode: it compares, per image, the remembered
            # point marks with freshly computed ones and reads the world points for that – the program itself does not)
            check, v.VERIFY_LISTS = v.VERIFY_LISTS, v.VERIFY_LISTS and k < 5
            h.move(QPointF(handle.x() + 5 * k, handle.y() - 3 * k), buttons=Qt.LeftButton)
            h.app.processEvents()
            QOpenGLWidget.grabFramebuffer(v)  # (an image as on screen – h.grab() always rebuilt the lists)
            v.VERIFY_LISTS = check
        new = {k: counters.C[k] - c0.get(k, 0) for k in ("strich_upload", "flaechen_upload", "strich_objekte", "lage_tabelle")}
        assert core.objects[st.id].transform is not transform_0 and core.objects[st.id].geo is geo0, f"{tool}: the drag moved nothing"
        assert new["strich_upload"] == 0 and new["flaechen_upload"] == 0, f"{tool}: uploaded during the drag: {new}"
        assert new["strich_objekte"] == 0, f"{tool}: stroke entries were rebuilt during the drag: {new}"
        assert new["lage_tabelle"] >= 3, f"{tool}: the transform table was not written per image: {new}"
        end = QPointF(handle.x() + 35, handle.y() - 21)
        QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, end.toPoint())
        h.app.processEvents()
        h.move(QPointF(6, v.height() - 6))
        assert h.diff(image_0, h.grab()) > TOLERANCE, f"{tool}: the image does not show the movement"
        notes.append(f"{tool}: {new['lage_tabelle']}× transform table, 0 uploaded")
    assert len(core._undo) == 2
    assert abs(core.objects[st.id].transform.size - 1.0) > 1e-3, "the scale handle did not change the size"
    return "; ".join(notes)


@expected_failure("vp/component_edit._net_marks computes o.world() of the dragged object in every image of the drag")
def test_k_drag_computes_no_world_points(h: H):
    """In the drag of a whole object only the transform is new: per image no world points of its point table or its
    lines are computed (model.COUNTER["welt"]) – the display places the points relative to the object through the transform table."""
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    from PySide6.QtTest import QTest
    sc = _open_scene(h, "watering_can")
    core, v = sc.core, h.v
    st = _with_surfaces(sc)
    h.key(Qt.Key_T)
    target = _select(h, "edge", selection=[st.id])
    handle, _further = _handle(h, target)
    transform_0 = core.objects[st.id].transform
    h.move(handle)
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, handle.toPoint())
    h.app.processEvents()
    # (without the list check mode: it reads the world points per image, the program itself does not)
    check, v.VERIFY_LISTS = v.VERIFY_LISTS, False
    try:
        for k in range(1, 3):
            h.move(QPointF(handle.x() + 5 * k, handle.y() - 3 * k), buttons=Qt.LeftButton)
            QOpenGLWidget.grabFramebuffer(v)
        world_0 = model.COUNTER["welt"]
        for k in range(3, 8):
            h.move(QPointF(handle.x() + 5 * k, handle.y() - 3 * k), buttons=Qt.LeftButton)
            h.app.processEvents()
            QOpenGLWidget.grabFramebuffer(v)
        computed = model.COUNTER["welt"] - world_0
    finally:
        v.VERIFY_LISTS = check
        QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, QPointF(handle.x() + 35, handle.y() - 21).toPoint())
        h.app.processEvents()
    assert core.objects[st.id].transform is not transform_0, "the drag moved nothing"
    assert computed == 0, f"in five images of the drag, world points were computed {computed} times"


def test_l_transform_draws_how_world_points(h: H):
    """The display through the transform table (points relative to the object × matrix on the graphics card) shows the same image
    as the same scene with the transform folded in (points in the world, transform = identity): rotated, shifted and
    uniformly enlarged – lines, stroke widths, surfaces, paint."""
    notes = []
    for name in ("watering_can", "topology", "teacup"):
        sc = _open_scene(h, name)
        core = sc.core
        w = np.radians(28.0)
        rot = np.array([[np.cos(w), 0, np.sin(w)], [0, 1, 0], [-np.sin(w), 0, np.cos(w)]]) @ \
            np.array([[1, 0, 0], [0, np.cos(w), -np.sin(w)], [0, np.sin(w), np.cos(w)]])
        k, t = 1.3, np.array([0.3, -0.2, 0.1])
        for o in list(core.objects.values()):
            if o.kind == "lines":
                core.write(o.id, transform=o.transform.then(rot * k, t))
        core.step()
        h.v._changed()
        image = h.save_image(f"lage_{name}_tabelle.png")
        # the same scene, the transform computed into the points (surface shapes kept so that nothing is recomputed)
        from dataclasses import replace
        for o in list(core.objects.values()):
            if o.kind != "lines":
                continue
            transform = o.transform
            world = lambda p: transform.world(np.asarray(p, float).reshape(-1, 3))
            geo = model.Geo(world(o.geo.P), tuple(replace(ln, width=ln.width * transform.size) for ln in o.geo.lines), o.geo.A)
            surfaces = []
            for fl in o.surfaces:
                shape = o.grid(fl)
                shape = (world(shape[0]), shape[1], shape[2]) if isinstance(shape, tuple) else world(shape).reshape(np.shape(shape))
                surfaces.append(replace(fl, data=dict(fl.data, shape=shape)))
            paint = tuple(replace(s, width=s.width * transform.size, points=world(s.points) if s.points is not None else None,
                                data=dict(s.data, **({"normals": transform.direction(s.data["normals"])}
                                                       if s.data.get("normals") is not None else {}))) for s in o.paint)
            new = model.Object(o.id, kind=o.kind, name=o.name, parent=o.parent, visible=o.visible, transform=model.ONE, geo=geo,
                                surfaces=tuple(surfaces), paint=paint, settings=o.settings)
            core.objects[o.id] = new  # (bypassing writing, only for the comparison: without following)
            core._set(new, {})
        h.v._changed()
        # what is compared is the SHAPE (lines, widths, edges of the surfaces: dark against light). The grain of the material
        # may deviate – it depends on the center of the surface's frame in the world, and for a rotated net that is
        # a different one, depending on whether it is formed from world points or from the object's rotated frame
        n = h.diff(image, h.save_image(f"lage_{name}_welt.png"), threshold=90)
        notes.append(f"{name} {n}")
        assert 0 <= n <= TOLERANCE, f"{name}: image through the transform table differs from the image with world points ({n})"
        h.sc.dirty = False
    return ", ".join(notes)


def test_m_copies_in_object_space(h: H):
    """Objects under a symmetry: original (cut) and mirror image sit in the draw lists relative to the
    object – cut and mirrored in ITS coordinates (generators.in_object_space). In the world they lie
    exactly where cutting and mirroring the world points puts them. If you drag the group as a whole (symmetry
    with content), everything stays as it is: nothing is cut, built or uploaded anew. If you drag only the
    object (it moves toward the mirror plane), its copies are determined anew."""
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    from sketch_machine import counters, generators
    sc = _open_scene(h, "watering_can")
    core, v = sc.core, h.v
    st = _with_surfaces(sc)
    lo, hi = _frame(st)
    middle = (lo + hi) / 2
    group, sym = core.new_id(), core.new_id()
    core.write(group, kind="null", name="Gruppe", transform=model.Transform(np.eye(3), middle + [0.0, 1.0, 0.0]),
                  settings={"kind": "null", "params": {}})
    w = np.radians(20.0)
    oblique = np.array([[np.cos(w), 0, np.sin(w)], [0, 1, 0], [-np.sin(w), 0, np.cos(w)]])
    core.write(sym, kind="null", name="Symmetrie", parent=group, transform=model.Transform(oblique, middle + [0.05, 0.0, 0.0]),
                  settings={"kind": "symmetry", "params": {"plane": "zy", "side": 1}})
    core.write(st.id, parent=sym)
    # the object is rotated and stretched: its frame is not the world's
    core.write(st.id, transform=core.objects[st.id].transform.then(oblique.T @ np.diag([1.2, 0.9, 1.1]), np.array([0.1, 0.0, -0.05])))
    core.step()
    h.edit_mode("edge")
    v._changed()
    h.grab()

    def check(what):
        """Entries of the object's stroke list, placed into the world with its transform = world points cut/mirrored."""
        o = core.objects[st.id]
        copies = generators.copies_by_object(core)[st.id]
        assert len(copies) == 2, "original and mirror image"
        transform = core.objects[st.id].transform
        entries = [e for e in v._scene_stroke_list() if len(e) > 6 and e[6] == st.id and e[5] is None]
        assert entries, f"{what}: no entries relative to the object"
        is_ = sorted((np.round(transform.world(e[0]), 6).tobytes() for e in entries))
        width = lambda ln: np.broadcast_to(np.asarray(read.widths(o, ln), float), (len(ln.idx),))
        expected = sorted(np.round(p, 6).tobytes() for ln in o.geo.lines for _key, ops in copies
                      for p, _ in generators.apply_polyline(read.points(o, ln), ops, (width(ln),)))
        assert len(is_) == len(expected) and is_ == expected, f"{what}: copies in object space do not lie where those of the world lie"
        surfaces = [e for e in v._surface_draw_list() if e.get("transform") == st.id]
        n_fl = sum(read.has_shape(o, fl) for fl in o.surfaces)
        assert n_fl < len(surfaces) <= 2 * n_fl, f"{what}: surfaces under the symmetry: {len(surfaces)} entries for {n_fl} surfaces"
        return len(is_)

    n = check("Ausgang")
    image_0 = h.grab()

    def drag(ids, d, images=5):
        v.selection = list(ids)
        v._changed()
        h.grab()
        QOpenGLWidget.grabFramebuffer(v)
        target = v.transform_target
        target.in_drag = True
        target.translate(d / images)
        v.update_transform(target.ids)
        QOpenGLWidget.grabFramebuffer(v)
        c0 = dict(counters.C)
        for _ in range(images - 1):
            target.translate(d / images)
            v.update_transform(target.ids)
            QOpenGLWidget.grabFramebuffer(v)
        new = {k: counters.C[k] - c0.get(k, 0) for k in ("strich_upload", "flaechen_upload", "strich_objekte", "lage_tabelle")}
        target.in_drag = False
        target.end_rigid()
        v._changed()
        return new

    new = drag([group], np.array([0.8, 0.3, -0.5]))
    assert new["strich_upload"] == 0 and new["flaechen_upload"] == 0 and new["strich_objekte"] == 0 and new["lage_tabelle"] >= 3, \
        f"group dragged as a whole: it was rebuilt or uploaded ({new})"
    assert np.allclose(core.objects[sym].transform.t, middle + [0.85, 0.3, -0.5]), "the symmetry did not go along"
    check("after the drag of the group")
    assert h.diff(image_0, h.grab()) > TOLERANCE, "the image does not show the drag of the group"
    # only the object, across the mirror plane: the cut moves, the copies are determined anew
    new = drag([st.id], oblique[:, 0] * 0.3)
    assert new["strich_upload"] > 0, f"object dragged against the mirror plane: its copies were not determined anew ({new})"
    check("after the drag of the object")
    h.v.undo()
    h.v.undo()
    check("after undo")
    h.v.selection = []
    h.v._changed()
    v.selection = []
    return f"{n} pieces (original cut + mirror image): group drag without rebuild, object drag cuts anew"


# --- selection and picking on the core (package 2d, core/selection.py) --------------------------------------------------

def _next_in_image(core, v, x, y, tol):
    """Independent computation point by point: smallest distance in the image from (x, y) to a piece of a visible,
    non-painted line – through the computed world points of each object."""
    best = None
    for o in core.objects.values():
        if o.kind != "lines" or not o.visible:
            continue
        for ln in o.geo.lines:
            if ln.data.get("hidden"):
                continue
            xy, ok = v.project(o.transform.world(o.geo.P[ln.idx]))
            for i in range(len(xy) - 1):
                if not (ok[i] and ok[i + 1]):
                    continue
                ab = xy[i + 1] - xy[i]
                t = min(max(float((np.array([x, y]) - xy[i]) @ ab) / max(float(ab @ ab), 1e-9), 0.0), 1.0)
                d = float(np.linalg.norm(xy[i] + ab * t - [x, y]))
                if d < tol and (best is None or d < best[0]):
                    best = (d, o.id, ln.id)
    return best


def _lines_targets(core, v, oid, count=12):
    """[(line id, image point)] – middles of the object's lines that are in the image."""
    o, out = core.objects[oid], []
    for ln in o.geo.lines:
        w = o.transform.world(o.geo.P[ln.idx])
        xy, ok = v.project(w[len(w) // 2][None])
        if ok[0] and 30 < xy[0][0] < v.width() - 30 and 30 < xy[0][1] < v.height() - 30:
            out.append((ln.id, QPointF(float(xy[0][0]), float(xy[0][1]))))
    return out[::max(1, len(out) // count)][:count]


def test_n_selection_over_the_core(h: H):
    """Hover, click, Shift click, Ctrl click, frame and outliner selection run through core/selection.py: the same
    hit as point by point over the world points (also after non-uniform stretching of the object), no pick image
    of the graphics card on hover, with the same scene counter a mouse move computes nothing anew; the old paths no
    longer exist."""
    from sketch_machine.core import selection
    from sketch_machine.vp.common import PICK_PX
    sc = _open_scene(h, "watering_can")
    core, v = sc.core, h.v
    for gone in ("_visible_edges", "_instance_proxies", "_behind_surface"):
        assert not hasattr(v, gone), f"the old path {gone} is still there"
    assert not hasattr(v.ws, "seg_cache"), "ws.seg_cache is still there"
    st = _with_surfaces(sc)
    h.edit_mode("edge")
    v.set_xray(True)  # (x-ray: no occlusion – the point-by-point comparison knows none)
    h.grab()

    def compare(what):
        n = 0
        for lid, pos in _lines_targets(core, v, st.id):
            for offset in (QPointF(0, 0), QPointF(3, -2), QPointF(-5, 4)):
                p = pos + offset
                expected = _next_in_image(core, v, p.x(), p.y(), PICK_PX)
                is_ = v._edge_under(p)
                assert (expected is None) == (is_ is None), f"{what}: hit yes/no differs at {p}"
                if is_ is not None:
                    n += 1
                    xy, _ = v.project(np.asarray(is_[2], float)[None])
                    d = float(np.hypot(xy[0][0] - p.x(), xy[0][1] - p.y()))
                    assert abs(d - expected[0]) < 1.5 + 1e-6, f"{what}: distance in the image {d:.3f} instead of {expected[0]:.3f}"
                    assert core.objects[is_[0][1]].geo.line(is_[0][2]) is not None, f"{what}: the ref names no line of the core"
        assert n >= 10, f"{what}: too few hits ({n})"
        return n

    n0 = compare("Ausgang")
    # non-uniformly stretched and rotated: the same at the new location
    w = np.radians(25.0)
    turn = np.array([[np.cos(w), 0, np.sin(w)], [0, 1, 0], [-np.sin(w), 0, np.cos(w)]])
    geo_before = core.objects[st.id].geo
    core.write(st.id, transform=core.objects[st.id].transform.then(turn @ np.diag([1.5, 0.7, 1.2]), np.array([0.2, 0.1, -0.1])))
    core.step()
    v._changed()
    h.grab()
    assert core.objects[st.id].geo is geo_before
    n1 = compare("gestreckt")
    v.set_xray(False)
    h.grab()
    # hover: no pick image, nothing recomputed with the same counter. (st is the edited object: click, hover and frame
    # in edge mode never take from the backdrop)
    sc.active_object = st.id
    v.selection, v.edge_selection, v.point_selection, v.seg_selection = [], [], [], []
    v._changed()
    targets = _lines_targets(core, v, st.id)
    for _lid, pos in targets:
        h.move(pos)
    counted, real = [0], v.renderer.update_pick
    v.renderer.update_pick = lambda *a, **k: (counted.__setitem__(0, counted[0] + 1), real(*a, **k))[1]
    prior, rev, hit = dict(model.COUNTER), core.rev, 0
    try:
        for _lid, pos in targets:
            h.move(pos)
            hit += v._select_hover is not None
    finally:
        v.renderer.update_pick = real
    new = {k: n - prior.get(k, 0) for k, n in model.COUNTER.items() if n != prior.get(k, 0)}
    assert counted[0] == 0, f"hover asked {counted[0]} times for the graphics card's pick image"
    assert not new and core.rev == rev, f"hover with the same scene counter recomputed: {new}"
    assert hit >= len(targets) // 2, f"hover found hardly any line ({hit}/{len(targets)})"
    # Klick, Shift-Klick, Strg-Klick
    v.set_xray(True)
    (la, pa), (lb, pb) = targets[0], targets[len(targets) // 2]
    selected = lambda: {r[2] for r in v.edge_selection + v.seg_selection}
    h.click(pa.toPoint())
    one = selected()
    assert len(one) == 1, f"click on a line selects {len(one)} lines"
    h.click(pb.toPoint(), Qt.ShiftModifier)
    two = selected()
    assert one < two and len(two) == 2, "Shift click did not add to the selection"
    h.click(pb.toPoint(), Qt.ControlModifier)
    assert selected() == one, "Ctrl click did not deselect"
    # Rahmen
    middle = QPoint(v.width() // 2, v.height() // 2)
    h.stroke([middle + QPoint(-200, -150), middle + QPoint(210, 160)])
    through = len(selected())
    assert through > 2, "frame (x-ray) selected hardly anything"
    si = v._vis()
    assert all(selection.line_shown(si, r[1], r[2]) for r in v.edge_selection + v.seg_selection)
    v.set_xray(False)
    h.grab()
    h.stroke([middle + QPoint(-200, -150), middle + QPoint(210, 160)])
    visible = len(selected())
    assert 0 < visible <= through, f"frame without x-ray selects {visible}, with x-ray {through}"
    h.edit_mode("point")
    h.stroke([middle + QPoint(-200, -150), middle + QPoint(210, 160)])
    assert v.point_selection and all(selection.point_valid(v._vis(), r[1], r[2], r[3]) for r in v.point_selection)
    points = len(v.point_selection)
    # outliner selection; hidden object loses its selected lines and points
    h.edit_mode("edge")
    h.click(pa.toPoint())
    v.set_selection([st.id])
    assert v.selection == [st.id] and v.transform_target is not None
    v.edge_selection = [("line", st.id, la)]
    v._changed()
    assert v.edge_selection == [("line", st.id, la)]
    core.write(st.id, visible=False)
    core.step()
    v._changed()
    assert not v.edge_selection, "the selected line of a hidden object stayed selected"
    assert v._edge_under(pa) is None or v._edge_under(pa)[0][1] != st.id, "a hidden object can be hit"
    core.undo()
    core.undo()
    v.selection, v.edge_selection, v.point_selection, v.seg_selection = [], [], [], []
    v._changed()
    h.draw_mode()
    return f"{n0}+{n1} hits as point by point; hover without pick image; frame {visible}/{through} edges, {points} points"


def test_o_copies_click(h: H):
    """Copies under a symmetry are, in the core, one more transform onto the same geometry: a click on the
    mirror image of a line selects the symmetry; the cut-off side of the original cannot be hit."""
    from sketch_machine import generators
    sc = _open_scene(h, "watering_can")
    core, v = sc.core, h.v
    st = _with_surfaces(sc)
    lo, hi = _frame(st)
    middle = (lo + hi) / 2
    sym = core.new_id()
    w = np.radians(20.0)
    oblique = np.array([[np.cos(w), 0, np.sin(w)], [0, 1, 0], [-np.sin(w), 0, np.cos(w)]])
    core.write(sym, kind="null", name="Symmetrie", transform=model.Transform(oblique, middle + [0.05, 0.0, 0.0]),
                  settings={"kind": "symmetry", "params": {"plane": "zy", "side": 1}})
    core.write(st.id, parent=sym)
    core.write(st.id, transform=core.objects[st.id].transform.then(np.diag([1.2, 0.9, 1.1]), np.array([0.1, 0.0, -0.05])))
    core.step()
    h.edit_mode("edge")
    v.set_xray(True)
    v._changed()
    h.grab()
    n, location = generators.mirror_plane(h.sc.core.objects[sym])
    mirror = generators.reflection(n, location)
    o = core.objects[st.id]
    original = copy = gone = 0
    for ln, k in [(ln, k) for ln in o.geo.lines for k in range(1, len(ln.idx) - 1, 4)]:
        p = o.transform.world(o.geo.P[ln.idx[k]])
        side = float((p - location) @ n)
        if abs(side) < 0.05:
            continue
        q = h.scrf(p)
        tr = v._line_hit(q, 3.0)
        if side > 0:  # kept side: the original is there, its mirror image opposite
            assert tr is not None and tr.who is None, "the original cannot be hit on the kept side"
            original += 1
            g = h.scrf(mirror[:3, :3] @ p + mirror[:3, 3])
            if 20 < g.x() < v.width() - 20 and 20 < g.y() < v.height() - 20:
                null = v._instance_line_under(g)
                assert null == sym, "the mirror image of the line does not name the symmetry"
                copy += 1
                if copy == 1:
                    v.selection, v.edge_selection = [], []
                    if v._edge_under(g, tolerance=8) is None:  # (if no real line lies there: the click selects the generator)
                        h.click(g.toPoint())
                        assert v.selection == [sym], f"click on the mirror image selects {v.selection} instead of the symmetry"
        else:  # cut-off side: nothing of the original to see or hit there
            here = v._line_hit(q, 1.0)
            assert here is None or here.part != ln.id, "the cut-off side of the original can be hit"
            gone += 1
    assert original >= 3 and copy >= 3, f"too little checked: {original} originals, {copy} copies, {gone} cut off"
    v.set_xray(False)
    core.undo()
    v.selection, v.edge_selection = [], []
    v._changed()
    h.draw_mode()
    return f"{original} originals, {copy} mirror images -> symmetry, {gone} cut-off ones cannot be hit"


def _unique(core):
    """Every id in the core exists exactly once, and the next one from Scene.new_id is above all of them."""
    all_items = [i for o in core.objects.values() for i in (o.id, *(ln.id for ln in o.geo.lines), *(f.id for f in o.surfaces),
                                                       *(s.id for s in o.paint))]
    double = {i for i in all_items if all_items.count(i) > 1}
    assert not double, f"Kennungen doppelt: {sorted(double)[:8]}"
    assert core._next > max(all_items), "the next id is not above all assigned ones"
    return max(all_items)


def _stroke_on(h: H, fl, net, steps=40):
    """Two image points on the surface fl (net: its net points in the world; the line of sight hits them there as
    the frontmost), between which the straight segment in the image stays entirely on it – as far apart as possible."""
    v = h.v
    on_surface = lambda pos: v._mesh_under(pos)[0] == fl.id
    candidates = [h.scrf(p) for p in net[::max(1, len(net) // 60)]]
    candidates = [p for p in candidates if 20 < p.x() < v.width() - 20 and 20 < p.y() < v.height() - 20 and on_surface(p)]
    best = None
    for i, a in enumerate(candidates):
        for b in candidates[i + 1:]:
            d = (b - a).manhattanLength()
            if d > 60 and (best is None or d > best[0]) and all(on_surface(a + (b - a) * (k / steps)) for k in range(1, steps)):
                best = (d, a, b)
    assert best is not None, f"no segment in the image that lies entirely on {fl.name}"
    return best[1] + (best[2] - best[1]) * 0.12, best[1] + (best[2] - best[1]) * 0.88


def test_p_draw(h: H):
    """Wave 3: drawing with the pen writes into the core (DrawingMixin._write_strokes -> core/draw.stroke):
    new stroke (the object is created in the same step), join end to end and end onto line, crossing,
    closed stroke, stroke on a surface (bound through following). Ids only from Scene.new_id;
    ONE undo step per stroke; undo/redo; save and open."""
    from sketch_machine.core import draw
    h.new_scene()
    sc, v = h.sc, h.v
    core = sc.core
    h.draw_mode()
    v.ws.magnet = True
    plane = read.drawing_plane(core.objects[sc.active_plane])
    u, w, m = plane.axis_u, plane.axis_v, plane.origin
    h.frame([m - 3 * u - 3 * w, m + 3 * u + 3 * w], back=plane.normal + 0.25 * u + 0.2 * w)
    P = lambda a, b: m + a * u + b * w
    lines = lambda: [ln for o in core.objects.values() if o.kind == "lines" for ln in o.geo.lines]
    assert not lines() and not core._undo
    highest = _unique(core)

    # --- first stroke: the object is created with it, one undo step ---------------------------------------------
    h.stroke_world([P(-2, 0), P(-1, 0.4), P(0, 0), P(1, -0.4), P(2, 0)])
    assert len(lines()) == 1 and len(core._undo) == 1 and not core._open, "first stroke: not one line in one step"
    o = next(o for o in core.objects.values() if o.kind == "lines")
    first = o.geo.lines[0]
    assert o.id > highest and first.id > o.id, "ids of the new object/line not from Scene.new_id"
    assert first.data.get("plane") == plane.id and first.on_surface is None
    assert sc.active_object == o.id, "the new object is not the active one"
    world = o.world()[first.idx]
    assert np.allclose(world[0], P(-2, 0), atol=0.15) and np.allclose(world[-1], P(2, 0), atol=0.15),         f"the stroke lies elsewhere: {world[0]} … {world[-1]} instead of {P(-2, 0)} … {P(2, 0)}"
    assert np.allclose((world - m) @ plane.normal, 0, atol=1e-9), "the stroke does not lie on the drawing plane"

    # --- second stroke: starts at the end of the first (magnet) -> ONE shared point ------------------------------
    end = o.world()[first.idx[-1]]
    h.stroke_world([end + 0.03 * u + 0.02 * w, P(2.4, 1), P(2, 2)])
    o = core.objects[o.id]
    assert len(o.geo.lines) == 2 and len(core._undo) == 2
    second = o.geo.lines[1]
    assert second.idx[0] == o.geo.line(first.id).idx[-1], "end to end: no shared point"
    assert np.array_equal(o.world()[second.idx[0]], end), "the existing end point was moved"

    # --- third stroke: crosses the first -> shared point, both stay whole --------------------------------
    prior = draw.topology(o.geo)
    h.stroke_world([P(-1, -1.5), P(-1.05, 0), P(-1, 1.5)])
    o = core.objects[o.id]
    assert len(o.geo.lines) == 3, "the crossing split a line"
    after = draw.topology(o.geo)
    assert after["shared"] == prior["shared"] + 1, f"Kreuzung: {prior} -> {after}"
    third = o.geo.lines[2]
    assert set(third.idx.tolist()) & set(o.geo.line(first.id).idx.tolist()), "crossing without a shared point"

    # --- fourth stroke: ends on the middle of the third -> T piece --------------------------------------------------
    h.stroke_world([P(-2.5, 1.2), P(-1.8, 1.0), P(-1.02, 1.0)])
    o = core.objects[o.id]
    fourth = o.geo.lines[3]
    assert int(fourth.idx[-1]) in set(o.geo.line(third.id).idx.tolist()), "end onto line: not joined"
    assert len(o.geo.lines) == 4

    # --- fifth stroke: closes itself -> one row at the seam ---------------------------------------------------
    circle = [P(0.8 + 0.6 * np.cos(t), -1.8 + 0.6 * np.sin(t)) for t in np.linspace(0, 2 * np.pi, 40)]
    h.stroke_world(circle[:-1] + [circle[0] + 0.02 * u])
    o = core.objects[o.id]
    assert o.geo.lines[4].closed, "the closed stroke is open"
    o.geo.check(strict=True)
    _unique(core)
    assert len(core._undo) == 5 and len(core.objects[o.id].geo.lines) == 5

    # --- undo to the beginning, redo to the end: the same blocks ----------------------------------------------------
    geo5 = o.geo
    for n in (4, 3, 2, 1):
        h.key(Qt.Key_Z, Qt.ControlModifier)
        assert len(core.objects[o.id].geo.lines) == n
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert o.id not in core.objects, "Ctrl+Z after the first stroke: the object is still there"
    for _ in range(5):
        h.key(Qt.Key_Y, Qt.ControlModifier)
    assert core.objects[o.id].geo is geo5, "Ctrl+Y does not bring the same snapshot"
    _save_open(h, "zeichnen")
    core = h.sc.core
    _unique(core)
    h.draw_mode()
    h.stroke_world([P(-2.5, -2.5), P(0, -2.6), P(2.5, -2.5)])  # keep drawing after opening: new id
    assert _unique(core) and sum(len(q.geo.lines) for q in core.objects.values()) == 6

    # --- stroke on a surface: bound, in the surface's object -----------------------------------------------------
    sc = _open_scene(h, "net_multi_v002")
    core, v = sc.core, h.v
    h.draw_mode()
    v.ws.magnet = True
    so, s, net = _largest_surface(core)
    v._activate(s.id)
    v._changed()
    h.grab()
    a, b = _stroke_on(h, s, net)
    n_lines = len(so.geo.lines)
    shape_0 = np.asarray(so.grid(s), float)
    h.stroke([a, a + (b - a) * 0.5 + QPointF(0, 6), b])
    o = core.objects[so.id]
    assert len(o.geo.lines) == n_lines + 1 and len(core._undo) == 1, "stroke on surface: not one new line in the surface's object"
    new = o.geo.lines[-1]
    assert new.on_surface is not None and new.on_surface[0] == s.id and len(new.on_surface[1]) == len(new.idx), "the stroke is not bound to the surface"
    location = o.surface(s.id) and model.KINDS[o.surface(s.id).kind].evaluate(o.surface(s.id), o.geo, new.on_surface[1])
    assert location is not None and np.abs(np.asarray(location) - o.geo.P[new.idx]).max() < 0.02 * float(np.ptp(o.geo.P, axis=0).max()),         "the stroke's location on the surface (uv) is not the stroke"
    shape_1 = np.asarray(o.grid(o.surface(s.id)), float)
    size = float(np.ptp(shape_0.reshape(-1, 3), axis=0).max())
    assert shape_1.shape == shape_0.shape and np.abs(shape_1 - shape_0).max() < 0.02 * size, \
        f"the surface deformed under the stroke ({np.abs(shape_1 - shape_0).max() / size:.3%})"
    _unique(core)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert len(core.objects[so.id].geo.lines) == n_lines
    h.key(Qt.Key_Y, Qt.ControlModifier)
    assert core.objects[so.id].geo is o.geo
    _save_open(h, "zeichnen_flaeche")
    return "stroke, end to end, crossing, T piece, closed, on surface; undo/redo, save/open"


def test_q_delete(h: H):
    """Wave 3: Del deletes through the core (core/delete.py) – line, segment, surface, point (dissolve), object (also
    from the outliner). ONE undo step per gesture that brings back the same blocks; save and open afterwards."""
    from sketch_machine.core.tool import node
    sc = _open_scene(h, "net_multi_v002")
    core, v = sc.core, h.v
    st = _with_surfaces(sc)
    oid = st.id
    o0 = core.objects[oid]
    geo0, fl0 = o0.geo, o0.surfaces
    fl = fl0[0]
    border = next(i for e in fl.border for i in (e if isinstance(e, tuple) else (e,)) if geo0.line(i) is not None)
    snapshot = lambda: (core.objects[oid].geo, core.objects[oid].surfaces)

    def back_and_before(what):
        after = snapshot()
        assert len(core._undo) == 1 and not core._open, f"{what}: not ONE undo step"
        h.key(Qt.Key_Z, Qt.ControlModifier)
        assert snapshot() == (geo0, fl0) and snapshot()[0] is geo0, f"{what}: Ctrl+Z does not bring back the previous snapshot"
        assert len(_nets(h.sc)) == len(fl0) + sum(len(q.surfaces) for q in core.objects.values() if q.id != oid)
        h.key(Qt.Key_Y, Qt.ControlModifier)
        assert snapshot()[0] is after[0] and snapshot()[1] is after[1], f"{what}: Ctrl+Y does not bring the same snapshot"
        h.key(Qt.Key_Z, Qt.ControlModifier)
        assert not core._undo

    # --- line (edge of a surface): the surface keeps its shape --------------------------------------------------------
    net_0 = _nets(sc)[fl.id]
    _select(h, "edge", edge_selection=[("line", oid, border)])
    h.key(Qt.Key_Delete)
    assert core.objects[oid].geo.line(border) is None and read.line(core, border) is None, "the line is still there"
    assert not v.edge_selection and v.gizmo_target is None, "the selection still names the deleted line"
    assert np.allclose(_nets(h.sc)[fl.id], net_0, atol=1e-6), "the surface did not keep its shape"
    back_and_before("line")

    # --- segment ---------------------------------------------------------------------------------------------------
    ln = next(ln for ln in geo0.lines if len(node(ln)) > 2)
    ks = node(ln)
    _select(h, "edge", seg_selection=[("seg", oid, ln.id, ks[0], ks[1])])
    h.key(Qt.Key_Delete)
    g = core.objects[oid].geo
    g.check()
    assert len(g.lines) == len(geo0.lines) and sum(len(x.idx) for x in g.lines) < sum(len(x.idx) for x in geo0.lines), \
        "the segment is not removed (or more than that)"
    back_and_before("segment")

    # --- surface: its lines stay -----------------------------------------------------------------------------------
    _select(h, "face", selection=[fl.id])
    h.key(Qt.Key_Delete)
    o = core.objects[oid]
    assert o.surface(fl.id) is None and len(o.geo.lines) == len(geo0.lines) and np.array_equal(o.geo.P, geo0.P)
    assert all(x.on_surface is None or x.on_surface[0] != fl.id for x in o.geo.lines) and read.find(core, fl.id) is None
    back_and_before("surface")

    # --- point: Del dissolves a corner, the line stays as it is -------------------------------------------------
    user = geo0.user()
    corner = next(((x, k) for x in geo0.lines for k in node(x)[1:-1] if len(user[int(x.idx[k])]) == 1), None)
    if corner is not None:
        _select(h, "point", point_selection=[("pt", oid, corner[0].id, corner[1])])
        h.key(Qt.Key_Delete)
        g = core.objects[oid].geo
        assert corner[1] not in g.line(corner[0].id).node and np.array_equal(g.P, geo0.P), "dissolve point changed the line"
        assert len(core._undo) == 1
        h.key(Qt.Key_Z, Qt.ControlModifier)
        assert core.objects[oid].geo is geo0

    # --- object: with its surfaces; from the outliner likewise -----------------------------------------------------------
    _select(h, "edge", selection=[oid])
    h.key(Qt.Key_Delete)
    assert oid not in core.objects and read.find(core, oid) is None and not v.selection
    assert all(read.find(core, x.id) is None for x in fl0), "the surfaces of the deleted object can still be found"
    assert len(core._undo) == 1
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert core.objects[oid].geo is geo0 and core.objects[oid].surfaces is fl0
    v.delete_objects([oid])
    assert oid not in core.objects and len(core._undo) == 1
    h.key(Qt.Key_Z, Qt.ControlModifier)

    # --- delete line, save, open ----------------------------------------------------------------------------------
    _select(h, "edge", edge_selection=[("line", oid, border)])
    h.key(Qt.Key_Delete)
    h.v.set_select_mode(False)
    h.v.selection, h.v.edge_selection, h.v.point_selection, h.v.seg_selection = [], [], [], []
    h.v._changed()
    image = h.grab()
    _save_open(h, "loeschen")
    assert h.sc.core.objects[oid].geo.line(border) is None
    h.v._changed()
    n = h.diff(image, h.grab())
    assert 0 <= n <= TOLERANCE, f"image differs after saving and opening ({n})"
    return "line, segment, surface, point, object (viewport and outliner); undo/redo, save/open"


def _display_forget(v):
    """Forget everything the draw lists and renderer remembered: the next image rebuilds and uploads everything."""
    v._stroke_memo = v._surfaces_memo = v._lists_cache = None
    r = v.renderer
    r._stroke_list = r._surf_src = r._surf_table = None
    r._lines.empty()
    r._paint.empty()
    r._surf_in, r._surfaces, r._surface_blocks = [], [], []
    r._block_cache, r._normal_cache = {}, {}
    r.__dict__.pop("_normal_by_sid", None)
    v.update()


def test_r_write_builds_only_touched(h: H):
    """PLAN_2 step D: the display hangs on the core's change mask. A write into an object's geometry rebuilds and
    uploads only what it touches: the lines with moved points (model.change) and the surfaces with
    a new result (model.touched) – all other lines, surfaces and objects stay the same entries.
    Undo and redo are the same case, and they compute no net: the nets of both snapshots are still at their
    results. The image after the partial rebuild is the image after a full rebuild."""
    from sketch_machine import counters
    sc = _open_scene(h, "watering_can")
    core, v = sc.core, h.v
    st = _with_surfaces(sc)
    oid = st.id
    o = core.objects[oid]
    geo0, fl0 = o.geo, o.surfaces
    assert len(fl0) >= 2
    n_objects = len(read.line_objects(core))
    h.edit_mode("edge")
    v._changed()
    image_0 = h.grab()
    res, auto = v.ws.display_res, v.ws.auto_res
    net = lambda q: {fl.id: read.net(fl, q.geo, res, auto) for fl in q.surfaces}
    nets_0 = net(o)

    # a row whose shifting touches some surfaces and not others
    def probe(row):
        chg = model.change(geo0, model.offset(geo0, [row], geo0.P[row] + [0.0, 0.04, 0.0]))
        return sum(model.touched(fl, geo0, geo0, chg) for fl in fl0)
    row = next((z for z in range(len(geo0.P)) if 0 < probe(z) < len(fl0)), None)
    assert row is not None, "no row that touches only some of the surfaces"

    def count(tu):
        c0, z0 = dict(counters.C), dict(model.COUNTER)
        tu()
        image = h.grab()
        return (image, {k: counters.C[k] - c0.get(k, 0) for k in ("strich_objekte", "strich_upload", "flaechen_neu", "flaechen_upload")},
                {k: model.COUNTER[k] - z0.get(k, 0) for k in ("net", "gitter")})

    def write():
        core.write(oid, geo=model.offset(geo0, [row], geo0.P[row] + [0.0, 0.04, 0.0]))
        core.step()
        v._changed()
    image_1, c, z = count(write)
    o1 = core.objects[oid]
    geo1 = o1.geo
    nets_1 = net(o1)
    lines = sum(1 for ln in geo0.lines if row in ln.idx and not ln.data.get("hidden"))
    touched = [fid for fid in nets_1 if nets_1[fid] is not nets_0.get(fid)]
    assert 0 < len(touched) < len(fl0), f"touched: {len(touched)} of {len(fl0)} surfaces"
    assert z["net"] == len(touched), f"nets built: {z['net']}, touched surfaces: {len(touched)}"
    assert c["strich_objekte"] == 1, f"stroke entries rebuilt for {c['strich_objekte']} objects instead of 1"
    assert 0 < c["strich_upload"] <= lines, f"strokes uploaded: {c['strich_upload']}, lines at the point: {lines}"
    assert c["flaechen_neu"] == len(touched), f"surface entries new: {c['flaechen_neu']}, touched: {len(touched)}"
    assert h.diff(image_0, image_1) > 0, "the image does not show the write"
    # the core's lines and the untouched surfaces are the same objects as before
    assert o1.geo.lines is geo0.lines, "shifting a row replaced the lines"
    assert all(o1.surface(fl.id) is fl for fl in fl0 if fl.id not in touched), "an untouched surface was replaced"

    # undo, redo: only what changed, no net and no shape is computed; the images are those from before
    image_z, cz, zz = count(lambda: h.key(Qt.Key_Z, Qt.ControlModifier))
    assert core.objects[oid].geo is geo0
    assert zz == {"net": 0, "gitter": 0}, f"Ctrl+Z computed: {zz}"
    assert cz["strich_objekte"] == 1 and 0 < cz["strich_upload"] <= lines and cz["flaechen_neu"] == len(touched), f"Strg+Z: {cz}"
    n = h.diff(image_0, image_z)
    assert 0 <= n <= 2, f"image after Ctrl+Z differs from the start ({n})"
    image_y, cy, zy = count(lambda: h.key(Qt.Key_Y, Qt.ControlModifier))
    assert core.objects[oid].geo is geo1
    assert zy == {"net": 0, "gitter": 0}, f"Ctrl+Y computed: {zy}"
    assert cy["strich_objekte"] == 1 and 0 < cy["strich_upload"] <= lines and cy["flaechen_neu"] == len(touched), f"Strg+Y: {cy}"
    n = h.diff(image_1, image_y)
    assert 0 <= n <= 2, f"image after Ctrl+Y differs ({n})"

    # partial rebuild = full rebuild
    _display_forget(v)
    image_full, cv, _ = count(lambda: None)
    assert cv["strich_objekte"] == n_objects and cv["flaechen_neu"] >= len(fl0), f"voller Neubau: {cv}"
    n = h.diff(image_y, image_full)
    assert 0 <= n <= 2, f"image after partial rebuild differs from the full rebuild ({n})"
    return (f"1 of {n_objects} objects, {c['strich_upload']} strokes, {len(touched)} of {len(fl0)} surfaces; "
            f"undo/redo without computing; partial = full")


def test_r_cleanup(h: H):
    """Wave 3b: cleanup through the core (core/cleanup.py) – without selected points: with selected lines (edges)
    close ends are welded and close ends set onto lines (Ctrl+Shift+F), with Ctrl+F merged afterwards;
    "Crossings" joins crossing lines. ONE undo step per command."""
    from sketch_machine.core import draw
    h.new_scene()
    sc, v = h.sc, h.v
    core = sc.core
    h.draw_mode()
    v.ws.magnet = False  # (the gaps are meant to stay when drawing)
    plane = read.drawing_plane(core.objects[sc.active_plane])
    u, w, m = plane.axis_u, plane.axis_v, plane.origin
    h.frame([m - 3 * u - 3 * w, m + 3 * u + 3 * w], back=plane.normal + 0.25 * u + 0.2 * w)
    P = lambda a, b: m + a * u + b * w
    h.stroke_world([P(-2, 0), P(-1, 0.01), P(0, 0)])
    h.stroke_world([P(0.04, 0.0), P(1, 0.01), P(2, 0)])  # straight continuation with a gap
    h.stroke_world([P(-1, -1), P(-1, -0.5), P(-1, -0.06)])  # ends just before the first line (T)
    o = next(q for q in core.objects.values() if q.kind == "lines")
    assert len(o.geo.lines) == 3 and draw.topology(o.geo)["shared"] == 0, "the strokes already joined"
    v.ws.cleanup_global, v.ws.cleanup_dist = False, 0.25
    h.edit_mode("edge")
    v.selection, v.edge_selection, v.point_selection, v.seg_selection = [], [("line", o.id, ln.id) for ln in o.geo.lines], [], []
    v._changed()
    steps = len(core._undo)
    v.weld()
    o = core.objects[o.id]
    o.geo.check(strict=True)
    t = draw.topology(o.geo)
    assert t["shared"] == 2 and len(core._undo) == steps + 1 and not core._open, f"weld: {t}"
    a, b, c = o.geo.lines
    assert a.idx[-1] == b.idx[0], "the gap is not closed"
    assert int(c.idx[-1]) in set(a.idx.tolist()), "the end is not set onto the line"
    # Ctrl+F: weld and merge – the straight continuation becomes one line
    h.key(Qt.Key_Z, Qt.ControlModifier)
    v.edge_selection = [("line", o.id, ln.id) for ln in core.objects[o.id].geo.lines]
    v.cleanup()
    o = core.objects[o.id]
    o.geo.check(strict=True)
    assert len(o.geo.lines) == 2 and len(core._undo) == steps + 1, "Ctrl+F: not merged"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert len(core.objects[o.id].geo.lines) == 3 and draw.topology(core.objects[o.id].geo)["shared"] == 0
    # Crossings: a stroke across the first line
    h.draw_mode()
    h.stroke_world([P(-1.5, -0.8), P(-1.5, 0), P(-1.5, 0.8)])
    o = core.objects[o.id]  # (crossings on the same plane are already joined by drawing; here: runs, writes nothing wrong)
    h.edit_mode("edge")
    v.edge_selection = [("line", o.id, ln.id) for ln in o.geo.lines]
    v.run_cleanup("crossings")
    o = core.objects[o.id]
    assert draw.topology(o.geo)["shared"] >= 1, "crossings: no shared point"
    # without selection and without "Global": nothing
    v.edge_selection = []
    prior = len(core._undo)
    v.weld()
    assert len(core._undo) == prior
    h.draw_mode()
    return "gap, T joint, merge, crossings; one undo step each"


def test_s_delete_connects_two_ends(h: H):
    """Wave 3b: Del in point mode on a point where exactly two line ends hang makes ONE line of both
    (as in the old program) – one undo step, Ctrl+Z brings both back."""
    h.new_scene()
    sc, v = h.sc, h.v
    core = sc.core
    h.draw_mode()
    v.ws.magnet = True
    plane = read.drawing_plane(core.objects[sc.active_plane])
    u, w, m = plane.axis_u, plane.axis_v, plane.origin
    h.frame([m - 3 * u - 3 * w, m + 3 * u + 3 * w], back=plane.normal + 0.25 * u + 0.2 * w)
    P = lambda a, b: m + a * u + b * w
    h.stroke_world([P(-2, 0), P(-1, 0.5), P(0, 0)])
    o = next(q for q in core.objects.values() if q.kind == "lines")
    end = o.world()[o.geo.lines[0].idx[-1]]
    h.stroke_world([end + 0.02 * u, P(1, -0.5), P(2, 0)])
    o = core.objects[o.id]
    a, b = o.geo.lines
    assert a.idx[-1] == b.idx[0], "the strokes share no point"
    shape = np.vstack([o.geo.points(a), o.geo.points(b)[1:]])
    steps = len(core._undo)
    _select(h, "point", point_selection=[("pt", o.id, a.id, len(a.idx) - 1)])
    h.key(Qt.Key_Delete)
    o = core.objects[o.id]
    assert len(o.geo.lines) == 1 and len(core._undo) == steps + 1, "not one line in one step"
    assert np.array_equal(o.geo.points(o.geo.lines[0]), shape), "the shape changed"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert len(core.objects[o.id].geo.lines) == 2
    # Shift+Del: the same two ends – one line that runs anew between the neighbors; Ctrl+Del: the piece at the point away
    o = core.objects[o.id]
    a = o.geo.lines[0]
    _select(h, "point", point_selection=[("pt", o.id, a.id, len(a.idx) - 1)])
    h.key(Qt.Key_Delete, Qt.ShiftModifier)
    o = core.objects[o.id]
    assert len(o.geo.lines) == 1 and len(o.geo.lines[0].idx) == len(shape), "Shift+Del: not one line"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    o = core.objects[o.id]
    a = o.geo.lines[0]
    _select(h, "point", point_selection=[("pt", o.id, a.id, len(a.idx) - 1)])
    h.key(Qt.Key_Delete, Qt.ControlModifier)
    o = core.objects[o.id]
    o.geo.check()
    assert len(core._undo) == steps + 1 and sum(len(x.idx) for x in o.geo.lines) < len(shape) + 1, "Ctrl+Del: nothing deleted"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    h.draw_mode()
    return "two ends -> one line (Del, Shift+Del), Ctrl+Del, undo"


def test_t_paint_and_erase(h: H):
    """Wave 3b: painting (S) writes paint strokes into the object's paint layer (core/painting.py) – on the drawing plane with
    its own points, on a surface of the object only with its location on it; the eraser (D) cuts lines and
    paint strokes in the core. ONE undo step per drag."""
    h.new_scene()
    sc, v = h.sc, h.v
    core = sc.core
    h.draw_mode()
    plane = read.drawing_plane(core.objects[sc.active_plane])
    u, w, m = plane.axis_u, plane.axis_v, plane.origin
    h.frame([m - 3 * u - 3 * w, m + 3 * u + 3 * w], back=plane.normal + 0.25 * u + 0.2 * w)
    P = lambda a, b: m + a * u + b * w
    h.stroke_world([P(-2, 0), P(0, 0.01), P(2, 0)])  # a line
    h.key(Qt.Key_S)  # Malen an
    assert v._painting()
    h.stroke_world([P(-2, 1), P(0, 1.01), P(2, 1)])
    o = next(q for q in core.objects.values() if q.kind == "lines")
    assert len(o.geo.lines) == 1 and len(o.paint) == 1 and len(core._undo) == 2, "the paint stroke is not in the paint layer"
    st = o.paint[0]
    assert st.on_surface is None and st.data.get("plane") == plane.id and st.data.get("normals") is not None
    assert np.allclose((o.transform.world(st.points) - m) @ plane.normal, 0, atol=1e-9)
    assert any(read.is_paint(t) for t in read.parts(core.objects[o.id])), "the paint stroke has no shape"
    h.key(Qt.Key_S)  # Malen aus
    # eraser across line and paint stroke
    h.key(Qt.Key_D)
    assert v.erase_mode
    steps = len(core._undo)
    h.stroke_world([P(0, -0.6), P(0, 0.5), P(0, 1.6)])
    o = core.objects[o.id]
    o.geo.check()
    assert len(o.geo.lines) == 2 and len(o.paint) == 2, f"not erased into pieces: {len(o.geo.lines)} lines, {len(o.paint)} paint strokes"
    assert len(core._undo) == steps + 1 and not core._open, "the erase drag is not ONE undo step"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    o = core.objects[o.id]
    assert len(o.geo.lines) == 1 and len(o.paint) == 1
    h.key(Qt.Key_A)
    # free mode (Q): a stroke started on the line ends up as a line in the core; multi mode (B) switches without a message
    lines = len(core.objects[o.id].geo.lines)
    h.key(Qt.Key_Q)
    assert v.free_draw
    start = core.objects[o.id].world()[core.objects[o.id].geo.lines[0].idx[3]]
    h.stroke_world([start, start + 0.5 * w, start + 1.0 * w + 0.3 * u])
    h.key(Qt.Key_Q)
    assert len(core.objects[o.id].geo.lines) == lines + 1, "free mode: no stroke in the core"
    v.ws.notice = None
    h.key(Qt.Key_B)
    assert v.multi_mode
    h.key(Qt.Key_B)
    # painting on a surface: bound, in the surface's object
    sc = _open_scene(h, "net_multi_v002")
    core, v = sc.core, h.v
    h.draw_mode()
    so, s, net = _largest_surface(core)
    v._activate(s.id)
    v._changed()
    h.grab()
    v.ws.paint_mode = False
    h.key(Qt.Key_S)
    a, b = _stroke_on(h, s, net)
    before = len(core.objects[so.id].paint)
    h.stroke([a, a + (b - a) * 0.5 + QPointF(0, 6), b])
    o = core.objects[so.id]
    assert len(o.paint) == before + 1 and len(core._undo) == 1
    new = o.paint[-1]
    assert new.on_surface is not None and new.on_surface[0] == s.id, "the paint stroke on the surface is not bound to it"
    h.key(Qt.Key_S)
    _save_open(h, "malen")
    return "paint stroke on plane and surface, eraser over line and paint, undo"



def test_u_calm_normals_only_with_light_steps(h: H):
    """The heavily smoothed normals (light with light steps) are computed by the renderer only when this light is on; when
    it is switched on, every surface gets them – the image is the same as after a full rebuild."""
    from sketch_machine.render import surfaces as render_surfaces
    sc = _open_scene(h, "watering_can")
    v, core = h.v, sc.core
    called = []
    old = render_surfaces._calm_normals
    render_surfaces._calm_normals = lambda verts, tris: called.append(1) or old(verts, tris)
    try:
        _display_forget(v)
        v.set_light(True)
        h.grab()
        assert not called, "light without light steps: no smoothed normals"
        core.write(0, settings={**model.raw(core.objects[0].settings), "light_bands": 3})
        core.step()
        v._changed()
        levels = h.grab()
        assert called, "light steps: the smoothed normals are computed"
        _display_forget(v)
        n = h.diff(levels, h.grab())
        assert 0 <= n <= TOLERANCE, f"light steps switched on: different image than after a full rebuild ({n})"
    finally:
        render_surfaces._calm_normals = old
        v.set_light(False)
    return f"{len(called)} surfaces with smoothed normals only with light steps"
