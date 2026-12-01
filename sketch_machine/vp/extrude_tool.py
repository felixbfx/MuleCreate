"""Extrude (X) on the core (core/extrude.py): the mouse sets the length along an axis (X/Y/Z, N: normal), Ctrl
snaps, a click confirms, right click/Esc cancels. Every mouse move writes the extrusion from the start (the open step
is taken back first, Scene.discard) – the scene itself is the preview. Confirming closes ONE undo step (including
splitting selected sub-edges into lines), cancelling leaves nothing."""
from .common import *  # noqa: F401,F403
from .. import keymap
from ..i18n import tr
from ..core import extrude as ex
from ..core import surfaces as fk
from ..core import read, delete
from ..core.tool import DragIds


class ExtrudeMixin:
    def start_extrude(self):
        """X: extrude the selected lines (edit mode, edges; sub-edges become lines) or, in face mode, the selected
        surfaces (curve and fill surfaces: they move up with their lines, side walls at their border)."""
        if self._mode is not None:
            return
        core = self.scene.core
        faces = self.ws.component == "face" and self.select_mode
        parts = {}  # object id -> (lines, selected surfaces)
        if faces:
            for k in self.selection:
                o, fl = read.find(core, k)
                if fl is not None and ex.outline(fl) is not None:
                    lin, fids = parts.setdefault(o.id, ([], []))
                    fids.append(fl.id)
                    lin += [i for i in ex.outline(fl) if i not in lin]
            if not parts:
                return self.notify(tr("Extrude: select surfaces (curve surfaces, fill surfaces) – not tubes and lofts"))
            segs = []
        else:
            for r in dict.fromkeys(self.edge_selection):
                if self._line_of(r) is not None:
                    parts.setdefault(r[1], ([], []))[0].append(r[2])
            segs = [(r[1], r[2], r[3], r[4]) for r, _hit in self._valid_segs()]
            if not parts and not segs:
                self.status_changed.emit(keymap.fmt(tr('Extrude: first select lines (Edit/{key:mode.edit}, click / '
                'double-click).')))
                return
        pos = self._last_pos or QPointF(self.width() / 2, self.height() / 2)
        self._press_pos = self._last_pos = pos
        self._extrude = {"parts": parts, "segs": segs, "faces": faces, "ids": DragIds(core), "length": 0.0,
                         "plans": {}, "copies": [], "sel": (list(self.edge_selection), list(self.seg_selection),
                                                            list(self.selection))}
        self._mode = "extrude"
        self._extrude_parts()  # sub-edges as lines (also for the normal and the origin)
        ex_ = self._extrude
        pts = np.vstack([core.objects[oid].world()[core.objects[oid].geo.line(lid).idx]
                         for oid, (lin, _f) in ex_["lines"].items() for lid in lin])
        ex_["origin"] = pts.mean(axis=0)
        ex_["normal"] = self._face_normal() if faces else self._surface_normal(pts)
        self._extrude_set_axis("n")

    def _extrude_parts(self):
        """Write the selected sub-edges as lines (from the start of the tool) -> {object id: (lines, surfaces)}."""
        ex_, core = self._extrude, self.scene.core
        core.discard()
        ex_["ids"].from_front()
        parts = {oid: (list(lin), list(f)) for oid, (lin, f) in ex_["parts"].items()}
        if ex_["segs"]:
            for oid, lid in delete.pieces_as_lines(core, ex_["segs"], ex_["ids"]):
                lin = parts.setdefault(oid, ([], []))[0]
                if lid not in lin:
                    lin.append(lid)
        ex_["lines"] = parts
        return parts

    def _surface_normal(self, pts):
        """Default direction: the same as just now if the selection is the copy of the last extrusion; otherwise the
        normal of the plane the lines were drawn on; otherwise the normal of the best-fit plane of all selected lines
        (upward or toward the camera); for straight lines world Y (or X if they stand vertically)."""
        core, lines = self.scene.core, self._extrude["lines"]
        last = getattr(self, "_last_extrude", None)
        if last is not None and {(oid, lid) for oid, (lin, _f) in lines.items() for lid in lin} == last[0]:
            return last[1]
        planes = {read.plane(core.objects[oid].geo.line(lid)) for oid, (lin, _f) in lines.items() for lid in lin}
        plane = read.drawing_plane(core.objects.get(next(iter(planes)))) if len(planes) == 1 and None not in planes else None
        if plane is not None:
            return np.asarray(plane.normal, float)
        p = pts - pts.mean(axis=0)
        _, sv, vt = np.linalg.svd(p, full_matrices=False)
        if len(sv) > 1 and sv[1] > 1e-3 * max(sv[0], 1e-12):
            n = vt[2]
            up = n[1] if abs(n[1]) > 0.1 else n @ self.cam.back
            return n if up >= 0 else -n
        direction = (pts[-1] - pts[0]) / max(np.linalg.norm(pts[-1] - pts[0]), 1e-12)
        return np.array([0, 1.0, 0]) if abs(direction[1]) < 0.9 else np.array([1.0, 0, 0])

    def _face_normal(self):
        """Extrude surfaces: mean normal of the selected surfaces (area-weighted), upward or toward the camera."""
        core, total = self.scene.core, np.zeros(3)
        for oid, (_lin, fids) in self._extrude["lines"].items():
            o = core.objects[oid]
            for fid in fids:
                mesh = read.net_world(o, o.surface(fid), self.ws.display_res, self.ws.auto_res)
                if mesh is not None:
                    v, t = mesh[0], mesh[1]
                    total += np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]).sum(axis=0)
        n = float(np.linalg.norm(total))
        if n < 1e-12:
            pts = np.vstack([core.objects[oid].world()[core.objects[oid].geo.line(lid).idx]
                             for oid, (lin, _f) in self._extrude["lines"].items() for lid in lin])
            return self._surface_normal(pts)
        total /= n
        up = total[1] if abs(total[1]) > 0.1 else total @ self.cam.back
        return total if up >= 0 else -total

    def _extrude_set_axis(self, name):
        ex_ = self._extrude
        axes = {"x": np.array([1.0, 0, 0]), "y": np.array([0, 1.0, 0]), "z": np.array([0, 0, 1.0]), "n": ex_["normal"]}
        ex_["axis"], ex_["axis_name"] = axes[name] / np.linalg.norm(axes[name]), name
        t = self.gizmo._axis_param(self._press_pos, ex_["origin"], ex_["axis"])
        ex_["start_t"] = t if t is not None else 0.0
        self._extrude_update(self._last_pos)

    def _extrude_update(self, pos):
        ex_ = self._extrude
        t = self.gizmo._axis_param(pos, ex_["origin"], ex_["axis"])
        if t is not None:
            ex_["length"] = t - ex_["start_t"]
            if self._ctrl:  # Ctrl: length snaps like when moving (Ctrl+Shift: tenths)
                step = self.ws.snap_move * self._snap_step()
                ex_["length"] = round(ex_["length"] / step) * step
        self._extrude_write()

    def _extrude_write(self):
        """The extrusion of the current length, written from the start of the tool (core/extrude.py)."""
        ex_, core = self._extrude, self.scene.core
        parts = self._extrude_parts()
        copies = []
        if abs(ex_["length"]) > 1e-6:
            offset = ex_["axis"] * ex_["length"]
            names = []

            def name():
                names.append(fk.surfaces_name(core, tr("Surface"), names))
                return names[-1]
            plans = ex_["plans"].setdefault(ex_["axis_name"], {})
            for oid, (lin, fids) in parts.items():
                o = core.objects[oid]
                inv = o.transform.inv
                projection = inv @ np.asarray(self.cam.back, float)
                if oid not in plans:  # (where the connecting lines arise: only anew when the axis changes)
                    wall = ex.walls([o.surface(f) for f in fids]) if fids else lin
                    plans[oid] = ex.rails(o.geo, lin, wall, inv @ ex_["axis"], projection)
                geo, surfaces, copy = ex.extruded(o.geo, o.surfaces, lin, inv @ offset, plans[oid], ex_["ids"], name,
                                                     with_surfaces=self.ws.extrude_surface, selected=fids, projection=projection)
                core.write(oid, geo=geo, surfaces=surfaces)
                copies += [(oid, lid) for lid in copy]
        ex_["copies"] = copies
        if not ex_["faces"]:  # the copy is what X pulls on: it shows as selected
            self.edge_selection = [("line", oid, lid) for oid, lid in copies] or ex_["sel"][0]
            self.seg_selection = [] if copies else ex_["sel"][1]
        self.emit_status()
        self._changed()

    def finish_extrude(self, ok):
        ex_, self._extrude = self._extrude, None
        self._mode = None
        if ex_ is None:
            return
        core = self.scene.core
        if ok and ex_["copies"]:
            core.step()
            if ex_["faces"]:  # the surfaces stay selected: X again pulls them on
                self.selection = ex_["sel"][2]
                self.edge_selection, self.seg_selection = [], []
            else:  # the copies stay selected: X again pulls on directly (in the same direction)
                self.selection = []
                self.edge_selection = [("line", oid, lid) for oid, lid in ex_["copies"]]
                self.seg_selection = []
            self._last_extrude = (set(ex_["copies"]), ex_["axis"] * np.sign(ex_["length"]))
            self.notify(tr("Extruded: {0} line(s), length {1:+.3g}").format(len(ex_["copies"]), ex_["length"]))
        else:
            core.discard()
            self.edge_selection, self.seg_selection, self.selection = ex_["sel"]
        self._changed()

    def _extrude_status(self):
        ex_ = self._extrude
        axis = {"n": tr("Normal"), "x": "X", "y": "Y", "z": "Z"}[ex_["axis_name"]]
        n = sum(len(lin) for lin, _f in ex_["lines"].values())
        return tr("EXTRUDE – {0} line(s), length {1:+.3g} along {2}  |  mouse: length · X/Y/Z: axis, N: normal · "
        "click: confirm · Esc/right-click: cancel").format(n, ex_['length'], axis)
