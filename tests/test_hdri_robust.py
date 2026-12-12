"""HDRI robustness (hdri.py, renderer.py, vp/overlay.py): broken or odd .hdr files never raise out of the reader or
the paint, tiny and black images give finite light, the cache keeps only the small images, the background texture
follows the file and goes when the HDRI goes; the rotation slider of the light menu acts while dragging."""
import math
import os
import time
import tracemalloc

import numpy as np
from PySide6.QtGui import QColor
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QMenu, QPushButton, QSlider

from tests.harness import H, OUT, QT_ERRORS
from tests.test_hdri import _sky, _write_rle
from tests.test_look import _cube, _faces
from sketch_machine import hdri, light, look
from sketch_machine.core import read
from sketch_machine.i18n import tr

HEAD = b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n"


def _bytes(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return path


def _unreadable(path):
    """read_hdr refuses it with ValueError (no IndexError, no hang), load gives None."""
    try:
        hdri.read_hdr(path)
    except ValueError:
        pass
    except Exception as e:  # noqa: BLE001 - that is what is tested
        raise AssertionError(f"{os.path.basename(path)}: {type(e).__name__}: {e} instead of ValueError") from None
    else:
        raise AssertionError(f"{os.path.basename(path)}: read without complaint")
    assert hdri.load(path) is None, os.path.basename(path)


def test_broken_files_are_unreadable_not_a_traceback(h: H):
    img = _sky((0.8, 0.45, -0.4), 64, 32)
    rle = os.path.join(OUT, "t_rob_rle.hdr")
    _write_rle(rle, img)
    data = open(rle, "rb").read()
    _unreadable(_bytes(os.path.join(OUT, "t_rob_trunc.hdr"), data[:len(data) // 2]))  # RLE cut in the middle
    _unreadable(_bytes(os.path.join(OUT, "t_rob_trunc2.hdr"), HEAD + b"-Y 2 +X 16\n" + bytes([2, 2, 0, 16])))
    _unreadable(_bytes(os.path.join(OUT, "t_rob_noeol.hdr"), HEAD + b"-Y 2 +X 16"))  # size line without its end
    _unreadable(_bytes(os.path.join(OUT, "t_rob_nohead.hdr"), b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe"))
    _unreadable(_bytes(os.path.join(OUT, "t_rob_flat.hdr"), HEAD + b"-Y 4 +X 4\n" + bytes(20)))  # flat, too short
    _unreadable(_bytes(os.path.join(OUT, "t_rob_empty.hdr"), HEAD + b"-Y 0 +X 0\n"))
    _unreadable(_bytes(os.path.join(OUT, "t_rob_huge.hdr"), HEAD + b"-Y 900000 +X 900000\n" + bytes(64)))
    _unreadable(_bytes(os.path.join(OUT, "t_rob_size.hdr"), HEAD + b"-Y x +X 4\n" + bytes(64)))
    # a run longer than what is left of the scanline (the old reader took it without complaint)
    _unreadable(_bytes(os.path.join(OUT, "t_rob_over.hdr"), HEAD + b"-Y 1 +X 16\n" + bytes([2, 2, 0, 16]) +
                       bytes([128 + 20, 7]) * 4))
    # run length 0 (no progress: the old reader ran off the end of the data)
    _unreadable(_bytes(os.path.join(OUT, "t_rob_zero.hdr"), HEAD + b"-Y 1 +X 16\n" + bytes([2, 2, 0, 16]) +
                       bytes(64)))


def test_broken_hdri_in_the_scene_paints_without_errors(h: H):
    rle = os.path.join(OUT, "t_rob_scene.hdr")
    _write_rle(rle, _sky((0.8, 0.45, -0.4), 64, 32))
    data = open(rle, "rb").read()
    path = _bytes(os.path.join(OUT, "t_rob_scene_trunc.hdr"), data[:len(data) - 65])
    _cube(h)
    h.v.set_look(mode="real")
    plain, _img = _faces(h)
    before = len(QT_ERRORS)
    h.v.set_look(hdri=path, backdrop=True)
    got, _img = _faces(h)
    errors = QT_ERRORS[before:]
    del QT_ERRORS[before:]  # (reported here, not again as an error of the test)
    assert not errors, errors[0][-600:]
    assert got == plain, ("unreadable HDRI: light of the scene's sun", got, plain)


def test_tiny_and_black_images_give_finite_light(h: H):
    for w, hh in ((16, 8), (8, 4), (1, 1), (300, 20)):
        img = _sky((0.3, 0.8, 0.2), w, hh)
        li = hdri.light_from(img)
        vals = [x for k in ("sun", "dir", "zen", "hor", "ground") for x in li.get(k, ())]
        assert all(math.isfinite(x) for x in vals), (w, hh, li)
        assert "dir" not in li or abs(np.linalg.norm(li["dir"]) - 1.0) < 1e-6, (w, hh, li["dir"])
        assert "dir" in li or sum(li["sun"]) == 0.0, (w, hh, li)
    path = os.path.join(OUT, "t_rob_tiny.hdr")
    hdri.write_hdr(path, _sky((0.3, 0.8, 0.2), 16, 8))
    got = hdri.load(path)
    assert got is not None and all(math.isfinite(v) for k in ("sun", "dir", "zen", "hor", "ground", "scale")
                                   for v in np.ravel(got[0].get(k, ()))), got and got[0]
    for name, img in (("black", np.zeros((64, 128, 3), np.float32)),
                      ("overcast", np.repeat(np.where(hdri.directions(128, 64)[..., 1:2] > 0, 1.0, 0.3), 3, -1)
                       .astype(np.float32))):
        li = hdri.light_from(img)
        assert sum(li["sun"]) == 0.0, (name, li["sun"])
        assert "dir" not in li, ("no clear sun: no sun direction from the HDRI (a random pixel, NaN when black)",
                                 name, li.get("dir"))
        p = os.path.join(OUT, f"t_rob_{name}.hdr")
        hdri.write_hdr(p, img)
        u = look.uniforms(dict(look.DEFAULT, mode="real", hdri=p), (0.0, 60.0))
        assert "dir" not in u, ("no clear sun: the scene's sun gives the direction", name, u.get("dir"))
        assert all(math.isfinite(x) for k in ("sun", "zen", "hor", "ground") for x in u[k]), (name, u)
        assert sum(u["sun"]) == 0.0 and sum(u["zen"]) + sum(u["hor"]) > 0 if name == "overcast" else True, (name, u)


def test_black_hdri_paints_without_nan(h: H):
    path = os.path.join(OUT, "t_rob_black_scene.hdr")
    hdri.write_hdr(path, np.zeros((64, 128, 3), np.float32))
    _cube(h)
    before = len(QT_ERRORS)
    h.v.set_look(mode="real", hdri=path, backdrop=False)
    _faces(h)
    errors = QT_ERRORS[before:]
    del QT_ERRORS[before:]
    assert not errors, errors[0][-600:]
    d = h.v.renderer.light["dir"]
    want = light.direction(read.sun(h.sc.core))
    assert np.allclose(d, want), ("no sun in the HDRI: direction and shadow from the scene's sun", d, want)
    assert sum(h.v.renderer.light["real"]["sun"]) == 0.0, h.v.renderer.light["real"]["sun"]


def test_cache_holds_only_the_small_images(h: H):
    path = os.path.join(OUT, "t_rob_cache.hdr")
    hdri.write_hdr(path, _sky((0.8, 0.45, -0.4), 512, 256))
    hdri._CACHE.clear()
    li, back = hdri.load(path)
    li2, _back = hdri.load(path, 90.0)  # another rotation: from the cached small image
    assert np.dot(li["dir"], li2["dir"]) < 0.5, (li["dir"], li2["dir"])
    big = [a.shape for a in _arrays(hdri._CACHE[path]) if a.dtype == np.float32 and a.size > 128 * 64 * 3]
    assert not big, ("the cache keeps the full float32 image", big)
    assert back.shape == (256, 512, 3) and back.dtype == np.float16, (back.shape, back.dtype)


def _arrays(x):
    if isinstance(x, np.ndarray):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _arrays(v)
    elif isinstance(x, (tuple, list)):
        for v in x:
            yield from _arrays(v)


def test_reader_works_in_float32(h: H):
    path = os.path.join(OUT, "t_rob_mem.hdr")
    hdri.write_hdr(path, _sky((0.8, 0.45, -0.4), 1024, 512))
    result = 1024 * 512 * 3 * 4
    tracemalloc.start()
    img = hdri.read_hdr(path)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert img.dtype == np.float32
    # (file 2 MB, RGBE 2 MB, result 6 MB: a float64 scale per pixel - 4 MB, twice - pushes it far above)
    assert peak < 2.0 * result, f"peak while reading {peak / 1e6:.1f} MB for a result of {result / 1e6:.1f} MB"


def test_background_texture_follows_the_file_and_goes_with_it(h: H):
    path = os.path.join(OUT, "t_rob_change.hdr")
    hdri.write_hdr(path, _sky((0.9, 0.42, -0.45)))
    _cube(h)
    h.v.set_look(mode="real", hdri=path, backdrop=True)
    _lit, img = _faces(h)
    warm = QColor(img.pixel(40, 200))  # (below the horizon: the warm ground of _sky)
    green = _sky((0.9, 0.42, -0.45))
    green[hdri.directions(256, 128)[..., 1] <= 0] = (0.05, 0.6, 0.05)
    hdri.write_hdr(path, green)
    t = time.time() + 5
    os.utime(path, (t, t))
    _lit, img = _faces(h)
    now = QColor(img.pixel(40, 200))
    assert now.green() > now.red() + 30, ("changed file: the new background", warm.getRgb(), now.getRgb())
    h.v.set_look(hdri="")
    _faces(h)
    assert h.v.renderer._hdri_tex is None, "no HDRI any more: its texture is released"


def _light_menu(h, act):
    """Open the light menu of the viewport (show_light_bands), call act(menu) as the user would, then close it."""
    seen, tries = [], [0]
    before = set(h.v.findChildren(QMenu))

    def run():
        menus = [m for m in h.v.findChildren(QMenu) if m not in before and m.isVisible()]
        tries[0] += 1
        if not menus and tries[0] < 100:
            QTimer.singleShot(20, run)
            return
        try:
            if menus:
                seen.append(act(menus[-1]))
        finally:
            for m in h.v.findChildren(QMenu):
                if m not in before:
                    m.close()
    QTimer.singleShot(0, run)
    h.v.show_light_bands(h.v.mapToGlobal(h.v.rect().center()))
    assert seen, "the light menu did not open"
    return seen[0]


def test_rotation_slider_turns_while_dragging_one_undo_step(h: H):
    path = os.path.join(OUT, "t_rob_rot.hdr")
    hdri.write_hdr(path, _sky((0.9, 0.42, -0.45)))
    _cube(h)
    h.v.set_look(mode="real", hdri=path)

    def drag(menu):
        rot = next(s for s in menu.findChildren(QSlider) if s.maximum() == 360)
        got = []
        for v in (40, 90, 135):  # (setValue: like a drag, valueChanged without sliderReleased)
            rot.setValue(v)
            got.append(look.settings(h.sc.core)["rotation"])
        return got
    got = _light_menu(h, drag)
    assert got == [40.0, 90.0, 135.0], ("the HDRI turns while the slider moves", got)
    h.w.history(redo=False)
    assert look.settings(h.sc.core)["rotation"] == 0.0, "one undo step for the whole drag"


def test_light_menu_names_the_light_not_look(h: H):
    _cube(h)

    def texts(menu):
        return ([lb.text() for lb in menu.findChildren(QLabel)], [b.text() for b in menu.findChildren(QPushButton)])
    labels, buttons = _light_menu(h, texts)
    assert tr("Light") in labels and tr("Look") not in labels, ("Light: drawn / realistic", labels)
    assert tr("Drawn") in buttons and tr("Realistic") in buttons, buttons


def _step(seen, act):
    """(shadow maps made anew, any frame with shadow_hold) in the frames of one drag step."""
    k = len(seen)
    act()
    new = seen[k:]
    return sum(a for a, _ in new), any(b for _, b in new)


def _shadow_watch(r):
    """Per frame on renderer r: (shadow map made anew?, shadow_hold) - recorded in the returned list."""
    seen, update = [], r._update_shadow

    def watch(strokes, meshes):
        before = r._shadow_key
        update(strokes, meshes)
        seen.append((r._shadow_key is not before, bool(r.shadow_hold)))
    r._update_shadow = watch
    return seen


def test_hdri_rotation_drag_treats_the_shadow_like_the_sun_drag(h: H):
    """Turning the HDRI in the light menu behaves like dragging the scene's sun on the sky disc (no own way): every
    step of the drag makes the shadow map anew (no shadow_hold - that is only for the gizmo), and the whole drag is
    one undo step."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtTest import QTest
    path = os.path.join(OUT, "t_rob_drag.hdr")
    hdri.write_hdr(path, _sky((0.9, 0.42, -0.45)))
    _cube(h)
    h.v.set_look(mode="real")
    h.v.set_sun_edit(True)
    h.grab()
    seen = _shadow_watch(h.v.renderer)
    c, rad = h.v._sun_disc()
    pts = [QPointF(c.x() + rad * f, c.y() - rad * 0.3) for f in (-0.5, -0.1, 0.3, 0.6)]
    sun0 = list(read.sun(h.sc.core))
    h.move(pts[0])
    QTest.mousePress(h.v, Qt.LeftButton, Qt.NoModifier, pts[0].toPoint())
    h.grab()
    sun_drag = [_step(seen, lambda p=p: (h.move(p, Qt.LeftButton), h.grab())) for p in pts[1:]]
    QTest.mouseRelease(h.v, Qt.LeftButton, Qt.NoModifier, pts[-1].toPoint())
    assert list(read.sun(h.sc.core)) != sun0
    h.w.history(redo=False)
    assert list(read.sun(h.sc.core)) == sun0, "sun drag: one undo step"

    h.v.set_look(hdri=path)
    h.grab()

    def turn(menu):
        rot = next(s for s in menu.findChildren(QSlider) if s.maximum() == 360)
        return [_step(seen, lambda v=v: (rot.setValue(v), h.grab())) for v in (30, 60, 90)]
    hdri_drag = _light_menu(h, turn)
    assert look.settings(h.sc.core)["rotation"] == 90.0
    h.w.history(redo=False)
    assert look.settings(h.sc.core)["rotation"] == 0.0, "HDRI drag: one undo step"
    assert sun_drag == [(1, False)] * 3, ("sun drag: per step the shadow once anew, no hold", sun_drag)
    assert hdri_drag == sun_drag, ("HDRI drag like the sun drag", hdri_drag, sun_drag)
