"""Shots mode: timeline (bottom) - prototype.

Timeline: frames, playback (every frame is shown - the next only once the last image is drawn), one row per
flipbook plane with its drawings (drag = change timing), on top the poses of the selected camera.
Shot notes and cameras live in the Shots panel - a note board like in the Notes tab (note_board.py).
"""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QPlainTextEdit, QPushButton, QScrollArea, QSlider, QSpinBox, QToolButton, QVBoxLayout,
                               QWidget)

from . import timing, ui
from . import keymap
from .i18n import tr
from .core import read, shots

NAME_W = 120  # column with the row names
ROW_H = 22
RULER_H = 20


def _vp(ws):
    return ws.current


class TimelineStrip(QWidget):
    """The timeline itself: ruler, camera row, one row per flipbook plane."""

    def __init__(self, ws, parent=None):
        super().__init__(parent)
        self.ws = ws
        self.setMouseTracking(True)
        self.setMinimumHeight(RULER_H + ROW_H * 3)
        self._drag = None  # ("scrub",) | ("key", id of the plane, old frame, new frame)

    # --- Geometry ---
    @property
    def tm(self):
        return read.shots(self.ws.scene)

    def _rows(self):
        """[(kind, camera or flipbook plane (read.Plane), title)] in order from the top."""
        sc = self.ws.scene
        cam = self.tm.camera_by_id(self._cam_id())
        rows = [("cam", cam, cam.name if cam else tr("Camera"))]
        rows += [("plane", e, e.name) for e in read.flipbook_planes(sc.core)]
        return rows

    def _active(self):
        """id of the active flipbook plane - or None."""
        o = self.ws.scene.core.objects.get(self.ws.scene.active_plane)
        return o.id if o is not None and o.settings.get("flipbook") else None

    def _cam_id(self):
        vp = _vp(self.ws)
        return vp._look if vp is not None and vp._look is not None else self.ws.timing_cam

    def sizeHint(self):
        return QSize(600, RULER_H + ROW_H * max(len(self._rows()), 3) + 4)

    def _x(self, frame):
        tm = self.tm
        span = max(tm.end - tm.start, 1)
        w = max(self.width() - NAME_W - 12, 10)
        return NAME_W + 6 + (frame - tm.start) / span * w

    def _frame_at(self, x):
        tm = self.tm
        span = max(tm.end - tm.start, 1)
        w = max(self.width() - NAME_W - 12, 10)
        return tm.clamp(round(tm.start + (x - NAME_W - 6) / w * span))

    def _row_at(self, y):
        i = int((y - RULER_H) // ROW_H)
        rows = self._rows()
        return rows[i] if 0 <= i < len(rows) and y >= RULER_H else None

    # --- Drawing ---
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        tm, sc = self.tm, self.ws.scene
        p.fillRect(self.rect(), QColor(ui.PANEL))
        font = QFont(self.font())
        font.setPointSize(8)
        p.setFont(font)
        # ruler
        span = max(tm.end - tm.start, 1)
        step = next((s for s in (1, 2, 5, 10, 20, 50, 100, 200, 500) if span / s <= max(self.width() - NAME_W, 50) / 40), 1000)
        p.setPen(QColor(ui.TEXT_DIM))
        first = tm.start - tm.start % step + (step if tm.start % step else 0)
        for f in range(first, tm.end + 1, step):
            x = self._x(f)
            p.drawLine(QPointF(x, RULER_H - 5), QPointF(x, RULER_H))
            p.drawText(QRectF(x - 30, 0, 60, RULER_H - 5), Qt.AlignCenter, str(f))
        keys, painted = read.drawing_images(sc.core), read.painted_images(sc.core)
        active = self._active()
        for i, (kind, obj, title) in enumerate(self._rows()):
            y = RULER_H + i * ROW_H
            if kind == "plane" and obj.id == active:
                p.fillRect(QRectF(0, y, self.width(), ROW_H), QColor(208, 138, 94, 40))
            p.setPen(QColor(ui.LINE))
            p.drawLine(QPointF(0, y + ROW_H), QPointF(self.width(), y + ROW_H))
            p.setPen(QColor(ui.ACCENT) if kind == "plane" and obj.id == active else QColor(ui.TEXT))
            p.drawText(QRectF(6, y, NAME_W - 8, ROW_H), Qt.AlignLeft | Qt.AlignVCenter, title)
            cy = y + ROW_H / 2
            if kind == "cam" and obj is not None:
                col = QColor.fromRgbF(*obj.rgb)
                for k, pose in enumerate(obj.poses):
                    x = self._x(pose.frame)
                    nxt = obj.poses[k + 1].frame if k + 1 < len(obj.poses) else tm.end
                    p.fillRect(QRectF(x, cy - 2, max(self._x(nxt) - x, 1), 4), QColor(col.red(), col.green(), col.blue(), 90))
                    p.setPen(QPen(col.darker(140), 1))
                    p.setBrush(col)
                    p.drawEllipse(QPointF(x, cy), 5, 5)
                    prev = obj.poses[k - 1] if k else None
                    if prev is not None and abs(prev.mm - pose.mm) > 0.05:  # focal length changes: small "mm"
                        p.setPen(QColor(ui.TEXT))
                        p.drawText(QRectF(x + 6, y, 30, ROW_H), Qt.AlignLeft | Qt.AlignVCenter, "mm")
            elif kind == "plane":
                frames = keys.get(obj.id, [])
                filled = painted.get(obj.id, ())
                dragged = self._drag[2:] if self._drag and self._drag[0] == "key" and self._drag[1] == obj.id else None
                for k, f in enumerate(frames):
                    if dragged and dragged[0] == f:
                        f = dragged[1]
                    x = self._x(f)
                    nxt = frames[k + 1] if k + 1 < len(frames) else None
                    if f in filled or (dragged and dragged[0] in filled and dragged[1] == f):
                        end = self._x(nxt) if nxt is not None else self._x(tm.end)
                        p.fillRect(QRectF(x, cy - 1.5, max(end - x, 1), 3), QColor(201, 198, 193, 60))  # holds
                    diamond = QPolygonF([QPointF(x, cy - 6), QPointF(x + 6, cy), QPointF(x, cy + 6), QPointF(x - 6, cy)])
                    p.setPen(QPen(QColor(ui.TEXT), 1.2))
                    p.setBrush(QColor(ui.TEXT) if f in filled else Qt.NoBrush)  # empty drawing: hollow
                    p.drawPolygon(diamond)
        # current frame
        x = self._x(sc.image)
        p.setPen(QPen(QColor(ui.ACCENT), 2))
        p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ui.ACCENT))
        p.drawRoundedRect(QRectF(x - 18, 1, 36, RULER_H - 6), 3, 3)
        p.setPen(QColor(ui.BG))
        p.drawText(QRectF(x - 18, 1, 36, RULER_H - 6), Qt.AlignCenter, str(sc.image))
        p.end()

    # --- Mouse ---
    def _key_under(self, pos):
        """(id of the plane, frame) of the drawing under the cursor - or None."""
        row = self._row_at(pos.y())
        if row is None or row[0] != "plane":
            return None
        for f in read.drawing_images(self.ws.scene.core).get(row[1].id, []):
            if abs(self._x(f) - pos.x()) <= 6:
                return row[1].id, f
        return None

    def mousePressEvent(self, e):
        vp = _vp(self.ws)
        if vp is None:
            return
        pos = e.position()
        row = self._row_at(pos.y())
        if e.button() == Qt.RightButton:
            hit = self._key_under(pos)
            if hit is not None:
                return self._key_menu(hit, e.globalPosition().toPoint())
            return
        if e.button() != Qt.LeftButton:
            return
        if pos.x() < NAME_W:  # name: activate plane (painting happens there) or select note
            if row is not None and row[0] == "plane":
                vp.activate_flipbook(row[1].id)
            self.update()
            return
        hit = self._key_under(pos)
        if hit is not None:
            self._drag = ("key", hit[0], hit[1], hit[1])  # (written on release: one undo step per drag)
            vp.set_frame(hit[1])
            return
        self._drag = ("scrub",)
        vp.set_frame(self._frame_at(pos.x()))

    def mouseMoveEvent(self, e):
        vp = _vp(self.ws)
        if vp is None or self._drag is None:
            return
        f = self._frame_at(e.position().x())
        if self._drag[0] == "scrub":
            vp.set_frame(f)  # Qt merges several images into one - dragging stays smooth
        else:
            self._drag = (*self._drag[:3], f)
            self.update()

    def mouseReleaseEvent(self, e):
        drag, self._drag = self._drag, None
        vp = _vp(self.ws)
        if not drag or vp is None or drag[0] != "key":
            return
        _, plane, old, new = drag
        core = vp.scene.core
        if new != old and plane in core.objects:
            if new in read.drawing_images(core).get(plane, []):
                vp.notify(tr("There already is a drawing at {0} – not moved").format(timing.frame_label(new)))
            else:
                shots.drawing_shifted(core, plane, old, new)
                core.step()
                vp.set_frame(new)
                vp._timing_changed()
                return
        self.update()

    def _key_menu(self, hit, at):
        vp = _vp(self.ws)
        plane, frame = hit
        menu = QMenu(self)
        menu.addAction(tr("Delete drawing {0}").format(timing.frame_label(frame)),
                       lambda: _delete_drawing(vp, plane, frame))
        menu.exec(at)


def _delete_drawing(vp, plane, frame):
    """Delete the drawing of the flipbook plane (id) at frame - one undo step."""
    core = vp.scene.core
    if plane in core.objects:
        shots.drawing_removed(core, plane, frame)
        core.step()
        vp._timing_changed()


class TimelinePanel(QWidget):
    """Timeline with control bar; plays back (ws.playing)."""

    def __init__(self, ws, parent=None):
        super().__init__(parent)
        self.ws = ws
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(3)
        bar = QHBoxLayout()
        self.play_button = QToolButton(text="▶")
        keymap.bind_text(self.play_button, "setToolTip", keymap.fmt(tr('Play / stop ({key:shots.play}) – every frame '
        'is shown')))
        self.play_button.clicked.connect(self.toggle_play)
        bar.addWidget(self.play_button)
        self.frame_spin = self._spin(keymap.fmt(tr('Current frame ({key:shots.prev_frame}/{key:shots.next_frame}, '
        '{key:shots.next_key}/{key:shots.prev_key} jumps to the next '
        'drawing)')))
        self.frame_spin.valueChanged.connect(lambda v: _vp(ws) and _vp(ws).set_frame(v))
        bar.addWidget(QLabel(tr("Frame")))
        bar.addWidget(self.frame_spin)
        self.start_spin = self._spin(tr("First frame"))
        self.end_spin = self._spin(tr("Last frame"))
        self.fps_spin = QSpinBox()
        self.fps_spin.setRange(1, 120)
        self.fps_spin.setToolTip(tr("Frames per second"))
        for label, w in ((tr("from"), self.start_spin), (tr("to"), self.end_spin), ("fps", self.fps_spin)):
            bar.addWidget(QLabel(label))
            bar.addWidget(w)
        self.start_spin.editingFinished.connect(self._range_edited)
        self.end_spin.editingFinished.connect(self._range_edited)
        self.fps_spin.editingFinished.connect(self._range_edited)
        bar.addSpacing(12)
        self.onion_box = QCheckBox(tr("Onion skin"))
        keymap.bind_text(self.onion_box, "setToolTip", keymap.fmt(tr('Show the previous and next drawing faintly '
        '({key:shots.onion})')))
        self.onion_box.toggled.connect(self._onion)
        bar.addWidget(self.onion_box)
        for text, tip, slot in ((tr("Empty drawing"), tr("Empty drawing here: the layer is empty from this frame on"),
                                 self._blank),
                                (tr("Delete drawing"), tr("Delete the drawing shown here – the previous one then "
                                                             "holds longer"), self._delete_key)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            bar.addWidget(b)
        bar.addSpacing(12)
        bar.addWidget(QLabel(tr("Camera size")))
        self.cam_size = QSlider(Qt.Horizontal)
        self.cam_size.setRange(10, 500)
        self.cam_size.setFixedWidth(90)
        self.cam_size.setToolTip(tr("Size of all camera symbols in the viewport (smaller with many cameras)"))
        self.cam_size.valueChanged.connect(self._cam_size)
        self.cam_size.sliderReleased.connect(lambda: ws.scene.core.step())  # one undo step per drag
        bar.addWidget(self.cam_size)
        bar.addStretch(1)
        self.info = QLabel()
        self.info.setStyleSheet(f"color: {ui.TEXT_DIM};")
        bar.addWidget(self.info)
        lay.addLayout(bar)
        self.strip = TimelineStrip(ws, self)
        lay.addWidget(self.strip, 1)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        ws.timing_changed.connect(self.refresh)
        ws.frame_changed.connect(self._frame_changed)
        ws.scene_changed.connect(self.refresh)
        self.refresh()

    @staticmethod
    def _spin(tip):
        s = QSpinBox()
        s.setRange(-100000, 1000000)
        keymap.bind_text(s, "setToolTip", tip)
        s.setKeyboardTracking(False)
        return s

    def refresh(self):
        tm = read.shots(self.ws.scene)
        for spin, value in ((self.frame_spin, self.ws.scene.image), (self.start_spin, tm.start), (self.end_spin, tm.end),
                            (self.fps_spin, tm.fps)):
            if spin.value() != value and not spin.hasFocus():
                spin.blockSignals(True)
                spin.setValue(value)
                spin.blockSignals(False)
        self.frame_spin.setRange(tm.start, tm.end)
        self.onion_box.blockSignals(True)
        self.onion_box.setChecked(tm.onion)
        self.onion_box.blockSignals(False)
        if not self.cam_size.isSliderDown():
            self.cam_size.blockSignals(True)
            self.cam_size.setValue(round(tm.cam_size * 100))
            self.cam_size.blockSignals(False)
        if getattr(self.ws, "play_requested", None) is not None and self.ws.play_requested != self.ws.playing:
            self.set_playing(self.ws.play_requested)
        self._update_info()
        self.strip.updateGeometry()
        self.strip.update()

    def _frame_changed(self, frame):
        if self.frame_spin.value() != frame:
            self.frame_spin.blockSignals(True)
            self.frame_spin.setValue(frame)
            self.frame_spin.blockSignals(False)
        self._update_info()
        self.strip.update()

    def _update_info(self):
        sc = self.ws.scene
        plane = self.strip._active()
        if plane is None:
            self.info.setText(keymap.fmt(tr('No flipbook layer active – {key:view.new_plane} in the viewport creates '
            'one')))
            return
        name, t = read.name(sc.core, plane), sc.image
        shown = timing.held_key(read.drawing_images(sc.core).get(plane, []), t)
        self.info.setText(tr("{0}: paints into drawing {1}").format(name, timing.frame_label(t)) if shown == t
                          else tr("{0}: {1} is shown here – painting or erasing takes it over as a new drawing at {2}").format(
                              name, timing.frame_label(shown) if shown is not None else tr("nothing"),
                              timing.frame_label(t)))

    def _changed(self):
        """Settings of the shots were written: timeline, panels and viewports show them."""
        vp = _vp(self.ws)
        if vp is not None:
            vp._timing_changed()
        else:
            self.ws.timing_changed.emit()

    def _range_edited(self):
        sc = self.ws.scene
        tm = read.shots(sc)
        start, end, fps = self.start_spin.value(), self.end_spin.value(), self.fps_spin.value()
        if end <= start:
            end = start + 1
        if (start, end, fps) != (tm.start, tm.end, tm.fps):
            shots.set_values(sc.core, start=start, end=end, fps=fps)
            sc.core.step()
            if self.ws.playing:
                self.timer.setInterval(round(1000 / fps))
            self._changed()
            self.ws.frame_changed.emit(sc.image)  # (the current frame stays inside the range)

    def _cam_size(self, v):
        core = self.ws.scene.core
        shots.set_values(core, cam_size=v / 100)
        if not self.cam_size.isSliderDown():  # click into the bar / keyboard: its own undo step
            core.step()
        vp = _vp(self.ws)
        if vp is not None:
            vp.update_view(all_views=True)

    def _onion(self, on):
        core = self.ws.scene.core
        shots.set_values(core, onion=bool(on))
        core.step()
        vp = _vp(self.ws)
        if vp is not None:
            vp.update_view(all_views=True)

    def _plane(self):
        """(Viewport, id of the active flipbook plane) - or (None, None) with a notice."""
        vp = _vp(self.ws)
        plane = self.strip._active() if vp is not None else None
        if plane is None:
            if vp is not None:
                vp.notify(keymap.fmt(tr('First pick a flipbook layer (name in the timeline) or create one '
                '({key:view.new_plane})')))
            return None, None
        return vp, plane

    def _blank(self):
        vp, plane = self._plane()
        if plane is None:
            return
        core, t = vp.scene.core, vp.scene.image
        if t in read.drawing_images(core).get(plane, []):
            return vp.notify(tr("There already is a drawing at {0}").format(timing.frame_label(t)))
        shots.empty_drawing(core, plane, t)
        core.step()
        vp._timing_changed()

    def _delete_key(self):
        vp, plane = self._plane()
        if plane is None:
            return
        shown = timing.held_key(read.drawing_images(vp.scene.core).get(plane, []), vp.scene.image)
        if shown is not None:
            _delete_drawing(vp, plane, shown)

    # --- Playback ---
    def toggle_play(self):
        self.set_playing(not self.ws.playing)

    def set_playing(self, on):
        self.ws.playing = self.ws.play_requested = bool(on)
        self.play_button.setText("■" if on else "▶")
        if on:
            self.timer.start(round(1000 / max(read.shots(self.ws.scene).fps, 1)))
        else:
            self.timer.stop()
            vp = _vp(self.ws)
            if vp is not None:
                vp.update_view(all_views=True)  # onion skin again

    def _tick(self):
        if not self.ws.timing_mode:
            return self.set_playing(False)
        vps = [v for v in self.ws.viewports if v.isVisible()]
        if any(not v._frame_painted for v in vps):
            return  # the last image is not drawn yet: no frame is skipped
        tm, t = read.shots(self.ws.scene), self.ws.scene.image
        nxt = t + 1 if t < tm.end else tm.start
        if vps and not vps[0].set_frame(nxt):
            self.set_playing(False)
