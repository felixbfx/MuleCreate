"""Copy and paste (core/clipboard.py, wave 3c): pasted surfaces follow their pasted lines, the original stays untouched;
the copy is never connected to the original; between two Mule windows the copy goes through the system clipboard
in the core format. Built through tests/core_build.py, read at the core."""
import os

import numpy as np

from tests import core_build as ka
from tests.harness import H, Qt, line
from sketch_machine.core import clipboard, read, model


def _k(h):
    return h.sc.core


def _surfaces(h):
    """{surface id: (object id, record)} of all surfaces of the scene."""
    return {fl.id: (o.id, fl) for o in _k(h).objects.values() if o.kind == "lines" for fl in o.surfaces}


def _net(h, fid):
    oid, fl = _surfaces(h)[fid]
    return np.array(read.net_world(_k(h).objects[oid], fl)[0])


def _bend(h, oid, lid, height):
    """Raise the middle of the line, the ends stay (the outline stays closed) – one undo step."""
    core = _k(h)
    o = core.objects[oid]
    ln = o.geo.line(lid)
    w = o.world()[ln.idx]
    fresh = w + np.outer(np.sin(np.linspace(0, np.pi, len(w))), [0.0, height, 0.0])
    core.write(oid, geo=model.offset(o.geo, ln.idx[1:-1], o.transform.local(fresh[1:-1])))
    ka.done(h)


def _check(h, oid, fid, lids, move_index):
    """Copy a surface and its lines, paste, bend a pasted line: the copy follows, the original does not."""
    h.edit_mode("edge")
    h.v.selection = [fid]
    h.v.edge_selection = [("line", oid, i) for i in lids]
    assert h.v.copy_selection()
    before = set(_surfaces(h))
    h.v.paste()
    fresh = [f for f in _surfaces(h) if f not in before]
    assert len(fresh) == 1, f"{len(fresh)} pasted surfaces"
    new_fid = fresh[0]
    refs = list(h.v.edge_selection)
    assert len(refs) == len(lids) and not {r[2] for r in refs} & set(lids), "pasted lines with their own ids"
    orig, new = _net(h, fid), _net(h, new_fid)
    _bend(h, refs[move_index][1], refs[move_index][2], 0.7)
    same = lambda a, b: a.shape == b.shape and np.allclose(a, b)
    assert not same(_net(h, new_fid), new), "pasted surface follows its pasted line"
    assert same(_net(h, fid), orig), "original stays untouched"


def _square(h, name=None):
    oid = ka.object(h, name=name, parent=None)
    P = [np.array(p, float) for p in ([0, 0, 0], [2, 0, 0], [2, 0, 2], [0, 0, 2])]
    lids = [ka.line(h, oid, line(a, b, 10)) for a, b in zip(P, P[1:] + P[:1])]
    return oid, lids


def test_fill_surface(h: H):
    oid, lids = _square(h)
    fid = ka.fill_surface(h, oid, lids)
    ka.done(h)
    _check(h, oid, fid, lids, 1)


def test_loft_with_rails(h: H):
    oid = ka.object(h)
    t = np.linspace(0, 1, 12)
    secs = [ka.line(h, oid, np.stack([t * 2, 0.4 * np.sin(t * np.pi), np.full_like(t, z)], axis=1)) for z in (0.0, 1.0, 2.0)]
    ka.done(h)
    h.v.set_select_mode(True)
    h.v.ws.component = "edge"
    h.v.edge_selection = [("line", oid, i) for i in secs]
    h.v._pick_rank = {i: k for k, i in enumerate(secs)}
    h.v._track_pick_order = lambda: None
    fid = h.v.do_loft()
    del h.v._track_pick_order
    fl = _k(h).objects[oid].surface(fid)
    lids = sorted(_k(h).objects[oid].geo.lines.inputs(fl)[2])
    _check(h, oid, fid, lids, lids.index(secs[2]))


def test_curve_patch(h: H):
    oid = ka.object(h)
    t = np.linspace(0, 1, 12)
    sides = [np.stack([t * 2, 0.3 * np.sin(t * np.pi), t * 0], 1), np.stack([np.full_like(t, 2), 0.3 * np.sin(t * np.pi), t * 2], 1),
             np.stack([2 - t * 2, 0.3 * np.sin(t * np.pi), np.full_like(t, 2)], 1), np.stack([t * 0, 0.3 * np.sin(t * np.pi), 2 - t * 2], 1)]
    lids = [ka.line(h, oid, s) for s in sides]
    fid = ka.curve_surface(h, oid, lids)
    ka.done(h)
    _check(h, oid, fid, lids, 1)


def test_copy_paste_in_the_program(h: H):
    oid, lids = _square(h)
    fid = ka.fill_surface(h, oid, lids)
    ka.done(h)
    h.camera([1, 0, 1], 6, [0.2, 0.9, 0.4])
    h.edit_mode("face")
    h.v.select_loop(h.scrf([1.0, 0.0, 1.0]), "replace")
    assert h.v.selection == [fid] and len(h.v.edge_selection) == 4
    h.key(Qt.Key_C, Qt.ControlModifier)
    n = len(_k(h)._undo)
    h.key(Qt.Key_V, Qt.ControlModifier)
    fl = _surfaces(h)
    assert len(fl) == 2 and len(_k(h)._undo) == n + 1, "one undo step"
    new_oid, new = next(v for f, v in fl.items() if f != fid)
    o = _k(h).objects[new_oid]
    ids = {i for e in new.border for i in (e if isinstance(e, tuple) else (e,))}
    assert len(ids) == 4 and not ids & set(lids) and all(o.geo.line(i) is not None for i in ids)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert len(_surfaces(h)) == 1


def test_duplicate_lines_with_surfaces_own_object(h: H):
    """Ctrl+D with lines and surfaces (e.g. a whole wing): the copied lines go into a new stroke object
    next to the original (same group), not into the original object; copy moved -> original stays."""
    grp = ka.null(h)
    oid, lids = _square(h)
    _k(h).write(oid, parent=grp)
    ka.done(h)
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, i) for i in lids]
    fid = h.v.do_patch()
    h.v.selection = [fid]
    h.v.edge_selection = [("line", oid, i) for i in lids]
    before = [w.copy() for w in ka.world(h, oid)]
    h.v.duplicate("elements")
    new_st = {r[1] for r in h.v.edge_selection}
    assert len(new_st) == 1 and oid not in new_st, "copied lines in a new object"
    assert _k(h).objects[next(iter(new_st))].parent == grp, "next to the original (same group)"
    assert len(_k(h).objects[oid].geo.lines) == 4, "original object keeps only its lines"
    target = h.v.transform_target
    target.translate(np.array([0.0, 1.0, 0.0]))
    target.end_rigid()
    assert all(np.allclose(a, b) for a, b in zip(ka.world(h, oid), before)), "original lines stay"


def test_copy_is_not_connected_to_the_original(h: H):
    """Copied lines hang together in the copy, never on the original; dragging the copy leaves the original standing."""
    oid = ka.object(h)
    a = ka.line(h, oid, line([0, 0, 0], [1, 0, 0], 10))
    b = ka.line(h, oid, line([1, 0, 0], [1, 0, 1], 10))
    ka.done(h)
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, a), ("line", oid, b)]
    h.v.copy_selection()
    h.v.paste()
    (o1, a2), (o2, b2) = [(r[1], r[2]) for r in h.v.edge_selection]
    o = _k(h).objects[o1]
    assert o1 == o2 == oid, "into the active object"
    assert o.geo.line(a2).idx[-1] == o.geo.line(b2).idx[0], "connected within the copy"
    assert o.geo.line(a2).idx[0] != o.geo.line(a).idx[0], "not connected to the original"
    target = h.v.transform_target
    target.translate(np.array([0.0, 0.5, 0.0]))
    target.end_rigid()
    o = _k(h).objects[oid]
    assert np.allclose(o.world()[o.geo.line(a).idx[0]], [0, 0, 0]), "dragging the copy leaves the original in place"


def test_unmoved_copy_disappears(h: H):
    """Ctrl+V and then something else, without moving the copy: it lay exactly on the original and goes away again."""
    oid = ka.object(h)
    a = ka.line(h, oid, line([0, 0, 0], [1, 0, 0], 10))
    ka.done(h)
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, a)]
    h.v.copy_selection()
    h.v.paste()
    assert len(_k(h).objects[oid].geo.lines) == 2
    h.v.edge_selection = [("line", oid, a)]
    h.v._resolve_pending_paste()
    assert len(_k(h).objects[oid].geo.lines) == 1, "unmoved copy removed"


def test_copy_line_object_into_another_scene(h: H):
    """Line object copied in the outliner, pasted into a new scene: it takes its surfaces along, and they are still
    connected to the pasted lines; its name stays (not taken in the new scene)."""
    from sketch_machine.core import file
    oid, lids = _square(h, name="U_Boot")
    ka.fill_surface(h, oid, lids)
    ka.done(h)
    h.v.selection = [oid]
    assert h.v.copy_selection(objects_only=True)
    h.v.set_scene(file.empty())  # like File > New / Open: the clipboard stays
    h.v.paste("objects")
    core = _k(h)
    new = next(o for o in core.objects.values() if o.kind == "lines" and o.name == "U_Boot")
    assert len(new.geo.lines) == 4 and len(new.surfaces) == 1
    fl = new.surfaces[0]
    assert {i for e in fl.border for i in (e if isinstance(e, tuple) else (e,))} == {ln.id for ln in new.geo.lines}
    assert new.grid(fl) is not None


def test_copy_between_two_mule_windows(h: H):
    """Second Mule window: the copy goes through the system clipboard in the core format – a null with a line object
    and its surface below arrives whole (hierarchy, surface, links to the pasted lines). (Without mesh: meshes have no
    block of their own at the core yet, see report 3c, group 6.)"""
    from sketch_machine.core import file
    grp = ka.null(h, "U_Boot")
    oid, lids = _square(h, name="Sub_0")
    _k(h).write(oid, parent=grp)
    ka.fill_surface(h, oid, lids)
    ka.done(h)
    h.v.selection = [grp]
    assert h.v.copy_selection(objects_only=True)
    own = clipboard.WINDOW
    try:
        clipboard.WINDOW = "other window"
        h.v.set_scene(file.empty())
        h.v.ws.clipboard = None  # the other window has nothing of its own
        h.v.paste("objects")
    finally:
        clipboard.WINDOW = own
    core = _k(h)
    new_null = next(o for o in core.objects.values() if o.kind == "null" and o.name == "U_Boot")
    new_st = next(o for o in core.objects.values() if o.kind == "lines" and o.name == "Sub_0")
    assert new_st.parent == new_null.id and len(new_st.geo.lines) == 4
    fl = new_st.surfaces[0]
    assert {i for e in fl.border for i in (e if isinstance(e, tuple) else (e,))} == {ln.id for ln in new_st.geo.lines}
    assert new_st.grid(fl) is not None


def test_reference_objects(h: H):
    """File > Insert reference object: person 1.80 m tall, standing on the ground; found again from another Mule folder."""
    from sketch_machine import paths
    from sketch_machine.core import file
    sizes = {}
    for name, _ in paths.REFERENCES:
        h.w.import_reference(name)
        lo, hi = read.mesh_frame(_k(h).objects[ka.kinds(h, "mesh")[-1]])
        assert abs(lo[1]) < 1e-6, name
        sizes[name] = hi - lo
    assert abs(sizes["person_1m80"][1] - 1.80) < 1e-4
    assert 4.4 < sizes["car"][0] < 4.6 and 9 < sizes["house"][1] < 10
    import tempfile
    core = _k(h)
    for o in list(core.objects.values()):  # as if the scene was saved by a Mule in another folder
        if o.kind == "mesh":
            core.write(o.id, settings=dict(o.settings, path="C:/Old/Mule/sketch_machine/assets/reference/"
                                           + os.path.basename(o.settings["path"])))
    core.step()
    path = os.path.join(tempfile.mkdtemp(), "ref.mule")
    h.save(path)
    again = file.open_scene(path)[0]
    meshes = [o for o in again.core.objects.values() if o.kind == "mesh"]
    assert not again.warnings and len(meshes) == len(paths.REFERENCES) and all(not read.mesh_missing(m) for m in meshes)
