"""Rounding (Ctrl+B) on the core (core/bevel.py): selected points, or the corners of selected edges; edges and
corners where three or more lines meet get the edge bevel. Mouse away from the start point = size, Ctrl snaps
(Ctrl+Shift finely), F: round/straight, click confirms, right click/Esc cancels. Every mouse move writes the rounding
from the start (Scene.discard); confirming is ONE undo step (including splitting selected sub-edges into lines),
cancelling leaves nothing."""
from .common import *  # noqa: F401,F403
from ..i18n import tr
from ..core import bevel as ab
from ..core import surfaces as fk
from ..core import delete
from ..core.tool import DragIds


class BevelMixin:
    def start_bevel(self):
        """Ctrl+B in edit mode: round off selected points (or the corners of selected edges)."""
        if not self.select_mode or self._mode is not None:
            return
        core = self.scene.core
        rows = {}  # object id -> rows of the selected points (rows stay when sub-edges are split into lines)
        for r, (o, ln) in self._valid_points():
            rows.setdefault(o.id, []).append(int(ln.idx[r[3]]))
        edges = {}
        for r in dict.fromkeys(self.edge_selection):
            if self._line_of(r) is not None:
                edges.setdefault(r[1], []).append(r[2])
        segs = [(r[1], r[2], r[3], r[4]) for r, _hit in self._valid_segs()]
        if not rows and not edges and not segs:
            return self.notify(tr("Round: first select points (1) or edges (2)"))
        self._bevel = {"rows": rows, "edges": edges, "segs": segs, "ids": DragIds(core), "size": 0.0,
                       "flat": False, "plans": {},
                       "sel": (list(self.point_selection), list(self.edge_selection), list(self.seg_selection))}
        parts = self._bevel_parts()
        for oid, (z, k) in parts.items():
            self._bevel["plans"][oid] = ab.plan(core.objects[oid].geo, z, k)[1]
        count = sum(p.number for p in self._bevel["plans"].values())
        if not count:
            core.discard()
            self._bevel = None
            return self.notify(tr("Round: no corner in the selection (line ends without a partner don't count)"))
        pts = [core.objects[oid].world()[z] for oid, (z, _k) in parts.items() if z] + \
              [core.objects[oid].world()[core.objects[oid].geo.line(lid).idx[[0, -1]]] for oid, (_z, k) in parts.items()
               for lid in k if core.objects[oid].geo.line(lid) is not None]
        center = np.vstack(pts).mean(axis=0)
        pos = self._last_pos if self._last_pos is not None else QPointF(self.width() / 2, self.height() / 2)
        self._bevel.update(start=QPointF(pos), depth=max((center - self.cam.eye) @ -self.cam.back, NEAR), count=count)
        self._mode = "bevel"
        self.emit_status()
        self.update()

    def _bevel_parts(self):
        """Write the selected sub-edges as lines (from the start of the tool) -> {object id: (rows, lines)}."""
        b, core = self._bevel, self.scene.core
        core.discard()
        b["ids"].from_front()
        parts = {oid: (list(z), []) for oid, z in b["rows"].items()}
        for oid, lin in b["edges"].items():
            parts.setdefault(oid, ([], []))[1].extend(lin)
        if b["segs"]:
            for oid, lid in delete.pieces_as_lines(core, b["segs"], b["ids"]):
                k = parts.setdefault(oid, ([], []))[1]
                if lid not in k:
                    k.append(lid)
        return parts

    def _bevel_update(self, pos):
        b = self._bevel
        size = math.hypot(pos.x() - b["start"].x(), pos.y() - b["start"].y()) * float(self._world_per_px(b["depth"]))
        snap = self._snap_step()
        if snap:
            step = self.ws.snap_move * 0.1 * snap
            size = round(size / step) * step
        b["size"] = size
        self._bevel_write()

    def _bevel_write(self):
        b, core = self._bevel, self.scene.core
        self._bevel_parts()
        names, new, made = [], [], 0

        def name():
            names.append(fk.surfaces_name(core, tr("Rounding"), names))
            return names[-1]
        if b["size"] > 1e-9:
            for oid, p in b["plans"].items():
                o = core.objects[oid]
                geo, surfaces, new_items, n = ab.bevelled(o.geo, o.surfaces, p, b["size"] / o.transform.size, b["flat"],
                                                       b["ids"], name)
                core.write(oid, geo=geo, surfaces=surfaces)
                new += [(oid, lid) for lid in new_items]
                made += n
        b["new"], b["made"] = new, made
        self.emit_status()
        self._changed()

    def toggle_bevel_flat(self):
        """F while rounding: round arc <-> straight chamfer."""
        self._bevel["flat"] = not self._bevel["flat"]
        self._bevel_write()

    def _finish_bevel(self, ok):
        b, self._bevel = self._bevel, None
        self._mode = None
        if b is None:
            return
        core = self.scene.core
        if ok and b["size"] > 1e-9:
            core.step()
            self.point_selection, self.seg_selection = [], []
            if self.ws.component == "edge" and self.edge_selection:  # the new lines belong to the selected shape
                self.edge_selection += [("line", oid, lid) for oid, lid in b["new"]]
            self.notify(tr("{0} corner(s)/edge(s) {1} – size {2:.3g}").format(b['count'], tr('chamfered') if b['flat'] else tr('rounded'), b['size'])
                        + (tr(" · {0} drawing surface(s) on the rounding").format(b["made"]) if b["made"] else ""))
        else:
            core.discard()
            self.point_selection, self.edge_selection, self.seg_selection = b["sel"]
        self._changed()

    def _bevel_status(self):
        b = self._bevel
        return tr("{0} – {1} corner(s)/edge(s), size {2:.3g}  |  mouse away from the start point: larger · F: "
        "round/straight · Ctrl: snap (Ctrl+Shift fine) · click: done · Esc/right-click: cancel").format(tr("CHAMFER") if b['flat'] else tr("ROUND"), b['count'], b['size'])
