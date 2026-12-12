"""HDRI: Radiance .hdr (RGBE, pure numpy) or OpenEXR .exr (the OpenEXR library), and what the realistic look takes from it (roadmap step 2b).

An equirect image (longitude across, latitude down; +Y up) gives the light of the realistic look: the brightest spot
as the sun (direction and irradiance - it casts the shadow), the rest as sky light from above, around the horizon and
from below (look.py's hemisphere: zenith, horizon, ground). Optionally the image is the background."""
import math
import os

import numpy as np

LIGHT_SIZE = (128, 64)  # (w, h) the light is computed from
BACK_MAX = 2048  # widest background texture


MAX_PIXELS = 1 << 27  # larger images are refused (16k x 8k is 2^27)
_EXPONENT = np.ldexp(np.float32(1.0), np.arange(256, dtype=np.int32) - 136).astype(np.float32)  # RGBE exponent byte ->
_EXPONENT[0] = 0.0  # factor for the 8-bit mantissas (0: black)


EXTENSIONS = (".hdr", ".exr")  # what read_image reads (the file dialog offers these)


def read_image(path):
    """An HDRI by its extension: .exr (OpenEXR) or else Radiance .hdr -> float32 (h, w, 3), linear. ValueError if
    the file is not one or broken."""
    return read_exr(path) if os.path.splitext(path)[1].lower() == ".exr" else read_hdr(path)


def read_exr(path):
    """OpenEXR -> float32 (h, w, 3), linear: the R, G, B channels of the first part (half or float, any compression
    the library knows; alpha and further layers are ignored; a single Y channel becomes grey). ValueError if the file is
    not an EXR, has no colour channels or is implausibly large."""
    import OpenEXR  # (only when an EXR is chosen)
    try:
        with OpenEXR.File(path) as f:
            chans = f.channels()
            if "RGB" in chans or "RGBA" in chans:
                img = chans["RGB" if "RGB" in chans else "RGBA"].pixels[..., :3]
            elif all(c in chans for c in "RGB"):
                img = np.stack([chans[c].pixels for c in "RGB"], axis=-1)
            elif "Y" in chans:
                img = np.repeat(chans["Y"].pixels[..., None], 3, axis=-1)
            else:
                raise ValueError("no colour channels in " + ", ".join(chans))
    except ValueError:
        raise
    except Exception as e:  # (the library raises its own errors for broken or foreign files)
        raise ValueError(f"not a readable EXR file: {e}") from None
    if img.ndim != 3 or img.shape[0] * img.shape[1] > MAX_PIXELS:
        raise ValueError("implausible EXR size")
    return np.ascontiguousarray(np.nan_to_num(img.astype(np.float32), nan=0.0, posinf=0.0, neginf=0.0).clip(0, None))


def read_hdr(path):
    """Radiance .hdr -> float32 (h, w, 3), linear. Flat and RLE (new style) scanlines. ValueError if the file is not one
    or broken (cut off, wrong run lengths, implausible size) - never an IndexError or an endless loop."""
    with open(path, "rb") as f:
        data = f.read()

    def line(pos):
        end = data.find(b"\n", pos)
        if end < 0:
            raise ValueError("HDR header cut off")
        return data[pos:end].strip(), end + 1
    pos = 0
    header = []
    while True:
        text, pos = line(pos)
        if not text:
            break
        header.append(text)
    if not header or not header[0].startswith(b"#?"):
        raise ValueError("not a Radiance HDR file")
    if not any(h == b"FORMAT=32-bit_rle_rgbe" for h in header if h.startswith(b"FORMAT")) and \
            any(h.startswith(b"FORMAT") for h in header):
        raise ValueError("only RGBE HDR files")
    text, pos = line(pos)
    size = text.split()
    if len(size) != 4 or size[0] != b"-Y" or size[2] != b"+X" or not size[1].isdigit() or not size[3].isdigit():
        raise ValueError("unsupported HDR orientation")
    h, w = int(size[1]), int(size[3])
    rle_ok = 8 <= w < 32768
    least = min(4 * w, 4 + 8 * ((w + 127) // 128)) if rle_ok else 4 * w  # fewest bytes a scanline can take
    if h < 1 or w < 1 or h * w > MAX_PIXELS or len(data) - pos < h * least:
        raise ValueError("HDR size does not fit the file")
    buf = np.frombuffer(data, np.uint8, offset=pos)
    size = len(buf)
    out = np.empty((h, w, 4), np.uint8)
    i = 0
    for y in range(h):
        if rle_ok and i + 4 <= size and buf[i] == 2 and buf[i + 1] == 2 and (int(buf[i + 2]) << 8 | int(buf[i + 3])) == w:
            i += 4
            for c in range(4):  # run-length encoded, one channel after the other
                x = 0
                while x < w:
                    if i >= size:
                        raise ValueError("HDR data cut off")
                    n = int(buf[i])
                    i += 1
                    run = n > 128
                    if run:
                        n -= 128
                    if n == 0 or x + n > w or i + (1 if run else n) > size:
                        raise ValueError("broken HDR run length" if n == 0 or x + n > w else "HDR data cut off")
                    if run:
                        out[y, x:x + n, c] = buf[i]
                        i += 1
                    else:
                        out[y, x:x + n, c] = buf[i:i + n]
                        i += n
                    x += n
        else:  # flat
            if i + 4 * w > size:
                raise ValueError("HDR data cut off")
            out[y] = buf[i:i + 4 * w].reshape(w, 4)
            i += 4 * w
    del buf, data  # (the file is no longer needed: less memory at the peak below)
    rgb = out[..., :3].astype(np.float32)
    rgb *= _EXPONENT[out[..., 3]][..., None]  # all in float32 (a float64 factor per pixel would double the peak)
    return rgb


def write_hdr(path, img):
    """float (h, w, 3) -> flat RGBE .hdr (for tests and caches)."""
    img = np.asarray(img, np.float32)
    h, w, _ = img.shape
    m = img.max(axis=2)
    e = np.where(m > 1e-32, np.floor(np.log2(np.maximum(m, 1e-32))) + 1, 0)
    scale = np.where(m > 1e-32, 256.0 / np.ldexp(1.0, e.astype(np.int32)), 0.0)
    rgbe = np.zeros((h, w, 4), np.uint8)
    rgbe[..., :3] = np.clip(img * scale[..., None], 0, 255).astype(np.uint8)
    rgbe[..., 3] = np.where(m > 1e-32, e + 128, 0).astype(np.uint8)
    with open(path, "wb") as f:
        f.write(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y %d +X %d\n" % (h, w))
        f.write(rgbe.tobytes())


def _shrink(img, size):
    """Box-filter down to size (w, h) - never up: an image smaller than that keeps its size (otherwise empty boxes, NaN).
    float32 stays float32."""
    h, w, _ = img.shape
    tw, th = min(size[0], w), min(size[1], h)
    if (tw, th) == (w, h):
        return img
    ys = np.linspace(0, h, th + 1).astype(int)
    xs = np.linspace(0, w, tw + 1).astype(int)
    rows = np.add.reduceat(img, ys[:-1], axis=0) / np.diff(ys).astype(img.dtype)[:, None, None]
    return np.add.reduceat(rows, xs[:-1], axis=1) / np.diff(xs).astype(img.dtype)[None, :, None]


def directions(w, h, rotation=0.0):
    """Unit directions (h, w, 3) of the pixel centres of an equirect image; rotation in degrees about +Y."""
    u = (np.arange(w) + 0.5) / w
    v = (np.arange(h) + 0.5) / h
    phi = (u * 2 * math.pi - math.pi + math.radians(rotation))[None, :]
    theta = (v * math.pi)[:, None]  # 0 = up
    return np.stack([np.sin(theta) * np.sin(phi), np.cos(theta) * np.ones_like(phi), -np.sin(theta) * np.cos(phi)], -1)


def light_from(img, rotation=0.0):
    """{"sun": irradiance rgb, "dir": unit vector, "zen", "hor", "ground": radiance rgb} of an equirect image - the
    brightest spot (≈ 0.5 % of the sphere, energy taken out of the rest) as the sun. Without a clear sun (overcast,
    black) the sun light is zero and there is no "dir": the image only gives sky light, the direction (and the shadow)
    stays with the scene's sun (look.uniforms, viewport) - a black image has no brightest spot at all (NaN)."""
    small = _shrink(img, LIGHT_SIZE)
    h, w, _ = small.shape
    d = directions(w, h, rotation)
    solid = np.broadcast_to((np.sin((np.arange(h) + 0.5) / h * math.pi) * (2 * math.pi / w) * (math.pi / h))[:, None],
                            (h, w))
    lum = small @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    flat = (lum * solid).ravel()
    order = np.argsort(lum.ravel())[::-1]
    n_sun = max(1, int(0.005 * flat.size))
    spot = order[:n_sun]
    weights = (lum.ravel() * solid.ravel())[spot]
    sun_dir = (d.reshape(-1, 3)[spot] * weights[:, None]).sum(0)
    sun_dir /= max(np.linalg.norm(sun_dir), 1e-9)
    rest = small.reshape(-1, 3).copy()
    sun_e = (rest[spot] * solid.ravel()[spot, None]).sum(0)  # irradiance onto a face looking at it
    peak = lum.ravel()[spot].mean() if len(spot) else 0.0
    if peak < 4.0 * max(np.median(lum), 1e-6) or not weights.sum() > 0:  # no clear sun (overcast, black): no sun light
        sun_e, sun_dir = np.zeros(3, np.float32), None
    else:
        rest[spot] = np.median(small.reshape(-1, 3), axis=0)
    rest = rest.reshape(h, w, 3)
    y = d[..., 1]

    def band(lo, hi):
        m = (y >= lo) & (y <= hi)
        wgt = solid * m
        return (rest * wgt[..., None]).sum((0, 1)) / max(wgt.sum(), 1e-9)
    out = {"sun": tuple(float(x) for x in sun_e),
           "zen": tuple(float(x) for x in band(0.5, 1.0) * math.pi),
           "hor": tuple(float(x) for x in band(-0.05, 0.5) * math.pi),
           "ground": tuple(float(x) for x in band(-1.0, -0.05) * math.pi)}
    if sun_dir is not None:
        out["dir"] = tuple(float(x) for x in sun_dir)
    return out


def background(img):
    """Image for the background texture: at most BACK_MAX wide, float16 (h, w, 3)."""
    h, w, _ = img.shape
    if w > BACK_MAX:
        img = _shrink(img, (BACK_MAX, BACK_MAX // 2))
    return np.ascontiguousarray(np.minimum(img, 60000.0).astype(np.float16))  # (float16 ends at 65504: the sun)


_CACHE = {}  # path -> (mtime, small image for the light, background, {rotation: light}) of the last HDRIs
CACHE_MAX = 3


def load(path, rotation=0.0):
    """(light dict, background float16 image) of an .hdr file - read once per file version; light normalized so that a
    horizontal face gets about the noon light of the procedural sky (the exposure works the same for every HDRI);
    "scale": that factor, for the background. None if the file is missing or unreadable."""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    hit = _CACHE.get(path)
    if hit is None or hit[0] != mtime:
        try:
            img = read_image(path)
        except (OSError, ValueError, MemoryError):  # (the readers turn every broken file into a ValueError)
            img = None
        _CACHE.pop(path, None)
        while len(_CACHE) >= CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
        # only the shrunk images are kept: the full float32 image (hundreds of MB for an 8k HDRI) goes; an unreadable
        # file is remembered too (it is asked for every frame - read again only when it changes)
        hit = _CACHE[path] = ((mtime, None, None, {}) if img is None else
                              (mtime, _shrink(img, LIGHT_SIZE), background(img), {}))
        del img
    _mtime, small, back, lights = hit
    if small is None:
        return None
    key = round(float(rotation), 2)
    if key not in lights:
        li = light_from(small, rotation)
        y = (0.2126, 0.7152, 0.0722)
        lum = lambda c: sum(a * b for a, b in zip(c, y))  # noqa: E731
        flat = lum(li["sun"]) * max(li["dir"][1], 0.0) if "dir" in li else 0.0  # (no clear sun: no sun light)
        flat += 0.5 * (lum(li["zen"]) + lum(li["hor"]))
        k = REFERENCE / max(flat, 1e-6)
        lights[key] = {**{n: tuple(x * k for x in li[n]) for n in ("sun", "zen", "hor", "ground")},
                       **({"dir": li["dir"]} if "dir" in li else {}), "scale": k}
    return lights[key], back


REFERENCE = 1.0  # horizontal irradiance the HDRI is scaled to (the procedural noon: sun ≈ 0.65 + sky ≈ 0.3)
