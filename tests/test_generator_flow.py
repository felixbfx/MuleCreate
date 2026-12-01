"""Workflow like a user: create symmetry, draw into it (ends snap to the plane), build a surface (F), see the
mirroring, save/load, undo. Plus saving/loading an array along a line. Read from the core."""
import os
import tempfile

from tests import core_build as ka
from tests.harness import H, Qt, line
from sketch_machine.core import file, read


def _surfaces(core):
    return [fl for o in read.line_objects(core) for fl in o.surfaces]


def test_symmetry_workflow(h: H):
    sc = h.sc
    core = sc.core
    sym = h.v.create_null("symmetry")
    h.draw_mode()
    h.v.ws.magnet = True
    h.camera([0.6, 0, 0.6], 4, (0, 1, 0.001))
    # half shape: three lines, both open ends at the mirror plane (x = 0)
    h.stroke_world([[0.03, 0, 0.0], [1.0, 0, 0.0]])
    h.stroke_world([[1.0, 0, 0.0], [1.2, 0, 0.6], [1.0, 0, 1.2]])
    h.stroke_world([[1.0, 0, 1.2], [0.02, 0, 1.2]])
    h.stroke_world([[0.0, 0, 1.2], [0.0, 0, 0.0]])  # the seam edge on the plane
    st = core.objects[sc.active_object]
    assert st.parent == sym and len(st.geo.lines) == 4, [len(o.geo.lines) for o in read.line_objects(core)]
    ends = [p[k] for p in ka.world(h, st.id) for k in (0, -1)]
    assert sum(abs(p[0]) < 1e-9 for p in ends) >= 4, "ends at the plane lie exactly on it"
    h.edit_mode("edge")
    h.v.edge_selection = [("line", st.id, ln.id) for ln in st.geo.lines]
    h.key(Qt.Key_F)
    st = core.objects[st.id]
    assert len(st.surfaces) == 1 and st.parent == sym, "surface ends up in the symmetry"
    shown = h.v._surface_draw_list()
    assert len(shown) == 2, "mirroring is visible"
    path = os.path.join(tempfile.mkdtemp(), "a.mule")
    h.save(path)
    loaded = file.open_scene(path)[0].core
    assert len(_surfaces(loaded)) == 1 and [read.null_kind(loaded.objects[i]) for i in loaded.objects
                                            if loaded.objects[i].kind == "null"] == ["symmetry"]
    h.v.undo()
    assert read.null_kind(core.objects[sym]) == "symmetry" and not _surfaces(core), "Undo takes the surface back"


def test_array_along_line_save(h: H):
    path_st = ka.object(h)
    path_line = ka.line(h, path_st, line([0, 0, 0], [0, 0, 3], 7))
    st = ka.object(h)
    ka.line(h, st, line([0, 0, 0], [0, 0.4, 0], 3))
    ka.done(h)
    h.edit_mode("edge")
    h.v.set_selection([st])
    arr = h.v.create_null("array")
    h.v.set_null_param(arr, "mode", "line")
    h.v.edge_selection = [("line", path_st, path_line)]
    h.v.assign_array_line(arr, "path")
    h.v.set_null_param(arr, "count", 4)
    n_before = len([e for e in h.v._stroke_draw_list() if len(e[0]) > 1])
    path = os.path.join(tempfile.mkdtemp(), "b.mule")
    h.save(path)
    loaded = file.open_scene(path)[0]
    h.v.set_scene(loaded)
    h.v._changed()
    a2 = next(o for o in loaded.core.objects.values() if o.kind == "null" and read.null_kind(o) == "array")
    assert read.line(loaded.core, read.null_parameter(a2)["path"]) is not None, "path line found again after loading"
    assert len([e for e in h.v._stroke_draw_list() if len(e[0]) > 1]) == n_before
