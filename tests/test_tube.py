"""Tubes and rings as a curve net: cross sections and longitudinal lines form the rest shape (closed Gordon surface).
A dragged longitudinal line shapes the surface exactly and round – no rib only at the line, the neighbourhood follows
smoothly; the cross sections stay where they are, and the seam is smooth."""
import numpy as np

from sketch_machine.core import surfaces, read, model
from sketch_machine.core import curve_surface as kf
from tests import core_build as ka
from tests.harness import H
from tests.test_loft import _F, _dist_to_mesh, _size


class _Loft(_F):
    """A loft of the core over its ids: grid and net in the world, its longitudinal lines [(line id, column)]."""

    @property
    def span(self):
        return self._fl.data["span"]

    @property
    def rails(self):
        return [(kf.members(self._fl.border[ri])[0], col) for ri, col in self._fl.data["rails"]]

    @property
    def gordon(self):
        """Is the loft computed as a curve net (all longitudinal lines meet every cross section in a shared point)?"""
        return model.result(self._fl, self._o.geo).net is not None


def _tube(h: H, ring=False):
    """Tube from three circles or ring from four, lofted with longitudinal lines (core/loft_surface.py, view direction
    as given). -> (_Loft, [Ref] of the cross sections)"""
    oid = ka.object(h)
    t = np.linspace(0, 2 * np.pi, 33)
    if ring:  # ring around the y axis made of four circles
        pts = []
        for a in np.arange(4) * np.pi / 2:
            rad = np.array([np.cos(a), 0, np.sin(a)])
            pts.append(3 * rad + np.cos(t)[:, None] * rad + np.sin(t)[:, None] * np.array([0, 1.0, 0]))
    else:
        pts = [np.stack([np.cos(t), np.full_like(t, y), np.sin(t)], 1) for y in (0.0, 2.0, 4.0)]
    secs = [ka.line(h, oid, p) for p in pts]
    core = h.sc.core
    o = core.objects[oid]
    projection = np.array([0.3, 1.0, 0.2]) if ring else np.array([0.3, 0.4, 1.0])
    geo, fl, text = surfaces.loft(o.geo, core.new_id(), "Loft", [[i] for i in secs], core.new_id, wrap=ring, projection=projection)
    assert fl is not None, text
    core.write(oid, geo=geo, surfaces=o.surfaces + (fl,))
    ka.done(h)
    return _Loft(h, oid, fl.id), [ka.Ref(h, oid, i) for i in secs]


def _pull(h: H, lo, ring):
    """Pull the first longitudinal line outwards between the first and second cross section (it stays at the cross sections).
    -> (longitudinal line, pull direction)"""
    rail = ka.Ref(h, lo.oid, lo.rails[0][0])
    p = rail.points
    if ring:
        s = (np.arctan2(p[:, 2], p[:, 0]) % (2 * np.pi)) / (np.pi / 2)
        d = np.array([0, 1.0, 0])
    else:
        s = p[:, 1] / 2
        d = p[len(p) // 4] * np.array([1, 0, 1])
        d /= np.linalg.norm(d)
    w = np.where(s < 1, np.sin(np.pi * s) ** 2, 0.0)
    core = h.sc.core
    o = core.objects[lo.oid]
    k = np.flatnonzero(w > 0)
    core.write(o.id, geo=model.offset(o.geo, rail.line.idx[k], o.transform.local((p + 0.8 * w[:, None] * d)[k])))
    ka.done(h)
    return rail, d


def _check(h: H, lo, secs, ring):
    assert lo.gordon, "tube/ring as a curve net (all longitudinal lines connected to the cross sections)"
    assert all(set(ka.Ref(h, lo.oid, cid).line.idx.tolist()) & set(s.line.idx.tolist()) for cid, _ in lo.rails for s in secs)
    before = np.array(lo.grid())
    rail, d = _pull(h, lo, ring)
    verts, tris = (np.asarray(x) for x in lo.fill_mesh()[:2])
    size = _size(verts)
    off = _dist_to_mesh(rail.points, verts, tris).max() / size
    assert off < 0.005, f"surface passes through the dragged longitudinal line (grid resolution) ({off:.2%} off)"
    for s in secs:
        assert _dist_to_mesh(s.points, verts, tris).max() / size < 0.002, "cross sections stay on the surface"
    # round instead of rib: at the longitudinal line the surface bends across hardly more than next to it (old: 1.4 to 3.7 times;
    # measured over two columns – the drawn circles are polygons, which is noisy from column to column)
    g = np.asarray(lo.grid())
    col, row = lo.rails[0][1], lo.span // 2
    bend = lambda c: float(np.linalg.norm(g[row, c - 2] - 2 * g[row, c] + g[row, c + 2]))
    near = max(bend(c) for c in (col - 6, col - 4, col - 2, col + 2, col + 4, col + 6))
    assert float(np.dot(g[row, col] - before[row, col], d)) > 0.5, "the surface follows the drag"
    assert bend(col) < 1.35 * near, f"bulge instead of rib (kink {bend(col):.3f}, next to it {near:.3f})"
    # seam (last column -> first) without a kink: neighbour distances even
    step = np.linalg.norm(np.diff(np.concatenate([g, g[:, :1]], axis=1), axis=1), axis=2)
    assert step[:, -1].max() < 2.5 * np.median(step), "seam smooth"


def test_tube_longitudinal_line_shapes_round(h: H):
    lo, secs = _tube(h)
    _check(h, lo, secs, False)


def test_ring_longitudinal_line_shapes_round(h: H):
    lo, secs = _tube(h, ring=True)
    _check(h, lo, secs, True)


def test_donut_from_four_circles(h: H):
    """Four circles around an axis, ring loft: a round donut (circular arcs blended – with Catmull-Rom it was a
    rhombus, 46 % off the torus), without a kink at the cross sections and at the seam."""
    lo, secs = _tube(h, ring=True)
    assert lo.gordon
    v = np.asarray(lo.fill_mesh()[0])
    rho = np.hypot(v[:, 0], v[:, 2])
    err = np.abs(np.hypot(rho - 3, v[:, 1]) - 1).max()
    assert err < 0.015, f"{err:.1%} off the torus (the drawn circles are polygons of 33 points)"
    g = np.asarray(lo.grid())  # lengthwise: row 0 = last row (seam); kink across the cross sections and the seam
    ring = np.concatenate([g[:-1], g[:1]])
    for r in range(0, len(g) - 1, lo.span):
        prev, nxt = ring[(r - 1) % (len(g) - 1)], ring[r + 1]
        ang = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", ring[r] - prev, nxt - ring[r])
                                           / np.linalg.norm(ring[r] - prev, axis=1)
                                           / np.linalg.norm(nxt - ring[r], axis=1), -1, 1)))
        step = 360 / (len(g) - 1)
        assert ang.max() < 2.5 * step, f"kink at the cross section (row {r}): {ang.max():.1f}° (circle: {step:.1f}° per row)"
