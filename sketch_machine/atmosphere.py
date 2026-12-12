"""Atmosphere: haze and fog over everything in the view, by distance and height (Felix 10.12.: "a standard volume to turn
on, denser or thinner – depth, haze, fog"; global over every display: strokes, painting, surfaces, meshes, pictures,
the paper behind them).

The model is Unreal's exponential height fog, solved per pixel (render/common.py FOG_LIB) – no volume: the density at
height y is density · exp(−falloff · (y − base)), integrated along the view ray from the start distance to the point.
The artist sees it in words people use: visibility (how far one sees, density = 3 / visibility) and haze height
(falloff = 1 / height). The values belong to the scene (object 0, "atmosphere"); on/off does not (workspace.fog_on,
like the light). Pictures for the Sketch Brief, note boards and live parts never carry it (viewport.clean_image(fog=False));
the MCP tool render_view shows the view as the artist sees it, with haze if it is on."""
import math

from . import light, theme

KEY = "atmosphere"
HAZE = (0.78, 0.83, 0.88)  # colour of clear-day haze (light blue-grey) – the auto colour leans to it
DEFAULT = {"visibility": 2500.0, "height": 100.0, "base": 0.0, "start": 0.0, "color": None, "max": 0.85, "glow": 0.4}
PRESETS = (  # (name, values) – the menu offers them
    ("Light haze", {"visibility": 2500.0, "height": 100.0, "base": 0.0, "start": 0.0, "max": 0.85, "glow": 0.4}),
    ("Haze", {"visibility": 1200.0, "height": 50.0, "base": 0.0, "start": 0.0, "max": 0.9, "glow": 0.45}),
    ("Fog", {"visibility": 200.0, "height": 20.0, "base": 0.0, "start": 0.0, "max": 1.0, "glow": 0.2}),
    ("Morning fog", {"visibility": 75.0, "height": 3.0, "base": 0.0, "start": 0.0, "max": 1.0, "glow": 0.3}),
)
VISIBILITY = (20.0, 20000.0)  # slider range (logarithmic), metres
HEIGHT = (0.5, 2000.0)
START = (0.0, 500.0)
GLOW_EXP = 8.0


def settings(core):
    """The atmosphere of the scene: DEFAULT with what object 0 says."""
    o = core.objects.get(0)
    s = (o.settings.get(KEY) if o is not None else None) or {}
    out = dict(DEFAULT)
    out.update({k: v for k, v in dict(s).items() if k in DEFAULT})
    return out


def auto_color(sun=None):
    """Haze colour that suits the background (paper: blue-grey haze, chalkboard: a lifted board, sky: its horizon)."""
    if theme.sky:
        from . import sky
        return sky.horizon(sun or light.SUN_DEFAULT)
    p = theme.rgb(theme.PAPER)
    return tuple(min(1.0, a * 0.4 + b * 0.6) for a, b in zip(p, HAZE))


def color(s, sun=None):
    c = s.get("color")
    return tuple(float(x) for x in c)[:3] if c else auto_color(sun)


def uniforms(s, sun):
    """What the renderer passes to FOG_LIB (renderer.fog): s = settings(core), sun = (azimuth, elevation)."""
    density = 3.0 / max(float(s["visibility"]), 1e-3)
    falloff = 1.0 / max(float(s["height"]), 1e-3)
    glow = float(s["glow"])
    sun_col = light.color(sun)
    return {"a": (density, falloff, float(s["base"]), max(float(s["start"]), 0.0)),
            "b": (*color(s, sun), min(max(float(s["max"]), 0.0), 1.0)),
            "glow": (*(c * glow for c in sun_col), GLOW_EXP),
            "sun": tuple(float(x) for x in light.direction(sun))}


SHADOW_PATH = 60.0  # metres: the longest haze column the sunlight crosses (haze without a height falloff)
SUN_MIN = 0.1       # sin(elevation) floor: a sun at the horizon still finds an end to the haze


def shadow_haze(a, sun_y):
    """What render/common.py haze_soft needs: (optical depth to the sun per unit of density, falloff, base). The
    sunlight reaching a point crosses the haze above it on a slant: the density thins with height
    (density · exp(−falloff · (y − base))), so the column up to the sun holds density(y) / (falloff · sin(elevation)) –
    a low fog layer (morning fog) scatters little of a high sun and near shadows stay; deep or thick haze, or a low sun,
    turns the sunlight diffuse and the shadows go. a = uniforms(...)["a"], sun_y = height of the direction to the sun."""
    density, falloff, base = (float(x) for x in a[:3])
    if density <= 0.0:
        return (0.0, 0.0, 0.0)
    column = min(1.0 / max(falloff, 1e-6), SHADOW_PATH) / max(float(sun_y), SUN_MIN)
    return (density * column, falloff, base)


def amount(s, eye, p):
    """How much haze lies in front of world point p seen from eye (the same formula as FOG_LIB, for tests)."""
    u = uniforms(s, light.SUN_DEFAULT)
    density, falloff, base, start = u["a"]
    d = [b - a for a, b in zip(eye, p)]
    length = math.sqrt(sum(x * x for x in d))
    far = max(length - start, 0.0)
    if far <= 0.0:
        return 0.0
    sy = eye[1] + d[1] * (length - far) / max(length, 1e-6)
    x = max(-60.0, min(60.0, falloff * (p[1] - sy)))
    shape = 1.0 - 0.5 * x if abs(x) < 1e-4 else (1.0 - math.exp(-x)) / x
    tau = density * math.exp(max(-60.0, min(60.0, -falloff * (sy - base)))) * far * shape
    return min(1.0 - math.exp(-max(tau, 0.0)), u["b"][3])


def to_slider(value, lo, hi):
    """Logarithmic slider 0..1000 for a value in [lo, hi]."""
    v = min(max(float(value), lo), hi)
    return int(round(1000 * math.log(v / lo) / math.log(hi / lo)))


def from_slider(pos, lo, hi):
    return lo * (hi / lo) ** (pos / 1000.0)
