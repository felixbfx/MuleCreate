"""Creating surfaces on the core (wave 3c, PLAN_2 C4): F (curve surface, otherwise fill surface), Alt+F (curve
surface), fill surface, loft (Shift+F, also through selected partial pieces).

Pure functions: they compute on the geometry block of ONE object and return new blocks and records; the caller
writes them through Scene.write and closes the undo step. A surface hangs only on lines of its object (island rule):
if the selected lines lie in several objects, the foreign ones are doubled into the object with the most
(decision 24.11.: the copy remembers its origin but does not follow the original).

The gap rule (as in the old program, vp/surface_ops._close_outline): open ends of the selected lines are closed
pairwise, the nearest pair of different pieces first (fill.close_open_ends). If the gap is shorter than
GAP of the shorter line, the ends become ONE point (they meet in the middle; an end with another line already
attached stays put, the other runs softly toward it on its last piece), otherwise a straight line bridges the gap.
"""
from dataclasses import replace

import numpy as np

from .. import components, fill
from .. import patch as patch_geo
from . import move, model
from . import fill_surface as ff
from . import curve_surface as kf
from . import tool as wz

GAP = 0.02  # gap shorter than this fraction of the shorter line: shared point instead of bridge (GAP_SNAP)


def surfaces_name(core, basis, also=()):
    """basis, basis_1 … – the first name that no surface of the scene carries (and none from also)."""
    assign = {fl.name for o in core.objects.values() if o.kind == "lines" for fl in o.surfaces} | set(also)
    name, n = basis, 0
    while name in assign:
        n += 1
        name = f"{basis}_{n}"
    return name


def in_a_object(core, lines):
    """Bring selected lines [(object id, line id)] into ONE object: the one with the most of them (tie: the
    first). Foreign lines are doubled there (tool.doubled, origin remembered); where an end of a copy
    lies exactly on a point of the object, it becomes that point. -> (object id, geometry, line ids in the
    order of the selection, number of copies) or None."""
    lines = [(oid, lid) for oid, lid in dict.fromkeys(lines)
              if getattr(core.objects.get(oid), "kind", None) == "lines" and core.objects[oid].geo.line(lid) is not None]
    if not lines:
        return None
    number = {}
    for oid, _lid in lines:
        number[oid] = number.get(oid, 0) + 1
    home = max(number, key=lambda oid: (number[oid], -list(number).index(oid)))
    target = core.objects[home]
    geo, out, copies = target.geo, [], 0
    for oid, lid in lines:
        if oid == home:
            out.append(lid)
            continue
        new = core.new_id()
        geo = wz.doubled(core.objects[oid], lid, _WithGeo(target, geo), new)
        ln = geo.line(new)
        for k in (0, len(ln.idx) - 1):
            geo = wz.connected_at(geo, geo.P[geo.line(new).idx[k]], wz.TOL / target.transform.size)
        out.append(new)
        copies += 1
    return home, geo, out, copies


class _WithGeo:
    """An object with other geometry, for tool.doubled (reads only transform and geo)."""

    def __init__(self, o, geo):
        self.id, self.transform, self.geo = o.id, o.transform, geo


def _ends(geo, lids):
    """{line id: (row start, row end)} – a closed line: both the same."""
    out = {}
    for lid in lids:
        ln = geo.line(lid)
        out[lid] = (int(ln.idx[0]), int(ln.idx[-1]))
    return out


def _length(geo, lid):
    return float(np.linalg.norm(np.diff(geo.points(geo.line(lid)), axis=0), axis=1).sum())


def gaps_closed(geo, lids, new_id, gap=GAP):
    """The gap rule (module head) on the lines lids. new_id(): id for a bridge.
    -> (geometry, line ids including bridges, number of bridges, number of joined points)"""
    ends = _ends(geo, lids)
    where = {}
    for lid, (a, b) in ends.items():
        n = len(geo.line(lid).idx)
        where.setdefault(a, (lid, 0))
        where.setdefault(b, (lid, n - 1))
    pairs = fill.close_open_ends({lid: (a, b, 0.0) for lid, (a, b) in ends.items()},
                                 {z: geo.P[z].copy() for z in where})
    pairs = [(where[p], where[q]) for p, q in pairs]  # (via line and position: row numbers only hold within one block)
    out, bridges, connected = list(lids), 0, 0
    for (la, ka), (lb, kb) in pairs:
        za, zb = model.row_from(geo, la, ka), model.row_from(geo, lb, kb)
        pa, pb = geo.P[za].copy(), geo.P[zb].copy()
        if float(np.linalg.norm(pa - pb)) < gap * min(_length(geo, la), _length(geo, lb)) and la != lb:
            user = geo.user()
            fixed_a, fixed_b = len(user[za]) >= 2, len(user[zb]) >= 2  # already connected to others: stays put
            target = pa if fixed_a else pb if fixed_b else (pa + pb) / 2
            for lid, k, here, fixed_ in ((la, ka, pa, fixed_a), (lb, kb, pb, fixed_b)):
                if not fixed_ and np.linalg.norm(target - here) > 0:
                    geo = move.points_dragged(geo, [(lid, k)], push=target - here, mode="soft")
            geo = model.connected(geo, model.row_from(geo, la, ka), model.row_from(geo, lb, kb))
            connected += 1
        else:
            ba, bb = geo.line(la).width[ka], geo.line(lb).width[kb]
            lid = new_id()
            geo = model.with_line(geo, lid, np.array([pa, pb]), width=np.array([ba, bb], float),
                                   users={0: za, 1: zb})
            out.append(lid)
            bridges += 1
    return geo, out, bridges, connected


def curve_surface(geo, fid, name, lids):
    """Curve surface from border lines -> (record, folds?) or None (no closed outline). Folds: the grid
    of the four corners flips over (outline kinked inward: L, U, star) – then F takes a fill surface."""
    fl = kf.create(geo, fid, name, list(lids))
    if fl is None:
        return None
    pts = [geo.points(geo.line(i)) for i in lids]
    order = [tuple(x) for x in fl.data["order"]]
    loop = patch_geo.loop_points(pts, order)[0]
    if np.linalg.matrix_rank(loop - loop[0], tol=1e-6 * max(float(np.abs(loop - loop[0]).max()), 1e-300)) < 2:
        return None  # (everything on one straight line: there and back, no surface)
    rows, _spec = patch_geo.build_rows(pts, order, arc=True)
    return fl, patch_geo.folds(np.array(rows)) != 0


def outlines(geo, lids):
    """Closed outlines of the lines lids -> [[(line id, flipped?)]] in running direction, or a text why
    not (branched; encloses nothing). An outline without area (a straight line there and back) does not count."""
    ends = _ends(geo, lids)
    groups = fill.cycles_in([(lid, a, b) for lid, (a, b) in ends.items()])
    loops = [fill.order_cycle(g) for g in groups]
    if not loops or any(loop is None for loop in loops):
        return "branched"
    points = lambda loop: np.vstack([geo.points(geo.line(lid))[::-1] if um else geo.points(geo.line(lid))
                                     for lid, um in loop])
    loops = [loop for loop in loops if not fill.is_degenerate(points(loop))]
    return loops or "empty"


def fill_surfaces(geo, loops, new_id, name):
    """One fill surface per outline -> [record]. name(): the next free name."""
    out = []
    for loop in loops:
        fl = ff.create(geo, new_id(), name(), [(lid, bool(um)) for lid, um in loop])
        if fl is not None:
            out.append(fl)
    return out


# ------------------------------------------------------------------------------------------------ Loft (Shift+F)

KINK_LENGTHWISE = 5.0  # at a node of the first cut with this much kink (or another line) a longitudinal line arises
LOFT_TOL = 0.003  # this close (fraction of the size) a line lies "on the loft" (LOFT_BIND_TOL)


def cuts_from(geo, lids):
    """Selected lines -> cross-sections: lines that share a point at their ends are ONE cross-section (in the order
    of the selection). -> [[line id]] or None (a cross-section branches)."""
    groups = []
    ends = {lid: {int(geo.line(lid).idx[0]), int(geo.line(lid).idx[-1])} for lid in lids}
    for lid in lids:
        hit = [i for i, g in enumerate(groups) if any(ends[lid] & ends[x] for x in g)]
        if not hit:
            groups.append([lid])
            continue
        new = [x for i in hit for x in groups[i]] + [lid]
        users = hit[0]
        groups = [g for i, g in enumerate(groups) if i not in hit]
        groups.insert(users, new)
    from . import loft_surface as lf
    if any(lf._source(geo, g) is None for g in groups):
        return None
    return groups


def node_marks(geo, lids):
    """Nodes of the lines lids: [(point, kink in degrees, is another line attached?)]:
    the kink at the point is measured over the whole edge pieces to the neighbouring nodes (components.kink_deg – a
    rounding does not fake one), only between the lines lids themselves (junction of two selected lines = their kink,
    the pair rule of shapes._pairs_at); a free end counts as 180°. The seam of a closed line is only then
    a position with a kink if the line has further nodes there (a drawn circle does not kink at its seam)."""
    from . import shapes
    ids, user, out = set(lids), geo.user(), []
    for lid in lids:
        ln = geo.line(lid)
        n = len(ln.idx)
        if n < 2:
            continue
        for k in wz.node(ln):
            if ln.closed and k == n - 1:
                continue  # (the seam counts once)
            z = int(ln.idx[k])
            foreign = {i for i, _j in user[z] if i not in ids}
            pairs = shapes._pairs_at(geo, z, foreign)
            if not pairs and not ln.closed and k in (0, n - 1):
                kink = 180.0
            else:
                kink = max((components.kink_deg(shapes._side(geo, geo.P, a), shapes._side(geo, geo.P, b))
                             for a, b in pairs), default=0.0)
            out.append((geo.P[z].copy(), kink, bool(foreign)))
    return out


def _line_along(geo, pts, tol):
    """A line of the block that lies entirely on the polyline pts and covers it from end to end – or None."""
    a, b = pts[0], pts[-1]
    for ln in geo.lines:
        q = geo.points(ln)
        if not ((np.linalg.norm(q[0] - a) <= tol and np.linalg.norm(q[-1] - b) <= tol) or
                (np.linalg.norm(q[0] - b) <= tol and np.linalg.norm(q[-1] - a) <= tol)):
            continue
        probe = q[np.linspace(0, len(q) - 1, min(len(q), 9)).astype(int)]
        if all(wz.next_position(pts, p)[0] <= tol for p in probe):
            return ln.id
    return None


def _width_near(geo, lids, p, fallback):
    best = None
    for lid in lids:
        ln = geo.line(lid)
        d = np.linalg.norm(geo.points(ln) - p, axis=1)
        k = int(np.argmin(d))
        if best is None or d[k] < best[0]:
            best = (d[k], float(ln.width[k]))
    return best[1] if best is not None else fallback


def loft(geo, fid, name, cuts, new_id, wrap=False, projection=None, width=0.02, lengthwise=None, goes_on=False):
    """Loft through the cross-sections cuts ([[line id]] in order) -> (geometry, record, text) or
    (None, None, text of the error). As in the old program (create_loft + add_loft_rails + loft_to_patch):
      - Longitudinal lines as real lines: for open ones the two side edges, for closed ones by the rule of extruding
        (corners, about every 90°, two on the silhouette toward the view) and at every node of the first cut with a
        kink from KINK_LENGTHWISE or another line; where a cut crosses them, they share a point with it. If a line
        already lies there, it is the longitudinal line. lengthwise: if the longitudinal lines exist already
        (extruding: the connecting lines that meet both cuts in a common point), exactly they are it – no further one.
        goes_on: the loft continues one that ends at the first cut (straight loft): a closed one takes over only the
        longitudinal lines arriving there.
      - An open loft (no tube, no ring) becomes a curve surface: border = first cut, side line, last
        cut, other side line; the middle cuts (and further longitudinal lines) lie on it, at their location in the
        loft – they shape it (otherwise the border would stretch like a tent).
    All relative to the object; projection: view direction relative to the object."""
    from .. import loft as loft_geo
    from . import loft_surface as lf
    secs = [lf._source(geo, g) for g in cuts]
    if any(s is None for s in secs):
        return None, None, "branched"
    if len(secs) < (3 if wrap else 2):
        return None, None, "zu wenige"
    aligned, closed = loft_geo.prepare(secs)
    aligned = np.asarray(aligned, float)
    k_ = len(aligned)
    border = [g[0] if len(g) == 1 else tuple(g) for g in cuts]
    data = {"sources": tuple(range(k_)), "rails": (), "span": loft_geo.SPAN_SAMPLES, "wrap": bool(wrap), "closed": bool(closed),
             "fixed": ()}
    fl0 = model.Surface(fid, lf.KIND, name, tuple(border), lf.data_from(data))
    e = lf.compute(fl0, geo)
    if e is None:
        return None, None, "keine Form"
    g = np.asarray(e.basis, float)
    size = max(float(np.linalg.norm(np.ptp(g.reshape(-1, 3), axis=0))), 1e-9)
    tol = LOFT_TOL * size
    ring0 = g[0]
    m = g.shape[1]
    if lengthwise is not None:
        rails = []
        for rid in lengthwise:  # (per longitudinal line the column at which it meets the first cut)
            q = geo.points(geo.line(rid))
            d0, d1 = np.linalg.norm(ring0 - q[0], axis=1), np.linalg.norm(ring0 - q[-1], axis=1)
            rails.append((rid, int(np.argmin(d0 if d0.min() <= d1.min() else d1))))
        return _loft_done(geo, fid, name, cuts, rails, g, m, size, closed, wrap, border, data, k_)
    direction = aligned[1 if wrap else -1].mean(axis=0) - aligned[0].mean(axis=0)
    cols = set() if goes_on and closed else set(loft_geo.rail_columns(
        aligned, closed, direction, np.asarray(projection, float) if projection is not None else np.array([0.0, 0.0, 1.0])))
    for p, kink, other in node_marks(geo, cuts[0]):
        if other or kink >= KINK_LENGTHWISE and not (goes_on and closed):
            d = np.linalg.norm(ring0 - p, axis=1)
            if d.min() <= 0.02 * max(float(np.linalg.norm(np.ptp(ring0, axis=0))), 1e-9):
                cols.add(int(np.argmin(d)))
    span = data["span"]
    sequence = list(range(k_)) + ([0] if wrap and k_ >= 3 else [])  # (ring: the first cut closes again)
    rails = []
    for col in sorted(cols):
        pts = g[:, col]
        existing = _line_along(geo, pts, tol)
        if existing is not None:
            rails.append((existing, col))
            continue
        widths = [(k * span, _width_near(geo, cuts[q], pts[k * span], width)) for k, q in enumerate(sequence)
                   if k * span < len(pts)]
        b = np.interp(np.arange(len(pts)), [r for r, _w in widths], [w for _r, w in widths])
        rid = new_id()
        geo = model.with_line(geo, rid, pts.copy(), width=b)
        for k, q in enumerate(sequence):  # where a cut crosses the longitudinal line: a shared point
            row = k * span
            if row >= len(pts):
                continue
            p = pts[row]
            near = [(wz.next_position(geo.points(geo.line(i)), p)[0], i) for i in cuts[q]]
            d, lid = min(near)
            if d > tol:
                continue
            geo, j = wz.node_at(geo, lid, p)
            geo, kr = wz.node_at(geo, rid, p)
            za, zb = model.row_from(geo, lid, j), model.row_from(geo, rid, kr)
            if za != zb:
                geo = model.connected(geo, za, zb)
        rails.append((rid, col))
    return _loft_done(geo, fid, name, cuts, rails, g, m, size, closed, wrap, border, data, k_)


def _loft_done(geo, fid, name, cuts, rails, g, m, size, closed, wrap, border, data, k_):
    """The loft with its longitudinal lines rails [(line id, column)]: open a curve surface, otherwise tube or ring."""
    from . import loft_surface as lf
    if not closed and not wrap:
        return _loft_as_curve_surface(geo, fid, name, cuts, rails, g, m, size)
    # Tube and ring: the longitudinal lines lie on the loft (as in the old program, where they were bound to their column
    # on matching) – they shape it at their column (loft_surface._rails_uv); following binds them
    free = {r for r, _c in rails if geo.line(r).on_surface is None}
    if free:
        geo = model.Geo(geo.P, tuple(replace(ln, on_surface=(fid, np.zeros((0, 2)))) if ln.id in free else ln
                                      for ln in geo.lines), geo.A)
    border = border + [r for r, _c in rails]
    data = dict(data, rails=tuple((k_ + i, col) for i, (_r, col) in enumerate(rails)))
    return geo, model.Surface(fid, lf.KIND, name, tuple(border), lf.data_from(data)), \
        "ring" if wrap else "tube" if closed else "loft"


def _loft_as_curve_surface(geo, fid, name, cuts, rails, g, m, size):
    """Open loft -> curve surface (old: loft_to_patch). See loft()."""
    from .. import loft as loft_geo
    sides = {col: rid for rid, col in rails if col in (0, m - 1)}
    if set(sides) != {0, m - 1}:
        return None, None, "side_lines"
    border = list(cuts[0]) + [sides[m - 1]] + list(cuts[-1]) + [sides[0]]
    pts = [geo.points(geo.line(i)) for i in border]
    order = patch_geo.order_loop(pts)
    if order is None:
        return None, None, "kein umriss"
    corners = [g[0, 0], g[0, -1], g[-1, -1], g[-1, 0]]
    order = patch_geo.keep_direction(pts, order, corners)
    spec = patch_geo.spec_for_points(pts, order, corners)
    rows, spec = patch_geo.build_rows(pts, order, spec, arc=True)
    fl = model.Surface(fid, kf.KIND, name, tuple(border), {
        "order": tuple((int(i), bool(f)) for i, f in order), "corners": tuple((int(j), float(t)) for j, t in spec),
        "arc": True, "net": None})
    rp, mp = np.asarray(rows).shape[:2]
    rl, ml = g.shape[:2]
    on_surface = {}
    for group in cuts[1:-1]:  # middle cuts: entirely on the surface
        for lid in group:
            on_surface[lid] = (loft_geo.bind(geo.points(geo.line(lid)), None, False, LOFT_TOL * size, g=g)[0], None)
    for rid, col in rails:
        if col not in (0, m - 1) and rid not in on_surface:
            uv, on = loft_geo.bind(geo.points(geo.line(rid)), None, False, LOFT_TOL * size, g=g)
            on_surface[rid] = (uv, on)
    new = []
    for ln in geo.lines:
        if ln.id in on_surface:
            uv, on = on_surface[ln.id]
            uvp = np.stack([uv[:, 0] * (rp - 1) / max(rl - 1, 1), uv[:, 1] * (mp - 1) / max(ml - 1, 1)], axis=1)
            ln = replace(ln, on_surface=(fid, uvp) if on is None or on.all() else (fid, uvp, on))
        new.append(ln)
    return model.Geo(geo.P, tuple(new), geo.A), fl, "curve_surface"


KINK_HARD = 15.0  # from this kink a longitudinal line is hard: the loft is split there into separate surfaces


def hard_parts(geo, cuts, new_id, wrap=False):
    """Hard points of the first cut (nodes with a kink from KINK_HARD, no free end): all cuts are split there
    (at the corresponding position, snapped to an own node nearby), and between two hard points one separate loft
    arises each. -> (geometry, replacement for the surfaces of the
    object, [cuts per part]) or (geo, {}, None): cannot be split (ring; closed only from two hard points;
    a cut does not fit)."""
    from .. import loft as loft_geo
    from . import move
    from . import loft_surface as lf
    geo0 = geo
    if wrap:
        return geo, {}, None
    secs = [lf._source(geo, g) for g in cuts]
    aligned, closed = loft_geo.prepare(secs)
    aligned = np.asarray(aligned, float)
    m = aligned.shape[1]
    size = max(float(np.linalg.norm(np.ptp(aligned[0], axis=0))), 1e-9)
    cols = set()
    for p, kink, _other in node_marks(geo, cuts[0]):
        if not KINK_HARD <= kink < 179.0:
            continue
        d = np.linalg.norm(aligned[0] - p, axis=1)
        col = int(np.argmin(d))
        if d[col] <= 0.03 * size and (closed or 0 < col < m - 1):
            cols.add(col)
    cols = sorted(cols)
    if not cols or (closed and len(cols) < 2):
        return geo, {}, None
    tol = 1e-6 * size
    replaced, groups, stitched = {}, [list(g) for g in cuts], set()
    for k, group in enumerate(groups):
        sec_size = max(float(np.linalg.norm(np.ptp(aligned[k], axis=0))), 1e-9)
        for col in cols:
            p = aligned[k][col]
            node = [geo.P[geo.line(lid).idx[j]] for lid in group for j in wz.node(geo.line(lid))]
            near = min(node, key=lambda q: float(np.linalg.norm(q - p)), default=None)
            if near is not None and np.linalg.norm(near - p) <= 0.05 * sec_size:
                p = near  # there the cut itself has a point (its corner)
            for lid in list(group):
                ln = geo.line(lid)
                if wz.next_position(geo.points(ln), p)[0] > tol + 1e-6 * sec_size:
                    continue
                geo, j = wz.node_at(geo, lid, p, tol=tol + 1e-6 * sec_size, hold=True)
                ln = geo.line(lid)
                if ln.closed and lid not in stitched:
                    geo = move.seam_relocated(geo, lid, j)  # (the first position becomes the seam; the next one opens)
                    stitched.add(lid)
                elif 0 < j < len(ln.idx) - 1:
                    new = new_id()
                    geo, e = wz.split(geo, lid, j, new)
                    group.insert(group.index(lid) + 1, new)
                    for old, pieces in list(replaced.items()):  # (a piece is split further: the chain grows)
                        if lid in pieces:
                            i = pieces.index(lid)
                            replaced[old] = pieces[:i + 1] + (new,) + pieces[i + 1:]
                    if not any(lid in s for s in replaced.values()):
                        replaced[lid] = e[lid]
                break
    bounds = cols if closed else [0] + cols + [m - 1]
    span = [(bounds[i], bounds[(i + 1) % len(bounds)]) for i in range(len(bounds) if closed else len(bounds) - 1)]
    inner = lambda col, a, b: a < col < b if a < b else (col > a or col < b)
    parts = []
    for a, b in span:
        part = []
        for k, group in enumerate(groups):
            selected = [lid for lid in group if inner(int(np.argmin(np.linalg.norm(
                aligned[k] - geo.points(geo.line(lid))[len(geo.line(lid).idx) // 2], axis=1))), a, b)]
            if not selected or lf._source(geo, selected) is None:
                return geo0, {}, None  # (does not fit – very unevenly distributed: better unsplit)
            part.append(selected)
        parts.append(part)
    return geo, replaced, parts
