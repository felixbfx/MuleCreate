"""Array: copies as instances – circle around the null, linear, along a line; rotation, randomness (fixed per copy).
Built on the core (tests/core_build.py), read from the core."""
import numpy as np

from tests import core_build as ka
from tests.harness import H, line
from sketch_machine import arrays


def _array_with_line(h, a, b, **params):
    oid = ka.object(h)
    ka.line(h, oid, line(a, b, 5))
    ka.done(h)
    h.edit_mode("edge")
    h.v.set_selection([oid])
    arr = ka.CoreNull(h, h.v.create_null("array"))
    arr.params.update(params)
    return oid, arr


def _drawn(h):
    return [e[0] for e in h.v._stroke_draw_list() if len(e[0]) > 1]


def _matrices(h, arr):
    core = h.sc.core
    return arrays.matrices(core, core.objects[arr.id])


def test_circle(h: H):
    oid, arr = _array_with_line(h, [1, 0, 0], [2, 0, 0], mode="radial", count=4)
    lines = _drawn(h)
    assert len(lines) == 4
    ends = sorted(tuple(np.round(p[-1], 6)) for p in lines)
    assert ends == sorted([(2, 0, 0), (0, 0, -2), (-2, 0, 0), (0, 0, 2)]), ends
    assert np.allclose(ka.world(h, oid)[0][-1], [2, 0, 0]), "original stays"
    arr.params.update(angle=90.0, count=3)  # not full: first and last copy at the ends of the angle
    ends = sorted(tuple(np.round(p[-1], 6)) for p in _drawn(h))
    assert ends == sorted([(2, 0, 0), (np.round(2 * np.cos(np.pi / 4), 6), 0, np.round(-2 * np.sin(np.pi / 4), 6)),
                           (0, 0, -2)]), ends


def test_linear(h: H):
    _, arr = _array_with_line(h, [0, 0, 0], [1, 0, 0], mode="linear", count=3, offset=[0, 0, 2])
    starts = sorted(tuple(np.round(p[0], 6)) for p in _drawn(h))
    assert starts == [(0, 0, 0), (0, 0, 2), (0, 0, 4)], starts


def test_along_line_with_up(h: H):
    from sketch_machine.core.model import Transform
    core = h.sc.core
    path = ka.object(h)
    p_line = ka.line(h, path, line([0, 0, 0], [0, 0, 4], 9))  # path along z
    up_line = ka.line(h, path, line([0, 1, 0], [0, 1, 4], 9))  # up line above it
    _, arr = _array_with_line(h, [0, 0, 0], [0, 0.5, 0], mode="line", count=3, path=p_line, up=up_line)
    # x = direction of travel: original = first copy
    core.write(arr.id, transform=Transform(np.column_stack([[0, 0, 1.0], [0, 1.0, 0], [-1.0, 0, 0]]), core.objects[arr.id].transform.t))
    core.step()
    mats = _matrices(h, arr)
    assert len(mats) == 3, f"original + 2 copies (the first would lie exactly on it): {len(mats)}"
    tips = sorted(tuple(np.round(arrays.transform(m, [0, 0.5, 0]), 6)) for m in mats)
    assert tips == [(0, 0.5, 0), (0, 0.5, 2), (0, 0.5, 4)], tips
    ka.line(h, path, line([0, 2, 4.0], [0, 2, 6.0], 3))  # uninvolved line: nothing changes
    ka.done(h)
    assert len(_matrices(h, arr)) == 3


def test_rotation_and_randomness_fixed(h: H):
    _, arr = _array_with_line(h, [1, 0, 0], [2, 0, 0], mode="linear", count=4, offset=[0, 0, 1], spin=90.0)
    m = _matrices(h, arr)
    tip = arrays.transform(m[1], [2, 0, 0])
    assert np.allclose(tip, [1.5, 0, 1.5]) or np.allclose(tip, [1.5, 0, 0.5]), f"copy 1 rotated about up: {tip}"
    arr.params.update(spin=0.0, rand_rot=0.5, rand_off=0.3, seed=7)
    a = _matrices(h, arr)
    b = _matrices(h, arr)
    assert all(np.allclose(x, y) for x, y in zip(a, b)), "same seed: same copies"
    arr.params["count"] = 6
    c = _matrices(h, arr)
    assert all(np.allclose(x, y) for x, y in zip(a, c[:4])), "more copies do not reshuffle the existing ones"
    arr.params["off_axes"] = [False, False, False]
    arr.params["rot_axes"] = [False, False, False]
    d = _matrices(h, arr)
    assert np.allclose(arrays.transform(d[2], [1, 0, 0]), [1, 0, 2]), "all axes off: no randomness"


def test_surface_in_array_with_own_id(h: H):
    oid = ka.object(h)
    P = [np.array(p, float) for p in ([1, 0, 0], [2, 0, 0], [2, 0, 1], [1, 0, 1])]
    fid = ka.fill_surface(h, oid, [ka.line(h, oid, line(p, q, 5)) for p, q in zip(P, P[1:] + P[:1])])
    ka.done(h)
    h.edit_mode("face")
    h.v.set_selection([oid, fid])
    arr = ka.CoreNull(h, h.v.create_null("array"))
    arr.params.update(mode="radial", count=3)
    ents = h.v._surface_draw_list()
    assert len(ents) == 3 and len({e["id"] for e in ents}) == 3
    ents2 = h.v._surface_draw_list()
    assert all(a["verts"] is b["verts"] for a, b in zip(ents, ents2)), "unchanged copies: the same arrays (buffers)"


def test_many_copies_stay_cached(h: H):
    """Regression (11 s per frame): more entries than the old cache held – every frame recomputed everything."""
    oid = ka.object(h)
    for k in range(300):
        ka.line(h, oid, line([k * 0.01, 0, 0], [k * 0.01, 0.1, 0], 3), connect=False)
    ka.done(h)
    h.edit_mode("edge")
    h.v.set_selection([oid])
    arr = ka.CoreNull(h, h.v.create_null("array"))
    arr.params.update(mode="linear", count=20, offset=[0, 0, 1])
    a = h.v._stroke_draw_list()
    b = h.v._stroke_draw_list()
    assert len(a) == 6000 and all(x[0] is y[0] for x, y in zip(a, b)), "same copies: the same arrays (no recomputation)"
