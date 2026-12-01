"""Curve surfaces do not lose their border line (alpaca tank 14.11.): a split border line survives saving and
loading, and the cleanup "Reattach surfaces to their lines" attaches a curve surface whose border line is gone to the
line lying exactly on its border – only if that is unambiguous. On the core a surface names its border lines by id;
a split line becomes a chain of its pieces in the border (tool.surfaces_with_replacement)."""
import os
import tempfile

import numpy as np

from sketch_machine.core import file, read, model
from sketch_machine.core import curve_surface as kf
from sketch_machine.core import tool as wz
from tests import core_build as ka
from tests.harness import H
from tests.test_net import _square_patch


def _split_mid(h, c):
    """Split the line c in the middle (both pieces stay connected; the surface names the chain). -> id of the piece"""
    core = h.sc.core
    o = core.objects[c.oid]
    new = core.new_id()
    geo, repl = wz.split(o.geo, c.id, len(c.line.idx) // 2, new)
    core.write(o.id, geo=geo, surfaces=wz.surfaces_with_replacement(o.surfaces, repl))
    ka.done(h)
    return new


def _edge_y(surf):
    g = np.asarray(surf.grid())
    return g[-1, 1:-1, 1], g[0, 1:-1, 1], g[1:-1, 0, 1], g[1:-1, -1, 1]


def test_split_border_line_survives_saving(h: H):
    surf, border = _square_patch(h)
    new = _split_mid(h, border[2])
    assert (border[2].id, new) in surf._fl.border, f"split: the surface names both pieces ({surf._fl.border})"
    assert read.has_shape(surf._o, surf._fl), "split, surface follows"
    path = os.path.join(tempfile.mkdtemp(), "rand.mule")
    h.save(path)
    o2 = file.open_scene(path)[0].core.objects[surf.oid]
    f2 = o2.surface(surf.id)
    ids = {i for e in f2.border for i in kf.members(e)}
    assert {border[2].id, new} <= ids and all(o2.geo.line(i) is not None for i in ids), f"border lost on loading: {f2.border}"
    assert np.allclose(np.asarray(read.grid_world(o2, f2)), np.asarray(surf.grid())), "same shape after loading"


def _without_border_line(h, surf, c):
    """The border line c is replaced by a new line lying exactly where it was (new id): the surface still names the
    old one, which is gone (as in the alpaca file). -> Ref of the new line"""
    core = h.sc.core
    o = core.objects[surf.oid]
    pts = c.points.copy()
    core.write(o.id, geo=model.without_line(o.geo, c.id))
    new = ka.Ref(h, o.id, ka.line(h, o.id, pts))
    ka.done(h)
    return new


def _relink(h, surf):
    h.v.selection = [surf.id]
    h.v.ws.cleanup_global = False
    h.v.run_cleanup("relink")


def test_cleanup_reattaches_missing_border_line(h: H):
    surf, border = _square_patch(h)
    new = _without_border_line(h, surf, border[2])
    _relink(h, surf)
    assert new.id in read.border_lines(surf._fl), "the line on the border is a border line again"
    before = [e.copy() for e in _edge_y(surf)]
    core = h.sc.core
    o = core.objects[surf.oid]
    core.write(o.id, geo=model.offset(o.geo, new.line.idx, o.geo.P[new.line.idx] + [0, 0.5, 0]))
    ka.done(h)
    moved = [float(np.abs(a - b).max()) for a, b in zip(_edge_y(surf), before)]
    assert max(moved) > 0.4, f"surface does not follow the reattached border line: {moved}"


def test_cleanup_reattaches_chain_of_pieces(h: H):
    """A chain of pieces lying exactly on the held border is the border side again – the same rule as for one line.
    The surface then has the shape of a surface whose split border line was never lost: the core lays a grid point on
    each joint of the border (curve_surface._rest), so the grid moves inside the surface, the surface itself stays."""
    ref, rb = _square_patch(h)
    _split_mid(h, rb[1])
    g_ref = np.array(ref.grid())
    surf, border = _square_patch(h)
    a = _without_border_line(h, surf, border[1])
    b = ka.Ref(h, a.oid, _split_mid(h, a))
    g0 = np.array(surf.grid())
    _relink(h, surf)
    assert (a.id, b.id) in surf._fl.border or (b.id, a.id) in surf._fl.border, "both pieces as border side"
    g = np.asarray(surf.grid())
    assert np.abs(g - g_ref).max() < 1e-6, "same shape as a surface whose split border line was never lost"
    assert np.abs(g[..., 1]).max() < 1e-9 and np.allclose(g.min(axis=(0, 1)), g0.min(axis=(0, 1))) \
        and np.allclose(g.max(axis=(0, 1)), g0.max(axis=(0, 1))), "the surface stays where it was"
    assert h.sc.core.check(strict=True)


def test_cleanup_reattaches_lost_piece(h: H):
    """One piece of a split border side is lost and drawn again: the remaining piece and the new one form the side."""
    surf, border = _square_patch(h)
    piece = ka.Ref(h, surf.oid, _split_mid(h, border[1]))
    new = _without_border_line(h, surf, piece)
    _relink(h, surf)
    assert (border[1].id, new.id) in surf._fl.border or (new.id, border[1].id) in surf._fl.border, surf._fl.border
    assert h.sc.core.check(strict=True)


def test_cleanup_does_not_guess_between_chains(h: H):
    """Two chains fit the gap (a piece lies twice on the border): the side stays open."""
    surf, border = _square_patch(h)
    a = _without_border_line(h, surf, border[1])
    b = ka.Ref(h, a.oid, _split_mid(h, a))
    ka.line(h, a.oid, b.points.copy())
    ka.done(h)
    rim = surf._fl.border
    _relink(h, surf)
    assert surf._fl.border == rim, f"guessed: {surf._fl.border}"


def test_cleanup_does_not_guess(h: H):
    """If the line no longer lies exactly on the border, the side stays open."""
    surf, border = _square_patch(h)
    new = _without_border_line(h, surf, border[2])
    core = h.sc.core
    o = core.objects[surf.oid]
    core.write(o.id, geo=model.offset(o.geo, new.line.idx, o.geo.P[new.line.idx] + [0, 0.2, 0]))
    ka.done(h)
    rim = surf._fl.border
    _relink(h, surf)
    assert surf._fl.border == rim and new.id not in read.border_lines(surf._fl)
