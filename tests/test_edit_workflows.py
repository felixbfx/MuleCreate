"""Edit workflows users stumbled over (tester round 03.12.): deleting points, filling triangles, Esc in a drag, outliner
clicks with a selected edge, welding points with V, lofts after deleting a longitudinal line, widths after extruding."""
import numpy as np

from PySide6.QtCore import QRectF, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from sketch_machine.core import read
from sketch_machine.i18n import tr
from sketch_machine.outliner import ID_ROLE
from tests import core_build as ka
from tests.harness import H, QPoint, QPointF, Qt, circle, line


def _polygon(h, corners, one_line=False):
    """Straight lines of two points each (as a held stroke leaves them), connected at the corners -> (object, [line])."""
    h.new_scene()
    oid = ka.object(h)
    pts = [np.array([x, 0.0, z], float) for x, z in corners]
    lids = [ka.line(h, oid, np.array([a, b]), node=(0, 1)) for a, b in zip(pts, pts[1:] + pts[:1])]
    from sketch_machine.core import model
    core = h.sc.core
    geo = core.objects[oid].geo
    for i, lid in enumerate(lids):
        nxt = lids[(i + 1) % len(lids)]
        geo = model.connected(geo, model.row_from(geo, lid, 1), model.row_from(geo, nxt, 0))
    core.write(oid, geo=geo)
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    return oid, lids


def _surfaces(h, oid):
    return h.sc.core.objects[oid].surfaces


def _fill(h, oid, lids):
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, i) for i in lids]
    h.v._changed()
    h.key(Qt.Key_F)


def test_triangle_of_straight_lines_is_filled(h: H):
    oid, lids = _polygon(h, [(-2, 1), (2, 1), (0, -2)])
    _fill(h, oid, lids)
    assert len(_surfaces(h, oid)) == 1
    g = read.net_world(h.sc.core.objects[oid], _surfaces(h, oid)[0], 1.0, False)[0]
    assert np.ptp(g[:, 0]) > 3.9 and np.ptp(g[:, 2]) > 2.9, "spans the triangle"


def test_one_straight_line_is_no_surface(h: H):
    h.new_scene()
    oid = ka.object(h)
    lid = ka.line(h, oid, line([-1, 0, 0], [1, 0, 0], 2), node=(0, 1))
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    h.edit_mode("edge")
    for mods in (Qt.NoModifier, Qt.AltModifier):
        h.v.edge_selection = [("line", oid, lid)]
        h.v._changed()
        h.key(Qt.Key_F, mods)
        assert not _surfaces(h, oid) and len(h.sc.core.objects[oid].geo.lines) == 1


def _delete_corner(h, p, mods):
    h.v.ws.component = "point"
    h.v._changed()
    h.click(h.scr(p))
    assert h.v.point_selection, "corner hit"
    h.key(Qt.Key_Delete, mods)


def test_corners_of_a_filled_rectangle_one_after_the_other(h: H):
    """Every key on one corner, then Ctrl+Del on its neighbour; undo brings the rectangle back."""
    for first in (Qt.NoModifier, Qt.ShiftModifier, Qt.ControlModifier):
        oid, lids = _polygon(h, [(-2, 1), (2, 1), (2, -1), (-2, -1)])
        _fill(h, oid, lids)
        before = h.sc.core.objects[oid]
        _delete_corner(h, [2, 0, 1], first)
        _delete_corner(h, [2, 0, -1], Qt.ControlModifier)
        rows = [tuple(sorted((int(ln.idx[0]), int(ln.idx[-1])))) for ln in h.sc.core.objects[oid].geo.lines]
        assert h.v.point_selection == []
        h.sc.core.check(strict=True)
        for _ in range(12):
            if len(h.sc.core.objects[oid].geo.lines) == 4 and _surfaces(h, oid):
                break
            h.v.ws._undo_busy = None
            h.v.undo()
        assert len(_surfaces(h, oid)) == 1 and len(h.sc.core.objects[oid].geo.lines) == 4, (first, rows)
        assert np.allclose(h.sc.core.objects[oid].geo.P, before.geo.P), first


def test_ctrl_del_on_triangle_leaves_one_line_not_two(h: H):
    for filled in (False, True):
        oid, lids = _polygon(h, [(-2, 1), (2, 1), (0, -2)])
        h.edit_mode("edge")
        if filled:
            _fill(h, oid, lids)
        _delete_corner(h, [0, 0, -2], Qt.ControlModifier)
        assert len(h.sc.core.objects[oid].geo.lines) == 1, "the side that remains, no bridge on top of it"
        assert not _surfaces(h, oid), "nothing is enclosed any more"


def test_all_points_deleted_without_a_refusal(h: H):
    oid, _ = _polygon(h, [(-2, 1), (2, 1), (2, -1), (-2, -1)])
    h.edit_mode("point")
    h.v._band_select(QRectF(h.v.rect()), "replace")
    assert len(h.v.point_selection) == 4
    h.key(Qt.Key_Delete, Qt.ControlModifier)
    assert not h.sc.core.objects[oid].geo.lines
    assert "4" in h.v.ws.notice[0] and tr("{0} not (not a point of a line)")[-12:] not in h.v.ws.notice[0], h.v.ws.notice


def test_menu_deletes_points_and_pieces(h: H):
    """Right-click → Delete Selection is available with points and with sub-edges."""
    oid, lids = _polygon(h, [(-2, 1), (2, 1), (2, -1), (-2, -1)])
    h.edit_mode("point")
    seen = []

    def look():  # (the menu is open and waits: read it, then close it)
        menu = next((w for w in QApplication.topLevelWidgets() if isinstance(w, QMenu) and w.isVisible()), None)
        if menu is None:
            return QTimer.singleShot(20, look)
        seen.append({x.text().split("	")[0]: x.isEnabled() for x in menu.actions()})
        menu.close()
    name = tr("Delete Selection")
    for pts, segs in (([], []), ([("pt", oid, lids[0], 0)], []), ([], [("seg", oid, lids[0], 0, 1)])):
        h.v.point_selection, h.v.seg_selection, h.v.edge_selection, h.v.selection = pts, segs, [], []
        QTimer.singleShot(20, look)
        h.v._context_menu(QPointF(50, 50), QPoint(50, 50))
    assert [s[name] for s in seen] == [False, True, True]


def test_esc_cancels_a_gizmo_drag_and_del_waits(h: H):
    h.new_scene()
    oid = ka.object(h)
    lid = ka.line(h, oid, line([-1, 0, 0], [1, 0, 0], 9), node=(0, 4, 8))
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    h.edit_mode("point")
    h.click(h.scr([0, 0, 0]))
    h.key(Qt.Key_T)
    h.grab()
    before, steps = h.sc.core.objects[oid].geo, len(h.sc.core._undo)
    p = h.scr([0, 0, 0])
    h.move(QPointF(p))
    QTest.mousePress(h.v, Qt.LeftButton, Qt.NoModifier, p)
    assert h.v._mode == "transform"
    h.move(QPointF(p) + QPointF(40, 60), Qt.LeftButton)
    assert h.sc.core.objects[oid].geo is not before
    h.key(Qt.Key_Delete)
    assert h.v.point_selection and h.v._mode == "transform", "Del does nothing in the middle of a drag"
    h.key(Qt.Key_Escape)
    assert h.v.select_mode, "Esc cancels the drag, Edit stays"
    h.move(QPointF(p) + QPointF(80, 90), Qt.LeftButton)
    QTest.mouseRelease(h.v, Qt.LeftButton, Qt.NoModifier, p + QPoint(80, 90))
    h.pump(0.02)
    assert np.array_equal(h.sc.core.objects[oid].geo.P, before.P) and len(h.sc.core._undo) == steps
    assert h.v._mode is None and not h.sc.core.open
    assert np.allclose(h.v.gizmo_target.pivot(), [0, 0, 0], atol=1e-6), "the gizmo is back at the point"


def test_new_scene_forgets_the_pivot(h: H):
    def scene(x):
        h.new_scene()
        oid = ka.object(h)
        lid = ka.line(h, oid, line([x, 0, 0], [x + 1, 0, 0], 5), node=(0, 4))
        ka.done(h)
        h.camera([0, 0, 0], 8, [0, 1, 0.01])
        h.edit_mode("point")
        h.v.gizmo.tool = "translate"
        h.click(h.scr([x, 0, 0]))
        return oid, lid
    a = scene(-2)
    p = h.scr([-2, 0, 0])
    h.stroke([p, p + QPoint(0, 60)])
    b = scene(1)
    assert a == b, "ids start over in every scene"
    assert np.allclose(h.v.gizmo_target.pivot(), [1, 0, 0], atol=1e-6)


def test_v_joins_a_moved_point_with_another_end(h: H):
    h.new_scene()
    oid = ka.object(h)
    a = ka.line(h, oid, line([-2, 0, 0], [-0.5, 0, 0], 5), node=(0, 4))
    b = ka.line(h, oid, line([0.5, 0, 0.5], [2, 0, 0.5], 5), node=(0, 4))
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    h.edit_mode("point")
    h.v.gizmo.tool = "translate"
    h.click(h.scr([-0.5, 0, 0]))
    h.v._set_vsnap(True)
    h.stroke([h.scr([-0.5, 0, 0]), h.scr([0.5, 0, 0.5]) + QPoint(3, 2)])
    h.v._set_vsnap(False)
    geo = h.sc.core.objects[oid].geo
    assert int(geo.line(a).idx[-1]) == int(geo.line(b).idx[0]), "one shared point"
    assert np.allclose(geo.P[int(geo.line(a).idx[-1])], geo.points(geo.line(b))[0])


def test_outliner_click_takes_the_whole_object(h: H):
    """A selected edge highlights the row of its object: a click on that row, or on another one, selects the whole
    object and nothing else."""
    h.new_scene()
    one, two = ka.object(h), ka.object(h)
    la = ka.line(h, one, line([-2, 0, 0], [-1, 0, 0], 5), node=(0, 4))
    ka.line(h, two, line([1, 0, 0], [2, 0, 0], 5), node=(0, 4))
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    tree = h.w.outliner if hasattr(h.w, "outliner") else None
    from sketch_machine.outliner import Outliner
    tree = tree if isinstance(tree, Outliner) else h.w.findChild(Outliner)

    def click(oid):
        h.pump(0.1)
        row = tree._rows[oid]
        assert row.data(0, ID_ROLE) == oid
        r = tree.visualItemRect(row)
        QTest.mouseClick(tree.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(r.left() + 30, r.center().y()))
        h.pump(0.05)
    for oid in (one, two):
        h.edit_mode("edge")
        h.v.selection, h.v.edge_selection = [], [("line", one, la)]
        h.v._changed()
        click(oid)
        assert h.v.selection == [oid] and not h.v.edge_selection, (oid, h.v.selection, h.v.edge_selection)


def test_tube_loft_without_one_longitudinal_line(h: H):
    """Deleting a longitudinal line of a tube: the record drops it, and the tube can still be split (Alt+D)."""
    h.new_scene()
    oid = ka.object(h)
    a = ka.line(h, oid, circle([0, 0, 0], 1.0), node=(0, 32))
    b = ka.line(h, oid, circle([0, 2, 0], 1.0), node=(0, 32))
    ka.done(h)
    h.camera([0, 1, 0], 8, [0.3, 0.4, 1])
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, a), ("line", oid, b)]
    h.v._changed()
    h.v.do_loft()
    fl = _surfaces(h, oid)[0]
    assert fl.kind == "loft" and fl.data["rails"], fl.kind
    gone = fl.border[fl.data["rails"][0][0]]
    n = len(fl.data["rails"])
    h.v.selection, h.v.edge_selection = [], [("line", oid, gone)]
    h.v._changed()
    h.key(Qt.Key_Delete)
    fl = _surfaces(h, oid)[0]
    assert gone not in fl.border and len(fl.data["rails"]) == n - 1 and len(fl.data["sources"]) == 2
    h.v.selection = [fl.id]
    h.v._changed()
    h.v.divide_loft()
    assert len(_surfaces(h, oid)[0].data["sources"]) == 3, h.v.ws.notice


def test_width_of_an_extruded_copy_is_its_own(h: H):
    """The copy shares its width array with the original: a write of its widths must not show on the original."""
    h.new_scene()
    oid = ka.object(h)
    lid = ka.line(h, oid, line([-1, 0, 0], [1, 0, 0], 5), node=(0, 4))
    ka.done(h)
    h.camera([0, 0, 0], 8, [0.3, 1, 0.5])
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, lid)]
    h.v._changed()
    h.key(Qt.Key_X)
    p = QPointF(h.scr([0, 0, 0]))
    h.move(p + QPointF(0, 80))
    h.click((p + QPointF(0, 80)).toPoint())
    h.grab()
    assert h.v.edge_selection and h.v.edge_selection[0][2] != lid
    h.wheel(8, Qt.ControlModifier)
    h.grab()  # (the harness compares the kept entries with freshly assembled ones)
    geo = h.sc.core.objects[oid].geo
    copy = geo.line(h.v.edge_selection[0][2])
    assert copy.width.mean() > geo.line(lid).width.mean() * 1.2


def test_stored_smooth_surface_keeps_its_net(h: H):
    """The middle that a straight line gets for a new surface does not reach into a stored one: only a line with a
    stored corner inside has it, and each side keeps the number of points its net was laid for."""
    from sketch_machine import patch
    t = np.linspace(0, np.pi, 25)
    curves = [np.array([[0, 0, 0], [1.5, 0, 0]], float),
              np.linspace([1.5, 0, 0], [2, 3, 0], 25) + np.outer(np.sin(t), [0.6, 0.2, 0]),
              np.linspace([2, 3, 0], [0, 0, 0], 25) + np.outer(np.sin(t), [-0.6, 0.2, 0])]
    order = patch.order_loop(curves)
    _rows, spec = patch.build_rows(curves, order, arc=True)
    assert [len(s) for s in patch.border_sides(curves, order, spec)].count(2) == 1
    tri = [np.array([a, b], float) for a, b in (([-2, 1, 0], [2, 1, 0]), ([2, 1, 0], [0, -2, 0]), ([0, -2, 0], [-2, 1, 0]))]
    order = patch.order_loop(tri)
    rows, spec = patch.build_rows(tri, order, arc=True)
    assert np.allclose(rows, patch.build_rows(tri, order, spec, arc=True)[0])


def test_triangle_in_one_line_is_filled(h: H):
    """One closed line of four points has three corners: no smooth surface (notice), F fills it."""
    h.new_scene()
    oid = ka.object(h)
    lid = ka.line(h, oid, np.array([[-1, 0, 1], [1, 0, 1], [0, 0, -1], [-1, 0, 1]], float), node=(0, 3))
    ka.done(h)
    h.camera([0, 0, 0], 8, [0, 1, 0.01])
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, lid)]
    h.v._changed()
    h.key(Qt.Key_F, Qt.AltModifier)
    assert not _surfaces(h, oid)
    h.v.edge_selection = [("line", oid, lid)]
    h.v._changed()
    h.key(Qt.Key_F)
    assert len(_surfaces(h, oid)) == 1


def test_deleted_corner_takes_the_diagonal(h: H):
    """A quad with a loose straight line across: deleting the corner beside it leaves the triangle on that line."""
    from sketch_machine.core import delete, model
    oid, lids = _polygon(h, [(-1, -1), (1, -1), (1, 1), (-1, 1)])
    core = h.sc.core
    diagonal = ka.line(h, oid, line([-1, 0, -1], [1, 0, 1], 9), node=(0, 8))
    geo = core.objects[oid].geo
    for k, other in ((0, lids[0]), (8, lids[2])):
        geo = model.connected(geo, model.row_from(geo, diagonal, k), model.row_from(geo, other, 0))
    core.write(oid, geo=geo)
    ka.done(h)
    _fill(h, oid, lids)
    assert len(_surfaces(h, oid)) == 1
    delete.points_deleted(core, [(oid, lids[0], 1)])
    core.step()
    core.check(strict=True)
    fl, = _surfaces(h, oid)
    assert set(fl.border) == {diagonal, lids[2], lids[3]}, fl.border


def test_round_corners_where_four_lines_meet(h: H):
    """Two edges in a row in a grid of lines share their neighbours: each keeps one piece up to the corner, and a
    line that starts on that piece stays connected."""
    from sketch_machine.core import bevel, model
    geo, at, n = model.Geo(np.zeros((0, 3)), ()), {}, iter(range(100, 9000))

    def add(a, b, count=9):
        nonlocal geo
        users = {}
        for k, p in ((0, a), (count - 1, b)):
            hit = np.nonzero(np.linalg.norm(geo.P - np.array(p, float), axis=1) < 1e-9)[0]
            if len(hit):
                users[k] = int(hit[0])
        lid = next(n)
        geo = model.with_line(geo, lid, line(a, b, count), node=(0, count - 1), users=users)
        at[a, b] = lid
    for i in range(4):
        for j in range(4):
            if i < 3:
                add((i, j, 0), (i + 1, j, 0))
            if j < 3:
                add((i, j, 0), (i, j + 1, 0))
    row = [at[(1, 1, 0), (2, 1, 0)], at[(2, 1, 0), (3, 1, 0)]]
    side = geo.line(at[(1, 1, 0), (1, 2, 0)])
    branched = model.with_line(geo, next(n), line([1, 1.25, 0], [1.5, 1.4, 0.5], 5), node=(0, 4), users={0: int(side.idx[2])})
    for g, edges in ((geo, row), (branched, row[:1])):
        g2, plan = bevel.plan(g, edges=edges)
        assert len(plan.edges) == len(edges)
        bevel.bevelled(g2, (), plan, 0.4, False, lambda: next(n), lambda: "x")[0].check(strict=True)


def test_keys_work_after_a_lost_release(h: H):
    """Esc in a gizmo drag, then the release gets lost: moving the mouse without a button ends the wait for it."""
    h.new_scene()
    h.v._mode = "consumed"
    h.move(QPointF(h.scr([0, 0, 0])))
    h.move(QPointF(h.scr([0.5, 0, 0])))
    assert h.v._mode is None
