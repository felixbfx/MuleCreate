"""HDRI light (hdri.py, roadmap step 2b): a Radiance .hdr gives the realistic look its sun (the brightest spot - it
casts the shadow) and its sky light; optionally it is the background. Pure numpy reader (flat and RLE)."""
import math
import os

import numpy as np
from PySide6.QtGui import QColor

from tests.harness import H, OUT
from tests.test_look import _cube, _faces
from sketch_machine import hdri, look


def _sky(sun_dir, w=256, h=128):
    d = hdri.directions(w, h)
    img = np.where(d[..., 1:2] > 0, np.array([0.25, 0.45, 0.9], np.float32), np.array([0.3, 0.25, 0.2], np.float32))
    img = img.astype(np.float32)
    s = np.asarray(sun_dir, float) / np.linalg.norm(sun_dir)
    img[(d @ s) > 0.9995] = (4000.0, 3800.0, 3500.0)
    return img


def _write_rle(path, img):
    """New-style RLE .hdr: per scanline 2 2 w, then each channel as literal runs of at most 128."""
    h, w, _ = img.shape
    m = img.max(axis=2)
    e = np.where(m > 1e-32, np.floor(np.log2(np.maximum(m, 1e-32))) + 1, 0)
    sc = np.where(m > 1e-32, 256.0 / np.ldexp(1.0, e.astype(np.int32)), 0.0)
    rgbe = np.zeros((h, w, 4), np.uint8)
    rgbe[..., :3] = np.clip(img * sc[..., None], 0, 255).astype(np.uint8)
    rgbe[..., 3] = np.where(m > 1e-32, e + 128, 0).astype(np.uint8)
    out = bytearray(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y %d +X %d\n" % (h, w))
    for y in range(h):
        out += bytes([2, 2, w >> 8, w & 255])
        for c in range(4):
            row = rgbe[y, :, c]
            for i in range(0, w, 128):
                chunk = row[i:i + 128]
                out += bytes([len(chunk)]) + chunk.tobytes()
    with open(path, "wb") as f:
        f.write(bytes(out))


def test_reader_flat_and_rle_and_the_sun_is_found(h: H):
    sun = (0.8, 0.45, -0.4)
    img = _sky(sun)
    flat, rle = os.path.join(OUT, "t_flat.hdr"), os.path.join(OUT, "t_rle.hdr")
    hdri.write_hdr(flat, img)
    _write_rle(rle, img)
    a, b = hdri.read_hdr(flat), hdri.read_hdr(rle)
    assert a.shape == (128, 256, 3) and np.allclose(a, b), "flat and RLE read the same"
    assert np.max(np.abs(a - img) / np.maximum(img, 1e-3)) < 0.02, "RGBE keeps about 1 %"
    li = hdri.light_from(a)
    want = np.asarray(sun) / np.linalg.norm(sun)
    assert float(np.dot(li["dir"], want)) > 0.999, (li["dir"], want)
    assert li["zen"][2] > li["zen"][0] and li["ground"][0] > li["ground"][2], "blue sky above, warm ground below"
    overcast = hdri.light_from(np.repeat(np.where(hdri.directions(256, 128)[..., 1:2] > 0, 1.0, 0.3), 3, -1).astype(np.float32))
    assert sum(overcast["sun"]) == 0.0, "no clear sun: no shadow light"


def test_hdri_lights_the_mesh_and_is_the_background(h: H):
    path = os.path.join(OUT, "t_scene.hdr")
    hdri.write_hdr(path, _sky((0.9, 0.42, -0.45)))  # sun on the +x side: the right face lit, the front away
    _cube(h)
    h.v.set_look(mode="real")
    proc, _img = _faces(h)
    h.v.set_look(hdri=path, backdrop=False)
    lit, img = _faces(h)
    img.save(os.path.join(OUT, "hdri_lit.png"))
    assert lit["right"] > lit["front"] + 30, lit
    corner = QColor(img.pixel(40, 200))
    assert abs(corner.red() - corner.blue()) < 20, "backdrop off: the paper stays"
    h.v.set_look(backdrop=True)
    _lit, img = _faces(h)
    img.save(os.path.join(OUT, "hdri_back.png"))
    back = QColor(img.pixel(40, 200))  # (the view looks down: below the HDRI's horizon - its warm ground)
    assert back.red() > back.blue() + 10, ("the HDRI's ground behind, not the paper", back.getRgb())
    h.v.set_look(rotation=180.0)  # turned half way: the sun now on the -x side - the right face goes dark
    turned, _img = _faces(h)
    assert turned["right"] < lit["right"] - 30, (turned, lit)
    pic = h.v.clean_image()
    assert abs(QColor(pic.pixel(40, 200)).red() - QColor(pic.pixel(40, 200)).blue()) < 20, \
        "pictures for the AI assistant: drawn look, no HDRI"
    h.save(os.path.join(OUT, "hdri_saved.mule"))
    h.load(os.path.join(OUT, "hdri_saved.mule"))
    s = look.settings(h.sc.core)
    assert s["hdri"] == path and s["rotation"] == 180.0 and s["backdrop"], s


def test_missing_hdri_falls_back_to_the_sun(h: H):
    s = dict(look.DEFAULT, mode="real", hdri=os.path.join(OUT, "gone.hdr"))
    u = look.uniforms(s, (0.0, 60.0))
    assert "dir" not in u and u == look.uniforms(dict(look.DEFAULT, mode="real"), (0.0, 60.0))

def test_exr_reads_like_hdr_and_lights_the_same(h: H):
    """Felix 12.12.: EXR HDRIs were not even offered (the dialog filtered *.hdr, only Radiance was read). An EXR -
    float or half, RGB or RGBA, zip or piz - gives the same image and the same light as the .hdr of the same sky;
    a broken or colourless EXR is refused like a broken .hdr (no crash), the dialog offers both."""
    import OpenEXR
    sun = (0.6, 0.5, 0.35)
    img = _sky(sun)
    want = hdri.light_from(img)
    paths = []
    for name, chans, comp in (
            ("t_float_zip.exr", {"RGB": img}, OpenEXR.ZIP_COMPRESSION),
            ("t_half_piz.exr", {"RGBA": np.concatenate([img, np.ones(img.shape[:2] + (1,), np.float32)], -1)
                                .astype(np.float16)}, OpenEXR.PIZ_COMPRESSION),
            ("t_split.exr", {c: img[..., i].copy() for i, c in enumerate("RGB")}, OpenEXR.NO_COMPRESSION)):
        p = os.path.join(OUT, name)
        with OpenEXR.File({"compression": comp, "type": OpenEXR.scanlineimage}, chans) as f:
            f.write(p)
        paths.append(p)
        got = hdri.read_image(p)
        assert got.shape == (128, 256, 3) and got.dtype == np.float32, (name, got.shape, got.dtype)
        assert np.max(np.abs(got - img) / np.maximum(img, 1e-3)) < 0.002, (name, "half keeps about 0.1 %")
        li = hdri.light_from(got)
        assert float(np.dot(li["dir"], want["dir"])) > 0.9999 and np.allclose(li["sun"], want["sun"], rtol=0.01), name
    assert hdri.load(paths[0]) is not None, "the look takes an .exr like an .hdr"
    bad = os.path.join(OUT, "t_broken.exr")
    with open(bad, "wb") as f:
        f.write(b"v/1\x01" + bytes(64))
    assert hdri.load(bad) is None, "a broken EXR is refused, no crash"
    depth = os.path.join(OUT, "t_depth.exr")
    with OpenEXR.File({"compression": OpenEXR.ZIP_COMPRESSION, "type": OpenEXR.scanlineimage},
                      {"Z": np.ones((8, 16), np.float32)}) as f:
        f.write(depth)
    try:
        hdri.read_image(depth)
        raise AssertionError("an EXR without colour channels must be refused")
    except ValueError:
        pass
    assert hdri.EXTENSIONS == (".hdr", ".exr")
