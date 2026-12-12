"""Sky mode (theme.sky, sky.py, SKY_FS), the background button, colour view for meshes, shadows in haze."""
import os

import numpy as np

from tests.harness import H, OUT, SCENES


def _rgb(img, x, y):
    from PySide6.QtGui import QColor
    return np.array(QColor(img.pixel(x, y)).getRgb()[:3], float)


def test_sky_follows_the_sun(h: H):
    from sketch_machine import sky
    from sketch_machine.core import hierarchy
    h.new_scene()
    v = h.v
    h.camera((0, 1, 0), 10, (0.0, 0.05, 1.0))  # looking at the horizon
    paper = h.grab()
    h.w._set_backdrop("sky", persist=False)
    try:
        hierarchy.settings_set(v.scene.core, 0, sun=[0.0, 45.0])  # sun behind the camera, high
        v.update()
        day = h.grab()
        day.save(os.path.join(OUT, "sky_day.png"))
        hierarchy.settings_set(v.scene.core, 0, sun=[180.0, 3.0])  # low sun in front: sunset
        v.update()
        dusk = h.grab()
        dusk.save(os.path.join(OUT, "sky_sunset.png"))
        top_day, top_paper = _rgb(day, day.width() // 4, 20), _rgb(paper, paper.width() // 4, 20)
        assert top_day[2] > top_day[0] + 20, f"day sky at the top: blue {top_day}"
        assert np.abs(top_day - top_paper).sum() > 40, "sky is not the paper"
        hor = max((_rgb(dusk, dusk.width() // 2, y) for y in range(40, dusk.height() - 40, 6)),
                  key=lambda c: c[0] - c[2])
        assert hor[0] > hor[2] + 40, f"sunset toward the sun: warm {hor}"
        z = sky.colors((0.0, 45.0))["zenith"]
        n = sky.colors((0.0, -30.0))["zenith"]
        assert sum(n) < sum(z) * 0.2, "night is dark"
    finally:
        h.w._set_backdrop("paper", persist=False)
        hierarchy.settings_set(v.scene.core, 0, sun=None)
    back = h.grab()
    assert h.diff(paper, back) <= 40, "paper again"


def test_look_row_offers_paper_chalk_sky(h: H):
    """The look button at the top right (Bright | Dark | Sky) is the one place of the backdrop - no hidden button with
    its own menu beside it."""
    from sketch_machine import theme
    w = h.w
    looks = {a: n for n, a in w.backdrop_actions.items()}
    assert [looks[a] for a in w.look_button.menu().actions()] == ["paper", "chalk", "sky"]
    assert not hasattr(w, "backdrop_button") and not hasattr(w, "backdrop_menu"), "the old background button is gone"
    try:
        w.backdrop_actions["chalk"].trigger()
        assert theme.dark and not theme.sky and theme.backdrop() == "chalk"
        w.backdrop_actions["sky"].trigger()
        assert theme.sky and not theme.dark and w.backdrop_actions["sky"].isChecked()
        assert not w.backdrop_actions["chalk"].isChecked()
    finally:
        w._set_backdrop("paper", persist=False)
    assert theme.backdrop() == "paper"


def test_old_chalkboard_setting_becomes_look_dark(h: H):
    """Before the look row there was only the switch "viewport_dark" (chalkboard): who had it on starts in Dark once,
    and the old key is gone afterwards; a stored look wins over it."""
    from sketch_machine import prefs
    s = prefs.settings()
    before = s.value("viewport_backdrop")
    try:
        s.remove("viewport_backdrop")
        s.setValue("viewport_dark", True)
        s.sync()
        assert h.w._stored_backdrop() == "chalk"
        assert not s.contains("viewport_dark") and prefs.get("viewport_backdrop") == "chalk"
        s.setValue("viewport_dark", "false")
        s.remove("viewport_backdrop")
        assert h.w._stored_backdrop() == "paper" and not s.contains("viewport_dark")
        s.setValue("viewport_backdrop", "sky")
        s.setValue("viewport_dark", True)
        assert h.w._stored_backdrop() == "sky", "a stored look wins"
    finally:
        s.remove("viewport_dark")
        if before is None:
            s.remove("viewport_backdrop")
        else:
            s.setValue("viewport_backdrop", before)
        h.w._set_backdrop("paper", persist=False)


def test_colour_view_off_makes_meshes_grey(h: H):
    from sketch_machine import theme
    from sketch_machine.core import hierarchy, read
    h.load(os.path.join(SCENES, "watering_can.mule"))
    v = h.v
    path = os.path.join(OUT, "red_cube.usda")
    with open(path, "w", encoding="utf-8") as f:
        f.write('#usda 1.0\n(upAxis = "Y")\ndef Mesh "cube" {\n'
                '  int[] faceVertexCounts = [4, 4, 4, 4, 4, 4]\n'
                '  int[] faceVertexIndices = [0,1,3,2, 2,3,7,6, 6,7,5,4, 4,5,1,0, 2,6,4,0, 7,3,1,5]\n'
                '  point3f[] points = [(-1,-1,1),(1,-1,1),(-1,1,1),(1,1,1),(-1,-1,-1),(1,-1,-1),(-1,1,-1),(1,1,-1)]\n'
                '  color3f[] primvars:displayColor = [(0.8, 0.05, 0.05)]\n}\n')
    h.new_scene()
    h.v.import_mesh(path)
    h.frame([(-1, -1, -1), (1, 1, 1)])
    on = h.grab()
    from PySide6.QtGui import QColor
    c = h.scr((0.5, 0.6, 1))
    red = QColor(on.pixel(c.x(), c.y())).getRgb()[:3]
    h.w._set_color_view(False, persist=False)
    try:
        off = h.grab()
    finally:
        h.w._set_color_view(True, persist=False)
    grey = QColor(off.pixel(c.x(), c.y())).getRgb()[:3]
    assert red[0] > red[2] + 40, f"colour view: the mesh is red {red}"
    assert max(grey) - min(grey) <= 3, f"colour view off: the mesh is grey {grey}"
    return f"{red} -> {grey}"


def _left(img):
    """The image without the buttons at the right edge (the haze button lights up when the atmosphere is on)."""
    return img.copy(0, 0, img.width() - 90, img.height())


def test_haze_softens_shadows_and_thick_fog_removes_them(h: H):
    from sketch_machine import atmosphere
    from sketch_machine.core import hierarchy
    from tests.core_build import Ref  # noqa: F401
    h.load(os.path.join(SCENES, "teacup.mule"))
    v = h.v
    v.set_light(True)
    try:
        lit = h.grab()
        hierarchy.settings_set(v.scene.core, 0, atmosphere={"visibility": 1e9, "height": 2000.0, "max": 0.0})
        v.ws.fog_on = True
        v.update()
        clear = h.grab()  # haze that is invisible (strength 0) and thin: shadows as without
        assert h.diff(_left(lit), _left(clear)) <= 40, "thin invisible haze changes nothing"
        hierarchy.settings_set(v.scene.core, 0, atmosphere={"visibility": 3.0, "height": 2000.0, "max": 0.0})
        v.update()
        thick = h.grab()  # haze still not painted (strength 0) – only its effect on the sunlight shows
        thick.save(os.path.join(OUT, "shadow_in_thick_haze.png"))
        n = h.diff(_left(lit), _left(thick))
        assert n > 40, f"thick haze: the shadows are gone ({n} pixels changed)"
        r = v.renderer
        assert r.fog is not None and r.fog["a"][0] > 0.5
    finally:
        v.set_light(False)
        v.ws.fog_on = False
    return f"{n} pixels changed by the shadows going"
