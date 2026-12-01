"""Cleanup: weld, fuse, connect crossings - on the core (core/cleanup.py, core/move.welded)."""
from .common import *  # noqa: F401,F403
from ..i18n import tr
from ..core import read


class CleanupMixin:
    # --- Weld (Ctrl + Shift + F) and cleanup (Ctrl + F) ---
    def cleanup(self):
        """Ctrl + F: first weld (close gaps, snap ends), then fuse."""
        self.weld(then_fuse=True)

    def _cleanup_range(self):
        """What the cleanup acts on, in ids of the core -> {object id: (lines in range, visible lines)}
                and the chosen points {object id: [(line id, location)]} or None.
                Range: the selection (whole objects, edges, partial edges, lines of chosen points), with "Global" everything.
                Chosen points count on their own if nothing else is chosen: then the cleanup acts exactly at them
                (and at the ends that share a point with them) - the other ends of their lines stay as they are."""
        core = self.scene.core
        all_items = self.ws.cleanup_global
        lines = {}
        if not all_items:
            for oid in self.selection:
                o = core.objects.get(oid)
                if o is not None and o.kind == "lines":
                    lines.setdefault(oid, set()).update(ln.id for ln in o.geo.lines)
            for r in list(self.edge_selection) + list(self.point_selection) + list(self.seg_selection):
                o = core.objects.get(r[1])
                if o is not None and o.kind == "lines" and o.geo.line(r[2]) is not None:
                    lines.setdefault(r[1], set()).add(r[2])
        range = {}
        for o in core.objects.values():
            if o.kind != "lines" or not o.visible or (not all_items and o.id not in lines):
                continue
            visible = {ln.id for ln in o.geo.lines if not ln.data.get("hidden")}
            range[o.id] = ((visible if all_items else lines[o.id] & visible), visible)
        points = None
        if not all_items and self.point_selection and not self.selection and not self.edge_selection and not self.seg_selection:
            points = {}
            for r in self.point_selection:
                o = core.objects.get(r[1])
                if o is not None and o.kind == "lines" and o.geo.line(r[2]) is not None and r[3] < len(o.geo.line(r[2]).idx):
                    points.setdefault(r[1], []).append((r[2], r[3]))
        return range, points

    def weld(self, then_fuse=False):
        """Weld (Ctrl+Shift+F) and cleanup (Ctrl+F: fuse afterwards) on the core - per line object
                on its own (object islands), one undo step, in the range of the selection (_cleanup_range):
                  1. chosen points that are closer in space than the reach (ws.cleanup_dist) become ONE
                     point each - all pulled to their middle as when dragging in point mode (core/move.welded). Points
                     of ONE line: only its two ends (the line closes) - joining two corners of the same line
                     would fold the piece in between;
                  2. close gaps: line ends close together become one point (cleanup.ends_welded);
                  3. loose ends near a line land exactly on it, T-junction (cleanup.ends_on_lines);
                  4. with then_fuse: lines that continue without a kink become one (cleanup.merged)."""
        from ..core import cleanup, move
        from ..core.tool import TOL, node as node_ids
        core = self.scene.core
        tol = self.ws.cleanup_dist
        range, points = self._cleanup_range()
        moved = merged = 0
        choice = []
        for oid, (lines, visible) in range.items():
            o = core.objects[oid]
            geo, surfaces, transform = o.geo, o.surfaces, o.transform
            selected = (points or {}).get(oid, []) if points is not None else None
            locations_selected = np.array([transform.world(geo.P[int(geo.line(lid).idx[k])]) for lid, k in selected or ()]).reshape(-1, 3)
            done = []  # world locations where 1. has already welded
            if selected and len(selected) > 1:
                locations = geo.P[[int(geo.line(lid).idx[k]) for lid, k in selected]]
                nodes = fill.cluster_endpoints(transform.world(locations), tol)
                for node in dict.fromkeys(nodes):
                    group = [(lid, p) for (lid, _k), p, n in zip(selected, locations, nodes) if n == node]

                    def position(lid, p):  # (earlier groups may have moved places of this line: go by the location)
                        ln = geo.line(lid)
                        pts = geo.points(ln)
                        return min(node_ids(ln), key=lambda j: np.linalg.norm(pts[j] - p))

                    now = list(dict.fromkeys((lid, position(lid, p)) for lid, p in group))
                    if len({int(geo.line(lid).idx[k]) for lid, k in now}) < 2:
                        continue  # already a point
                    if len({lid for lid, _ in now}) == 1:
                        ln = geo.line(now[0][0])
                        if {k for _, k in now} != {0, len(ln.idx) - 1}:
                            continue
                    target = np.mean([geo.P[int(geo.line(lid).idx[k])] for lid, k in now], axis=0)
                    try:
                        geo = move.welded(geo, now, location=target, mode=self.ws.knot_mode)
                    except ValueError:  # a line would collapse onto a point
                        continue
                    moved += len(now) - 1
                    done.append(transform.world(target))
                    lid = now[0][0]
                    choice.append(("pt", oid, lid, position(lid, target)))

            def in_range(lid, k, p):
                if lid not in lines:
                    return False
                if selected is None:
                    return True
                near = lambda locations: len(locations) and np.linalg.norm(np.asarray(locations) - p, axis=1).min() < TOL
                return bool(near(locations_selected)) and not near(done)

            geo, n = cleanup.ends_welded(geo, transform, tol, in_range, visible)
            moved += n
            geo, n = cleanup.ends_on_lines(geo, transform, tol, in_range, visible)
            moved += n
            if then_fuse:
                geo, surfaces, n = cleanup.merged(geo, surfaces, transform, tol, in_range, self._measure_path,
                                                           FUSE_MAX_DEG, locations_selected if selected is not None else None,
                                                           visible)
                merged += n
            if geo is not o.geo or surfaces is not o.surfaces:
                core.write(oid, geo=geo, surfaces=surfaces)
        core.step()
        if choice:
            self.ws.selection_pivot = None
            self.ws.target_cache = (None, None)
            self.point_selection = choice
        self._changed()
        parts = [tr("{0} end(s) welded").format(moved)] + (
            [tr("{0} spot(s) merged").format(merged)] if then_fuse else [])
        self.status_changed.emit(tr("Clean up: ") + ", ".join(parts) if (moved or merged) else
                                 tr("Clean up: nothing to weld") + (tr(" or merge") if then_fuse else ""))

    def _measure_path(self, location):
        """Distance over which fuse measures the direction at the line end: FUSE_MEASURE_PX at the depth of the location."""
        depth = (np.asarray(location, float) - self.cam.eye) @ -self.cam.back
        return FUSE_MEASURE_PX * float(self._world_per_px(depth))

    def fuse_lines(self):
        """Fuse on its own (menu): line ends that are closer in space than ws.cleanup_dist, where
                nothing else ends and where the line continues without a kink (below FUSE_MAX_DEG), become ONE line.
                Only within a line object, in the range of the selection; chosen points: only at them."""
        from ..core import cleanup
        core = self.scene.core
        range, points = self._cleanup_range()
        made = 0
        for oid, (lines, visible) in range.items():
            o = core.objects[oid]
            positions = None
            if points is not None:
                positions = np.array([o.transform.world(o.geo.P[int(o.geo.line(lid).idx[k])]) for lid, k in points.get(oid, ())]).reshape(-1, 3)
            geo, surfaces, n = cleanup.merged(o.geo, o.surfaces, o.transform, self.ws.cleanup_dist,
                                                       lambda lid, k, p: lid in lines, self._measure_path, FUSE_MAX_DEG,
                                                       positions, visible)
            if n:
                core.write(oid, geo=geo, surfaces=surfaces)
                made += n
        core.step()
        if made:
            self._changed()
        self.status_changed.emit(tr("Fuse: {0} spot(s) joined.").format(made) if made else
                                 tr("Fuse: no line ends found that can be joined."))
        return made

    def connect_crossings(self):
        """Cleanup "Crossings": the connection rule of drawing applied to existing lines (selection, with "Global"
                all) - loose ends close to points and lines are connected, and where they cross other visible lines of the same
                object in space, common points arise (also across drawing surfaces, after moving,
                extruding, mirroring ...). When drawing, this happens by itself for new strokes."""
        from ..core import cleanup
        core = self.scene.core
        range, _points = self._cleanup_range()
        ends = made = 0
        for oid, (lines, visible) in range.items():
            o = core.objects[oid]
            transform = o.transform

            def reach(p, transform=transform):
                w = transform.world(p)
                wpp = float(self._world_per_px(float((w - self.cam.eye) @ -self.cam.back))) / transform.size
                return end_snap_px() * wpp, SNAP_PX * wpp

            def mirror(p, transform=transform):
                if not self.ws.magnet:
                    return None
                q = self._mirror_snap_at(transform.world(p))
                return transform.local(q) if q is not None else None

            geo, e, k = cleanup.crossings_connected(o.geo, [ln.id for ln in o.geo.lines if ln.id in lines],
                                                        reach if self.ws.magnet else (lambda p: (0.0, 0.0)),
                                                        visible, mirror)
            if geo is not o.geo:
                core.write(oid, geo=geo)
            ends, made = ends + e, made + k
        core.step()
        self.notify(tr("Cleanup: {0} end(s) and {1} crossing(s) connected").format(ends, made) if made or ends
                    else tr("Cleanup: nothing to connect"))
        self._changed()
        return made + ends

    def set_cleanup_global(self, on):
        self.ws.cleanup_global = bool(on)
        self.toggles_changed.emit()
        self.notify(tr("Cleanup: now acts on EVERYTHING") if on else tr("Cleanup: acts on the selection only"))

    def run_cleanup(self, what):
        """Apply a function from the cleanup menu to the selection (or with "Global" to everything)."""
        range, _points = self._cleanup_range()
        nothing = not range and not any(read.kind(self.scene.core, k) == "surface" for k in self.selection)
        if nothing and not self.ws.cleanup_global:
            return self.notify(tr("Cleanup: nothing selected – check “Global” to clean up everything"))
        if what == "all":
            return self.cleanup()
        if what == "weld":
            return self.weld()
        if what == "fuse":
            return self.fuse_lines()
        if what == "crossings":
            return self.connect_crossings()
        from ..core import cleanup, delete, tool as wz
        core = self.scene.core
        size = cleanup.scene_size(core)
        if what == "empty":
            # empty line objects: the chosen ones, without a selection all
            selected = [oid for oid in self.selection if oid in core.objects]
            empty = [o.id for o in core.objects.values() if o.kind == "lines" and (not selected or o.id in selected)
                    and not o.geo.lines and not o.paint and not o.surfaces]
            n = len(delete.deleted(core, objects=empty)["objects"]) if empty else 0
            text = tr("empty object(s) deleted")
        elif what in ("dissolve", "straighten"):
            n = 0
            for oid, (lines, _visible) in range.items():
                o = core.objects[oid]
                row = [ln.id for ln in o.geo.lines if ln.id in lines]
                geo, k = (cleanup.pasted_dissolved(o.geo, o.transform, row) if what == "dissolve"
                          else cleanup.straightened(o.geo, row))
                if k:
                    core.write(oid, geo=geo)
                    n += k
            text = tr("inserted point(s) dissolved") if what == "dissolve" else tr("piece(s) straightened")
        elif what in ("tiny", "duplicates"):
            gone = []
            for oid, (lines, _visible) in range.items():
                o = core.objects[oid]
                row = [ln.id for ln in o.geo.lines if ln.id in lines]
                if what == "tiny":
                    gone += [(oid, lid) for lid in cleanup.tiny(o.geo, o.transform, row, cleanup.TINY_REL * size)]
                    continue
                pairs = cleanup.double(o.geo, o.surfaces, row, 1e-4 * max(size, 1e-9) / o.transform.size)
                if pairs:  # name surfaces by the one that stays instead of the duplicate
                    core.write(oid, surfaces=wz.surfaces_with_replacement(o.surfaces, {d: (b,) for d, b in pairs.items()}))
                    gone += [(oid, d) for d in pairs]
            n = delete.deleted(core, lines=gone)["lines"] if gone else 0
            text = tr("tiny line(s) deleted") if what == "tiny" else tr("duplicate line(s) removed")
        else:  # "relink": the chosen surfaces (also those of chosen line objects), with "Global" all
            from ..core import rebuild
            if self.ws.cleanup_global:
                targets = [fl.id for o in read.line_objects(core) for fl in o.surfaces]
            else:
                targets = [k for k in self.selection if read.kind(core, k) == "surface"]
                targets += [fl.id for k in self.selection if k in core.objects for fl in core.objects[k].surfaces]
            n = len(rebuild.new_linked(core, targets))
            text = tr("surface(s) relinked")
        core.step()
        self.notify(tr("Cleanup: {0} {1}").format(n, text) if n else tr("Cleanup: nothing to do"))
        self._changed()
