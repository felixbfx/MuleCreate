"""Mesh block: from BLOCK_MIN imported meshes on, the renderer draws them in one pass (placement included, per
point the number of its part). The image, highlighting, hiding, moving and picking must stay exactly as per
mesh – notes and paint stay attached to the individual part."""
import numpy as np

from tests.harness import H
from sketch_machine.render import meshes as rmod  # (BLOCK_MIN lives in the mesh module of the renderer)
from sketch_machine.geometry import Geometry
from sketch_machine.core import model


def _box(size=0.4):
    s = size / 2
    v = np.array([[x, y, z] for x in (-s, s) for y in (0, 2 * s) for z in (-s, s)], float)
    f = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                  [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    return Geometry(v, f)


def _grid_scene(h: H, n=10):
    """n×n crates on the ground (more than BLOCK_MIN), each its own mesh object of the core with its own transform.
    -> [id]"""
    h.new_scene()
    geo = _box()
    core = h.sc.core
    ids = []
    for i in range(n):
        for j in range(n):
            mid = core.new_id()
            core.write(mid, kind="mesh", name=f"Kiste {i}-{j}", geo=model.Geo(net=geo), settings={"path": ""},
                          transform=model.Transform(np.eye(3), [i - n / 2, 0.0, j - n / 2]))
            ids.append(mid)
    core.step()
    h.v._changed()
    h.camera([0.0, 0.0, 0.0], 14, [0.3, 0.7, 0.6])
    return ids


def _location(h, mid):
    return np.array(h.sc.core.objects[mid].transform.t)


def _arr(img):
    img = img.convertToFormat(img.Format.Format_RGB32)
    raw = np.frombuffer(bytes(img.constBits()), np.uint8)
    return raw.reshape(img.height(), img.bytesPerLine())[:, :img.width() * 4].astype(int)


def _both(h: H):
    """(image with block, image per mesh)."""
    with_block = _arr(h.grab())
    assert h.v.renderer._block is not None, "from BLOCK_MIN meshes on there is a block"
    old = rmod.BLOCK_MIN
    rmod.BLOCK_MIN = 10 ** 9
    try:
        h.v.renderer._block_memo = None
        per_mesh = _arr(h.grab())
        assert h.v.renderer._block is None
    finally:
        rmod.BLOCK_MIN = old
        h.v.renderer._block_memo = None
    return with_block, per_mesh


def _same(a, b, label):
    d = np.abs(a - b).reshape(a.shape[0], -1, 4)[..., :3].max(axis=2)
    n = int((d > 2).sum())  # single edge pixels may differ (placement in the block already rounded in world coordinates)
    assert n <= d.size * 2e-4, f"{label}: block differs from drawing per mesh ({n} pixels)"


def test_block_image_as_per_mesh_also_hidden_moved_selected(h: H):
    meshes = _grid_scene(h)
    _same(*_both(h), "base image")
    core = h.sc.core
    core.write(meshes[3], visible=False)  # hidden: only the table, no rebuild
    core.step()
    h.v._changed()
    _same(*_both(h), "hidden")
    h.grab()
    block = h.v.renderer._block
    o = core.objects[meshes[17]]
    core.write(o.id, transform=o.transform.then(np.eye(3), np.array([0.0, 0.8, 0.0])))  # moved: only its matrix
    core.step()                                                                 # in the block table
    h.v._changed()
    with_block = _arr(h.grab())
    assert h.v.renderer._block is block, "a moved part does not rebuild the block"
    entry = h.v._mesh_entry(core.objects[meshes[17]])
    k = block.current(entry)
    assert k is not None and block.meshes[k] is entry, "a moved part stays in the block"
    assert np.allclose(block.rows()[k, 3:6], np.asarray(entry.xform)[:3]), "its placement is in the table"
    _same(*_both(h), "moved")
    h.v.selection = [meshes[40]]  # selected: different tint from the table
    h.v.ws.select_mode = True
    h.v._changed()
    _same(*_both(h), "moved and selected")
    assert not np.array_equal(with_block, _arr(h.grab())), "selection is visible"


def test_placement_change_builds_and_uploads_no_geometry(h: H):
    """A pure placement change (all meshes moved at once, undo, redo) changes only the matrices in the block table:
    no block rebuilt, no buffer per mesh - the cost does not depend on the triangle count. Image and picking follow."""
    from sketch_machine import counters
    meshes = _grid_scene(h)
    h.grab()
    r = h.v.renderer
    block, built, bufs = r._block, counters.C["block_neu"], set(r._meshes)
    core = h.sc.core
    shift = np.array([0.3, 0.5, -0.2])
    for m in meshes:
        o = core.objects[m]
        core.write(m, transform=o.transform.then(np.eye(3), shift))
    core.step()
    h.v._changed()
    h.grab()
    assert r._block is block and counters.C["block_neu"] == built, "a placement change rebuilds no block"
    _same(*_both(h), "all moved")  # (draws once per mesh for comparison: the block is built anew)
    h.grab()
    block, built, bufs = r._block, counters.C["block_neu"], set(r._meshes)
    m = meshes[55]
    top = _location(h, m) + [0.0, 0.4, 0.0]
    hit, point, _ = h.v._mesh_under(h.scrf(top))
    assert hit == m and np.allclose(point, top, atol=0.03), (hit, point, top)
    core.undo()
    h.v._changed()
    h.grab()
    core.redo()
    h.v._changed()
    h.grab()
    assert r._block is block and counters.C["block_neu"] == built, "a placement change rebuilds no block"
    assert set(r._meshes) <= bufs, "a placement change uploads no mesh one by one"


def test_gizmo_drag_shows_the_mesh_where_it_stands(h: H):
    """In a gizmo drag of a whole mesh (and of a group of meshes) every frame shows it where the core has it - also
    without the image being rebuilt from scratch (the app paints after update_transform, not after a grab)."""
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    from tests.harness import Qt
    meshes = _grid_scene(h)
    v, core = h.v, h.sc.core
    nid = core.new_id()
    core.write(nid, kind="null", name="Gruppe", transform=model.Transform(np.eye(3), [0.0, 0.0, 0.0]))
    for m in meshes[:30]:
        core.write(m, parent=nid)
    core.step()
    h.edit_mode("edge")

    def send(kind, pos, buttons):
        h.app.sendEvent(v, QMouseEvent(kind, pos, pos, Qt.LeftButton if kind != QEvent.MouseMove else Qt.NoButton,
                                       buttons, Qt.NoModifier))

    for choice in ([meshes[55]], [nid]):
        v.selection = choice
        v.gizmo.tool = "translate"
        v._changed()
        h.grab()
        target = v.transform_target
        pivot = np.asarray(target.pivot(), float)
        start = None
        for axis in v.gizmo.axes(target).T:
            for f in (0.5, 0.7, 0.9):
                p = v.gizmo._screen(pivot + axis * v.gizmo._length(pivot) * f)
                q = p if isinstance(p, QPointF) else QPointF(float(p[0]), float(p[1]))
                if start is None and v.gizmo.hit(q, target) is not None:
                    start = q
        assert start is not None
        send(QEvent.MouseButtonPress, start, Qt.LeftButton)
        QOpenGLWidget.grabFramebuffer(v)
        for i in range(3):
            send(QEvent.MouseMove, QPointF(start.x() + 25 * (i + 1), start.y() - 15 * (i + 1)), Qt.LeftButton)
            painted = _arr(QOpenGLWidget.grabFramebuffer(v))  # as the app paints in the drag
            truth = _arr(h.grab())  # (grab: lists from scratch)
            _same(painted, truth, f"drag frame {i} of {choice}")
        send(QEvent.MouseButtonRelease, QPointF(start.x() + 75, start.y() - 45), Qt.NoButton)
        h.grab()
        h.key(Qt.Key_Z, Qt.ControlModifier)


def test_block_picking_hits_the_individual_part(h: H):
    meshes = _grid_scene(h)
    h.grab()
    assert h.v.renderer._block is not None
    for m in (meshes[0], meshes[55], meshes[99]):
        top = _location(h, m) + [0.0, 0.4, 0.0]  # middle of the lid
        hit, point, _ = h.v._mesh_under(h.scrf(top))
        assert hit == m, (m, hit)
        assert np.allclose(point, top, atol=0.03), point


def test_block_with_light_and_color_id(h: H):
    """Light mode (shadow map from the block) as per mesh; the brief's color ID names the individual mesh per pixel,
    even if it is drawn in the block."""
    meshes = _grid_scene(h)
    h.v.ws.light_on = True
    try:
        h.v._changed()
        _same(*_both(h), "light")
    finally:
        h.v.ws.light_on = False
    h.grab()
    assert h.v.renderer._block is not None
    img, ids = h.v.clean_image(ids=True)
    m = meshes[55]
    top = h.scrf(_location(h, m) + [0.0, 0.4, 0.0])
    hh, ww = ids.shape
    x, y = int(top.x() * ww / h.v.width()), int(top.y() * hh / h.v.height())  # row 0 on top
    assert int(round(float(ids[y, x]))) == m, (ids[y, x], m)
