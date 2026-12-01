"""Convert symmetry and array into real geometry (Alt+C, like "Convert" in Cinema 4D) - on the core.

From the inside out: first the generators inside, then the selected one; this yields exactly what the copies showed
(each generator acts on the result below it). Afterwards every generator is an ordinary null with everything below it.

Symmetry: first it is really cut at the plane - lines are split there, the pieces on the mirror side
are dropped, as are surfaces entirely on the mirror side. A surface that extends across the plane gets a real
seam line (its intersection with the plane) and is rebuilt from the new outline (curve and fill surfaces; lines
on it stay bound). If that is not possible (tube, outline falls apart), it stays whole - the report says so. Then
everything is copied and mirrored: moving means setting the transform - the copy gets the mirrored transform. Each
mirrored line object is then merged into its original (tool.merged; "converting symmetry yields one
object", Felix 11.11.): a line lying entirely on the plane becomes ONE line again with its original, and
nodes of the copy on the plane that lie on a node of the original become one point - the halves are one net.
Array: everything is duplicated per copy and put in its place (transform) - nothing is welded.
"""
from dataclasses import replace

import numpy as np

from .. import arrays, generators
from . import clipboard, surfaces as fk, fill_surface as ff, curve_surface as kf, read, delete, model
from . import tool as wz
from .model import Transform

SIDE = 1e-6  # this close to the plane counts as on it (cut, weld)


def converted(core, gid, line_object):
    """Convert the generator gid and all generators below it (into the open step). line_object(): name of a
    new line object. -> report {copies, cut, neu_gebildet, behalten [names], removed, welded}"""
    report = {"copies": 0, "cut": 0, "rebuilt": 0, "kept": [], "removed": 0, "welded": 0}
    inner = [i for i in core.below(gid) if _generator(core.objects[i])]
    for g in sorted(inner, key=lambda i: -len(read.ancestors(core, i))) + [gid]:  # the deepest first
        _one(core, g, report, line_object)
    return report


def _generator(o):
    return o.kind == "null" and read.null_kind(o) in ("symmetry", "array")


def _one(core, gid, report, line_object):
    g = core.objects[gid]
    if _generator(g) and generators.is_on(g):
        if read.null_kind(g) == "symmetry":
            n, o = generators.mirror_plane(g)
            cut(core, gid, n, o, report)
            r = generators.reflection(n, o)
            pairs = _copied(core, core.below(gid), r[:3, :3], r[:3, 3], line_object)
            report["copies"] += 1
            for old, new in pairs:
                if core.objects[old].kind == "lines":
                    report["welded"] += _in_original(core, old, new, n, o)
        else:
            mats = arrays.matrices(core, g)  # (from the original: the content changes right away)
            source = core.below(gid)  # (only the original, not the copies already made)
            for m in mats[1:]:
                _copied(core, source, m[:3, :3], m[:3, 3], line_object)
                report["copies"] += 1
    e = {k: v for k, v in core.objects[gid].settings.items() if k != "params"}
    core.write(gid, settings=dict(e, kind="null"))


def _copied(core, ids, a, t, line_object):
    """Copy everything in ids once (like copy/paste: own identifiers, surfaces on their copied lines) and
    put the copies in their place with x -> a x + t (their transform). The copy lies where the original lies (in the same
    null). -> [(original id, copy id)]"""
    ids = [i for i in ids if i in core.objects]
    if not ids:
        return []
    ab = clipboard.copied(core, ids)
    new, _refs = clipboard.pasted(core, ab, "objects", line_object=line_object)
    pairs = list(zip([st["id"] for st in ab.objects], new))
    for _old, oid in pairs:
        o = core.objects[oid]
        core.write(oid, transform=Transform(a @ o.transform.a, a @ o.transform.t + t))
    return pairs


def _in_original(core, old, new, n, o):
    """Put the mirrored line object back into its original old: lines entirely on the plane become one again with
    their original (they carry its origin), nodes on the plane are welded. -> number of welded points"""
    a, b = core.objects[old], core.objects[new]
    wa, wb = a.world(), b.world()
    on_surface = lambda w, ln: float(np.abs((w[ln.idx] - o) @ n).max()) < SIDE
    tol = wz.TOL
    twins = {}
    for ln in b.geo.lines:
        if not on_surface(wb, ln):
            continue
        q = wb[ln.idx]
        for x in a.geo.lines:
            p = wa[x.idx]
            if len(p) == len(q) and on_surface(wa, x) and (np.abs(p - q).max() < tol or np.abs(p - q[::-1]).max() < tol):
                twins[ln.id] = x.id
                break
    if twins:
        core.write(new, geo=model.Geo(b.geo.P, tuple(
            replace(ln, data=dict(ln.data, **{wz.ORIGIN: (old, twins[ln.id])})) if ln.id in twins else ln
            for ln in b.geo.lines), b.geo.A))
        b = core.objects[new]
    plane = [wb[ln.idx[k]] for ln in b.geo.lines if ln.id not in twins for k in wz.node(ln)
             if abs(float((wb[ln.idx[k]] - o) @ n)) < SIDE]
    parts, _report = wz.merged(core.objects[old], b, tol=max(tol, 1e-9))
    geo = parts["geo"]
    a = core.objects[old]
    before = len(geo.P)
    for p in plane:
        geo = wz.connected_at(geo, a.transform.local(p), tol / a.transform.size)
    core.write(old, geo=geo, surfaces=parts["surfaces"], paint=parts["paint"])
    core.remove(new)
    return before - len(geo.P)


# ------------------------------------------------------------------------------------------------ cut at the plane

def _side(pts, n, o):
    return (np.asarray(pts, float) - o) @ n


def cut(core, gid, n, o, report):
    """Cut everything below gid at the plane (n.(x - o) >= 0 remains)."""
    for oid in [i for i in core.below(gid) if core.objects[i].kind == "lines"]:
        _object_cut(core, oid, n, o, report)


def _object_cut(core, oid, n, o, report):
    x = core.objects[oid]
    nl, ol = x.transform.a.T @ n, x.transform.local(o)  # the plane relative to the object (distances as in the world)
    plan = {}  # surface id -> "stays" | "gone" | (net, border lines)
    for fl in x.surfaces:
        net = read.net(fl, x.geo, read.BUILD_QUALITY, read.BUILD_FINE)
        if net is None:
            continue
        d = _side(net[0], nl, ol)
        if d.min() >= -SIDE:
            plan[fl.id] = "stays"
        elif d.max() <= SIDE:
            plan[fl.id] = "gone"
        else:
            plan[fl.id] = (net, [i for e in fl.border for i in kf.members(e)])
    geo, surfaces = x.geo, x.surfaces
    gone = []
    for ln in list(geo.lines):
        d = _side(geo.points(ln), nl, ol)
        if d.min() >= -SIDE:
            continue
        report["cut"] += 1
        if d.max() <= SIDE:
            gone.append(ln.id)
            continue
        geo, pieces, replaced = _split_at_plane(geo, ln.id, nl, ol, core.new_id)
        if replaced:
            surfaces = wz.surfaces_with_replacement(surfaces, replaced)
        for lid in pieces:  # pieces on the mirror side (their middle counts) are dropped
            p = geo.points(geo.line(lid))
            middle = p[len(p) // 2] if len(p) > 2 else p.mean(axis=0)
            if float((middle - ol) @ nl) < 0:
                gone.append(lid)
    core.write(oid, geo=geo, surfaces=surfaces)
    drop = [(oid, fid) for fid, w in plan.items() if w == "gone"]
    delete.deleted(core, surfaces=drop, lines=[(oid, lid) for lid in gone])
    report["removed"] += len(drop)
    for fid, w in plan.items():
        if isinstance(w, tuple):
            if _with_seam(core, oid, fid, w[0], w[1], nl, ol):
                report["rebuilt"] += 1
            else:
                report["kept"].append(core.objects[oid].surface(fid).name)
    x = core.objects[oid]
    if not x.geo.lines and not x.surfaces and not x.paint:
        core.remove(oid)
        report["removed"] += 1


def _split_at_plane(geo, lid, n, o, new_id):
    """Split the line at every side change: if a point lies on the plane there, at it, otherwise at the intersection of
    the piece (a new point). -> (Geo, pieces in running direction, replacement {lid: pieces} or {})"""
    ln = geo.line(lid)
    pts = geo.points(ln)
    d = _side(pts, n, o)
    s = np.where(d > SIDE, 1, np.where(d < -SIDE, -1, 0))
    locations = []  # (piece i, share t) or (position k, None)
    last, li = 0, None
    for i, x in enumerate(s):
        if x == 0:
            continue
        if last and x != last:
            on_surface = [k for k in range(li + 1, i) if s[k] == 0]
            locations.append((on_surface[0], None) if on_surface else (li, float(d[li] / (d[li] - d[i]))))
        last, li = x, i
    rows = []
    for i, t in sorted(locations, reverse=True):  # from the back: the positions before stay valid
        if t is None:
            rows.append(int(geo.line(lid).idx[i]))
        else:
            geo, k = wz.point_pasted(geo, lid, i, t)
            rows.append(int(geo.line(lid).idx[k]))
    ln = geo.line(lid)
    if ln.closed and rows:  # the seam onto the first cut
        from .move import seam_relocated
        geo = seam_relocated(geo, lid, int(np.flatnonzero(ln.idx == rows[0])[0]))
        ln = geo.line(lid)
    positions = sorted({k for k in range(1, len(ln.idx) - 1) if int(ln.idx[k]) in set(rows)}, reverse=True)
    pieces = [lid]
    for k in positions:
        new = new_id()
        geo, _e = wz.split(geo, lid, k, new)
        pieces.insert(1, new)
    return geo, pieces, ({lid: tuple(pieces)} if len(pieces) > 1 else {})


def _seam_chains(verts, tris, n, o):
    """Cut edges of the cut net on the plane as polylines (the longest first)."""
    v, t = generators.clip_mesh(verts, tris, n, o)
    edges = {}
    for tri in t:
        for k in range(3):
            e = (int(min(tri[k], tri[(k + 1) % 3])), int(max(tri[k], tri[(k + 1) % 3])))
            edges[e] = edges.get(e, 0) + 1
    on_surface = np.abs(_side(v, n, o)) < SIDE
    seam = [e for e, c in edges.items() if c == 1 and on_surface[e[0]] and on_surface[e[1]]]
    nb = {}
    for a, b in seam:
        nb.setdefault(a, []).append(b)
        nb.setdefault(b, []).append(a)
    chains, used = [], set()
    for start in [k for k, vs in nb.items() if len(vs) == 1] + list(nb):
        if start in used:
            continue
        chain, before, now = [start], None, start
        used.add(start)
        while True:
            further = [x for x in nb[now] if x != before and x not in used]
            if not further:
                break
            before, now = now, further[0]
            used.add(now)
            chain.append(now)
        if len(chain) >= 2:
            chains.append(v[chain])
    chains.sort(key=lambda p: -float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()))
    return chains


def _with_seam(core, oid, fid, net, border_before, n, o):
    """Rebuild a surface that extended across the plane with a seam. -> True if it worked."""
    x = core.objects[oid]
    fl = x.surface(fid)
    if fl is None or fl.kind not in (kf.KIND, ff.KIND):
        return False
    geo = x.geo
    chains = _seam_chains(net[0], net[1], n, o)
    if len(chains) != 1:
        return False  # falls apart into several parts or no cut
    border = [i for e in fl.border for i in kf.members(e) if geo.line(i) is not None]  # what remained of the old border
    on_plane = [(lid, k) for lid in border for k in (0, len(geo.line(lid).idx) - 1)
                 if abs(float((geo.P[geo.line(lid).idx[k]] - o) @ n)) < SIDE]
    rows = list(dict.fromkeys(int(geo.line(lid).idx[k]) for lid, k in on_plane))
    if len(rows) != 2:
        return False
    seam = chains[0].copy()
    a, b = geo.P[rows[0]], geo.P[rows[1]]
    if np.linalg.norm(seam[0] - a) + np.linalg.norm(seam[-1] - b) > np.linalg.norm(seam[0] - b) + np.linalg.norm(seam[-1] - a):
        seam = seam[::-1]
    size = float(np.linalg.norm(np.ptp(net[0], axis=0)))
    if np.linalg.norm(seam[0] - a) > 0.05 * size or np.linalg.norm(seam[-1] - b) > 0.05 * size:
        return False  # the seam does not meet the cut border lines
    seam[0], seam[-1] = a, b
    width = lambda z: next(float(ln.width[list(ln.idx).index(z)]) for ln in geo.lines if z in ln.idx)
    arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(seam, axis=0), axis=1))])
    wa, wb = width(rows[0]), width(rows[1])
    sid = core.new_id()
    geo = model.with_line(geo, sid, seam, width=wa + (wb - wa) * arc / max(arc[-1], 1e-12),
                           users={0: rows[0], len(seam) - 1: rows[1]})
    for ln in geo.on_surface(fid):  # Lines on the surface that now end at the seam: a shared point there
        for k in (0, len(ln.idx) - 1):
            p = geo.P[geo.line(ln.id).idx[k]]
            if abs(float((p - o) @ n)) < SIDE and wz.next_position(geo.points(geo.line(sid)), p)[0] < 1e-4 * max(size, 1e-9):
                geo, j = wz.node_at(geo, sid, p, tol=1e-4 * max(size, 1e-9))
                za, zb = model.row_from(geo, sid, j), model.row_from(geo, ln.id, k)
                if za != zb:
                    geo = model.connected(geo, za, zb)
    lids = border + [sid]
    if fl.kind == kf.KIND:
        new = kf.create(geo, fid, fl.name, lids)
    else:
        loops = fk.outlines(geo, lids)
        new = ff.create(geo, fid, fl.name, [(lid, bool(um)) for lid, um in loops[0]]) \
            if not isinstance(loops, str) and len(loops) == 1 else None
    if new is None:
        return False
    new = replace(new, settings=fl.settings)
    core.write(oid, geo=geo, surfaces=tuple(new if f.id == fid else f for f in core.objects[oid].surfaces))
    return True
