"""Tempo 2 (30.11.): locations of the paint strokes per surface in one evaluation, and opening computes the shapes on
several processor cores – both bit for bit like computing per stroke or serially."""
import os

import numpy as np

from tests import core_build as ka
from tests.harness import H, ROOT, line
from sketch_machine.core import file, read, model


def _surfaces_with_painting(h):
    """An object with a fill surface and a curve surface, with paint strokes on both (also outside the fill net:
    there the cage's mean value coordinates apply) -> (object id, fill surface, curve surface)."""
    h.new_scene()
    oid = ka.object(h)
    P = [(0, 0, 0), (2, 0, 0), (2, 0, 1.5), (0, 0, 1.5)]
    fill = ka.fill_surface(h, oid, [ka.line(h, oid, line(p, q, 7)) for p, q in zip(P, P[1:] + P[:1])])
    Q = [(3, 0, 0), (5, 0, 0), (5, 0.5, 1.5), (3, 0, 1.5)]
    patch = ka.curve_surface(h, oid, [ka.line(h, oid, line(p, q, 9)) for p, q in zip(Q, Q[1:] + Q[:1])])
    o = h.sc.core.objects[oid]
    rng = np.random.default_rng(3)
    rest = np.asarray(o.surface(fill).data["rest"], float)
    lo, hi = rest.min(axis=0), rest.max(axis=0)
    r, m = model.grid(o.surface(patch), o.geo).shape[:2]
    paint = list(o.paint)
    for k in range(12):
        n = int(rng.integers(2, 30))
        if k % 2:
            uv = lo - 0.05 * (hi - lo) + rng.random((n, 2)) * 1.1 * (hi - lo)
            paint.append(model.Stroke(h.sc.core.new_id(), np.full(n, 0.02), on_surface=(fill, uv)))
        else:
            uv = rng.random((n, 2)) * [r - 1, m - 1]
            paint.append(model.Stroke(h.sc.core.new_id(), np.full(n, 0.02), on_surface=(patch, uv)))
    h.sc.core.write(oid, paint=tuple(paint))
    ka.done(h)
    return oid, fill, patch


def test_locations_the_paint_strokes_per_surface_bundled(h: H):
    """read.local evaluates all paint strokes of a surface whose location is missing from the compute result in ONE call –
    the same numbers as Object.stroke_points per stroke. A write that does not touch the surface (a free
    line) computes no location anew: brief and export (read.points, read.parts) read the same points as the
    display (before: everything anew, per stroke – 12 s for the harbour scene's brief export)."""
    oid, fill, patch = _surfaces_with_painting(h)
    core = h.sc.core
    o = core.objects[oid]
    for s in o.paint:
        single = o.stroke_points(s)
        assert np.array_equal(read.local(o, s), single), "bundled differs from per stroke"
        assert np.array_equal(read.points(o, s), o.transform.world(single))
    free = ka.line(h, oid, line((0, 2, 0), (1, 2, 0), 4))
    ka.done(h)
    n = model.COUNTER["lokal"]
    o = core.objects[oid]
    for t in read.parts(o):
        read.points(o, t)
    assert model.COUNTER["lokal"] == n, "a free line: no paint stroke computes its location anew"
    P = o.geo.P.copy()
    border = o.surface(fill).border[0]
    border = border[0] if isinstance(border, tuple) else border
    idx = o.geo.line(border).idx
    P[idx] += (0, 0.1, 0)
    core.write(oid, geo=model.offset(o.geo, idx, P[idx]))
    core.step()
    o = core.objects[oid]
    for s in o.paint:
        assert np.array_equal(read.local(o, s), o.stroke_points(s))
    on_fill = sum(s.on_surface[0] == fill for s in o.paint)
    assert model.COUNTER["lokal"] == n + on_fill, "only the paint strokes of the moved surface compute anew"
    assert free


def _equal(a, b, where="Ergebnis"):
    """Deep and bit for bit: same types, same fields (dtype, shape, numbers), same keys in the same order."""
    assert type(a) is type(b), f"{where}: {type(a).__name__} / {type(b).__name__}"
    if isinstance(a, np.ndarray):
        assert a.dtype == b.dtype and a.shape == b.shape and np.array_equal(a, b, equal_nan=True), where
        assert not a.flags.writeable, f"{where}: beschreibbar"
        return
    if isinstance(a, model.Result):
        a, b = vars(a), vars(b)
    if isinstance(a, dict):
        assert list(a) == list(b), f"{where}: keys"
        for k in a:
            _equal(a[k], b[k], f"{where}.{k}")
    elif isinstance(a, (list, tuple)):
        assert len(a) == len(b), f"{where}: length"
        for i, (x, y) in enumerate(zip(a, b)):
            _equal(x, y, f"{where}[{i}]")
    else:
        assert a == b or (a != a and b != b), f"{where}: {a!r} / {b!r}"


def test_shapes_on_open_distributed_bit_equal(h: H):
    """Opening computes the shapes of the shown surfaces and the locations of the paint strokes on them in several processes
    (core/precompute.py). Result: the same numbers as serially, bit for bit; none of it is in the file."""
    from sketch_machine.core import precompute
    if not precompute.worker():
        return "only one core: serial"
    oid, fill, patch = _surfaces_with_painting(h)
    for k in range(6):  # plus a series of further surfaces (distributing only starts at a few)
        x = 6 + 2.5 * k
        P = [(x, 0, 0), (x + 2, 0, 0), (x + 2, 0.3 * k, 1.5), (x, 0, 1.5)]
        lids = [ka.line(h, oid, line(p, q, 6)) for p, q in zip(P, P[1:] + P[:1])]
        (ka.fill_surface if k % 2 else ka.curve_surface)(h, oid, lids)
    ka.done(h)
    path = os.path.join(ROOT, "tests", "_out", "vorrechnen.mule")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    h.save(path)
    old = precompute.WORTH_MS
    try:
        precompute.WORTH_MS = 10 ** 9
        serial, _ = file.open_scene(path)
        precompute.WORTH_MS = 0
        n = precompute.COUNTER["verteilt"]
        distributed, _ = file.open_scene(path)
        assert precompute.COUNTER["verteilt"] - n == 8, "all surfaces came from the processes"
    finally:
        precompute.WORTH_MS = old
    o, q = distributed.core.objects[oid], serial.core.objects[oid]
    for fl, fq in zip(o.surfaces, q.surfaces):
        hit = o.geo.__dict__["_ergebnisse"][fl.id]
        assert hit[0] is fl, "entered at the session's record"
        _equal(hit[1], model.result(fq, q.geo))
    for s, r in zip(o.paint, q.paint):
        _equal(s.__dict__["_abg"]["lokal"][1], read.local(q, r), "Malstrich")
    n = model.COUNTER["gitter"]
    for fl in o.surfaces:
        model.result(fl, o.geo)
    assert model.COUNTER["gitter"] == n, "the session computes nothing afterwards"
