"""Paint mode: dead, flat-lying strokes – newest on top, not selectable or editable, erasable, they stick."""
import os

import numpy as np

from sketch_machine.core import move, file, read, model
from tests import core_build as ka
from tests.harness import H, OUT, Qt


def _paint(h):
    """The painting strokes of the scene as core_build.Ref."""
    from sketch_machine.core import read
    return [c for c in h.curves() if read.is_paint(c.line)]


def _paint_cross(h: H):
    from sketch_machine.core import read
    h.v._activate(read.planes(h.sc.core)[0].id)
    h.camera([0, 0, 0], 9, [0, 0.8, 0.6])
    h.v.ws.pen_world = 0.35
    h.key(Qt.Key_S)
    assert h.v.ws.paint_mode and h.w.paint_mode_action.isChecked()
    h.v.set_draw_tool("brush")
    h.v.set_paint_color((0.85, 0.2, 0.1))
    h.stroke_world([[x, 0, 0.3 * np.sin(x)] for x in np.linspace(-3, 3, 30)])
    h.v.set_paint_color((0.15, 0.35, 0.85))
    h.stroke_world([[1.0 + 0.2 * np.sin(z * 2), 0, z] for z in np.linspace(-2.5, 2.5, 30)])  # crosses at x = 1
    return _paint(h)


def test_paint_strokes_flat_and_newest_on_top(h: H):
    from sketch_machine.core import read
    paint = _paint_cross(h)
    assert len(paint) == 2 and [read.order(c.line) for c in paint] == [1, 2]
    assert all(read.plane(c.line) == read.planes(h.sc.core)[0].id for c in paint)
    img = h.save_image("paint_kreuz.png")
    r, g, b = h.pixel(img, h.scr([1.0, 0.0, 0.3 * np.sin(1.0)]))  # away from the origin (the world axes lie there)
    assert b > r + 40, f"at the crossing the newer blue stroke is on top ({r}, {g}, {b})"


def test_paint_strokes_not_selectable_and_without_points(h: H):
    paint = _paint_cross(h)
    h.key(Qt.Key_S)
    h.edit_mode("edge")
    assert h.v._curve_under(h.scrf(paint[0].points[20]), 8)[0] is None
    from PySide6.QtCore import QRect
    from sketch_machine.core import read
    h.v.ws.component = "point"
    h.v._changed()
    found = h.v._points_in_rect(QRect(0, 0, h.v.width(), h.v.height()))
    assert not any(read.is_paint(read.line(h.sc.core, r[2])[1]) for r in found), "painting has no points"


def test_double_click_on_plane_selects_paint(h: H):
    paint = _paint_cross(h)
    h.edit_mode("face")  # (points and edges: the inside of a plane is empty space)
    h.v.set_planes_visible(True)
    h.v.select_loop(h.scrf([2.5, 0, 2.0]), "replace")
    from sketch_machine.core import read
    sel = [read.line(h.sc.core, r[2]) for r in h.v.edge_selection]
    assert sum(1 for hit in sel if hit is not None and read.is_paint(hit[1])) == len(paint)


def test_erasing_and_saving(h: H):
    paint = _paint_cross(h)
    n0 = sum(len(c.points) for c in paint)
    h.v.set_draw_tool("eraser")
    h.stroke_world([[x, 0, 0.0] for x in np.linspace(-1.6, -0.4, 8)])
    paint = _paint(h)
    assert sum(len(c.points) for c in paint) < n0 and {read.order(c.line) for c in paint} == {1, 2}
    path = os.path.join(OUT, "paint_rt.mule")
    h.save(path)
    core = file.open_scene(path)[0].core
    loaded = [s for o in read.line_objects(core) for s in o.paint]
    assert len(loaded) == len(paint), f"{len(loaded)} paint strokes loaded, {len(paint)} saved"
    assert {read.order(s) for s in loaded} == {1, 2} and all(read.plane(s) is not None for s in loaded)


def _surface(h, fid):
    return read.find(h.sc.core, fid)


def test_paint_follows_the_loft(h: H):
    """Painted on a loft (two cross sections: an open loft is a curve surface), the paint stroke lies on it and
    deforms with it when a cross section moves."""
    oid = ka.object(h)
    t = np.linspace(0, 1, 12)
    secs = [ka.line(h, oid, np.stack([t * 3 - 1.5, 0.5 * np.sin(t * np.pi), np.full_like(t, z)], axis=1)) for z in (0.0, 2.0)]
    ka.done(h)
    h.v.set_select_mode(True)
    h.v.ws.component = "edge"
    h.v.edge_selection = [("line", oid, i) for i in secs]
    h.v._pick_rank = {i: k for k, i in enumerate(secs)}
    h.v._track_pick_order = lambda: None
    lo = h.v.do_loft()
    del h.v._track_pick_order
    h.v.set_select_mode(False)
    h.v._activate(lo)
    verts = np.asarray(read.net_world(*_surface(h, lo))[0])
    h.frame(verts, back=[0.3, 0.8, 0.5])
    h.v.set_paint_mode(True)
    h.v.set_draw_tool("brush")
    q = h.scr(verts.mean(axis=0))
    from tests.harness import QPoint
    h.stroke([QPoint(q.x() - 50 + 5 * k, q.y()) for k in range(21)])
    pc = _paint(h)[-1]
    assert pc.line.on_surface is not None and pc.line.on_surface[0] == lo, "the paint stroke lies on the loft"
    before = pc.points.copy()
    core = h.sc.core
    core.write(oid, geo=move.lines_dragged(core.objects[oid].geo, [secs[1]], push=np.array([0.0, 0.6, 0.0])))
    ka.done(h)
    assert float(np.abs(pc.points - before).max()) > 1e-3, "paint stroke deforms with the loft"


def _patch_to_paint(h: H):
    """Curve surface from four border lines as the active drawing surface, paint mode on, camera in front.
    -> (object id, surface id, border line ids)"""
    h.new_scene()
    oid = ka.object(h)
    t = np.linspace(0, 1, 12)
    corners = [([-2, 0, 0], [2, 0, 0]), ([2, 0, 0], [2, 3, 0]), ([2, 3, 0], [-2, 3, 0]), ([-2, 3, 0], [-2, 0, 0])]
    lids = [ka.line(h, oid, np.array(a, float) + t[:, None] * (np.array(b, float) - np.array(a, float))) for a, b in corners]
    surf = ka.curve_surface(h, oid, lids)
    ka.done(h)
    h.v._activate(surf)
    h.camera([0, 1.5, 0], 8, [0, 0, 1])
    h.v.set_paint_mode(True)
    h.v.set_draw_tool("brush")
    return oid, surf, lids


def _do_paint(h: H, y):
    h.stroke_world([[x, y, 0] for x in np.linspace(-1, 1, 20)])
    return _paint(h)[-1]


def _bound(h, surf):
    """Ids of the paint strokes that lie on the surface."""
    o = _surface(h, surf)[0]
    return {s.id for s in o.paint if s.on_surface is not None and s.on_surface[0] == surf}


def test_paint_stroke_sticks_and_deforms_along(h: H):
    """A paint stroke is bound to its surface immediately when put down and follows it."""
    oid, surf, lids = _patch_to_paint(h)
    c = _do_paint(h, 1.5)
    assert c.id in _bound(h, surf), "bound right after putting down"
    before = c.points.copy()
    core = h.sc.core  # (as the user drags: whole edge line, the neighboring lines come along softly at the corners)
    core.write(oid, geo=move.lines_dragged(core.objects[oid].geo, [lids[2]], push=np.array([0.0, 0.0, 1.0])))
    ka.done(h)
    assert float(np.abs(c.points - before).max()) > 1e-3, "follows the deformed surface"


def _part(h, sid):
    return read.find_part(h.sc.core, sid)


def test_paint_stroke_undo_redo(h: H):
    """Every paint stroke is one undo step; redo brings it back unchanged, bound and as the newest stroke."""
    oid, surf, lids = _patch_to_paint(h)
    a, b = _do_paint(h, 1.0), _do_paint(h, 2.0)
    pa, pb = a.points.copy(), b.points.copy()
    h.v.undo()
    assert _part(h, b.id) is None and b.id not in _bound(h, surf) and _part(h, a.id) is not None
    h.v.redo()
    assert np.array_equal(b.points, pb) and b.id in _bound(h, surf)
    assert read.order(b.line) == 2, "stays the newest stroke"
    h.v.undo()
    h.v.undo()
    assert not _paint(h) and not _bound(h, surf)
    h.v.redo()
    assert np.array_equal(a.points, pa)
    assert _part(h, b.id) is None


def test_paint_stroke_undo_alternating_with_other_changes(h: H):
    """Paint strokes and other changes in one history: undo and redo find every paint stroke again."""
    from dataclasses import replace
    oid, surf, lids = _patch_to_paint(h)
    a = _do_paint(h, 1.0)
    pts = a.points.copy()
    core = h.sc.core
    o = core.objects[oid]
    core.write(oid, surfaces=tuple(replace(fl, name="Blatt") if fl.id == surf else fl for fl in o.surfaces))
    ka.done(h)
    b = _do_paint(h, 2.0)
    h.v.undo()  # b gone
    h.v.undo()  # the name back
    assert _part(h, a.id) is not None and _part(h, b.id) is None and _surface(h, surf)[1].name != "Blatt"
    h.v.undo()  # a gone
    assert not _paint(h)
    for _ in range(3):
        h.v.redo()
    assert np.array_equal(a.points, pts) and _part(h, b.id) is not None
    assert {a.id, b.id} <= _bound(h, surf) and _surface(h, surf)[1].name == "Blatt"


def test_paint_stroke_with_new_stroke_object_is_full_step(h: H):
    """If painting first creates a line object, undo must take that back too."""
    h.new_scene()
    h.v._activate(read.planes(h.sc.core)[0].id)
    h.camera([0, 0, 0], 9, [0, 0.8, 0.6])
    h.v.set_paint_mode(True)
    h.v.set_draw_tool("brush")
    assert not read.line_objects(h.sc.core)
    h.stroke_world([[x, 0, 0] for x in np.linspace(-2, 2, 20)])
    assert len(read.line_objects(h.sc.core)) == 1 and len(_paint(h)) == 1
    h.v.undo()
    assert not read.line_objects(h.sc.core)


def test_paint_stroke_does_not_rebuild_lists_and_outliner_needlessly(h: H):
    """Starting and moving do not rebuild the draw lists, the outliner builds no rows anew (it only refills the row
    of the object), its line count is right."""
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QTreeWidgetItemIterator
    from sketch_machine.outliner import ID_ROLE, INFO, Outliner
    _patch_to_paint(h)
    _do_paint(h, 1.0)
    h.v.repaint()
    h.grab()
    tree = h.w.findChild(Outliner)
    calls, rebuilt = [], []
    list_fn, rebuild_fn = type(h.v)._scene_stroke_list, Outliner._all_new
    type(h.v)._scene_stroke_list = lambda s: (calls.append(s._mode), list_fn(s))[1]
    Outliner._all_new = lambda s, core: (rebuilt.append(1), rebuild_fn(s, core))[1]
    try:
        h.pump(0.05)
        rebuilt.clear()
        from PySide6.QtOpenGLWidgets import QOpenGLWidget
        frame = lambda: QOpenGLWidget.grabFramebuffer(h.v)
        frame()
        calls.clear()
        pts = [h.scrf([x, 2.0, 0]) for x in np.linspace(-1, 1, 12)]
        QTest.mousePress(h.v, Qt.LeftButton, Qt.NoModifier, pts[0].toPoint())
        frame()
        for p in pts[1:]:
            h.move(QPointF(p), Qt.LeftButton)
            frame()
        assert not calls, f"lists rebuilt while drawing: {calls}"
        from sketch_machine import counters
        with counters.measure() as got:
            QTest.mouseRelease(h.v, Qt.LeftButton, Qt.NoModifier, pts[-1].toPoint())
            h.pump(0.05)
        assert not rebuilt and not got["outliner_neu"], "outliner rebuilt"
        frame()
        assert calls, "after putting down, the lists show the new stroke"
    finally:
        type(h.v)._scene_stroke_list, Outliner._all_new = list_fn, rebuild_fn
    stroke = h.sc.core.objects[h.sc.active_object]
    it = QTreeWidgetItemIterator(tree)
    while it.value() and it.value().data(0, ID_ROLE) != stroke.id:
        it += 1
    row = it.value()
    assert row.text(INFO).startswith(str(len(stroke.geo.lines))), "line count up to date"
    from sketch_machine.outliner import PAINT_ROLE
    paint = next(row.child(k) for k in range(row.childCount()) if row.child(k).data(0, PAINT_ROLE) == stroke.id)
    assert paint.text(INFO).startswith(str(len(stroke.paint))), "count of the paint strokes (own row „Malerei“) up to date"


def test_paint_on_mesh_read_flat_and_slightly_lifted(h: H):
    """On an imported mesh: paint lies flat on its surface (normal of the mesh, towards the side it was painted
    from – also with wrongly wound triangles) and slightly lifted."""
    from sketch_machine.geometry import Geometry
    from sketch_machine.core.painting import RAISE
    h.new_scene()
    v = np.array([[-3, 0.5, -3], [3, 0.5, -3], [3, 0.5, 3], [-3, 0.5, 3]], float)
    core = h.sc.core
    mesh = core.new_id()
    core.write(mesh, kind="mesh", name="Platte", geo=model.Geo(net=Geometry(v, np.array([[0, 1, 2], [0, 2, 3]]))),
                  settings={"path": ""})  # normal wound downwards
    ka.done(h)
    h.camera([0, 0.5, 0], 9, [0.1, 0.9, 0.4])
    h.v._activate(mesh)
    h.v.ws.pen_world = 0.1
    h.key(Qt.Key_S)
    h.v.set_draw_tool("brush")
    h.stroke_world([[x, 0.5, 0.3 * np.sin(x)] for x in np.linspace(-2, 2, 30)])
    h.key(Qt.Key_S)
    c = _paint(h)[0]
    s = c.line
    assert read.plane(s) == mesh
    lift = RAISE * float(np.mean(s.width))
    assert s.data.get("lift", 0) > 0 and abs(s.data["lift"] - lift) < 1e-9
    assert np.allclose(s.data["normals"], [0, 1, 0], atol=1e-6), "normal of the mesh, towards the camera"
    assert np.allclose(c.points[:, 1], 0.5 + lift, atol=1e-4), "just above the surface"


def _image_bytes(img):
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format_RGB888)
    return np.frombuffer(bytes(img.constBits()), np.uint8).reshape(img.height(), img.bytesPerLine())


def test_running_stroke_drawn_onto_the_kept_scene_is_the_whole_image(h: H):
    """While painting, an image that only the running stroke asks for (update_live) copies the kept image of the scene
    and draws just the stroke onto it (renderer: live_only) - pixel for pixel what a whole image gives: on a surface
    with other painting and lines, with light, with a stroke that grows (only its new points go up) and on a plane."""
    from PySide6.QtCore import QPointF
    from PySide6.QtTest import QTest
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    from sketch_machine import counters
    oid, surf, lids = _patch_to_paint(h)
    _do_paint(h, 1.0)
    for light in (False, True):
        h.v.set_light(light)
        h.grab()
        pts = [h.scrf([x, 1.8 + 0.4 * np.sin(3 * x), 0]) for x in np.linspace(-1.5, 1.5, 16)]
        h.move(QPointF(pts[0]))
        h.v.update_view()
        QOpenGLWidget.grabFramebuffer(h.v)  # (hovering: the image of the scene is kept)
        with counters.measure() as got:
            QTest.mousePress(h.v, Qt.LeftButton, Qt.NoModifier, pts[0].toPoint())
            touched = QOpenGLWidget.grabFramebuffer(h.v)
        assert got["bild_nur_strich"] == 1, "touching down draws onto the kept image"
        assert np.array_equal(_image_bytes(touched), _image_bytes(h.grab())), "touching down: image differs"
        compared = 0
        with counters.measure() as got:
            for k, p in enumerate(pts[1:]):
                h.move(QPointF(p), Qt.LeftButton)
                live = QOpenGLWidget.grabFramebuffer(h.v)  # (only update_live asked: the running stroke alone)
                if k % 5 == 4:
                    whole = h.grab()  # (grabFramebuffer of the viewport: a whole image)
                    assert np.array_equal(_image_bytes(live), _image_bytes(whole)), \
                        f"image of the running stroke differs from the whole image (move {k}, light {light})"
                    compared += 1
        QTest.mouseRelease(h.v, Qt.LeftButton, Qt.NoModifier, pts[-1].toPoint())
        h.pump(0.02)
        assert compared == 3 and got["bild_nur_strich"] >= 10, f"the running stroke alone: {got['bild_nur_strich']}"
        assert got["strich_live_anhang"] >= 10, "a growing stroke sends only its new points"
    h.v.set_light(False)
    # on a plane: also a line (pen, not painting)
    h.v._activate(read.planes(h.sc.core)[0].id)
    h.v.set_paint_mode(False)
    h.v.set_draw_tool("pen")
    h.camera([0, 0, 0], 9, [0, 0.8, 0.6])
    pts = [h.scrf([x, 0, 0.5 * np.cos(2 * x)]) for x in np.linspace(-2, 2, 12)]
    h.move(QPointF(pts[0]))
    QTest.mousePress(h.v, Qt.LeftButton, Qt.NoModifier, pts[0].toPoint())
    QOpenGLWidget.grabFramebuffer(h.v)
    for p in pts[1:]:
        h.move(QPointF(p), Qt.LeftButton)
    live = QOpenGLWidget.grabFramebuffer(h.v)
    assert np.array_equal(_image_bytes(live), _image_bytes(h.grab())), "line on a plane: image differs"
    QTest.mouseRelease(h.v, Qt.LeftButton, Qt.NoModifier, pts[-1].toPoint())
    h.pump(0.02)
