"""Light look of the scene: "drawn" (the sketch look, as always) or "real" (realistic light for imported meshes and
their scatter - roadmap step 2a, Feedback/2026-12-10_realistic_look/PLAN_LICHT_HDRI.md).

Real: computed in linear light - sun (colour and strength from its elevation) with the shadow map, sky from above as a
hemisphere (zenith → horizon colour of sky.py), light bounced from the ground for the undersides; then exposure
(EV), ACES tone mapping and sRGB. Mesh colours (USD displayColor) count as linear. Strokes, paint, planes and the sketched
surfaces stay drawn. Only with the light on. Settings in object 0 under KEY (saved, one undo step per change); pictures
for the AI assistant keep the drawn look."""
import math

from . import hdri as hdri_mod, light, sky

KEY = "look"
DEFAULT = {"mode": "drawn", "exposure": 0.0, "hdri": "", "rotation": 0.0, "backdrop": True}
# hdri: path of an HDRI, Radiance .hdr or OpenEXR .exr (absolute) - then sun and sky light come from it (hdri.py), rotation in degrees about
# the vertical, backdrop: the HDRI is also the background of the view
EXPOSURE = (-4.0, 4.0)  # EV
SUN_E = 0.85  # irradiance of the full sun at noon (white top face ≈ 0.8 after ACES with the sky)
SKY_E = 0.7  # the sky's share
SKY_SAT = 0.5  # colour of the sky light: half way from grey (the sky's blue on shadows, not a blue cast)
GROUND_ALBEDO = 0.25  # what the ground sends back up (sunlit ground: warm)


def _calm(c):
    y = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    return tuple(y + (x - y) * SKY_SAT for x in c)


def settings(core):
    """The look of the scene: DEFAULT with what object 0 says."""
    o = core.objects.get(0)
    s = (o.settings.get(KEY) if o is not None else None) or {}
    out = dict(DEFAULT)
    out.update({k: v for k, v in dict(s).items() if k in DEFAULT})
    return out


def real(core):
    return settings(core)["mode"] == "real"


def _lin(c):
    return tuple(float(x) ** 2.2 for x in c)


def _smooth(e0, e1, x):
    t = min(max((x - e0) / (e1 - e0), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def from_hdri(s):
    """(light, background image) of the scene's HDRI, or None (none chosen, missing, unreadable)."""
    path = s.get("hdri") or ""
    return hdri_mod.load(path, float(s.get("rotation", 0.0))) if path else None


def uniforms(s, sun):
    """Values for the shaders (renderer.light["real"]) - linear: sun irradiance (rgb), sky at the zenith and at the
    horizon, ground bounce, exposure factor. With an HDRI (from_hdri) also "dir" (its sun: the shadow follows it - none
    without a clear sun in the image: then the scene's sun gives direction and shadow, the HDRI only the sky light) and
    "back" (path, rotation, scale) for the background if it is shown."""
    exposure = 2.0 ** min(max(float(s.get("exposure", 0.0)), EXPOSURE[0]), EXPOSURE[1])
    got = from_hdri(s)
    if got is not None:
        li = got[0]
        out = {k: li[k] for k in ("sun", "zen", "hor", "ground", "dir") if k in li}
        out["exposure"] = exposure
        out["back"] = (s["hdri"], float(s.get("rotation", 0.0)), li["scale"]) if s.get("backdrop", True) else None
        return out
    el = float(sun[1])
    c = sky.colors(sun)
    up = max(math.sin(math.radians(el)), 0.0)
    strength = SUN_E * _smooth(-1.0, 12.0, el)
    sun_e = tuple(x * strength for x in _lin(light.color(sun)))
    zen = tuple(x * SKY_E for x in _calm(_lin(c["zenith"])))
    hor = tuple(x * SKY_E for x in _calm(_lin(c["horizon"])))
    ground = tuple(GROUND_ALBEDO * (s_ * up + 0.5 * (z + h)) for s_, z, h in zip(sun_e, zen, hor))
    return {"sun": sun_e, "zen": zen, "hor": hor, "ground": ground, "exposure": exposure}


def aces(x):
    """ACES filmic (Narkowicz fit) - the same as LOOK_LIB, for tests."""
    return min(max((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0), 1.0)
