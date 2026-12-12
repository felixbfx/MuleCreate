"""Realistic light look (look.py, roadmap step 2a): imported meshes lit in linear light - sun with shadow, sky
hemisphere, ground bounce, exposure, ACES. The drawn look stays as it was (test_render pixel-equal); pictures for the
AI assistant keep the drawn look; the choice is saved with the scene."""
import os

from PySide6.QtGui import QColor

from tests.harness import H, OUT
from sketch_machine import look
from sketch_machine.core import hierarchy


def _cube(h):
    path = os.path.join(OUT, "white_cube.usda")
    with open(path, "w", encoding="utf-8") as f:
        f.write('#usda 1.0\n(upAxis = "Y")\ndef Mesh "cube" {\n'
                '  int[] faceVertexCounts = [4, 4, 4, 4, 4, 4]\n'
                '  int[] faceVertexIndices = [0,1,3,2, 2,3,7,6, 6,7,5,4, 4,5,1,0, 2,6,4,0, 7,3,1,5]\n'
                '  point3f[] points = [(-1,-1,1),(1,-1,1),(-1,1,1),(1,1,1),(-1,-1,-1),(1,-1,-1),(-1,1,-1),(1,1,-1)]\n'
                '  color3f[] primvars:displayColor = [(0.8, 0.8, 0.8)]\n}\n')
    h.new_scene()
    h.v.import_mesh(path)
    h.camera((0, 0, 0), 9.0, (0.55, 0.6, 0.6))
    h.v.set_light(True)
    hierarchy.settings_set(h.sc.core, 0, sun=[120.0, 25.0])  # sun on the right (+x) side, the front (+z) faces away
    h.sc.core.step()
    h.v._changed()


def _lum(img, h, p):
    c = QColor(img.pixel(h.scr(p)))
    return 0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()


def _faces(h):
    img = h.grab()
    # (probes off the world axes)
    return {"top": _lum(img, h, (-0.5, 1, -0.5)), "front": _lum(img, h, (0.5, 0.3, 1)),
            "right": _lum(img, h, (1, 0.3, -0.5))}, img


def test_real_look_lights_meshes_and_drawn_stays(h: H):
    _cube(h)
    drawn, img = _faces(h)
    img.save(os.path.join(OUT, "look_drawn.png"))
    h.v.set_look(mode="real")
    assert look.real(h.sc.core)
    real, img = _faces(h)
    img.save(os.path.join(OUT, "look_real.png"))
    assert real != drawn, (real, drawn)
    assert max(real.values()) < 250, ("ACES: no hard burn-out at noon", real)
    assert real["right"] > real["front"] + 30, ("sun side clearly brighter than the side away from it", real)
    assert real["front"] > 40, ("the side away from the sun still gets sky and ground light", real)
    h.v.set_look(exposure=1.0)
    brighter, _img = _faces(h)
    assert all(brighter[k] > real[k] + 5 for k in real), (brighter, real)
    h.w.history(redo=False)  # one undo step per change
    assert look.settings(h.sc.core)["exposure"] == 0.0
    h.w.history(redo=False)
    again, _img = _faces(h)
    assert not look.real(h.sc.core) and max(abs(again[k] - drawn[k]) for k in drawn) < 1, (again, drawn)


def test_pictures_for_the_assistant_stay_drawn_and_saved(h: H):
    _cube(h)
    drawn_pic = h.v.clean_image()
    h.v.set_look(mode="real", exposure=-1.0)
    real_pic = h.v.clean_image()
    p = h.scr((-0.5, 1, -0.5))
    assert drawn_pic.pixel(p) == real_pic.pixel(p), "pictures for the AI assistant: drawn look"
    path = os.path.join(OUT, "look_saved.mule")
    h.save(path)
    h.load(path)
    s = look.settings(h.sc.core)
    assert (s["mode"], s["exposure"]) == ("real", -1.0), s


def test_light_values(h: H):
    u_noon = look.uniforms(look.DEFAULT, (0.0, 60.0))
    u_night = look.uniforms(look.DEFAULT, (0.0, -20.0))
    assert sum(u_noon["sun"]) > 1.5 and sum(u_night["sun"]) == 0.0
    top = [s + z for s, z in zip(u_noon["sun"], u_noon["zen"])]
    assert 0.7 < look.aces(0.8 * max(top)) < 0.95, top  # white-ish top face at noon about 0.8
    assert look.uniforms({"exposure": 1.0}, (0.0, 60.0))["exposure"] == 2.0
