"""C4 – rebuild surfaces in the window, read at the core (core/rebuild.py): helper surface through the outliner's panel and the
menu, drawing on the helper surface, the gizmo at the helper surface. ONE undo step per gesture."""
import numpy as np
from PySide6.QtCore import Qt

from tests import core_build as ka
from tests.harness import H
from sketch_machine.core import read, model


def _quad(h: H, size=2.0):
    """Square of four connected lines (in the plane y = 0) with a curve surface -> (object id, lines, surface)."""
    oid = ka.object(h)
    pts = [np.array(p, float) for p in ([0, 0, 0], [size, 0, 0], [size, 0, size], [0, 0, size])]
    lids = [ka.line(h, oid, np.linspace(pts[k], pts[(k + 1) % 4], 12)) for k in range(4)]
    fid = ka.curve_surface(h, oid, lids)
    ka.done(h)
    return oid, lids, fid


def _net(h, fid):
    o, fl = read.find(h.sc.core, fid)
    return np.asarray(read.net_world(o, fl)[0], float).copy()


def test_helper_surface_in_panel_and_in_menu(h: H):
    """The checkbox "Helper surface" in the panel freezes the surface (one step, Ctrl+Z thaws); the menu (selected
    surfaces) toggles. Frozen it does not follow its edge line."""
    from PySide6.QtWidgets import QCheckBox
    from tests.test_commands_core import _panel
    oid, lids, fid = _quad(h)
    core = h.sc.core
    n = len(core._undo)
    aid = _panel(h, fid).findChildren(QCheckBox)[0]
    aid.setChecked(True)
    fl = read.find(core, fid)[1]
    assert model.helper_surface(fl) and model.frozen(fl) and len(core._undo) == n + 1
    core.check(strict=True)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert not model.frozen(read.find(core, fid)[1]), "Ctrl+Z does not thaw"
    h.edit_mode("face")
    h.v.selection, h.v.edge_selection = [fid], []
    h.v.toggle_surface_aid()
    assert model.frozen(read.find(core, fid)[1])
    before = _net(h, fid)
    o = core.objects[oid]
    corner = int(o.geo.line(lids[2]).idx[0])
    core.write(oid, geo=model.offset(o.geo, [corner], [o.geo.P[corner] + [0, 0.7, 0]]))
    ka.done(h)
    assert np.array_equal(_net(h, fid), before), "the helper surface follows its edge line"
    h.v.toggle_surface_aid()  # all selected are helper surfaces: back – the line no longer lies there, it stays fixed
    fl = read.find(core, fid)[1]
    assert not model.helper_surface(fl) and model.frozen(fl)
    core.check(strict=True)


def test_draw_on_the_helper_surface_binds_not(h: H):
    """A stroke on a helper surface lies on it (data["surface"]), but is not bound to it and does not shape
    it."""
    oid, lids, fid = _quad(h)
    h.v.set_surface_aid(fid, True)
    before = _net(h, fid)
    h.camera([1, 0, 1], 5, [0.05, 1, 0.1])
    h.draw_mode()
    h.v._activate(fid)
    n = len(h.sc.core.objects[oid].geo.lines)
    h.stroke_world([np.array([0.3, 0, 0.5]), np.array([1.0, 0, 1.4]), np.array([1.7, 0, 0.6])])
    o = h.sc.core.objects[oid]
    new = [ln for ln in o.geo.lines if ln.id not in lids]
    assert len(o.geo.lines) == n + 1 and len(new) == 1, "no stroke drawn"
    assert new[0].on_surface is None and new[0].data.get("surface") == fid, "the stroke is bound to the helper surface"
    assert np.array_equal(_net(h, fid), before), "the stroke shapes the helper surface"
    h.sc.core.check(strict=True)


def test_gizmo_at_the_helper_surface(h: H):
    """Surface mode, helper surface selected: the gizmo moves only it, its lines stay put; Ctrl+Z takes it
    back."""
    oid, lids, fid = _quad(h)
    h.v.set_surface_aid(fid, True)
    before, geo = _net(h, fid), h.sc.core.objects[oid].geo
    h.edit_mode("face")
    h.v.selection, h.v.edge_selection = [fid], []
    target = h.v.transform_target
    target.translate(np.array([0, 0.5, 0]))
    target.end_rigid()
    h.v._changed()
    assert np.allclose(_net(h, fid), before + [0, 0.5, 0], atol=1e-9), "the helper surface did not move"
    assert h.sc.core.objects[oid].geo is geo, "its lines moved"
    h.sc.core.check(strict=True)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert np.allclose(_net(h, fid), before, atol=1e-12)


def test_cleanup_surfaces_again_at_its_lines(h: H):
    """Cleanup → "Hang surfaces on their lines again": a curve surface is missing an edge line, a new one lies
    exactly there – afterwards the edge names it. Without selection and without "Global": nothing. One undo step."""
    from sketch_machine.core import curve_surface as kf, delete
    oid, lids, fid = _quad(h)
    core = h.sc.core
    old = np.array(core.objects[oid].geo.points(core.objects[oid].geo.line(lids[2])))
    delete.deleted(core, lines=[(oid, lids[2])])
    new = core.new_id()
    core.write(oid, geo=model.with_line(core.objects[oid].geo, new, old))
    ka.done(h)
    h.edit_mode("face")
    h.v.selection, h.v.edge_selection = [], []
    h.v.run_cleanup("relink")
    assert new not in kf.border_ids(read.find(core, fid)[1]), "linked without selection"
    h.v.selection = [fid]
    n = len(core._undo)
    h.v.run_cleanup("relink")
    fl = read.find(core, fid)[1]
    assert new in kf.border_ids(fl) and "shape" not in fl.data and len(core._undo) == n + 1
    core.check(strict=True)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert new not in kf.border_ids(read.find(core, fid)[1])


def test_sun_drag(h: H):
    """The button "Edit sun" toggles the sky disc (writes nothing); a drag on the disc sets the
    scene's sun (object 0) – one undo step, Ctrl+Z brings it back. (Was closed in the prototype.)"""
    from PySide6.QtCore import QPointF
    from sketch_machine.core import read as ls
    h.new_scene()
    v, core = h.v, h.sc.core
    v.set_light(True)
    rev = core.rev
    h.click(v._light_buttons()["sun"])
    assert v.ws.sun_edit and core.rev == rev, "the button writes or does not toggle"
    before = ls.sun(core)
    c, r = v._sun_disc()
    n = len(core._undo)
    h.stroke([QPointF(c.x() + 0.2 * r, c.y()), QPointF(c.x() + 0.6 * r, c.y() - 0.3 * r)])
    after = ls.sun(core)
    assert tuple(after) != tuple(before) and len(core._undo) == n + 1, "the sun is not set or no step"
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert tuple(ls.sun(core)) == tuple(before)
