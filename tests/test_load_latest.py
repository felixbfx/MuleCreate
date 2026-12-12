"""Load Latest (top bar, Felix 10.12.): every imported file that changed on disk is read again - no undo step; an
unchanged file is not touched."""
import os
import tempfile
import time

from tests.harness import H
from tests.test_proxy import BOX, TRI, _mesh


def _write(path, shape):
    """As another program writes it: a new file put in place (USD here still holds the old layer)."""
    from pxr import Usd, UsdGeom
    tmp = path + f".{time.time_ns()}.usda"
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
    _mesh(stage, "/thing", shape)
    stage.GetRootLayer().Export(tmp)
    os.replace(tmp, path)


def click_reload_symbol(h, item):
    """A real mouse click on the reload symbol of an outliner row (the icon at the left of the info cell) - the info
    cell brought into sight first (the outliner of the test window is narrow)."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from sketch_machine.outliner import BRIEF, INFO, MATERIAL, NAME
    tree = h.w.outliner
    for col, width in ((NAME, 60), (MATERIAL, 20), (BRIEF, 20), (INFO, 110)):
        tree.setColumnWidth(col, width)
    tree.horizontalScrollBar().setValue(0)
    tree.scrollToItem(item)
    h.pump(0.02)
    r = tree.visualRect(tree.indexFromItem(item, INFO))
    assert 0 <= r.left() and r.right() < tree.viewport().width(), (r, tree.viewport().size())
    QTest.mouseClick(tree.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(r.left() + 8, r.center().y()))
    return r


def test_changed_file_is_read_again(h: H):
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "thing.usda")
    _write(path, BOX)
    h.new_scene()
    top = h.v.import_mesh(path)
    core = h.sc.core
    mesh = next(o for o in core.objects.values() if o.kind == "mesh")
    assert mesh.geo.net.triangle_count == 12
    steps = len(core._undo) if hasattr(core, "_undo") else None
    net = mesh.geo.net
    h.w.load_latest()
    h.pump(0.05)
    assert core.objects[mesh.id].geo.net is net, "unchanged file: not read again"
    time.sleep(0.05)
    _write(path, TRI)
    os.utime(path, None)
    from sketch_machine import refresh, geometry
    probe = (refresh.changed(core, h.sc.basis), getattr(core.objects[mesh.id].geo.net, "stamp", None),
             geometry.file_stamp(path), core.objects[mesh.id].settings)
    h.w.load_latest()
    h.pump(0.05)
    assert core.objects[mesh.id].geo.net.triangle_count == 1, (core.objects[mesh.id].geo.net.triangle_count, probe)
    if steps is not None:
        assert len(core._undo) == steps, "reading again is no undo step"
    _ = top


def test_reload_symbol_in_the_outliner(h: H):
    """The topmost row of an import has the reload symbol; a click reads only that import again."""
    from tests.test_proxy import _farm
    from sketch_machine.outliner import INFO, RELOAD_ROLE
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "thing.usda")
    _write(path, BOX)
    h.new_scene()
    one = h.v.import_mesh(path)
    farm = h.v.import_mesh(_farm(folder))
    h.pump(0.05)
    tree = h.w.outliner
    rows = {k: it for k, it in tree._rows.items()}
    marked = {tree._wo[k][0]: it.data(INFO, RELOAD_ROLE) for k, it in rows.items() if it.data(INFO, RELOAD_ROLE)}
    assert marked == {one: "import", farm: "import"}, marked
    core = h.sc.core
    net = core.objects[one].geo.net
    time.sleep(0.05)
    _write(path, TRI)
    item = next(it for k, it in rows.items() if tree._wo[k][0] == farm)
    click_reload_symbol(h, item)
    h.pump(0.05)
    assert core.objects[one].geo.net is net, "the farm's symbol reads only the farm"
    item = next(it for k, it in rows.items() if tree._wo[k][0] == one)
    click_reload_symbol(h, item)
    h.pump(0.05)
    assert core.objects[one].geo.net.triangle_count == 1
