"""Outliner on the core (PLAN_2, package 4b): it reads objects, hierarchy, visibility and names from the core scene and
touches after a write only the rows concerned. Every row permanently belongs to an id – across
writes, undo and redo it is the same object; it is deleted only with its object. Renaming, eye and
reparenting write through Scene.write (core/hierarchy.py)."""
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTreeWidgetItemIterator

from tests.harness import H, SCENES
from sketch_machine import counters
from sketch_machine.core import file, model
from sketch_machine.outliner import COLOR_ROLE, EYE, ID_ROLE, INFO


def _open_scene(h: H, name):
    h.w.viewport.scene.dirty = False
    scene, _data = file.open_scene(os.path.join(SCENES, f"{name}.mule"))
    h.v.set_scene(scene)
    h.v._changed()
    h.pump(0.05)
    return h.sc


def _rows(out):
    """{id: row} – as the tree shows it."""
    res, it = {}, QTreeWidgetItemIterator(out)
    while it.value() is not None:
        k = it.value().data(0, ID_ROLE)
        if k is not None:
            assert k not in res, f"id {k} has two rows"
            res[k] = it.value()
        it += 1
    return res


def _null(core, ids, name="Gruppe", **settings):
    nid = core.new_id()
    core.write(nid, kind="null", name=name, settings={"kind": "null", **settings})
    for i in ids:
        core.write(i, parent=nid)
    core.step()
    return nid


def _after(h: H, write):
    """Run write(), follow up the outliner -> (filled rows, new rows)."""
    with counters.measure() as got:
        write()
        h.v._changed()
        h.w.outliner.rebuild()
    return got["outliner_zeilen"], got["outliner_neu"]


def test_a_rows_from_the_core(h: H):
    """Every line object, every plane and every surface of the core has exactly one row – surfaces under their object."""
    sc = _open_scene(h, "watering_can")
    core, out = sc.core, h.w.outliner
    z = _rows(out)
    expected = {o.id for o in core.objects.values() if o.kind in ("lines", "plane", "null", "mesh")} | \
        {f.id for o in core.objects.values() for f in o.surfaces}
    assert set(z) == expected, (sorted(set(z) ^ expected))
    for o in core.objects.values():
        for f in o.surfaces:
            if not model.helper_surface(f):
                assert z[f.id].parent() is z[o.id], "surface is under its object"
                assert z[f.id].text(0) == f.name
        if o.kind == "lines":
            assert z[o.id].text(0) == o.name and z[o.id].parent() is out.strokes_root
    return f"{len(z)} rows"


def test_b_write_grabs_only_affected_at(h: H):
    """Renaming refills exactly one row, hiding a null only it and what stands under it, a drag at the
    transform none – and no row is created anew."""
    sc = _open_scene(h, "watering_can")
    core, v, out = sc.core, h.v, h.w.outliner
    st = [o for o in core.objects.values() if o.kind == "lines"]
    nid = _null(core, [st[0].id, st[1].id])
    v._changed()
    out.rebuild()
    z0 = _rows(out)
    n_rows = len(z0)
    filled, new = _after(h, lambda: v.rename(st[2].id, "Zzz umbenannt"))
    assert (filled, new) == (1, 0), (filled, new)
    assert z0[st[2].id].text(0) == "Zzz umbenannt" and core.objects[st[2].id].name == "Zzz umbenannt"
    under = 2 + sum(len(core.objects[i].surfaces) for i in (st[0].id, st[1].id))
    filled, new = _after(h, lambda: v.set_hidden(nid, True))
    assert new == 0 and filled == 1 + under, (filled, under)
    assert not core.objects[nid].visible
    assert z0[st[0].id].foreground(0).color().getRgb()[:3] == (140, 140, 140), "under hidden null: pale"

    def drag():
        o = core.objects[st[3].id]
        core.write(o.id, transform=model.Transform(o.transform.a, o.transform.t + 1.0))
        core.step()
    filled, new = _after(h, drag)
    assert (filled, new) == (0, 0), (filled, new)
    assert len(_rows(out)) == n_rows
    return f"rename 1 row, hide null {1 + under}, transform 0"


def test_c_rows_stay_over_undo(h: H):
    """Across write, undo and redo every row stays the same object; deleting removes only the rows of the object,
    undo creates them again (only them)."""
    sc = _open_scene(h, "watering_can")
    core, v, out = sc.core, h.v, h.w.outliner
    st = [o for o in core.objects.values() if o.kind == "lines"]
    z0 = _rows(out)
    v.rename(st[0].id, "Neu")
    v.set_hidden(st[1].id, True)
    fl = st[2].surfaces[0]
    v.set_hidden(fl.id, True)
    out.rebuild()
    for _ in range(3):
        v.undo()
        out.rebuild()
    assert core.objects[st[0].id].name == st[0].name and core.objects[st[1].id].visible
    z1 = _rows(out)
    assert z1.keys() == z0.keys() and all(z1[k] is z0[k] for k in z0), "after undo: the same rows"
    for _ in range(3):
        v.redo()
        out.rebuild()
    z2 = _rows(out)
    assert all(z2[k] is z0[k] for k in z0) and z2[st[0].id].text(0) == "Neu"
    gone = {st[3].id} | {f.id for f in st[3].surfaces}
    filled, new = _after(h, lambda: v.delete_objects([st[3].id]))
    z3 = _rows(out)
    assert set(z0) - set(z3) == gone and all(z3[k] is z0[k] for k in z3), "deleting: only the rows of the object"
    filled, new = _after(h, v.undo)
    assert new == len(gone), (new, len(gone))
    z4 = _rows(out)
    assert z4.keys() == z0.keys() and all(z4[k] is z0[k] for k in z0 if k not in gone)
    return f"{len(z0)} rows the same over 3× undo/redo; delete/undo: {len(gone)} rows"


def test_d_reparent_rename_eye(h: H):
    """Reparenting (as when dragging), eye in the row, renaming in the editor: all in the core, one undo step each; the
    row moves along (sorted by name), the number at the null is right, the colour inherits."""
    sc = _open_scene(h, "watering_can")
    core, v, out = sc.core, h.v, h.w.outliner
    st = [o for o in core.objects.values() if o.kind == "lines"]
    nid = _null(core, [st[0].id], color=(200, 90, 80))
    v._changed()
    out.rebuild()
    z = _rows(out)
    row = z[st[1].id]
    v.set_parent([st[1].id], nid)
    out.rebuild()
    assert core.objects[st[1].id].parent == nid and row.parent() is z[nid] and _rows(out)[st[1].id] is row
    assert z[nid].text(INFO) == "Null · 2", z[nid].text(INFO)
    assert row.data(0, COLOR_ROLE).getRgb()[:3] == (200, 90, 80), "colour of the null applies beneath it"
    names = [z[nid].child(i).text(0) for i in range(z[nid].childCount()) if z[nid].child(i).data(0, ID_ROLE)]
    assert names == sorted(names, key=__import__("sketch_machine.outliner", fromlist=["x"]).natural_key)
    v.set_parent([nid], nid)  # (no cycle)
    v.set_parent([st[1].id], None)
    out.rebuild()
    assert core.objects[st[1].id].parent is None and row.parent() is out.strokes_root
    v.undo()
    out.rebuild()
    assert core.objects[st[1].id].parent == nid and row.parent() is z[nid], "reparenting is an undo step"
    # eye with the mouse
    rect = out.visualItemRect(row)
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    out.scrollToItem(row)
    out.horizontalScrollBar().setValue(out.horizontalScrollBar().maximum())  # (the eye is at the far right)
    h.pump(0.02)
    rect = out.visualItemRect(row)
    QTest.mouseClick(out.viewport(), Qt.LeftButton, Qt.NoModifier,
                     QPoint(out.columnViewportPosition(EYE) + out.columnWidth(EYE) // 2, rect.center().y()))
    h.pump(0.05)
    assert not core.objects[st[1].id].visible and _rows(out)[st[1].id] is row
    # rename in the editor
    out.setCurrentItem(row)
    out.editItem(row, 0)
    h.pump(0.02)
    from PySide6.QtWidgets import QApplication
    ed = QApplication.focusWidget()
    ed.selectAll()
    QTest.keyClicks(ed, "Aaa erstes")
    QTest.keyClick(ed, Qt.Key_Return)
    h.pump(0.05)
    assert core.objects[st[1].id].name == "Aaa erstes" and _rows(out)[st[1].id] is row
    assert z[nid].child(0).data(0, ID_ROLE) == st[1].id, "after renaming in its place (sorted)"
    return "reparenting, eye, renaming at the core"


def test_e_surface_rename_computes_no_shape(h: H):
    """Renaming or hiding a surface replaces its record, but computes no shape (the same inputs:
    model.same_inputs) – the display's net stays the same."""
    sc = _open_scene(h, "watering_can")
    core, v = sc.core, h.v
    o = next(o for o in core.objects.values() if o.surfaces)
    fl = o.surfaces[0]
    e = model.result(fl, o.geo)
    h.grab()
    z = model.COUNTER["gitter"]
    v.rename(fl.id, "Fläche neu")
    v.set_hidden(fl.id, True)
    v.set_hidden(fl.id, False)
    h.grab()
    o = core.objects[o.id]
    assert o.surfaces[0].name == "Fläche neu" and o.surfaces[0] is not fl
    assert model.COUNTER["gitter"] == z and model.result(o.surfaces[0], o.geo) is e, "no shape computed"
    return "rename/hide: 0 shapes"
