"""Eraser."""
from .common import *  # noqa: F401,F403
from ..i18n import tr
from ..core import read, model


_NORMAL_TREES = {}  # id(net points) -> (points, KD tree of the triangle centers, normals of the usable triangles)


def _normal_tree(mesh):
    """(KD tree, normals) of the triangles with direction of a net – remembered as long as the net stays the same."""
    from scipy.spatial import cKDTree
    hit = _NORMAL_TREES.get(id(mesh[0]))
    if hit is not None and hit[0] is mesh[0]:
        return hit[1], hit[2]
    v, t = np.asarray(mesh[0], float), np.asarray(mesh[1])
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    n = np.cross(b - a, c - a)
    size = np.linalg.norm(n, axis=1)
    ok = np.flatnonzero(size > 1e-9 * max(float(size.max()), 1e-18)) if len(size) else np.zeros(0, int)
    normals = n[ok] / size[ok, None]
    tree = cKDTree((a[ok] + b[ok] + c[ok]) / 3) if len(ok) else None
    if len(_NORMAL_TREES) > 4096:
        for k in list(_NORMAL_TREES)[:2048]:
            del _NORMAL_TREES[k]
    _NORMAL_TREES[id(mesh[0])] = (mesh[0], tree, normals)
    return tree, normals


class _Block:
    """What the eraser looks at in one line object during a drag (EraserMixin._erase_pool): its shown lines and
    painting strokes in the order of _shown_lines, per part its box relative to the object (remembered by the identity
    of the part, as long as net, surfaces and settings of the object are the same) and the bounding spheres in the
    world."""
    __slots__ = ("o", "geo", "surfaces", "settings", "transform", "visible", "parent", "rows", "items", "paint",
                 "center", "radius")


class _Pool:
    """The parts the eraser looks at, in the order of _shown_lines: blocks per line object, strung together."""
    __slots__ = ("key", "rev", "hidden", "blocks", "order", "items", "paint", "owners", "counts", "edit", "center",
                 "radius")


def _local_box(o, t):
    """(lowest, highest point relative to the object, widest width) of a line or painting stroke - derived at it."""
    lp = read.local(o, t)
    return model.derived(t, "radierer.rahmen", (lp, t.width),
                         lambda: (lp.min(axis=0), lp.max(axis=0), float(np.max(t.width)) if len(t.width) else 0.0))


class EraserMixin:
    VERIFY_POOL = False  # tests: the parts the eraser looks at (kept per drag) are those it would gather now

    def _erase_block(self, o, hidden, old):
        """The block of the line object o (see _Block); old: its block from before (parts that are the same objects
        on the same net, surfaces and settings keep their box). None: the object shows nothing to erase."""
        if o.kind != "lines" or o.id in hidden:
            return None
        lv = self.ws.layers_visible
        timing = bool(self.ws.timing_mode)
        same = old is not None and old.geo is o.geo and old.surfaces is o.surfaces and old.settings is o.settings
        b = _Block()
        b.o, b.geo, b.surfaces, b.settings, b.transform = o, o.geo, o.surfaces, o.settings, o.transform
        b.visible, b.parent, b.rows = o.visible, o.parent, {}
        items, boxes, paint = [], [], []

        def take(t, is_paint):
            hit = old.rows.get(id(t)) if same else None
            if hit is None or hit[0] is not t:
                shown = (read.image(t) is not None) == timing and (not is_paint or self._curve_shown(o, t, hidden))
                hit = (t, _local_box(o, t) if shown else None)
            b.rows[id(t)] = hit
            if hit[1] is not None:
                items.append((o, t))
                boxes.append(hit[1])
                paint.append(is_paint)

        for ln in o.geo.lines:
            d = ln.data
            if lv["brush" if d.get("style") == "brush" else "lines"] and not d.get("hidden"):
                take(ln, False)
        if o.paint and lv["paint"] and not o.settings.get("paint_hidden"):
            for st in o.paint:
                take(st, True)
        n = len(items)
        b.items, b.paint = items, np.array(paint, bool)
        lo = np.array([x[0] for x in boxes], float).reshape(n, 3)
        hi = np.array([x[1] for x in boxes], float).reshape(n, 3)
        wmax = np.array([x[2] for x in boxes], float)
        # (the same steps as _erase_near: the sphere around the box, placed with the transform of the object)
        center = (lo + hi) / 2
        radius = np.linalg.norm(hi - lo, axis=1) / 2 + wmax / 2
        if n and o.transform is not model.ONE:
            center = o.transform.world(center)
            radius = radius * model.derived(o.transform, "streckung", (o.transform,),
                                            lambda: float(np.linalg.norm(o.transform.a, 2)))
        b.center, b.radius = center, radius
        return b

    def _erase_pool(self):
        """What the eraser looks at -> _Pool: the shown lines and painting strokes (_shown_lines, timing: only the
        flipbook) - kept from mouse movement to mouse movement: what the core names as changed since (the eraser's own
        writes: the objects it cut) gets its block anew, and there only the parts that are new (the pieces of a cut
        stroke). Before, every movement gathered all lines and painting strokes of the scene and their spheres anew
        (harbor: ~9,000, ~20 ms per movement)."""
        core = self.scene.core
        lv = self.ws.layers_visible
        key = (core, bool(self.ws.timing_mode), tuple(sorted(lv.items())))
        pool = self.__dict__.get("_erase_pool_memo")
        # timing: what is shown of the flipbook hangs on the frame and the planes (copies, empty drawings) - gathered
        # anew on every movement, as before (the flipbook is small)
        if pool is None or pool.key != key or self.ws.timing_mode:
            pool = _Pool()
            pool.key, pool.rev, pool.hidden, pool.blocks, pool.order = key, None, None, {}, None
        if pool.rev == core.rev and not self.VERIFY_POOL:
            return pool
        if pool.rev is None:
            changed, gone, new_order = None, (), True
        else:
            objs, gone = core.changed_since(pool.rev)
            changed = {o.id: o for o in objs}
            new_order = bool(gone) or any(i not in pool.blocks for i in changed)
            # what is hidden depends on visibility, parents and surfaces: only then gathered anew
            if any(o.kind != "lines" or (b := pool.blocks.get(o.id)) is None or b.visible != o.visible
                   or b.parent != o.parent or b.surfaces is not o.surfaces for o in objs):
                pool.hidden = None
        hidden = pool.hidden
        if hidden is None:
            hidden = pool.hidden = self._hidden_ids()
            if pool.rev is not None:  # another set of hidden ones: every block anew (boxes stay remembered)
                changed = {o.id: o for o in core.objects.values() if o.kind == "lines"}
                new_order = True
        if new_order:
            pool.order = [o.id for o in core.objects.values() if o.kind == "lines"]
        for oid in pool.order if changed is None else changed:
            o = core.objects.get(oid)
            b = self._erase_block(o, hidden, pool.blocks.get(oid)) if o is not None else None
            if b is None:
                pool.blocks.pop(oid, None)
            else:
                pool.blocks[oid] = b
        for oid in gone:
            pool.blocks.pop(oid, None)
        blocks = [pool.blocks[i] for i in pool.order if i in pool.blocks]
        pool.items = [x for b in blocks for x in b.items]
        pool.paint = np.concatenate([b.paint for b in blocks]) if blocks else np.zeros(0, bool)
        pool.center = np.concatenate([b.center for b in blocks]) if blocks else np.zeros((0, 3))
        pool.radius = np.concatenate([b.radius for b in blocks]) if blocks else np.zeros(0)
        pool.owners = [b.o.id for b in blocks]
        pool.counts = np.array([len(b.items) for b in blocks], np.int64)
        pool.edit = None
        pool.rev = core.rev
        self._erase_pool_memo = pool
        if self.VERIFY_POOL:
            fresh = [(o, t) for o, t in self._shown_lines(include_paint=True)
                     if (read.image(t) is not None) == bool(self.ws.timing_mode)]
            assert len(fresh) == len(pool.items) and all(a[0] is b[0] and a[1] is b[1] for a, b in zip(fresh, pool.items)), \
                "the parts the eraser keeps are not those it would gather now"
            if fresh:
                lo, hi, w = (np.array(x) for x in zip(*(_local_box(o, t) for o, t in fresh)))
                c, r = (lo + hi) / 2, np.linalg.norm(hi - lo, axis=1) / 2 + w / 2
                for k, (o, t) in enumerate(fresh):
                    if o.transform is not model.ONE:
                        c[k] = o.transform.world(c[k][None])[0]
                        r[k] *= float(np.linalg.norm(o.transform.a, 2))
                assert np.allclose(c, pool.center) and np.allclose(r, pool.radius), "kept spheres of the eraser are stale"
        return pool

    @staticmethod
    def _surface_normals_at(mesh, points, fallback):
        """Normal of a surface - its net mesh = (points, triangles) - at each point (triangle with the nearest
        centroid), in the coordinates of the net – all points in one go via a KD tree of the triangle centers,
        remembered per net (before: point by point in Python: painting that follows a surface was slow when dragging
        – harbor test 09.11.). fallback: what comes back where the net gives no normals."""
        if mesh is None or not len(mesh[1]):
            return fallback
        pts = np.asarray(points, float).reshape(-1, 3)
        if not len(pts):
            return fallback
        tree, normals = _normal_tree(mesh)
        if tree is None:
            return fallback
        _d, idx = tree.query(pts)
        return normals[idx].astype(fallback.dtype if hasattr(fallback, "dtype") else float)

    def _erase_reach(self, pos, r, also=()):
        """The eraser does not erase through the whole space: only within a sphere around the frontmost hit under
        the eraser circle (line, surface or mesh), radius = the circle at that depth.
        Each step searches for the hit anew (the eraser stays on what you see); between two
        steps the connection of both spheres applies. No hit: the depth of the last one stays valid.
        also: points the eraser circle currently hits (lines and painting, with their stroke width) – they too
        can be the frontmost hit. Without them painting never counted: if it lay on a plane above the terrain
        (planes do not occlude), the depth of the terrain behind it applied, and the eraser could not reach it
        (harbor test 10.11.).
        Returns a check function (3D points -> allowed) or None as long as there never was a hit."""
        eye, view = self.cam.eye, -self.cam.back
        best = None

        def consider(point):
            nonlocal best
            depth = (point - eye) @ view
            if depth > NEAR and (best is None or depth < best[0]):
                best = (depth, np.asarray(point, float))

        _, hit, _ = self._mesh_under(pos)  # drawing surfaces and meshes (planes do not occlude)
        if hit is not None:
            consider(hit)
        from ..core import selection
        bl = self._cam_projection()
        for cand in selection.lines_near(self._vis(), bl, pos.x(), pos.y(), r):
            consider(selection.hit_from(bl, cand, pos.x(), pos.y()).point)
        for point in also:
            consider(point)
        anchor = best[1] if best is not None else self._erase_last
        if anchor is None:
            return None
        prev = self._erase_last if self._erase_last is not None else anchor
        self._erase_last = anchor
        radius = r * float(self._world_per_px(max((anchor - eye) @ view, NEAR)))

        def inside(points):
            ab = anchor - prev
            t = np.clip(((points - prev) @ ab) / max(ab @ ab, 1e-18), 0, 1)
            return np.linalg.norm(prev + t[:, None] * ab - points, axis=1) <= radius
        return inside

    @staticmethod
    def _erase_filter_for(mods):
        """Eraser: Ctrl = lines only (no painting), otherwise both; Ctrl+Shift: delete whole lines."""
        if mods & Qt.ControlModifier and not mods & Qt.ShiftModifier:
            return "lines"
        return None

    @property
    def erase_mode(self):
        """Eraser: tool of drawing mode (D on; A back to the pen)."""
        return not self.select_mode and not self.notes_mode and self.ws.draw_tool == "eraser"

    @erase_mode.setter
    def erase_mode(self, on):
        if on and self.ws.draw_tool != "eraser":
            self.ws.last_draw_tool = self.ws.draw_tool
            self.ws.draw_tool = "eraser"
        elif not on and self.ws.draw_tool == "eraser":
            self.ws.draw_tool = self.ws.last_draw_tool

    def _erase_near(self, lines, a, b, r):
        """Preselection for the eraser: only lines [(line object, line or painting stroke)] whose bounding sphere
        (including stroke width) can reach the path a-b of the eraser on screen – all checked at once. Before, on
        every mouse move every line of the scene was projected individually (harbor 10.11.: 3,800 lines, 0.4 s per
        move). When in doubt a line stays in. The extent of a line is derived at it (relative to its object: the same
        as long as its points are) and placed with the transform of its object."""
        if len(lines) < 32:
            return lines
        n = len(lines)
        lo, hi, wmax = np.empty((n, 3)), np.empty((n, 3)), np.empty(n)
        for k, (o, t) in enumerate(lines):
            lp = read.local(o, t)
            lo[k], hi[k], wmax[k] = model.derived(
                t, "radierer.rahmen", (lp, t.width),
                lambda lp=lp, t=t: (lp.min(axis=0), lp.max(axis=0), float(np.max(t.width)) if len(t.width) else 0.0))
        center = (lo + hi) / 2
        radius = np.linalg.norm(hi - lo, axis=1) / 2 + wmax / 2
        start = 0
        while start < n:  # into the world, per object (the lines of an object stand together)
            o, end = lines[start][0], start + 1
            while end < n and lines[end][0] is o:
                end += 1
            if o.transform is not model.ONE:
                center[start:end] = o.transform.world(center[start:end])
                radius[start:end] *= model.derived(o.transform, "streckung", (o.transform,),
                                                       lambda o=o: float(np.linalg.norm(o.transform.a, 2)))
            start = end
        screen, ok = self.project(center)
        depth = (center - self.cam.eye) @ -self.cam.back
        front = depth - radius  # the nearest point of the sphere: there it is largest on screen
        sure = ok & (front > NEAR) & np.all(np.isfinite(screen), axis=1)
        px = np.where(sure, radius / np.maximum(self._world_per_px(np.maximum(front, NEAR)), 1e-30), np.inf)
        dist = _capsule_dist(np.nan_to_num(screen, nan=0.0), a, b)
        keep = ~sure | (dist <= r + px + 2.0)
        return [lines[k] for k in np.flatnonzero(keep)]

    def _erase_near_pool(self, pool, take, a, b, r):
        """Like _erase_near, on the kept spheres of the pool: indices of the parts (take: which ones count) whose
        sphere can reach the path a-b of the eraser - in the order of the pool. Below 32 parts all of them (as
        _erase_near)."""
        idx = np.flatnonzero(take)
        if len(idx) < 32:
            return idx
        center, radius = pool.center[idx], pool.radius[idx]
        screen, ok = self.project(center)
        depth = (center - self.cam.eye) @ -self.cam.back
        front = depth - radius
        sure = ok & (front > NEAR) & np.all(np.isfinite(screen), axis=1)
        px = np.where(sure, radius / np.maximum(self._world_per_px(np.maximum(front, NEAR)), 1e-30), np.inf)
        dist = _capsule_dist(np.nan_to_num(screen, nan=0.0), a, b)
        return idx[~sure | (dist <= r + px + 2.0)]

    def _erase_samples(self, o, part, a, b, r):
        """Check points of a line or painting stroke (part of the line object o) for the eraser path a-b: line pieces
        within reach are subdivided to pixel precision. Returns (points, widths, original, hit, screen, place) or None
        – points in the world; place: where each check point lies on the line (3.25: a quarter of the way from point
        3 to point 4)."""
        pts, wid = o.transform.world(read.local(o, part)), read.widths(o, part)
        screen, ok = self.project(pts)
        if not ok.any():
            return None
        screen = np.nan_to_num(screen, nan=1e9)
        depth = (pts - self.cam.eye) @ -self.cam.back
        reach = r + wid / self._world_per_px(depth) / 2  # stroke width counts too
        d = _capsule_dist(screen, a, b)
        seg_len = np.linalg.norm(np.diff(screen, axis=0), axis=1)
        near = (np.minimum(d[:-1], d[1:]) - seg_len < np.maximum(reach[:-1], reach[1:])) & ok[:-1] & ok[1:]
        if not near.any():
            return None
        P, W, O, Q = [], [], [], []
        for i in range(len(pts) - 1):
            n = int(min(max(math.ceil(seg_len[i] / ERASE_SAMPLE_PX), 1), ERASE_MAX_SAMPLES)) if near[i] else 1
            t = np.arange(n) / n
            P.append(pts[i] + t[:, None] * (pts[i + 1] - pts[i]))
            W.append(wid[i] + t * (wid[i + 1] - wid[i]))
            O.append(t == 0)
            Q.append(i + t)
        P, W, O = np.vstack(P + [pts[-1:]]), np.concatenate(W + [wid[-1:]]), np.concatenate(O + [[True]])
        Q = np.concatenate(Q + [[len(pts) - 1.0]])
        s, sok = self.project(P)
        s = np.nan_to_num(s, nan=1e9)
        sdepth = (P - self.cam.eye) @ -self.cam.back
        hit = sok & (_capsule_dist(s, a, b) < r + W / self._world_per_px(sdepth) / 2)
        return (P, W, O, hit, s, Q) if hit.any() else None

    def _erase_occlusion(self, candidates):
        """Release hit points behind meshes/surfaces again (only what is visible gets erased)."""
        # (candidates: (line object, line, points, widths, original, hit, screen, place))
        idx = [(k, j) for k, c in enumerate(candidates) for j in np.flatnonzero(c[5])]
        positions = [QPointF(*candidates[k][6][j]) for k, j in idx]
        for (k, j), pos, (mesh, _, m_dist) in zip(idx, positions, self._mesh_samples(positions)):
            if mesh is None:
                continue
            origin, d = self.ray(pos)
            point, width = candidates[k][2][j], candidates[k][3][j]
            if m_dist < (point - origin) @ d - (OCCLUDE_TOL * self.cam.dist + width):
                candidates[k][5][j] = False

    @staticmethod
    def _erase_runs(P, hit, O, Q):
        """What remains of a line: the pieces not hit, each as the places of its points on the old line
        (core/painting.erased_*). The original points are kept plus the new ends at the cut points."""
        runs, start = [], None
        for i in range(len(P) + 1):
            if i < len(P) and not hit[i]:
                if start is None:
                    start = i
            elif start is not None:
                keep = [j for j in range(start, i) if O[j] or j in (start, i - 1)]
                if len(keep) >= 2 and np.linalg.norm(np.diff(P[keep], axis=0), axis=1).sum() > 1e-9:
                    runs.append(Q[keep].copy())
                start = None
        return runs

    def _erase(self, p0, p1):
        """Drag the eraser from p0 to p1 (screen): cut the hit lines of the stroke objects
        (Shift when starting: delete whole). Drawing surfaces stay
        untouched; lines behind meshes/surfaces only in X-ray mode."""
        a, b = np.array([p0.x(), p0.y()]), np.array([p1.x(), p1.y()])
        r = self.eraser_px / 2
        p = self._current_pressure()  # tablet: the pressure scales the eraser circle like the pen width
        if p is not None:
            r *= float(self._pressure_factor(p, "eraser"))
        candidates = []  # (line object, line or painting stroke, points, widths, original, hit, screen, place)
        # the shown lines and painting strokes (timing erases only flipbook, otherwise never) - kept per drag
        pool = self._erase_pool()
        lines = ~pool.paint if self._erase_filter == "lines" else np.ones(len(pool.items), bool)  # Ctrl: lines only
        # Backdrop: it erases lines only in edited objects (empty = all); painting everywhere - it follows the surface
        # it lies on and does not change the shape (Felix 30 Nov). Shots/flipbook stay free.
        editing = None if self.ws.timing_mode else self._active_strokes()
        backdrop = None
        if editing:
            if pool.edit is None or pool.edit[0] != editing:  # (per object, not per part)
                pool.edit = (editing, np.repeat(np.array([i in editing for i in pool.owners], bool), pool.counts))
            backdrop = lines & ~pool.edit[1] & ~pool.paint
            lines = lines & (pool.edit[1] | pool.paint)
        for k in self._erase_near_pool(pool, lines, a, b, r):
            o, t = pool.items[k]
            samples = self._erase_samples(o, t, a, b, r)
            if samples is not None:
                candidates.append((o, t, *samples))
        if self.VERIFY_POOL:  # tests: the same lines and painting strokes as gathered the old way, every movement
            old = [(o, t) for o, t in self._shown_lines(include_paint=True)
                   if (read.image(t) is not None) == bool(self.ws.timing_mode)
                   and not (read.is_paint(t) and self._erase_filter == "lines")]
            if editing:
                old = [x for x in old if x[0].id in editing or read.is_paint(x[1])]
            old = [(o, t) for o, t in self._erase_near(old, a, b, r) if self._erase_samples(o, t, a, b, r) is not None]
            assert len(old) == len(candidates) and all(x[0] is c[0] and x[1] is c[1] for x, c in zip(old, candidates)),                 "the eraser hits other lines than gathered the old way"
        if not candidates and backdrop is not None and backdrop.any() and not getattr(self, "_erase_warned", False):
            # hit nothing of its own, but backdrop under the eraser: say once per drag why nothing happens
            if any(self._erase_samples(*pool.items[k], a, b, r) is not None
                   for k in self._erase_near_pool(pool, backdrop, a, b, r)):
                self._erase_warned = True
                self.notify(tr("Lines of the backdrop are not erased – add the object to the edited ones or "
                "double-click to switch to it"))
        if candidates and not self.xray:
            self._erase_occlusion(candidates)
        under = [c[2][c[5]] for c in candidates if c[5].any()]  # what the circle visibly hits
        limit = None if self._penetrate else self._erase_reach(p1, r, np.vstack(under) if under else ())
        if limit is not None:  # only what lies in the sphere around the frontmost hit
            for c in candidates:
                c[5][:] = c[5] & limit(c[2])
        changed = [(c[0], c[1], [] if self._erase_whole else self._erase_runs(c[2], c[5], c[4], c[7]))
                   for c in candidates if c[5].any()]
        if not changed:
            return
        self._erase_at(changed)

    def _erase_at(self, changed):
        """Write what the eraser has hit into the core (core/painting.erased_line, erased_stroke): per object
                ONE Scene.write; the whole drag is ONE undo step (closed by letting go). changed: [(line object,
                line or paint stroke, [locations per piece that remains])]. Note anchors on erased lines move to the piece
                they lie on (or stay put). Shots: erasing happens in the drawing of this frame - if an earlier one applies here, it is
                copied here first (the earlier one stays as it was); if a drawing is erased
                empty, it stays as an empty drawing (otherwise the previous one would apply again)."""
        from ..core import delete, painting
        sc, core = self.scene, self.scene.core
        je = {}
        t = int(sc.image)
        copies = {}
        for o, part, runs in changed:
            oid, cid, image = o.id, part.id, read.image(part)
            if self.ws.timing_mode and image is not None and int(image) != t:
                pid = read.plane(part)
                if read.kind(core, pid) != "plane":
                    continue
                if pid not in copies:
                    copies[pid] = self._timing_copy_key(pid)
                cid = copies[pid].get(cid)
                if cid is None:
                    continue
                oid = painting.flipbook_object(core, pid).id
            je.setdefault(oid, []).append((cid, read.is_paint(part), runs))
        gone_lines = {}
        new = {}
        for oid, hit in je.items():
            o = core.objects.get(oid)
            if o is None or o.kind != "lines":
                continue
            geo, paint_flag = o.geo, list(o.paint)
            for cid, paint, runs in hit:
                if paint:
                    k = next((i for i, x in enumerate(paint_flag) if x.id == cid), None)
                    if k is not None:
                        paint_flag[k:k + 1] = list(painting.erased_stroke(o, paint_flag[k], runs, core.new_id))
                elif geo.line(cid) is not None:
                    prior = np.array(geo.points(geo.line(cid)))
                    geo, ids = painting.erased_line(geo, cid, runs, core.new_id)
                    gone_lines.setdefault(oid, {})[cid] = (prior, [(i, np.array(geo.points(geo.line(i)))) for i in ids])
            new[oid] = dict(geo=geo, paint=tuple(paint_flag))
        notes = delete._notes_detached(core, gone_lines, ()) if gone_lines else {}
        for oid, parts in new.items():
            core.write(oid, **parts)
        for nid, settings in notes.items():
            core.write(nid, settings=settings)
        if self.ws.timing_mode:  # erased empty: an empty drawing at this frame
            for pid in {read.plane(part) for _o, part, _l in changed if read.image(part) is not None}:
                eb = core.objects.get(pid)
                if eb is None or eb.kind != "plane" or not eb.settings.get("flipbook"):
                    continue
                if not painting.drawings(core, pid).get(t):
                    empty = sorted(set(int(k) for k in eb.settings.get("blank_keys") or ()) | {t})
                    core.write(pid, settings=dict(eb.settings, blank_keys=empty))
            self.ws.flip_cache = None
        self._changed()
