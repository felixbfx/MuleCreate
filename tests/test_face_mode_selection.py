"""Switching to surface mode: every surface whose describing lines are all selected is selected too
(recording 10.11. 22:10: select all lines of an object, surface mode – the surfaces should be included)."""
from sketch_machine.core import hierarchy
from tests import core_build as ka
from tests.harness import H, line


def _lines(h, oid):
    return [("line", oid, ln.id) for ln in h.sc.core.objects[oid].geo.lines]


def _two_squares(h):
    """Two squares, each its own line object with a curve surface -> [(object id, surface id)]."""
    h.new_scene()
    out = []
    for x in (0, 5):
        oid = ka.object(h)
        pts = [[x, 0, 0], [x + 2, 0, 0], [x + 2, 0, 2], [x, 0, 2], [x, 0, 0]]
        for p, q in zip(pts[:-1], pts[1:]):
            ka.line(h, oid, line(p, q, 8))
        ka.done(h)
        h.v.edge_selection = _lines(h, oid)
        h.v.do_patch()
        out.append((oid, h.sc.core.objects[oid].surfaces[-1].id))
    h.v.selection, h.v.edge_selection = [], []
    h.edit_mode("edge")
    return out


def test_all_lines_selected_surface_joins_in_surface_mode(h: H):
    (st_a, face_a), (st_b, face_b) = _two_squares(h)
    h.v.edge_selection = _lines(h, st_a)
    h.v.set_component("face")
    assert face_a in h.v.selection and face_b not in h.v.selection
    assert len(h.v.edge_selection) == 4, "the lines stay selected"


def test_only_some_of_the_lines_selects_no_surface(h: H):
    (st_a, face_a), (st_b, face_b) = _two_squares(h)
    h.v.edge_selection = _lines(h, st_a)[:3]
    h.v.set_component("face")
    assert face_a not in h.v.selection and face_b not in h.v.selection


def test_hidden_surface_stays_out(h: H):
    (st_a, face_a), (st_b, face_b) = _two_squares(h)
    hierarchy.visible_set(h.sc.core, face_a, False)
    ka.done(h)
    h.v.edge_selection = _lines(h, st_a) + _lines(h, st_b)
    h.v.set_component("face")
    assert face_a not in h.v.selection and face_b in h.v.selection
