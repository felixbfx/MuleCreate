"""The curve surface on the new model - computed with the existing compute cores (patch.py, patchnet.py,
loft.py, netsurf.py).

What the surface is:
    definition          border (line ids), data["order"] (order and direction in the outline), data["corners"]
    not computable      data["net"]: which net line lies on which row/column and at which position each
                        grid point hangs on its line (fis) - this depends on how the surface came about;
                        data["shape"] (plus data["hard"]): the last REST SHAPE and the hardness of its net lines,
                        as long as none can be computed from the lines (a border line is missing, the net is not
                        in order) - in Mule "the last shape stays". The lines that lie on the surface
                        keep shaping it even then: only the first stage of the computation (_rest) is held,
                        the second (_deformed) runs as always. A surface follows the lines it is bound to.
    derived             the computation result (compute): grid, hardness of the net lines, curves of the net - one per
                        surface and geometry block (model.result)

What a line has to do with the surface is stored on the LINE (Line.on_surface = (surface id, uv)): if the line is deleted,
the binding is gone - there is no list on the surface that someone would have to clean up.

A line on the surface SHAPES it (as in Mule, Scene._sync_drivers): its place in the surface parameter (uv) stays when
it is moved - that is where the surface meets it. The grid is the rest shape from border and net lines plus a smooth
displacement by all lines resting on it (netsurf.solve). The surface therefore never moves a point of a line;
its follow changes at most bindings (uv) in the geometry. Only painting follows the surface (paint layer, still
missing).

What "connected" means is in the point table: a net line hangs on the border if its end rows are rows of a
border line; two net lines cross if they share a row. Point IDs and a reconciliation do not occur.

Deliberately not in the draft (to be carried over in the rebuild): net lines made of several pieces (chains), the deforming
of the surface by resting lines (netsurf.solve), carrying along the positions when a border line gets more points
(here it is redistributed then), split lines (split_map), resolution/display net.
"""
from dataclasses import replace

import numpy as np

from .. import components, loft, netsurf, patch as patch_geo, patchnet

from . import model
from .model import COUNTER, Result, Surface, readonly

KIND = "curve_surface"
BIND_TOL = 0.003  # this close (share of the surface size) a line counts as "on the surface" (like LOFT_BIND_TOL)


def members(entry):
    """An entry in border or in the net is a line or a chain of lines (a split line: its pieces
    in running direction). -> tuple of the line ids"""
    return tuple(int(i) for i in entry) if isinstance(entry, (tuple, list)) else (int(entry),)


def chain(geo, ids):
    """Points of a chain of lines (each turned so that it starts at the end of the previous one; the joint point once) ->
    (points, rows, [(line id, position in the chain per own position)]) or None if a line is missing."""
    lns = [geo.line(i) for i in ids]
    if not lns or any(ln is None or len(ln.idx) < 2 for ln in lns):
        return None
    P, d = geo.P, lambda a, b: float(np.linalg.norm(geo.P[a] - geo.P[b]))
    rows = lns[0].idx
    before = True
    if len(lns) > 1:  # turn the first piece so that it fits the second
        nxt = lns[1].idx
        if min(d(rows[0], nxt[0]), d(rows[0], nxt[-1])) < min(d(rows[-1], nxt[0]), d(rows[-1], nxt[-1])):
            rows, before = rows[::-1], False
    at = np.arange(len(rows))
    pieces = [(lns[0].id, at if before else at[::-1])]
    for ln in lns[1:]:
        before = d(ln.idx[0], rows[-1]) <= d(ln.idx[-1], rows[-1])
        q = ln.idx if before else ln.idx[::-1]
        at = np.arange(len(rows) - 1, len(rows) - 1 + len(q))
        pieces.append((ln.id, at if before else at[::-1]))
        rows = np.concatenate([rows, q[1:]])
    return P[rows], rows, pieces


def border_ids(fl):
    return [i for e in fl.border for i in members(e)]


def create(geo, fid, name, lines_ids):
    """Record of a curve surface from border lines of the object - or None (no closed outline). The net is laid by
    the follow (Scene.write)."""
    pts = [geo.points(geo.line(i)) for i in lines_ids]
    order = patch_geo.order_loop(pts)
    if order is None:
        return None
    _rows, spec = patch_geo.build_rows(pts, order, arc=True)
    if spec is None:
        return None
    return Surface(fid, KIND, name, tuple(lines_ids), {
        "order": tuple((int(i), bool(f)) for i, f in order), "corners": tuple((int(j), float(t)) for j, t in spec),
        "arc": True, "net": None})


def data_from(d):
    """data from the file (lists -> the shapes of the store)."""
    net = d.get("net")
    if net is not None:
        net = {"r": int(net["r"]), "m": int(net["m"]), "u": tuple((members(i), int(at)) for i, at in net["u"]),
                "v": tuple((members(i), int(at)) for i, at in net["v"]),
                "fis": tuple((int(n), readonly(fi)) for n, fi in net["fis"])}
    return {"order": tuple((int(i), bool(f)) for i, f in d["order"]),
            "corners": tuple((int(j), float(t)) for j, t in d["corners"]), "arc": bool(d.get("arc", True)), "net": net,
            **({"shape": readonly(d["shape"])} if d.get("shape") is not None else {}),
            **({"hard": tuple(readonly(h) for h in d["hard"])} if d.get("hard") is not None else {})}


def _sides(fl, geo):
    chains = [chain(geo, members(e)) for e in fl.border]
    if any(k is None for k in chains):
        return None  # a border line is missing (deleted)
    return patch_geo.border_sides([k[0] for k in chains], fl.data["order"], fl.data["corners"], arc=fl.data.get("arc", True))


def shapes(fl, lines):
    """Which lines determine the shape (model.Lines.inputs) -> (identifiers of the border lines, identifiers of the
    lines on it). If a border line is missing (deleted - chain), the rest shape cannot be computed: it is in the record
    (_held), the position of the remaining border lines and of the net lines determines nothing any more - only the remaining
    lines on it shape it (decision package 2e on net_multi). If it never had a shape, nothing shapes it."""
    border = border_ids(fl)
    on_surface = [ln.id for ln in lines.on_surface(fl.id)]
    if border and all(ln is not None and len(ln.idx) >= 2 for ln in map(lines.line, border)):
        return border, on_surface
    basis, net = fl.data.get("shape"), fl.data["net"]
    if basis is None:
        return (), ()
    hold = {i for k in "uv" for x, _ in net[k] for i in x} if net is not None and (net["r"], net["m"]) == basis.shape[:2] else ()
    return (), [i for i in on_surface if i not in hold]  # (as with _held: the net lines keep their row)


def _members(fl, geo):
    return geo.on_surface(fl.id)


def _net_chains(fl, geo, border):
    """Chains of the lines on the surface (pieces that meet at a point with exactly two line ends):
    [(ids, points, rows, pieces)]. Like Scene._net_chains - "meet" here means: the same row."""
    lines = [ln for ln in _members(fl, geo) if ln.id not in border and len(ln.idx) >= 2]
    mine = {ln.id: ln for ln in lines}
    user = geo.user()
    used, out = set(), []

    def partner(ln, end, seen):
        at = user[int(ln.idx[end])]
        if len(at) != 2:
            return None
        others = [(i, k) for i, k in at if i != ln.id]
        if len(others) != 1:
            return None
        o, j = mine.get(others[0][0]), others[0][1]
        if o is None or o.id in seen or j not in (0, len(o.idx) - 1):
            return None
        return o, j

    for ln in lines:
        if ln.id in used:
            continue
        start, end, seen = ln, 0, {ln.id}  # run to the start of the chain
        while (p := partner(start, end, seen)) is not None:
            seen.add(p[0].id)
            start, end = p[0], len(p[0].idx) - 1 if p[1] == 0 else 0
        ids, cur, k = [], start, end
        while cur is not None and cur.id not in used:
            ids.append(cur.id)
            used.add(cur.id)
            p = partner(cur, len(cur.idx) - 1 if k == 0 else 0, used)
            cur, k = (p[0], p[1]) if p is not None else (None, None)
        ch = chain(geo, ids)
        if ch is not None:
            out.append((tuple(ids), ch[0], ch[1], ch[2]))
    return out


def _net_lines(fl, geo, sides):
    """Net lines of the surface -> (across [(ids, points from side 3 to 1, rows likewise, share, pieces, turned?)],
    lengthwise [... from side 0 to 2 ...]), sorted. Rules as in Mule (Scene._net_classify): it runs from one border side
    to the opposite one, hangs on the border at both ends, and crosses every net line of the other direction in exactly
    one shared point. "Hangs" and "crosses" are questions to the point table here (same row)."""
    border = set(border_ids(fl))
    border_rows = set()
    for i in border:
        border_rows.update(int(r) for r in geo.line(i).idx)
    sd = [np.asarray(s, float) for s in sides]
    size = max(float(np.linalg.norm(np.ptp(np.vstack(sd), axis=0))), 1e-9)
    on = lambda p: [s for s in range(4) if float(np.linalg.norm(patchnet.closest_on(sd[s], p) - p)) < 1e-6 * size]
    frac = lambda poly, p: patchnet.arc_at(poly, p) / max(float(patchnet.arc(poly)[-1]), 1e-12)
    u_lines, v_lines = [], []
    for ids, pts, rows, pieces in _net_chains(fl, geo, border):
        if int(rows[0]) not in border_rows or int(rows[-1]) not in border_rows:
            continue
        s0, s1 = on(pts[0]), on(pts[-1])
        if len(s0) != 1 or len(s1) != 1:
            continue
        a, b = s0[0], s1[0]
        if {a, b} == {3, 1}:
            um = a != 3
            p_, r_ = (pts[::-1], rows[::-1]) if um else (pts, rows)
            u_lines.append((ids, p_, r_, (frac(sd[3][::-1], p_[0]) + frac(sd[1], p_[-1])) / 2, pieces, um))
        elif {a, b} == {0, 2}:
            um = a != 0
            p_, r_ = (pts[::-1], rows[::-1]) if um else (pts, rows)
            v_lines.append((ids, p_, r_, (frac(sd[0], p_[0]) + frac(sd[2][::-1], p_[-1])) / 2, pieces, um))
    u_lines.sort(key=lambda x: x[3])
    v_lines.sort(key=lambda x: x[3])
    shared = lambda x, y: set(int(r) for r in x[2]) & set(int(r) for r in y[2])
    pair = {0: (sd[3][::-1], sd[1]), 1: (sd[0], sd[2][::-1])}

    def fits(direction, accepted, cand):
        if any(shared(o, cand) for o in accepted):
            return False
        pos = sorted(accepted + [cand], key=lambda x: x[3])
        for side, end in zip(pair[direction], (0, -1)):
            arcs = [patchnet.arc_at(side, x[1][end]) for x in pos]
            if any(q <= p for p, q in zip(arcs, arcs[1:])):
                return False
        return True

    first, second, r1 = (u_lines, v_lines, 0) if len(u_lines) >= len(v_lines) else (v_lines, u_lines, 1)
    acc1 = []
    for c in first:
        if fits(r1, acc1, c):
            acc1.append(c)
    acc2 = []
    for c in second:
        if not fits(1 - r1, acc2, c) or any(len(shared(o, c)) != 1 for o in acc1):
            continue
        trial = sorted(acc2 + [c], key=lambda x: x[3])
        if any(any(q <= p for p, q in zip(arcs, arcs[1:])) for arcs in ([_arc_until(o, x) for x in trial] for o in acc1)):
            continue
        acc2.append(c)
    acc1.sort(key=lambda x: x[3])
    acc2.sort(key=lambda x: x[3])
    return (acc1, acc2) if r1 == 0 else (acc2, acc1)


def _arc_until(line, other):
    """Arc length along a net line up to its shared point with the other one (same row)."""
    rows = [int(r) for r in line[2]]
    shared = set(rows) & set(int(r) for r in other[2])
    if not shared:
        return -1.0
    return float(patchnet.arc(line[1])[rows.index(next(iter(shared)))])


def same_shape(old, new):
    """Do all displaced points of new lie on the polyline old (only distributed differently, same shape)?
    (like Scene._same_shape)"""
    old, new = np.asarray(old, float), np.asarray(new, float)
    if len(old) < 2 or len(old) != len(new):
        return False
    moved = np.flatnonzero(np.any(old != new, axis=1))
    if not len(moved):
        return False
    eps = 1e-6 * max(float(np.linalg.norm(np.ptp(old, axis=0))), 1e-12)
    a, ab = old[:-1], np.diff(old, axis=0)
    p = new[moved]
    t = np.clip(np.einsum("pij,ij->pi", p[:, None] - a[None], ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-18)[None], 0, 1)
    d = np.linalg.norm(a[None] + t[..., None] * ab[None] - p[:, None], axis=2).min(axis=1)
    return bool(d.max() <= eps)


def compute(fl, geo, prior=None):
    """The computation result of the surface from record and geometry - a pure function, in two stages: the rest shape
    from border and net lines (_rest), on it the deformation by the resting lines (_deformed). -> result or
    None (border incomplete, net not in order).
        .shape     grid (r, m, 3) relative to the object          .net     the net for the record (data["net"])
        .basis    rest grid (without deformation)                 .fixed_uv  {line id: uv} of the net lines
        .new      laid out anew?                                  .curves   the curves of the net (for the next follow)
        .hardness   (rows, cols, hard_u, hard_v, fis): at which rows and columns the grid kinks (display net)
    prior (only when following): the curves of the net before the change, see _rest."""
    e = _rest(fl, geo, prior) or _held(fl)
    if e is not None:
        e.shape = _deformed(fl, geo, e)
    return e


def _held(fl):
    """The first stage from the record, if it cannot be computed from the lines: the last rest shape
    (data["shape"]), the rows and columns of its net lines (data["net"]) and their hardness (data["hard"]).
    -> result without .shape (held=True) - or None: the surface never had a shape."""
    basis = fl.data.get("shape")
    if basis is None:
        return None
    r, m = basis.shape[:2]
    net = fl.data["net"]
    if net is not None and (net["r"], net["m"]) != (r, m):
        net = None
    rows = [0] + [at for _, at in (net["u"] if net else ())] + [r - 1]
    cols = [0] + [at for _, at in (net["v"] if net else ())] + [m - 1]
    hard = fl.data.get("hard")
    if hard is None or hard[0].shape != (len(rows), m) or hard[1].shape != (len(cols), r):
        hard = (np.zeros((len(rows), m)), np.zeros((len(cols), r)))
    net_lines = {i: None for k in "uv" for x, _ in (net[k] if net else ()) for i in x}
    return Result(shape=None, net=net, basis=basis, fixed_uv=net_lines, new=False, curves=None, held=True,
                    size=max(float(np.linalg.norm(np.ptp(basis.reshape(-1, 3), axis=0))), 1e-9),
                    hardness=(rows, cols, hard[0], hard[1], None))


def _rest(fl, geo, prior=None):
    """Net and rest shape: -> result without .shape - or None.
    prior: the same curves before the change - if one got more points or its points are merely distributed differently,
    the remembered positions move over via the location (like Scene._net_anchors)."""
    sides = _sides(fl, geo)
    if sides is None:
        return None
    u_lines, v_lines = _net_lines(fl, geo, sides)
    net = fl.data["net"]
    new = not (net is not None and [frozenset(i) for i, _ in net["u"]] == [frozenset(x[0]) for x in u_lines]
               and [frozenset(i) for i, _ in net["v"]] == [frozenset(x[0]) for x in v_lines])
    if new:
        lay = patchnet.layout(sides, [x[3] for x in u_lines], [x[3] for x in v_lines])
        if lay is None:
            return None
        r, m, rows_i, cols_i = lay
        u_at, v_at = [int(i) for i in rows_i], [int(i) for i in cols_i]
    else:
        r, m = net["r"], net["m"]
        u_at, v_at = [at for _, at in net["u"]], [at for _, at in net["v"]]
    rows, cols = [0] + u_at + [r - 1], [0] + v_at + [m - 1]
    sd = [np.asarray(s, float) for s in sides]
    low, high, left, right = sd[0], sd[2][::-1], sd[3][::-1], sd[1]
    length = lambda p: float(patchnet.arc(p)[-1])
    u_geo = [(low, [0.0] + [patchnet.arc_at(low, v[1][0]) for v in v_lines] + [length(low)])]
    u_geo += [(u[1], [0.0] + [_arc_until(u, v) for v in v_lines] + [length(u[1])]) for u in u_lines]
    u_geo += [(high, [0.0] + [patchnet.arc_at(high, v[1][-1]) for v in v_lines] + [length(high)])]
    v_geo = [(left, [0.0] + [patchnet.arc_at(left, u[1][0]) for u in u_lines] + [length(left)])]
    v_geo += [(v[1], [0.0] + [_arc_until(v, u) for u in u_lines] + [length(v[1])]) for v in v_lines]
    v_geo += [(right, [0.0] + [patchnet.arc_at(right, u[1][-1]) for u in u_lines] + [length(right)])]
    if any(any(q <= p for p, q in zip(b, b[1:])) for _, b in u_geo + v_geo):
        return None
    curves = [p for p, _ in u_geo + v_geo]
    anchor = None
    if not new and len(net["fis"]) == len(curves):
        anchor = []
        for k, ((n, fi), p) in enumerate(zip(net["fis"], curves)):
            old = prior[k] if prior is not None and len(prior) == len(curves) else None
            if n != len(p) or (old is not None and same_shape(old, p)):
                if old is None or len(old) != n:
                    anchor = None  # cannot be assigned: redistribute
                    break
                fi = netsurf._index_of(p, patchnet.at_index(old, np.asarray(fi, float)))
            anchor.append(fi)
    # positions where another line connects: one grid point lies there each (connections lie exactly)
    number = geo.lines.number()
    split = lambda row: number[int(row)] >= 2
    size = max(float(np.linalg.norm(np.ptp(np.vstack(sd), axis=0))), 1e-9)
    border_node = [geo.P[int(row)] for i in border_ids(fl) for row in dict.fromkeys(int(x) for x in geo.line(i).idx)
                   if split(row)]
    bk = np.array(border_node, float).reshape(-1, 3)
    snaps = []
    for p in curves:
        d, s_at = patchnet.project_many(p, bk)
        snaps.append([float(patchnet.to_index(p, x)) for x in s_at[d < 1e-6 * size]])
    for k, x in enumerate(u_lines):
        snaps[1 + k] = [float(i) for i, row in enumerate(x[2]) if split(row)]
    for k, x in enumerate(v_lines):
        snaps[len(u_geo) + 1 + k] = [float(i) for i, row in enumerate(x[2]) if split(row)]
    g, hard_u, hard_v, fis = patchnet.build(u_geo, v_geo, rows, cols, r, m, anchor, snaps)
    net_2 = {"r": int(r), "m": int(m), "u": tuple((x[0], at) for x, at in zip(u_lines, u_at)),
             "v": tuple((x[0], at) for x, at in zip(v_lines, v_at)),
             "fis": tuple((len(p), readonly(fi)) for p, fi in zip(curves, fis))}
    # net lines: their place in the grid is fixed (row or column, along as sampled)
    fixed_uv = {}
    K = len(u_geo)
    for lines, fixed, fis_l, across in ((u_lines, rows[1:-1], fis[1:K - 1], True), (v_lines, cols[1:-1], fis[K + 1:-1], False)):
        for x, at, fi in zip(lines, fixed, fis_l):
            n = len(x[1])
            for lid, positions in x[4]:
                ii = (n - 1 - positions if x[5] else positions).astype(float)  # position in the chain, in net direction
                along = np.interp(ii, fi, np.arange(len(fi), dtype=float))
                fix = np.full(len(ii), float(at))
                fixed_uv[lid] = np.stack([fix, along] if across else [along, fix], 1)
    return Result(shape=None, net=net_2, basis=readonly(g), fixed_uv=fixed_uv, new=new, curves=curves, size=size,
                    held=False, hardness=(rows, cols, hard_u, hard_v, fis))


def _deformed(fl, geo, e):
    """The deformation on the rest shape e.basis: the resting lines (not the net lines themselves) pull the surface
    to themselves at their uv; the net lines hold it on its row/column in the rest shape (Scene._sync_drivers).
    -> grid. Depends on the bindings (uv) of the lines: if the follow changes a binding, only this stage is recomputed."""
    g, fixed_uv = e.basis, e.fixed_uv
    rows, cols, hard_u, hard_v, _fis = e.hardness
    r, m = g.shape[:2]
    ans, refs = views(geo)
    uv, target, group, hard = [], [], [], []
    for ln in _members(fl, geo):
        if ln.id in fixed_uv or len(ln.on_surface[1]) != len(ln.idx):
            continue
        v = ans[ln.id]
        idx = netsurf.samples(v.points, ln.on_surface[1], ln.on_surface[2] if len(ln.on_surface) > 2 else None, components.knots(v))
        if len(idx):
            uv.append(ln.on_surface[1][idx])
            target.append(v.points[idx])
            hard.append(components.crease_along(v, refs)[idx])
            group.append(np.full(len(idx), ln.id))
    for k, row in enumerate(rows[1:-1], 1):
        uv.append(np.stack([np.full(m, float(row)), np.arange(m, dtype=float)], axis=1))
        target.append(g[row])
        hard.append(np.asarray(hard_u[k], float))
        group.append(np.full(m, -k))
    for l, col in enumerate(cols[1:-1], 1):
        uv.append(np.stack([np.arange(r, dtype=float), np.full(r, float(col))], axis=1))
        target.append(g[:, col])
        hard.append(np.asarray(hard_v[l], float))
        group.append(np.full(r, -1000 - l))
    if uv:
        g = g + netsurf.solve(g, np.vstack(uv), np.vstack(target), np.concatenate(group), boundary=None, hard=np.concatenate(hard))
    return readonly(g)


def _fixed_locations(fl, geo, e, rows):
    """{row: uv} of the points on border and net lines - the surface is fixed there (like Scene._net_pid_uv). rows: only
    for these rows (those of the free lines). A border point gets row or column from its side and the position
    along from the remembered positions of the side (a corner: row from one side, column from the other); a
    point of a net line lies where the net line lies."""
    net, fixed_uv = e.net, e.fixed_uv
    r, m = net["r"], net["m"]
    fis = [fi for _n, fi in net["fis"]]
    K = len(net["u"]) + 2
    curves = e.curves
    sides = ((curves[0], fis[0], 0, 0.0), (curves[K - 1], fis[K - 1], 0, float(r - 1)),
              (curves[K], fis[K], 1, 0.0), (curves[-1], fis[-1], 1, float(m - 1)))
    border = [row for row in dict.fromkeys(int(q) for i in border_ids(fl) for q in geo.line(i).idx) if row in rows]
    out = {}
    if border:
        locations = geo.P[border]
        for pts, fi, axis, value in sides:
            d, s_at = patchnet.project_many(pts, locations)
            idx = np.interp(s_at, patchnet.arc(pts), np.arange(len(pts), dtype=float))
            along = np.interp(idx, fi, np.arange(len(fi), dtype=float))
            for j in np.flatnonzero(d < 1e-6 * e.size):
                uv = out.setdefault(border[j], [None, None])
                uv[axis] = value
                if uv[1 - axis] is None:
                    uv[1 - axis] = float(along[j])
    for lid, uvl in fixed_uv.items():
        for k, row in enumerate(geo.line(lid).idx):
            if int(row) in rows:
                out[int(row)] = [float(uvl[k, 0]), float(uvl[k, 1])]
    return {row: np.array(uv) for row, uv in out.items() if None not in uv}


def shared_locations(geo, fid, fixed_locations, fixed_lines=()):
    """Shared points of free lines on surface fid get ONE place on it (Scene._derive_shared_uv): a
    point that a free line shares with the border or a net line lies where the surface is fixed
    (fixed_locations: {row: uv}); a point that two free lines share, in the middle of their two places. The uv of the
    line in between goes along proportionally, up to its neighbour nodes. A pure function of the geometry: applied twice
    it changes nothing any more. -> Geo (the same if everything is already right)
    Unlike in the old program: there an INNER node got the displacement twice (the pieces left and right
    both added it) and oscillated around its place at every reconciliation; here simple."""
    free = [ln for ln in geo.on_surface(fid) if ln.id not in fixed_lines and len(ln.on_surface[1]) == len(ln.idx)]
    if not free:
        return geo
    target = dict(fixed_locations)
    split = {}
    for ln in free:
        last = len(ln.idx) - 1
        for k, row in enumerate(ln.idx):
            if int(row) in target or (k == last and ln.closed):
                continue  # (the seam of a closed line is ONE position)
            split.setdefault(int(row), []).append(ln.on_surface[1][k])
    target.update({row: np.mean(v, axis=0) for row, v in split.items() if len(v) > 1})
    if not target:
        return geo
    new = {}
    for ln in free:
        n = len(ln.idx)
        uv = ln.on_surface[1]
        fixed_at = {k for k in range(n) if int(ln.idx[k]) in target}
        if not fixed_at:
            continue
        ks = sorted({0, n - 1} | {k for k in ln.node if 0 < k < n - 1} | fixed_at)
        delta = np.zeros((len(ks), 2))
        for i, k in enumerate(ks):
            if k in fixed_at:
                # (closed: the end moves like the start - its uv can be offset by one turn)
                delta[i] = delta[0] if k == n - 1 and ln.closed else target[int(ln.idx[k])] - uv[k]
        if np.abs(delta).max() <= 1e-9:
            continue
        added = np.zeros((n, 2))
        for i in range(len(ks) - 1):
            a, b = ks[i], ks[i + 1]
            t = np.linspace(0.0, 1.0, b - a + 1)[:, None]
            added[a:b + 1] = delta[i] * (1 - t) + delta[i + 1] * t
        new[ln.id] = replace(ln, on_surface=(fid, uv + added) + tuple(ln.on_surface[2:]))
    if not new:
        return geo
    return replace(geo, lines=tuple(new.get(ln.id, ln) for ln in geo.lines))


class _View:
    """Read view of a line for the compute helpers in components (points, nodes, references per node)."""
    def __init__(self, ln, pts):
        self.id, self.points = ln.id, pts
        self.knots = (len(pts), tuple(ln.node))
        self.pids = {k: int(ln.idx[k]) for k in ln.node}


class _Views:
    """The read views of the lines of a block. A view only comes into being when someone asks for it - a
    write no longer costs as much as the object has lines. Which nodes are the same point is stored on the
    lines part (node_at) and is not rebuilt per block."""
    def __init__(self, geo, P=None):
        self.geo, self.P, self._v = geo, geo.P if P is None else P, {}

    def __getitem__(self, lid):
        v = self._v.get(lid)
        if v is None:
            ln = self.geo.line(lid)
            v = self._v[lid] = _View(ln, self.P[ln.idx])
        return v


class _Refs:
    """{row: [(view, node position)]} for lookup (components.crease_along, components.hardness)."""
    def __init__(self, ans):
        self.ans, self.users = ans, ans.geo.lines.node_at()

    def get(self, row, fallback=()):
        here = self.users.get(row)
        return [(self.ans[lid], k) for lid, k in here] if here else fallback

    def linked(self, c, k):
        """(like network.NetIndex.linked: what components.hardness wants to know - which nodes are the same point)"""
        return [(None, o, j) for o, j in self.get(c.pids.get(k))]


def views(geo):
    """(view per line id, references per row: [(view, node position)]) - derived, hangs on the block."""
    return model.derived(geo, "ansichten", (geo,), lambda: views_with(geo))


def views_with(geo, P=None):
    """Like views, but the points from P (the same rows at another place: the world points, core/read.py) - not
    remembered; whoever needs them remembers them on whatever P comes from."""
    ans = _Views(geo, P)
    return ans, _Refs(ans)


def evaluate(fl, geo, uv):
    """Place in the surface parameter -> points on the current shape (painting follows the surface). None: no shape."""
    g = model.grid(fl, geo)
    return loft.evaluate_grid(uv, g, False) if g is not None else None


def transfer(fl, geo, prior, net_ids=()):
    """Adapt the bindings of the free lines on the surface to their new points BEFORE the surface computes: if a
    line got more or fewer points or its points are merely distributed differently (same shape), its uv moves
    over via the location (netsurf.transfer, like Scene._sync_drivers) - otherwise every point would get the place of its neighbour.
    If it is merely moved, its uv stays: that is where the surface meets it. -> geometry"""
    if prior is None:
        return geo
    lines = []
    for ln in geo.lines:
        if ln.on_surface is not None and ln.on_surface[0] == fl.id and ln.id not in net_ids and len(ln.on_surface[1]):
            old = prior.line(ln.id)
            if old is not None and old.on_surface is not None and old.on_surface[0] == fl.id and len(old.on_surface[1]) == len(old.idx):
                p_old, p = prior.points(old), geo.points(ln)
                if len(ln.on_surface[1]) != len(ln.idx) or same_shape(p_old, p):
                    uv, on = netsurf.transfer(p_old, old.on_surface[1], old.on_surface[2] if len(old.on_surface) > 2 else None, p)
                    ln = replace(ln, on_surface=(fl.id, uv) if on.all() else (fl.id, uv, on))
        lines.append(ln)
    return replace(geo, lines=tuple(lines)) if any(a is not b for a, b in zip(lines, geo.lines)) else geo


def follow(fl, geo, prior=None):
    """After a change of the geometry of the object that touches the surface (Scene.write decides this from the
    change - model.touched): -> (record, geometry, rebinding of the painting or None). A new record (net,
    positions), its computation result right along (entered on the block); bindings of the lines on the surface are
    maintained (transferred, searched anew after relaying, bound). The surface never moves points. prior: the
    geometry before this write - everything that depends on the before is computed from it.
    If no rest shape can be computed (border incomplete, net not in order), the last one stays - it
    goes into the record because it cannot be computed from the current lines. The lines on the surface
    keep shaping it and keep being bound (decision package 2e on net_multi: the surface follows the lines it is
    bound to - even if a border line is missing; before, it then stayed entirely put)."""
    COUNTER["nachfuehren"] += 1
    net_old = {i for k in "uv" for x, _ in (fl.data["net"] or {}).get(k, ()) for i in x}
    geo = transfer(fl, geo, prior, net_old)
    # the curves of the net before the change: from the computation result on the block before (already there - the drag does not
    # compute the state before again)
    old = model.result(fl, prior) if prior is not None and fl.data["net"] is not None else None
    COUNTER["gitter"] += 1
    e = _rest(fl, geo, old.curves if old is not None else None)
    hold = fl
    if e is None:
        if "shape" not in fl.data:  # only just become incomplete: hold on to the rest shape from before
            was = model.result(fl, prior) if prior is not None else None
            hold = replace(fl, data=dict(fl.data, shape=was.basis, hard=was.hardness[2:4])) if was is not None else replace(fl)
        e = _held(hold)
        if e is None:  # (it never had a shape)
            model.remember(hold, geo, None)
            return hold, geo, None
    g = _deformed(fl, geo, e)
    fixed_uv = e.fixed_uv
    rebind = None
    size = max(float(np.linalg.norm(np.ptp(g.reshape(-1, 3), axis=0))), 1e-9)
    had_net = fl.data["net"] is not None
    g_old = model.shape_before(fl, prior) if e.new and had_net else None  # (the whole shape before, with deformation)
    if g_old is not None:
        # laid out anew (net line added or removed): what lies on the surface keeps its PLACE - painting via the
        # old shape, lines via their points (like Scene._sync_net_patch)
        basis = e.basis
        rebind = lambda uv: netsurf.locate(basis, loft.evaluate_grid(uv, g_old, False))[0]
    lines, changed = [], False
    for ln in geo.lines:
        if ln.on_surface is None or ln.on_surface[0] != fl.id:
            lines.append(ln)
            continue
        uv, on = fixed_uv.get(ln.id), None
        if uv is None:
            uv, on = ln.on_surface[1], ln.on_surface[2] if len(ln.on_surface) > 2 else None
            if g_old is not None and len(uv) == len(ln.idx):
                uv, on = netsurf.locate(e.basis, geo.points(ln))[0], None
            elif len(uv) != len(ln.idx):
                uv, on = loft.bind(geo.points(ln), None, False, BIND_TOL * size, g=g)
                if not on.any():  # does not lie on the surface at all: no line of the surface any more
                    lines.append(replace(ln, on_surface=None))
                    changed = True
                    continue
                on = None if on.all() else on
        equal_uv = uv is ln.on_surface[1] or (uv.shape == ln.on_surface[1].shape and np.array_equal(uv, ln.on_surface[1]))
        if equal_uv and (on is None) == (len(ln.on_surface) <= 2):
            lines.append(ln)
        else:
            lines.append(replace(ln, on_surface=(fl.id, uv) if on is None else (fl.id, uv, on)))
            changed = changed or ln.id not in fixed_uv
    if any(a is not b for a, b in zip(lines, geo.lines)):
        geo = replace(geo, lines=tuple(lines))
    if e.held:
        new = hold
    else:
        # shared points of free lines: one place on the surface
        free_rows = {int(q) for ln in geo.on_surface(fl.id) if ln.id not in fixed_uv for q in ln.idx}
        geo_g = shared_locations(geo, fl.id, _fixed_locations(fl, geo, e, free_rows), fixed_uv)
        if geo_g is not geo:
            geo, changed = geo_g, True
        new = replace(fl, data={k: v for k, v in dict(fl.data, net=e.net).items() if k not in ("shape", "hard")})
    # (the newly bound or moved lines shape along: only the deformation once more, the rest shape stands)
    e.shape = _deformed(new, geo, e) if changed else g
    model.remember(new, geo, e)
    return new, geo, rebind


model.KINDS[KIND] = __import__("sys").modules[__name__]
