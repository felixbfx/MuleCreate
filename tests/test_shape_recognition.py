"""Rectangle shape recognition (shapes.py): fit the sides instead of a bounding box, orientation without camera
influence (harbour test 09.11.: large rectangles imprecise, orientation seemed arbitrary)."""
import math

import numpy as np

from sketch_machine import shapes
from tests.harness import H


def _hand_rect(w, h, overshoot, angle=0.0, noise=0.0, seed=1):
    """Rectangle as one stroke, overshooting each corner by `overshoot` and coming back (as drawn by hand)."""
    rng = np.random.default_rng(seed)
    c = [(0, 0), (w, 0), (w, h), (0, h)]
    pts = []
    for i in range(4):
        a, b = np.array(c[i], float), np.array(c[(i + 1) % 4], float)
        d = (b - a) / np.linalg.norm(b - a)
        for t in np.linspace(0, 1, 30):
            pts.append(a + (b - a) * t)
        pts.append(b + d * overshoot)  # beyond the corner
    pts.append(np.array(c[0], float) + np.array([0, 0.3 * overshoot]))
    pts = np.array(pts) + rng.normal(0, noise, (len(pts), 2))
    rot = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
    return pts @ rot.T


def test_overdrawn_large_rectangle_keeps_its_size(h: H):
    shape = shapes.recognize(_hand_rect(100.0, 40.0, overshoot=8.0, noise=0.3))
    assert shape is not None and shape["kind"] == "rect", shape
    w, hh = np.abs(np.asarray(shape["p1"]) - np.asarray(shape["p0"]))
    assert abs(w - 100.0) < 2.0 and abs(hh - 40.0) < 2.0, f"size {w:.1f} x {hh:.1f} instead of 100 x 40"


def test_plane_axis_instead_of_screen(h: H):
    """With a plane axis (rotated 30° in the image) a slightly skewed rectangle lies on the axis, not on the
    screen – even if it is nearly screen-parallel."""
    axis = math.radians(30)
    shape = shapes.recognize(_hand_rect(60.0, 30.0, overshoot=2.0, angle=axis + math.radians(2), noise=0.2), [axis])
    assert shape is not None and shape["kind"] == "rect", shape
    diff = (shape["angle"] - axis + math.pi / 4) % (math.pi / 2) - math.pi / 4
    assert abs(diff) < math.radians(1), f"orientation {math.degrees(shape['angle']):.1f}° instead of the plane axis 30°"


# --- Tolerance (Felix 11.12.: "super annoying" – wobbly sides, rectangle not quite closed at the bottom) -------------
def _wobbly_rect(w, h, wobble=0.0, noise=0.0, round_r=0.0, gap=0.0, start=0.1, skew=0.0, bow=0.0, seed=1, n=400):
    """Rectangle by hand as one stroke. Shares of the shorter side m: skew = corners shifted at random, wobble = sides
    swing slowly (several waves per side), noise = jitter, round_r = corner radius, bow = sides bulge outwards (< 0:
    inwards). start: where the stroke begins (share of the perimeter, 0 = bottom left corner, going right along the
    bottom); gap: share of the perimeter the stroke stops short of its start."""
    rng = np.random.default_rng(seed)
    m = min(w, h)
    c = np.array([(0, 0), (w, 0), (w, h), (0, h)], float) + rng.uniform(-skew, skew, (4, 2)) * m
    path = []
    for i in range(4):  # around the corners c[0], c[1] … (rounded as a quadratic Bezier)
        a, b, nx = c[i - 1], c[i], c[(i + 1) % 4]
        d1, d2 = (b - a) / np.linalg.norm(b - a), (nx - b) / np.linalg.norm(nx - b)
        p, q = b - d1 * round_r * m, b + d2 * round_r * m
        for t in np.linspace(0, 1, 12):
            path.append((1 - t) ** 2 * p + 2 * (1 - t) * t * b + t * t * q)
    path = np.array(path + path[:1])
    arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))])
    per = arc[-1]
    t = start * per + np.linspace(0, (1 - gap) * per, n)
    pts = np.stack([np.interp(t % per, arc, path[:, k]) for k in range(2)], axis=1)
    centre = c.mean(axis=0)
    if bow:  # mid of each side moves outwards, the corners stay
        lo, hi = c.min(axis=0), c.max(axis=0)
        u = (pts - lo) / (hi - lo) * 2 - 1
        f = np.where(np.abs(u[:, 0]) > np.abs(u[:, 1]), 1 - u[:, 1] ** 2, 1 - u[:, 0] ** 2)
        d = pts - centre
        pts = pts + d / np.linalg.norm(d, axis=1)[:, None] * (bow * m * f)[:, None]
    tan = np.gradient(pts, axis=0)
    nrm = np.stack([-tan[:, 1], tan[:, 0]], axis=1) / np.maximum(np.linalg.norm(tan, axis=1), 1e-12)[:, None]
    phase = rng.uniform(0, 2 * math.pi, 3)
    swing = sum(np.sin(2 * math.pi * f * t / per + ph) / f for f, ph in zip((5, 9, 14), phase)) / 1.6
    return pts + nrm * (wobble * m * swing)[:, None] + rng.normal(0, noise * m, pts.shape)


_SIZES = ((100.0, 100.0), (160.0, 80.0), (60.0, 120.0))


def _rect_cases(**kw):
    """(label, points) over three sizes and four seeds."""
    return [(f"{w:.0f}x{h:.0f} seed {seed}", _wobbly_rect(w, h, seed=seed, **kw)) for w, h in _SIZES for seed in range(4)]


def _expect_rect(cases, what):
    bad = []
    for label, pts in cases:
        why = {}
        shape = shapes.recognize(pts, why=why)
        if shape is None or shape["kind"] != "rect":
            bad.append(f"{label}: {shape and shape['kind']} – {why.get('reason')} "
                       f"{ {k: round(v, 3) for k, v in why.items() if isinstance(v, float)} }")
    assert not bad, f"{what}: {len(bad)}/{len(cases)} not a rectangle\n" + "\n".join(bad[:4])


def test_rect_open_at_the_bottom(h: H):
    """Gap 5-15 % of the perimeter, the stroke starts and ends at the bottom (also across the corner)."""
    for gap in (0.05, 0.1, 0.15):
        _expect_rect(_rect_cases(gap=gap, start=0.06, noise=0.004), f"gap {gap:.0%} at the bottom")
        _expect_rect(_rect_cases(gap=gap, start=0.0 + gap / 2, noise=0.004), f"gap {gap:.0%} across the corner")


def test_rect_wobbly_and_open(h: H):
    """Wobbly, slightly skewed sides with rounded corners, open at the bottom."""
    _expect_rect(_rect_cases(gap=0.1, start=0.05, wobble=0.06, skew=0.08, round_r=0.15, noise=0.006),
                 "wobbly + open 10 %")
    _expect_rect(_rect_cases(wobble=0.12, skew=0.12, noise=0.01), "strongly wobbly, closed")
    _expect_rect(_rect_cases(bow=0.1, noise=0.005), "sides bulging outwards")
    _expect_rect(_rect_cases(bow=-0.1, noise=0.005), "sides bulging inwards")


def test_rect_rounded_corners(h: H):
    """Corners drawn round (radius up to 30 % of the shorter side) – a square must not become a circle."""
    for r in (0.25, 0.3):
        _expect_rect(_rect_cases(round_r=r, noise=0.004), f"corner radius {r}")
        _expect_rect(_rect_cases(round_r=r, wobble=0.05, noise=0.004), f"corner radius {r}, wobbly")


def _ellipse(a, b, wobble=0.0, gap=0.0, seed=0, n=300):
    rng = np.random.default_rng(seed)
    t = 0.3 + np.linspace(0, 2 * math.pi * (1 - gap), n)
    r = 1 + wobble * sum(np.sin(f * t + p) / f for f, p in zip((3, 5, 8), rng.uniform(0, 6, 3)))
    return np.stack([a * r * np.cos(t), b * r * np.sin(t)], axis=1) + rng.normal(0, 0.003 * a, (n, 2))


def _poly(corners, n=300, close=True, noise=0.0, seed=0):
    c = np.array(corners + corners[:1] if close else corners, float)
    arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))])
    t = np.linspace(0, arc[-1], n)
    pts = np.stack([np.interp(t, arc, c[:, k]) for k in range(2)], axis=1)
    return pts + np.random.default_rng(seed).normal(0, noise, pts.shape)


def test_no_false_rectangles(h: H):
    """Counter-check: these shapes must not become a rectangle."""
    t = np.linspace(0, 1, 300)
    cases = [("circle", _ellipse(50, 50)), ("circle wobbly", _ellipse(50, 50, 0.1, seed=1)),
             ("circle open 10 %", _ellipse(50, 50, gap=0.1)),
             ("ellipse 0.6", _ellipse(50, 30)), ("ellipse 0.45", _ellipse(50, 22)), ("ellipse 0.3", _ellipse(50, 15)),
             ("ellipse 0.45 open 10 %", _ellipse(50, 22, gap=0.1)),
             ("triangle", _poly([(0, 0), (100, 0), (50, 80)], noise=0.5)),
             ("triangle open 10 %", _poly([(10, 0), (100, 0), (50, 80), (0, 0)], close=False, noise=0.5)),
             ("U square", _poly([(0, 100), (0, 0), (100, 0), (100, 100)], close=False, noise=0.5)),
             ("U tall", _poly([(0, 300), (0, 0), (100, 0), (100, 300)], close=False, noise=0.5)),
             ("U tips bent in", _poly([(12, 300), (0, 290), (0, 0), (100, 0), (100, 290), (88, 300)], close=False)),
             ("zigzag", _poly([(0, 0), (30, 60), (60, 0), (90, 60), (120, 0)], close=False, noise=0.5)),
             ("zigzag back", _poly([(0, 0), (40, 60), (80, 0), (120, 60), (80, 50), (40, 10), (5, 5)], close=False)),
             ("S curve", np.stack([100 * t, 30 * np.sin(2 * math.pi * t)], axis=1)),
             ("free loop", np.stack([60 * np.cos(5 * t) + 20 * t, 40 * np.sin(7 * t)], axis=1)),
             ("rounded square = circle-like (r 0.45)", _wobbly_rect(100, 100, round_r=0.45))]
    # scribbles whose ends lie near each other relative to their long stroke (fell through the gap tolerance at first)
    for fx, fy, px, py in ((1.16, 2.15, 2.45, 0.27), (2.01, 2.32, 0.4, 2.2), (2.0, 1.35, 2.18, 4.04), (1.83, 1.73, 3.31, 3.15)):
        cases.append((f"scribble {fx}/{fy}", np.stack([80 * np.sin(fx * 2 * math.pi * t + px) + 30 * t,
                                                         60 * np.sin(fy * 2 * math.pi * t + py)], axis=1)))
    bad = []
    for label, pts in cases:
        why = {}
        shape = shapes.recognize(pts, why=why)
        if shape is not None and shape["kind"] == "rect":
            bad.append(f"{label}: rect {why}")
    assert not bad, "recognized as a rectangle:\n" + "\n".join(bad)


def test_circle_stays_circle(h: H):
    """The circle keeps its own tolerances (closed, slightly oval, wobbly)."""
    for label, pts in [("circle", _ellipse(50, 50)), ("oval 0.8", _ellipse(50, 40)), ("wobbly", _ellipse(50, 50, 0.06))]:
        why = {}
        shape = shapes.recognize(pts, why=why)
        assert shape is not None and shape["kind"] == "circle", f"{label}: {shape and shape['kind']} {why}"


def test_polygons_are_no_rectangles(h: H):
    """Counter-check for the soft corners (review 11.12.): a house pentagon and a hexagon also have four soft corners,
    but straight slanted sides – no rectangle. Octagon likewise."""
    shapes_ = {"house": [(0, 0), (100, 0), (100, 70), (50, 100), (0, 70)],
               "hexagon": [(25, 0), (75, 0), (100, 50), (75, 100), (25, 100), (0, 50)],
               "hexagon wide": [(25, 0), (125, 0), (150, 50), (125, 100), (25, 100), (0, 50)],
               "octagon": [(30, 0), (70, 0), (100, 30), (100, 70), (70, 100), (30, 100), (0, 70), (0, 30)],
               "octagon short diagonals": [(20, 0), (80, 0), (100, 20), (100, 80), (80, 100), (20, 100), (0, 80), (0, 20)]}
    bad = []
    for label, corners in shapes_.items():
        for noise in (0.0, 0.5):
            why = {}
            shape = shapes.recognize(_poly(corners, noise=noise, seed=3), why=why)
            if shape is not None and shape["kind"] == "rect":
                bad.append(f"{label} noise {noise}: rect {why}")
    assert not bad, "polygon recognized as a rectangle:\n" + "\n".join(bad)
