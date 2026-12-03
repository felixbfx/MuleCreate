"""Rebuilding surfaces on the core (PLAN_2, step C4):

    helper_surface_set     helper surface on/off – freeze, thaw
    new_linked             "attach surfaces to their lines again" (cleanup)
    loft_split             split loft (Alt+D); loft_rows names the cross-sections
    outline_after_delete   the new outline when a point on the border is deleted (from delete.points_deleted)

Each command is a function on the scene that writes only through Scene.write – ONE write per object; the caller
closes the undo step (scene.step()). What the commands leave behind in references is checked by Scene.check: no
line and no paint stroke is bound to a surface that does not exist; border and net name lines of the object, unless
the surface holds its shape.

FREEZING (helper surface, Felix: "only for drawing on"). The core rule: a frozen surface holds its shape as a
datum (data["frozen"], model.frozen) and follows no line – neither its border nor a line on it; only the gizmo
moves it (the shape, its lines stay put). Its definition (border, net, cross-sections) stays. What lies on it does
not hang on it: paint strokes that hung on it keep their location as their own points when freezing; what one draws
or paints on it afterwards lies on it like on a drawing plane (data["surface"]) and does not shape it. Lines that
were attached to it before freezing keep their binding – for thawing.
THAWING: if the surface from its lines yields exactly the held shape (the lines still lie where they were and the
surface was not moved), it hangs on them again; what was drawn on it while it was frozen is then free (lines) or
bound to it again (painting). Otherwise it stays in its shape and follows no line (nothing jumps) – with material,
but frozen. As in the old program (Scene.freeze_surface / unfreeze_surface); there an image of the line points was
compared, here the shape itself.
"""
import types
from dataclasses import replace

import numpy as np

from .. import components
from . import read, delete, painting, model
from . import fill_surface as ff
from . import curve_surface as kf
from . import loft_surface as lf
from . import tool as wz

TOL_SHAPE = 1e-4  # fraction of the surface size: how exactly the shape from the lines must hit the held one (thawing)


# ------------------------------------------------------------------------------------------------ Freezing

def _without(d, *key):
    return {k: v for k, v in d.items() if k not in key}


def frozen(fl, geo, paint, help=False):
    """Freeze surface fl (on geometry geo of its object, paint layer paint) -> (record, paint layer) – or None: it has
    no shape (then there is nothing to hold). help: as helper surface (model.helper_surface). Paint strokes that hung
    on it then stand on it with their current points."""
    shape = model.grid(fl, geo)
    if shape is None:
        return None
    fz = {"shape": shape, **({"helper": True} if help else {})}
    if fl.kind == kf.KIND:
        rows, cols = read.hard_rows(fl, geo)
        if rows or cols:
            fz["hard_at"] = (tuple(int(r) for r in rows), tuple(int(c) for c in cols))
    kind = model.KINDS[fl.kind]
    if any(s.on_surface is not None and s.on_surface[0] == fl.id for s in paint):
        paint = tuple(replace(s, on_surface=None, points=kind.evaluate(fl, geo, s.on_surface[1]), data=dict(s.data, surface=fl.id))
                    if s.on_surface is not None and s.on_surface[0] == fl.id else s for s in paint)
    return replace(fl, data=dict(fl.data, frozen=fz)), paint


def _same_shape(a, b, tol):
    if isinstance(a, tuple) or isinstance(b, tuple):
        if not (isinstance(a, tuple) and isinstance(b, tuple)):
            return False
        a, b = a[0], b[0]
    a, b = np.asarray(a, float), np.asarray(b, float)
    return a.shape == b.shape and bool(np.allclose(a, b, rtol=0.0, atol=tol))


def thawed(fl, geo, paint):
    """Reattach the frozen surface fl (geometry geo of its object, paint layer paint) to its lines -> (record,
    geometry, paint layer, does it hang on its lines again?). See module head: only if from its lines it yields
    exactly its held shape."""
    fz = fl.data.get("frozen")
    if fz is None:
        return fl, geo, paint, True
    free = replace(fl, data=_without(fl.data, "frozen"))
    now = model.grid(free, geo)
    halt = fz["shape"]
    size = float(np.linalg.norm(np.ptp(np.asarray(halt[0] if isinstance(halt, tuple) else halt, float).reshape(-1, 3), axis=0)))
    if now is None or not _same_shape(now, halt, TOL_SHAPE * max(size, 1e-9)):
        return fl, geo, paint, False
    if any(ln.data.get("surface") == fl.id for ln in geo.lines):  # drawn on it while it was frozen: free
        geo = replace(geo, lines=tuple(replace(ln, data=_without(ln.data, "surface")) if ln.data.get("surface") == fl.id else ln
                                        for ln in geo.lines))
    if any(s.data.get("surface") == fl.id for s in paint):  # painting on it: bound to it again where it lies on it entirely
        new = []
        for s in paint:
            b = painting.bound(free, geo, s.points) if s.data.get("surface") == fl.id and s.points is not None else None
            new.append(replace(s, on_surface=(fl.id, b[0]), points=None, data=_without(s.data, "surface", "normals"))
                       if b is not None and b[1] else s)
        paint = tuple(new)
    return free, geo, paint, True


def helper_surface_set(scene, ids, users):
    """Make surfaces (ids) helper surfaces (on: frozen, without material) or surfaces again (off: thawed, if their
    lines still fit). Whether a surface is a helper surface is stored in ONE place: in the freezing state
    (model.helper_surface). One write per object. -> {surface id: "frozen" | "connected" |
    "fixed" (stays frozen in its shape, with material – its lines no longer fit) | "no_shape" (has none:
    nothing to hold, it stays a surface)}"""
    je = {}
    for k in ids:
        hit = read.find(scene, k)
        if hit is None or hit[1] is None or model.helper_surface(hit[1]) == bool(users):
            continue
        je.setdefault(hit[0].id, set()).add(hit[1].id)
    out = {}
    for oid, fids in je.items():
        o = scene.objects[oid]
        surfaces, geo, paint = list(o.surfaces), o.geo, o.paint
        for i, fl in enumerate(surfaces):
            if fl.id not in fids:
                continue
            if users:
                if model.frozen(fl):  # already holds its shape ("fixed"): now a helper surface too
                    new, how = replace(fl, data=dict(fl.data, frozen=dict(fl.data["frozen"], helper=True))), "frozen"
                else:
                    hit = frozen(fl, geo, paint, help=True)
                    new, how = (fl, "no_shape") if hit is None else (hit[0], "frozen")
                    if hit is not None:
                        paint = hit[1]
            else:
                new, geo, paint, again = thawed(fl, geo, paint)
                if not again:  # stays in its shape – as a surface with material
                    new = replace(new, data=dict(new.data, frozen={k: v for k, v in new.data["frozen"].items()
                                                                           if k != "helper"}))
                how = "connected" if again else "fixed"
            surfaces[i] = new
            out[fl.id] = how
        scene.write(oid, surfaces=tuple(surfaces), geo=geo, paint=paint)
    return out


# ------------------------------------------------------------------------------------------------ Relinking

def _on_polyline(probe, a, ab, tol):
    """Do all samples lie closer than tol to the polyline (pieces a + t·ab)?"""
    ab2 = np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-18)
    t = np.clip(np.einsum("pmj,mj->pm", probe[:, None] - a[None], ab) / ab2[None], 0, 1)
    return bool(np.linalg.norm(a[None] + t[..., None] * ab[None] - probe[:, None], axis=2).min(axis=1).max() <= tol)


def _samples(pts, n=9):
    return pts[np.linspace(0, len(pts) - 1, min(len(pts), n)).astype(int)]


def _curve_surface_linked(fl, geo):
    """Curve surface whose border names lines that no longer exist: each such side whose two neighbouring sides
    are there gets the lines of the object that lie exactly on the border of its current shape and form a chain from
    the end of the previous side to the start of the next – only if there is exactly one such chain (at most four
    pieces). Like Scene.relink_patch. -> (record, number of relinked sides)"""
    border = list(fl.border)
    existing = [all(geo.line(i) is not None for i in kf.members(e)) for e in border]
    if all(existing):
        return fl, 0
    g = model.grid(fl, geo)
    if g is None:
        return fl, 0
    g = np.asarray(g, float)
    border_pts = np.vstack([g[0], g[:, -1], g[-1, ::-1], g[::-1, 0]])
    tol = max(0.002 * float(np.linalg.norm(np.ptp(border_pts, axis=0))), 1e-6)
    lo, hi = border_pts.min(axis=0) - tol, border_pts.max(axis=0) + tol
    a_, ab = border_pts[:-1], np.diff(border_pts, axis=0)
    used = {i for e, ok in zip(border, existing) if ok for i in kf.members(e)}
    candidates = []
    for ln in geo.lines:
        p = geo.points(ln)
        if ln.id not in used and len(p) >= 2 and (p.min(axis=0) >= lo).all() and (p.max(axis=0) <= hi).all() \
                and _on_polyline(_samples(p), a_, ab, tol):
            candidates.append((ln.id, p))

    def chains(a, b):
        """All chains from candidates from a to b (at most four pieces) – per piece (id, reversed?)."""
        found = []

        def further(at, path):
            if path and np.linalg.norm(at - b) <= tol:
                found.append(list(path))
                return
            if len(path) >= 4 or len(found) > 1:
                return
            for lid, p in candidates:
                if any(lid == x for x, _ in path):
                    continue
                for start, end, um in ((p[0], p[-1], False), (p[-1], p[0], True)):
                    if np.linalg.norm(start - at) <= tol:
                        further(end, path + [(lid, um)])
        further(a, [])
        return found

    def directed(pos):
        i, um = order[pos]
        k = kf.chain(geo, kf.members(border[i]))
        return None if k is None else (k[0][::-1] if um else k[0])

    order, n, new = list(fl.data["order"]), len(fl.data["order"]), 0
    for pos, (i, _flipped) in enumerate(order):
        if existing[i]:
            continue
        before, after = order[(pos - 1) % n][0], order[(pos + 1) % n][0]
        if not (existing[before] and existing[after]):
            continue  # a neighbouring side is missing too: start and end of the gap are unknown
        pa, pb = directed((pos - 1) % n), directed((pos + 1) % n)
        if pa is None or pb is None:
            continue
        found = chains(pa[-1], pb[0])
        if len(found) != 1:
            continue
        chain = found[0]
        if len(chain) == 1:
            border[i], order[pos] = chain[0][0], (i, chain[0][1])
        else:  # several pieces from a to b: one chain (kf.chain turns them itself in running direction, starting at a)
            border[i], order[pos] = tuple(lid for lid, _ in chain), (i, False)
        existing[i] = True
        used.update(kf.members(border[i]))
        candidates = [(lid, p) for lid, p in candidates if lid not in used]
        new += 1
    if not new:
        return fl, 0
    return replace(fl, border=tuple(border), data=dict(fl.data, order=tuple(order))), new


def _fill_surface_linked(fl, geo, coverage=0.6):
    """Fill surface that no longer follows its outline (it is interrupted, a line is missing, it was never linked):
    the lines of the object that lie entirely on the border of its current shape, ordered in running direction, gaps
    as straight pieces – if together they cover 60 to 120 % of the outline.
    -> new record (cage redistributed) or None."""
    if fl.data["rest"] is not None and ff.outline(fl, geo) is not None:
        return None  # already follows
    shape = model.grid(fl, geo)
    if shape is None:
        return None
    pieces = read.fill_outline(fl, geo, shape)
    pts = []
    for p in pieces:
        pts.extend(p if not pts else p[1:])
    loop = np.asarray(pts, float)
    if len(loop) > 1 and np.allclose(loop[0], loop[-1]):
        loop = loop[:-1]
    if len(loop) < 3:
        return None
    to = np.vstack([loop, loop[:1]])
    a_, b_ = to[:-1], to[1:]
    length = np.linalg.norm(b_ - a_, axis=1)
    arc = np.concatenate([[0], np.cumsum(length)])
    total = arc[-1]
    size = float(np.linalg.norm(np.ptp(loop, axis=0)))
    tol = 0.004 * max(size, 1e-9)

    def param(p):
        ab = b_ - a_
        t = np.clip(np.einsum("ij,ij->i", p - a_, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-18), 0, 1)
        d = np.linalg.norm(a_ + ab * t[:, None] - p, axis=1)
        i = int(np.argmin(d))
        return arc[i] + t[i] * length[i], d[i]

    found = []
    for ln in geo.lines:
        p = geo.points(ln)
        lang = float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())
        if len(p) < 2 or lang < 1e-3 * total:
            continue
        params = [param(q) for q in _samples(p)]
        if max(d for _, d in params) > tol:
            continue
        s = np.diff([t for t, _ in params])
        s = (s + total / 2) % total - total / 2  # across the seam
        um = float(np.sum(s)) < 0
        middle = (params[0][0] + float(np.sum(s)) / 2) % total
        found.append((middle, ln.id, um, lang, p))
    if not found:
        return None
    covers = sum(f[3] for f in found) / max(total, 1e-12)
    if covers < coverage or covers > 1.2:
        return None
    found.sort(key=lambda f: f[0])
    members = []
    for k, (_m, lid, um, _l, p) in enumerate(found):
        members.append((lid, um))
        _m2, _lid2, um2, _l2, p2 = found[(k + 1) % len(found)]
        end, start = (p[0] if um else p[-1]), (p2[-1] if um2 else p2[0])
        if np.linalg.norm(end - start) > 1e-4 * max(size, 1e-9):
            members.append((None, False))
    new = ff.create(geo, fl.id, fl.name, members)
    return None if new is None else replace(new, settings=fl.settings)


def new_linked(scene, ids):
    """"Attach surfaces to their lines again" (cleanup): curve surfaces missing border lines, and fill surfaces that
    no longer follow their outline, to the lines of their object that lie exactly on their border (see
    _curve_surface_linked, _fill_surface_linked). Frozen surfaces and lofts stay as they are. Lines that become
    border this way no longer lie on the surface; the other lines on a fill surface are bound on the new cage
    where they are, their painting likewise. One write per object. -> ids of the linked surfaces."""
    je = {}
    for k in ids:
        hit = read.find(scene, k)
        if hit is not None and hit[1] is not None and not model.frozen(hit[1]) and hit[1].kind in (kf.KIND, ff.KIND):
            je.setdefault(hit[0].id, []).append(hit[1].id)
    out = []
    for oid, fids in je.items():
        o = scene.objects[oid]
        geo, paint, surfaces = o.geo, list(o.paint), list(o.surfaces)
        for i, fl in enumerate(surfaces):
            if fl.id not in fids:
                continue
            if fl.kind == kf.KIND:
                new, n = _curve_surface_linked(fl, geo)
                new = new if n else None
            else:
                new = _fill_surface_linked(fl, geo)
            if new is None:
                continue
            border = set(kf.border_ids(new))
            lines = []
            for ln in geo.lines:
                if ln.on_surface is not None and ln.on_surface[0] == fl.id and (ln.id in border or fl.kind == ff.KIND):
                    # border: no longer lies on it; on a fill surface: bind on the new cage (the following)
                    ln = replace(ln, on_surface=None if ln.id in border else (fl.id, np.zeros((0, 2))))
                lines.append(ln)
            if any(a is not b for a, b in zip(lines, geo.lines)):
                geo = replace(geo, lines=tuple(lines))
            if fl.kind == ff.KIND:  # painting: at the same location on the newly linked surface
                kind = model.KINDS[fl.kind]
                for j, s in enumerate(paint):
                    if s.on_surface is None or s.on_surface[0] != fl.id:
                        continue
                    pts = kind.evaluate(fl, o.geo, s.on_surface[1])
                    b = painting.bound(new, geo, pts) if pts is not None else None
                    paint[j] = replace(s, on_surface=(fl.id, b[0])) if b is not None else replace(s, on_surface=None, points=pts) \
                        if pts is not None else s
            surfaces[i] = new
            out.append(fl.id)
        if out and any(f is not g for f, g in zip(surfaces, o.surfaces)):
            scene.write(oid, geo=geo, surfaces=tuple(surfaces), paint=tuple(paint))
    return out


# ------------------------------------------------------------------------------------------------ Splitting the loft

def _net_rows(fl, geo):
    """Curve surface: the cross rows of the net from bottom to top -> [(grid row, {line ids})] – the lower border, each
    cross net line, the upper border (like Scene.net_rows_lines). [] without net or border."""
    net, sides = fl.data.get("net"), kf._sides(fl, geo)
    g = model.grid(fl, geo)
    if net is None or sides is None or g is None:
        return []
    size = max(float(np.linalg.norm(np.ptp(np.vstack(sides), axis=0))), 1e-9)

    def on_side(lid, s):
        p = geo.points(geo.line(lid))
        side = np.asarray(sides[s], float)
        return all(wz.next_position(side, q)[0] < 1e-6 * size for q in p[::max(1, len(p) // 6)])
    border = kf.border_ids(fl)
    return ([(0, {i for i in border if on_side(i, 0)})] + [(int(at), set(ids)) for ids, at in net["u"]]
            + [(int(net["r"]) - 1, {i for i in border if on_side(i, 2)})])


def loft_rows(fl, geo):
    """The cross-sections of a loft in running direction, each as a set of its line ids: for a loft its cuts, for a
    curve surface (the open loft) the cross rows of its net (_net_rows). -> [{line ids}]"""
    if fl.kind == lf.KIND:
        return [set(kf.members(fl.border[q])) if q is not None else set() for q in fl.data["sources"]]
    if fl.kind == kf.KIND:
        return [ids for _row, ids in _net_rows(fl, geo)]
    return []


def _width(geo):
    return float(np.mean([ln.width.mean() for ln in geo.lines])) if geo.lines else 0.02


def _view(geo, ids):
    return [types.SimpleNamespace(points=geo.points(geo.line(i)), widths=geo.line(i).width) for i in ids
            if geo.line(i) is not None]


def _connected(geo, lid, k, at_lines):
    """Position k (a node) of the new line lid afterwards hangs on the nearest of the lines at_lines: where
    it comes closest to it, it gets a node (inserted – it stays as it is), and both share the
    point (its location applies). -> Geo. (Rows are read only here: an inserted node renumbers them.)"""
    p = geo.P[model.row_from(geo, lid, k)]
    d, target = min((wz.next_position(geo.points(geo.line(i)), p)[0], i) for i in at_lines
                  if i != lid and geo.line(i) is not None)
    q = geo.points(geo.line(target))
    _d, position, t = wz.next_position(q, p)
    geo, j = wz.node_at(geo, target, q[position] * (1 - t) + q[position + 1] * t, position=position, t=t)
    return model.connected(geo, model.row_from(geo, target, j), model.row_from(geo, lid, k))


def _curve_surface_split(fl, geo, span, new_id):
    """Open loft (curve surface): between the cross rows span[i] and span[i] + 1 one new line each exactly
    on the surface (the middle grid row between), from border to border – connected to the border at the ends, to the
    longitudinal net lines at those (shared points). That makes it a net line; the shape stays, it can be
    dragged on purpose. Like Scene.divide_patch. -> (Geo, number of new lines)"""
    grid_rows = _net_rows(fl, geo)
    net = fl.data.get("net")
    if not grid_rows:
        return geo, 0
    g = np.asarray(model.grid(fl, geo), float)
    rows = [row for row, _ids in grid_rows]
    m = int(net["m"])
    columns = [(int(at), list(ids)) for ids, at in net["v"]]
    border = kf.border_ids(fl)
    width = _width(geo)
    new = 0
    for i in sorted(set(span)):
        if not 0 <= i < len(rows) - 1 or rows[i + 1] - rows[i] < 2:
            continue
        pts = g[(rows[i] + rows[i + 1]) // 2].copy()
        positions = [(0, border), (m - 1, border)] + [(col, ids) for col, ids in columns if 0 < col < m - 1]
        b = components.widths_between(pts, _view(geo, border), _view(geo, border), width)
        lid = new_id()
        geo = model.with_line(geo, lid, pts, width=b, node=sorted({k for k, _l in positions}), on_surface=(fl.id, np.zeros((0, 2))))
        for k, lines in positions:
            geo = _connected(geo, lid, k, lines)
        new += 1
    return geo, new


def _loft_split(fl, geo, paint, span, new_id):
    """Loft (hose, ring): in every named section (number of the front cut) a new cut exactly on the
    surface in its middle – a real line of the object and source of the loft, connected to the longitudinal lines
    (shared points where they cross it). What lies on the loft (lines, painting) keeps its location: the rows
    of its location in the grid are converted – a split section becomes two. Like Scene.divide_loft.
    -> (record, Geo, paint layer, number of new cuts)"""
    d = fl.data
    k_ = len(d["sources"])
    g = model.grid(fl, geo)
    step = int(d["span"])
    span = sorted({s for s in span if 0 <= s < (k_ if d["wrap"] and k_ >= 3 else k_ - 1)})
    if g is None or not span:
        return fl, geo, paint, 0
    g = np.asarray(g, float)
    to = bool(d["closed"])
    width = _width(geo)
    cuts = loft_rows(fl, geo)
    if d["wrap"] and k_ >= 3:
        cuts.append(cuts[0])  # ring: after the last one the first again
    sources, fixed_, border = list(d["sources"]), [list(x) for x in d["fixed"]], list(fl.border)
    for s in reversed(span):
        row = g[s * step + step // 2].copy()
        pts = np.vstack([row, row[:1]]) if to else row
        b = np.full(len(pts), width)
        if cuts[s] and cuts[s + 1] and (s + 1) * step < len(g):
            # per point the mean of the two neighbouring cuts at the same position (column of the grid)
            a_, b_ = _view(geo, cuts[s]), _view(geo, cuts[s + 1])
            b = np.array([(components.width_near(a_, g[s * step, j % len(row)], width) +
                           components.width_near(b_, g[(s + 1) * step, j % len(row)], width)) / 2 for j in range(len(pts))])
        positions = [(int(col), kf.members(fl.border[ri])) for ri, col in d["rails"] if 0 <= int(col) < len(row)]
        lid = new_id()
        geo = model.with_line(geo, lid, pts, width=b, node=sorted({0, len(pts) - 1, *(k for k, _l in positions)}))
        for k, lines in positions:  # to the longitudinal lines (in their column): shared points
            geo = _connected(geo, lid, k, lines)
        at = s + 1
        sources.insert(at, len(border))
        border.append(lid)
        for x in fixed_:
            if x[0] >= at:
                x[0] += 1
    old_span, split = (k_ if d["wrap"] and k_ >= 3 else k_ - 1), set(span)

    def converted(uv):
        uv = np.array(uv, float)
        r = uv[:, 0]
        s = np.clip(np.floor(r / step).astype(int), 0, old_span - 1)
        u = r / step - s
        j = s + np.array([sum(1 for x in split if x < si) for si in s], int)
        uv[:, 0] = np.where(np.isin(s, list(split)), (j + np.minimum(2 * u, 2.0)) * step, (j + u) * step)
        return uv
    lines = [replace(ln, on_surface=(fl.id, converted(ln.on_surface[1]), *ln.on_surface[2:])) if ln.on_surface is not None and ln.on_surface[0] == fl.id
              and len(ln.on_surface[1]) else ln for ln in geo.lines]
    geo = replace(geo, lines=tuple(lines))
    paint = tuple(replace(s, on_surface=(fl.id, converted(s.on_surface[1]))) if s.on_surface is not None and s.on_surface[0] == fl.id else s for s in paint)
    new = replace(fl, border=tuple(border), data=dict(d, sources=tuple(sources), fixed=tuple((k, p) for k, p in fixed_)))
    return new, geo, paint, len(span)


def loft_split(scene, jobs):
    """Split loft (Alt+D): jobs = [(surface id, [sections])] – per section (number of the front
    cross-section) a new cross-section in its middle, exactly on the surface (_loft_split, for the open loft
    _curve_surface_split). The shape stays. One write per object. -> number of new cross-sections"""
    je = {}
    for fid, span in jobs:
        hit = read.find(scene, fid)
        if hit is not None and hit[1] is not None and not model.frozen(hit[1]):
            je.setdefault(hit[0].id, []).append((fid, list(span)))
    new = 0
    for oid, entry_list in je.items():
        o = scene.objects[oid]
        geo, paint, surfaces = o.geo, o.paint, list(o.surfaces)
        for fid, span in entry_list:
            i = next(j for j, f in enumerate(surfaces) if f.id == fid)
            fl = surfaces[i]
            if fl.kind == lf.KIND:
                surfaces[i], geo, paint, n = _loft_split(fl, geo, paint, span, scene.new_id)
            elif fl.kind == kf.KIND:
                geo, n = _curve_surface_split(fl, geo, span, scene.new_id)
            else:
                n = 0
            new += n
        if geo is not o.geo:
            scene.write(oid, geo=geo, surfaces=tuple(surfaces), paint=paint)
    return new


# ------------------------------------------------------------------------------------------------ Delete point on the border

NEW_BIND = 0.02  # fraction of the surface size: how close a line must lie to the new outline to stay on it


def border_through(o, row):
    """The surfaces of the object (curve and fill surfaces, not frozen) whose border runs through the row ->
    [(surface, ids of its border lines)]."""
    user = {lid for lid, _k in o.geo.user()[row]}
    out = []
    for fl in o.surfaces:
        if fl.kind in (kf.KIND, ff.KIND) and not model.frozen(fl):
            ids = set(kf.border_ids(fl))
            if ids & user:
                out.append((fl, ids))
    return out


def _row_at(geo, p):
    """Row of the node at location p (exactly) – or None."""
    return next((int(ln.idx[k]) for ln in geo.lines for k in wz.node(ln) if np.array_equal(geo.P[int(ln.idx[k])], p)),
                None)


def _shortest_path(geo, lines, start, target):
    """Shortest path over the lines (node to node, length by arc) from row start to row target ->
    [(line id, ka, kb)] or None (shortest path on the node graph)."""
    import heapq
    graph = {}
    for ln in lines:
        pts = geo.points(ln)
        arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
        ks = wz.node(ln)
        for a, b in zip(ks[:-1], ks[1:]):
            ra, rb = int(ln.idx[a]), int(ln.idx[b])
            if ra == rb:
                continue
            graph.setdefault(ra, []).append((rb, float(arc[b] - arc[a]), ln.id, a, b))
            graph.setdefault(rb, []).append((ra, float(arc[b] - arc[a]), ln.id, b, a))
    dist, before, heap = {start: 0.0}, {}, [(0.0, start)]
    while heap:
        d, p = heapq.heappop(heap)
        if p == target:
            break
        if d > dist.get(p, np.inf):
            continue
        for q, length, lid, ka, kb in graph.get(p, ()):
            if d + length < dist.get(q, np.inf):
                dist[q], before[q] = d + length, (p, lid, ka, kb)
                heapq.heappush(heap, (d + length, q))
    if target not in before:
        return None
    gone, p = [], target
    while p != start:
        q, lid, ka, kb = before[p]
        gone.append((lid, ka, kb))
        p = q
    return gone[::-1]


def _new_bound(fl, geo, paint, before_geo, before_fl, lids):
    """Bind what lay on the surface (lines lids, painting) to the new record fl where it is – or detach it if
    it no longer lies on it (as in the old program). Curve surface: on its rest shape (without
    the lines) within NEW_BIND of the size; fill surface: in the new cage, if a point lies in the rest outline.
    -> (Geo, paint layer)"""
    from .. import cage, loft, netfill
    border = set(kf.border_ids(fl))
    lines = tuple(replace(ln, on_surface=None) if ln.on_surface is not None and ln.on_surface[0] == fl.id else ln for ln in geo.lines)
    geo = replace(geo, lines=lines)
    kind = model.KINDS[before_fl.kind]
    old_paint = [(s, kind.evaluate(before_fl, before_geo, s.on_surface[1]) if s.on_surface is not None and s.on_surface[0] == fl.id else None)
               for s in paint]
    if fl.kind == kf.KIND:
        g = model.grid(fl, geo)
        if g is None:
            return geo, paint
        g = np.asarray(g, float)
        tol = NEW_BIND * float(np.linalg.norm(np.ptp(g.reshape(-1, 3), axis=0)))

        def bind(pts):
            uv, on = loft.bind(pts, None, False, tol, g=g)
            return uv, on
    else:
        pieces = ff.outline(fl, geo)
        if pieces is None or fl.data["rest"] is None:
            return geo, paint
        cage_data, rest = cage.build(pieces, list(fl.data["counts"])), fl.data["rest"]

        def bind(pts):
            uv = cage.bind(pts, cage_data, rest)
            return uv, np.ones(len(uv), bool) if netfill._inside(uv, rest).any() else np.zeros(len(uv), bool)
    new = []
    for ln in geo.lines:
        if ln.id in lids and ln.id not in border:
            uv, on = bind(geo.points(ln))
            if on.any():
                ln = replace(ln, on_surface=(fl.id, uv) if on.all() else (fl.id, uv, on))
        new.append(ln)
    geo = replace(geo, lines=tuple(new))
    out = []
    for s, pts in old_paint:
        if pts is not None:
            uv, on = bind(pts)
            s = replace(s, on_surface=(fl.id, uv)) if on.all() else replace(s, on_surface=None, points=pts)
        out.append(s)
    return geo, tuple(out)


def outline_after_delete(scene, oid, surfaces, neighbors, bridge):
    """A point on the border of surfaces was deleted (delete.points_deleted, Ctrl+Del): the surface takes the
    outline that is still closed over its remaining lines – the shortest path over the lines on it between the
    two open border ends; if there is none and exactly two pieces hung on the point, a straight bridge
    between the neighbouring points closes the outline (bridge() creates it – once, for all surfaces). Otherwise the
    surface holds its shape and continues to be shaped by the remaining lines. As in the old program.
        surfaces    [(record before deleting, ids of its border lines before deleting)] (border_through)
        neighbors   [(row, location, line id, uv)] of the neighbouring points of the deleted pieces (location relative
                    to the object)
    What lay on a surface is bound to its new outline where it is (_new_bound). -> number of bridges"""
    made = {"bridge": None}
    for fl0, border_0 in surfaces:
        o = scene.objects[oid]
        geo, fl = o.geo, o.surface(fl0.id)
        if fl is None:
            continue
        ends = [nb for nb in neighbors if nb[2] in border_0]
        if len(ends) != 2 or np.array_equal(ends[0][1], ends[1][1]):
            continue
        ra, rb = _row_at(geo, ends[0][1]), _row_at(geo, ends[1][1])
        border = [i for i in kf.border_ids(fl) if geo.line(i) is not None]
        on_surface = [ln.id for ln in geo.on_surface(fl.id)]
        gone = _shortest_path(geo, [geo.line(i) for i in on_surface if i not in border], ra, rb) \
            if ra is not None and rb is not None else None
        if gone is None and len(neighbors) == 2 and ra is not None and rb is not None:
            # a line beside the surface that already runs straight between the two takes the place of the bridge
            straight = _shortest_path(geo, [ln for ln in geo.lines if ln.id not in border], ra, rb)
            if straight is not None and sum(
                    float(np.linalg.norm(np.diff(geo.points(geo.line(i))[min(a, b):max(a, b) + 1], axis=0), axis=1).sum())
                    for i, a, b in straight) <= float(np.linalg.norm(geo.P[ra] - geo.P[rb])) * (1 + 1e-6):
                gone = straight
        if gone is not None:
            je = {}
            for lid, ka, kb in gone:
                lo, hi = je.get(lid, (min(ka, kb), max(ka, kb)))
                je[lid] = (min(lo, ka, kb), max(hi, ka, kb))
            new_items = [lid for _o, lid in delete.pieces_as_lines(scene, [(oid, lid, a, b) for lid, (a, b) in je.items()])]
        elif len(neighbors) == 2:
            if made["bridge"] is None:
                made["bridge"] = bridge()
            if made["bridge"] is None:  # its own border already runs straight between the two: nothing is enclosed any more
                delete.deleted(scene, surfaces=[(oid, fl0.id)])
                continue
            new_items = [made["bridge"]]
        else:
            new_items = []
        if not new_items:
            continue
        o = scene.objects[oid]
        geo, fl = o.geo, o.surface(fl0.id)
        ids = [i for i in kf.border_ids(fl) if geo.line(i) is not None] + [i for i in new_items if geo.line(i) is not None]
        ids = list(dict.fromkeys(ids))
        if fl.kind == kf.KIND:
            new = kf.create(geo, fl.id, fl.name, ids)
        else:
            from .. import patch as patch_geo
            sequence = patch_geo.order_loop([geo.points(geo.line(i)) for i in ids])
            new = ff.create(geo, fl.id, fl.name, [(ids[int(i)], bool(f)) for i, f in sequence]) if sequence is not None else None
        if new is None:
            continue
        new = replace(new, settings=fl.settings)
        # (what lies on it now – including the remains of the lines the path was cut from)
        geo2, paint = _new_bound(new, geo, o.paint, geo, fl, {ln.id for ln in geo.on_surface(fl.id)} - set(ids))
        scene.write(oid, geo=geo2, surfaces=tuple(new if f.id == fl.id else f for f in o.surfaces), paint=paint)
    return int(made["bridge"] is not None)
