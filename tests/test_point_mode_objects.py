"""Point mode with several selected line objects: clicking a point clears the object selection – the points
of the other objects remain selectable anyway (harbour test 10.11.: afterwards only the last active object was left)."""
from sketch_machine.core import read
from tests import core_build as ka
from tests.harness import H, line


class _Obj:
    """A line object of the test: its id and the world point of its first line's start."""

    def __init__(self, h, oid):
        self.id, self._h = oid, h

    def start(self):
        return ka.world(self._h, self.id)[0][0]


def _three(h):
    h.new_scene()
    objs = []
    for z in (0.0, 1.0, 2.0):
        oid = ka.object(h)
        ka.line(h, oid, line([0, 0, z], [1, 0, z], 8))
        objs.append(_Obj(h, oid))
    ka.done(h)
    h.camera([0.5, 0, 1.0], 6, [0.1, 1, 0.2])
    h.v._changed()
    h.edit_mode("point")
    return h.sc, objs


def _shown(h):
    """Line objects whose points are shown (none edited: all)."""
    return set(h.v._active_strokes()) or {o.id for o in read.line_objects(h.sc.core)}


def test_points_of_both_objects_remain_after_first_click(h: H):
    sc, (a, b, c) = _three(h)
    sc.active_object = b.id
    h.v.selection = [a.id, b.id]
    h.v._changed()
    h.grab()
    assert _shown(h) == {a.id, b.id}, "selected objects: their points"
    h.click(h.scr(a.start()))
    assert h.v.point_selection and h.v.point_selection[0][1] == a.id
    assert _shown(h) == {a.id, b.id}, "after clicking a point of a, the points of b are still there"
    h.click(h.scr(b.start()))
    assert h.v.point_selection and h.v.point_selection[0][1] == b.id, "point of b can be selected"
    assert _shown(h) == {a.id, b.id}


def test_new_object_selection_replaces_the_set(h: H):
    sc, (a, b, c) = _three(h)
    sc.active_object = b.id
    h.v.selection = [a.id, b.id]
    h.v._changed()
    h.click(h.scr(a.start()))
    h.v.point_selection = []
    h.v.selection = [c.id]
    sc.active_object = c.id
    h.v._changed()
    assert _shown(h) == {c.id}, "another object selected: only its points"


def test_leaving_edit_forgets_the_set(h: H):
    sc, (a, b, c) = _three(h)
    sc.active_object = b.id
    h.v.selection = [a.id, b.id]
    h.v._changed()
    h.click(h.scr(a.start()))
    h.draw_mode()
    h.v.selection, h.v.point_selection = [], []
    sc.active_object = c.id
    h.edit_mode("point")
    assert _shown(h) == {c.id}, "after drawing and back, only the active object counts again"
