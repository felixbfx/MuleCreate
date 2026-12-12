"""Overview pictures for the first message: the brief's colour-ID maps (views/<camera>_ids.png) coloured by your
division, over a pale copy of the hero picture, with a legend - so the artist sees the pieces instead of reading
their names. Or one piece/part marked for a question (the rest grey).

    python tools/units_map.py <brief folder> <units.json> [--out DIR] [--only NAME] [--camera ID]

units.json: {"Hull": ["M1", "M3"], "Fin": ["F2"], ...} - your piece names and the part ids of `brief.json`
(`id_colors`); a part may be in one piece only. Parts in no piece show mid grey. --only NAME: a piece name or a part
id, marked alone. Writes <out>/units_<camera>.png (or only_<NAME>_<camera>.png; if NAME has characters other than
letters, digits, "-" and "_", they become "_" and a short hash of NAME follows) per hero camera that has a colour-ID map and prints the files it wrote and what it
could not show: parts made only of lines (not in the colour-ID maps) and pieces not visible in a camera.

Needs numpy and either Pillow or PySide6 (Mule's own Python has PySide6)."""
import argparse
import hashlib
import json
import os
import re
import sys

import numpy as np

# well distinguishable also with colour blindness (Okabe-Ito, then a few more)
PALETTE = [(230, 159, 0), (86, 180, 233), (0, 158, 115), (240, 228, 66), (0, 114, 178), (213, 94, 0),
           (204, 121, 167), (90, 60, 160), (150, 90, 40), (140, 200, 120)]
MARK = (230, 40, 40)
NO_PIECE = (150, 150, 150)  # mid grey: parts in no piece - no palette colour is grey
LEGEND_W, ROW = 260, 26


def _backend():
    try:
        from PIL import Image, ImageDraw, ImageFont  # noqa: F401
        return "pil"
    except ImportError:
        pass
    try:
        from PySide6.QtGui import QImage  # noqa: F401
        return "qt"
    except ImportError:
        sys.exit("units_map needs Pillow (pip install pillow) or PySide6")


def load_rgb(path):
    if _backend() == "pil":
        from PIL import Image
        return np.asarray(Image.open(path).convert("RGB"), np.uint8)
    from PySide6.QtGui import QImage
    img = QImage(path).convertToFormat(QImage.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    return np.frombuffer(img.constBits(), np.uint8, bpl * h).reshape(h, bpl)[:, :3 * w].reshape(h, w, 3).copy()


def save_with_legend(rgb, rows, title, path):
    """rgb picture plus a legend column at the right: rows = [(colour or None, text)]."""
    h, w, _ = rgb.shape
    canvas = np.full((max(h, ROW * (len(rows) + 2)), w + LEGEND_W, 3), 255, np.uint8)
    canvas[:h, :w] = rgb
    if _backend() == "pil":
        from PIL import Image, ImageDraw, ImageFont
        img = Image.fromarray(canvas)
        d = ImageDraw.Draw(img)
        try:
            font = ImageFont.load_default(size=15)
        except TypeError:
            font = ImageFont.load_default()
        d.text((w + 12, 8), title, fill=(0, 0, 0), font=font)
        for k, (col, text) in enumerate(rows):
            y = 8 + ROW * (k + 1)
            if col is not None:
                d.rectangle([w + 12, y + 2, w + 30, y + 18], fill=tuple(col), outline=(0, 0, 0))
            d.text((w + 38, y + 2), text, fill=(0, 0, 0) if col is not None else (110, 110, 110), font=font)
        try:
            img.save(path)
        except OSError as e:
            sys.exit(f"could not write {path}: {e}")
        return
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter
    if sys.platform == "win32":  # the offscreen platform finds no fonts on Windows and draws boxes instead of letters
        os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
    _app = QGuiApplication.instance() or QGuiApplication(["units_map", "-platform", "offscreen"])  # noqa: F841
    hh, ww, _ = canvas.shape
    img = QImage(canvas.data, ww, hh, 3 * ww, QImage.Format_RGB888).copy()
    p = QPainter(img)
    p.setFont(QFont("Arial", 11))
    p.setPen(Qt.black)
    p.drawText(w + 12, 22, title)
    for k, (col, text) in enumerate(rows):
        y = 8 + ROW * (k + 1)
        if col is not None:
            p.fillRect(w + 12, y + 2, 18, 16, QColor(*col))
            p.drawRect(w + 12, y + 2, 18, 16)
        p.setPen(Qt.black if col is not None else QColor(110, 110, 110))
        p.drawText(w + 38, y + 16, text)
        p.setPen(Qt.black)
    p.end()
    if not img.save(path):
        sys.exit(f"could not write {path}")


def file_part(name):
    """name as part of a file name: other characters than letters, digits, "-" and "_" become "_", and then a short
    hash of the name follows, so that two names that look the same once cleaned ("a/b", "a_b") never share a file."""
    safe = re.sub(r"[^\w-]+", "_", name).strip("_") or "piece"
    return safe if safe == name else f"{safe}-{hashlib.sha1(name.encode('utf-8')).hexdigest()[:6]}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("brief", help="the brief folder (holds brief.json)")
    ap.add_argument("units", help="your division as JSON: piece name -> list of part ids")
    ap.add_argument("--out", default=".", metavar="DIR", help="folder for the pictures (default: here)")
    ap.add_argument("--only", default=None, metavar="NAME", help="mark one piece or part id alone, the rest grey")
    ap.add_argument("--camera", default=None, metavar="ID", help="only this hero camera")
    a = ap.parse_args(argv)
    data = json.load(open(os.path.join(a.brief, "brief.json"), encoding="utf-8-sig"))
    units = json.load(open(a.units, encoding="utf-8-sig"))
    color_of = {e["part"]: tuple(int(e["color"][i:i + 2], 16) for i in (1, 3, 5)) for e in data.get("id_colors", [])}
    if not isinstance(units, dict):
        sys.exit(f'{a.units}: expected an object like {{"Hull": ["M1", "M3"]}}, piece name -> list of part ids')
    unit_of = {}
    for name, parts in units.items():
        if not isinstance(parts, list) or not all(isinstance(p, str) for p in parts):
            sys.exit(f'{a.units}: piece "{name}" needs a list of part ids, e.g. ["M1"] - got {json.dumps(parts)}')
        for p in parts:
            if p in unit_of:
                sys.exit(f"part {p} is in two pieces: {unit_of[p]} and {name}")
            unit_of[p] = name
    lines_only = sorted(p for p in unit_of if p not in color_of)
    if lines_only:
        print("not in the colour-ID maps (lines only or not visible in any hero camera):", ", ".join(lines_only))
    if a.only:
        if a.only in units:
            marked = set(units[a.only])
        elif a.only in color_of or a.only in unit_of:
            marked = {a.only}
        else:
            sys.exit(f"--only {a.only}: neither a piece of {a.units} nor a part id of brief.json")
        groups = [(a.only, MARK, marked)]
    else:
        groups = [(name, PALETTE[k % len(PALETTE)], set(units[name])) for k, name in enumerate(units)]
        if len(units) > len(PALETTE):
            print(f"{len(units)} pieces but {len(PALETTE)} colours: colours repeat - split the overview")
    os.makedirs(a.out, exist_ok=True)
    written = []
    for cam in data.get("cameras", []):
        if not cam.get("id_image") or (a.camera and cam["id"] != a.camera):
            continue
        ids = load_rgb(os.path.join(a.brief, cam["id_image"]))
        hero_path = os.path.join(a.brief, cam["image"]) if cam.get("image") else None
        hero = load_rgb(hero_path) if hero_path and os.path.exists(hero_path) else np.full_like(ids, 255)
        if hero.shape != ids.shape:
            hero = np.full_like(ids, 255)
        grey = hero.mean(axis=2, keepdims=True)
        out = (grey * 0.45 + 255 * 0.55).repeat(3, axis=2)  # pale copy of the hero picture
        key = ids.astype(np.int32) @ np.array([65536, 256, 1])
        rows = []
        for name, col, parts in groups:
            mask = np.zeros(key.shape, bool)
            for p in parts:
                c = color_of.get(p)
                if c is not None:
                    mask |= key == (c[0] * 65536 + c[1] * 256 + c[2])
            out[mask] = out[mask] * 0.25 + np.array(col) * 0.75
            rows.append((col, name) if mask.any() else (None, f"{name} (not visible here)"))
        if not a.only:
            rest = np.isin(key, [c[0] * 65536 + c[1] * 256 + c[2] for p, c in color_of.items() if p not in unit_of])
            if rest.any():
                out[rest] = NO_PIECE
                rows.append((NO_PIECE, "in no piece"))
        name = f"only_{file_part(a.only)}_{cam['id']}.png" if a.only else f"units_{cam['id']}.png"
        path = os.path.join(a.out, name)
        save_with_legend(np.clip(out, 0, 255).astype(np.uint8), rows, cam.get("name", cam["id"]), path)
        written.append(path)
    if not written:
        sys.exit("no hero camera with a colour-ID map in brief.json")
    print("\n".join(written))


if __name__ == "__main__":
    main()
