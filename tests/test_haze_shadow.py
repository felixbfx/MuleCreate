"""Shadows in haze and fog (render/common.py haze_soft, renderer shadow_haze): the haze scatters the sunlight on its
way down to a point - by the optical depth from that point towards the sun - so shadows grow soft and weak where the
fog is deep and dense, while the painted haze (FOG_LIB) fades far shadows. Near shadows stay readable in morning fog
(Felix 11.12.: "beim Morgennebel sieht man null Schatten mehr")."""
import os

from PySide6.QtGui import QColor

from tests.harness import H, OUT
from sketch_machine import atmosphere
from sketch_machine.core import hierarchy

NEAR, FAR, FAR_X = -10.0, -45.0, 7.0  # z of the two cubes (the camera stands at z = 0 and looks towards -z)


def _box(name, cx, cz, half, height, color):
    x0, x1, z0, z1 = cx - half, cx + half, cz - half, cz + half
    pts = [(x0, 0, z1), (x1, 0, z1), (x0, height, z1), (x1, height, z1),
           (x0, 0, z0), (x1, 0, z0), (x0, height, z0), (x1, height, z0)]
    return (f'def Mesh "{name}" {{\n'
            '  int[] faceVertexCounts = [4, 4, 4, 4, 4, 4]\n'
            '  int[] faceVertexIndices = [0,1,3,2, 2,3,7,6, 6,7,5,4, 4,5,1,0, 2,6,4,0, 7,3,1,5]\n'
            f'  point3f[] points = [{", ".join("(%g,%g,%g)" % p for p in pts)}]\n'
            f'  color3f[] primvars:displayColor = [({color}, {color}, {color})]\n}}\n')


def _ground(name, size):
    s = size
    return (f'def Mesh "{name}" {{\n'
            '  int[] faceVertexCounts = [4]\n  int[] faceVertexIndices = [0, 1, 2, 3]\n'
            f'  point3f[] points = [(-{s},0,{s}),({s},0,{s}),({s},0,-{s}),(-{s},0,-{s})]\n'
            '  color3f[] primvars:displayColor = [(0.6, 0.6, 0.6)]\n}\n')


def _scene(h):
    path = os.path.join(OUT, "haze_shadow_scene.usda")
    with open(path, "w", encoding="utf-8") as f:
        f.write('#usda 1.0\n(upAxis = "Y")\n' + _ground("ground", 60) +
                _box("near", 0.0, NEAR, 1.0, 2.0, 0.8) + _box("far", FAR_X, FAR, 2.0, 4.0, 0.8))
    h.new_scene()
    h.v.import_mesh(path)
    h.camera((2.0, 0.0, -26.0), 27.0, (0.0, 0.3, 1.0))  # eye about 8 m above the ground, near box 13 m away
    h.v.set_light(True)
    hierarchy.settings_set(h.sc.core, 0, sun=[90.0, 40.0])  # sun from the right: shadows fall to -x, beside the boxes
    h.sc.core.step()
    h.v._changed()


def _lum(img, h, p):
    c = QColor(img.pixel(h.scr(p)))
    return 0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()


def _contrast(img, h, x, z, size):
    """Lit ground beside the box against its shadow, both at the same depth: (lit - shadow) / lit."""
    lit = _lum(img, h, (x + 2.2 * size, 0.0, z))
    dark = _lum(img, h, (x - 1.6 * size, 0.0, z))
    return (lit - dark) / max(lit, 1.0), lit, dark


def _measure(h, preset, tag):
    v = h.v
    if preset is None:
        v.ws.fog_on = False
    else:
        hierarchy.settings_set(v.scene.core, 0, atmosphere=dict(dict(atmosphere.PRESETS)[preset]))
        v.ws.fog_on = True
    v.update()
    img = h.grab()
    img.save(os.path.join(OUT, f"haze_shadow_{tag}.png"))
    return _contrast(img, h, 0.0, NEAR, 1.0)[0], _contrast(img, h, FAR_X, FAR, 2.0)[0]


def test_near_shadows_stay_readable_in_morning_fog(h: H):
    _scene(h)
    rows = {}
    try:
        for look in ("drawn", "real"):
            if look == "real":
                h.v.set_look(mode="real")
            for preset, name in ((None, "clear"), ("Light haze", "light_haze"), ("Fog", "fog"),
                                 ("Morning fog", "morning_fog")):
                rows[(look, name)] = _measure(h, preset, f"{look}_{name}")
    finally:
        h.v.ws.fog_on = False
        h.v.set_light(False)
    text = "; ".join(f"{lk}/{n}: near {a:.2f} far {b:.2f}" for (lk, n), (a, b) in rows.items())
    for look in ("drawn", "real"):
        clear_near = rows[(look, "clear")][0]
        assert clear_near > 0.2, f"{look}: clear day casts a shadow ({text})"
        near, far = rows[(look, "morning_fog")]
        assert near > 0.6 * clear_near, f"{look}: morning fog, shadow at 10 m clearly visible ({text})"
        assert far < near * 0.75, f"{look}: morning fog, the far shadow weaker than the near one ({text})"
        assert rows[(look, "light_haze")][0] > 0.75 * clear_near, f"{look}: light haze keeps the shadow ({text})"
    return text
