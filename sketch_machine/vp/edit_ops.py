"""Undo/redo, set scene, copy/paste/duplicate, group."""
from .common import *  # noqa: F401,F403
from .. import keymap
from ..i18n import tr
from PySide6.QtCore import QByteArray, QMimeData


class EditOpsMixin:
    def _queued_press(self):
        """Did this Ctrl+Z/Y only arrive in the queue while the previous step was still computing? Then it does not count
        (harbor test: undo hung, the user pressed several times – afterwards all the queued presses ran and much more was
        lost than intended). Detectable: arrives immediately after the end of a slow step."""
        last = getattr(self.ws, "_undo_busy", None)
        return last is not None and last[1] > 0.25 and time.monotonic() - last[0] < 0.25

    def _undo_step(self, fn):
        if self._queued_press():
            return self.notify(tr("Undo: queued key presses dropped – the previous step was still computing"))
        t = time.monotonic()
        self.ws.selection_pivot = None  # geometry jumps back: pivot anew from the bounding box
        if fn():
            if self.scene.core.restored is not None:  # a selection entry: the selection comes back (_changed drops what is gone)
                self._pick_apply(self.scene.core.restored)
            self._changed()
            self.repaint()  # image now, not only after the queued presses
        self.ws._undo_busy = (time.monotonic(), time.monotonic() - t)

    def undo(self):
        self._undo_step(self.scene.core.undo)

    def redo(self):
        self._undo_step(self.scene.core.redo)

    def set_scene(self, scene):
        """Work on another scene: scene is a Session (core/session.py – core/file.open, file.empty_scene)."""
        from ..note_board import board_for
        board_for(self).close_board()
        for vp in self.ws.viewports:
            vp.notes_tool.cancel()
        # Handling that points at parts of the old scene: ids start over in every scene, they would otherwise hit foreign
        self.ws.active_note = self.ws.active_anchor = None
        self.ws.selection_pivot = None
        for vp in self.ws.viewports:  # timing: the cameras of the old scene no longer exist
            vp._look, vp._cam_tan = None, None
        self.ws.playing, self.ws.timing_cam = False, None
        self.scene = scene
        if self.ws.timing_mode:
            self._timing_pick_layer()
        self.ws.timing_changed.emit()
        self.ws.frame_changed.emit(scene.image)
        self.selection, self.edge_selection, self.point_selection, self.seg_selection = [], [], [], []
        self._changed()

    # --- Copy & paste (core/clipboard.py) ------------------------------------------------
    def copy_selection(self, objects_only=False, clip=None):
        self._materialize_segments()  # (partial edges become lines: one undo step, as in the old program)
        ok = self._copy_selection(objects_only, clip)
        self.scene.core.step()
        return ok

    def _copy_selection(self, objects_only=False, clip=None):
        """Selection to the clipboard (core format): objects and surfaces and (unless objects_only) selected lines.
        clip: a list that receives the clipboard data instead of the clipboard (Ctrl+D)."""
        from ..core import clipboard
        core = self.scene.core
        ids = [i for i in self.selection]
        lines = {}
        if not objects_only:
            for r in dict.fromkeys(self.edge_selection):
                o = core.objects.get(r[1])
                if r[0] == "line" and o is not None and o.kind == "lines" and o.geo.line(r[2]) is not None:
                    lines.setdefault(r[1], []).append(r[2])
        ab = clipboard.copied(core, ids, lines, basis=self.scene.basis)
        if ab.empty:
            self.status_changed.emit(tr("Copy: nothing selected."))
            return False
        if clip is not None:
            clip.append(ab)
            return True
        self.ws.clipboard = ab
        self._to_system_clipboard()
        n_obj = len(ab.objects) - len(ab.tree)
        n_lin = sum(len(t["geo"].lines) for t in ab.parts)
        parts = [tr("{0} object(s)").format(n_obj)] if n_obj else []
        parts += [tr("{0} line(s)").format(n_lin)] if n_lin else []
        self.status_changed.emit(tr("Copied: ") + ", ".join(parts or [tr("{0} surface(s)").format(len(ab.parts))]))
        return True

    def _to_system_clipboard(self):
        """Also into the system clipboard, so that a second Mule window can paste it (core/clipboard.MIME)."""
        from ..core import clipboard
        try:
            raw = clipboard.as_bytes(self.ws.clipboard)
        except Exception:  # noqa: BLE001 – within this window the copy still works
            return
        mime = QMimeData()
        mime.setData(clipboard.MIME, QByteArray(raw))
        QApplication.clipboard().setMimeData(mime)

    def _from_system_clipboard(self):
        """Copy of another Mule window, if it is the latest thing in the system clipboard; otherwise None.
        clipboard.Foreign: the copy of a Mule of another version (it is reported, never read)."""
        from ..core import clipboard
        mime = QApplication.clipboard().mimeData()
        if mime is None:
            return None
        if not mime.hasFormat(clipboard.MIME):
            if any(mime.hasFormat(m) for m in clipboard.OLD_MIMES):
                raise clipboard.Foreign()
            return None
        return clipboard.from_bytes(mime.data(clipboard.MIME).data())

    def paste(self, mode="elements", clip=None, duplicate=False):
        """Paste at the same place (core/clipboard.pasted, one undo step); the pasted items are then selected,
        translate gizmo active. mode "elements" (viewport): lines into the active stroke object, "objects" (outliner):
        new objects."""
        from ..core import clipboard, hierarchy
        core = self.scene.core
        try:
            clip = clip or self._from_system_clipboard() or self.ws.clipboard
        except clipboard.Foreign as exc:
            self.status_changed.emit(str(exc))
            return
        if clip is None or clip.empty:
            self.status_changed.emit(tr("Paste: clipboard is empty."))
            return
        self._resolve_pending_paste(force=True)  # a previous, unmoved copy is dropped
        objects, refs = clipboard.pasted(core, clip, mode, duplicate, self.scene.active_object,
                                          line_object=lambda: hierarchy.unique_name(core, "Stroke", "lines"))
        core.step()
        self.selection = list(objects)
        self.edge_selection = [("line", oid, lid) for oid, lid in refs]
        self.ws.pending_paste = (frozenset(self.edge_selection), core.rev) if refs and not objects else None
        if self._paste_restore is None:
            self._paste_restore = (self.gizmo.tool,)
        self.gizmo.tool = "translate"
        if not self.select_mode:  # placing with the gizmo belongs in selection mode
            self.set_select_mode(True)
        self._changed()
        target = self.transform_target
        if target is not None:  # for "repeat duplicate": where the pasted items initially lay
            lo, hi = target.bounds()
            self._dup_last = (self._selection_key(), (lo + hi) / 2)

    def duplicate(self, mode="elements", real=False):
        """Ctrl+D: copy and paste right away, without changing the clipboard.
                Whole objects and groups (mode "objects": outliner) first become instances - the same geometry with its own
                transform; independent only on command (Alt+C). real=True or something in the selection that cannot have
                an instance (surface alone, plane, flipbook): real copy. Lines and surfaces in edit mode (mode "elements")
                always stay real copies."""
        if mode == "objects" and not real and self._instancable_selection():
            if not self.create_instance():
                return False
            target = self.transform_target
            if target is not None:  # for "repeat duplicate": where the instances lay first (as with paste)
                lo, hi = target.bounds()
                self._dup_last = (self._selection_key(), (lo + hi) / 2)
            return True
        clip = []
        if self.copy_selection(objects_only=mode == "objects", clip=clip):
            self.paste(mode, clip[0], duplicate=True)
            return True
        return False

    def _instancable_selection(self):
        """Does the selection consist only of what has instances (line objects with lines, meshes, nulls,
                instances with a source)? A chosen surface counts with its object, not alone. Read on the core."""
        from .. import instances
        from ..core import read
        core = self.scene.core
        if not self.selection:
            return False
        for k in self.selection:
            hit = read.find(core, k)
            if hit is None:
                continue
            o, fl = hit
            if fl is not None:
                if o.id not in self.selection:
                    return False
                continue
            if instances.is_instance(o):
                if instances.source_of(core, o) is None:
                    return False
            elif o.kind == "null" or (o.kind == "mesh" and not read.mesh_missing(o)):
                continue
            elif not (o.kind == "lines" and o.settings.get("flipbook") is None and o.geo.lines):
                return False
        return True

    def duplicate_repeat(self, mode="elements"):
        """Ctrl+Shift+D: duplicate again and move by the same offset as last time
        (Ctrl+D, move the copy, then Ctrl+Shift+D as often as needed – e.g. floors)."""
        target = self.transform_target
        if target is not None and self._dup_last is not None and self._dup_last[0] == self._selection_key():
            lo, hi = target.bounds()
            delta = (lo + hi) / 2 - self._dup_last[1]
            if np.linalg.norm(delta) > 1e-9:
                self._dup_step = delta
        if self._dup_step is None:
            self.status_changed.emit(keymap.fmt(tr('Repeat duplicate: first press {key:edit.duplicate} and move the '
            'copy.')))
            return
        if not self.duplicate(mode):
            return
        target = self.transform_target
        if target is not None:
            target.translate(self._dup_step.copy())  # belongs to the same undo step as the paste
        self.notify(tr("Duplicated and moved by ") + " ".join(f"{x:+.3g}" for x in self._dup_step))
        self._changed()

    def group_selection(self):
        self._materialize_segments()
        return self._group_selection()

    def _group_selection(self):
        """Ctrl+G: move selected lines into a new stroke object (e.g. podium, tower, band separately) – for order in
        the outliner and for export (core/objects.py, one undo step). Surfaces follow their lines: a surface whose lines
        ALL move along then belongs to the new object (together with its painting) – whether it is also selected or
        not. A surface of which only some of the lines move stays where it is, and so do its lines. If other objects
        are selected as well (e.g. a mesh), the new object and they go together into a new null – there in the
        hierarchy where the object the lines came from lay. Without selected lines, several selected stroke objects
        are merged into the first."""
        from ..core import hierarchy as gl
        from ..core import objects
        from ..core.model import Transform
        core = self.scene.core
        lines = {}
        for r in self.edge_selection:
            o = core.objects.get(r[1])
            if o is not None and o.kind == "lines" and o.geo.line(r[2]) is not None:
                lines.setdefault(r[1], [])
                if r[2] not in lines[r[1]]:
                    lines[r[1]].append(r[2])
        tree = gl.tree_selection(core, [i for i in self.selection if i in core.objects])  # (surfaces do not move into the null)
        if not lines:
            picked = [i for i in tree if core.objects[i].kind == "lines"]
            if len(picked) >= 2:
                return self._merge_strokes(picked)
            self.status_changed.emit(keymap.fmt(tr('New object: select lines first (Edit/{key:mode.edit}, click / '
            'box / {key:select.linked}) – or several stroke objects to merge '
            'them.')))
            return
        home = gl.shared_parent(core, list(lines))
        nid = core.new_id()
        name = gl.unique_name(core, "Stroke", "lines")
        n, faces, held = objects.extracted(core, lines, nid, name, home)
        if not n:
            core.discard()
            self.notify(keymap.fmt(tr('Nothing moved: the selected lines belong to surfaces that are only partly '
            'selected. A surface moves as a whole or stays as a whole – select all of its '
            'lines ({key:select.linked}).')))
            return
        extra = [i for i in tree if i not in lines and i in core.objects and i != nid]
        group = ""
        if extra:  # lines + selected objects: together into a null at the place of origin
            members = [nid] + extra
            box = gl.box(core, members)
            gid = core.new_id()
            gname = gl.unique_name(core, "Null", "null")
            gl.null_created(core, gid, "null", gname, Transform(np.eye(3), (box[0] + box[1]) / 2 if box is not None
                                                          else np.zeros(3)), home, members)
            group = tr(", together with {0} object(s) in “{1}”").format(len(extra), gname)
        core.step()
        self.edge_selection = [("line", nid, ln.id) for ln in core.objects[nid].geo.lines]
        self.selection = []
        if faces:
            group = tr(", {0} surface(s) move along").format(len(faces)) + group
        if held:
            group += tr(" – {0} line(s) stay with their surface (only partly selected)").format(held)
        self.notify(tr("{0} line(s) in new object “{1}”{2} – double-click in the Outliner to rename.").format(n, name, group))
        self._changed()

    def _merge_strokes(self, picked):
        """Ctrl+G with several selected stroke objects (without line selection): all their lines and their painting go
        into the first of them (in outliner order, name and place stay); the others disappear. Their surfaces
        then all belong to the one object. Other selected objects (meshes) stay."""
        from ..core import objects
        core = self.scene.core
        order = list(core.objects)
        picked = sorted(picked, key=order.index)
        n = sum(len(core.objects[i].geo.lines) for i in picked[1:])
        faces = sum(len(core.objects[i].surfaces) for i in picked[1:])
        keep = objects.merged(core, picked)
        core.step()
        self.edge_selection = []
        self.selection = [keep]
        text = tr("{0} stroke objects merged into “{1}” ({2} lines added).").format(len(picked), core.objects[keep].name, n)
        if faces:
            text += " " + tr("{0} surface(s) move along").format(faces)
        self.notify(text)
        self._changed()

    # --- Color and type of selected lines (edit) --------------------------------------
    def _chosen_curves(self):
        """Chosen lines on the core ({object id: [line id]}): edges, partial edges (each their whole line) and the lines
                of chosen line objects (paint strokes are not lines)."""
        core = self.scene.core
        out = {}
        refs = list(self.edge_selection) + [("line", r[1], r[2]) for r in self.seg_selection]
        for r in refs:
            o = core.objects.get(r[1])
            if r[0] == "line" and o is not None and o.kind == "lines" and o.geo.line(r[2]) is not None:
                out.setdefault(r[1], [])
                if r[2] not in out[r[1]]:
                    out[r[1]].append(r[2])
        for i in self.selection:
            o = core.objects.get(i)
            if o is not None and o.kind == "lines":
                out[i] = [ln.id for ln in o.geo.lines]
        return out

    def apply_color(self, rgb=None, reset=False):
        """Edit, "Apply" in the color picker: everything selected gets the color rgb (otherwise the current one) – surfaces as
        tint, brush lines as stroke color. Pencil lines stay as they are (for constructing; convert via right click),
        helper surfaces have no material. reset: tint of the selected surfaces back to their material (lines stay).
        One undo step (core/hierarchy.py). Returns whether anything was colored."""
        from ..core import hierarchy
        core = self.scene.core
        rgb = tuple(float(x) for x in (self.ws.paint_color if rgb is None else rgb))
        lines = self._chosen_curves()
        all_items = sum(len(v) for v in lines.values())
        surfaces = hierarchy.tint_set(core, self.selection, None if reset else rgb)
        brush_cfg = 0 if reset else hierarchy.lines_tinted(core, lines, rgb)
        if not surfaces and not brush_cfg:
            core.discard()
            brush = sum(1 for oid, lids in lines.items() for i in lids
                        if core.objects[oid].geo.line(i).data.get("style") == "brush")
            self.notify(tr("Pencil lines aren't recolored (right-click: convert to brush stroke)")
                        if all_items and not brush and not reset else tr("Apply: first select surfaces or brush lines"))
            return False
        core.step()
        if reset:
            text = tr("{0} surface(s): color reset").format(len(surfaces))
        else:
            parts = ([tr("{0} surface(s)").format(len(surfaces))] if surfaces else []) +                     ([tr("{0} brush line(s)").format(brush_cfg)] if brush_cfg else [])
            text = tr("{0} colored").format(" + ".join(parts))
            pencil = sum(1 for oid, lids in lines.items() for i in lids
                            if core.objects[oid].geo.line(i).data.get("style", "pencil") != "brush")
            if pencil:
                text += tr(" – {0} pencil line(s) unchanged (right-click: convert to brush stroke)").format(pencil)
        self.notify(text)
        self._changed()
        return True

    def convert_lines(self, style):
        """Right click in edit: convert selected lines into brush strokes (current color) or pencil – shape,
        connections and width stay (core/hierarchy.lines_tinted, one undo step)."""
        from ..core import hierarchy
        core = self.scene.core
        lines = self._chosen_curves()
        n = hierarchy.lines_tinted(core, lines, tuple(float(x) for x in self.ws.paint_color), style=style)
        if not n:
            return self.notify(tr("Convert: first select lines") if not lines else
                               tr("The selected lines are already {0}").format(tr("brush strokes") if style == 'brush' else tr("pencil")))
        core.step()
        self.notify(tr("{0} line(s) converted to {1}").format(n, tr("brush strokes") if style == 'brush' else tr("pencil")))
        self._changed()
