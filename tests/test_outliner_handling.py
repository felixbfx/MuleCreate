"""Outliner handling from the harbour test 09.11.: after a rebuild, Shift+click selected everything from the top row;
Alt+G did nothing when the focus was in the outliner."""
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from tests.harness import H


def _strokes(h, n=5):
    """n stroke objects in the core (tests/core_build.py) -> their ids."""
    from tests import core_build as ka
    h.new_scene()
    out = []
    for k in range(n):
        oid = ka.object(h, name=f"S{k}", parent=None)
        ka.line(h, oid, np.linspace([k, 0, 0], [k, 0, 1], 6))
        out.append(oid)
    ka.done(h)
    h.pump(0.05)
    return out


def _row(o, sid):
    root = o.strokes_root
    return next(root.child(i) for i in range(root.childCount()) if root.child(i).data(0, Qt.UserRole) == sid)


def _click(o, item, mods=Qt.NoModifier):
    rect = o.visualItemRect(item)
    QTest.mouseClick(o.viewport(), Qt.LeftButton, mods, rect.center())


def test_shift_click_after_rebuild(h: H):
    sts = _strokes(h)
    o = h.w.outliner
    o.rebuild()
    o.expandAll()
    h.pump(0.05)
    _click(o, _row(o, sts[2]))
    h.pump(0.05)
    o.rebuild()  # as after every change
    h.pump(0.05)
    _click(o, _row(o, sts[3]), Qt.ShiftModifier)
    h.pump(0.05)
    chosen = set(h.v.selection)
    assert chosen == {sts[2], sts[3]}, f"Shift+click selected {sorted(h.sc.core.objects[i].name for i in chosen)}"


def test_old_g_with_focus_in_the_outliner(h: H):
    sts = _strokes(h, 3)
    o = h.w.outliner
    h.v.selection = [sts[0], sts[1]]
    o.setFocus()
    h.pump(0.02)
    core = h.sc.core
    nulls = lambda: [x.id for x in core.objects.values() if x.kind == "null"]
    n = len(nulls())
    QTest.keyClick(o, Qt.Key_G, Qt.AltModifier)
    h.pump(0.05)
    assert len(nulls()) == n + 1, "Alt+G creates a null"
    nid = nulls()[-1]
    assert core.objects[sts[0]].parent == nid and core.objects[sts[1]].parent == nid


def _space_key(h, key):
    v = h.v
    v.setFocus()
    QTest.keyPress(v, Qt.Key_Space)
    QTest.keyClick(v, key)
    QTest.keyRelease(v, Qt.Key_Space)
    h.pump(0.05)


def test_space_b_new_stroke_object_in_the_group(h: H):
    sts = _strokes(h, 2)
    h.v.selection = [sts[0]]
    nid = h.v.create_null("null")
    core = h.sc.core
    strokes = lambda: [x.id for x in core.objects.values() if x.kind == "lines"]
    n = len(strokes())
    h.v.selection = [nid]
    _space_key(h, Qt.Key_B)
    assert len(strokes()) == n + 1, "Space+B creates a stroke object"
    new = strokes()[-1]
    assert core.objects[new].parent == nid and h.sc.active_object == new, "in the selected null, becomes active"
    h.v.selection = []
    _space_key(h, Qt.Key_B)
    assert core.objects[strokes()[-1]].parent == nid, "without selection: in the group of the active stroke object"


def test_multi_mode_frame(h: H):
    from sketch_machine.vp.free_draw import MULTI_FRAME
    _strokes(h, 1)
    h.draw_mode()
    v = h.v
    v.ws.multi_mode = True
    v.update()
    img = h.grab()
    found = any(abs(img.pixelColor(x, 2).red() - MULTI_FRAME[0]) < 30 and abs(img.pixelColor(x, 2).green() - MULTI_FRAME[1]) < 30
                for x in range(20, min(400, img.width()), 3))
    v.ws.multi_mode = False
    assert found, "multi mode: amber-coloured frame at the edge"


def test_gizmo_jumps_to_the_inserted_point(h: H):
    """Ctrl+click inserts a point: afterwards the gizmo sits on it, not on the previously selected point."""
    from tests import core_build as ka
    h.new_scene()
    oid = ka.object(h)
    lid = ka.line(h, oid, np.linspace([0, 0, 0], [4, 0, 0], 41))
    ka.done(h)
    h.camera([2, 0, 0], 8, [0.0, 1.0, 0.02])
    h.edit_mode("point")
    ks = ka.Ref(h, oid, lid).node()
    h.v._apply_selection((), (), "replace", pts=[("pt", oid, lid, ks[-1])])
    first = h.v.transform_target.pivot().copy()
    h.v._insert_point(h.scr([1.0, 0.0, 0.0]))
    h.v._changed()
    new = h.v.transform_target.pivot()
    assert np.linalg.norm(new - np.array([1.0, 0, 0])) < 0.2, f"gizmo at {new}, not at the new point (before {first})"
