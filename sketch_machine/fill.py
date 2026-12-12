"""Geometry for filling: line network from end points, finding loops, connecting open ends,
loop to triangles.

Pure numpy logic without Qt. The end points are first merged into nodes in the viewport using a screen
tolerance (snap radius); from there on only node
numbers are used.
"""
import heapq
import itertools

import numpy as np

from .loft import ADAPT_TOL

MAX_FILL_POINTS = 256  # loop is thinned out to at most this many points for triangulation


# --- Net -------------------------------------------------------------------
def cluster_endpoints(screen_points, tolerance):
    """Merge points (M, 2) on screen or (M, 3) in space into nodes: points closer than tolerance
    get the same node number (simple union-find)."""
    n = len(screen_points)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    pts = np.asarray(screen_points, float)
    # grid with cell size = tolerance: only compare points in the same or a neighboring cell
    cells = {}
    for i, cell in enumerate(np.floor(pts / max(tolerance, 1e-9)).astype(np.int64).tolist()):
        cells.setdefault(tuple(cell), []).append(i)
    steps = list(itertools.product((-1, 0, 1), repeat=pts.shape[1] if pts.ndim == 2 else 2))
    for cell, members in cells.items():
        for step in steps:
            others = cells.get(tuple(c + d for c, d in zip(cell, step)))
            if not others:
                continue
            for i in members:
                for j in others:
                    if i < j and np.linalg.norm(pts[i] - pts[j]) < tolerance:
                        parent[find(i)] = find(j)
    roots = {}
    return [roots.setdefault(find(i), len(roots)) for i in range(n)]


def _length(points):
    return float(np.linalg.norm(np.diff(points, axis=0), axis=1).sum()) if len(points) > 1 else 0.0


def shortest_cycles(edges, start_edge, count):
    """Up to count different short cycles through start_edge.
    edges: {edge_id: (node_a, node_b, length)}. Result: lists of edge_ids.
    Each further cycle avoids the edges of the previous ones (except start_edge)."""
    a, b, _ = edges[start_edge]
    if a == b:  # closed single line
        return [[start_edge]]
    cycles, banned = [], set()
    for _ in range(count):
        path = _dijkstra(edges, b, a, banned | {start_edge})
        if path is None:
            break
        cycles.append([start_edge] + path)
        banned |= set(path)
    return cycles


def cycles_by_length(edges, start_edge, limit=24):
    """The simple cycles through start_edge, shortest first (Yen's k shortest paths from one end of the edge to the
    other, without the edge itself) - at most limit, lazily: whoever has found what they need stops asking.
    Unlike shortest_cycles a cycle may share any number of edges with the shorter ones: two neighbouring rings
    that share more than the start edge (lines drawn in several pieces, joined end to end) are both found.
    edges: {edge_id: (node_a, node_b, length)}. Yields lists of edge_ids, start_edge first, then in running order."""
    a, b, _ = edges[start_edge]
    if a == b:  # closed single line
        yield [start_edge]
        return
    adjacency = {}
    for eid, (u, v, length) in edges.items():
        if eid != start_edge and u != v:
            adjacency.setdefault(u, []).append((v, eid, length))
            adjacency.setdefault(v, []).append((u, eid, length))

    def shortest(source, banned_edges, banned_nodes):  # -> (length, [edge ids], [nodes]) or None
        queue, seen = [(0.0, 0, source, (), (source,))], set()
        tie = itertools.count(1)
        while queue:
            dist, _, node, path, nodes = heapq.heappop(queue)
            if node == a:
                return dist, list(path), list(nodes)
            if node in seen:
                continue
            seen.add(node)
            for nxt, eid, length in adjacency.get(node, ()):
                if nxt not in seen and nxt not in banned_nodes and eid not in banned_edges:
                    heapq.heappush(queue, (dist + length, next(tie), nxt, path + (eid,), nodes + (nxt,)))
        return None

    first = shortest(b, frozenset(), frozenset())
    if first is None:
        return
    found, candidates, known = [first], [], {tuple(first[1])}
    tie = itertools.count()
    yield [start_edge] + first[1]
    while len(found) < limit:
        _length, path, nodes = found[-1]
        for i in range(len(path)):  # spur from the i-th node of the last path, its root kept
            root = path[:i]
            banned = {p[1][i] for p in found if p[1][:i] == root and len(p[1]) > i}
            rest = shortest(nodes[i], banned, set(nodes[:i]))
            if rest is None:
                continue
            total = root + rest[1]
            if tuple(total) in known:
                continue
            known.add(tuple(total))
            length = sum(edges[e][2] for e in total)
            heapq.heappush(candidates, (length, next(tie), total, nodes[:i] + rest[2]))
        if not candidates:
            return
        length, _, path, nodes = heapq.heappop(candidates)
        found.append((length, path, nodes))
        yield [start_edge] + path


def _dijkstra(edges, source, target, banned):
    adjacency = {}
    for eid, (u, v, length) in edges.items():
        if eid in banned or u == v:
            continue
        adjacency.setdefault(u, []).append((v, eid, length))
        adjacency.setdefault(v, []).append((u, eid, length))
    queue, seen = [(0.0, source, [])], set()
    while queue:
        dist, node, path = heapq.heappop(queue)
        if node == target:
            return path
        if node in seen:
            continue
        seen.add(node)
        for nxt, eid, length in adjacency.get(node, []):
            if nxt not in seen:
                heapq.heappush(queue, (dist + length, nxt, path + [eid]))
    return None


def close_open_ends(edges, end_points):
    """Iteratively connect open ends in pairs until a single closed drag results.
    edges: {edge_id: (a, b, length)}, end_points: {node: 3D point}.
    Preferably connects ends of different pieces (the nearest pair first);
    if only the two ends of one piece are still open, these are connected.
    Result: list of new edges (node_a, node_b)."""
    degree = {}
    for u, v, _ in edges.values():
        degree[u] = degree.get(u, 0) + 1
        degree[v] = degree.get(v, 0) + 1
    parent = {n: n for n in degree}

    def find(n):
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for u, v, _ in edges.values():
        parent[find(u)] = find(v)
    new_edges = []
    while True:
        open_ends = [n for n, d in degree.items() if d == 1]
        if len(open_ends) < 2:
            break
        pairs = [(np.linalg.norm(end_points[p] - end_points[q]), p, q)
                 for p, q in itertools.combinations(open_ends, 2) if find(p) != find(q)]
        if not pairs:  # everything is connected: close the last two ends
            pairs = [(0.0, open_ends[0], open_ends[1])]
        _, p, q = min(pairs)
        new_edges.append((p, q))
        degree[p] += 1
        degree[q] += 1
        parent[find(p)] = find(q)
    return new_edges


def order_cycle(edge_list):
    """Bring the edges [(edge_id, a, b)] of a cycle into running direction:
    result [(edge_id, flipped)], so that each edge starts where the previous one ends.
    None if the edges do not form a simple cycle."""
    if len(edge_list) == 1:
        return [(edge_list[0][0], False)]
    remaining = list(edge_list)
    eid, a, b = remaining.pop(0)
    ordered, node = [(eid, False)], b
    while remaining:
        for i, (e, u, v) in enumerate(remaining):
            if u == node or v == node:
                ordered.append((e, u != node))
                node = v if u == node else u
                remaining.pop(i)
                break
        else:
            return None
    return ordered if node == a else None


def cycles_in(edge_list):
    """Split into connected parts; every part in which each node has degree 2 is a cycle."""
    groups, todo = [], list(edge_list)
    while todo:
        group, nodes = [todo.pop(0)], set()
        nodes |= {group[0][1], group[0][2]}
        changed = True
        while changed:
            changed = False
            for e in list(todo):
                if e[1] in nodes or e[2] in nodes:
                    group.append(e)
                    nodes |= {e[1], e[2]}
                    todo.remove(e)
                    changed = True
        groups.append(group)
    return groups


# --- Triangulation -----------------------------------------------------------
def _resample(points, max_points):
    """Thin out a closed drag evenly by arc length to at most max_points."""
    closed = np.vstack([points, points[:1]])
    seg = np.linalg.norm(np.diff(closed, axis=0), axis=1)
    keep = np.concatenate([[True], seg[:-1] > 1e-9])  # drop duplicate points
    points = points[keep]
    if len(points) <= max_points:
        return points
    closed = np.vstack([points, points[:1]])
    cum = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(closed, axis=0), axis=1))])
    targets = np.linspace(0, cum[-1], max_points, endpoint=False)
    return np.stack([np.interp(targets, cum, closed[:, k]) for k in range(3)], axis=1)


def is_degenerate(points, ratio=0.02):
    """True if the loop encloses practically no area (e.g. a single straight line
    whose ends were connected): area relative to the square of the perimeter."""
    pts = np.asarray(points, float)
    if len(pts) < 3:
        return True
    center, u, v, _ = fit_plane(pts)
    uv = np.stack([(pts - center) @ u, (pts - center) @ v], axis=1)
    area = abs(0.5 * np.sum(uv[:, 0] * np.roll(uv[:, 1], -1) - np.roll(uv[:, 0], -1) * uv[:, 1]))
    perimeter = np.linalg.norm(np.diff(np.vstack([pts, pts[:1]]), axis=0), axis=1).sum()
    return area < ratio * perimeter ** 2 / (4 * np.pi)  # circle has ratio 1


def fit_plane(points):
    """Best-fit plane: (center point, u axis, v axis, normal)."""
    center = points.mean(axis=0)
    _, _, vt = np.linalg.svd(points - center)
    return center, vt[0], vt[1], vt[2]


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _signed_area(uv, idx):
    p = uv[idx]
    return 0.5 * float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1]))


def _clean(uv, idx, eps_len, eps_area):
    """Remove duplicate points, points on a straight line and backtracking spikes (they only yield
    sliver triangles with area 0)."""
    idx = list(idx)
    changed = True
    while changed and len(idx) > 3:
        changed = False
        k = 0
        while k < len(idx) and len(idx) > 3:
            a, b, c = uv[idx[k - 1]], uv[idx[k]], uv[idx[(k + 1) % len(idx)]]
            if np.hypot(*(b - a)) < eps_len or abs(_cross(a, b, c)) < eps_area:
                idx.pop(k)
                changed = True
            else:
                k += 1
    return idx


def _first_crossing(uv, idx):
    """First intersection of two non-adjacent edges of the outline: (i, j, t, s) with
    edge i = idx[i] -> idx[i+1] at parameter t, edge j at s; otherwise None."""
    n = len(idx)
    p = uv[idx]
    q = np.roll(p, -1, axis=0)
    d = q - p
    for i in range(n - 2):
        js = np.arange(i + 2, n if i > 0 else n - 1)
        if not len(js):
            continue
        r, s_vec = d[i], d[js]
        denom = r[0] * s_vec[:, 1] - r[1] * s_vec[:, 0]
        w = p[js] - p[i]
        ok = np.abs(denom) > 1e-18
        t = np.where(ok, (w[:, 0] * s_vec[:, 1] - w[:, 1] * s_vec[:, 0]) / np.where(ok, denom, 1), -1)
        u = np.where(ok, (w[:, 0] * r[1] - w[:, 1] * r[0]) / np.where(ok, denom, 1), -1)
        hit = ok & (t > 1e-9) & (t < 1 - 1e-9) & (u > 1e-9) & (u < 1 - 1e-9)
        if hit.any():
            k = int(np.flatnonzero(hit)[0])
            return i, int(js[k]), float(t[k]), float(u[k])
    return None


def _ear_clip_robust(uv, idx, eps_area):
    """Ear clipping for a simple polygon (counter-clockwise). If it finds no clean ear
    any more (rounding errors, nearly touching edges), it cuts off the smallest convex corner instead of
    giving up. Points exactly on the border of an ear do not block it."""
    idx = list(idx)
    tris = []
    while len(idx) > 3:
        n = len(idx)
        best, fallback = None, None
        for k in range(n):
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % n]
            a, b, c = uv[i0], uv[i1], uv[i2]
            area = _cross(a, b, c)
            if area <= eps_area:
                continue  # concave or degenerate corner
            if fallback is None or area < fallback[0]:
                fallback = (area, k)
            others = uv[[j for j in idx if j not in (i0, i1, i2)]]
            if len(others):
                c0 = (b[0] - a[0]) * (others[:, 1] - a[1]) - (b[1] - a[1]) * (others[:, 0] - a[0])
                c1 = (c[0] - b[0]) * (others[:, 1] - b[1]) - (c[1] - b[1]) * (others[:, 0] - b[0])
                c2 = (a[0] - c[0]) * (others[:, 1] - c[1]) - (a[1] - c[1]) * (others[:, 0] - c[0])
                if np.any((c0 > eps_area) & (c1 > eps_area) & (c2 > eps_area)):
                    continue  # another point lies in the ear
            best = k
            break
        if best is None:
            if fallback is None:  # only degenerate corners left: the rest has no area
                return tris
            best = fallback[1]
        tris.append((idx[best - 1], idx[best], idx[(best + 1) % n]))
        idx.pop(best)
    if len(idx) == 3 and _cross(uv[idx[0]], uv[idx[1]], uv[idx[2]]) > eps_area:
        tris.append(tuple(idx))
    return tris


def triangulate_loop(points, resample=True):
    """Fill a closed 3D drag. Result: (vertices (N,3), triangles (M,3), uv (N,2) in
    world units on the best-fit plane – for the object-bound hatching).
    Robust against freehand outlines: first clean up (duplicate points, straight lines, spikes), then split at
    self-intersections into simple parts and fill each part by ear clipping. This keeps
    the surface inside the outline (also with indentations) and no sliver triangles arise."""
    # resample=False: exactly these points (a finished border – resampled it would lose its corners)
    pts = _resample(np.asarray(points, float), MAX_FILL_POINTS) if resample else np.asarray(points, float)
    if len(pts) < 3:
        return None
    center, u, v, _ = fit_plane(pts)
    uv = np.stack([(pts - center) @ u, (pts - center) @ v], axis=1)
    size = float(np.linalg.norm(np.ptp(uv, axis=0)))
    if size <= 1e-12:
        return None
    eps_len, eps_area = 1e-6 * size, 1e-9 * size * size
    verts, uvs = list(pts), list(uv)
    todo = [_clean(np.array(uvs), range(len(pts)), eps_len, eps_area)]
    tris, splits = [], 0
    while todo:
        idx = todo.pop()
        if len(idx) < 3:
            continue
        uv_arr = np.array(uvs)
        cross = _first_crossing(uv_arr, idx) if splits < 64 else None
        if cross is not None:  # split into two outlines at the crossing point
            splits += 1
            i, j, t, _ = cross
            a, b = idx[i], idx[(i + 1) % len(idx)]
            verts.append(verts[a] + t * (verts[b] - verts[a]))
            uvs.append(uvs[a] + t * (uvs[b] - uvs[a]))
            x = len(verts) - 1
            uv_arr = np.array(uvs)
            first = [x] + idx[i + 1:j + 1]
            second = idx[j + 1:] + idx[:i + 1] + [x]
            for part in (first, second):
                part = _clean(uv_arr, part, eps_len, eps_area)
                if len(part) >= 3 and abs(_signed_area(uv_arr, part)) > eps_area:
                    todo.append(part)
            continue
        if _signed_area(uv_arr, idx) < 0:
            idx = idx[::-1]
        tris += _ear_clip_robust(uv_arr, idx, eps_area)
    if not tris:
        return None
    return np.array(verts, float), np.array(tris, dtype=np.int32), np.array(uvs, float)


# --- Fill surfaces: border and flat display mesh (scene: old model, core: display and export) ----------------

_LOOPS = {}  # triangles of a fill mesh (by identity) -> border points in loop direction


def boundary_loop(tris):
    """Border points of a triangle mesh in loop direction (edges belonging to only one triangle) – or None if
    the border is not exactly one closed run. Remembered per mesh (fill surfaces share their triangle array)."""
    hit = _LOOPS.get(id(tris))
    if hit is not None and hit[0] is tris:
        return hit[1]
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]).astype(np.int64)
    n = int(e.max()) + 1 if len(e) else 0
    and_ = np.minimum(e[:, 0], e[:, 1]) * n + np.maximum(e[:, 0], e[:, 1])
    order = np.argsort(and_, kind="stable")
    s = and_[order]
    single = np.ones(len(s), bool)
    same = s[1:] == s[:-1]
    single[1:] &= ~same
    single[:-1] &= ~same
    border = e[order[single]]
    nxt = {int(a): int(b) for a, b in border}
    loop = None
    if len(nxt) == len(border) and len(border) >= 3:
        start = int(border[0][0])
        loop, at = [start], nxt.get(start)
        while at is not None and at != start and len(loop) <= len(border):
            loop.append(at)
            at = nxt.get(at)
        if at != start or len(loop) != len(border):
            loop = None
    if len(_LOOPS) > 512:
        _LOOPS.clear()
    _LOOPS[id(tris)] = (tris, None if loop is None else np.array(loop))
    return _LOOPS[id(tris)][1]


def flat_fill(netmesh):
    """Fill surface that is (practically) flat: only its border, triangulated – instead of the dense mesh needed
    for deforming. Flat means: no mesh point farther than ADAPT_TOL of the surface size from the best-fit plane.
    The border is the same as with the dense mesh. None: not flat (show the dense mesh)."""
    verts, tris = netmesh[0], netmesh[1]
    if len(verts) < 4 or len(tris) < 3:
        return None
    center = verts.mean(axis=0)
    size = float(np.linalg.norm(np.ptp(verts, axis=0)))
    if size <= 1e-12:
        return None
    normal = np.linalg.svd(verts - center, full_matrices=False)[2][2]
    if float(np.abs((verts - center) @ normal).max()) > ADAPT_TOL * size:
        return None
    loop = boundary_loop(tris)
    if loop is None:
        return None
    return triangulate_loop(verts[loop], resample=False)
