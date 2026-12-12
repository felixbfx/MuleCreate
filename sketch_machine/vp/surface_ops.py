"""Surface operations (loft, curve surface, fill, split) and object commands (delete, rename, planes)."""
from .common import *  # noqa: F401,F403
from .. import keymap
from ..i18n import tr
from ..core import read, model


class SurfaceOpsMixin:
    def _track_pick_order(self):
        """In which order were lines selected? {line id: rank}. What was added in one move (rectangle,
        double click) shares a rank; deselected ones drop out. The loft takes its cross-sections in this
        order."""
        ids = [r[2] for r in self.edge_selection if r[0] == "line"] + [r[2] for r in self.seg_selection]
        rank = getattr(self, "_pick_rank", None)
        if rank is None:
            rank = self._pick_rank = {}
            self._pick_count = 0
        now = set(ids)
        for cid in [c for c in rank if c not in now]:
            del rank[cid]
        new = [c for c in dict.fromkeys(ids) if c not in rank]
        if new:
            self._pick_count += 1
            for cid in new:
                rank[cid] = self._pick_count
        points = self.point_selection  # the same for points: a line through them follows the clicks
        order = getattr(self, "_point_rank", None)
        if order is None or not points:
            order = self._point_rank = {}
        for r in [r for r in order if r not in points]:
            del order[r]
        fresh = [r for r in points if r not in order]
        if fresh:
            step = max(order.values(), default=0) + 1
            order.update({r: step for r in fresh})

    # --- Point mode: lines and surfaces from selected points (F, Shift+F, Ctrl+Shift+F) ---
    def _chosen_rows(self):
        """(object, [row of its point table]) of the selected points in the order of the clicks (several picked at once:
        the short way through them) - or None with a notice: fewer than two, or points of several objects."""
        self._track_pick_order()
        refs = self._unique_points([r for r, _hit in self._valid_points()])
        if len(refs) < 2:
            self.notify(keymap.fmt(tr('First select points ({key:comp.point}): {key:surface.fill} connects two, '
                                      '{key:surface.loft} draws a smooth line through several')))
            return None
        if len({r[1] for r in refs}) > 1:
            self.notify(keymap.fmt(tr('These points belong to different objects – lines connect only inside one object. '
                                      'Merge the objects first: select them, {key:object.to_new_object}')))
            return None
        o = self.scene.core.objects[refs[0][1]]
        rows = [self._point_row(r)[1] for r in refs]
        ranks = [self._point_rank.get(r, 0) for r in refs]
        if len(set(ranks)) == len(ranks):
            rows = [row for _k, row in sorted(zip(ranks, rows))]
        elif len(rows) > 2:
            from ..core import draw
            rows = [rows[k] for k in draw.in_order(o.geo.P[rows])]
        return o, rows

    def line_through_points(self, straight=False):
        """One line through the selected points: smooth (Shift+F) or straight from point to point (Ctrl+Shift+F; F with
        two points). The points stay selected. One undo step. -> id of the line or None"""
        from ..core import draw
        hit = self._chosen_rows()
        if hit is None:
            return None
        o, rows = hit
        core, geo = self.scene.core, o.geo
        user = geo.user()
        width = [float(np.mean([geo.line(i).width[k] for i, k in user[row]])) for row in rows]
        lid = core.new_id()
        new = draw.through_points(geo, lid, rows, width, straight)
        if new is None:
            return self.notify(tr("These points are already connected like this"))
        core.write(o.id, geo=new)
        core.step()
        self._changed()
        self.notify(tr("Points connected – Ctrl + drag on the line: insert a point and shape it") if len(rows) == 2 else
                    (tr("Straight line through {0} points") if straight else tr("Smooth line through {0} points"))
                    .format(len(rows)))
        return lid

    def _fill_points(self):
        """F in point mode: two points -> a straight line; more -> the surface inside the edges between them."""
        refs = self._unique_points([r for r, _hit in self._valid_points()])
        if len(refs) <= 2:
            return self.line_through_points(straight=True)
        from ..core import tool
        keep = (list(self.selection), list(self.point_selection))
        self.selection = []
        self._convert_selection("edge")
        ends = [("pt", r[1], r[2], k) for r, (_o, ln) in ((r, self._line_of(r)) for r in self.edge_selection)
                for k in tool.node(ln)] + [("pt", r[1], r[2], k) for r in self.seg_selection for k in (r[3], r[4])]
        reached = {self._point_row(r) for r in ends}
        made = self._surface_create("f") if all(self._point_row(r) in reached for r in refs) else None
        if made is None:
            self.scene.core.discard()  # (lines split for the attempt go back)
            self.selection, self.point_selection = keep
            self.edge_selection, self.seg_selection = [], []
            self._changed()
            self.notify(keymap.fmt(tr('The edges between these points do not enclose a surface. {key:surface.loft}: smooth '
                                      'line through the points, {key:surface.loft_straight}: straight')))
        return made

    def do_loft_key(self, straight=False):
        """Shift+F (smooth) and Ctrl+Shift+F (straight): through points a line, through cross-sections a loft."""
        if self.select_mode and self.ws.component == "point":
            return self.line_through_points(straight)
        return self.do_loft(straight=straight)

    def do_loft(self, wrap=False, straight=False):
        """Shift+F (straight: Ctrl+Shift+F, wrap: ring, Ctrl+Alt+F): loft through the chosen cross-sections - lines
                (connected pieces count as one cross-section), via the core (core/surfaces.loft), ONE undo step. A chosen partial piece is exactly this piece
                as a cross-section (Felix 24 Nov): the line is split at the points of the piece; if no loft results from it,
                nothing is left standing. Cross-sections in the order of the selection (otherwise they end up by position).
                straight: flat from cross-section to cross-section, one surface per pair of neighbours."""
        from .. import loft as loft_geo
        from ..core import surfaces as fk
        self._track_pick_order()  # order of the selection (even if nothing was drawn since the last click)
        core = self.scene.core
        rank = dict(getattr(self, "_pick_rank", None) or {})
        keep = (list(self.edge_selection), list(self.seg_selection))
        few = keymap.fmt(tr('Loft: select at least two cross-sections (lines or drawing surfaces), then '
        '{key:surface.loft} (straight from section to section: {key:surface.loft_straight}) – ring loft '
        '({key:surface.loft_ring}) at least three.'))

        def abort(text):
            """No loft: what the command has already written (split pieces) goes back, the selection stays."""
            core.discard()
            self.edge_selection, self.seg_selection = keep
            self._changed()
            self.status_changed.emit(text)
            self.notify(text)
        from ..core import tool as wz
        pieces = []  # (rank of the line, object, world point in the first piece of the chosen partial piece)
        for r, _c in self._valid_segs():
            o = core.objects.get(r[1])
            ln = o.geo.line(r[2]) if o is not None and o.kind == "lines" else None
            if ln is not None:
                w = o.world()
                pieces.append((rank.get(r[2]), r[1], (w[ln.idx[r[3]]] + w[ln.idx[r[3] + 1]]) / 2))
        self._materialize_segments()  # (writes into the open step)
        selected = self._selected_border_lines()
        for oid, lid in selected:  # a piece stands in the order where its line stood
            if lid not in rank:
                o = core.objects[oid]
                pts = o.world()[o.geo.line(lid).idx]
                for r, sid, middle in pieces:
                    if sid == oid and r is not None and wz.next_position(pts, middle)[0] < 1e-9 * max(1.0, float(np.abs(pts).max())):
                        rank[lid] = r
        if not selected:
            return abort(few)
        home, geo, lids, _copies = fk.in_a_object(core, selected)
        rank_order = {new: rank.get(old) for (_oid, old), new in zip(selected, lids)}
        cuts = fk.cuts_from(geo, lids)
        if cuts is None:
            return abort(tr("Loft: a cross-section branches – please select only simple polylines."))
        if len(cuts) < (3 if wrap else 2):
            return abort(few)
        from ..core import loft_surface as lf
        keys = [min((rank_order[i] for i in g if rank_order.get(i) is not None), default=None) for g in cuts]
        if None not in keys and len(set(keys)) == len(keys):
            order = sorted(range(len(cuts)), key=lambda i: keys[i])
        else:
            order = loft_geo.order([lf._source(geo, g) for g in cuts])
        o = core.objects[home]
        projection = o.transform.inv @ np.asarray(self.cam.back, float)
        width = float(np.mean([float(ln.width.mean()) for ln in geo.lines]))
        geo, replaced, parts = fk.hard_parts(geo, [cuts[i] for i in order], core.new_id, wrap)
        surfaces = wz.surfaces_with_replacement(o.surfaces, replaced) if replaced else o.surfaces
        new, names = [], []
        spans = [(part, False) for part in parts or [[cuts[i] for i in order]]]
        if straight and not wrap:  # between two cross-sections a loft is straight: one per pair of neighbours
            spans = [([a, b], k > 0) for part, _g in spans for k, (a, b) in enumerate(zip(part[:-1], part[1:]))]
        for part, goes_on in spans:
            geo, fl, surf_kind = fk.loft(geo, core.new_id(), fk.surfaces_name(core, "Loft", names), part, core.new_id,
                                   wrap=wrap, projection=projection, width=width, goes_on=goes_on)
            if fl is None:
                return abort(tr("Loft: these cross-sections cannot form a loft"))
            if surf_kind == "curve_surface":
                from dataclasses import replace
                fl = replace(fl, name=fk.surfaces_name(core, tr("Curve surface"), names))
            names.append(fl.name)
            new.append(fl)
        core.write(home, geo=geo, surfaces=surfaces + tuple(new))
        core.step()
        fid = new[0].id
        if len(new) > 1:
            self.selection = [f.id for f in new]
            self.edge_selection = []
            self._changed()
            self.notify((tr("Straight loft: {0} surfaces through {1} sections") if straight else
                         tr("Loft split at hard points: {0} surfaces through {1} sections")).format(len(new), len(cuts)))
            return fid
        fl = new[0]
        self.selection = [fid]
        self.edge_selection = []
        self._changed()
        kind = {"curve_surface": tr("Curve surface (created as loft)"), "ring": tr("ring loft"),
                "tube": tr("Tube")}.get(surf_kind, "Loft")
        self.notify(tr("{0}: {1} through {2} cross-sections").format(fl.name, kind, len(cuts)))
        return fid

    def set_surface_material(self, oids, key):
        """Set the material (appearance) of a surface or several (list of ids) – one undo step (core/hierarchy.py)."""
        from ..core import hierarchy
        core = self.scene.core
        oids = oids if isinstance(oids, (list, tuple, set)) else [oids]
        done = hierarchy.material_set(core, oids, key)
        if not done:
            return
        core.step()
        name = dict(theme.MATERIALS).get(key, key)
        self.notify(f"{hierarchy.find(core, done[0])[1].name}: {name}" if len(done) == 1
                    else tr("{0} surfaces: {1}").format(len(done), name))
        self._changed()

    def set_binding(self, oids, level):
        """Set the binding level for the brief (outliner) on meshes, surfaces and nulls (None: inherit) – one undo step.
        Changes nothing about the appearance."""
        from ..core import hierarchy
        core = self.scene.core
        done = hierarchy.binding_set(core, oids, level)
        if not done:
            return
        core.step()
        from ..brief import TASK_LEVELS
        name = tr(TASK_LEVELS[level][0]) if level else tr("from the assignment or the null above")
        hit = hierarchy.find(core, done[0])
        first = (hit[1] or hit[0]).name
        self.notify(f"Brief – {first if len(done) == 1 else tr('{0} objects').format(len(done))}: {name}")
        self._changed()

    def _settings_write(self, id, drag, **values):
        """Set settings of an object or a surface from a panel of the outliner (core/hierarchy.py).
                drag: the value comes from a slider that is being dragged right now - the step stays open until the drag ends
                (drag_end): a drag on the slider is ONE undo step. Every value stands there absolutely, so every
                movement writes the drag from its beginning: the step remembers the state before the first one. -> changed?"""
        from ..core import hierarchy
        core = self.scene.core
        if not hierarchy.settings_set(core, id, **values):
            return False
        if not drag:
            core.step()
        self._changed()
        return True

    def drag_end(self):
        """A drag on a slider of a panel is over: one undo step."""
        self.scene.core.step()

    def set_surface_opacity(self, oid, value, drag=False):
        """Opacity of a surface (slider in the outliner) – one undo step per drag on the slider."""
        self._settings_write(oid, drag, opacity=max(0.0, min(1.0, float(value))))

    def set_display_resolution(self, factor):
        """Viewport quality: resolution of all surfaces (× 0.25 … 4) in addition to each surface's slider – only the
        displayed net, the shape stays (no undo step, app setting)."""
        from ..core import selection
        factor = max(0.25, min(4.0, float(factor)))
        if factor == self.ws.display_res:
            return
        self.ws.display_res = factor
        self.ws.nets = selection.DisplayNets(factor, self.ws.auto_res)
        self.update_all()

    def set_surface_resolution(self, oid, factor, drag=False):
        """Resolution of the net of a surface (×0.25 … ×4, slider in the outliner) – the shape stays, only the net becomes
        finer or coarser. One undo step per drag on the slider."""
        self._settings_write(oid, drag, resolution=max(0.25, min(4.0, float(factor))))

    def set_picture_on(self, oid, on):
        """Show or hide the picture on a drawing plane (outliner) – one undo step."""
        self._picture_switch(oid, "on", on)

    def set_picture_locked(self, oid, on):
        """Lock the picture on a drawing plane against projecting anew (outliner) – one undo step."""
        self._picture_switch(oid, "locked", on)

    def load_picture_dialog(self, oid):
        from PySide6.QtWidgets import QFileDialog
        from .. import pictures
        path, _ = QFileDialog.getOpenFileName(self, tr("Load Picture"), "", f"{tr('Pictures')} ({pictures.FILE_FILTER})")
        if path:
            self.load_picture_file(oid, path)

    def load_picture_file(self, oid, path):
        """Picture onto a drawing plane – the file goes into the scene (core/notes.asset_stored); a new picture is
        projected from the plane's direction, an existing one keeps its projection. One undo step."""
        import hashlib
        import os
        from .. import pictures
        from ..core import hierarchy, notes
        core = self.scene.core
        plane = read.drawing_plane(core.objects.get(oid))
        if plane is None:
            return
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            data = b""
        image = QImage.fromData(data)
        if image.isNull():
            return self.notify(tr("Picture could not be loaded: {0}").format(os.path.basename(path)))
        name = f"picture_{hashlib.sha1(data).hexdigest()[:16]}{os.path.splitext(path)[1].lower()}"
        aspect = image.width() / max(image.height(), 1)
        pic = ({**plane.picture, "asset": name, "image_aspect": aspect, "on": True} if plane.picture
               else pictures.created(plane, name, aspect))
        notes.asset_stored(core, name, data)
        hierarchy.settings_set(core, oid, picture=pic)
        core.step()
        self._changed()

    def project_picture(self, oid):
        """Project: the picture from the current camera onto the plane. Lock blocks that – so nothing jumps by
        accident. One undo step."""
        from .. import pictures
        plane = read.drawing_plane(self.scene.core.objects.get(oid))
        if plane is None or not plane.picture:
            return
        if plane.picture.get("locked"):
            return self.notify(tr("Picture is locked – release Lock first, then project again"))
        pic = pictures.projected(plane, plane.picture, *pictures.from_camera(
            self.cam, self._projection(), self.width() / max(self.height(), 1)))
        self._settings_write(oid, False, picture=pic)

    def _picture_switch(self, oid, key, on):
        plane = read.drawing_plane(self.scene.core.objects.get(oid))
        if plane is not None and plane.picture and bool(plane.picture.get(key)) != bool(on):
            self._settings_write(oid, False, picture={**plane.picture, key: bool(on)})

    def divide_loft(self):
        """Alt+D: split loft (core/rebuild.loft_split) – a whole loft selected (face mode): a new cross-section
        between each pair of neighbouring ones; two or more neighbouring cross-sections selected: only between them.
        An open loft is a curve surface: its cross rows are the border bottom, the cross net lines, the border top.
        One undo step."""
        from ..core import curve_surface as kf, loft_surface as lf, rebuild
        core = self.scene.core
        jobs = []
        for k in self.selection:
            hit = read.find(core, k)
            if hit is None or hit[1] is None or hit[1].kind not in (kf.KIND, lf.KIND):
                continue
            n = len(rebuild.loft_rows(hit[1], hit[0].geo))
            if n > 1:
                jobs.append((hit[1].id, list(range(n - 1))))
        selected = {r[2] for r in list(self.edge_selection) + list(self.seg_selection)}
        if not jobs and selected:
            for o in read.line_objects(core):
                for fl in o.surfaces:
                    if fl.kind not in (kf.KIND, lf.KIND):
                        continue
                    rows = rebuild.loft_rows(fl, o.geo)
                    hit = [i for i, ids in enumerate(rows) if ids & selected]
                    pairs = [i for i in hit if (i + 1) in hit]
                    if fl.kind == lf.KIND and fl.data["wrap"] and 0 in hit and len(rows) - 1 in hit and len(rows) > 2:
                        pairs.append(len(rows) - 1)  # ring: the last and the first cross-section are neighbors
                    if pairs:
                        jobs.append((fl.id, pairs))
        if not jobs:
            return self.notify(keymap.fmt(tr('Split loft: select the whole loft (surface mode) or two neighboring '
            'cross-sections, then {key:surface.split_loft}')))
        made = rebuild.loft_split(core, jobs)
        core.step()
        self._changed()
        self.notify(tr("Loft split: {0} new cross-section(s)").format(made))

    def set_surface_aid(self, oid, on):
        """Surface <-> helper surface (checkbox in the outliner): as a helper surface it is frozen – only a projection
        surface to draw on (like a helper plane, hidden with the drawing aids, hides nothing). One undo step
        (core/rebuild.helper_surface_set)."""
        self._set_aid([oid], on)

    def toggle_surface_aid(self):
        """Turn the selected surfaces into helper surfaces (or back, if all of them already are)."""
        core = self.scene.core
        chosen = [k for k in self.selection if read.kind(core, k) == "surface"]
        if not chosen:
            return self.notify(tr("Helper surface: first select surfaces"))
        self._set_aid(chosen, not all(model.helper_surface(read.find(core, k)[1]) for k in chosen))

    def _set_aid(self, ids, on):
        from ..core import rebuild
        core = self.scene.core
        done = rebuild.helper_surface_set(core, ids, on)
        if not done:
            return
        core.step()
        texts = {"frozen": tr("Helper surface – frozen, for drawing on only; move with double-click + gizmo"),
                 "no_shape": tr("Helper surface – frozen, for drawing on only; move with double-click + gizmo"),
                 "connected": tr("a surface with material again, on its lines"),
                 "fixed": tr("a surface with material again – keeps its shape (its lines no longer lie on it)")}
        if len(done) == 1:
            fid, how = next(iter(done.items()))
            self.notify(f"{read.name(core, fid)}: " + texts[how])
        else:
            self.notify(tr("{0} surface(s) ").format(len(done)) + (tr("are now helper surfaces (frozen, for drawing "
            "on only)")
                                                                  if on else tr("have their material back")))
        self._changed()

    def update_all(self):
        for vp in self.ws.viewports:
            vp.update()

    def colorize_surfaces(self, reset=False):
        """Draw mode F: tint the active surface (or all in the multi set) in the current color – Shift+F: back
        to the material as it is. Like painting it follows the surface, also on surfaces of the backdrop: it does not
        change the shape (Felix 30.11.)."""
        from ..core import hierarchy
        core = self.scene.core
        targets = [k for k in self._drawing_surfaces() if read.kind(core, k) == "surface"]
        if not targets:
            return self.notify(keymap.fmt(tr('Color: first select a surface to draw on (click), then '
            '{key:draw.colorize}')))
        if hierarchy.tint_set(core, targets, None if reset else self.ws.paint_color):
            core.step()
        names = ", ".join(read.name(core, k) for k in targets)
        self.notify(tr("{0}: color reset").format(names) if reset else tr("{0}: colored").format(names))
        self._changed()

    def do_surface(self):
        """F: the one surface command. From the selected lines (gaps closed by the gap rule) a curve surface is
        created; if its grid would fold (outline kinked inward: L, U shape, star …), a fill surface instead. Decided
        once on creation – afterwards the surface stays what it is. In point mode: _fill_points."""
        if self.select_mode and self.ws.component == "point" and self.point_selection:
            return self._fill_points()
        return self._surface_create("f")

    def do_patch(self):
        """Alt+F: curve surface – smooth, curved drawing surface from the selected border curves (Coons patch)."""
        return self._surface_create("curve")

    def do_fill(self):
        return self._surface_create("fill")

    def _selected_border_lines(self):
        """[(object id, line id)] of the chosen lines (after splitting chosen pieces), on the core."""
        core = self.scene.core
        return [(r[1], r[2]) for r in dict.fromkeys(self.edge_selection) if r[0] == "line"
                and read.kind(core, r[1]) == "lines" and core.objects[r[1]].geo.line(r[2]) is not None]

    def _surface_create(self, surf_kind):
        """F ("f"), Alt+F ("curve"), fill surface ("fill") via the core (core/surfaces.py): chosen lines into one object
                (foreign ones duplicated), gap rule, then the surface - ONE undo step; if it fails, nothing is left standing."""
        from ..core import surfaces as fk
        core = self.scene.core
        self._materialize_segments()  # (writes into the open step)
        selected = self._selected_border_lines()
        if not selected:
            core.discard()
            return self.notify(keymap.fmt(tr('Curve surface: first select the border curves (Edit, edges), then '
            '{key:surface.patch}')) if surf_kind == "curve"
                               else keymap.fmt(tr('Surface: first select lines (Edit, edges – double-click for a '
                               'loop), then {key:surface.fill}')))
        home, geo, lids, copies = fk.in_a_object(core, selected)
        geo, lids, bridges, connected = fk.gaps_closed(geo, lids, core.new_id)
        o = core.objects[home]
        report = self._gap_report(bridges, connected) + (
            tr(" – {0} line(s) from other objects duplicated (a surface hangs only on lines of its own object)").format(copies)
            if copies else "")
        new, text = [], ""
        if surf_kind in ("f", "curve"):
            hit = fk.curve_surface(geo, core.new_id(), fk.surfaces_name(core, tr("Curve surface")), lids)
            if hit is not None and (surf_kind == "curve" or not hit[1]):
                new, text = [hit[0]], tr("{0}: curve surface{1}").format(hit[0].name, report) if surf_kind == "f" else \
                    tr("{0}: smooth surface from {1} border curve(s){2}").format(hit[0].name, len(lids), report)
            elif surf_kind == "curve":
                core.discard()
                self._changed()
                return self.notify(tr("Curve surface: the selected curves don't form a closed outline"))
        if not new:
            loops = fk.outlines(geo, lids)
            if isinstance(loops, str):
                core.discard()
                self._changed()
                return self.status_changed.emit(
                    tr("Fill not possible: the selected lines branch (more than two lines at a point).")
                    if loops == "branched" else tr("Fill not possible: the selected lines don't enclose a surface."))
            names = []

            def name():
                assign = set(names)
                basis = fk.surfaces_name(core, tr("Surface"))
                k, n = basis, 0
                while k in assign:
                    n += 1
                    k = f"{basis}_{n}"
                names.append(k)
                return k
            new = fk.fill_surfaces(geo, loops, core.new_id, name)
            why = tr(" (outline kinked inward)") if surf_kind == "f" else ""
            text = tr("{0}: fill surface{1}{2}").format(", ".join(f.name for f in new), why, report)
        core.write(home, geo=geo, surfaces=o.surfaces + tuple(new))
        core.step()
        self.edge_selection = []
        self.selection = [f.id for f in new]
        self._changed()
        self.notify(text)
        return new[0].id

    def _gap_report(self, bridges, snapped):
        parts = ([tr("{0} gap(s) bridged with a line").format(bridges)] if bridges else []) + \
                ([tr("{0} point(s) connected").format(snapped)] if snapped else [])
        return (" – " + ", ".join(parts)) if parts else ""

    def new_stroke(self):
        """Space+B (right-click "New Stroke"): new, empty stroke object – from now on drawing goes into it. Lies in
        the group currently being worked in: in the selected null, otherwise in the null of the active stroke object."""
        from ..core import draw
        sc, core = self.scene, self.scene.core
        nulls = [i for i in self.selection if read.kind(core, i) == "null"]
        oid = draw.new_object(core, parent=nulls[0]) if len(nulls) == 1 else draw.new_object(core, active=sc.active_object)
        core.step()
        sc.active_object = oid
        self.selection = [oid]
        o = core.objects[oid]
        where = core.objects[o.parent].name if o.parent is not None else None
        self.notify(tr("New stroke object “{0}”{1} – drawing goes into it now").format(
            o.name, tr(" in “{0}”").format(where) if where else ""))
        self._changed()

    def import_mesh(self, path):
        """Load geometry into the core (core/nets.imported: one mesh per file, USD with several mesh prims as a
                hierarchy), select it and bring it into view - one undo step. Errors are raised as an exception (nothing
                written). -> id of the topmost object."""
        from ..core import hierarchy, nets
        core = self.scene.core
        top = nets.imported(core, path, lambda b: hierarchy.unique_name(core, b, "null"),
                               lambda b: hierarchy.unique_name(core, b, "mesh"))
        core.step()
        self.selection = [top]
        self._changed()
        self.focus(top)
        return top

    def delete_selection(self, hard=False, remove=False):
        """Del: delete selection – objects, surfaces, lines, sub-edges (core/delete.py). Point mode: dissolve points
        (the shape stays; two line ends become one line), Shift+Del: remove points (the line is re-run through),
        Ctrl+Del: delete points (adjacent pieces gone)."""
        if self.select_mode and self.ws.component == "point" and self.point_selection:
            return self.delete_points() if hard else self.remove_points() if remove else self.dissolve_points()
        return self._delete_selection()

    def delete_points(self):
        """Ctrl+Del in point mode: delete selected points (core/delete.points_deleted) – the pieces up to the
        neighboring points disappear; a curve or fill surface whose border ran through the point takes the outline that
        is still closed via its lines (core/rebuild.outline_after_delete), otherwise a straight line connects the
        neighboring points (with two pieces)."""
        from ..core import delete
        if not self.point_selection:
            return
        core = self.scene.core
        done, bridges, refused = delete.points_deleted(core, [(r[1], r[2], r[3]) for r in self.point_selection])
        core.step()
        self.point_selection = []
        self.ws.target_cache = (None, None)
        parts = [tr("{0} point(s) deleted").format(done)]
        if bridges:
            parts.append(tr("{0} bridge(s)").format(bridges))
        if refused:
            parts.append(tr("{0} not (not a point of a line)").format(refused))
        self.notify(", ".join(parts))
        self._changed()

    def remove_points(self):
        """Shift+Del in point mode: remove selected points – the line is re-run between the neighboring points
        (smooth); two line ends become one line in the process (core/delete.points_removed). Crossings and
        T-junctions stay (hint)."""
        from ..core import delete
        if not self.point_selection:
            return
        core = self.scene.core
        done, refused = delete.points_removed(core, [(r[1], r[2], r[3]) for r in self.point_selection])
        core.step()
        if not done:
            self.notify(keymap.fmt(tr("Crossings, T-junctions, open ends and the start of a closed line can't be removed – "
            '{key:edit.delete_points} deletes the point')))
            return
        self.point_selection = []
        self.ws.target_cache = (None, None)
        text = tr("{0} point(s) removed – the line runs through anew").format(done)
        if refused:
            text += tr("; {0} not (crossing/T-junction/open end)").format(refused)
        self.notify(text)
        self._changed()

    def dissolve_points(self):
        """Del in point mode: dissolve selected points – the lines keep their shape; where exactly two line ends meet,
        both become one line (core/delete.points_dissolved). Ends, crossings and T-junctions stay (hint)."""
        from ..core import delete
        core = self.scene.core
        done, merged, refused = delete.points_dissolved(core, [(r[1], r[2], r[3]) for r in self.point_selection])
        core.step()
        if not done:
            self.notify(keymap.fmt(tr("Crossings, T-junctions, open ends and the start of a closed line can't be dissolved – "
            '{key:edit.delete_points} deletes the point')))
            return
        self.point_selection = []
        self.ws.target_cache = (None, None)
        text = tr("{0} point(s) dissolved – the lines stay as they are").format(done)
        if merged:
            text += tr(", {0}× two lines joined into one").format(merged)
        if refused:
            text += tr("; {0} not (crossing/T-junction/open end)").format(refused)
        self.notify(text)
        self._changed()

    def _delete_selection(self):
        """Del: delete selected objects (drawing surfaces: lines on them stay), surfaces, lines and sub-edges."""
        ids = list(self.selection)
        if not self.select_mode:  # draw mode does not show selected surfaces/planes: then do not delete them either
            ids = [k for k in ids if read.kind(self.scene.core, k) == "lines"]
        self._delete(ids, [(r[1], r[2]) for r in self.edge_selection],
                      [(r[1], r[2], r[3], r[4]) for r in self.seg_selection])

    def delete_objects(self, ids):
        """Outliner: delete objects (a null with everything below it, stroke objects with their lines)."""
        self._delete([k for k in ids if not self._flip_locked(k)])

    def clear_all_curves(self):
        """Context menu "delete all lines": every line and painting stroke of the scene – the line objects stay;
        surfaces and notes follow as with any deleted line (core/delete.deleted). One undo step."""
        core = self.scene.core
        self._delete([], lines=[(o.id, t.id) for o in read.line_objects(core) for t in (*o.geo.lines, *o.paint)])

    def _delete(self, ids, lines=(), pieces=()):
        """Delete on the core (core/delete.deleted): objects (a null takes along what stands under it), surfaces
                (the lines on them stay), lines, paint strokes and partial pieces - with everything that follows from it, as ONE
                undo step. The fixed drawing planes stay."""
        from ..core import delete
        core = self.scene.core
        surfaces, objects = [], []
        for k in ids:
            hit = read.find(core, k)
            if hit is None:
                continue
            o, fl = hit
            if fl is not None:
                surfaces.append((o.id, fl.id))
            elif o.kind in ("lines", "mesh", "null") or (o.kind == "plane" and not o.settings.get("preset")):
                objects.append(o.id)
        if not (objects or surfaces or lines or pieces):
            return
        report = delete.deleted(core, objects, surfaces, lines, pieces)
        core.step()
        self.selection, self.edge_selection, self.point_selection, self.seg_selection = [], [], [], []
        self.ws.selection_pivot = None
        self.ws.target_cache = (None, None)
        self._changed()
        return report

    def rename(self, obj_id, name):
        """Rename an object or a surface (outliner) – one undo step, written to the core (core/hierarchy.py).
        Flipbook drawings outside timing keep their name."""
        from ..core import hierarchy
        if self._flip_locked(obj_id):
            return
        core = self.scene.core
        if hierarchy.renamed(core, obj_id, name):
            core.step()
        self._changed()  # (also unchanged: the outliner shows the name of the core again)

    def activate_preset(self, index):
        """1/2/3: draw on the fixed plane number index (multi mode: it joins or leaves the set). handling of the
        session – no undo step."""
        sc = self.scene
        id = [e.id for e in read.planes(sc.core) if e.preset][index]
        if self.multi_mode:
            return self._toggle_multi(id)
        sc.active_plane, sc.active_surface = id, None
        self.selection = []
        self._changed()

    def activate_last_custom(self):
        """4: draw on the own plane used last (it is selected then). handling of the session – no undo step."""
        sc = self.scene
        id = sc.last_plane
        if id is None:
            self.status_changed.emit(keymap.fmt(tr('No own plane yet – create one with {key:view.new_plane} or '
            'right-click → New Plane.')))
            return
        sc.active_plane, sc.active_surface, sc.last_plane = id, None, id
        self.selection = [id]
        self._changed()
