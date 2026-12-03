"""The loft (hose, ring, open path through cross-sections) on the new model – computed with the existing
calculation kernels (loft.py, patchnet.py, netsurf.py, extrude.py).

What the surface is:
    definition          border: the lines of its cross-sections (one chain per cut) and its longitudinal lines;
                        data["sources"]: per cut the number in border (or None: the cut has no line),
                        data["rails"]: (number in border, column) per longitudinal line, data["span"], data["wrap"] (ring)
    not computable      data["fixed"]: the points of the cuts without a line; data["shape"]: the last grid, as long as
                        none can be computed from the lines (a source is missing)
    derived             the grid: align the cuts (loft.prepare), join smoothly (loft.grid) – or, if at least three
                        longitudinal lines meet every cut in a common point, as a curve net
                        (patchnet.build_tube) – plus the deformation by all lines on the surface; the cuts
                        themselves stay fixed (netsurf.solve_rows)

Lines on the loft shape it and are never moved by it; their location (uv) and which of their points lie on it at all
(on) are stored on the line.

Shared points of free lines (like Scene._derive_shared_uv, only for the pipe with a curve net – as in the old
program): a point that a free line shares with a cut or a longitudinal line of the net lies where the net has it;
two free lines that share a point have ONE location there (curve_surface.shared_locations).

If the line of a cut is deleted, the loft loses that cut (as in the old program: no ghost), as long as at least two
remain; what lies on it keeps its location. If only one remains, the last shape stands.

Not yet carried over: source "other surface" (not present in any scene).
"""
from dataclasses import replace

import numpy as np

from .. import components, extrude, loft, netsurf, patchnet
from . import curve_surface as kf
from . import model
from .model import COUNTER, Result, readonly

KIND = "loft"


def data_from(d):
    out = {"sources": tuple(None if q is None else int(q) for q in d["sources"]),
           "rails": tuple((int(i), int(col)) for i, col in d.get("rails", ())),
           "span": int(d["span"]), "wrap": bool(d.get("wrap", False)), "closed": bool(d.get("closed", True)),
           "fixed": tuple((int(k), readonly(p)) for k, p in d.get("fixed", ()))}
    if d.get("shape") is not None:
        out["shape"] = readonly(d["shape"])
    return out


def _source(geo, ids):
    """The cross-section from its lines: one chain (like Scene.loft_source_points) or None."""
    lns = [geo.line(i) for i in ids]
    if not lns or any(ln is None for ln in lns):
        return None
    pts = [geo.points(ln) for ln in lns]
    chains = extrude.chains(pts, 1e-6 * max(float(np.linalg.norm(np.ptp(np.vstack(pts), axis=0))), 1.0))
    return chains[0][0] if len(chains) == 1 else None


def shapes(fl, lines):
    """Which lines determine the shape (model.Lines.inputs) -> (ids of the cuts and longitudinal lines, of the lines
    on it). A cut whose line is missing drops out (_without_deleted_cuts) as long as two remain; if fewer remain, the
    loft keeps its whole last shape (follow, data["shape"]) – then no line determines anything."""
    existing = lambda q: q is None or all(lines.line(i) is not None for i in kf.members(fl.border[q]))
    if sum(map(existing, fl.data["sources"])) < 2:
        return (), ()
    return [i for i in kf.border_ids(fl) if lines.line(i) is not None], [ln.id for ln in lines.on_surface(fl.id)]


def _cuts(fl, geo):
    fixed_ = dict(fl.data["fixed"])
    return [fixed_.get(k) if q is None else _source(geo, kf.members(fl.border[q])) for k, q in enumerate(fl.data["sources"])]


def _pipe(fl, geo, cuts):
    """Hose or ring as a curve net (like Scene._sync_tube_net): -> (grid, net) or (None, None). A longitudinal line
    belongs to the net if it meets every cut in a common point – that is, it shares a row of the point table with
    the lines of the cut."""
    d = fl.data
    k_ = len(cuts)
    if k_ < 2 or not d["rails"] or any(q is None for q in d["sources"]):
        return None, None
    span, m = d["span"], len(cuts[0])
    ring = d["wrap"] and k_ >= 3
    r = (k_ if ring else k_ - 1) * span + 1
    rows = [k * span for k in range(k_)]
    node = lambda ln: {int(ln.idx[k]) for k in ln.node}
    sec_rows = [set().union(*[node(geo.line(i)) for i in kf.members(fl.border[q])]) for q in d["sources"]]
    v_lines, cols, v_ids = [], [], []
    for ri, col in sorted(d["rails"], key=lambda x: x[1]):
        ch = kf.chain(geo, kf.members(fl.border[ri]))
        if ch is None:
            continue
        pts, _rows, pieces = ch
        chain_0 = pts
        row_at = {}
        for lid, idx in pieces:
            ln = geo.line(lid)
            for kk in ln.node:
                if 0 <= kk < len(idx):
                    row_at.setdefault(int(ln.idx[kk]), []).append(int(idx[kk]))
        hits = []
        for rs in sec_rows:
            shared = [i for row in rs & set(row_at) for i in row_at[row]]
            if not shared:
                break
            hits.append(min(shared))
        if len(hits) != k_:
            continue
        if hits[0] > hits[-1] and not ring:
            pts, hits = pts[::-1], [len(pts) - 1 - i for i in hits]
        ar = patchnet.arc(pts)
        breaks = [float(ar[i]) for i in hits]
        if ring:
            if np.linalg.norm(pts[0] - pts[-1]) > 1e-6 * max(float(np.ptp(pts, axis=0).max()), 1e-9):
                continue
            breaks = [b - breaks[0] for b in breaks]
            pts = np.vstack([pts[hits[0]:-1], pts[:hits[0] + 1]]) if hits[0] else pts
            ar = patchnet.arc(pts)
            breaks = [float(patchnet.arc_at(pts, pts[0]))] + [float(patchnet.arc_at(pts, p)) for p in
                                                               (chain_0[i] for i in hits[1:])] + [float(ar[-1])]
        if any(b2 <= b1 for b1, b2 in zip(breaks, breaks[1:])):
            continue
        v_lines.append((pts, breaks))
        cols.append(int(col))
        v_ids.append(ri)
    if len(v_lines) < 3 or len(set(cols)) != len(cols):
        return None, None
    loops = []
    for k, sec in enumerate(cuts):
        loop = np.asarray(sec, float)
        closed = np.vstack([loop, loop[:1]])
        total = float(patchnet.arc(closed)[-1])
        arcs = [patchnet.arc_at(closed, v[0][int(np.argmin(np.abs(patchnet.arc(v[0]) - v[1][k])))]) for v in v_lines]
        for i in range(1, len(arcs)):
            while arcs[i] <= arcs[i - 1]:
                arcs[i] += total
        if arcs[-1] >= arcs[0] + total:
            return None, None
        loops.append((loop, arcs))
    g = patchnet.build_tube(loops, rows, v_lines, cols, r, m, ring)
    if g is None:
        return None, None
    return g, {"rows": rows, "cols": cols, "v_ids": v_ids, "v_lines": v_lines, "ring": ring, "loops": loops, "m": m}


def _rails_uv(fl, geo, net, k_):
    """{line id: uv per point} of the net's longitudinal lines (column fixed, row by arc length)."""
    r_last = (k_ if net["ring"] else k_ - 1) * fl.data["span"]
    vrows = net["rows"] + ([r_last] if net["ring"] else [])
    out = {}
    for ri, (pts, breaks), col in zip(net["v_ids"], net["v_lines"], net["cols"]):
        for lid in kf.members(fl.border[ri]):
            ln = geo.line(lid)
            if ln is None or ln.on_surface is None or ln.on_surface[0] != fl.id:
                continue
            rows = [float(np.interp(patchnet.arc_at(pts, p), breaks, vrows)) for p in geo.points(ln)]
            out[lid] = np.stack([rows, np.full(len(rows), float(col))], axis=1)
    return out


def _fixed_locations(fl, geo, net, rows):
    """Pipe/ring with a curve net: {row: uv} of the points on cuts and longitudinal lines – the surface is fixed there
    (like Scene._tube_pid_uv). rows: only for these rows (those of the free lines)."""
    out = {}
    m = net["m"]
    for k, (q, (loop, arcs)) in enumerate(zip(fl.data["sources"], net["loops"])):
        to = np.vstack([loop, loop[:1]])
        for lid in kf.members(fl.border[q]):
            for row in dict.fromkeys(int(x) for x in geo.line(lid).idx):
                if row in rows:
                    out[row] = np.array([float(net["rows"][k]),
                                         patchnet.loop_index(loop, arcs, net["cols"], m, patchnet.arc_at(to, geo.P[row]))])
    k_ = len(fl.data["sources"])
    r_last = (k_ if net["ring"] else k_ - 1) * fl.data["span"]
    vrows = net["rows"] + ([r_last] if net["ring"] else [])
    for ri, (pts, breaks), col in zip(net["v_ids"], net["v_lines"], net["cols"]):
        for lid in kf.members(fl.border[ri]):
            ln = geo.line(lid)
            for row in dict.fromkeys(int(x) for x in (ln.idx if ln is not None else ())):
                if row in rows and row not in out:
                    out[row] = np.array([float(np.interp(patchnet.arc_at(pts, geo.P[row]), breaks, vrows)), float(col)])
    return out


def compute(fl, geo):
    """The computation result from record and geometry – a pure function, in two stages: the rest shape from the cuts
    and longitudinal lines (_rest), then the deformation by the lines on the surface (_deformed).
    -> result or None (a source is missing).
        .shape  grid (r, m, 3)        .basis    rest grid        .to    closed across?
        .rails  {line id: uv} of the net's longitudinal lines          .net  net of the pipe or None"""
    e = _rest(fl, geo)
    if e is not None:
        e.shape = _deformed(fl, geo, e)
    return e


def _rest(fl, geo):
    cur = _cuts(fl, geo)
    if len(cur) < 2 or any(p is None for p in cur):
        return None
    aligned, closed = loft.prepare(cur)
    if len(aligned) != len(cur):
        return None
    k_, span = len(aligned), fl.data["span"]
    secs = list(aligned) + list(aligned[:1]) if fl.data["wrap"] and k_ >= 3 else list(aligned)
    base = loft.grid(np.array(secs), span)
    gordon, net = _pipe(fl, geo, aligned)
    if gordon is not None and gordon.shape == base.shape:
        base = gordon
    rails_uv = _rails_uv(fl, geo, net, k_) if net is not None else {}
    return Result(shape=None, basis=readonly(base), to=closed, rails=rails_uv, net=net,
                    fixed_rows=[k * span for k in range(len(secs))])


def _deformed(fl, geo, e):
    """The deformation on the rest shape: all lines on the surface pull it toward themselves at their uv; the cuts
    themselves stay fixed (netsurf.solve_rows). -> grid. Depends on the bindings of the lines: if following binds a
    line, only this stage recomputes."""
    base, closed, rails_uv = e.basis, e.to, e.rails
    ans, refs = kf.views(geo)
    uv, target, group, hard = [], [], [], []
    for ln in geo.on_surface(fl.id):
        uvl = rails_uv.get(ln.id, ln.on_surface[1])
        if len(uvl) != len(ln.idx):
            continue
        v = ans[ln.id]
        idx = netsurf.samples(v.points, uvl, ln.on_surface[2] if len(ln.on_surface) > 2 else None, components.knots(v))
        if len(idx):
            uv.append(uvl[idx])
            target.append(v.points[idx])
            hard.append(components.crease_along(v, refs)[idx])
            group.append(np.full(len(idx), ln.id))
    fix = netsurf.solve_rows(base, np.vstack(uv) if uv else np.zeros((0, 2)), np.vstack(target) if target else np.zeros((0, 3)),
                             np.concatenate(group) if group else None, e.fixed_rows, closed,
                             hard=np.concatenate(hard) if hard else None)
    return readonly(base + fix)


def evaluate(fl, geo, uv):
    """Location in surface parameter space -> points on the current shape (painting follows the surface). None: no shape.
    (data["closed"]: closed across – determined on creation; the seam of the parameter depends on it.)"""
    g = model.grid(fl, geo)
    return loft.evaluate_grid(uv, g, fl.data["closed"]) if g is not None else None


def follow(fl, geo, prior=None):
    """After a change of the geometry that touches the surface: -> (record, geometry, None), the grid anew
    (entered on the block); bindings move along when a line gets more points or a different distribution; lines without
    a binding get bound (if none of their positions lies on it, they no longer belong to the surface). The surface
    never moves points."""
    COUNTER["nachfuehren"] += 1
    geo = kf.transfer(fl, geo, prior)
    before, fl = fl, _without_deleted_cuts(fl, geo)
    g_old = model.shape_before(before, prior) if len(fl.data["sources"]) != len(before.data["sources"]) else None
    COUNTER["gitter"] += 1
    e = compute(fl, geo)
    if e is None:
        shape = model.shape_before(before, prior)  # the last shape stays – in the record
        new = replace(before, data=dict(before.data, shape=shape)) if shape is not None else replace(before)
        model.remember(new, geo, None)
        return new, geo, None
    g, closed, rails, net = e.shape, e.to, e.rails, e.net
    size = max(float(np.linalg.norm(np.ptp(g.reshape(-1, 3), axis=0))), 1e-9)
    lines, bound, rebind = [], False, None
    if g_old is not None:
        # one cut fewer: the grid has different rows. What lies on the surface keeps its LOCATION – painting
        # via the old shape, lines via their points (like Scene._drop_sections)
        basis, to = e.basis, fl.data["closed"]
        rebind = lambda uv: netsurf.locate(basis, loft.evaluate_grid(uv, g_old, to))[0]
    for ln in geo.lines:
        if g_old is not None and ln.on_surface is not None and ln.on_surface[0] == fl.id and len(ln.on_surface[1]) == len(ln.idx):
            ln = replace(ln, on_surface=(fl.id, netsurf.locate(e.basis, geo.points(ln))[0]))
            bound = True
        if ln.on_surface is not None and ln.on_surface[0] == fl.id and len(ln.on_surface[1]) != len(ln.idx):
            uv, on = loft.bind(geo.points(ln), None, closed, kf.BIND_TOL * size, g=g)
            ln = replace(ln, on_surface=((fl.id, uv) if on.all() else (fl.id, uv, on)) if on.any() else None)
            bound = True
        lines.append(ln)
    if bound:
        geo = replace(geo, lines=tuple(lines))
    if net is not None:  # shared points of free lines: one location on the surface
        free_rows = {int(q) for ln in geo.on_surface(fl.id) if ln.id not in rails for q in ln.idx}
        geo_g = kf.shared_locations(geo, fl.id, _fixed_locations(fl, geo, net, free_rows), rails)
        if geo_g is not geo:
            geo, bound = geo_g, True
    if bound:  # the newly bound lines shape it too: only the deformation once more, the rest shape stands
        e.shape = _deformed(fl, geo, e)
    new = replace(fl, data={k: v for k, v in fl.data.items() if k != "shape"})
    model.remember(new, geo, e)
    return new, geo, rebind


def _without_deleted_cuts(fl, geo):
    """The record without the cuts and longitudinal lines whose line no longer exists (deleted) – the same one if none is
    missing or fewer than two cuts remained. The numbers in border (sources, longitudinal lines) and the fixed cuts move
    up."""
    d = fl.data
    missing = lambda q: any(geo.line(i) is None for i in kf.members(fl.border[q]))
    gone = [k for k, q in enumerate(d["sources"]) if q is not None and missing(q)]
    border_gone = {d["sources"][k] for k in gone} | {i for i, _col in d["rails"] if missing(i)}
    if not border_gone or len(d["sources"]) - len(gone) < 2:
        return fl
    new_border = {i: n for n, i in enumerate(i for i in range(len(fl.border)) if i not in border_gone)}
    new_k = {k: n for n, k in enumerate(k for k in range(len(d["sources"])) if k not in gone)}
    return replace(fl, border=tuple(e for i, e in enumerate(fl.border) if i not in border_gone), data=dict(
        d, sources=tuple(None if q is None else new_border[q] for k, q in enumerate(d["sources"]) if k not in gone),
        rails=tuple((new_border[i], col) for i, col in d["rails"] if i in new_border),
        fixed=tuple((new_k[k], p) for k, p in d["fixed"] if k in new_k)))


model.KINDS[KIND] = __import__("sys").modules[__name__]
