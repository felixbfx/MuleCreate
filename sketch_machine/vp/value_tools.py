"""Edit tools hardness (K) and smoothing (J) on the core (core/shapes.py): a slider at the cursor. Mouse left/right
(with or without button pressed) sets the value, mouse wheel in small steps, 0–9 = 0 … 0.9, Ctrl snaps to tenths.
Releasing the mouse button or a click or Enter confirms, right click/Esc cancels. Every value is written from the start
(the open step is taken back first, Scene.discard); confirming closes ONE undo step, cancelling leaves nothing."""
from .common import *  # noqa: F401,F403
from .. import keymap
from ..i18n import tr
from ..core import shapes

VALUE_PX = 200.0  # this many pixels of mouse travel = the whole range 0 … 1 (hardness, smoothing)
VALUE_WHEEL = 0.05  # per mouse wheel notch


def _length_text(r):
    """A length in world units, readable: mm, cm or m with three digits (0 = off)."""
    if r <= 0:
        return "0"
    if r < 0.01:
        return f"{r * 1000:.3g} mm"
    if r < 1:
        return f"{r * 100:.3g} cm"
    return f"{r:.3g} m"


class ValueToolsMixin:
    VALUE_TOOLS = {"hardness": (tr("Hardness"), ("point", "edge")), "smooth": (tr("Smooth"), ("edge",))}

    def _start_value_tool(self, kind, label, start, apply, done, shown=None):
        """shown: value 0 … 1 -> text for the status line (smoothing: the radius in world units); None: the number."""
        pos = self._last_pos if self._last_pos is not None else QPointF(self.width() / 2, self.height() / 2)
        self._val = {"kind": kind, "label": label, "start": float(start), "x": pos.x(), "value": float(start),
                     "apply": apply, "done": done, "pressed": False, "shown": shown}
        self._mode = "value"
        self._value_set(start)

    def _value_set(self, value):
        v = self._val
        value = min(max(float(value), 0.0), 1.0)
        if self._ctrl:
            value = round(value * 10) / 10
        v["value"] = value
        self.scene.core.discard()  # from the start of the tool
        v["apply"](value)
        if v["shown"] is not None:
            self.status_changed.emit(tr("{0} {1} – mouse left/right, wheel, 0–9 · click/Enter confirms, "
            "right-click/Esc cancels").format(v['label'], v["shown"](value)))
        else:
            self.status_changed.emit(tr("{0} {1:.2f} – mouse left/right, wheel, 0–9 · click/Enter confirms, "
            "right-click/Esc cancels").format(v['label'], value))
        self._changed()

    def _value_move(self, pos):
        v = self._val
        self._value_set(v["start"] + (pos.x() - v["x"]) / VALUE_PX)

    def _value_nudge(self, delta):
        """Mouse wheel/digit: shift the value without the next mouse move making it jump back."""
        v = self._val
        target = min(max(v["value"] + delta, 0.0), 1.0)
        v["start"] += target - v["value"]
        self._value_set(target)

    def finish_value(self, ok):
        v, self._val = self._val, None
        self._mode = None
        if v is None:
            return
        core = self.scene.core
        if ok:
            core.step()
            v["done"](v["value"])
        else:
            core.discard()
            self.notify(tr("{0}: canceled").format(v['label']))
        self._changed()

    # --- K / J as tools (on/off): click selects as usual, dragging sets the value of the selection ---
    def set_value_tool(self, kind):
        """K (hardness) or J (smoothing) on/off. The same key again, Esc or Tab turns it off."""
        if kind is not None and self.ws.value_tool == kind:
            kind = None
        if kind is not None:
            if not self.select_mode:
                self.set_select_mode(True)
            if self.ws.component not in self.VALUE_TOOLS[kind][1]:
                self.set_component("edge")
        self.ws.value_tool = kind
        self.ws.target_cache = (None, None)
        self.toggles_changed.emit()
        if kind is None:
            self.notify(tr("Tool off"))
        else:
            what = tr("points or edges") if kind == "hardness" else tr("edges")
            self.notify(tr("{0}: click {1}, then drag (left/right) or wheel – {2}/Esc: off").format(self.VALUE_TOOLS[kind][0], what, keymap.label('value.hardness' if kind == 'hardness' else 'value.smooth')))
        self._changed()

    def _leave_value_tool(self):
        """Hardness/smoothing off, without hint (another tool was chosen)."""
        if self.ws.value_tool:
            self.ws.value_tool = None
            self.ws.target_cache = (None, None)
            self.toggles_changed.emit()

    def _value_tool_start(self, pos):
        """Dragging with the tool begins: the value of the selection follows the mouse (from the place where it started)."""
        self._mode = None
        self._last_pos = QPointF(pos)
        (self.start_hardness if self.ws.value_tool == "hardness" else self.start_smooth)()
        if self._val is not None:
            self._val["pressed"] = True

    def _value_tool_wheel(self, steps):
        """Mouse wheel with the tool: value of the selection in small steps (notch by notch one undo step)."""
        (self.start_hardness if self.ws.value_tool == "hardness" else self.start_smooth)()
        if self._val is not None:
            self._value_nudge(steps * VALUE_WHEEL)
            self.finish_value(True)

    def _value_key(self, e):
        """Keys during the value tool; True if consumed."""
        k = e.key()
        if k == Qt.Key_Escape:
            self.finish_value(False)
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self.finish_value(True)
        elif Qt.Key_0 <= k <= Qt.Key_9:
            self._value_nudge((k - Qt.Key_0) / 10 - self._val["value"])
        else:
            return False
        return True

    def _draw_value_hud(self, p):
        """Small slider next to the cursor: name, number, bar."""
        v = self._val
        if self._last_pos is None or (v is None and not (self.ws.value_tool and self.select_mode)):
            return
        if v is None:  # tool on, not dragging right now: only name and hint
            v = {"label": self.VALUE_TOOLS[self.ws.value_tool][0], "value": None}
        w, h = 140, 38
        x = min(self._last_pos.x() + 18, self.width() - w - 6)
        y = min(self._last_pos.y() + 14, self.height() - h - 6)
        # first into an image (raster painter, matching the screen scaling), then lay it into the image: the OpenGL painter
        # draws text and semi-transparency unclean on scaled screens (looked like a graphics glitch)
        dpr = max(self.devicePixelRatioF(), 1.0)
        img = QImage(int(w * dpr), int(h * dpr), QImage.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.transparent)
        q = QPainter(img)
        q.setRenderHint(QPainter.Antialiasing)
        q.setRenderHint(QPainter.TextAntialiasing)
        q.setPen(QPen(theme.GRAPHITE, 1))
        q.setBrush(theme.PAPER)
        q.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 5, 5)
        font = QFont(q.font())
        font.setPointSizeF(9)
        # text as a path: grayscale smoothing instead of ClearType (that gives color fringes on a transparent image)
        metrics = QFontMetricsF(font)
        value = f"{v['value']:.2f}" if v["value"] is not None else ""
        base = 4 + (16 + metrics.ascent() - metrics.descent()) / 2
        path = QPainterPath()
        path.addText(QPointF(9, base), font, v["label"])
        path.addText(QPointF(w - 9 - metrics.horizontalAdvance(value), base), font, value)
        q.setPen(Qt.NoPen)
        q.setBrush(theme.GRAPHITE)
        q.drawPath(path)
        if v["value"] is None:
            hint = QPainterPath()
            small = QFont(font)
            small.setPointSizeF(8)
            hint.addText(QPointF(9, 33), small, tr("← drag →"))
            q.setBrush(theme.GRAPHITE)
            q.drawPath(hint)
            q.end()
            p.drawImage(QPointF(round(x), round(y)), img)
            return
        bar = QRectF(9, 24, w - 18, 7)
        q.setPen(Qt.NoPen)
        q.setBrush(theme.TERRACOTTA)
        q.drawRect(QRectF(bar.x(), bar.y(), bar.width() * v["value"], bar.height()))
        q.setPen(QPen(theme.GRAPHITE, 1))
        q.setBrush(Qt.NoBrush)
        q.drawRect(bar)
        q.end()
        p.drawImage(QPointF(round(x), round(y)), img)

    # --- what the tools shape: the selected parts per line object ---
    def _value_parts(self):
        """{object id: (points [(line id, place)], lines [line id], sub-edges [(line id, a, b)])} of the selection."""
        out = {}
        for r, _hit in self._valid_points():
            out.setdefault(r[1], ([], [], []))[0].append((r[2], r[3]))
        for r in self.edge_selection:
            if self._line_of(r) is not None:
                out.setdefault(r[1], ([], [], []))[1].append(r[2])
        for r, _hit in self._valid_segs():
            out.setdefault(r[1], ([], [], []))[2].append((r[2], r[3], r[4]))
        return out

    def _write_geo(self, fn):
        """fn(geo) -> new block, per line object of _value_parts, written into the open step."""
        core = self.scene.core
        for oid, new in fn.items():
            core.write(oid, geo=new(core.objects[oid].geo))

    # --- Hardness (K): the angularity of the lines at the point (core/shapes) ---
    def _hardness_plan(self):
        """{object id: pairs} (shapes.hardness_pairs) – or None with a hint."""
        if not self.select_mode or self.ws.component not in ("point", "edge"):
            self.notify(keymap.fmt(tr('Hardness: in Edit mode select points ({key:comp.point}) or edges '
            '({key:comp.edge}), then {key:value.hardness}')))
            return None
        core, plan, targets = self.scene.core, {}, False
        for oid, (points, lines, pieces) in self._value_parts().items():
            geo = core.objects[oid].geo
            z = shapes.hardness_targets(geo, points, lines, pieces)
            targets = targets or bool(z)
            pairs = shapes.hardness_pairs(geo, z)
            if pairs:
                plan[oid] = pairs
        if not targets:
            self.notify(keymap.fmt(tr('Hardness: first select points ({key:comp.point}) or edges ({key:comp.edge}), '
            'then {key:value.hardness}')))
            return None
        if not plan:
            self.notify(keymap.fmt(tr('Hardness: no line runs through here (line end, corner of several lines) – '
            '{key:value.hardness} shapes continuous lines')))
            return None
        return plan

    def _hardness_apply(self, plan, value):
        self._write_geo({oid: (lambda geo, p=pairs: shapes.hardened(geo, p, value)) for oid, pairs in plan.items()})

    def start_hardness(self):
        """K: set hardness (angularity) of the selected points/edges (value tool) – shapes the lines at the point."""
        if self._mode is not None:
            return self.notify(keymap.fmt(tr('Hardness: in Edit mode select points ({key:comp.point}) or edges '
            '({key:comp.edge}), then {key:value.hardness}')))
        plan = self._hardness_plan()
        if plan is None:
            return
        core = self.scene.core
        n = sum(len(p) for p in plan.values())
        start = float(np.mean([shapes.hardness_now(core.objects[oid].geo, p) for oid, p in plan.items()]))
        self._start_value_tool("hardness", tr("Hardness"), start, lambda value: self._hardness_apply(plan, value),
                               lambda value: self.notify(tr("Hardness {0:.2f} at {1} spot(s)").format(value, n)))

    def set_hardness(self, value):
        """Shift+K: fully hard, Alt+K: fully soft – one undo step."""
        plan = self._hardness_plan()
        if plan is None:
            return
        self._hardness_apply(plan, value)
        self.scene.core.step()
        self.notify(tr("{0} spot(s) {1}").format(sum(len(p) for p in plan.values()), 'hart' if value >= 0.5 else 'weich'))
        self._changed()

    # --- Smoothing (J): selected edges, radius in world units; from the edge's length on it is a straight line ---
    def start_smooth(self):
        """J: smooth selected edges (value tool): the slider sets a radius in WORLD units on a fixed logarithmic
        scale (shapes.smooth_radius, 1 mm … 10 m) – the same value smooths the same on every object, whatever its
        size, edge length or transform. First small wobbles disappear; from a radius of the edge's length on it is
        the straight line between its two points. The points (and what hangs on them) stay put."""
        if not self.select_mode or self.ws.component != "edge" or self._mode is not None:
            return self.notify(keymap.fmt(tr('Smooth: in Edit mode select edges ({key:comp.edge}), then '
            '{key:value.smooth}')))
        core = self.scene.core
        plan = {oid: shapes.smooth_pieces(core.objects[oid].geo, lines, pieces)
                for oid, (_p, lines, pieces) in self._value_parts().items()}
        plan = {oid: s for oid, s in plan.items() if s}
        if not plan:
            return self.notify(keymap.fmt(tr('Smooth: first select edges ({key:comp.edge}), then {key:value.smooth}')))
        n = sum(len(s) for s in plan.values())
        def apply(value):
            radius = shapes.smooth_radius(value)
            self._write_geo({oid: (lambda geo, s=s, t=core.objects[oid].transform: shapes.smoothed(geo, s, radius, t))
                             for oid, s in plan.items()})
        self._start_value_tool("smooth", tr("Smooth"), 0.0, apply,
                               lambda value: self.notify(tr("{0} edge(s) smoothed (radius {1})").format(
                                   n, _length_text(shapes.smooth_radius(value)))),
                               shown=lambda value: _length_text(shapes.smooth_radius(value)))

    # --- Sliding (S held, point mode): points move along their line, the line keeps its shape (core/shapes) ---
    def _begin_slide(self, pos):
        """S held + drag: the selected points slide along a line on which they lie in the middle (one point per line;
        line ends stay). The drag is written from its start and is one undo step."""
        items, seen, skipped = [], set(), 0
        for r, (o, ln) in self._valid_points():
            row = int(ln.idx[r[3]])
            if (o.id, row) in seen:
                continue
            seen.add((o.id, row))
            along = next(((lid, m) for lid, m in o.geo.lines.user()[row]
                          if shapes.slide_span(o.geo, lid, m) is not None
                          and not any(it["oid"] == o.id and it["lid"] == lid for it in items)), None)
            if along is None:
                skipped += 1
                continue
            items.append({"oid": o.id, "lid": along[0], "k": along[1], "span": shapes.slide_span(o.geo, *along)})
        if not items:
            self._mode = "consumed"
            return self.notify(tr("Slide: only points in the middle of a line slide (not line ends)"))
        self._slide = {"start": QPointF(pos), "items": items, "sel": list(self.point_selection)}
        self._mode = "slide"
        if skipped:
            self.notify(tr("Slide: {0} line end(s) stay in place").format(skipped))

    def _slide_update(self, pos):
        s, core = self._slide, self.scene.core
        core.discard()  # from the start of the drag
        d = np.array([pos.x() - s["start"].x(), pos.y() - s["start"].y()])
        moved = {}
        for it in s["items"]:
            o = core.objects[it["oid"]]
            ln = o.geo.line(it["lid"])
            (a, b), k = it["span"], it["k"]
            screen, ok = self.project(o.world()[ln.idx[a:b + 1]])
            if not ok.all():
                continue
            target = screen[k - a] + d
            p0, v = screen[:-1], screen[1:] - screen[:-1]
            t = np.clip(np.einsum("ij,ij->i", target - p0, v) / np.maximum(np.einsum("ij,ij->i", v, v), 1e-12), 0, 1)
            i = int(np.argmin(np.linalg.norm(p0 + v * t[:, None] - target, axis=1)))
            geo, at = shapes.slid(o.geo, it["lid"], k, a + i, float(t[i]), self.ws.knot_mode)
            core.write(it["oid"], geo=geo)
            moved[(it["oid"], it["lid"], k)] = at
        # selected points name their new place (otherwise they would drop out of the selection)
        self.point_selection = [(r[0], r[1], r[2], moved.get((r[1], r[2], r[3]), r[3])) for r in s["sel"]]
        self._changed()

    def finish_slide(self, ok):
        s, self._slide = self._slide, None
        self._mode = None
        if s is None:
            return
        core = self.scene.core
        if ok:
            core.step()
        else:
            core.discard()
            self.point_selection = s["sel"]
        self._changed()
