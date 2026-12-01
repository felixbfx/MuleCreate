"""Flipbook cards in space: paint on a card occludes what lies spatially behind it (lines as well as surfaces), and
is occluded by what lies in front of it – the same in shots mode and in the normal viewport."""
import numpy as np

from tests import core_build as ka
from tests.harness import H
from sketch_machine.core import read, shots

RED = (0.85, 0.2, 0.1)


def _house(h: H, z):
    """“House”: square with surface (thick lines) at depth z, plus a loose thick line across and beyond it."""
    pts = [np.array(p, float) for p in ([-2, -2, z], [2, -2, z], [2, 2, z], [-2, 2, z])]
    house = ka.object(h)
    lines = [ka.line(h, house, np.linspace(pts[k], pts[(k + 1) % 4], 12), 0.3) for k in range(4)]
    s = ka.fill_surface(h, house, lines, seed=1.0)
    ka.line(h, ka.object(h), np.linspace([-3.5, 1.2, z], [3.5, 1.2, z], 12), 0.3)
    ka.done(h)
    return s


def _card(h: H, u, v):
    """Flipbook card (8 × 8) through the origin, spanned by u and v; it becomes the active one -> its id."""
    core = h.sc.core
    plane, _ = shots.flipbook_plane_created(core, np.zeros(3), np.asarray(u, float), np.asarray(v, float), 8.0)
    core.step()
    h.v.activate_flipbook(plane)
    h.v._changed()
    h.pump(0.05)
    return plane


def _scene(h: H, z):
    """House at depth z, flipbook card at z = 0 (camera frontal from +z), on it two wide red brush strokes:
    one over the loose line (y = 1.2), one across the house edges (y = -0.5)."""
    h.new_scene()
    h.camera((0, 0, 0), 12.0, (0, 0, 1))
    _house(h, z)
    h.v.set_timing_mode(True)
    h.v.set_draw_tool("brush")
    h.v.ws.pen_world = 0.9
    h.v.set_paint_color(RED)
    # (not h.v.new_plane(): it puts the card at the point under the pointer – here onto the house)
    plane = _card(h, h.v.cam.right, h.v.cam.up)
    h.v.set_frame(1010)
    for y in (1.2, -0.5):
        h.stroke_world([_on_card(h, [x, y, z]) for x in np.linspace(-3.4, 3.4, 30)])
    assert sum(read.image(c.line) is not None for c in h.curves()) == 2, "two brush strokes on the card"
    h.move(h.scr([5.5, 3.5, 0]))  # pointer away from the check spots
    return plane


def _on_card(h: H, p):
    """Point of the card (z = 0) that lies in the image exactly above/below the world point p (line of sight through p)."""
    eye, p = np.asarray(h.v.cam.eye, float), np.asarray(p, float)
    return eye + (p - eye) * (eye[2] / (eye[2] - p[2]))


def _red_share(h: H, img, point, r=3):
    """Share of red pixels (paint) in the small field around the world point (brush has bristle gaps: never entirely 1)."""
    c = h.scr(point)
    px = [h.pixel(img, type(c)(c.x() + i, c.y() + j)) for i in range(-r, r + 1) for j in range(-r, r + 1)]
    return sum(1 for p in px if p[0] > 120 and p[0] > p[1] + 60 and p[0] > p[2] + 60) / len(px)


# check spots (x, y) at the depth of the house: in the image all in the middle of a brush stroke
SPOTS = {
    "lose Linie neben dem Haus": (2.8, 1.2),
    "lose Linie über der Hausfläche": (0.6, 1.2),
    "Hauskante": (2.0, -0.5),
    "Hausfläche": (0.6, -0.5),
    "nur Papier": (3.0, -0.5),
}


def _shares(h: H, name, z):
    img = h.save_image(name)
    return {k: _red_share(h, img, [x, y, z]) for k, (x, y) in SPOTS.items()}


def _leave(h: H):
    if h.v.ws.timing_mode:
        h.v.set_select_mode(False)
    h.v.set_draw_tool("pen")
    h.pump(0.05)


def _check_card_in_front(h: H, shares, where):
    for k, v in shares.items():
        assert v > 0.6, f"{where}: paint on the card IN FRONT of the house does not occlude – {k} ({v:.2f} red)"


def _check_card_behind(h: H, shares, where):
    assert shares["nur Papier"] > 0.6, f"{where}: paint beside the house is missing ({shares['nur Papier']:.2f} red)"
    for k in ("lose Linie neben dem Haus", "lose Linie über der Hausfläche", "Hauskante", "Hausfläche"):
        assert shares[k] < 0.2, f"{where}: paint on the card BEHIND the house shows through – {k} ({shares[k]:.2f} red)"


def test_painting_on_card_before_the_house_occluded_it(h: H):
    """Card spatially in front of the house: its paint occludes lines and surface behind it – in shots and outside."""
    try:
        _scene(h, z=-2.0)
        _check_card_in_front(h, _shares(h, "flipbook_tiefe_vorn_shots.png", -2.0), "Shots")
        _leave(h)
        _check_card_in_front(h, _shares(h, "flipbook_tiefe_vorn_normal.png", -2.0), "normaler Viewport")
        h.v.set_light(True)
        _check_card_in_front(h, _shares(h, "flipbook_tiefe_vorn_licht.png", -2.0), "Licht-Modus")
        h.v.set_light(False)
        h.v.set_xray(True)
        _check_card_in_front(h, _shares(h, "flipbook_tiefe_vorn_xray.png", -2.0), "X-Ray")
    finally:
        h.v.set_light(False)
        h.v.set_xray(False)
        _leave(h)


def test_painting_on_card_behind_the_house_becomes_occluded(h: H):
    """Card spatially behind the house: lines and surface of the house lie over the paint."""
    try:
        _scene(h, z=2.0)
        _check_card_behind(h, _shares(h, "flipbook_tiefe_hinten_shots.png", 2.0), "Shots")
        _leave(h)
        _check_card_behind(h, _shares(h, "flipbook_tiefe_hinten_normal.png", 2.0), "normaler Viewport")
    finally:
        _leave(h)


ROW = -1.3


def _card_with_stroke(h: H, back):
    """Card at z = 0, camera at an angle onto it, a wide red brush stroke from x = -2 to 2 at y = ROW (off
    the world axes in the image; still in shots)."""
    h.new_scene()
    h.camera((0, 0, 0), 12.0, back)
    h.v.set_timing_mode(True)
    h.v.set_draw_tool("brush")
    h.v.ws.pen_world = 1.2
    h.v.set_paint_color(RED)
    plane = _card(h, [1.0, 0, 0], [0, 1.0, 0])
    h.v.set_frame(1010)
    h.stroke_world([[x, ROW, 0.0] for x in np.linspace(-2, 2, 30)])
    return plane


def _line_at(h: H, card_point, z):
    """Short thick line at depth z that lies in the image exactly above the card point -> its point there."""
    eye, t = np.asarray(h.v.cam.eye, float), np.asarray(card_point, float)
    p = eye + (t - eye) * ((eye[2] - z) / eye[2])
    ka.line(h, ka.object(h), np.linspace(p - [0, 0.5, 0], p + [0, 0.5, 0], 8), 0.14)
    h.sc.core.step()
    return p


def test_oblique_view_and_stroke_ends(h: H):
    """Seen at an angle onto the card: just BEHIND the paint a line is gone, just IN FRONT it lies over it –
    in the middle of the brush stroke and at its round ends (the flat disc at the end has its own depth per pixel)."""
    spots = {"Strichmitte": (0.8, ROW, 0.0), "end right (far)": (2.22, ROW, 0.0), "end left (near)": (-2.22, ROW, 0.0)}
    try:
        for z, front in ((-0.12, False), (0.12, True)):
            _card_with_stroke(h, (-0.6, 0.15, 0.78))
            pts = {k: _line_at(h, t, z) for k, t in spots.items()}
            h.v._changed()
            h.move(h.scr([0, 3.5, 0]))
            img = h.save_image(f"flipbook_tiefe_schraeg_{'davor' if front else 'dahinter'}.png")
            for k, p in pts.items():
                v = _red_share(h, img, p, r=1)
                if front:
                    assert v < 0.2, f"line just IN FRONT of the paint is missing – {k} ({v:.2f} red)"
                else:
                    assert v > 0.6, f"line just BEHIND the paint shows through – {k} ({v:.2f} red)"
    finally:
        _leave(h)


def test_onion_skin_occluded_nothing(h: H):
    """The pale neighbor image (onion skin) does not cover: a line behind it stays visible."""
    try:
        _card_with_stroke(h, (0, 0, 1))
        line = _line_at(h, (0.8, ROW, 0.0), -1.0)
        plane = read.flipbook_planes(h.sc.core)[0].id
        h.v.activate_flipbook(plane)
        h.v.set_frame(1016)
        h.w.timeline._blank()  # empty image: what is painted is here only a pale neighbor image
        assert read.shots(h.sc).onion and read.drawing_images(h.sc.core)[plane] == [1010, 1016]
        h.v._changed()
        h.move(h.scr([0, 3.8, 0]))
        img = h.save_image("flipbook_tiefe_onion.png")
        on_line = np.array(h.pixel(img, h.scr(line)), float)
        beside = np.array(h.pixel(img, h.scr(_on_card(h, line) + [0.6, 0, 0])), float)  # neighbor image without a line
        assert np.abs(on_line - beside).max() > 30, f"line behind the onion skin has disappeared ({on_line}, {beside})"
    finally:
        _leave(h)


def test_running_brush_stroke_on_oblique_card(h: H):
    """When painting on a card seen at an angle the running stroke lies in full width over the paint
    beneath (it is a band towards the camera: with real depth it would sink halfway into the card)."""
    from PySide6.QtCore import QPointF
    from PySide6.QtTest import QTest
    from tests.harness import Qt
    try:
        _card_with_stroke(h, (-0.6, 0.15, 0.78))
        h.v.set_paint_color((0.1, 0.25, 0.9))
        path = [h.scrf([0.0, y, 0.0]) for y in np.linspace(ROW - 1.5, ROW + 1.2, 40)]  # across the red stroke
        h.move(path[0])
        QTest.mousePress(h.v, Qt.LeftButton, Qt.NoModifier, path[0].toPoint())
        for p in path[1:]:
            h.move(QPointF(p), Qt.LeftButton)
        img = h.save_image("flipbook_tiefe_laufend.png")
        blue = []
        for dx in (-0.25, 0.25):
            r, g, b = h.pixel(img, h.scr([dx, ROW, 0.0]))
            blue.append(b > r + 40)
        QTest.mouseRelease(h.v, Qt.LeftButton, Qt.NoModifier, path[-1].toPoint())
        h.pump(0.02)
        assert all(blue), f"running stroke does not lie over the paint on both sides of its middle ({blue})"
    finally:
        _leave(h)
