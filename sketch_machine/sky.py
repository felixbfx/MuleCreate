"""Sky mode: the background as a sky driven by the scene's sun (Felix 10.12.: "like dark and light mode, also a sky
mode – when the sun is low the sky looks as it should").

Not a physical model yet: a few colours that follow the sun's elevation (day blue, golden hour, sunset, dusk, night),
in display values, painted per pixel by SKY_FS (render/common.py): zenith → horizon gradient, warmer on the sun's side,
a glow and a disc around the sun, below the horizon a muted ground haze. The haze (atmosphere.py) takes the horizon
colour in sky mode, so distant things melt into the sky."""
import math

from . import light


def _mix(a, b, t):
    t = min(max(t, 0.0), 1.0)
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _smooth(e0, e1, x):
    t = min(max((x - e0) / (e1 - e0), 0.0), 1.0)
    return t * t * (3 - 2 * t)


# control colours by sun elevation (degrees): zenith, horizon away from the sun, horizon toward the sun
DAY = ((0.30, 0.52, 0.86), (0.74, 0.84, 0.94), (0.86, 0.90, 0.95))
GOLDEN = ((0.30, 0.46, 0.78), (0.78, 0.80, 0.86), (0.98, 0.82, 0.60))
SUNSET = ((0.22, 0.30, 0.56), (0.62, 0.56, 0.66), (1.00, 0.56, 0.32))
DUSK = ((0.08, 0.11, 0.24), (0.26, 0.24, 0.36), (0.55, 0.32, 0.30))
NIGHT = ((0.02, 0.03, 0.07), (0.05, 0.07, 0.12), (0.06, 0.08, 0.13))
_STOPS = ((-18.0, NIGHT), (-6.0, DUSK), (0.0, SUNSET), (8.0, GOLDEN), (25.0, DAY))


def colors(sun):
    """{zenith, horizon, toward, ground, sun, glow, disc} for SKY_FS – sun = (azimuth, elevation)."""
    el = float(sun[1])
    if el <= _STOPS[0][0]:
        z, h, t = _STOPS[0][1]
    elif el >= _STOPS[-1][0]:
        z, h, t = _STOPS[-1][1]
    else:
        for (e0, c0), (e1, c1) in zip(_STOPS[:-1], _STOPS[1:]):
            if el <= e1:
                k = _smooth(e0, e1, el)
                z, h, t = (_mix(a, b, k) for a, b in zip(c0, c1))
                break
    day = _smooth(-8.0, 10.0, el)
    ground = _mix((0.04, 0.05, 0.07), (0.62, 0.64, 0.62), day)
    sun_col = light.color(sun)
    return {"zenith": z, "horizon": h, "toward": t, "ground": _mix(ground, h, 0.35),
            "sun": tuple(float(x) for x in light.direction(sun)), "glow": tuple(c * (0.35 + 0.25 * (1 - day)) for c in
                                                                              sun_col),
            "disc": tuple(0.9 + 0.1 * c for c in sun_col) if el > -1.0 else (0.0, 0.0, 0.0)}  # a bright white ball


def horizon(sun):
    """Colour of the horizon (the haze in sky mode): between the side away from and toward the sun."""
    c = colors(sun)
    return _mix(c["horizon"], c["toward"], 0.3)


def at(sun, d):
    """Sky colour in direction d (unit vector) – the same formula as SKY_FS, for tests."""
    c = colors(sun)
    s = c["sun"]
    up = d[1]
    cos = sum(a * b for a, b in zip(d, s))
    flat_cos = (d[0] * s[0] + d[2] * s[2]) / max(math.hypot(d[0], d[2]) * math.hypot(s[0], s[2]), 1e-6)
    hor = _mix(c["horizon"], c["toward"], (max(flat_cos, 0.0)) ** 2)
    if up >= 0:
        rgb = _mix(hor, c["zenith"], max(up, 0.0) ** 0.55)
    else:
        rgb = _mix(hor, c["ground"], _smooth(0.0, 0.25, -up))
    g = max(cos, 0.0) ** 6 * 0.6 + max(cos, 0.0) ** 64 * 0.6
    rgb = tuple(min(1.0, a + b * g) for a, b in zip(rgb, c["glow"]))
    if cos > 0.9998 and up > -0.01:
        rgb = c["disc"]
    return rgb
