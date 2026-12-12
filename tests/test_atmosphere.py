"""Atmosphere: haze over everything by distance and height (atmosphere.py, FOG_LIB)."""
import os

import numpy as np

from tests.harness import H, OUT, SCENES


def _avg(img, pts):
    from PySide6.QtGui import QColor
    c = np.array([QColor(img.pixel(x, y)).getRgb()[:3] for x, y in pts], float)
    return c.mean(axis=0)


def _grid(img, step=16):
    return [(x, y) for y in range(8, img.height() - 8, step) for x in range(8, img.width() - 8, step)]


def test_haze_covers_everything_but_not_agent_pictures(h: H):
    from sketch_machine import atmosphere
    from sketch_machine.core import hierarchy
    h.load(os.path.join(SCENES, "watering_can.mule"))
    v = h.v
    core = v.scene.core
    plain = h.grab()
    v.ws.fog_on = True
    v.update()
    same = h.grab()
    assert h.diff(plain, same) > 40, "on: at least the paper behind (the far distance) takes the haze"
    hierarchy.settings_set(core, 0, atmosphere={"visibility": 2.0, "height": 2000.0})  # very dense: all but haze
    v.update()
    thick = h.grab()
    thick.save(os.path.join(OUT, "atmosphere_thick.png"))
    haze = np.array(atmosphere.auto_color()) * 255
    pts = _grid(thick)
    d_plain = np.abs(_avg(plain, pts) - haze).sum()
    d_thick = np.abs(_avg(thick, pts) - haze).sum()
    assert d_thick < d_plain * 0.5, f"dense fog pulls the image to the haze colour: {d_plain:.1f} -> {d_thick:.1f}"
    # pictures for the agents: never with haze; MCP render_view (as the artist sees it): with
    clean = v.clean_image()
    seen = v.clean_image(fog=True)
    d_clean = np.abs(_avg(clean, _grid(clean)) - haze).sum()
    d_seen = np.abs(_avg(seen, _grid(seen)) - haze).sum()
    assert d_seen < d_clean * 0.7, f"clean_image(fog=True) carries the haze, plain not: {d_clean:.1f} / {d_seen:.1f}"
    v.ws.fog_on = False
    v.update()
    back = h.grab()
    assert h.diff(plain, back) <= 40, f"off again: the image as before ({h.diff(plain, back)})"
    return f"distance to haze colour {d_plain:.0f} -> {d_thick:.0f}, clean {d_clean:.0f} / with fog {d_seen:.0f}"


def test_haze_grows_with_distance_and_thins_with_height(h: H):
    from sketch_machine import atmosphere
    s = dict(atmosphere.DEFAULT, visibility=300.0, height=20.0)
    eye = (0.0, 2.0, 0.0)
    near = atmosphere.amount(s, eye, (0.0, 2.0, -50.0))
    far = atmosphere.amount(s, eye, (0.0, 2.0, -500.0))
    high = atmosphere.amount(s, eye, (0.0, 300.0, -500.0))
    assert 0.0 < near < far <= s["max"], (near, far)
    assert high < far, f"a ray climbing out of the haze gets less of it: {high} / {far}"
    start = atmosphere.amount(dict(s, start=100.0), eye, (0.0, 2.0, -50.0))
    assert start == 0.0, "nothing before the start distance"
    flat = atmosphere.amount(dict(s, height=1e6, max=1.0), eye, (0.0, 2.0, -300.0))
    assert abs(flat - (1 - np.exp(-3.0))) < 0.02, f"no falloff: Beer-Lambert, visibility = 95 % : {flat}"
    return f"near {near:.3f}, far {far:.3f}, high {high:.3f}"


def test_atmosphere_is_saved_with_the_scene(h: H):
    from sketch_machine import atmosphere
    from sketch_machine.core import hierarchy
    h.new_scene()
    core = h.v.scene.core
    hierarchy.settings_set(core, 0, atmosphere=dict(atmosphere.PRESETS[2][1]))
    path = os.path.join(OUT, "atmosphere_saved.mule")
    h.save(path)
    h.new_scene()
    assert atmosphere.settings(h.v.scene.core)["visibility"] == atmosphere.DEFAULT["visibility"]
    h.load(path)
    got = atmosphere.settings(h.v.scene.core)
    assert got["visibility"] == atmosphere.PRESETS[2][1]["visibility"], got


def test_haze_button_and_undo(h: H):
    from PySide6.QtCore import QPoint
    from sketch_machine import atmosphere
    h.new_scene()
    v = h.v
    c = v._light_buttons()["fog"]
    h.click(QPoint(int(c.x()), int(c.y())))
    assert v.ws.fog_on, "click on the haze button turns the atmosphere on"
    assert not v.ws.light_on, "the haze button is not the light"
    v.set_atmosphere(visibility=150.0)
    assert atmosphere.settings(v.scene.core)["visibility"] == 150.0
    v.scene.core.undo()
    assert atmosphere.settings(v.scene.core)["visibility"] == atmosphere.DEFAULT["visibility"], "one undo step"
    h.click(QPoint(int(c.x()), int(c.y())))
    assert not v.ws.fog_on, "second click: off"


def test_haze_in_orthographic_views_by_depth_from_the_camera(h: H):
    from sketch_machine.core import hierarchy
    h.load(os.path.join(SCENES, "watering_can.mule"))
    v = h.v
    v.cam.ortho = True
    v._changed()
    plain = h.grab()
    hierarchy.settings_set(v.scene.core, 0, atmosphere={"visibility": 5000.0, "height": 2000.0})
    v.ws.fog_on = True
    v.update()
    hazy = h.grab()
    # the object a few units from the camera: nearly untouched (the ortho view volume reaches 100 m in front of the camera)
    w, hh = plain.width(), plain.height()
    centre = [(x, y) for y in range(hh // 3, 2 * hh // 3, 8) for x in range(w // 3, 2 * w // 3, 8)]
    d = np.abs(_avg(plain, centre) - _avg(hazy, centre)).sum()
    v.cam.ortho = False
    v.ws.fog_on = False
    assert d < 6, f"orthographic: thin haze over a near object stays thin: {d:.1f}"
    return f"centre change {d:.1f}"


def test_haze_colour_chosen_or_auto(h: H):
    """Felix 12.12.: a colour for the haze (abstract surroundings) - the atmosphere menu has a colour row: a swatch that
    opens the colour dialog and "Auto" (the background's colour, as before). Saved with the scene, one undo step."""
    from PySide6.QtCore import QPoint, QTimer
    from PySide6.QtWidgets import QColorDialog
    from sketch_machine import atmosphere
    h.new_scene()
    v = h.v
    seen = {}

    def look():
        swatch, auto = v._atmo_color
        seen["auto"], seen["style"] = auto.isChecked(), swatch.styleSheet()
        v._atmo_menu.hide()
    QTimer.singleShot(50, look)
    v.show_atmosphere(v.mapToGlobal(QPoint(100, 100)))
    assert seen.get("auto") is True and "background: rgb(" in seen.get("style", ""), seen
    picked = QColorDialog.getColor
    QColorDialog.getColor = staticmethod(lambda *a, **k: __import__("PySide6.QtGui", fromlist=["QColor"]).QColor(200, 40, 30))
    try:
        def choose():
            v._atmo_color[0].click()
        QTimer.singleShot(50, choose)
        v.show_atmosphere(v.mapToGlobal(QPoint(100, 100)))
    finally:
        QColorDialog.getColor = picked
    s = atmosphere.settings(v.scene.core)
    assert s["color"] is not None and abs(s["color"][0] - 200 / 255) < 1e-3 and abs(s["color"][2] - 30 / 255) < 1e-3, s
    from sketch_machine import light
    assert atmosphere.uniforms(s, light.SUN_DEFAULT)["b"][:3] == tuple(s["color"]), "the shader gets the chosen colour"
    assert v.ws.fog_on
    v.scene.core.undo()
    assert atmosphere.settings(v.scene.core)["color"] is None, "one undo step back to Auto"
    v.set_atmosphere(color=[0.1, 0.2, 0.3])

    def back_to_auto():
        v._atmo_color[1].click()
        seen["auto2"] = v._atmo_color[1].isChecked()
        v._atmo_menu.hide()
    QTimer.singleShot(50, back_to_auto)
    v.show_atmosphere(v.mapToGlobal(QPoint(100, 100)))
    assert atmosphere.settings(v.scene.core)["color"] is None and seen["auto2"], "Auto: the background's colour again"
    v.set_fog(False)  # (the next test starts without haze)
