"""Notes mode (N): draw, create, move, connect and rotate notes in the viewport.

The heading is projected into the note plane with QPainter in perspective (stays sharp) and lies
over the drawing, like labels on a plan. Brackets at the top left and bottom right, the
leader lines run at right angles (see notes.leader).

Note octopus: from every anchor point arms point to further parts of the same kind – Shift+drag from the
anchor point or "Add selection to octopus" in the right-click menu. The arms are curved and magenta and only visible on the
selected note, so that they are clearly distinguished from the leader lines.

Notes are read from the core (read.note: records Notiz/Anker/Arm, read only) and written through core/notes.py.
A target under the cursor is a value for the writer: an anchor (notes.anchor) or an arm (notes.arm) – dictionaries.
"""
import math
import time

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QLineEdit, QMenu

from . import keymap, notes, theme
from .core import model, read
from .core import notes as core_notes
from .i18n import tr

FONT_PX = 64.0  # reference size of the text: layout in these pixels, then scaled into the world
FAMILIES = ["Bahnschrift Light", "Segoe UI Light", "Helvetica Neue", "Noto Sans", "DejaVu Sans"]
PAD = 0.32  # distance of the brackets around the text (fraction of the line height)
BRACKET = 0.5  # leg length of the brackets (fraction of the line height)
NEW_OFFSET_PX = (40, 72)  # new note on a line: this far to the right and above the anchor point
ICON_R = 9  # radius of the + and maximize buttons
HANDLE_R = 5  # ring at the lower left corner: drag = new leader line
DOT_R = 2.8
NEAR_DEPTH = 0.05  # point at the end of a leader line
HIT_PX = 8
STICKY_PX = 34  # maximize button stays as long as the cursor is this close to the note or button …
STICKY_S = 0.6  # … or this long after leaving
ROTATE_PER_PX = 0.01  # rotate (R): radians per pixel of mouse movement
ROTATE_SNAP = math.radians(15)  # with Ctrl
LINE_W = 1.3
ARM_W = 1.8  # arms of the note octopus
ARM_ALPHA = 210  # slightly transparent
ARM_GLOW = (6.0, 40)  # soft glow beneath: width, opacity
ARM_BEND = 0.22  # bend of the arms (fraction of their length on screen)
ARM_RING_R = 3.6  # open ring at the end of an arm
OCTO_DOT_R = 3.8  # selected note: anchor point with octopus – point, ring around it, soft glow (width, opacity)
OCTO_RING_R = 7.0
OCTO_GLOW = (5.0, 60)
OCCL_ARM = 24  # occlusion: samples per arm …
ARM_LIFT_PX = 4.0  # … checked this many pixels toward the camera (arms often lie on the surface they connect)
ARM_SAMPLES = 4000  # selection to octopus: at most this many points per part, to find the place nearest to the anchor
OCCL_GRID = (24, 6)  # occlusion: samples over the note plate (columns, rows)
OCCL_LEADER = 24  # … and per piece of a leader line
HIDDEN_ALPHA = 55  # notes mode: occluded parts pale (for finding them again), otherwise invisible
PLACEHOLDER = tr("Note")
PLACEHOLDER_ALPHA = 165
MIN_LINE_PX = {"s": 2.0, "m": 2.4, "l": 2.8, "xl": 3.4}  # never smaller from a distance (line height in px; artist: may become very small)
# … but in notes mode legible and grabbable: the text is fixed in world units (22–90 cm); in a scene of
# kilometers a dot was left of it at normal distance, which could neither be read nor clicked (artist 12.11.,
# harbor scene). Outside the mode the very small limit above still applies.
MIN_LINE_PX_NOTES = {"s": 11.0, "m": 13.0, "l": 15.0, "xl": 18.0}
# Backing of the plate in paper color (dark theme: dark gray, light: light), so that the text stays legible even in front of a
# light or dark object (artist 12.11.) – opacity 0…1
NOTE_BACK_ALPHA = 0.55  # (the artist named 10 %: in the image that is not enough – light text in front of a white surface stays illegible; from about half it works)
NOTE_SCALES = (1, 2, 5, 10, 25, 50, 100)  # note size of the scene: presets in the right-click menu
# Text is rendered into an image of roughly screen size (raster engine, clean anti-aliasing and hinting)
# and then drawn in perspective – directly projected text was barely legible when small
TEXT_BUCKETS = (2, 3, 4, 6, 8, 10, 12, 14, 17, 20, 24, 29, 35, 42, 50, 60, 72, 86, 104, 125, 150)  # line heights in px
TEXT_CACHE_MAX = 400


def camera_glyph(p, c, r, color):
    """Camera symbol around the center c (radius r): body, viewfinder, lens."""
    p.save()
    p.setPen(QPen(color, max(1.0, r * 0.14)))
    p.setBrush(Qt.NoBrush)
    w, h = r * 1.15, r * 0.78
    body = QRectF(c.x() - w / 2, c.y() - h / 2 + r * 0.08, w, h)
    p.drawRoundedRect(body, r * 0.12, r * 0.12)
    p.drawRect(QRectF(c.x() - w * 0.18, body.top() - r * 0.16, w * 0.36, r * 0.16))
    p.drawEllipse(QPointF(c.x(), body.center().y()), h * 0.3, h * 0.3)
    p.restore()


def note_font(px):
    font = QFont()
    font.setFamilies(FAMILIES)
    font.setWeight(QFont.Light)
    font.setPixelSize(max(1, int(round(px))))
    return font


_METRICS = {}
_TEXT_IMAGES = {}


def _text_image(text, color, line_px, dpr):
    """Heading as an image with line height ~line_px (screen pixels), cached."""
    bucket = next((b for b in TEXT_BUCKETS if b >= line_px), TEXT_BUCKETS[-1])
    key = (text, color.rgba(), bucket, dpr)
    image = _TEXT_IMAGES.get(key)
    if image is None:
        w, h, ascent = _layout(text)
        scale = bucket * dpr / h
        image = QImage(max(1, int(w * scale + 3)), max(1, int(h * scale + 2)), QImage.Format_ARGB32_Premultiplied)
        image.fill(0)
        p = QPainter(image)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        p.setFont(note_font(FONT_PX * scale))
        p.setPen(color)
        p.drawText(QPointF(1, ascent * scale + 1), text)
        p.end()
        if len(_TEXT_IMAGES) > TEXT_CACHE_MAX:
            _TEXT_IMAGES.clear()
        image = _TEXT_IMAGES[key] = (image, scale)
    return image


def _layout(title):
    """(Width, height, ascender) of the heading in reference pixels."""
    text = title or PLACEHOLDER
    if text not in _METRICS:
        fm = QFontMetricsF(note_font(FONT_PX))
        _METRICS[text] = (max(fm.horizontalAdvance(text), FONT_PX * 0.8), fm.ascent() + fm.descent(), fm.ascent())
    return _METRICS[text]


class NotesTool:
    def __init__(self, vp):
        self.vp = vp
        self.hover = None  # (kind, note id, index) under the cursor
        self.sticky = None  # (note id, time): note at which the maximize button still stands
        self.drag = None  # running drag: dict with "kind"
        self.editor = None  # (QLineEdit, note id, new?)
        self.last_size = "m"
        self.dismiss_click = False  # the next click only ends typing
        self._screen = {}  # note id -> screen geometry of the last image (for hits)
        self.occlusion = None  # note id -> (plate grid, [leader lines]) visible? – per image, None: everything visible

        # --- Geometry ---------------------------------------------------------
    def geometry(self, note):
        w, h, ascent = _layout(note.title)
        line = notes.SIZES.get(note.size, notes.SIZES["m"]) * read.note_size(self.vp.scene.core)
        floor = MIN_LINE_PX_NOTES if self.vp.notes_mode else MIN_LINE_PX
        line = max(line, floor.get(note.size, 12) * self._wpp(note.pos))  # minimum size on screen
        k = line / h  # world units per reference pixel
        r = notes.right_vector(note.yaw, self.vp.cam.right)
        pad = PAD * h

        def world(x, y):  # reference pixel (y down, 0 = top edge of the text) -> world
            return note.pos + r * (x * k) + notes.UP * ((h - y) * k)

        box = [world(-pad, -pad), world(w + pad, -pad), world(w + pad, h + pad), world(-pad, h + pad)]
        left, right = world(-pad, h + pad), world(w + pad, h + pad)
        leaders = [notes.leader(left, right, a.point) for a in note.anchors]
        return dict(w=w, h=h, ascent=ascent, k=k, r=r, pad=pad, world=world, box=box, leaders=leaders)

    @staticmethod
    def _cells(g):
        """Centers of the sample cells over the plate in reference pixels (rows × columns) and the cell size."""
        cols, rows = OCCL_GRID
        x0, y0, cw, ch = -g["pad"], -g["pad"], (g["w"] + 2 * g["pad"]) / cols, (g["h"] + 2 * g["pad"]) / rows
        return [(x0 + (i + 0.5) * cw, y0 + (j + 0.5) * ch) for j in range(rows) for i in range(cols)], (x0, y0, cw, ch)

    @staticmethod
    def _leader_samples(lead):
        start, knee, end = (np.asarray(q, float) for q in lead)
        t = np.linspace(0, 1, OCCL_LEADER + 1)[:, None]
        return np.concatenate([start + (knee - start) * t, (knee + (end - knee) * t)[1:]])

    def visibility(self, points_visible):
        """Which parts of the notes in the image just rendered are not occluded by surfaces/meshes – the same
        coverage map as for lines and points. points_visible: renderer.points_visible (directly after render)."""
        pts, slots, arms = self.samples()
        return self.distribute(points_visible(pts) if len(pts) else None, slots, arms)

    def samples(self):
        """The sample points of the occlusion of all notes -> (points (N, 3), slots, arms) for distribute."""
        pts, slots = [], []
        for note in self.vp.note_list():
            g = self.geometry(note)
            cells, _ = self._cells(g)
            box = [g["world"](x, y) for x, y in cells]
            leads = [self._leader_samples(lead) for lead in g["leaders"]]
            slots.append((note.id, len(pts), len(box), [len(s) for s in leads]))
            pts += box
            for s in leads:
                pts += list(s)
        arms = []  # arms of the octopus: only visible at the clicked anchor of the selected note
        focus = self.vp.ws.active_anchor
        note = read.note(self.vp.scene, focus[0]) if focus and self.vp.notes_active else None
        if note is not None and focus[0] == self.vp.ws.active_note and focus[1] < len(note.anchors):
            for i, e in self._arm_ends(note, focus[1]):
                arms.append(((note.id, focus[1], i), len(pts)))
                samples = self.arm_samples(note.anchors[focus[1]].point, e)
                eye = self.vp.cam.eye  # a few pixels toward the camera: the arm often lies exactly on the surface
                lift = np.broadcast_to(self.vp.cam.back, samples.shape) if self.vp.cam.ortho else eye - samples
                lift = lift / np.maximum(np.linalg.norm(lift, axis=1, keepdims=True), 1e-9)
                pts += list(samples + lift * np.array([[ARM_LIFT_PX * self._wpp(q)] for q in samples]))
        return np.array(pts, float).reshape(-1, 3), slots, arms

    @staticmethod
    def distribute(vis, slots, arms):
        """Visibility of the sample points (samples) -> per note (cells of the plate, leader lines), arms."""
        if vis is None:
            return {}
        out = {}
        for nid, at, nbox, nleads in slots:
            box = vis[at:at + nbox].reshape(OCCL_GRID[1], OCCL_GRID[0])
            at += nbox
            leads = []
            for n in nleads:
                leads.append(vis[at:at + n])
                at += n
            out[nid] = (box, leads)
        out["_arms"] = {key: vis[at:at + OCCL_ARM + 1] for key, at in arms}
        return out

    def _depth(self, point):
        return float((point - self.vp.cam.eye) @ -self.vp.cam.back)

    def _wpp(self, point):
        return float(self.vp._world_per_px(max(self._depth(point), 1e-3)))

        # --- Drawing ----------------------------------------------------------
    def draw(self, p):
        vp = self.vp
        self._screen = {}
        if not vp.ws.notes_visible or not vp.note_list():
            return
        active = vp.ws.active_note
        editing = self.editor[1] if self.editor else None
        hover_id = self.hover[1] if self.hover else None
        for note in sorted(vp.note_list(), key=lambda n: -self._depth(n.pos)):  # back to front
            g = self.geometry(note)
            pts = np.array(g["box"] + [q for lead in g["leaders"] for q in lead])
            s, ok = vp.project(pts)
            if not ok[:4].all():  # plate behind the camera: do not draw the note – but the octopus of the clicked
                self._arms_only(p, note, s, ok)  # anchor, yes (one is close to the parts)
                continue
            quad = QPolygonF([QPointF(*s[i]) for i in range(4)])
            in_mode = vp.notes_active
            color = QColor(theme.GRAPHITE)
            if in_mode and note.id == active:
                color = QColor(theme.TERRACOTTA)
            elif in_mode and note.id == hover_id:
                color = QColor(theme.OCHRE)
            elif not in_mode:
                color.setAlpha(205)
            if NOTE_BACK_ALPHA > 0:
                back = QColor(theme.PAPER)
                back.setAlphaF(NOTE_BACK_ALPHA * (color.alphaF() if not in_mode else 1.0))
                p.setPen(Qt.NoPen)
                p.setBrush(back)
                p.drawPolygon(quad)
            info = {"quad": quad, "anchors": [], "icons": {}, "handle": None, "members": []}
            occl = self.occlusion.get(note.id) if self.occlusion else None
            faint = QColor(color)
            faint.setAlpha(HIDDEN_ALPHA)
            # Leader lines (right-angled): start, bend, target – occluded pieces like with any line
            for j, a in enumerate(note.anchors):
                idx = 4 + 3 * j
                if not ok[idx:idx + 3].all():
                    continue
                end = QPointF(*s[idx + 2])
                info["anchors"].append((j, end))
                seen = occl[1][j] if occl is not None and j < len(occl[1]) else None
                for part_color, show in ((faint, False), (color, True)) if seen is not None else ((color, True),):
                    if not show and not in_mode:
                        continue  # outside notes mode occluded parts are invisible
                    pen = QPen(part_color, LINE_W, Qt.DashLine if a.lost else Qt.SolidLine)
                    pen.setCosmetic(True)
                    p.setPen(pen)
                    p.setBrush(Qt.NoBrush)
                    if seen is None:
                        p.drawPolyline(QPolygonF([QPointF(*s[idx + m]) for m in range(3)]))
                    else:
                        samples = self._leader_samples(g["leaders"][j])
                        q, qok = vp.project(samples)
                        run = []
                        for k in range(len(samples)):  # contiguous pieces of the same visibility
                            if qok[k] and bool(seen[k]) == show:
                                run.append(QPointF(*q[k]))
                            else:
                                if len(run) > 1:
                                    p.drawPolyline(QPolygonF(run))
                                run = []
                        if len(run) > 1:
                            p.drawPolyline(QPolygonF(run))
                    if seen is None or bool(seen[-1]) == show:
                        octo = in_mode and note.id == active and bool(a.members)
                        if octo:  # selected note, anchor with octopus: magenta, larger, with glow – "click here"
                            self._draw_octo_dot(p, end, show, vp.ws.active_anchor == (note.id, j))
                        else:
                            p.setBrush(Qt.NoBrush if a.lost else part_color)
                            p.drawEllipse(end, DOT_R, DOT_R)
                        if show and in_mode and note.id == active and vp.ws.active_anchor == (note.id, j) and                                 not octo:  # clicked: ring
                            ring = QPen(theme.OCTOPUS, 1.6)
                            p.setPen(ring)
                            p.setBrush(Qt.NoBrush)
                            p.drawEllipse(end, DOT_R + 3.2, DOT_R + 3.2)
            focus = vp.ws.active_anchor
            if in_mode and note.id == active and focus and focus[0] == note.id:  # arms only at the clicked anchor
                info["members"] = self._draw_arms(p, note, s, ok, focus[1])
            # Heading and brackets in the note plane
            w, h, pad = g["w"], g["h"], g["pad"]
            src = QPolygonF([QPointF(-pad, -pad), QPointF(w + pad, -pad), QPointF(w + pad, h + pad), QPointF(-pad, h + pad)])
            xf = QTransform()
            if not QTransform.quadToQuad(src, quad, xf):
                continue
            if occl is None or occl[0].all():  # fully visible: without clipping (brackets lie on the edge)
                self._draw_label(p, note, g, s, xf, color, editing)
            elif not occl[0].any():  # fully occluded: pale in notes mode, otherwise nothing
                if in_mode:
                    self._draw_label(p, note, g, s, xf, faint, editing)
            else:  # partly occluded: only the visible cells (in notes mode the occluded pale)
                for part_color, show in ((faint, False), (color, True)):
                    if show or in_mode:
                        self._draw_label(p, note, g, s, xf, part_color, editing, clip=self._clip(g, occl[0] == show))
            # Buttons and connection ring: only in notes mode, on the note under the cursor or the active one
            sticky_id = self.sticky[0] if self.sticky else None
            if in_mode and note.id in (hover_id, active, sticky_id):
                top_right, bottom_left = QPointF(*s[1]), QPointF(*s[3])
                info["icons"]["max"] = top_right + QPointF(ICON_R + 8, 0)
                info["icons"]["cam"] = top_right + QPointF(ICON_R + 8, 2 * ICON_R + 6)  # view as image onto the board
                info["handle"] = bottom_left
                self._draw_buttons(p, info, color)
            self._screen[note.id] = info
        self._draw_drag(p)

        # --- Note octopus --------------------------------------------------------
    def member_end(self, m):
        """End of an arm (read.Arm) in the world: on a line where that line is now; on a part the remembered place –
        if it no longer lies on the part (moved), its center. None: the part is deleted and no place known."""
        if m.curve_id is not None:
            return m.point
        pts = read.part_points(self.vp.scene.core, m.obj_id)
        if pts is None or not len(pts):
            return m.point
        lo, hi = pts.min(0), pts.max(0)
        slack = 0.02 * (hi - lo) + 1e-6
        if m.point is not None and np.all(m.point >= lo - slack) and np.all(m.point <= hi + slack):
            return m.point
        return (lo + hi) / 2

    def member_alive(self, m):
        core = self.vp.scene.core
        return read.find(core, m.obj_id) is not None and (m.curve_id is None
                                                            or read.line(core, m.curve_id) is not None)

    @staticmethod
    def _arm_path(a, b):
        """Curved arm from a to b (screen, while dragging): quadratic curve, arc to the side."""
        path = QPainterPath(a)
        d = b - a
        c = (a + b) / 2 + QPointF(-d.y(), d.x()) * ARM_BEND
        path.quadTo(c, b)
        return path

    def _arms_only(self, p, note, s, ok):
        """Note without plate in the image: only anchor point and arms of the clicked anchor (stays clickable)."""
        vp = self.vp
        focus = vp.ws.active_anchor
        if not (vp.notes_active and note.id == vp.ws.active_note and focus and focus[0] == note.id
                and focus[1] < len(note.anchors)):
            return
        j = focus[1]
        info = {"quad": QPolygonF(), "anchors": [], "icons": {}, "handle": None, "members": []}
        info["members"] = self._draw_arms(p, note, s, ok, j)
        if ok[4 + 3 * j + 2]:
            end = QPointF(*s[4 + 3 * j + 2])
            info["anchors"].append((j, end))
            self._draw_octo_dot(p, end, True, True)
        self._screen[note.id] = info

    def _draw_octo_dot(self, p, end, show, chosen):
        """Anchor point with octopus on the selected note: magenta, larger, soft ring around it (clicked: stronger
        ring). Occluded: pale like everything occluded."""
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        scale = 1.0 if show else HIDDEN_ALPHA / 255
        ink = QColor(theme.OCTOPUS)
        for width, alpha, r in ((OCTO_GLOW[0], OCTO_GLOW[1], OCTO_RING_R), (1.4 if not chosen else 2.0,
                                                                            150 if not chosen else 235, OCTO_RING_R)):
            c = QColor(ink)
            c.setAlpha(int(alpha * scale))
            pen = QPen(c, width)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(end, r, r)
        ink.setAlpha(int(255 * scale))
        p.setPen(Qt.NoPen)
        p.setBrush(ink)
        p.drawEllipse(end, OCTO_DOT_R, OCTO_DOT_R)
        p.restore()

    def arm_samples(self, anchor, end):
        """Arm from the anchor to the end of an arm as points in the world: quadratic arc, bent to the side on screen
        (bend ARM_BEND of its length) – in the world, so that surfaces can occlude it like a line."""
        cam = self.vp.cam
        a, b = np.asarray(anchor, float), np.asarray(end, float)
        mid = (a + b) / 2
        d = b - a
        dx, dy = float(d @ cam.right), -float(d @ cam.up)  # screen direction (y down), in world lengths
        bend = (cam.right * -dy - cam.up * dx) * ARM_BEND  # (-dy, dx) on screen, back into the world
        c = mid + bend
        ray = cam.eye - c  # arched toward the camera (along the line of sight: the same on screen), otherwise the
        gap = float(np.linalg.norm(ray))  # arc would run behind the surface – near the camera at most up to half the
        if getattr(cam, "ortho", False):  # orthographic: sight rays parallel
            c = c + cam.back * float(np.linalg.norm(bend))
        else:
            c = c + ray / max(gap, 1e-9) * min(float(np.linalg.norm(bend)), 0.5 * gap)  # distance (never behind it)
        t = np.linspace(0.0, 1.0, OCCL_ARM + 1)[:, None]
        return (1 - t) ** 2 * a + 2 * (1 - t) * t * c + t ** 2 * b

    def _arm_ends(self, note, j):
        """[(arm index, world end)] of the living or still known ends at anchor j."""
        anchor = note.anchors[j]
        return [(i, e) for i, m in enumerate(anchor.members) for e in [self.member_end(m)] if e is not None]

    def _draw_arms(self, p, note, s, ok, j):
        """Draw arms at the clicked anchor j of the selected note – occluded pieces pale like with the
        leader lines -> [((anchor, arm), screen point)] for the hits."""
        out = []
        if j >= len(note.anchors):
            return out
        anchor = note.anchors[j]
        seen_all = (self.occlusion or {}).get("_arms", {})
        hover = self.hover
        for i, e in self._arm_ends(note, j):
            m = anchor.members[i]
            samples = self.arm_samples(anchor.point, e)
            q, qok = self.vp.project(samples)
            if qok.sum() < 2:  # fully behind the camera
                continue
            end = QPointF(*q[-1]) if qok[-1] else None  # end behind the camera: only the visible piece
            seen = seen_all.get((note.id, j, i))
            hot = hover is not None and hover[0] == "member" and hover[1] == note.id and hover[2] == (j, i)
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(Qt.NoBrush)
            for show in ((False, True) if seen is not None else (True,)):
                k = 1.0 if show else HIDDEN_ALPHA / ARM_ALPHA
                runs, run = [], []
                for n in range(len(samples)):  # contiguous pieces of the same visibility
                    if qok[n] and (seen is None or bool(seen[n]) == show):
                        run.append(QPointF(*q[n]))
                    else:
                        if len(run) > 1:
                            runs.append(run)
                        run = [QPointF(*q[n])] if qok[n] and run else []
                if len(run) > 1:
                    runs.append(run)
                ink = QColor(theme.TERRACOTTA if hot else theme.OCTOPUS)
                for width, alpha, style in ((ARM_GLOW[0] + (2.0 if hot else 0.0), ARM_GLOW[1], Qt.SolidLine),
                                            (ARM_W + (0.6 if hot else 0.0), ARM_ALPHA,
                                             Qt.SolidLine if self.member_alive(m) else Qt.DashLine)):
                    c = QColor(ink)
                    c.setAlpha(int(alpha * k))
                    pen = QPen(c, width, style, Qt.RoundCap, Qt.RoundJoin)
                    pen.setCosmetic(True)
                    p.setPen(pen)
                    for r in runs:
                        p.drawPolyline(QPolygonF(r))
            if end is None:
                p.restore()
                continue
            end_seen = seen is None or bool(seen[-1])
            ring = QColor(theme.TERRACOTTA if hot else theme.OCTOPUS)
            ring.setAlpha(ARM_ALPHA if end_seen else HIDDEN_ALPHA)
            pen = QPen(ring, ARM_W)
            pen.setCosmetic(True)
            p.setPen(pen)
            paper = QColor(theme.PAPER)
            paper.setAlpha(255 if end_seen else HIDDEN_ALPHA)
            p.setBrush(paper)
            p.drawEllipse(end, ARM_RING_R, ARM_RING_R)
            p.restore()
            out.append(((j, i), end))
        return out

    def _member_target(self, pos, group=False):
        """Part under the cursor for an arm (notes.arm): line (of a stroke object) or surface/mesh – never a plane
        or a helper surface. Copies under symmetry/array are not clickable: the original is hit. group: the null the
        part lies in (whole group; without a null the part itself)."""
        vp = self.vp
        core = vp.scene.core
        ref, point, _ = vp._front_curve(pos, exact_over_surface=True)  # the frontmost surface wins
        line = read.line(core, ref[2]) if ref is not None else None
        if line is not None:
            o, member_part = line
            if group:
                return self._group_member(o.id, point)
            pts = read.points(o, member_part)
            _, t = notes.curve_param(pts, point)
            return core_notes.arm(o.id, member_part.id, notes.curve_point(pts, t), t)
        id, hit, _ = vp._mesh_under(pos)
        part = read.find(core, id) if id is not None and hit is not None else None
        if part is None or (part[1] is not None and model.helper_surface(part[1])):
            return None
        if group:
            return self._group_member(id, hit)
        return core_notes.arm(id, None, hit)

    def _group_member(self, id, point):
        """Arm to the null the part lies in (a surface: the null of its line object) – without one to the part."""
        null = read.find(self.vp.scene.core, id)[0].parent
        return core_notes.arm(null if null is not None else id, None, point)

    def click_member(self, pos, group=False):
        """Shift+click in notes mode on a part: onto the octopus of the selected anchor (if the note is selected and has
        only one leader line: onto that one) – Shift+click again removes it. True: click consumed."""
        vp = self.vp
        note = read.note(vp.scene, vp.ws.active_note)
        if note is None or not any(n.id == note.id for n in vp.note_list()):
            return False
        target = self._member_target(pos, group)
        if target is None:
            return False
        if vp.ws.active_anchor and vp.ws.active_anchor[0] == note.id and vp.ws.active_anchor[1] < len(note.anchors):
            j = vp.ws.active_anchor[1]
        elif len(note.anchors) == 1:
            j = 0
            vp.ws.active_anchor = (note.id, 0)  # so its arms are visible
        else:
            vp.notify(tr("Octopus: first click the anchor point the parts should go to (the note has several)"))
            return True
        anchor = note.anchors[j]
        i = next((k for k, m in enumerate(anchor.members) if _same(m, target)), None)
        if i is not None:
            self.remove_member(note.id, j, i)
            return True
        if target["curve"] is None and target["obj"] in self._anchor_parts(note, j):
            vp.notify(tr("Octopus: that is already the part at the end of the leader line"))
            return True
        if self.add_member(note.id, j, target):
            core = vp.scene.core
            name = read.name(core, target["obj"])
            what = tr("Group “{0}” (everything inside)").format(name) if read.kind(core, target["obj"]) == "null" else f"„{name}“"
            vp.notify(tr("{0}: {1} to the octopus – {2} arm(s) · Shift+click again: back out · Ctrl+Shift+click: the "
            "whole group").format(note.title or PLACEHOLDER, what, len(anchor.members) + 1))
        return True

    def _anchor_parts(self, note, j):
        a = note.anchors[j]
        if a.curve_id is not None:
            return set()
        oid = self.vp._anchor_object(note.id, j, a.point)
        return {oid} if oid is not None else set()

    def add_member(self, nid, j, member):
        """Attach an arm (notes.arm) to anchor j of the note (one undo step). False: already there."""
        note = read.note(self.vp.scene, nid)
        if note is None or j >= len(note.anchors) or member is None:
            return False
        if member["curve"] is None and member["obj"] in self._anchor_parts(note, j):  # the part at the anchor itself
            return False
        if not self._written(core_notes.arms_attached(self.vp.scene.core, nid, j, [member])):
            return False
        self.vp.ws.active_note = nid
        return True

    def _written(self, changed):
        """After a writer of core/notes.py: close the undo step and show the new state. -> changed?"""
        if changed:
            self.vp.scene.core.step()
            self.vp._changed()
        return bool(changed)

    def add_selection(self, nid, j):
        """Selection to octopus: selected objects (nulls: everything inside) and selected lines as arms at anchor j – one
        undo step. End of each arm: the place of the part nearest to the anchor. -> number of new arms."""
        vp = self.vp
        core = vp.scene.core
        note = read.note(vp.scene, nid)
        if note is None or j >= len(note.anchors):
            return 0
        anchor = note.anchors[j]
        members = []
        for id in vp.ws.selection:
            if not _octopus_part(core, id):
                continue
            pts = read.part_points(core, id)
            point = None
            if pts is not None and len(pts):
                if len(pts) > ARM_SAMPLES:
                    pts = pts[:: len(pts) // ARM_SAMPLES + 1]
                point = pts[int(np.argmin(np.linalg.norm(pts - anchor.point, axis=1)))]
            members.append(core_notes.arm(id, None, point))
        for ref in vp.ws.edge_selection:
            line = read.line(core, ref[2]) if ref[0] == "line" else None
            pts = read.points(*line) if line is not None else None
            if pts is not None and len(pts) >= 2:
                _, t = notes.curve_param(pts, anchor.point)
                members.append(core_notes.arm(line[0].id, line[1].id, notes.curve_point(pts, t), t))
        new = core_notes.arms_attached(core, nid, j, members)
        if not self._written(new):
            vp.notify(tr("Octopus: nothing new in the selection (select objects or lines, then add)"))
            return 0
        vp.ws.active_note, vp.ws.active_anchor = nid, (nid, j)  # its arms show
        vp.notify(keymap.fmt(tr('{0}: {1} part(s) added to the octopus ({2} arm(s)) – {key:edit.undo} undoes it')).format(note.title or PLACEHOLDER, new, len(anchor.members) + new))
        return new

    def remove_member(self, nid, j, i):
        if self._written(core_notes.arms_removed(self.vp.scene.core, nid, j, i)):
            self.vp.notify(keymap.fmt(tr('Octopus arm removed – {key:edit.undo} brings it back')))

    def clear_members(self, nid, j):
        self._written(core_notes.arms_removed(self.vp.scene.core, nid, j))

    def _clip(self, g, mask):
        """Cells of the plate (mask: rows × columns) as a path in reference pixels; edge cells extend beyond the edge
        so that the brackets on the edge are not half cut off."""
        _, (x0, y0, cw, ch) = self._cells(g)
        path = QPainterPath()
        rows, cols = mask.shape
        out = 0.25 * g["h"]
        for j in range(rows):
            for i in range(cols):
                if mask[j, i]:
                    r = QRectF(x0 + i * cw, y0 + j * ch, cw, ch).adjusted(-0.01 * cw, -0.01 * ch, 0.01 * cw, 0.01 * ch)
                    r.adjust(-out if i == 0 else 0, -out if j == 0 else 0,
                             out if i == cols - 1 else 0, out if j == rows - 1 else 0)
                    path.addRect(r)
        return path.simplified()

    def _draw_label(self, p, note, g, s, xf, color, editing, clip=None):
        """Brackets, content point and heading in the note plane (clip: only this part of the plate)."""
        w, h, pad = g["w"], g["h"], g["pad"]
        p.save()
        p.setTransform(xf, True)
        if clip is not None:
            p.setClipPath(clip)
        pen = QPen(color, LINE_W)
        pen.setCosmetic(True)
        if note.review:  # review draft (not yet adopted): dashed brackets
            pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        b = BRACKET * h
        p.drawPolyline(QPolygonF([QPointF(-pad, -pad + b), QPointF(-pad, -pad), QPointF(-pad + b, -pad)]))
        p.drawPolyline(QPolygonF([QPointF(w + pad, h + pad - b), QPointF(w + pad, h + pad), QPointF(w + pad - b, h + pad)]))
        if note.board.get("items"):  # note board has content: small dot at the top right
            p.setBrush(color)
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(w + pad, -pad), 0.09 * h, 0.09 * h)
        if note.id != editing:
            text_color = QColor(color)
            if not note.title:
                text_color.setAlpha(min(text_color.alpha(), PLACEHOLDER_ALPHA))
            line_px = math.hypot(*(s[3] - s[0])) * h / (h + 2 * pad)  # line height on screen
            dpr = round(self.vp.devicePixelRatioF(), 2)
            image, scale = _text_image(note.title or PLACEHOLDER, text_color, line_px, dpr)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(QRectF(-1 / scale, -1 / scale, image.width() / scale, image.height() / scale), image)
        p.restore()

    def _draw_buttons(self, p, info, color):
        hover = self.hover
        for name, c in info["icons"].items():
            hot = hover is not None and hover[0] == name
            bg = QColor(theme.PAPER)
            bg.setAlpha(235)
            p.setBrush(bg)
            p.setPen(QPen(theme.TERRACOTTA if hot else color, 1.2))
            p.drawEllipse(c, ICON_R, ICON_R)
            q = ICON_R * 0.45
            if name == "plus":
                p.drawLine(c + QPointF(-q, 0), c + QPointF(q, 0))
                p.drawLine(c + QPointF(0, -q), c + QPointF(0, q))
            elif name == "cam":
                camera_glyph(p, c, ICON_R * 0.62, QColor(theme.TERRACOTTA) if hot else QColor(color))
            else:  # maximize: two corners
                for sx, sy in ((-1, -1), (1, 1)):
                    corner = c + QPointF(sx * q, sy * q)
                    p.drawLine(corner, corner - QPointF(sx * q * 0.9, 0))
                    p.drawLine(corner, corner - QPointF(0, sy * q * 0.9))
        if info["handle"] is not None:
            hot = hover is not None and hover[0] == "handle"
            p.setBrush(QColor(theme.PAPER))
            p.setPen(QPen(theme.TERRACOTTA if hot else color, 1.4))
            p.drawEllipse(info["handle"], HANDLE_R, HANDLE_R)

    def _draw_drag(self, p):
        d = self.drag
        if d is not None and d["kind"] == "arm" and d.get("cursor") is not None:
            self._draw_arm_drag(p, d)
            return
        if d is None or d["kind"] not in ("leader", "anchor") or d.get("cursor") is None:
            return
        info = self._screen.get(d["note"])
        if info is None:
            return
        start = info["handle"] or info["quad"][3]
        if d["kind"] == "anchor":
            note = read.note(self.vp.scene, d["note"])
            g = self.geometry(note)
            s, ok = self.vp.project(np.array(g["leaders"][d["index"]][:1]))
            start = QPointF(*s[0]) if ok[0] else start
        target = d.get("target")
        pen = QPen(theme.TERRACOTTA if target is not None else theme.GRAPHITE_SOFT, 1.4, Qt.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawLine(start, d["cursor"])
        if target is not None:
            s, ok = self.vp.project(np.array([target["point"]], float))
            if ok[0]:
                p.setBrush(theme.TERRACOTTA)
                p.drawEllipse(QPointF(*s[0]), DOT_R + 1.5, DOT_R + 1.5)

    def _draw_arm_drag(self, p, d):
        """Shift+drag from the anchor point: arm to the cursor, snaps to the part underneath."""
        note = read.note(self.vp.scene, d["note"])
        s, ok = self.vp.project(note.anchors[d["index"]].point[None])
        if not ok[0]:
            return
        target = d.get("target")
        color = QColor(theme.OCTOPUS)
        if target is None:
            color.setAlpha(150)
        p.setPen(QPen(color, 1.4, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        end = d["cursor"]
        if target is not None:
            q, qok = self.vp.project(np.array([target["point"]], float))
            end = QPointF(*q[0]) if qok[0] else end
        p.drawPath(self._arm_path(QPointF(*s[0]), end))
        if target is not None:
            p.setBrush(theme.OCTOPUS)
            p.drawEllipse(end, ARM_RING_R + 1, ARM_RING_R + 1)

        # --- Hits -----------------------------------------------------------
    def hit(self, pos):
        """(Kind, note id, index) under the cursor: plus, max, handle, member (index (anchor, arm)), anchor, note –
        or None."""
        order = sorted(self.vp.note_list(), key=lambda n: self._depth(n.pos))  # front first
        near = lambda q, r: (q - pos).manhattanLength() <= r * 1.5
        for note in order:
            info = self._screen.get(note.id)
            if info is None:
                continue
            for name, c in info["icons"].items():
                if near(c, ICON_R + 6):
                    return name, note.id, None
            if info["handle"] is not None and near(info["handle"], HANDLE_R + 3):
                return "handle", note.id, None
            for ji, end in info.get("members", ()):
                if near(end, HIT_PX):
                    return "member", note.id, ji
            for j, end in info["anchors"]:
                if near(end, HIT_PX):
                    return "anchor", note.id, j
        for note in order:
            info = self._screen.get(note.id)
            if info is not None and info["quad"].containsPoint(pos, Qt.OddEvenFill):
                return "note", note.id, None
        return None

        # --- Input (from the viewport, only in notes mode) -----------------------
    def press(self, e):
        vp = self.vp
        pos = e.position()
        if self.drag is not None and self.drag["kind"] == "rotate":
            self._end_rotate(e.button() == Qt.LeftButton)
            return True
        if self.editor is not None:  # click only ends typing (creates no new note)
            self.finish_edit()
            self.drag = None
            return True
        if vp._in_gizmo(pos):
            return False
        hit = self.hit(pos)
        if e.button() == Qt.RightButton:
            if hit is None:
                return False
            self._menu(hit, e.globalPosition().toPoint())
            return True
        if e.button() != Qt.LeftButton:
            return False
        ctrl = bool(e.modifiers() & Qt.ControlModifier)
        if hit is None:
            self.drag = {"kind": "create", "press": QPointF(pos), "mods": e.modifiers()}
        elif hit[0] == "max":
            self.drag = None
            self.open_board(hit[1])
        elif hit[0] == "cam":
            self.drag = None
            self.snapshot(hit[1])
        elif hit[0] == "handle" or (hit[0] == "note" and ctrl):
            self.drag = {"kind": "leader", "note": hit[1], "cursor": QPointF(pos), "target": None}
        elif hit[0] == "anchor" and e.modifiers() & Qt.ShiftModifier:  # Shift: drag arm of the note octopus …
            if vp.ws.active_anchor == (hit[1], hit[2]):
                self.drag = {"kind": "arm", "note": hit[1], "index": hit[2], "cursor": QPointF(pos), "target": None}
            else:  # … only from the clicked anchor (whose arms are visible): otherwise select first
                vp.ws.active_note = hit[1]
                vp.ws.active_anchor = (hit[1], hit[2])
                self.drag = None
                vp.notify(tr("Anchor point selected – its octopus arms are visible; Shift+drag attaches more"))
        elif hit[0] == "member":
            self.drag = None  # (Del, right click or Shift+click removes the arm)
            if e.modifiers() & Qt.ShiftModifier:
                self.remove_member(hit[1], *hit[2])
        elif hit[0] == "anchor":
            self.drag = {"kind": "anchor", "note": hit[1], "index": hit[2], "press": QPointF(pos), "cursor": None,
                         "target": None}
        else:
            note = read.note(vp.scene, hit[1])
            vp.ws.active_note = note.id
            vp.ws.active_anchor = None  # the whole note: all its parts glow
            self.drag = {"kind": "move", "note": note.id, "press": QPointF(pos), "start": np.array(note.pos, float),
                         "moved": False}
        return True

    def move(self, e):
        vp = self.vp
        pos = e.position()
        d = self.drag
        if d is None:
            self.hover = self.hit(pos)
            self._update_sticky(pos)
            return
        if d["kind"] == "rotate":
            yaw = d["yaw0"] - (pos.x() - d["x0"]) * ROTATE_PER_PX
            if e.modifiers() & Qt.ControlModifier:
                yaw = round(yaw / ROTATE_SNAP) * ROTATE_SNAP
            core_notes.set_values(vp.scene.core, d["note"], yaw=float(yaw))  # (open step until the click)
            vp._changed()
            vp.notify(tr("Rotate note: {0:.0f}° – click: done · Esc/right-click: back · Ctrl: 15° steps").format(math.degrees(yaw) % 360))
        elif d["kind"] == "move":
            if not d["moved"] and (pos - d["press"]).manhattanLength() < 4:
                return
            d["moved"] = True
            delta = self._screen_delta(d["start"], d["press"], pos)
            if e.modifiers() & Qt.ShiftModifier:  # Shift: vertical only
                delta = notes.UP * float(delta @ notes.UP)
            core_notes.set_values(vp.scene.core, d["note"], pos=d["start"] + delta)  # (open step: the drag from the beginning)
            vp._changed()
        elif d["kind"] == "arm":
            d["cursor"] = QPointF(pos)
            d["target"] = self._member_target(pos)
        elif d["kind"] in ("leader", "anchor"):
            if d["kind"] == "anchor" and d["cursor"] is None and (pos - d["press"]).manhattanLength() < 4:
                return
            d["cursor"] = QPointF(pos)
            d["target"] = self._anchor_target(pos)

    def release(self, e):
        vp = self.vp
        pos = e.position()
        d, self.drag = self.drag, None
        if d is None:
            return
        if d["kind"] == "rotate":
            self.drag = d  # rotating continues until the click
            return
        if d["kind"] == "move" and d["moved"]:
            vp.scene.core.step()  # the whole drag of the note: one undo step
        if d["kind"] == "create":  # click into the void: no note active any more (new note: double click)
            click = (pos - d["press"]).manhattanLength() < 4
            if click and d.get("mods", 0) & Qt.ShiftModifier and \
                    self.click_member(pos, bool(d["mods"] & Qt.ControlModifier)):
                pass  # Shift+click on a part: onto the octopus or off it
            elif click and vp.ws.active_note is not None:
                vp.ws.active_note = vp.ws.active_anchor = None
        elif d["kind"] == "leader":
            target = d.get("target") or self._anchor_target(pos)
            note = read.note(vp.scene, d["note"])
            if target is not None and note is not None:
                self._written(core_notes.anchor_set(vp.scene.core, note.id, len(note.anchors), target))
                vp.ws.active_note = d["note"]
                vp.notify(tr("{0}: connected ({1} connection(s))").format(note.title or PLACEHOLDER, len(note.anchors) + 1))
            else:
                vp.notify(tr("Leader line: release on a line, a point or a surface"))
        elif d["kind"] == "arm":
            target = d.get("target") or self._member_target(pos)
            if target is None:
                vp.notify(tr("Octopus: release on a line, a surface or a mesh"))
            elif self.add_member(d["note"], d["index"], target):
                note = read.note(vp.scene, d["note"])
                vp.notify(keymap.fmt(tr('{0}: arm attached ({1} arm(s)) – {key:notes.delete} on the ring removes it')).format(note.title or PLACEHOLDER, len(note.anchors[d['index']].members)))
            else:
                vp.notify(tr("Octopus: this part is already included (or is the part at the anchor itself)"))
        elif d["kind"] == "anchor" and d["cursor"] is None:  # click on the anchor point: only its parts glow,
            vp.ws.active_note = d["note"]  # its arms appear – again: off again (whole note)
            pick = (d["note"], d["index"])
            vp.ws.active_anchor = None if vp.ws.active_anchor == pick else pick
        elif d["kind"] == "anchor" and d["cursor"] is not None:
            self._written(core_notes.anchor_set(vp.scene.core, d["note"], d["index"], d["target"]))
            if d["target"] is None:
                vp.notify(keymap.fmt(tr('Detached – {key:edit.undo} brings it back')))
        self.hover = self.hit(pos)

    def _update_sticky(self, pos):
        """The maximize button does not disappear immediately: it stays as long as the cursor is near the
        note or the button, and for a short time after."""
        now = time.monotonic()
        if self.hover is not None:
            self.sticky = (self.hover[1], now)
            return
        if self.sticky is None:
            return
        info = self._screen.get(self.sticky[0])
        if info is not None:
            area = info["quad"].boundingRect()
            for c in info["icons"].values():
                area = area.united(QRectF(c.x() - ICON_R, c.y() - ICON_R, 2 * ICON_R, 2 * ICON_R))
            if area.adjusted(-STICKY_PX, -STICKY_PX, STICKY_PX, STICKY_PX).contains(pos):
                self.sticky = (self.sticky[0], now)
                return
        if now - self.sticky[1] > STICKY_S:
            self.sticky = None

    def double_click(self, e):
        hit = self.hit(e.position())
        self.drag = None
        if hit is None:  # double click into the void or onto a line: new note
            self._create(e.position())
            return True
        if hit[0] != "note":
            return False
        self.edit(hit[1])
        return True

    def key(self, e):
        """Fixed keys in notes mode (Esc, Enter while rotating); True = handled. The changeable ones come through
        key_action (keymap.py: notes.delete, notes.rotate, notes.rename)."""
        vp = self.vp
        k = e.key()
        if self.drag is not None and self.drag["kind"] == "rotate":
            if k == Qt.Key_Escape:
                self._end_rotate(False)
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                self._end_rotate(True)
                return True
        if k == Qt.Key_Escape:
            if vp.ws.active_anchor is not None and vp.ws.active_anchor[0] == vp.ws.active_note:
                vp.ws.active_anchor = None  # first back to the whole note
                vp._changed()
            elif vp.ws.active_note is not None:
                vp.ws.active_note = vp.ws.active_anchor = None
                vp._changed()
            elif vp.ws.timing_mode:
                return False  # shots: Esc continues (gizmo, camera)
            else:
                vp.set_notes_mode(False)
            return True
        return False

    def key_action(self, action, e):
        """A notes key of the keymap ("delete", "rotate", "rename") on the note under the cursor or the active one;
        True = handled. In Shots, rotating only over a note (otherwise the key turns the gizmo)."""
        vp = self.vp
        if action == "rotate" and vp.ws.timing_mode and self.hover is None:
            return False
        target = self.hover[1] if self.hover else vp.ws.active_note
        note = read.note(vp.scene, target)
        if note is None:
            return False
        if action == "delete":
            if self.hover and self.hover[0] == "member":
                self.remove_member(note.id, *self.hover[2])
            elif self.hover and self.hover[0] == "anchor":
                self._remove_anchor(note.id, self.hover[2])
                vp.notify(keymap.fmt(tr("Detached – {key:edit.undo} brings it back")))
            else:
                self.delete(note.id)
            self.hover = None
            vp._changed()
            return True
        if action == "rotate":
            if not e.isAutoRepeat():
                self.start_rotate(note.id)
            return True
        if action == "rename":  # (not Enter: it arrives here from confirming the heading)
            self.edit(note.id)
            return True
        return False

    def cancel(self):
        """Leave mode or new scene: end running drags and inputs."""
        if self.drag is not None and self.drag["kind"] == "rotate":
            self._end_rotate(True)
        elif self.drag is not None and self.drag["kind"] == "move" and self.drag.get("moved"):
            self.vp.scene.core.step()
        self.drag = None
        self.hover = None
        self.sticky = None
        self.finish_edit()

        # --- Actions ----------------------------------------------------------
    def _screen_delta(self, start, press, pos):
        """Displacement in the image plane through start that corresponds to the mouse movement press -> pos."""
        vp = self.vp
        n = vp.cam.back
        hits = []
        for q in (press, pos):
            eye, d = vp.ray(q)
            denom = float(d @ n)
            if abs(denom) < 1e-9:
                return np.zeros(3)
            hits.append(eye + d * float((start - eye) @ n) / denom)
        return hits[1] - hits[0]

    def _anchor_target(self, pos):
        """Target of a leader line under the cursor (notes.anchor): line (ends snap) or point on a surface. In
        shots: a stroke of the currently shown flipbook drawing or a point on a flipbook plane."""
        vp = self.vp
        if vp.ws.timing_mode:
            return vp._shot_anchor_target(pos)
        ref, point, _ = vp._front_curve(pos, exact_over_surface=True)  # the frontmost surface wins
        line = read.line(vp.scene.core, ref[2]) if ref is not None else None
        if line is not None:
            pts = read.points(*line)
            _, t = notes.curve_param(pts, point)
            ends, ok = vp.project(pts[[0, -1]])
            for end, flag, value in zip(ends, ok, (0.0, 1.0)):
                if flag and math.hypot(end[0] - pos.x(), end[1] - pos.y()) <= HIT_PX + 2:
                    t = value
            return core_notes.anchor(notes.curve_point(pts, t), line[1].id, t)
        point = vp._surface_under(pos)[1]
        return core_notes.anchor(point) if point is not None else None

    def _create(self, pos):
        vp = self.vp
        anchor = self._anchor_target(pos)
        if anchor is not None and (anchor["curve"] is not None or vp.ws.timing_mode):  # shots: also on the plane
            at = np.array(anchor["point"], float)
            r = notes.right_vector(None, vp.cam.right)
            wpp = self._wpp(at)
            where = at + r * NEW_OFFSET_PX[0] * wpp + notes.UP * NEW_OFFSET_PX[1] * wpp
        else:
            anchor = None
            where = self._free_spot(pos)
        # (the step stays open until the title is set: Esc on an empty new note takes it back)
        nid = core_notes.created(vp.scene.core, "", where, self.last_size, anchors=[anchor] if anchor is not None else [],
                               shot=bool(vp.ws.timing_mode))
        vp.ws.active_note = nid
        vp._changed()
        self.edit(nid, new=True)

    def _free_spot(self, pos):
        """Note in empty space: under the cursor at the depth of the line nearest on screen
        (without lines: depth of the camera pivot). A drawing surface or mesh directly under
        the cursor wins if it is closer to the camera – then the note sits on that surface."""
        vp = self.vp
        cam = vp.cam
        view = -cam.back
        depth = float((cam.target - cam.eye) @ view)
        lines = vp._shown_lines()
        if lines:
            pts = np.vstack([read.points(o, member_part) for o, member_part in lines])
            screen, ok = vp.project(pts)
            dist = np.hypot(screen[:, 0] - pos.x(), screen[:, 1] - pos.y())
            dist[~ok | np.isnan(dist)] = np.inf
            k = int(np.argmin(dist))
            if np.isfinite(dist[k]):
                depth = float((pts[k] - cam.eye) @ view)
        surface, hit, _ = vp._mesh_under(pos)  # drawing surfaces and meshes (no planes)
        if hit is not None and NEAR_DEPTH < float((hit - cam.eye) @ view) < depth:
            return np.asarray(hit, float)
        origin, d = vp.ray(pos)
        s = (depth - float((origin - cam.eye) @ view)) / max(float(d @ view), 1e-9)
        return origin + d * s

    def delete(self, nid):
        vp = self.vp
        note = read.note(vp.scene, nid)
        if note is None or not core_notes.removed(vp.scene.core, nid):
            return
        vp.scene.core.step()
        if vp.ws.timing_mode:  # shots: their cameras go along (they lie only on their board – read.shots)
            shots = read.shots(vp.scene)
            for v in vp.ws.viewports:
                if v._look is not None and shots.camera_by_id(v._look) is None:
                    v.leave_camera()
            vp.ws.timing_changed.emit()
        if vp.ws.active_note == nid:
            vp.ws.active_note = None
        vp.notify(keymap.fmt(tr('Note {0} deleted – {key:edit.undo} brings it back')).format(note.title or PLACEHOLDER))
        vp._changed()

    def set_scene_scale(self, factor):
        """Note size of the scene: factor on all font sizes (stored with the scene; one undo step)."""
        core = self.vp.scene.core
        if self._written(core_notes.size_set(core, factor)):
            self.vp.notify(tr("Note size of the scene: × {0:g}").format(read.note_size(core)))

    def ask_scene_scale(self):
        from PySide6.QtWidgets import QInputDialog
        value, ok = QInputDialog.getDouble(self.vp, tr("Note size of the scene"), tr("Factor for all notes of this scene:"),
                                           read.note_size(self.vp.scene.core), 0.01, 10000.0, 2)
        if ok:
            self.set_scene_scale(value)

    def set_size(self, nid, size):
        if not core_notes.set_values(self.vp.scene.core, nid, size=size):
            return
        self.vp.scene.core.step()
        self.last_size = size
        self.vp._changed()

    def set_follow(self, nid, follow):
        note = read.note(self.vp.scene, nid)
        if note is None:
            return
        yaw = None if follow else float(notes.yaw_of(notes.right_vector(note.yaw, self.vp.cam.right)))
        if core_notes.set_values(self.vp.scene.core, nid, yaw=yaw):
            self.vp.scene.core.step()
        self.vp._changed()

    def start_rotate(self, nid):
        vp = self.vp
        note = read.note(vp.scene, nid)
        x = vp._last_pos.x() if vp._last_pos is not None else vp.width() / 2
        yaw0 = float(notes.yaw_of(notes.right_vector(note.yaw, vp.cam.right)))
        core_notes.set_values(vp.scene.core, nid, yaw=yaw0)  # (open step until the click; Esc takes it back)
        self.drag = {"kind": "rotate", "note": nid, "yaw0": yaw0, "x0": x}
        vp._mode = "note"  # a modal gesture of the viewport (Viewport._handgriff): also ends on withdrawal
        vp.ws.active_note = nid
        vp.notify(tr("Rotate note: mouse left/right · Ctrl: 15° steps · click: done · Esc/right-click: back"))
        vp.update()

    @property
    def rotates(self):
        """Is a note being rotated (R: until the click)?"""
        return self.drag is not None and self.drag["kind"] == "rotate"

    def _end_rotate(self, keep):
        self.drag = None
        self.vp._mode = None
        core = self.vp.scene.core
        if keep:
            core.step()
        else:
            core.discard()
        self.vp._changed()

    def clear_anchors(self, nid):
        self._written(core_notes.anchor_emptied(self.vp.scene.core, nid))

    def open_board(self, nid):
        from .note_board import open_board
        self.vp.ws.active_note = nid
        open_board(self.vp, nid)

    def snapshot(self, nid):
        """Camera button: view (without controls) as image onto the board of the note – in shots a new camera."""
        from .note_board import insert_snapshot
        note = read.note(self.vp.scene, nid)
        if self.vp.ws.timing_mode and note is not None:
            self.vp.ws.active_note = nid
            self.vp.new_timing_camera(note)
            return
        if insert_snapshot(self.vp, nid) is not None and note is not None:
            self.vp.notify(tr("{0}: view inserted into the note board – double-click the picture to fly back here").format(note.title or PLACEHOLDER))

    def _menu(self, hit, global_pos):
        vp = self.vp
        nid = hit[1]
        note = read.note(vp.scene, nid)
        menu = QMenu(vp)
        if hit[0] == "member":
            menu.addAction(tr("Remove from octopus") + "\t" + keymap.label("notes.delete"),
                           lambda: self.remove_member(nid, *hit[2]))
            menu.exec(global_pos)
            return
        if hit[0] == "anchor":
            j = hit[2]
            menu.addAction(tr("Add selection to octopus"), lambda: self.add_selection(nid, j))
            menu.addAction(tr("Clear octopus"), lambda: self.clear_members(nid, j)).setEnabled(bool(note.anchors[j].members))
            menu.addSeparator()
            menu.addAction(tr("Detach") + "\t" + keymap.label("notes.delete"), lambda: self._remove_anchor(nid, j))
            menu.exec(global_pos)
            return
        vp.ws.active_note = nid
        for size, name in notes.SIZE_NAMES.items():
            a = menu.addAction(name)
            a.setCheckable(True)
            a.setChecked(note.size == size)
            a.triggered.connect(lambda _=False, s=size: self.set_size(nid, s))
        # Note size of the whole scene: factor on all font sizes (large scenes need larger notes)
        scale = read.note_size(vp.scene.core)
        sub = menu.addMenu(tr("Note size of the scene: × {0:g}").format(scale))
        for k in NOTE_SCALES:
            a = sub.addAction(f"× {k:g}")
            a.setCheckable(True)
            a.setChecked(abs(scale - k) < 1e-6)
            a.triggered.connect(lambda _=False, k=k: self.set_scene_scale(k))
        sub.addSeparator()
        sub.addAction(tr("Custom value …"), self.ask_scene_scale)
        menu.addSeparator()
        follow = menu.addAction(tr("Rotate with the camera"))
        follow.setCheckable(True)
        follow.setChecked(note.yaw is None)
        follow.toggled.connect(lambda on: self.set_follow(nid, on))
        menu.addAction(tr("Rotate") + "\t" + keymap.label("notes.rotate"), lambda: self.start_rotate(nid))
        menu.addSeparator()
        menu.addAction(tr("Edit heading\tDouble-click"), lambda: self.edit(nid))
        menu.addAction(tr("Open note board"), lambda: self.open_board(nid))
        menu.addAction(tr("New camera (screenshot onto the board)") if vp.ws.timing_mode else tr("View to note board (picture)"),
                       lambda: self.snapshot(nid))
        menu.addAction(tr("Detach all"), lambda: self.clear_anchors(nid)).setEnabled(bool(note.anchors))
        if len(note.anchors) == 1:  # one anchor: the octopus right here (with several: right click on the anchor point)
            menu.addAction(tr("Add selection to octopus"), lambda: self.add_selection(nid, 0))
        menu.addSeparator()
        menu.addAction(tr("Delete") + "\t" + keymap.label("notes.delete"), lambda: self.delete(nid))
        menu.exec(global_pos)
        vp.update()

    def _remove_anchor(self, nid, index):
        self._written(core_notes.anchor_set(self.vp.scene.core, nid, index, None))

        # --- Typing the heading --------------------------------------------------
    def edit(self, nid, new=False):
        vp = self.vp
        note = read.note(vp.scene, nid)
        if note is None:
            return
        self.finish_edit()
        g = self.geometry(note)
        s, ok = vp.project(np.array([g["world"](0, 0), g["world"](0, g["h"])]))
        px = abs(s[1][1] - s[0][1]) if ok.all() else 24
        px = min(max(px * 0.8, 14), 48)
        ed = QLineEdit(vp)
        ed.setFrame(False)
        ed.setFont(note_font(px))
        ed.setText(note.title)
        ed.setPlaceholderText(tr("Heading"))
        paper, ink = QColor(theme.PAPER), QColor(theme.GRAPHITE)
        ed.setStyleSheet(f"QLineEdit {{ background: rgba({paper.red()}, {paper.green()}, {paper.blue()}, 225); "
                         f"color: rgb({ink.red()}, {ink.green()}, {ink.blue()}); border: none; "
                         f"border-bottom: 1px solid rgb({ink.red()}, {ink.green()}, {ink.blue()}); padding: 0 4px; }}")
        width = max(220, int(QFontMetricsF(ed.font()).horizontalAdvance(note.title or tr("Heading")) + 40))
        x, y = (s[0] if ok.all() else (vp.width() / 2, vp.height() / 2))
        ed.setGeometry(int(x) - 4, int(y), width, int(px * 1.5))
        ed.returnPressed.connect(self.finish_edit)
        ed.installEventFilter(_EscapeFilter(ed, self.cancel_edit, self._focus_lost))
        self.editor = (ed, nid, new, note.title)
        ed.show()
        ed.setFocus()
        ed.selectAll()
        vp.notify(tr("Type a heading – Enter: done · Esc: cancel"))
        vp.update()

    def finish_edit(self, cancel=False):
        if self.editor is None:
            return
        ed, nid, new, old = self.editor
        self.editor = None
        vp = self.vp
        text = ed.text().strip()
        ed.hide()
        ed.deleteLater()
        if read.note(vp.scene, nid) is not None:
            core = vp.scene.core
            if new and cancel and not text:
                core.discard()  # Esc on an empty new note: gone again
                vp.ws.active_note = None
            else:
                if not cancel and text != old:
                    core_notes.set_values(core, nid, title=text)
                core.step()
        vp.setFocus()
        vp._changed()

    def _focus_lost(self, reason):
        """Focus lost (click elsewhere): end typing. If it was a mouse click into the viewport, this click
        only ends it – it creates no new note."""
        if self.editor is None:
            return
        self.dismiss_click = reason == Qt.MouseFocusReason
        self.finish_edit()

    def cancel_edit(self):
        self.finish_edit(cancel=True)


def _same(m, target):
    """Is the arm m (read.Arm) the part the target (notes.arm) names?"""
    return m.obj_id == target["obj"] and m.curve_id == target["curve"]


def _octopus_part(core, id):
    """Can a selected thing be a part of the octopus? Meshes, surfaces (no helper surfaces), stroke objects and nulls
    (one arm for the whole group, meaning everything inside) – no planes."""
    hit = read.find(core, id)
    if hit is None:
        return False
    if hit[1] is not None:
        return not model.helper_surface(hit[1])
    return hit[0].kind in ("mesh", "lines", "null")


class _EscapeFilter(QObject):
    """Esc in the heading: cancel (QLineEdit does not know this by itself)."""

    def __init__(self, parent, callback, focus_lost):
        super().__init__(parent)
        self._callback = callback
        self._focus_lost = focus_lost

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self._callback()
            return True
        if event.type() == QEvent.FocusOut:
            self._focus_lost(event.reason())
        return False
