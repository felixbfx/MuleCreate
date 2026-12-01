"""Phase 4 (harbour test 09.11.): surfaces belong to exactly one line object – on the core they are part of it: they
sit below it in the outliner, are hidden with it, move with it into a group and are deleted with it."""
import numpy as np

from sketch_machine.core import read
from tests import core_build as ka
from tests.harness import H, line


def _fill_in(h, x0=0.0, name=None):
    """A square of four lines with a fill surface (F) in a new line object -> (object id, surface id)."""
    oid = ka.object(h, name=name)
    pts = [[x0, 0, 0], [x0 + 2, 0, 0], [x0 + 2, 0, 2], [x0, 0, 2], [x0, 0, 0]]
    lids = [ka.line(h, oid, line(p, q, 8)) for p, q in zip(pts[:-1], pts[1:])]
    ka.done(h)
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, lid) for lid in lids]
    h.v.do_fill()
    o = h.sc.core.objects[oid]
    assert o.surfaces, "F made a surface"
    h.v.selection, h.v.edge_selection = [], []
    h.v._changed()
    return oid, o.surfaces[-1].id


def test_surface_belongs_to_its_line_object(h: H):
    h.new_scene()
    oid, fid = _fill_in(h)
    core = h.sc.core
    assert read.find(core, fid)[0].id == oid
    h.v.selection = [oid]
    h.v.hide_selection()
    assert not read.shown(core, fid), "hidden together with the line object"
    h.v.unhide_all()
    h.v.selection = [oid]
    null = h.v.create_null("null")
    assert core.objects[oid].parent == null and read.find(core, fid)[0].parent == null, "moves into the group too"


def test_delete_takes_surfaces_along_and_undo(h: H):
    h.new_scene()
    a, fa = _fill_in(h)
    b, fb = _fill_in(h, x0=5.0)
    h.v.delete_objects([a])
    core = h.sc.core
    assert read.find(core, fa) is None and read.find(core, fb) is not None, "only the surfaces of the deleted object"
    h.v.undo()
    assert read.find(h.sc.core, fa) is not None


def test_ownership_survives_saving_and_merging(h: H):
    h.new_scene()
    a, fa = _fill_in(h, name="A")
    b, fb = _fill_in(h, x0=5.0, name="B")
    again = ka.reopened(h.sc)
    owners = {read.find(again.core, f)[1].name: read.find(again.core, f)[0].name for f in (fa, fb)}
    names = {read.find(h.sc.core, f)[1].name: n for f, n in ((fa, "A"), (fb, "B"))}
    assert owners == names, owners
    # Ctrl+G with both line objects: one object, both surfaces then belong to it
    h.edit_mode("edge")
    h.v.selection = [a, b]
    h.v.group_selection()
    core = h.sc.core
    owners = {read.find(core, f)[0].id for f in (fa, fb)}
    assert len(owners) == 1 and core.objects[next(iter(owners))].kind == "lines", "one common owner"
    assert np.isfinite(read.net_world(core.objects[next(iter(owners))], read.find(core, fa)[1])[0]).all()
