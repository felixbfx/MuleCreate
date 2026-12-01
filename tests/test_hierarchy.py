"""Null objects and hierarchy: grouping, moving along, axis mode, saving/loading, undo, deleting/dissolving,
hiding, copying, outliner. On the core (wave 3c): built through tests/core_build.py, read at the core."""
import os
import tempfile

import numpy as np

from tests import core_build as ka
from tests.harness import H, Qt, line
from sketch_machine.core import file, model


def _two_strokes(h):
    a = ka.object(h)
    ka.line(h, a, line([1, 0, 0], [2, 0, 0]))
    b = ka.object(h, parent=None)
    ka.line(h, b, line([1, 0, 1], [2, 1, 1]))
    ka.done(h)
    return a, b


def _edit(h, ids):
    h.edit_mode("edge")
    h.v.set_selection(ids)


def _k(h):
    return h.sc.core


def test_group_under_null(h: H):
    a, b = _two_strokes(h)
    _edit(h, [a, b])
    h.key(Qt.Key_G, Qt.AltModifier)
    core = _k(h)
    nid = ka.kinds(h, "null")[-1]
    null = core.objects[nid]
    assert null.settings["kind"] == "null" and core.objects[a].parent == nid and core.objects[b].parent == nid
    assert np.allclose(null.transform.t, [1.5, 0.5, 0.5]), f"null in the middle of the selection: {null.transform.t}"
    assert h.v.selection == [nid]
    h.pump(0.05)
    out = h.w.outliner
    assert out.groups_root.childCount() == 1 and out.groups_root.child(0).childCount() == 2, "outliner shows the group"
    assert out.strokes_root.childCount() == 0, "children are no longer listed under Strokes"


def test_null_moves_children(h: H):
    a, b = _two_strokes(h)
    _edit(h, [a, b])
    nid = h.v.create_null("null")
    before = ka.world(h, a) + ka.world(h, b)
    target = h.v.transform_target
    assert np.allclose(target.pivot(), _k(h).objects[nid].transform.t), "pivot is the axis cross of the null"
    target.translate(np.array([0.0, 2.0, 0.0]))
    target.end_rigid()
    for p, q in zip(ka.world(h, a) + ka.world(h, b), before):
        assert np.allclose(p, q + [0, 2, 0]), "children move along"
    assert np.allclose(_k(h).objects[nid].transform.t, [1.5, 2.5, 0.5])
    rot = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1.0]])
    h.v.ws.target_cache = (None, None)
    target = h.v.transform_target
    target.rotate(rot, target.pivot())
    target.end_rigid()
    assert np.allclose(_k(h).objects[nid].transform.axes, rot), "axes rotate along"


def test_axis_mode_moves_only_null(h: H):
    a, _ = _two_strokes(h)
    _edit(h, [a])
    nid = h.v.create_null("null")
    before = ka.world(h, a)[0]
    h.v.set_axis_mode(True)
    try:
        target = h.v.transform_target
        target.translate(np.array([1.0, 0, 0]))
        assert np.allclose(ka.world(h, a)[0], before), "objects stay put"
        assert np.allclose(_k(h).objects[nid].transform.t, [2.5, 0, 0]), "only the null moves"
    finally:
        h.v.set_axis_mode(False)


def test_save_load(h: H):
    a, b = _two_strokes(h)
    _edit(h, [a])
    outer = h.v.create_null("null")
    _edit(h, [b])
    sym = h.v.create_null("symmetry")
    h.v.set_parent([sym], outer)
    h.v.set_null_param(sym, "plane", "xy")
    path = os.path.join(tempfile.mkdtemp(), "h.mule")
    h.save(path)
    loaded, _ = file.open_scene(path)
    core = loaded.core
    s2, o2 = core.objects[sym], core.objects[outer]
    assert s2.parent == o2.id and s2.settings["kind"] == "symmetry" and s2.settings["params"]["plane"] == "xy"
    assert {o.id for o in core.objects.values() if o.parent == outer} == {a, sym}
    assert [o.id for o in core.objects.values() if o.parent == sym] == [b]


def test_undo_hierarchy(h: H):
    a, b = _two_strokes(h)
    _edit(h, [a, b])
    h.v.create_null("null")
    assert _k(h).objects[a].parent is not None
    h.v.undo()
    assert not ka.kinds(h, "null") and all(_k(h).objects[i].parent is None for i in (a, b)), "undo reverts null and hierarchy"
    h.v.redo()
    nid = ka.kinds(h, "null")[0]
    assert all(_k(h).objects[i].parent == nid for i in (a, b))


def test_delete_and_dissolve(h: H):
    a, b = _two_strokes(h)
    _edit(h, [a])
    nid = h.v.create_null("null")
    h.v.set_selection([nid])
    h.key(Qt.Key_G, Qt.ShiftModifier)
    assert not ka.kinds(h, "null") and a in _k(h).objects and _k(h).objects[a].parent is None, "dissolving keeps the children"
    assert h.v.selection == [a]
    _edit(h, [a, b])
    nid = h.v.create_null("null")
    h.v.set_selection([nid])
    h.key(Qt.Key_Delete)
    assert not ka.kinds(h, "null") and not ka.kinds(h, "lines"), "deleting takes everything below along"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    h.v.set_selection([nid])
    h.key(Qt.Key_G, Qt.ShiftModifier)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert ka.children(h, nid) == [a, b], "dissolving is one undo step"


def test_hiding_is_inherited(h: H):
    from sketch_machine.core import read
    a, b = _two_strokes(h)
    _edit(h, [a])
    nid = h.v.create_null("null")
    h.v.set_hidden(nid, True)
    core = _k(h)
    assert read.is_hidden(core, core.objects[a]) and not read.is_hidden(core, core.objects[b])
    shown = {t.id for _o, t in h.v._shown_lines()}
    la, lb = core.objects[a].geo.lines[0].id, core.objects[b].geo.lines[0].id
    assert la not in shown and lb in shown
    h.v.unhide_all()
    assert not read.is_hidden(core, core.objects[a])


def test_copy_with_subtree(h: H):
    """Copy and paste a null: the copy has its own children, the original stays."""
    a, b = _two_strokes(h)
    _edit(h, [a, b])
    nid = h.v.create_null("symmetry")
    h.v.set_selection([nid])
    h.v.copy_selection(objects_only=True)
    h.v.paste()
    core = _k(h)
    new = [i for i in ka.kinds(h, "null") if i != nid]
    assert len(new) == 1
    kids = ka.children(h, new[0])
    assert len(kids) == 2 and not set(kids) & {a, b}, "copy has its own children"
    assert core.objects[new[0]].settings["kind"] == "symmetry"
    assert ka.children(h, nid) == [a, b], "original unchanged"


def test_no_cycle(h: H):
    outer = ka.null(h, "outer")
    inner = ka.null(h, "inner", parent=outer)
    ka.done(h)
    h.v.set_parent([outer], inner)
    assert _k(h).objects[outer].parent is None, "null not under its own child"


def test_surface_in_the_null_of_the_lines(h: H):
    """A surface belongs to its line object – it lies in its null (island rule)."""
    st = ka.object(h)
    P = [np.array(p, float) for p in ([0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2])]
    lids = [ka.line(h, st, line(p, q)) for p, q in zip(P, P[1:] + P[:1])]
    ka.done(h)
    _edit(h, [st])
    nid = h.v.create_null("symmetry")
    fid = ka.fill_surface(h, st, lids)
    ka.done(h)
    out = h.w.outliner
    out.rebuild()
    assert out._rows[fid].parent() is out._rows[st] and _k(h).objects[st].parent == nid


def test_outliner_drag(h: H):
    a, b = _two_strokes(h)
    nid = ka.null(h)
    ka.done(h)
    h.v.set_parent([a], nid)
    assert _k(h).objects[a].parent == nid
    h.v.set_parent([a], None)
    assert _k(h).objects[a].parent is None
    h.v.undo()
    assert _k(h).objects[a].parent == nid, "reparenting is one undo step"


def _outliner_select(h: H, ids):
    from PySide6.QtWidgets import QTreeWidgetItemIterator
    from sketch_machine.outliner import ID_ROLE
    out = h.w.outliner
    out.rebuild()
    out.clearSelection()
    it = QTreeWidgetItemIterator(out)
    while it.value() is not None:
        if it.value().data(0, ID_ROLE) in ids:
            it.value().setSelected(True)
        it += 1
    return out


def _lines(h):
    return sum(len(o.geo.lines) for o in _k(h).objects.values() if o.kind == "lines")


def test_outliner_duplicate_and_delete(h: H):
    """Outliner, right-click: Duplicate copies a null with everything below it (copy has its own lines), Delete
    removes it with everything below it."""
    a, b = _two_strokes(h)
    _edit(h, [a, b])
    h.key(Qt.Key_G, Qt.AltModifier)
    nid = ka.kinds(h, "null")[-1]
    n_lines = _lines(h)
    out = _outliner_select(h, [nid])
    out._duplicate(real=True)  # (without real: an instance, test_instances.py)
    copy = next(i for i in ka.kinds(h, "null") if i != nid)
    kids = ka.children(h, copy)
    assert len(kids) == 2 and not set(kids) & {a, b}, "copy has its own children"
    assert _lines(h) == 2 * n_lines, "lines copied along"
    out = _outliner_select(h, [copy])
    out._delete()
    assert copy not in _k(h).objects and not set(kids) & set(_k(h).objects), "null deleted with its children"
    assert ka.children(h, nid) and _lines(h) == n_lines, "original stays"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert copy in _k(h).objects, "deleting is one undo step"


def _rows(item):
    from sketch_machine.outliner import ID_ROLE
    return [item.child(k) for k in range(item.childCount()) if item.child(k).data(0, ID_ROLE) is not None]


def test_outliner_sorts_by_name_counts_and_inherits_color(h: H):
    """Under a null: types mixed, naturally sorted by name; info shows the count; the null's color applies below it
    until a null with its own color overrides it – saved with the scene."""
    from sketch_machine.outliner import COLOR_ROLE, INFO
    top = ka.null(h)
    names = ["Teil 10", "002_ygelenk_root", "Teil 2", "001_xgelenk"]
    for n in names:
        if n == "002_ygelenk_root":
            inner = ka.null(h, n, parent=top)
        else:
            st = ka.object(h, name=n, parent=top)
            ka.line(h, st, line([0, 0, 0], [1, 0, 0]))
    blue = ka.null(h, parent=inner)
    ka.done(h)
    h.v.set_null_color([top], (200, 90, 80))
    h.v.set_null_color([blue], (90, 130, 205))
    out = h.w.outliner
    out.rebuild()
    row = out.groups_root.child(0)
    assert [r.text(0) for r in _rows(row)] == ["001_xgelenk", "002_ygelenk_root", "Teil 2", "Teil 10"]
    assert row.text(INFO) == "Null · 4"
    inner_row = _rows(row)[1]
    assert inner_row.data(0, COLOR_ROLE).getRgb()[:3] == (200, 90, 80), "child null without color inherits"
    assert _rows(inner_row)[0].data(0, COLOR_ROLE).getRgb()[:3] == (90, 130, 205), "own color overrides"
    path = os.path.join(tempfile.mkdtemp(), "farbe.mule")
    h.save(path)
    core = file.open_scene(path)[0].core
    assert sorted(tuple(o.settings["color"]) for o in core.objects.values() if o.kind == "null" and o.settings.get("color")) \
        == [(90, 130, 205), (200, 90, 80)]


def test_ctrl_g_lines_with_object_in_group_at_the_origin(h: H):
    """Ctrl+G with selected lines and one more selected object: the new stroke object and the object go into
    a new null – inside the null where the object of the lines lay. A surface that is only co-selected and not
    described by the lines stays where it is (surfaces follow their lines, never the selection)."""
    home = ka.null(h)
    st = ka.object(h, parent=home)
    l1 = ka.line(h, st, line([0, 0, 0], [1, 0, 0]))
    l2 = ka.line(h, st, line([1, 0, 0], [1, 1, 0]))
    ka.line(h, st, line([5, 0, 0], [6, 0, 0]))
    other = ka.object(h, parent=None)
    P = [np.array(p, float) for p in ([0, 0, 3], [2, 0, 3], [2, 0, 5], [0, 0, 5])]
    lids = [ka.line(h, other, line(p, q)) for p, q in zip(P, P[1:] + P[:1])]
    fid = ka.fill_surface(h, other, lids)
    ka.done(h)
    h.edit_mode("edge")
    h.v.edge_selection = [("line", st, l1), ("line", st, l2)]
    h.v.selection = [fid]
    h.v.group_selection()
    core = _k(h)
    new = ka.kinds(h, "lines")[-1]
    assert len(ka.kinds(h, "null")) == 1 and core.objects[new].parent == home and len(core.objects[new].geo.lines) == 2, \
        "only a surface co-selected: no null"
    assert core.objects[other].surface(fid) is not None, "the foreign surface stays with its line object"
    h.v.undo()
    h.v.edge_selection = [("line", st, l1), ("line", st, l2)]
    h.v.selection = [other]
    h.v.group_selection()
    group = ka.kinds(h, "null")[-1]
    new = ka.kinds(h, "lines")[-1]
    assert group != home and core.objects[group].parent == home, "group sits where the object of the lines lay"
    assert core.objects[new].parent == group and core.objects[other].parent == group and len(core.objects[new].geo.lines) == 2
    assert len(core.objects[st].geo.lines) == 1 and core.objects[st].parent == home, "the rest stays in the old object"
    h.v.undo()
    assert len(ka.kinds(h, "null")) == 1, "one undo step"


def test_ctrl_g_moves_whole_surfaces_only(h: H):
    """Ctrl+G: a surface whose lines all move out moves along (with its shape); of a surface only half selected
    the lines stay with it. Shared points with remaining lines become their own points (object islands)."""
    st = ka.object(h)
    P = [np.array(p, float) for p in ([0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2])]
    lids = [ka.line(h, st, line(p, q)) for p, q in zip(P, P[1:] + P[:1])]
    fid = ka.fill_surface(h, st, lids)
    away = ka.line(h, st, line([2, 0, 0], [4, 0, 0]))  # hangs on a corner of the surface
    ka.done(h)
    core = _k(h)
    shape = core.objects[st].grid(core.objects[st].surface(fid))
    h.edit_mode("edge")
    h.v.edge_selection = [("line", st, lids[0])]
    h.v.group_selection()
    assert len(ka.kinds(h, "lines")) == 1, "half-selected surface: nothing moves out"
    h.v.edge_selection = [("line", st, i) for i in lids]
    h.v.group_selection()
    new = ka.kinds(h, "lines")[-1]
    o = core.objects[new]
    assert o.surface(fid) is not None and core.objects[st].surface(fid) is None
    assert np.allclose(o.grid(o.surface(fid))[0], shape[0]), "the surface keeps its shape"
    assert [ln.id for ln in core.objects[st].geo.lines] == [away]
    h.v.undo()
    assert core.objects[st].surface(fid) is not None and len(ka.kinds(h, "lines")) == 1


def test_ctrl_g_merges_selected_stroke_objects(h: H):
    """Ctrl+G without a line selection, with several selected stroke objects: all lines into the first (name, group stay),
    the others disappear; surfaces stay where they are; one undo step."""
    home = ka.null(h)
    a = ka.object(h, name="Hero", parent=home)
    ka.line(h, a, line([0, 0, 0], [1, 0, 0]))
    b = ka.object(h, parent=home)
    ka.line(h, b, line([0, 1, 0], [1, 1, 0]))
    ka.line(h, b, line([0, 2, 0], [1, 2, 0]))
    c = ka.object(h, parent=None)
    ka.line(h, c, line([0, 3, 0], [1, 3, 0]))
    ka.done(h)
    n_strokes = len(ka.kinds(h, "lines"))
    h.v.selection = [a, b, c]
    h.v.group_selection()
    core = _k(h)
    assert len(ka.kinds(h, "lines")) == n_strokes - 2 and a in core.objects and b not in core.objects and c not in core.objects
    assert len(core.objects[a].geo.lines) == 4 and core.objects[a].name == "Hero" and core.objects[a].parent == home
    assert h.v.selection == [a]
    h.v.undo()
    assert len(ka.kinds(h, "lines")) == n_strokes, "one undo step"


def test_outliner_search_scroll_and_follow(h: H):
    """Search field shows hits with their group; a click in the outliner leaves the position, selection in the viewport scrolls there."""
    grp = ka.null(h, "Flügel")
    strokes = []
    for k in range(60):
        st = ka.object(h, name=f"Linie {k:02d}", parent=grp if k == 59 else None)
        ka.line(h, st, line([k, 0, 0], [k, 1, 0]))
        strokes.append(st)
    ka.done(h)
    out = h.w.outliner
    out.rebuild()
    h.pump(0.05)
    out.set_filter("linie 59")
    shown = [r.text(0) for r in _rows(out.groups_root) if not r.isHidden()]
    assert shown == ["Flügel"], shown
    assert [r.text(0) for r in _rows(_rows(out.groups_root)[0]) if not r.isHidden()] == ["Linie 59"]
    assert out.strokes_root.isHidden(), "no hits under Strokes"
    out.set_filter("")
    assert not out.strokes_root.isHidden()
    bar = out.verticalScrollBar()
    assert bar.maximum() > 0, "list longer than the outliner"
    bar.setValue(bar.maximum() // 2)
    mid = bar.value()
    _outliner_select(h, [strokes[30]])
    out._from_outliner = True
    h.v.set_selection([strokes[30]])
    h.pump(0.05)
    assert bar.value() == mid, "click in the outliner: the list does not jump"
    bar.setValue(0)
    h.v.set_selection([strokes[59]])
    h.pump(0.05)
    item = out.selectedItems()[0]
    assert out.visualItemRect(item).intersects(out.viewport().rect()), "selection in the viewport: scrolled there"


def test_outliner_columns_resizable_and_material_for_all_selected(h: H):
    """Name, material and info are resizable columns; the material dropdown of a selected surface sets all selected
    surfaces (one undo step), an unselected one only itself."""
    from PySide6.QtWidgets import QHeaderView
    from sketch_machine import theme
    from sketch_machine.core import hierarchy
    from sketch_machine.outliner import BRIEF, EYE, INFO, MATERIAL, NAME
    fills = []
    for z in (0, 3, 6):
        st = ka.object(h, parent=None)
        P = [np.array(p, float) for p in ([0, 0, z], [2, 0, z], [2, 0, z + 2], [0, 0, z + 2])]
        lids = [ka.line(h, st, line(p, q)) for p, q in zip(P, P[1:] + P[:1])]
        fills.append(ka.fill_surface(h, st, lids))
    ka.done(h)
    mat = lambda: [hierarchy.find(_k(h), f)[1].settings.get("material", "paper") for f in fills]
    out = h.w.outliner
    head = out.header()
    assert all(head.sectionResizeMode(c) == QHeaderView.Interactive for c in (NAME, MATERIAL, BRIEF, INFO))
    assert head.sectionResizeMode(EYE) == QHeaderView.Fixed and not head.stretchLastSection()
    key = [k for k, _ in theme.MATERIALS if k != mat()[0]][0]
    _outliner_select(h, [fills[0], fills[1]])
    out._set_material(fills[0], key)
    assert [m == key for m in mat()] == [True, True, False], "selected surfaces together"
    h.v.undo()
    assert all(m != key for m in mat()), "one undo step"
    out = _outliner_select(h, [fills[0]])
    out._set_material(fills[2], key)
    assert [m == key for m in mat()] == [False, False, True], "unselected surface: only it"
