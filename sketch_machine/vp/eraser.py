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


class EraserMixin:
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
        lines = [(o, t) for o, t in self._shown_lines(include_paint=True)  # hidden ones determined once
                 if (read.image(t) is not None) == bool(self.ws.timing_mode)  # timing erases only flipbook, otherwise never
                 and not (read.is_paint(t) and self._erase_filter == "lines")]  # Ctrl: lines only, painting stays
        # Backdrop: it erases lines only in edited objects (empty = all); painting everywhere - it follows the surface
        # it lies on and does not change the shape (Felix 30 Nov). Shots/flipbook stay free.
        editing = None if self.ws.timing_mode else self._active_strokes()
        backdrop = []
        if editing:
            backdrop = [x for x in lines if x[0].id not in editing and not read.is_paint(x[1])]
            lines = [x for x in lines if x[0].id in editing or read.is_paint(x[1])]
        for o, t in self._erase_near(lines, a, b, r):
            samples = self._erase_samples(o, t, a, b, r)
            if samples is not None:
                candidates.append((o, t, *samples))
        if not candidates and backdrop and not getattr(self, "_erase_warned", False):
            # hit nothing of its own, but backdrop under the eraser: say once per drag why nothing happens
            if any(self._erase_samples(o, t, a, b, r) is not None for o, t in self._erase_near(backdrop, a, b, r)):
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
