"""Snapping: line ends, lines, directions."""
from .common import *  # noqa: F401,F403
from ..core import read
from ..core.tool import node


ON_PLANE_REL = 1e-3  # point lies in a plane: closer than 0.1 % of its size


class SnapMixin:
        # --- Snapping while drawing ---
    def _surface_snap_points(self):
        """Points (ends, corners, inserted points) attached to the drawing surfaces (N,3) – only to these does the
        pen snap when drawing on surfaces and planes (as in free mode, but without the others). Plane: points in
        it, surface: points on it (also those of its neighbors at the shared border), mesh: points of the lines on it.
        Cached as long as the snap points are the same (_snap_points: per state of the core) and the drawing surfaces
        are."""
        core = self.scene.core
        every = self._snap_points()
        surfaces = tuple(self._drawing_surfaces())
        cache = getattr(self, "_surface_points_cache", None)
        if cache is not None and cache[0] is every and cache[1] == surfaces:
            return cache[2]
        flat = [k for k in surfaces if read.kind(core, k) != "mesh"]
        pts = every[self._on_drawing_surface(every, flat)] if flat and len(every) else np.zeros((0, 3))
        meshes = {k for k in surfaces if read.kind(core, k) == "mesh"}
        if meshes:
            on_mesh = [o.world()[ln.idx[node(ln)]] for o, ln in self._snap_curves() if read.plane(ln) in meshes]
            if on_mesh:
                pts = np.vstack([pts, *on_mesh])
        self._surface_points_cache = (every, surfaces, pts)
        return pts

    def _snap_reach(self, pos):
        """(Point, tolerance): where the pen lands on the drawing surface at pos, and how far a
        snap point may be from it in space. Being close on screen only is not enough – otherwise one
        snaps to lines far behind or below. (None, None): no restriction."""
        if self.multi_mode:
            ref = self._multi_samples([pos])[0][0]
        else:
            ref = self._surface_hit(pos)
        if ref is None:
            return None, None
        depth = (ref - self.cam.eye) @ -self.cam.back
        return ref, 2 * SNAP_PX * float(self._world_per_px(depth))

    def _end_snap(self, pos):
        """Point on the drawing surface (end, corner, inserted point, _surface_snap_points) within FREE_POINT_PX
        under the cursor or None – as in free mode the nearest on screen, on a tie the frontmost;
        only points that are also close to the pen position in space. Fast enough for every mouse move."""
        pts = self._surface_snap_points()
        if pos is None or not len(pts) or not self.ws.magnet:  # magnet off: draw freely
            return None
        screen, ok = self.project(pts)
        d = np.hypot(screen[:, 0] - pos.x(), screen[:, 1] - pos.y())
        d[~ok | np.isnan(d)] = np.inf
        if not (d < FREE_POINT_PX).any():
            return None
        ref, tol = self._snap_reach(pos)
        if ref is not None:
            d[np.linalg.norm(pts - ref, axis=1) > tol] = np.inf
        near = np.flatnonzero(d < FREE_POINT_PX)
        if not len(near):
            return None
        best = near[d[near] <= d[near].min() + TIE_SCREEN_PX]
        return pts[best[np.argmin((pts[best] - self.cam.eye) @ -self.cam.back)]].copy()

    def _on_drawing_surface(self, pts, surfaces=None):
        """bool per point: does it lie on a drawing surface (plane: in it; surface: on it)? When drawing, the
        pen only snaps there – not to lines in front, behind or crossing through. Without drawing surface (free) or on
        a mesh: no restriction. surfaces: Ids, instead of the current drawing surfaces."""
        core = self.scene.core
        pts = np.asarray(pts, float).reshape(-1, 3)
        if surfaces is None:
            surfaces = self._drawing_surfaces()
        kinds = [read.kind(core, k) for k in surfaces]
        if not len(pts) or not surfaces or "mesh" in kinds:
            return np.ones(len(pts), bool)
        out = np.zeros(len(pts), bool)
        for k, kind in zip(surfaces, kinds):
            if kind == "plane":
                x = read.drawing_plane(core.objects[k])
                tol = ON_PLANE_REL * max(x.size_u, x.size_v, 1e-9)
                out |= np.abs((pts - x.origin) @ x.normal) <= tol
            elif kind == "surface":
                out |= self._on_surface(k, pts)
        return out

    def _draw_snap(self, pos):
        """(Point, on_line): a nearby line end takes priority, otherwise a point on a nearby line."""
        if not self.ws.magnet:
            return None, False
        point = self._end_snap(pos)
        if point is not None:
            return point, False
        ref_line, point = self._curve_under(pos, SNAP_PX, snap=True)
        if ref_line is None:
            return self._mirror_snap(pos), False  # mirror plane of the symmetry being drawn into
        o = self.scene.core.objects[ref_line[1]]
        line = read.points(o, o.geo.line(ref_line[2]))
        ref, tol = self._snap_reach(pos)
        if ref is not None:
            # the point of the line that is nearest in space to the pen position on the drawing surface
            # – if a line is seen from the side (circle in front view), the point
            # under the cursor would be somewhere on it, not where it intersects the drawing plane
            point = _closest_on_polyline(line, ref)
            if np.linalg.norm(point - ref) > tol:
                return None, False  # line is only close on screen, elsewhere in space
        # only lines that lie on the drawing surface: the piece at the snap point lies entirely on it (a line that
        # only pokes through does not count)
        i = int(np.argmin(np.linalg.norm(line - point, axis=1)))
        piece = line[max(i - 1, 0):i + 2]
        if not self._on_drawing_surface(np.vstack([piece, point[None]])).all():
            return self._mirror_snap(pos), False
        return point, True

    def _surface_net(self, id):
        """(line object, surface, its display net in the world (points, triangles, uv)) to the id of a surface
        that has a shape - otherwise None."""
        hit = read.find(self.scene.core, id) if id is not None else None
        if hit is None or hit[1] is None or not read.has_shape(*hit):
            return None
        mesh = read.net_world(hit[0], hit[1], self.ws.display_res, self.ws.auto_res)
        return None if mesh is None or not len(mesh[0]) else (hit[0], hit[1], mesh)

    def _edge_lines(self, id, visible=None):
        """The lines [(line object, line)] that really bound the surface id on the outside (shown ones):
          - curve surface: its border curves; fill surface: its outline;
          - loft: first and last cross-section (ring: none), for an open sheet also the two lateral
            side lines – middle cross-sections and longitudinal lines lie inside (shape-giving, like grid lines).
        (read.outlines.) visible: {line id} of the shown lines, if already known (for many surfaces in a row
        determine only once)."""
        hit = read.find(self.scene.core, id) if id is not None else None
        if hit is None or hit[1] is None:
            return []
        o, fl = hit
        if visible is None:
            visible = {t.id for _o, t in self._shown_lines()}
        return [(o, ln) for i in dict.fromkeys(read.outlines(fl, o.geo))
                if i in visible and (ln := o.geo.line(i)) is not None]

    def _border_snap_hit(self, point, id=None):
        """Nearest point on a border line of the surface (id, otherwise the active one) within BORDER_SNAP:
        (point, line id) or None."""
        found = self._surface_net(self._draw_surface() if id is None else id)
        if found is None:
            return None
        tol = BORDER_SNAP * float(np.linalg.norm(np.ptp(found[2][0], axis=0)))
        best = None
        for o, ln in self._edge_lines(found[1].id):
            pts = read.points(o, ln)
            dist, i, t = _closest_on(pts, point)
            if dist <= tol and (best is None or dist < best[0]):
                best = (dist, pts[i] + t * (pts[i + 1] - pts[i]), ln.id)
        return None if best is None else (best[1], best[2])

    def _off_surface(self, pos):
        """Is the cursor next to the active drawing surface (not on it)?"""
        return (read.kind(self.scene.core, self._draw_surface()) == "surface" and not self.multi_mode
                and self._surface_hit(pos) is None)

    def _border_reach_hit(self, pts, id=None):
        """Stroke left the surface (id, otherwise the active one) or came from outside: extend the end (last point
        of pts) in stroke direction up to the border line – even if the last hit is still some distance from the
        border. Without intersection: nearest border point nearby. Returns (point, line id of the border line) or
        None."""
        id = self._draw_surface() if id is None else id
        found = self._surface_net(id) if len(pts) else None
        if found is None:
            return None
        size = float(np.linalg.norm(np.ptp(found[2][0], axis=0)))
        last = np.asarray(pts[-1], float)
        back = next((np.asarray(p, float) for p in reversed(pts[:-1])
                     if np.linalg.norm(last - np.asarray(p, float)) > BORDER_DIR * size), None)
        if back is None and len(pts) > 1:
            back = np.asarray(pts[0], float)
        if back is not None and np.linalg.norm(last - back) > 1e-9:
            d = (last - back) / np.linalg.norm(last - back)
            ray = types.SimpleNamespace(points=np.array([last - d * 0.002 * size, last + d * BORDER_REACH * size]))
            best = None
            for o, ln in self._edge_lines(id):  # meant to go beyond the border: the border line
                for pa, pb in network.crossings(ray, types.SimpleNamespace(points=read.points(o, ln)), BORDER_HIT * size):
                    t = float((pa - last) @ d)
                    if best is None or t < best[0]:
                        best = (t, pb, ln.id)
            if best is not None:
                return best[1], best[2]
            hit = self._border_reach_screen(last, d, id, BORDER_REACH * size)
            if hit is not None:
                return hit
        return self._border_snap_hit(last, id)

    def _border_reach_screen(self, last, d, id, reach):
        """Like the extension in space, but on screen (curved surfaces: the straight direction in space runs
        over the border line). Returns (point on the border line, line id) or None."""
        ray, ok = self.project(np.array([last, last + d * reach]))
        if not ok.all():
            return None
        a, b = ray[0], ray[1]
        best = None
        for o, ln in self._edge_lines(id):
            pts = read.points(o, ln)
            scr, vis = self.project(pts)
            for i in np.flatnonzero(vis[:-1] & vis[1:]):
                p, q = scr[i], scr[i + 1]
                den = (b[0] - a[0]) * (q[1] - p[1]) - (b[1] - a[1]) * (q[0] - p[0])
                if abs(den) < 1e-12:
                    continue
                t = ((p[0] - a[0]) * (q[1] - p[1]) - (p[1] - a[1]) * (q[0] - p[0])) / den
                u = ((p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0])) / den
                if -0.02 <= t <= 1 and 0 <= u <= 1 and (best is None or t < best[0]):
                    best = (t, pts[i] + u * (pts[i + 1] - pts[i]), ln.id)
        return None if best is None else (best[1], best[2])

    def _stroke_kinds(self, runs, pos):
        """Per piece (start, end): "hit" (on the surface), "switch" (change to the neighboring surface), "gap" (the
        stroke came from outside or left the surface). That is all the connection rule needs to know about the
        input path."""
        kinds = None
        if self.multi_mode or self._shape is not None and self._shape["frame"]["project"]:
            kinds = self._finished_kinds()
        if kinds is None or len(kinds) != len(runs):
            kinds = [("hit", "hit")] * len(runs)
            if self._draw_surface() is not None and not self.multi_mode:  # on a mesh / a surface
                start = "gap" if getattr(self, "_lazy_start", False) else "hit"
                end = "gap" if self._draw_ended or self._off_surface(pos) else "hit"
                kinds[0] = (start, kinds[0][1])
                kinds[-1] = (kinds[-1][0], end)
        return list(kinds)

    def _cursor_point(self, pos):
        """World point under the cursor on the drawing surfaces (smoothing: the tip lags behind the cursor)."""
        if self.multi_mode:
            return self._multi_samples([pos])[0][0]
        return self._surface_hit(pos)

    def _surface_at(self, point, own):
        """id of the drawing surface the point lies on (a stroke may have continued onto the neighboring
        surface); otherwise own (the surface of the line)."""
        core = self.scene.core
        hidden = self._hidden_ids()
        best = (None, np.inf)
        for o in core.objects.values():
            if o.kind != "lines" or not o.surfaces or o.id in hidden:
                continue
            for fl in o.surfaces:
                found = self._surface_net(fl.id) if fl.id not in hidden else None
                if found is None:
                    continue
                verts, tris = found[2][0], found[2][1]
                size = float(np.linalg.norm(np.ptp(verts, axis=0)))
                tol = 0.01 * size
                if np.any(point < verts.min(axis=0) - tol) or np.any(point > verts.max(axis=0) + tol):
                    continue
                dist = float(_dist_to_triangles_fast(np.asarray(point, float)[None], verts[tris])[0])
                if dist < tol and dist < best[1]:
                    best = (fl.id, dist)
        return best[0] if best[0] is not None else own

    def _transition_point(self, pa, sa, pb, sb):
        """(Point, on_line): where the stroke changes from the surface sa to sb (ids) – intersection of the
        transition with a border line of the two surfaces, otherwise the middle between the pieces."""
        a, b = np.asarray(pa[-1], float), np.asarray(pb[0], float)
        mid = (a + b) / 2
        d = b - a
        length = float(np.linalg.norm(d))
        lines = []
        for s in (sa, sb):
            lines += [x for x in self._edge_lines(s) if not any(x[1] is y[1] for y in lines)]
        if lines and length > 1e-12:
            sizes = [float(np.linalg.norm(np.ptp(found[2][0], axis=0))) for found in (self._surface_net(s) for s in (sa, sb))
                     if found is not None]
            size = max(sizes) if sizes else length
            u = d / length
            ray = types.SimpleNamespace(points=np.array([a - u * 0.01 * size, b + u * 0.01 * size]))
            best = None
            for o, ln in lines:
                for p_ray, p_line in network.crossings(ray, types.SimpleNamespace(points=read.points(o, ln)),
                                                       max(BORDER_HIT * size, 0.6 * length)):
                    dist = float(np.linalg.norm(p_ray - mid))
                    if best is None or dist < best[0]:
                        best = (dist, p_line)
            if best is not None:
                return np.asarray(best[1], float), True
        return mid, False

    def _on_surface(self, id, pts):
        """Does every point (world) lie practically on the surface id (closer than 0.3 % of its size)? A stroke on
        it lies exactly on it; a piece that slipped over the edge onto the neighboring surface does not – even close to
        the edge. Measured relative to the line object of the surface, against its display net (the same net as long
        as the surface is the same shape, wherever its object stands)."""
        pts = np.asarray(pts, float).reshape(-1, 3)
        hit = read.find(self.scene.core, id) if id is not None else None
        mesh = None
        if hit is not None and hit[1] is not None and read.has_shape(*hit):
            mesh = read.net(hit[1], hit[0].geo, self.ws.display_res, self.ws.auto_res)
        if mesh is None or not len(mesh[0]):
            return np.zeros(len(pts), bool)
        pts = hit[0].transform.local(pts)
        # remember the result per point as long as the surface has the same shape (net arrays are replaced on changes,
        # never changed in place): otherwise after every stroke EVERY point of the scene has to be checked anew against the triangle net
        # – harbor test 09.11.: 1,876 points, 2.7 s in the first frame after every change
        memos = self.__dict__.setdefault("_on_surface_memo", {})  # surface id -> what was built from its net
        memo = memos.get(id)
        if memo is None or memo[0] is not mesh[0] or memo[1] is not mesh[1]:
            v, t = mesh[0], mesh[1]
            tol = 0.003 * float(np.linalg.norm(np.ptp(v, axis=0)))
            lo, hi = v.min(axis=0) - tol, v.max(axis=0) + tol
            from scipy.spatial import cKDTree
            edge = max(float(np.linalg.norm(v[t[:, a]] - v[t[:, b]], axis=1).max()) for a, b in ((0, 1), (1, 2), (2, 0))) \
                if len(t) else 0.0
            cent = v[t].mean(axis=1) if len(t) else np.zeros((0, 3))
            memo = (v, t, tol, lo, hi, {}, cKDTree(v), tol + edge, cKDTree(cent) if len(t) else None)
            if len(memos) > 64:
                memos.clear()
            memos[id] = memo
        _v, _t, tol, lo, hi, known, tree, reach, ctree = memo
        if len(known) > 200000:
            known.clear()
        out = np.zeros(len(pts), bool)
        cand = np.flatnonzero(np.all((pts >= lo) & (pts <= hi), axis=1))  # outside the outline box: never
        if len(cand):  # farther than (tolerance + longest triangle edge) from every corner: surely not on the surface
            near, _ = tree.query(pts[cand], distance_upper_bound=reach)
            cand = cand[np.isfinite(near)]
        for i in cand:
            key = pts[i].tobytes()
            hit_ = known.get(key)
            if hit_ is None:
                near_tris = ctree.query_ball_point(pts[i], reach)  # only check triangles in reach
                hit_ = known[key] = bool(near_tris) and _point_mesh_distance(pts[i], mesh[0], mesh[1][near_tris]) < tol
            out[i] = hit_
        return out

    def _snap_dirs(self, normal):
        """Reference directions for snapped straight lines in a plane: (0°, 90°). 0° is the direction in
        the plane that points vertically up on screen (exact in orthographic), 90° is in
        the plane perpendicular to it, to the right – this gives vertical and horizontal lines."""
        c = self.cam
        up = np.cross(normal, c.right)
        if np.linalg.norm(up) < 1e-6:  # plane stands edge-on to the camera
            up = c.up - (c.up @ normal) * normal
        up = up / np.linalg.norm(up)
        if up @ c.up < 0:
            up = -up
        side = np.cross(up, normal)
        if side @ c.right < 0:
            side = -side
        return up, side

    def _snap_line_end(self, start, end, normal):
        """Rotate the end of a straight line in the plane (normal) in snap_angle steps around the start."""
        up, side = self._snap_dirs(normal)
        v = end - start
        v = v - (v @ normal) * normal
        length = float(np.linalg.norm(v))
        if length < 1e-12:
            return end
        step = math.radians(self.ws.snap_angle)
        angle = round(math.atan2(v @ side, v @ up) / step) * step
        return start + length * (math.cos(angle) * up + math.sin(angle) * side)

    def _snap_screen(self, pos):
        """Like _snap_line_end, but on screen (meshes, multi mode): 0° = vertically up."""
        d = pos - self._press_pos
        length = math.hypot(d.x(), d.y())
        if length < 1e-9:
            return pos
        step = math.radians(self.ws.snap_angle)
        angle = round(math.atan2(d.x(), -d.y()) / step) * step
        return self._press_pos + QPointF(math.sin(angle), -math.cos(angle)) * length


def _point_mesh_distance(p, verts, tris):
    """Smallest distance of the point p to the triangle net (inside perpendicular, otherwise to the nearest edge)."""
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    n = np.cross(b - a, c - a)
    nn = np.maximum(np.einsum("ij,ij->i", n, n), 1e-18)
    dot = np.einsum("ij,ij->i", p - a, n)
    q = p - n * (dot / nn)[:, None]
    w0 = np.einsum("ij,ij->i", np.cross(c - b, q - b), n) / nn
    w1 = np.einsum("ij,ij->i", np.cross(a - c, q - c), n) / nn
    inside = (w0 >= 0) & (w1 >= 0) & (1 - w0 - w1 >= 0)
    d = np.where(inside, np.abs(dot) / np.sqrt(nn), np.inf)
    for x, y in ((a, b), (b, c), (c, a)):
        xy = y - x
        t = np.clip(np.einsum("ij,ij->i", p - x, xy) / np.maximum(np.einsum("ij,ij->i", xy, xy), 1e-18), 0, 1)
        d = np.minimum(d, np.linalg.norm(x + xy * t[:, None] - p, axis=1))
    return float(d.min()) if len(d) else np.inf
