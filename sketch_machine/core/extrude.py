"""Extrude (X) on the core: pure functions on the geometry block of ONE object, computed relative to the
object. The caller writes the result via Scene.write (one drag: every mouse movement from the start) and closes
the undo step.

Rules (as in the old program, extruding.py):
  - Lines: an offset copy (the same points, connected among themselves like the original) and rail lines
    after extrude.chain_rails; original and copy are split at the rail lines, the rail line
    shares a point with both.
  - Nodes of the line (ends, corners, inserted points, connections): from KINK_RAIL (5 deg) kink or if another
    line hangs there, a rail line (Felix 09.11.: what is drawn is pulled along).
  - Side surfaces (default): like a loft between original and copy, split at hard rail lines - each
    piece between two hard ones is a surface of its own (a box stays angular), soft rail lines only shape it.
    A smooth ring without two hard points becomes a tube. A node is hard from KINK_HARD (15 deg, measured at the
    point), away from the nodes a corner (kink from extrude.CORNER_DEG over a short distance).
  - Extrude surfaces (surface mode): the surface goes with its lines and its painting onto the copy of its
    outline; the border lines stay below as a bottom ring (neighbour surfaces stay attached to it). Side walls only at the border
    of the selected surfaces - between two selected neighbour surfaces none is created.
"""
from dataclasses import replace

import numpy as np

from .. import extrude
from . import surfaces as fk
from . import fill_surface as ff
from . import curve_surface as kf
from . import model
from . import tool as wz
from .move import seam_relocated
from .model import Geo, Line

KINK_RAIL = 5.0  # nodes with a kink from here on get a rail line (below: practically straight through)
KINK_HARD = 15.0  # from here on a rail line at a node is hard: the side surface is split there
STYLE = ("material", "tint", "opacity")  # what the side walls take over from the extruded surface


def outline(fl):
    """Border lines of a surface that can be extruded (curve surface, fill surface) - or None (loft, tube:
    no own outline)."""
    if fl.kind not in (kf.KIND, ff.KIND):
        return None
    return list(dict.fromkeys(i for e in fl.border for i in kf.members(e))) or None


def walls(surfaces):
    """Border lines of the selected surfaces that belong to only one of them (side walls are created there)."""
    number = {}
    for fl in surfaces:
        for lid in outline(fl) or ():
            number[lid] = number.get(lid, 0) + 1
    return [lid for lid, n in number.items() if n == 1]


def _distance(pts, p):
    return wz.next_position(pts, p)[0] if len(pts) >= 2 else float(np.linalg.norm(pts[0] - p))


def _hard_at(chain, p, span):
    """Does the chain have a corner at point p (on it)? The kink over a short distance decides (like the hardness)."""
    arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(chain, axis=0), axis=1))])
    s = arc[int(np.argmin(np.linalg.norm(chain - p, axis=1)))]
    to, whole = extrude.is_closed(chain), arc[-1]

    def at(x):
        if to:
            x %= whole
        elif x < 0 or x > whole:
            return None
        return np.array([np.interp(x, arc, chain[:, j]) for j in range(3)])
    before, after = at(s - span), at(s + span)
    if before is None or after is None:
        return True  # line end
    return extrude._angle(p - before, after - p) >= extrude.CORNER_DEG


def rails(geo, lines, wall, direction, projection):
    """Where the rail lines are created -> (tol, [(point, hard?)]), all relative to the object. lines: what is copied,
    wall: what side walls are created on (line mode: the same). Connected wall lines count as ONE run
    (extrude.chain_rails: an already split copy gets the same rail lines on the next extrusion);
    a rail line close to a node lies exactly on it (its hardness hangs there, and the line is
    not split next to the corner). direction (view to the camera: projection) selects the silhouette for circles."""
    all_items = np.vstack([geo.points(geo.line(i)) for i in lines])
    tol = 1e-5 * max(float(np.linalg.norm(np.ptp(all_items, axis=0))), 1.0)
    wall = [i for i in wall if len(geo.line(i).idx) >= 2]
    if not wall:
        return tol, []
    marks = fk.node_marks(geo, wall)
    extra = [p for p, kink, other in marks if kink >= KINK_RAIL or other]
    drags = [geo.points(geo.line(i)) for i in wall]
    raw = extrude.chain_rails(drags, np.asarray(direction, float), np.asarray(projection, float), tol, extra)
    node = []
    for i in wall:
        ln = geo.line(i)
        pts = geo.points(ln)
        span = extrude.CORNER_SPAN * float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
        node += [(pts[k], span) for k in wz.node(ln)]
    points = []
    for r in raw:
        best = min(node, key=lambda kn: np.linalg.norm(kn[0] - r), default=None)
        q = best[0] if best is not None and np.linalg.norm(best[0] - r) < best[1] else r
        if all(np.linalg.norm(q - o) > 1e-12 for o in points):
            points.append(np.asarray(q, float).copy())
    chains = [k for k, _seams in extrude.chains(drags, tol)]
    out = []
    for r in points:
        near = [kink for p, kink, _a in marks if np.linalg.norm(p - r) <= max(tol * 10, 1e-9)]
        if near:
            hard = max(near) >= KINK_HARD
        else:
            chain = min(chains, key=lambda k: _distance(k, r))
            length = float(np.linalg.norm(np.diff(chain, axis=0), axis=1).sum())
            hard = _hard_at(chain, r, extrude.CORNER_SPAN * length)
        out.append((r, hard))
    return tol, out


def _node_at(geo, lid, p, tol):
    """Position of the line at point p (an existing point within tol becomes a node, otherwise one is inserted) ->
    (Geo, position) or (geo, None): p does not lie on the line."""
    ln = geo.line(lid)
    pts = geo.points(ln)
    d, i, t = wz.next_position(pts, p)
    if d > tol:
        return geo, None
    near = [k for k in (i, i + 1) if np.linalg.norm(pts[k] - p) <= tol]
    if near:
        k = min(near, key=lambda j: np.linalg.norm(pts[j] - p))
        if ln.closed and k == len(ln.idx) - 1:
            k = 0
        if 0 < k < len(ln.idx) - 1 and k not in ln.node:
            geo = wz._replaced(geo, replace(ln, node=tuple(sorted(set(ln.node) | {k}))))
        return geo, k
    return wz.point_pasted(geo, lid, i, t)


def _split_at(geo, lid, positions, new_id):
    """Split the line at the inner positions (from the back: lid keeps the start) -> (Geo, pieces in running direction)."""
    pieces = [lid]
    for s in sorted({k for k in positions if 0 < k < len(geo.line(lid).idx) - 1}, reverse=True):
        new = new_id()
        geo, _e = wz.split(geo, lid, s, new)
        pieces.insert(1, new)
    return geo, pieces


def extruded(geo, surfaces, lines, offset, plan, new_id, name, with_surfaces=True, selected=(), projection=None):
    """The extrusion by offset (relative to the object) -> (Geo, surfaces, line ids of the copy). lines: what is copied
    (surface mode: all border lines of the selected surfaces selected [surface id]); plan = rails(...). new_id():
    identifier, name(): name of the next side surface."""
    tol, points = plan
    d = np.asarray(offset, float)
    selected = list(selected)
    sel = [fl for fl in surfaces if fl.id in selected]
    wall = walls(sel) if sel else list(lines)
    # 1. nodes at the rail lines (on the wall lines), their rows
    row_ids = []  # per rail line: (row in the original or None, hard?)
    for r, hard in points:
        row = None
        for lid in wall:
            geo, k = _node_at(geo, lid, r, tol)
            if k is not None:
                row = int(geo.line(lid).idx[k]) if row is None else row
        row_ids.append((row, hard))
    # 2. line mode: the seam of closed lines onto a rail line (otherwise a superfluous piece); the
    # borders of surfaces stay as they are (the surface hangs on them)
    at_rails = {z for z, _h in row_ids if z is not None}
    for lid in wall:
        ln = geo.line(lid)
        if not sel and ln.closed:
            users = [k for k in range(len(ln.idx) - 1) if int(ln.idx[k]) in at_rails]
            if users:
                geo = seam_relocated(geo, lid, users[0])
    # 3. split
    replaced = {}
    for lid in wall:
        ln = geo.line(lid)
        ks = [k for k in range(1, len(ln.idx) - 1) if int(ln.idx[k]) in at_rails]
        geo, pieces = _split_at(geo, lid, ks, new_id)
        if len(pieces) > 1:
            replaced[lid] = tuple(pieces)
    if replaced:
        surfaces = wz.surfaces_with_replacement(surfaces, replaced)
    parts = lambda ids: [s for i in ids for s in replaced.get(i, (i,))]
    wall, lines = parts(wall), parts(lines)
    # 4. the copy: the same positions, connected among themselves like the original
    old_items = np.unique(np.concatenate([geo.line(i).idx for i in lines]))
    after = {int(z): len(geo.P) + j for j, z in enumerate(old_items)}
    P = np.vstack([geo.P, geo.P[old_items] + d])
    tab = np.full(len(geo.P), -1, np.int32)
    tab[old_items] = np.arange(len(geo.P), len(geo.P) + len(old_items))
    # A node of the copy that lies exactly on a node of another line IS this point (topology.py: the
    # copies of two separately extruded legs of an L meet at the corner)
    welded = _welded(geo, lines, old_items, d, tol)
    for z, target in welded.items():
        tab[z] = after[z] = target
    copy_from, new_lin = {}, []
    for lid in lines:
        ln = geo.line(lid)
        cid = new_id()
        copy_from[lid] = cid
        data = {k: v for k, v in ln.data.items() if k != wz.ORIGIN}
        new_lin.append(Line(cid, tab[ln.idx], ln.width, ln.node, None, data))
    lines_new = list(geo.lines) + new_lin
    # 5. surface mode: lines on the selected surfaces go along (their ends at the border hang on the copy)
    inner = {}
    for fl in sel:
        border = set(parts(outline(fl) or ()))
        for ln in geo.on_surface(fl.id):
            if ln.id not in border:
                inner[ln.id] = ln
    if inner:
        border_rows = set(after)
        free = set()
        for i, ln in inner.items():
            free |= {int(z) for z in ln.idx if int(z) not in border_rows}
        free = sorted(free)
        P[free] = P[free] + d
        lines_new = [replace(ln, idx=np.array([after.get(int(z), int(z)) if int(z) in border_rows else int(z)
                                                for z in ln.idx], np.int32)) if ln.id in inner else ln
                      for ln in lines_new]
    geo = Geo(P, tuple(lines_new), None if geo.A is None else np.vstack([geo.A, geo.A[old_items]]))  # (rotation, size: like the original)
    # 6. rail lines (width: that of the profile where they attach)
    rail_at = {}
    width = float(np.mean([float(geo.line(i).width.mean()) for i in lines])) if lines else 0.02
    for row, _hard in row_ids:
        if row is None or row not in after or row in rail_at:
            continue
        existing = _line_between(geo, row, after[row], tol) if row in welded else None
        if existing is not None:  # a rail line is already there (a leg next to it was already extruded)
            rail_at[row] = existing
            continue
        rid = new_id()
        b = fk._width_near(geo, lines, geo.P[row], width)
        geo = model.with_line(geo, rid, np.array([geo.P[row], geo.P[after[row]]]), width=b,
                               users={0: row, 1: after[row]})
        rail_at[row] = rid
    # 7. the selected surfaces onto the copy of their outline
    if sel:
        top = {i: (copy_from[i],) for i in copy_from}
        new = []
        for fl in surfaces:
            if fl.id in selected:
                fl = wz._converted(wz.surfaces_with_replacement((fl,), top)[0], lambda p: np.asarray(p, float) + d)
            new.append(fl)
        surfaces = tuple(new)
    # 8. side walls between original and copy, split at hard rail lines
    if with_surfaces:
        style = {k: sel[0].settings[k] for k in STYLE if sel and k in sel[0].settings}
        hard = {z for z, h in row_ids if z is not None and h}
        new_items = []
        for group in _groups(geo, wall, hard):
            rows = {int(z) for i in group for z in (geo.line(i).idx[0], geo.line(i).idx[-1])}
            lengthwise = [rail_at[z] for z in sorted(rows) if z in rail_at]
            new_geo, fl, _kind = fk.loft(geo, new_id(), name(), [group, [copy_from[i] for i in group]], new_id,
                                    projection=projection, lengthwise=lengthwise)
            if fl is None:
                continue  # (no surface possible here: the lines stay)
            geo = new_geo
            if style:
                fl = replace(fl, settings=dict(fl.settings, **style))
            new_items.append(fl)
        surfaces = tuple(surfaces) + tuple(new_items)
    if welded:  # (the rows of the copy that are an existing point are named by nobody any more)
        geo = model._densified(geo.P, model.with_junction(geo.lines, list(welded.values())), geo.A)
    return geo, tuple(surfaces), [copy_from[i] for i in lines]


def _welded(geo, lines, old_items, d, tol):
    """{row of the original: existing row} for the nodes of the copy that lie exactly (tol) on a node of another
    line. At most one connection per node; two positions of the same copy never become one point."""
    own = set(lines)
    node = sorted({int(ln.idx[k]) for ln in geo.lines if ln.id not in own for k in wz.node(ln)} - set(old_items.tolist()))
    if not node:
        return {}
    Q = geo.P[node]
    out, assign = {}, set()
    for z in sorted({int(geo.line(i).idx[k]) for i in lines for k in wz.node(geo.line(i))}):
        dist = np.linalg.norm(Q - (geo.P[z] + d), axis=1)
        j = int(np.argmin(dist))
        if dist[j] <= tol and node[j] not in assign:
            out[z] = node[j]
            assign.add(node[j])
    return out


def _line_between(geo, a, b, tol):
    """A straight line from row a to row b (in either direction) - or None."""
    for lid, _k in geo.user()[a]:
        ln = geo.line(lid)
        if {int(ln.idx[0]), int(ln.idx[-1])} != {a, b}:
            continue
        pts = geo.points(ln)
        if wz.next_position(pts[[0, -1]], pts[len(pts) // 2])[0] <= tol * 10 if len(pts) > 2 else True:
            return lid
    return None


def _groups(geo, wall, hard):
    """Wall pieces that get a side surface: pieces that meet at an end that is not a hard
    rail line (and where exactly two wall pieces end) belong together. -> [[line id]]"""
    ends = {}
    for lid in wall:
        ln = geo.line(lid)
        for z in {int(ln.idx[0]), int(ln.idx[-1])}:
            ends.setdefault(z, []).append(lid)
    root = {lid: lid for lid in wall}

    def find(x):
        while root[x] != x:
            root[x] = root[root[x]]
            x = root[x]
        return x
    for z, users in ends.items():
        if z not in hard and len(users) == 2:
            root[find(users[0])] = find(users[1])
    out = {}
    for lid in wall:
        out.setdefault(find(lid), []).append(lid)
    return list(out.values())
