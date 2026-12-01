"""Moving points and edges on the core – pure functions that return a new geometry.

In the core, moving means "offsetting rows": whoever names an offset row goes along by itself – at the end of a line
as at an intermediate point. In addition there is what the old program did beyond mere offsetting (in brackets,
where; the old scene model is deleted – components and network of the frozen reader sketch_machine/legacy_1_6
still show it, edges.py no longer does):

    points_dragged      drag, rotate, scale points (nodes) and partial edges: a dragged node takes its line along
                        softly up to the neighbouring nodes (components.ComponentGroup – the same weighting)
    lines_dragged       drag whole lines: connected lines go along at the connection and taper off softly to
                        their neighbouring nodes (edges.EdgeGroup)
    detached            Alt separates: the moved positions detach from everything else attached to their points and
                        stay connected among themselves (network.detach)
    welded              make points one: all pulled to the center and connected (CleanupOps._weld_points)
    seam_relocated      put the seam of a closed line at another position (components.roll_closed)
  in tool.py:           node_dissolved (dissolve a point), node_inserted, node_at
  in blocks.py:         connected (with the rule for connections within a line), separated, opened

Each function computes from the geometry it gets. A mouse drag calls it in every frame with the geometry from the
START of the drag and the whole motion since – the result then does not depend on how many frames the mouse took to
get there (in the old program the frames added up).
Nothing here cares about surfaces: following (Scene.write) sees from the geometry beforehand what happened.
"""
from dataclasses import replace

import numpy as np

from .. import components, network
from . import curve_surface as kf
from . import model
from .model import Geo
from .tool import node


def harden(geo, lid, positions=None):
    """{position: hardness 0 (arc) … 1 (corner)} of a line's nodes when dragging – as strong as the line bends there
    (components.hardness; derived, depends on the block)."""
    ans, refs = kf.views(geo)
    v = ans[lid]
    out = {}
    n = len(v.points)
    for k in (node(geo.line(lid)) if positions is None else positions):
        if k in v.pids:
            out[k] = components.hardness(v, k, refs)
        elif k in (0, n - 1):
            out[k] = 1.0
        else:  # a position that is not a node (does not exist in the old model): the line's kink there
            out[k] = components.sharpness(components.kink_deg(v.points[k::-1], v.points[k:]))
    return out


def _soft(old, ks, moved, rigid, fn, lin, soft):
    """The points of ONE line after dragging (ComponentGroup._apply): pieces between two moved nodes and rigid pieces
    take the motion completely; between a moved and a fixed node, the surroundings of the moved one follow the
    motion around it and taper off softly toward the neighbour; the neighbour stays."""
    new = old.copy()

    def um(k, pts):
        p = old[k]
        if lin is None:
            return pts + (fn(p[None])[0] - p)
        return fn(p[None])[0] + (pts - p) @ lin.T

    for a, b in zip(ks[:-1], ks[1:]):
        if (a, b) in rigid or (a in moved and b in moved):
            new[a:b + 1] = fn(old[a:b + 1])
        elif a in moved or b in moved:
            seg = old[a:b + 1]
            t = components._arc_t(seg)
            if a in moved:
                w = components._falloff(t, soft[a], soft[b])
                new[a:b + 1] = seg + w[:, None] * (um(a, seg) - seg)
            else:
                w = components._falloff(1 - t, soft[b], soft[a])
                new[a:b + 1] = seg + w[:, None] * (um(b, seg) - seg)
    return new


def _motion(push, rotate, scale, several):
    """-> (mapping of the points, its linear part or None, rotation for the point attributes or None, factor for
    the point size)"""
    assert sum(x is not None for x in (push, rotate, scale)) == 1, "exactly one motion"
    if push is not None:
        d = np.asarray(push, float)
        return (lambda p: p + d), None, None, 1.0
    if rotate is not None:
        rot, pivot = np.asarray(rotate[0], float), np.asarray(rotate[1], float)
        # (in an unevenly stretched object the world rotation is no longer a rotation: the point attributes
        # then rotate by their orthogonal part)
        rigid = np.allclose(rot @ rot.T, np.eye(3), rtol=0, atol=1e-9)
        return (lambda p: pivot + (p - pivot) @ rot.T), rot, rot if rigid else model.right_angled(rot), 1.0
    factors, axes, pivot = (np.asarray(x, float) for x in scale)
    # (axes: columns along which it is stretched – in an object with its own transform not necessarily orthogonal)
    m = axes @ np.diag(factors) @ np.linalg.inv(axes)
    fn = lambda p: pivot + (p - pivot) @ m.T
    if several:  # several points selected: scaling only changes their transform relative to each other
        return fn, None, None, 1.0
    return fn, m, None, float(np.prod(np.abs(factors)) ** (1 / 3))


def detached(geo, positions):
    """Alt separates: the positions [(line id, position)] detach from everything else attached to their points but
    stay connected among themselves; rotation and size of the point go along (network.detach). If nobody else is
    attached to a point, it stays as it is."""
    per_row = {}
    for lid, k in positions:
        ln = geo.line(lid)
        if ln.closed and k == len(ln.idx) - 1:
            k = 0  # the seam is a position
        per_row.setdefault(int(ln.idx[k]), set()).add((lid, k))
    user = geo.user()
    new_idx, new_items = {}, []
    for row, my in per_row.items():
        if set(user[row]) <= my:
            continue
        target = len(geo.P) + len(new_items)
        new_items.append(row)
        for lid, k in my:
            ln = geo.line(lid)
            idx = new_idx.setdefault(lid, ln.idx.copy())
            idx[k] = target
            if ln.closed and k == 0:
                idx[-1] = target
    if not new_items:
        return geo
    A = None if geo.A is None else np.vstack([geo.A, geo.A[new_items]])
    return Geo(np.vstack([geo.P, geo.P[new_items]]),
               tuple(replace(ln, idx=new_idx[ln.id]) if ln.id in new_idx else ln for ln in geo.lines), A)


def _with_attributes(geo, P, rows, turn, factor):
    """New block with offset points; rotation and size of the moved points go along (ComponentGroup._record) –
    if the block has no attribute columns yet, it gets them here (all other points neutral)."""
    A = geo.A
    if (turn is not None or factor != 1.0) and len(rows):
        A = np.tile(model.NEUTRAL, (len(P), 1)) if A is None else A.copy()
        q_rotate = network.quat_of(turn) if turn is not None else None
        for row in rows:
            q = A[row, :4]
            if q_rotate is not None:
                q = network.quat_mul(q_rotate, q)
                q = q / np.linalg.norm(q)
            A[row] = (*q, A[row, 4] * factor)
    return Geo(P, geo.lines, A)


def points_dragged(geo, points=(), pieces=(), *, push=None, rotate=None, scale=None, mode="auto", separate=False):
    """Move points and partial edges. -> Geo
    points     [(line id, position)] – selected nodes;  pieces  [(line id, a, b)] – partial edges, moved rigidly
    push       offset (3,)  |  rotate (rotation matrix, pivot)  |  scale (factors, axes, pivot)
    mode       "auto": soft or hard, as the line bends at the point; "soft" / "hard": that way for the dragged points
    separate   Alt: beforehand the moved positions detach from everything else attached to them (detached)
    Whoever else is attached to a moved point goes along (same row) and likewise tapers off softly toward their
    neighbouring nodes. A position that is not a node counts as a node when it is moved."""
    selected = [(lid, k) for lid, k in points] + [(lid, k) for lid, a, b in pieces for k in (a, b)]
    if not selected:
        return geo
    if separate:
        geo = detached(geo, selected)
    rows = list(dict.fromkeys(model.row_from(geo, lid, k) for lid, k in selected))
    fn, lin, turn, factor = _motion(push, rotate, scale, len(rows) > 1)
    zs = set(rows)
    rigid_from = {}
    for lid, a, b in pieces:
        rigid_from.setdefault(lid, set()).add((a, b))
    dragged = set(points)
    P = geo.P.copy()
    for ln in geo.lines:
        moved = {k for k in range(len(ln.idx)) if int(ln.idx[k]) in zs}
        if not moved:
            continue
        rigid = rigid_from.get(ln.id, set())
        ks = sorted(set(node(ln)) | moved | {k for ab in rigid for k in ab})
        soft = {k: 1.0 - h for k, h in harden(geo, ln.id, ks).items()}
        if mode != "auto":
            for k in moved:
                soft[k] = 1.0 if mode == "soft" else 0.0
        P[ln.idx] = _soft(geo.P[ln.idx], ks, moved, rigid, fn, lin, soft)
    P[rows] = fn(geo.P[rows])  # (exactly, the same for all lines at the point)
    return _with_attributes(geo, P, rows, turn, factor)


def lines_dragged(geo, lines, *, push=None, rotate=None, scale=None, separate=False):
    """Move whole lines (all their rows). Lines attached at one of their positions – at the end or in the middle
    – go along there and taper off softly up to their neighbouring nodes (in the old program edges.EdgeGroup: one soft
    shift per connection, one after the other). separate (Alt): the lines detach from everything else beforehand. -> Geo"""
    choice = [lid for lid in dict.fromkeys(lines) if geo.line(lid) is not None]
    if not choice:
        return geo
    if separate:
        geo = detached(geo, [(lid, k) for lid in choice for k in range(len(geo.line(lid).idx))])
    fn, _lin, _rotate, _f = _motion(push, rotate, scale, True)
    my = set(choice)
    eigen = np.zeros(len(geo.P), bool)
    for lid in choice:
        eigen[geo.line(lid).idx] = True
    user = geo.user()
    # Connections: (other line, its position, row) in the order of the selected lines and their positions
    follow, seen = {}, set()
    for lid in choice:
        for row in dict.fromkeys(int(r) for r in geo.line(lid).idx):
            for o, j in user[row]:
                if o in my or (o, row) in seen:
                    continue
                seen.add((o, row))
                follow.setdefault(o, []).append((j, row))
    P = geo.P.copy()
    for o, links in follow.items():
        ln = geo.line(o)
        ks = sorted(set(node(ln)) | {j for j, _ in links})
        soft = {k: 1.0 - h for k, h in harden(geo, o, ks).items()}
        pts = geo.P[ln.idx].copy()
        for j, row in links:
            d = fn(geo.P[row][None])[0] - geo.P[row]
            if np.linalg.norm(d) > 1e-12:
                moved = {j} | ({0, len(pts) - 1} if ln.closed and j in (0, len(pts) - 1) else set())
                pts = _soft(pts, ks, moved, (), lambda p, d=d: p + d, None, soft)
        P[ln.idx] = pts
    P[eigen] = fn(geo.P[eigen])
    return Geo(P, geo.lines, geo.A)


def welded(geo, positions, location=None, mode="auto"):
    """Make points one (cleanup/welding with selected points): the positions [(line id, position)]
    are pulled to their center (or to location) – as when dragging in point mode, whatever is attached to them goes
    along – and connected there. Both ends of ONE line: it closes. Adjacent positions of a line become one position.
    -> Geo (ValueError if a line would collapse to a point)"""
    rows = list(dict.fromkeys(model.row_from(geo, lid, k) for lid, k in positions))
    if len(rows) < 2:
        return geo
    target = np.mean(geo.P[rows], axis=0) if location is None else np.asarray(location, float)
    first = {}
    for lid, k in positions:
        first.setdefault(model.row_from(geo, lid, k), (lid, k))
    for lid, k in first.values():  # (row numbers stay the same while dragging)
        d = target - geo.P[model.row_from(geo, lid, k)]
        if np.linalg.norm(d) > 1e-12:
            geo = points_dragged(geo, [(lid, k)], push=d, mode=mode)
    user = geo.user()
    stays = max(rows, key=lambda r: (len(user[r]), -r))  # the point with the most attached stays
    geo = model.offset(geo, [stays], [target])
    return model.connected(geo, stays, [r for r in rows if r != stays])


def seam_relocated(geo, lid, position):
    """Put the seam of a closed line at the position: the line then begins and ends there, the old seam is an ordinary
    node (components.roll_closed). Shape, points and connections stay. -> Geo"""
    ln = geo.line(lid)
    n = len(ln.idx)
    assert ln.closed, "only a closed line has a seam"
    m = n - 1
    position = position % m
    if position == 0:
        return geo
    role = lambda a: np.concatenate([a[position:-1], a[:position + 1]])
    kn = {(k - position) % m for k in set(node(ln)) - {n - 1}} | {0, n - 1}
    on_surface = ln.on_surface
    if on_surface is not None and len(on_surface[1]) == n:
        on_surface = (on_surface[0], role(on_surface[1])) + ((role(on_surface[2]),) if len(on_surface) > 2 else ())
    new = replace(ln, idx=role(ln.idx), width=role(ln.width), node=tuple(sorted(kn)), on_surface=on_surface)
    return Geo(geo.P, tuple(new if x.id == lid else x for x in geo.lines), geo.A)
