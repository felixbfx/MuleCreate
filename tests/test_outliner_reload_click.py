"""Reload symbol in the outliner and the Load Latest button of the Review rail: only a click on the symbol itself reads
again (not one anywhere in the info cell), its tooltip goes with the symbol, the button does not stay pressed and works
during a live review or while watching the live folder (then only the imports - the deliveries come in by themselves)."""
import os
import tempfile
import time

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from tests.harness import H
from tests.test_load_latest import _write
from tests.test_proxy import BOX, TRI


def _import(h):
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "thing.usda")
    _write(path, BOX)
    h.new_scene()
    top = h.v.import_mesh(path)
    h.pump(0.05)
    mesh = next(o for o in h.sc.core.objects.values() if o.kind == "mesh")
    return path, top, mesh


def _info_rect(tree, item):
    from sketch_machine.outliner import INFO
    return tree.visualRect(tree.indexFromItem(item, INFO))


def test_click_reads_again_only_on_the_symbol(h: H):
    from sketch_machine.outliner import BRIEF, INFO, MATERIAL, NAME, RELOAD_ROLE
    path, top, mesh = _import(h)
    core = h.sc.core
    tree = h.w.outliner
    tree.rebuild()
    item = tree._rows[top]
    assert item.data(INFO, RELOAD_ROLE) == "import"
    for col, width in ((NAME, 60), (MATERIAL, 20), (BRIEF, 20), (INFO, 110)):  # (the info cell in sight)
        tree.setColumnWidth(col, width)
    tree.horizontalScrollBar().setValue(0)
    tree.scrollToItem(item)
    h.pump(0.05)
    r = _info_rect(tree, item)
    assert r.width() >= 100 and 0 <= r.left() and r.right() < tree.viewport().width(), (r, tree.viewport().size())
    net = core.objects[mesh.id].geo.net
    time.sleep(0.05)
    _write(path, TRI)
    QTest.mouseClick(tree.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(r.right() - 10, r.center().y()))
    h.pump(0.05)
    assert core.objects[mesh.id].geo.net is net, \
        f"a click beside the symbol read the file again (cell {r.left()}..{r.right()}, clicked at {r.right() - 10})"
    QTest.mouseClick(tree.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(r.left() + 8, r.center().y()))
    h.pump(0.05)
    assert core.objects[mesh.id].geo.net.triangle_count == 1, "a click on the symbol reads again"


def test_tooltip_goes_with_the_symbol(h: H):
    from sketch_machine.outliner import INFO, RELOAD_ROLE
    from tests.test_proxy import _farm
    path, one, _mesh = _import(h)
    farm = h.v.import_mesh(_farm(os.path.dirname(path)))
    h.pump(0.05)
    tree = h.w.outliner
    tree.rebuild()
    assert tree._rows[one].toolTip(INFO), "the symbol has its tooltip"
    h.v.set_parent([one], farm)  # now inside the farm's import: no longer the topmost row of an import
    h.pump(0.05)
    tree.rebuild()
    item = tree._rows[one]
    assert not item.data(INFO, RELOAD_ROLE)
    assert item.toolTip(INFO) == "", f"tooltip without symbol: {item.toolTip(INFO)!r}"


def test_load_latest_button_does_not_stay_pressed(h: H):
    """Without a live folder nothing keeps loading: the button springs back at once - also while a gesture still holds
    the core and the imports wait for it."""
    from sketch_machine.core import hierarchy
    path, top, mesh = _import(h)
    core = h.sc.core
    b = h.w.load_new_button
    assert b.isEnabled()
    hierarchy.settings_set(core, mesh.id, probe=1)  # (a gesture's open step)
    try:
        time.sleep(0.05)
        _write(path, TRI)
        b.click()
        h.pump(0.1)
        assert not h.w.live.active, "the test needs a scene without a live folder"
        assert not b.isChecked(), "Load Latest stays pressed although nothing is loading"
    finally:
        core.discard()
    h.pump(0.1)
    assert core.objects[mesh.id].geo.net.triangle_count == 1, "read once the core is free"


def test_load_latest_button_works_while_watching(h: H):
    path, top, mesh = _import(h)
    core = h.sc.core
    live = h.w.live
    folder = tempfile.mkdtemp()
    live.watch(folder)
    try:
        h.pump(0.1)
        assert live.active and live.watching
        b = h.w.load_new_button
        assert b.isEnabled(), "Load Latest is greyed out while watching the live folder"
        time.sleep(0.05)
        _write(path, TRI)
        b.click()
        h.pump(0.1)
        assert core.objects[mesh.id].geo.net.triangle_count == 1, "the imports were not read again"
        assert live.active and live.watching, "watching goes on"
        assert not b.isChecked()
    finally:
        live.end()
        h.pump(0.1)


def test_a_click_without_mouse_position_is_no_reload(h: H):
    """The reload symbol is a place: a click handed in without a position (the program, not the hand) reads nothing."""
    from sketch_machine.outliner import INFO
    path, top, mesh = _import(h)
    core = h.sc.core
    tree = h.w.outliner
    tree.rebuild()
    net = core.objects[mesh.id].geo.net
    time.sleep(0.05)
    _write(path, TRI)
    tree._on_clicked(tree._rows[top], INFO)
    h.pump(0.05)
    assert core.objects[mesh.id].geo.net is net, "read again without a click on the symbol"
