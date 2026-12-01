"""Converting (Alt+C) on the core (core/convert.py): symmetry and array become real geometry – cut, mirrored,
welded, copied; one undo step."""
import numpy as np

from sketch_machine.i18n import tr
from tests import core_build as ka
from tests.harness import H, Qt, line
from sketch_machine import generators
from sketch_machine.core import read


def _gen(h, kind, **params):
    """A generator at the origin -> its id."""
    h.new_scene()
    return ka.null(h, kind.capitalize(), kind=kind, **params)


def _convert(h, gid):
    h.edit_mode("edge")
    h.v.selection = [gid]
    h.v._changed()
    h.key(Qt.Key_C, Qt.AltModifier)
    return h.sc.core.objects[gid]


def _square_fill(h, parent, x0, x1, z0=0.0, z1=1.0, n=9):
    """A square fill surface in its own line object under parent -> (object id, surface id)."""
    oid = ka.object(h, parent=parent)
    P = [np.array(p, float) for p in ([x0, 0, z0], [x1, 0, z0], [x1, 0, z1], [x0, 0, z1])]
    lids = [ka.line(h, oid, line(p, q, n)) for p, q in zip(P, P[1:] + P[:1])]
    fid = ka.fill_surface(h, oid, lids)
    ka.done(h)
    return oid, fid


def _lines(h):
    return [(o, ln) for o in h.sc.core.objects.values() if o.kind == "lines" for ln in o.geo.lines]


def _surfaces(h):
    return [(o, fl) for o in h.sc.core.objects.values() if o.kind == "lines" for fl in o.surfaces]


def _x(o, ln):
    return o.world()[ln.idx][:, 0]


def test_line_cut_mirrored_welded(h: H):
    g = _gen(h, "symmetry")
    oid = ka.object(h, parent=g)
    ka.line(h, oid, line([-0.5, 0, 0.3], [1.5, 0, 0.3], 21))
    ka.done(h)
    steps = len(h.sc.core._undo)
    null = _convert(h, g)
    assert read.null_kind(null) == "null" and not null.settings.get("params"), "generator becomes a plain null"
    assert len(h.sc.core._undo) == steps + 1, "one undo step"
    lines = _lines(h)
    assert len(lines) == 2, f"original (cut) + mirror image: {len(lines)}"
    assert len({o.id for o, _ln in lines}) == 1, "converting a symmetry gives one object"
    right = next((o, ln) for o, ln in lines if _x(o, ln).max() > 1)
    left = next((o, ln) for o, ln in lines if _x(o, ln).min() < -1)
    assert _x(*right).min() > -1e-9 and _x(*left).max() < 1e-9
    k_r, k_l = int(np.argmin(np.abs(_x(*right)))), int(np.argmin(np.abs(_x(*left))))
    assert right[1].idx[k_r] == left[1].idx[k_l], "seam point is one point (welded)"
    right[0].geo.check(strict=True)
    h.v.undo()
    assert read.null_kind(h.sc.core.objects[g]) == "symmetry" and len(_lines(h)) == 1, "Undo: generator with the original"


def test_surface_mirrored_seam_shared(h: H):
    g = _gen(h, "symmetry")
    oid, fid = _square_fill(h, g, 0, 1)
    _convert(h, g)
    s = _surfaces(h)
    assert len(s) == 2
    o = h.sc.core.objects[oid]
    orig = o.surface(fid)
    copy = next(fl for _o, fl in s if fl.id != fid)
    assert read.net_world(o, copy)[0][:, 0].max() < 1e-6 and read.net_world(o, orig)[0][:, 0].min() > -1e-6
    assert len(_lines(h)) == 7, f"the edge on the plane exists only once: {len(_lines(h))} lines"
    seam = next(ln for _o, ln in _lines(h) if np.abs(_x(o, ln)).max() < 1e-9)
    assert seam.id in [i for e in copy.border for i in (e if isinstance(e, tuple) else (e,))], "the copy hangs on the seam"
    o.geo.check(strict=True)


def test_surface_across_the_plane_gets_a_seam(h: H):
    g = _gen(h, "symmetry")
    oid, fid = _square_fill(h, g, -0.4, 1.0)
    _convert(h, g)
    assert h.v.ws.notice[0].count(tr("{0} surface(s) rebuilt with a seam").split("{0} ")[1]) == 1, h.v.ws.notice[0]
    o = h.sc.core.objects[oid]
    assert read.net_world(o, o.surface(fid))[0][:, 0].min() > -1e-6, "the original ends at the plane"
    copy = next(fl for _o, fl in _surfaces(h) if fl.id != fid)
    assert read.net_world(o, copy)[0][:, 0].max() < 1e-6
    assert all(_x(o, ln).min() > -1e-6 or _x(o, ln).max() < 1e-6 for _o, ln in _lines(h)), \
        "no line runs across the plane any more"


def test_curve_surface_across_the_plane(h: H):
    from scipy.spatial import cKDTree
    g = _gen(h, "symmetry")
    oid = ka.object(h, parent=g)
    t = np.linspace(0, 1, 15)
    lids = [ka.line(h, oid, np.column_stack([-0.5 + 2 * t, np.sin(np.pi * t) * 0.3, np.zeros_like(t)])),
            ka.line(h, oid, line([1.5, 0, 0], [1.5, 0, 1], 9)),
            ka.line(h, oid, np.column_stack([1.5 - 2 * t, np.sin(np.pi * t) * 0.3, np.ones_like(t)])),
            ka.line(h, oid, line([-0.5, 0, 1], [-0.5, 0, 0], 9))]
    fid = ka.curve_surface(h, oid, lids)
    ka.done(h)
    o = h.sc.core.objects[oid]
    n, p0 = generators.mirror_plane(h.sc.core.objects[g])
    v, tris = read.net_world(o, o.surface(fid))[:2]
    v, _t = generators.clip_mesh(v, tris, n, p0)  # what the instances showed: the kept half and its mirror image
    r = generators.reflection(n, p0)
    shown = np.vstack([v, v @ r[:3, :3].T + r[:3, 3]])
    _convert(h, g)
    assert tr("{0} surface(s) rebuilt with a seam").split("{0} ")[1] in h.v.ws.notice[0], h.v.ws.notice[0]
    o = h.sc.core.objects[oid]
    assert read.net_world(o, o.surface(fid))[0][:, 0].min() > -1e-6
    assert len(_surfaces(h)) == 2
    real = np.vstack([read.net_world(x, fl)[0] for x, fl in _surfaces(h)])
    dev = cKDTree(shown).query(real)[0].max() / float(np.linalg.norm(np.ptp(shown, axis=0)))
    assert dev < 0.01, f"real geometry matches the display: deviation {dev:.4f}"


def test_array_becomes_real(h: H):
    g = _gen(h, "array", mode="radial", count=4)
    _square_fill(h, g, 1, 2)
    _convert(h, g)
    assert len(_surfaces(h)) == 4 and len(_lines(h)) == 16, (len(_surfaces(h)), len(_lines(h)), h.v.ws.notice[0])
    centers = sorted(tuple(np.round(read.net_world(o, fl)[0].mean(axis=0), 3)) for o, fl in _surfaces(h))
    assert len(set(centers)) == 4, centers
    assert all(o.parent == g for o, _fl in _surfaces(h)), "copies are inside the null as well"


def test_nested_inner_first(h: H):
    arr = _gen(h, "array", mode="linear", count=3, offset=[0, 0, 2])
    sym = ka.null(h, "Sym", kind="symmetry", parent=arr)
    oid = ka.object(h, parent=sym)
    ka.line(h, oid, line([0.2, 0, 0], [1, 0, 0], 5))
    ka.done(h)
    _convert(h, arr)
    core = h.sc.core
    assert not [o for o in core.objects.values() if o.kind == "null" and read.null_kind(o) != "null"], \
        "all generators inside are converted"
    assert len(_lines(h)) == 6, ([np.round(o.world()[ln.idx[[0, -1]]], 3).tolist() for o, ln in _lines(h)], h.v.ws.notice[0])
    zs = sorted({round(float(o.world()[ln.idx[0], 2]), 6) for o, ln in _lines(h)})
    assert zs == [0, 2, 4]


def test_converted_saving(h: H):
    g = _gen(h, "symmetry")
    _square_fill(h, g, 0, 1)
    _convert(h, g)
    again = ka.reopened(h.sc)
    s = [(o, fl) for o in again.core.objects.values() if o.kind == "lines" for fl in o.surfaces]
    lines = [ln for o in again.core.objects.values() if o.kind == "lines" for ln in o.geo.lines]
    assert len(s) == 2 and len(lines) == 7
    assert all(read.net_world(o, fl) is not None for o, fl in s)
