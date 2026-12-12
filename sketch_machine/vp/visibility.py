"""Visibility: drawing aids, X-ray, plane switches, hide/isolate, paint mode."""
from .common import *  # noqa: F401,F403
from .. import keymap
from ..i18n import tr
from ..core import read


class VisibilityMixin:
    def set_planes_visible(self, visible):  # drawing aids: own planes and drawing surfaces
        self.planes_visible = visible
        self.toggles_changed.emit()
        self._changed()

    def set_purpose_view(self, mode, oid=None):
        """Imports with proxies: show the render or the proxy form - of the whole scene (oid None) or of one import
        (oid: a null of the import; a mesh hands it on to the null above it, so its render/proxy twin beside it follows
        the same choice; mode None: as the scene). Display only, saved with the scene, one undo step."""
        from ..core import hierarchy
        core = self.scene.core
        target = 0 if oid is None else read.purpose_holder(core, oid)
        if target is None or target == 0 and 0 not in core.objects:
            return
        # the scene's choice also reaches the live parts: the null "Live" gives up its own (it starts with "proxy");
        # a choice made per part stays
        lift = [o.id for o in core.objects.values() if oid is None and o.kind == "null" and o.settings.get("live_root")
                and o.settings.get(read.PURPOSE_KEY) is not None]
        old = core.objects[target].settings.get(read.PURPOSE_KEY) if target in core.objects else None
        if old == mode and not lift:
            return
        for n in lift:
            hierarchy.settings_set(core, n, **{read.PURPOSE_KEY: None})
        if old != mode:
            hierarchy.settings_set(core, target, **{read.PURPOSE_KEY: mode})
        core.step()
        for vp in self.ws.viewports:
            vp._changed()
        self.toggles_changed.emit()

    def set_xray(self, on):
        self.xray = on
        self.toggles_changed.emit()
        self._changed()

    def _shown_lines(self, include_paint=False):
        """[(line object, line or painting stroke)] of the core that are shown - like _curve_shown per part, but hidden
        items are determined only once per pass (per line it would be quadratic: in edit mode tens of thousands of
        queries on every mouse move). Lines that can be clicked, selected and snapped to; painting strokes only with
        include_paint (they are not selectable, but go along with their surface)."""
        hidden = self._hidden_ids()
        lv = self.ws.layers_visible
        out = []
        for o in self.scene.core.objects.values():
            if o.kind != "lines" or o.id in hidden:
                continue
            for ln in o.geo.lines:
                d = ln.data
                if lv["brush" if d.get("style") == "brush" else "lines"] and not d.get("hidden"):
                    out.append((o, ln))
            if include_paint and o.paint and lv["paint"] and not o.settings.get("paint_hidden"):
                out += [(o, s) for s in o.paint if self._curve_shown(o, s, hidden)]
        return out

    def _snap_key(self):
        """What the magnet snaps to, as a key for caches: (backdrop too?, edited objects)."""
        return (bool(self.ws.snap_backdrop), self._active_strokes())

    def _snap_curves(self):
        """Lines [(line object, line)] at which the magnet snaps: those of the edited objects - with
                ws.snap_backdrop also those of the backdrop (there only the position is taken over, a connection never arises). No
                object edited: all."""
        editing = self._active_strokes()
        lines = self._shown_lines()
        if self.ws.snap_backdrop or not editing:
            return lines
        return [(o, ln) for o, ln in lines if o.id in editing]

    def _layer_visible(self, part):
        """Is the line or painting stroke (of the core) currently shown? (pencil, color lines and painting can each be
        hidden, top right; individually hidden lines not; of a flipbook only the drawing of the current frame)"""
        if read.is_paint(part):
            layer = "paint"
            if read.image(part) is not None and self._flip_state()[3].get(read.plane(part)) != read.image(part):
                return False
        else:
            layer = "brush" if read.style(part) == "brush" else "lines"
        return self.ws.layers_visible[layer] and not read.part_hidden(part)

    def _hidden_ids(self):
        """ids of everything hidden (eye in the outliner, H; also via a null above; surfaces also with their
        line object) - painting on it is off too."""
        return read.hidden_ids(self.scene.core)

    def _curve_shown(self, o, part, hidden_ids=None):
        """Line or painting stroke part of the line object o visible: its kind on at top right, not hidden individually
        or with its object; painting also not hidden as a layer or with its surface - and it has a shape (a stroke on a
        surface without a shape has none)."""
        hidden = self._hidden_ids() if hidden_ids is None else hidden_ids
        if o.id in hidden or not self._layer_visible(part):
            return False
        if not read.is_paint(part):
            return True
        if o.settings.get("paint_hidden"):
            return False  # paint layer of the object hidden
        on = read.plane(part)
        if on is not None and on in hidden:
            return False
        pts = read.local(o, part)
        return pts is not None and len(pts) >= 2

    def set_layer_visible(self, name, on):
        """Show/hide lines, color lines or painting - display only; the eraser leaves hidden items
        alone."""
        self.ws.layers_visible[name] = bool(on)
        self.toggles_changed.emit()
        self._changed()

    def set_material_scale(self, value):
        """Global material scale of the surfaces (world units per texture unit, display only)."""
        self.ws.material_scale = max(0.01, float(value))
        for vp in self.ws.viewports:
            vp.update()

    def set_wireframe(self, on):
        """Wireframe: in X-ray, additionally show edges of imported meshes (overlay, all edges, also inside)."""
        self.ws.wireframe = bool(on)
        self.toggles_changed.emit()
        self._changed()

    def set_wire_opacity(self, value):
        self.ws.wire_opacity = max(0.0, min(1.0, value))
        for vp in self.ws.viewports:
            vp.update()

    def set_xray_opacity(self, value):
        """X-ray: opacity of the front layer; occluded parts scale along (renderer.XRAY_BEHIND)."""
        self.xray_opacity = max(0.0, min(1.0, value))
        for vp in self.ws.viewports:
            vp.update()

    def set_paint_mode(self, on):
        """Paint mode (S): pen and brush paint dead strokes lying flat on the surface."""
        self.ws.paint_mode = bool(on)
        if on and self.ws.draw_tool not in ("pen", "brush"):
            self.set_draw_tool(getattr(self.ws, "last_line_tool", "brush"))
        elif on and (self.select_mode or self.notes_mode):
            self.set_draw_tool(self.ws.draw_tool)
        self.notify(keymap.fmt(tr('Paint mode: pen and brush lay color on the surface (no editable lines) – '
        '{key:draw.paint_mode} back')) if on else tr("Paint mode off: pen and brush draw "
        "lines"))
        self.toggles_changed.emit()
        self.update()

    # --- Hide / isolate (H, Shift+H, Alt+H; eye in the outliner) ---
    def set_hidden(self, oid, hidden):
        """Show/hide an object or a surface (eye in the outliner) - one undo step, written to the core
        (core/hierarchy.py)."""
        from ..core import hierarchy
        core = self.scene.core
        if not hierarchy.visible_set(core, oid, not hidden):
            return
        core.step()
        if hidden:  # with the null, everything below it leaves the selection
            gone = {oid, *core.below(oid)} if oid in core.objects else {oid}
            self.selection = [i for i in self.selection if i not in gone]
        self._after_visibility()

    def set_paint_hidden(self, oid, hidden):
        """Show/hide the paint layer of a line object (eye on its row in the outliner) - one undo step."""
        from ..core import hierarchy
        core = self.scene.core
        if not hierarchy.paint_visible_set(core, oid, not hidden):
            return
        core.step()
        self._after_visibility()

    def delete_paint(self, oid):
        """Empty the paint layer of a line object (row in the outliner, right click) - one undo step."""
        core = self.scene.core
        o = core.objects.get(oid)
        if o is None or o.kind != "lines" or not o.paint:
            return
        n = len(o.paint)
        core.write(oid, paint=())
        core.step()
        self.notify(tr("{0}: paint deleted ({1} strokes)").format(o.name, n))
        self._changed()

    def _selected_lines(self):
        """{object id: [line id]} of the chosen lines (whole ones and partial pieces: their line) - read on the core."""
        core, out = self.scene.core, {}
        for r in list(self.edge_selection) + list(self.seg_selection):
            o = core.objects.get(r[1])
            if o is not None and o.kind == "lines" and o.geo.line(r[2]) is not None:
                out.setdefault(r[1], [])
                if r[2] not in out[r[1]]:
                    out[r[1]].append(r[2])
        return out

    def _selected_ids(self):
        """ids of the chosen objects and surfaces that exist in the core."""
        from ..core import hierarchy
        core = self.scene.core
        return [i for i in self.selection if hierarchy.find(core, i) is not None]

    def hide_selection(self):
        """H: hide selected - whole objects and surfaces, in edit mode also single lines (core/hierarchy.py)."""
        from ..core import hierarchy
        core = self.scene.core
        ids, lines = self._selected_ids(), self._selected_lines()
        if not ids and not lines:
            return self.notify(tr("Nothing selected to hide"))
        n, m = hierarchy.hidden_set(core, ids, lines)
        core.step()
        self._clear_selection_after_hide()
        self.notify(keymap.fmt(tr('Hidden: {0} object(s), {1} line(s) – {key:hide.unhide} shows everything again')).format(n, m))

    def isolate_selection(self):
        """Shift+H: show only the selection - hide everything else (Alt+H shows everything again)."""
        from ..core import hierarchy
        core = self.scene.core
        if not hierarchy.isolated(core, self._selected_ids(), self._selected_lines()):
            return self.notify(tr("Nothing selected to isolate"))
        core.step()
        self._after_visibility()
        self.notify(keymap.fmt(tr('Isolated: only the selection is visible – {key:hide.unhide} shows everything again')))

    def unhide_all(self):
        """Alt+H: show everything again."""
        from ..core import hierarchy
        core = self.scene.core
        n, m = hierarchy.all_shown(core)
        if not n and not m:
            return self.notify(tr("Nothing hidden"))
        core.step()
        self._after_visibility()
        self.notify(tr("Shown again: {0} object(s), {1} line(s)").format(n, m))

    def _clear_selection_after_hide(self):
        self.selection, self.edge_selection, self.point_selection, self.seg_selection = [], [], [], []
        self._after_visibility()

    def _after_visibility(self):
        self.ws.target_cache = (None, None)
        self._changed()
