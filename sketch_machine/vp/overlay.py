"""Overlay drawing with QPainter: gizmos, light buttons, markers, cursor."""
import os

from PySide6.QtWidgets import QCheckBox, QColorDialog, QFileDialog

from .common import *  # noqa: F401,F403
from .. import atmosphere, ui
from ..i18n import tr
from ..core import hierarchy, read, draw


class OverlayMixin:
    # --- Axis gizmo -----------------------------------------------------
    def _gizmo_center(self):
        return QPointF(self.width() - GIZMO_MARGIN, GIZMO_MARGIN)

    def _gizmo_bubbles(self):
        """List (label, axis, color, screen point, depth, positive), back first."""
        c = self._gizmo_center()
        out = []
        for label, axis, color in AXES:
            for sign in (1, -1):
                a = axis * sign
                p = QPointF(c.x() + GIZMO_RADIUS * (a @ self.cam.right), c.y() - GIZMO_RADIUS * (a @ self.cam.up))
                out.append((label, a, color, p, a @ self.cam.back, sign > 0))
        return sorted(out, key=lambda b: b[4])

    def _gizmo_hit(self, pos):
        for label, axis, _, p, _, positive in reversed(self._gizmo_bubbles()):  # frontmost first
            if (p - pos).manhattanLength() < (13 if positive else 11):
                return axis
        return None

    def _in_gizmo(self, pos):
        return (pos - self._gizmo_center()).manhattanLength() < GIZMO_RADIUS + 22

    def _paint_axis_gizmo(self, p):
        c = self._gizmo_center()
        if self._in_gizmo(self._last_pos or QPointF(-1e4, -1e4)):
            p.setPen(Qt.NoPen)
            p.setBrush(theme.GIZMO_HALO)
            p.drawEllipse(c, GIZMO_RADIUS + 16, GIZMO_RADIUS + 16)
        font = QFont(self.font())
        font.setBold(True)
        font.setPointSize(8)
        p.setFont(font)
        for label, axis, color, pt, _, positive in self._gizmo_bubbles():
            hovered = self._gizmo_hover is not None and np.allclose(self._gizmo_hover, axis)
            fill = color.lighter(140) if hovered else color
            if positive:
                p.setPen(QPen(color, 2))
                p.drawLine(c, pt)
                p.setPen(Qt.NoPen)
                p.setBrush(fill)
                p.drawEllipse(pt, 9, 9)
                p.setPen(theme.PAPER)
                self._text(p, QRectF(pt.x() - 4, pt.y() - 6, 9, 12), Qt.AlignCenter, label)
            else:
                p.setPen(QPen(fill, 1.5))
                p.setBrush(QColor(fill.red(), fill.green(), fill.blue(), 60 if not hovered else 140))
                p.drawEllipse(pt, 7, 7)

    def _draw_plane_spot(self, p):
        """Drawing plane under the pen tip: a small circle of its grid lights up – one sees spatially
        where one is drawing. Clearer outside the plane's rectangle (at infinity)."""
        if (self.select_mode or self.notes_mode or self.erase_mode or self._free_pen() or self._last_pos is None
                or self.multi_mode or self._draw_surface() is not None or not self.planes_visible):
            return
        plane = self._draw_plane()
        if plane.preset or self._mode != "draw":  # own planes only and only while painting (not while hovering)
            return
        pos = self._tip if self._tip is not None else self._last_pos
        hit = self._ray_plane(pos, plane)[0]
        if hit is None:
            return
        depth = float((hit - self.cam.eye) @ -self.cam.back)
        radius = SPOT_PX * float(self._world_per_px(max(depth, NEAR)))
        step = max(plane.size_u, plane.size_v) / 10
        while radius / step > 6:  # grid fine enough for the circle, but not too dense
            step *= 2
        while radius / step < 2.5:
            step /= 2
        outside = not plane.contains(hit)
        color = QColor(theme.SEA)
        alpha = SPOT_ALPHA_OUTSIDE if outside else SPOT_ALPHA
        u, v = plane.axis_u, plane.axis_v
        local = hit - plane.origin
        cu, cv = float(local @ u), float(local @ v)
        n = int(radius / step) + 1
        for axis, other, c0, c1 in ((u, v, cu, cv), (v, u, cv, cu)):
            base = math.floor(c0 / step)
            for k in range(base - n, base + n + 2):
                off = k * step - c0  # distance of the grid line to the tip
                if abs(off) >= radius:
                    continue
                half = math.sqrt(radius * radius - off * off)
                ts = np.linspace(-half, half, 9)
                pts = hit + axis * off + np.outer(ts, other)
                screen, ok = self.project(pts)
                fade = 1 - abs(off) / radius
                for i in range(len(pts) - 1):
                    if not (ok[i] and ok[i + 1]):
                        continue
                    f = fade * (1 - abs(ts[i] + ts[i + 1]) / (2 * radius))
                    color.setAlpha(int(alpha * f))
                    p.setPen(QPen(color, 1.0))
                    p.drawLine(QPointF(*screen[i]), QPointF(*screen[i + 1]))

    def _draw_active_outline(self, p):
        """Outline of the drawing surface(s) finely over everything (also over strokes on it): one always sees
        what the surface one is drawing on looks like."""
        if not self.planes_visible:
            return
        color = QColor(theme.SEA)
        color.setAlpha(150)
        p.setBrush(Qt.NoBrush)
        core = self.scene.core
        editing = self._active_strokes()
        for k in self._drawing_surfaces():
            # Backdrop ("Heads up"): the surface belongs to an object that is not being edited right now - lines float
            # there (painting and coloring follow the surface anyway). Red, bolder outline instead of the fine one.
            # In paint mode the stroke lands on the surface's own object anyway: no warning there.
            if not self.ws.paint_mode and draw.backdrop(core, k, editing):
                p.setPen(QPen(QColor(230, 60, 50, 220), 2.4))
            else:
                p.setPen(QPen(color, 1.2))
            o, fl = read.find(core, k)
            if fl is not None:
                for line in read.outline(fl, o.geo):
                    self.draw_polyline(p, o.transform.world(line))
            elif o.kind == "plane":
                c = read.drawing_plane(o).corners()
                self.draw_polyline(p, np.vstack([c, c[:1]]))

    def _draw_pivot(self, p, target):
        """Own axis as a yellow diamond; always in axis mode, otherwise only if one is set."""
        if not (self.ws.axis_mode or self.has_custom_pivot()):
            return
        screen, ok = self.project(target.pivot()[None])
        if not ok[0]:
            return
        c = QPointF(*screen[0])
        r = 7
        p.setPen(QPen(PIVOT_COLOR, 2))
        p.setBrush(QColor(PIVOT_COLOR.red(), PIVOT_COLOR.green(), PIVOT_COLOR.blue(), 30))
        p.drawPolygon(QPolygonF([c + QPointF(0, -r), c + QPointF(r, 0), c + QPointF(0, r), c + QPointF(-r, 0)]))

    def view_name(self):
        """Name of the view as in Houdini: Persp, Top, Front, Right ... or Ortho."""
        if not self.cam.ortho:
            return "Persp"
        for back, name in VIEW_NAMES:
            if self.cam.back @ np.array(back, float) > 0.9999:
                return name
        return "Ortho"

    def _draw_view_label(self, p):
        """View name at top left; with several viewports a frame around the active one."""
        font = QFont(self.font())
        font.setPointSize(9)
        p.setFont(font)
        p.setPen(theme.LABEL_COLOR)
        p.drawText(QRectF(10, 6, 200, 18), Qt.AlignLeft | Qt.AlignVCenter, self.view_name())
        if len([v for v in self.ws.viewports if v.isVisible()]) > 1 and self.ws.current is self:
            p.setPen(QPen(theme.CURRENT_FRAME, 2))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(1, 1, self.width() - 2, self.height() - 2))
        self._draw_close_button(p)

    # --- Light mode: buttons at the right edge (as in Houdini) and sky disc for the sun ---
    def _light_buttons(self):
        """{name: center} of the buttons below the axis gizmo."""
        x = self.width() - GIZMO_MARGIN
        y0 = GIZMO_MARGIN * 2 + 6
        step = LIGHT_BUTTON * 2 + 6
        return {"light": QPointF(x, y0), "sun": QPointF(x, y0 + step), "fog": QPointF(x, y0 + 2 * step)}

    def _sun_disc(self):
        """(center, radius) of the sky disc at bottom right (only while editing the sun)."""
        return QPointF(self.width() - SUN_DISC - 26, self.height() - SUN_DISC - 46), SUN_DISC  # room for the elevation label

    def _light_hit(self, pos):
        for name, c in self._light_buttons().items():
            if (pos - c).manhattanLength() <= LIGHT_BUTTON * 1.4:
                return name
        if self.ws.sun_edit:
            c, r = self._sun_disc()
            if math.hypot(pos.x() - c.x(), pos.y() - c.y()) <= r + 8:
                return "disc"
        return None

    def set_light(self, on):
        self.ws.light_on = bool(on)
        if not on:
            self.ws.sun_edit = False
        self.notify(tr("Light on: one sun – edit the sun with the button below") if on else tr("Light off"))
        self.toggles_changed.emit()
        self.update()

    def set_fog(self, on):
        """Atmosphere on/off (display only, like the light; the values belong to the scene)."""
        self.ws.fog_on = bool(on)
        self.notify(tr("Atmosphere on: haze by distance – right-click for density and presets") if on
                    else tr("Atmosphere off"))
        self.toggles_changed.emit()
        for vp in self.ws.viewports:
            vp.update()

    def set_atmosphere(self, drag=False, **values):
        """Change values of the scene's atmosphere (object 0) - one undo step; drag: from a slider (open until
        drag_end). Turns the atmosphere on."""
        core = self.scene.core
        s = {k: v for k, v in atmosphere.settings(core).items() if v is not None}
        s.update(values)
        hierarchy.settings_set(core, 0, **{atmosphere.KEY: s})
        if not drag:
            core.step()
        if not self.ws.fog_on:
            self.set_fog(True)
        for vp in self.ws.viewports:
            vp.update()

    def show_atmosphere(self, global_pos):
        """Atmosphere menu (right-click on the haze button, View → Atmosphere …): presets and sliders in words people use -
        visibility (how far one sees), haze height, start distance, strength, sun glow. One undo step per visit."""
        menu = QMenu(self)
        s = atmosphere.settings(self.scene.core)
        rows = []

        def fmt_m(v):
            return f"{v / 1000:.1f} km" if v >= 1000 else f"{v:.0f} m" if v >= 10 else f"{v:.1f} m"

        specs = (  # (key, label, tooltip, to slider, from slider, text)
            ("visibility", tr("Visibility"), tr("How far one sees: there the haze has swallowed 95 %"),
             lambda v: atmosphere.to_slider(v, *atmosphere.VISIBILITY),
             lambda p: atmosphere.from_slider(p, *atmosphere.VISIBILITY), fmt_m),
            ("height", tr("Haze height"), tr("Above this height above the ground the haze thins out quickly"),
             lambda v: atmosphere.to_slider(v, *atmosphere.HEIGHT),
             lambda p: atmosphere.from_slider(p, *atmosphere.HEIGHT), fmt_m),
            ("start", tr("Start"), tr("No haze nearer than this to the camera"),
             lambda v: int(round(1000 * v / atmosphere.START[1])), lambda p: p / 1000 * atmosphere.START[1], fmt_m),
            ("max", tr("Strength"), tr("At most this much haze, even in the far distance"),
             lambda v: int(round(1000 * v)), lambda p: p / 1000, lambda v: f"{v * 100:.0f} %"),
            ("glow", tr("Sun glow"), tr("The haze brightens toward the sun"),
             lambda v: int(round(1000 * v)), lambda p: p / 1000, lambda v: f"{v * 100:.0f} %"),
        )
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(10, 6, 10, 6)
        presets = QHBoxLayout()
        for name, values in atmosphere.PRESETS:
            b = QPushButton(tr(name))
            b.setFlat(True)
            b.clicked.connect(lambda _=False, v=values: (self.set_atmosphere(drag=True, **v), refresh()))
            presets.addWidget(b)
        grid.addLayout(presets, 0, 0, 1, 3)
        for r, (key, label, tip, to_s, from_s, text) in enumerate(specs, start=1):
            slider = QSlider(Qt.Horizontal)
            slider.setRange(0, 1000)
            slider.setFixedWidth(180)
            slider.setToolTip(tip)
            value = QLabel()
            value.setMinimumWidth(56)
            name = QLabel(label)
            name.setToolTip(tip)
            grid.addWidget(name, r, 0)
            grid.addWidget(slider, r, 1)
            grid.addWidget(value, r, 2)
            rows.append((key, slider, value, to_s, text))

            def changed(p, key=key, value=value, from_s=from_s, text=text):
                v = from_s(p)
                value.setText(text(v))
                self.set_atmosphere(drag=True, **{key: float(v)})
            slider.valueChanged.connect(changed)
        # colour of the haze (Felix 12.12.: abstract surroundings): the background's colour by itself ("Auto"), or one
        # chosen like every other colour in Mule - hue, saturation and brightness in the colour dialog
        r = len(specs) + 1
        name = QLabel(tr("Colour"))
        tip = tr("Colour of the haze - Auto: it follows the background (paper, chalkboard or the horizon of the sky)")
        name.setToolTip(tip)
        swatch = QPushButton()
        swatch.setFixedSize(180, 22)
        swatch.setToolTip(tip)
        auto = QPushButton(tr("Auto"))
        auto.setFlat(True)
        auto.setCheckable(True)
        auto.setToolTip(tip)
        grid.addWidget(name, r, 0)
        grid.addWidget(swatch, r, 1)
        grid.addWidget(auto, r, 2)

        def show_color():
            cur = atmosphere.settings(self.scene.core)
            c = atmosphere.color(cur, self.renderer.sky_sun)  # (Auto: as the frame shows it)
            swatch.setStyleSheet("QPushButton { background: rgb(%d, %d, %d); border: 1px solid %s; border-radius: 4px; }"
                                 % (*(int(round(255 * min(max(x, 0.0), 1.0))) for x in c), ui.LINE))
            auto.setChecked(cur.get("color") is None)

        def pick_color():
            cur = atmosphere.color(atmosphere.settings(self.scene.core), self.renderer.sky_sun)
            menu.hide()  # (the colour dialog is a window of its own)
            got = QColorDialog.getColor(QColor(*(int(round(255 * min(max(x, 0.0), 1.0))) for x in cur)), self,
                                        tr("Colour of the haze"))
            if got.isValid():
                self.set_atmosphere(color=[got.redF(), got.greenF(), got.blueF()])

        def auto_color():
            self.set_atmosphere(drag=True, color=None)
            show_color()
        swatch.clicked.connect(pick_color)
        auto.clicked.connect(auto_color)

        def refresh():
            cur = atmosphere.settings(self.scene.core)
            for key, slider, value, to_s, text in rows:
                slider.blockSignals(True)
                slider.setValue(to_s(float(cur[key])))
                slider.blockSignals(False)
                value.setText(text(float(cur[key])))
            show_color()
        refresh()
        self._atmo_color = (swatch, auto)  # (tests)
        holder = QWidgetAction(menu)
        holder.setDefaultWidget(box)
        menu.addAction(holder)
        on = menu.addAction(tr("Atmosphere"))
        on.setCheckable(True)
        on.setChecked(bool(self.ws.fog_on))
        on.triggered.connect(self.set_fog)
        self._atmo_menu = menu  # (tests reach the sliders)
        menu.exec(global_pos)
        self._atmo_menu = None
        self.drag_end()

    def show_light_bands(self, global_pos):
        """Slider of the light steps (right-click on the light icon, View → Light steps …): left 3 steps,
        middle 10, far right smooth. One undo step per visit of the menu (set_light_bands)."""
        menu = QMenu(self)
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(10, 6, 10, 6)
        value = QLabel()
        value.setMinimumWidth(64)
        slider = QSlider(Qt.Horizontal)
        slider.setRange(0, 100)
        slider.setFixedWidth(160)
        slider.setValue(light_mod.slider_from_bands(read.light_steps(self.scene.core)))
        slider.setToolTip(tr("Light in steps (cel shading): left 3, middle 10, far right smooth"))

        def show(bands):
            value.setText(tr("{0} steps").format(bands) if bands else tr("smooth"))

        def changed(v):
            bands = light_mod.bands_from_slider(v)
            self.set_light_bands(bands, drag=True)
            show(bands)

        show(read.light_steps(self.scene.core))
        slider.valueChanged.connect(changed)
        lay.addWidget(QLabel(tr("Light steps")))
        lay.addWidget(slider)
        lay.addWidget(value)
        # light: drawn (as always) or realistic (look.py) - with its exposure ("Look" is bright / dark / sky at the top)
        s = look_mod.settings(self.scene.core)
        look_box = QWidget()
        grid = QGridLayout(look_box)
        grid.setContentsMargins(10, 2, 10, 6)
        grid.addWidget(QLabel(tr("Light")), 0, 0)
        buttons = {}
        for col, (mode, text, tip) in enumerate((
                ("drawn", tr("Drawn"), tr("Drawn light: in steps, readable shapes")),
                ("real", tr("Realistic"), tr("Realistic light for imported meshes: sun, sky and ground bounce, "
                                             "exposure and tone mapping (strokes and surfaces stay drawn)")))):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setChecked(s["mode"] == mode)
            b.setToolTip(tip)
            grid.addWidget(b, 0, 1 + col)
            buttons[mode] = b
        exposure = QSlider(Qt.Horizontal)
        exposure.setRange(-40, 40)
        exposure.setValue(round(float(s["exposure"]) * 10))
        exposure.setToolTip(tr("Exposure of the realistic light (EV): left darker, right brighter"))
        ev = QLabel()
        ev.setMinimumWidth(48)

        def show_ev(v):
            ev.setText(f"{v / 10:+.1f} EV")
        show_ev(exposure.value())

        # HDRI: sun and sky light from an image (hdri.py), optionally also the background
        hdri_button = QPushButton()
        hdri_button.setToolTip(tr("Light from an HDRI image (Radiance .hdr): its brightest spot is the sun, the rest "
                                  "the sky light"))
        clear = QPushButton("×")
        clear.setFixedWidth(26)
        clear.setToolTip(tr("No HDRI: light from the scene's sun"))
        backdrop = QCheckBox(tr("Show as background"))
        backdrop.setChecked(bool(s["backdrop"]))
        rotation = QSlider(Qt.Horizontal)
        rotation.setRange(0, 360)
        rotation.setValue(round(float(s["rotation"])) % 361)
        rotation.setToolTip(tr("Turn the HDRI about the vertical (degrees)"))

        def show_hdri():
            cur = look_mod.settings(self.scene.core)
            path = cur["hdri"]
            hdri_button.setText(os.path.basename(path) if path else tr("HDRI …"))
            on = cur["mode"] == "real"
            for w in (hdri_button, clear, backdrop, rotation):
                w.setEnabled(on and (w is hdri_button or bool(path)))

        def choose():
            path, _ = QFileDialog.getOpenFileName(self, tr("HDRI image"), os.path.dirname(look_mod.settings(
                self.scene.core)["hdri"]) or "", tr("HDRI (*.hdr *.exr)"))
            if path:
                if look_mod.from_hdri({"hdri": path}) is None:
                    self.notify(tr("This HDRI could not be read (Radiance .hdr or OpenEXR .exr with RGB channels)"))
                    return
                self.set_look(drag=True, hdri=path)
                show_hdri()

        hdri_button.clicked.connect(choose)
        clear.clicked.connect(lambda: (self.set_look(drag=True, hdri=""), show_hdri()))
        backdrop.toggled.connect(lambda on: self.set_look(drag=True, backdrop=bool(on)))
        # (while dragging, like the exposure: the menu is one undo step, drag_end below)
        rotation.valueChanged.connect(lambda v: self.set_look(drag=True, rotation=float(v)))
        grid.addWidget(QLabel("HDRI"), 2, 0)
        grid.addWidget(hdri_button, 2, 1, 1, 2)
        grid.addWidget(clear, 2, 3)
        grid.addWidget(backdrop, 3, 1, 1, 3)
        grid.addWidget(QLabel(tr("Rotation")), 4, 0)
        grid.addWidget(rotation, 4, 1, 1, 3)

        def pick(mode):
            for m, b in buttons.items():
                b.setChecked(m == mode)
            exposure.setEnabled(mode == "real")
            self.set_look(drag=True, mode=mode)
            show_hdri()

        for m, b in buttons.items():
            b.clicked.connect(lambda _=False, m=m: pick(m))
        exposure.setEnabled(s["mode"] == "real")
        show_hdri()
        exposure.valueChanged.connect(lambda v: (show_ev(v), self.set_look(drag=True, exposure=v / 10)))
        grid.addWidget(QLabel(tr("Exposure")), 1, 0)
        grid.addWidget(exposure, 1, 1, 1, 2)
        grid.addWidget(ev, 1, 3)
        holder = QWidgetAction(menu)
        holder.setDefaultWidget(box)
        menu.addAction(holder)
        menu.addSeparator()
        look_holder = QWidgetAction(menu)
        look_holder.setDefaultWidget(look_box)
        menu.addAction(look_holder)
        menu.exec(global_pos)
        self.drag_end()

    def set_look(self, drag=False, **values):
        """Change the light look of the scene (object 0: mode drawn | real, exposure in EV) - one undo step; drag: from
        the menu (open until drag_end). Turns the light on."""
        core = self.scene.core
        s = look_mod.settings(core)
        s.update(values)
        hierarchy.settings_set(core, 0, **{look_mod.KEY: s})
        if not drag:
            core.step()
        if not self.ws.light_on:
            self.set_light(True)
        for vp in self.ws.viewports:
            vp.update()

    def set_light_bands(self, bands, drag=False):
        """Light steps of the scene (cel shading; 0: smooth) - a setting of the scene (object 0), one undo step; drag:
        from a slider being dragged (the step stays open until drag_end). Turns the light on."""
        core = self.scene.core
        hierarchy.settings_set(core, 0, light_bands=int(bands))
        if not drag:
            core.step()
        if not self.ws.light_on:
            self.set_light(True)
        for vp in self.ws.viewports:
            vp.update()

    def set_sun_edit(self, on):
        if on and not self.ws.light_on:
            self.ws.light_on = True
        self.ws.sun_edit = bool(on)
        self.toggles_changed.emit()
        self.update()

    def _sun_from_disc(self, pos):
        """Dragging on the sky disc: the sun of the scene (object 0) stands where the cursor is - written into the open
        step of the core; the drag ends with drag_end (one undo step)."""
        c, r = self._sun_disc()
        az, el = light_mod.from_disc((pos.x() - c.x()) / r, (pos.y() - c.y()) / r)
        hierarchy.settings_set(self.scene.core, 0, sun=[float(az), float(el)])
        self.status_changed.emit(tr("Sun: height {0:.0f}°, direction {1:.0f}°  |  center = straight above, edge = "
        "horizon").format(el, az))
        self.update()

    def _paint_light_strip(self, p, part):
        """part: \"buttons\" (light, edit sun) or \"disc\" (sky disc)."""
        on = self.ws.light_on
        for name, c in (self._light_buttons().items() if part == "buttons" else []):
            active = on if name == "light" else self.ws.fog_on if name == "fog" else self.ws.sun_edit
            usable = name != "sun" or on
            ring = QColor(theme.TERRACOTTA) if active else QColor(theme.LABEL_COLOR)
            if not usable:
                ring.setAlpha(70)
            p.setPen(QPen(ring, 1.4))
            fill = QColor(theme.PAPER)
            fill.setAlpha(200)
            p.setBrush(fill)
            p.drawEllipse(c, LIGHT_BUTTON, LIGHT_BUTTON)
            if name == "fog":  # haze: three soft lines, shorter toward the top
                for k, w in ((-4.0, 4.0), (0.0, 6.5), (4.0, 8.0)):
                    path = QPainterPath(c + QPointF(-w, k))
                    path.cubicTo(c + QPointF(-w / 3, k - 2.2), c + QPointF(w / 3, k + 2.2), c + QPointF(w, k))
                    p.setBrush(Qt.NoBrush)
                    p.drawPath(path)
            elif name == "light":  # sun: circle with rays
                p.drawEllipse(c, 3.5, 3.5)
                for k in range(8):
                    a = k * math.pi / 4
                    p.drawLine(c + QPointF(math.cos(a) * 6, math.sin(a) * 6), c + QPointF(math.cos(a) * 8.5, math.sin(a) * 8.5))
            else:  # sky disc with sun point
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, 7, 7)
                dx, dy = light_mod.to_disc(read.sun(self.scene.core))
                p.setBrush(ring)
                p.drawEllipse(c + QPointF(dx * 7, dy * 7), 2.4, 2.4)
        if part != "disc" or not self.ws.sun_edit:
            return
        c, r = self._sun_disc()
        bg = QColor(theme.PAPER)
        bg.setAlpha(225)
        p.setPen(QPen(QColor(theme.LABEL_COLOR), 1.2))
        p.setBrush(bg)
        p.drawEllipse(c, r, r)
        for frac in (1 / 3, 2 / 3):  # elevation circles: 60° and 30°
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(c, r * frac, r * frac)
        p.drawLine(c - QPointF(r, 0), c + QPointF(r, 0))
        p.drawLine(c - QPointF(0, r), c + QPointF(0, r))
        font = QFont(self.font())
        font.setPointSize(7)
        p.setFont(font)
        for text, off in (("+X", QPointF(r + 5, 4)), ("-X", QPointF(-r - 18, 4)), ("+Z", QPointF(-7, r + 13)),
                          ("-Z", QPointF(-6, -r - 5))):
            self._text(p, c + off, None, text)
        sun = read.sun(self.scene.core)
        dx, dy = light_mod.to_disc(sun)
        col = light_mod.color(sun)
        sun_q = QColor.fromRgbF(*col)
        p.setPen(QPen(QColor(theme.TERRACOTTA), 2))
        p.setBrush(sun_q)
        p.drawEllipse(c + QPointF(dx * r, dy * r), 7, 7)
        p.setPen(QColor(theme.LABEL_COLOR))
        self._text(p, QRectF(c.x() - r - 20, c.y() + r + 17, 2 * r + 40, 16), Qt.AlignCenter,
                   tr("Height {0:.0f}°  ·  {1:.0f}°").format(sun[1], sun[0]))

    def _close_rect(self):
        """X at top right to close – only if there is more than one viewport."""
        if self.area is None or self.area.count() <= 1:
            return None
        return QRectF(self.width() - CLOSE_BUTTON - 6, 6, CLOSE_BUTTON, CLOSE_BUTTON)

    def _over_close(self, pos):
        rect = self._close_rect()
        return rect is not None and pos is not None and rect.adjusted(-3, -3, 3, 3).contains(pos)

    def _draw_close_button(self, p):
        rect = self._close_rect()
        if rect is None:
            return
        hover = self._mode is None and self._over_close(self._last_pos)
        p.setPen(Qt.NoPen)
        p.setBrush(theme.CLOSE_BG_HOVER if hover else theme.CLOSE_BG)
        p.drawRoundedRect(rect, 3, 3)
        p.setPen(QPen(theme.CLOSE_FG_HOVER if hover else theme.CLOSE_FG, 1.6))
        m = 4.5
        p.drawLine(QPointF(rect.left() + m, rect.top() + m), QPointF(rect.right() - m, rect.bottom() - m))
        p.drawLine(QPointF(rect.right() - m, rect.top() + m), QPointF(rect.left() + m, rect.bottom() - m))

    def _draw_snap_marks(self, p):
        """Green point where the pen would snap; in selection mode small rings at open ends."""
        if self._snap_dot is not None:
            screen, ok = self.project(self._snap_dot[None])
            if ok[0]:
                p.setPen(QPen(theme.GRAPHITE, 1))
                p.setBrush(CONNECT_COLOR)
                p.drawEllipse(QPointF(*screen[0]), 4.5, 4.5)
        # points drawn into an image (clean on scaled screens, see _raster)
        if self.select_mode and self.ws.component == "point":
            return self._raster_at(p, QRectF(0, 0, self.width(), self.height()), self._draw_points)
        if self.select_mode and self.ws.component == "edge":  # see connections: shared points, open ends
            return self._raster_at(p, QRectF(0, 0, self.width(), self.height()),
                                   lambda q: (self._draw_net_marks(q, plain=False), self._draw_hardness(q)))

    def _draw_eraser(self, p):
        """Eraser circle at the cursor while D is held."""
        if not self.erase_mode or self._last_pos is None:
            return
        r = self.eraser_px / 2
        p.setPen(QPen(ERASER_COLOR, 1.5))
        p.setBrush(QColor(ERASER_COLOR.red(), ERASER_COLOR.green(), ERASER_COLOR.blue(), 40 if self._mode == "erase" else 18))
        p.drawEllipse(self._last_pos, r, r)

    def _draw_smooth_string(self, p):
        """When drawing with smoothing: circle around the cursor (its world radius as text) and a string to the pen tip."""
        if self._mode != "draw" or self._straight or self._tip is None or self.smooth <= 0:
            return
        cursor = self._last_pos
        if cursor is None:
            return
        radius = self._smooth_radius()
        p.setPen(QPen(theme.GRAPHITE_SOFT, 1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(cursor, radius, radius)
        p.drawText(cursor + QPointF(radius * 0.71 + 4, -radius * 0.71 - 4), self.smooth_text())  # radius in world units
        p.setPen(QPen(theme.GRAPHITE_SOFT, 1, Qt.DashLine))
        p.drawLine(self._tip, cursor)

    def _draw_pen_feedback(self, p):
        """Circle at pen size at the cursor, briefly after adjusting (Ctrl + wheel / Ctrl + RMB)."""
        if self.erase_mode or self._mode != "pensize" and time.monotonic() > self._pen_feedback_until:
            return
        pos = self._press_pos if self._mode == "pensize" else self._last_pos
        if pos is None:
            return
        if self.pen_world_mode:
            # depth from _scale_pen: never query the GPU here while drawing (that would free the context)
            px = self.pen_world / self._world_per_px(self._feedback_depth)
        else:
            px = self.pen_px
        p.setPen(QPen(theme.FEEDBACK_PEN, 1))
        p.setBrush(theme.FEEDBACK_FILL)
        p.drawEllipse(pos, max(px / 2, 1.0), max(px / 2, 1.0))

    def _drawing_surfaces(self):
        """ids of the surfaces being drawn on: in multi mode the whole set, otherwise the active one."""
        if self._free_pen() or self.select_mode or self.notes_mode:  # free: view plane; selection/notes: no drawing target
            return []
        return self._multi_surfaces() if self.multi_mode else [self._draw_target()]

    def draw_polyline(self, p, pts):
        screen, ok = self.project(pts)
        run = []
        for i in range(len(pts)):  # contiguous pieces in front of the camera as one polyline
            if ok[i]:
                run.append(QPointF(screen[i, 0], screen[i, 1]))
            elif run:
                if len(run) > 1:
                    p.drawPolyline(QPolygonF(run))
                run = []
        if len(run) > 1:
            p.drawPolyline(QPolygonF(run))

    def _draw_world_axes(self, p):
        """Axis cross at the origin – part of the drawing aids (off: raw result, no cross)."""
        if not self.planes_visible:
            return
        for _, axis, color in AXES:
            p.setPen(QPen(color, 2))
            self.draw_polyline(p, np.array([np.zeros(3), axis * 1.5]))

    # --- at the bottom of the main viewport: which tools and switches are currently active ---
    def _draw_review_strokes(self, p, pins):
        """Strokes drawn while marking: magenta with a light edge, numbered at their end – on the parts in the world (they
        go along when the camera moves), the one being drawn in the view."""
        from .. import review
        for q in pins:
            if q.get("stroke") is not None:
                xy, ok = self.project(np.asarray(q["stroke"], float))
                pts = [QPointF(float(s[0]), float(s[1])) for s, good in zip(xy, ok) if good and np.all(np.isfinite(s))]
            elif q.get("vp") is self and q.get("n") is None and q.get("screen"):
                pts = list(q["screen"])
            else:
                continue
            if len(pts) < 2:
                continue
            line = QPolygonF(pts)
            box = line.boundingRect().adjusted(-8, -24, 30, 8).intersected(QRectF(self.rect()))
            if box.isEmpty():
                continue

            mark = q.get("color") or review.MARK_COLOR
            width = float(q.get("width") or review.MARK_WIDTH)
            box = box.adjusted(-width, -width, width, width).intersected(QRectF(self.rect()))

            def paint(g, line=line, n=q.get("n"), end=pts[-1], mark=mark, width=width):
                g.setRenderHint(QPainter.Antialiasing)
                g.setBrush(Qt.NoBrush)
                for color, w in ((QColor(255, 255, 255, 200), width + max(3.0, width * 0.7)), (QColor(*mark), width)):
                    g.setPen(QPen(color, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    g.drawPolyline(line)
                if n:
                    f = g.font()
                    f.setBold(True)
                    g.setFont(f)
                    g.setPen(QPen(QColor(255, 255, 255, 230), 3.5))
                    self._text(g, QPointF(end.x() + 6, end.y() - 6), 0, str(n))
                    g.setPen(QColor(*mark))
                    self._text(g, QPointF(end.x() + 6, end.y() - 6), 0, str(n))
            self._raster_at(p, box, paint)

    def _draw_review_pins(self, p):
        """Review running (review.py): each "Here!" mark as a magenta ring with a number at the hit spot – stays until
        the end of the review, the new one briefly flashes large; without a hit, briefly a gray ring with "?" at the cursor."""
        aim = getattr(self.ws, "review_aim", None)
        if aim is not None and aim.get("vp") is self:  # marking: preview ring at the cursor
            pos = aim["screen"]
            color = QColor(*aim.get("color", (225, 0, 160))) if aim["hit"] else QColor(150, 150, 150)
            box = QRectF(pos.x() - 24, pos.y() - 24, 48, 48)

            def ring(g, pos=pos, color=color):
                g.setBrush(Qt.NoBrush)
                g.setPen(QPen(QColor(255, 255, 255, 220), 4))
                g.drawEllipse(pos, 13, 13)
                pen = QPen(color, 2.2, Qt.DashLine)
                g.setPen(pen)
                g.drawEllipse(pos, 13, 13)
                g.setPen(QPen(color, 1.6))
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    g.drawLine(QPointF(pos.x() + dx * 17, pos.y() + dy * 17), QPointF(pos.x() + dx * 22, pos.y() + dy * 22))
                width = float(aim.get("width") or 3.0)  # the tip of the marker pen: its color and width
                g.setPen(QPen(QColor(255, 255, 255, 220), 1.5))
                g.setBrush(QColor(*aim.get("color", (225, 0, 160))))
                g.drawEllipse(pos, width / 2 + 0.5, width / 2 + 0.5)
            self._raster_at(p, box, ring)
        pins = getattr(self.ws, "review_pins", None)
        if not pins:
            return
        import time
        from .. import review
        self._draw_review_strokes(p, pins)
        pins = [q for q in pins if q.get("stroke") is None and q.get("n") is not None]
        now = time.monotonic()
        hits = [q for q in pins if q.get("point") is not None]
        where = {}
        if hits:
            xy, ok = self.project(np.array([q["point"] for q in hits], float))
            for q, s, good in zip(hits, xy, ok):
                if good and np.all(np.isfinite(s)):
                    where[id(q)] = QPointF(float(s[0]), float(s[1]))
        for q in pins:
            if q.get("point") is None and q.get("vp") is self and q.get("screen") is not None \
                    and now - q["at"] < review.FLASH_S + 0.6:
                where[id(q)] = q["screen"]
        for q in pins:
            pos = where.get(id(q))
            if pos is None:
                continue
            age = now - q["at"]
            grow = max(0.0, 1.0 - age / review.FLASH_S) if age < review.FLASH_S else 0.0
            r = 9.0 + 22.0 * grow
            miss = q.get("point") is None
            color = QColor(150, 150, 150) if miss else QColor(225, 0, 160)
            label = f"{q['n']}?" if miss else str(q["n"])
            box = QRectF(pos.x() - r - 4, pos.y() - r - 18, 2 * r + 40, 2 * r + 24)

            def paint(g, pos=pos, r=r, color=color, label=label, grow=grow):
                g.setBrush(Qt.NoBrush)
                g.setPen(QPen(QColor(255, 255, 255, 230), 4.5))
                g.drawEllipse(pos, r, r)
                g.setPen(QPen(color, 2.4 if not grow else 3.2))
                g.drawEllipse(pos, r, r)
                g.drawEllipse(pos, 1.6, 1.6)
                f = g.font()
                f.setBold(True)
                g.setFont(f)
                g.setPen(QPen(QColor(255, 255, 255, 230), 3.5))
                self._text(g, QPointF(pos.x() + r + 3, pos.y() - r + 2), 0, label)
                g.setPen(color)
                self._text(g, QPointF(pos.x() + r + 3, pos.y() - r + 2), 0, label)
            self._raster_at(p, box, paint)

    def _raster(self, p, x, y, w, h, draw):
        """Draw into an image (raster painter, screen scaling) and put it into the overlay – the OpenGL painter
        draws fine lines, text and semi-transparency unclean on scaled screens."""
        dpr = max(self.devicePixelRatioF(), 1.0)
        img = QImage(max(1, int(w * dpr)), max(1, int(h * dpr)), QImage.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.transparent)
        q = QPainter(img)
        q.setRenderHint(QPainter.Antialiasing)
        draw(q)
        q.end()
        p.drawImage(QPointF(round(x), round(y)), img)

    def _active_tool_icons(self):
        ws = self.ws
        if self.notes_mode:
            return ["note"]
        if self.select_mode:
            out = []  # the tool first (highlighted), then the selection mode
            if self.gizmo.tool:
                out.append(self.gizmo.tool)
            out.append({"point": "point", "edge": "edge", "face": "face"}[ws.component])
            if ws.axis_mode:
                out.append("axis")
            return out
        out = [{"pen": "pen", "brush": "brush", "eraser": "eraser"}.get(ws.draw_tool, "pen")]
        out += [name for name, on in (("paintmode", ws.paint_mode), ("free", self.free_draw),
                                      ("multi", self.multi_mode), ("magnet", ws.magnet)) if on]
        return out

    def _draw_tool_bar(self, p):
        """Small icons at the bottom center (main viewport only): the tool and the switches currently active."""
        if not self.ws.viewports or self.ws.viewports[0] is not self:
            return
        names = self._active_tool_icons()
        size, gap, pad = 20, 6, 6
        w = len(names) * size + (len(names) - 1) * gap + 2 * pad
        h = size + 2 * pad
        x, y = (self.width() - w) / 2, self.height() - h - 10

        def draw(q):
            bg = QColor(theme.PAPER)
            bg.setAlphaF(0.85)
            q.setPen(QPen(QColor(theme.GRAPHITE.red(), theme.GRAPHITE.green(), theme.GRAPHITE.blue(), 90), 1))
            q.setBrush(bg)
            q.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), h / 2, h / 2)
            for i, name in enumerate(names):
                color = theme.TERRACOTTA if i == 0 else theme.GRAPHITE  # the tool itself highlighted
                ui.paint_icon(q, name, color, QRectF(pad + i * (size + gap), pad, size, size))
        self._raster(p, x, y, w, h, draw)

    # axis gizmo, light buttons and sky disc: drawn into an image (see _raster)
    def _draw_axis_gizmo(self, p):
        c, m = self._gizmo_center(), GIZMO_RADIUS + 20
        self._raster_at(p, QRectF(c.x() - m, c.y() - m, 2 * m, 2 * m), self._paint_axis_gizmo)

    def _draw_light_strip(self, p):
        b = self._light_buttons()
        x0, y0 = b["light"].x() - LIGHT_BUTTON - 4, b["light"].y() - LIGHT_BUTTON - 4
        self._raster_at(p, QRectF(x0, y0, 2 * LIGHT_BUTTON + 8, b["fog"].y() - y0 + LIGHT_BUTTON + 4),
                        self._paint_light_buttons)
        if self.ws.sun_edit:
            c, r = self._sun_disc()
            self._raster_at(p, QRectF(c.x() - r - 30, c.y() - r - 22, 2 * r + 60, 2 * r + 60), self._paint_sun_disc)

    def _paint_light_buttons(self, p):
        self._paint_light_strip(p, "buttons")

    def _paint_sun_disc(self, p):
        self._paint_light_strip(p, "disc")

    def _raster_at(self, p, rect, paint):
        """Draw paint(q) with viewport coordinates into an image of size rect and blend it in there."""
        def draw(q):
            q.translate(-rect.x(), -rect.y())
            q.setFont(self.font())
            paint(q)
        self._raster(p, rect.x(), rect.y(), rect.width(), rect.height(), draw)

    @staticmethod
    def _text(p, where, flags, text):
        """Text as a path (grayscale smoothing; ClearType gives color fringes on transparent images). where: point
        (baseline left) or rectangle with alignment flags."""
        font = p.font()
        metrics = QFontMetricsF(font)
        if isinstance(where, QRectF):
            w = metrics.horizontalAdvance(text)
            x = where.x() + (where.width() - w) / 2 if flags & Qt.AlignHCenter else where.x()
            y = where.y() + (where.height() + metrics.ascent() - metrics.descent()) / 2
        else:
            x, y = where.x(), where.y()
        path = QPainterPath()
        path.addText(QPointF(x, y), font, text)
        pen = p.pen()
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(pen.color())
        p.drawPath(path)
        p.restore()

