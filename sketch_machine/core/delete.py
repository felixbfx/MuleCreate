"""Delete on the core: one handle that removes objects, surfaces, lines, partial pieces and paint strokes - and
detaches everything that hung on them. Writing happens only via Scene.write / Scene.remove; the caller closes the
undo step (scene.step()).

    report = deleted(scene, objects=[oid], surfaces=[(oid, fid)], lines=[(oid, lid)], pieces=[(oid, lid, a, b)])

What removal entails - nothing in the core afterwards names anything that no longer exists:

  Object            with everything below it (Scene.remove); the drawings of a flipbook plane go with it.
                    An instance of something removed stays and shows nothing (package 2e, decision 4).
  Drawing plane,    lines and paint strokes of other objects that lay on it stay where they are and lie on
  mesh              nothing any more (as in the old program: Scene._detach_curves).
  Surface           lines on it lie on nothing any more, painting stays as free painting at its last place
                    (Scene.write, model._detached); whatever merely lay on it (model.lies) likewise.
  Line              surfaces whose border it was hold their last shape; a loft loses the cut (the follow
                    of the surface kinds). Whoever else hung on its points keeps the points.
  Partial piece     the line is split at its ends, the piece removed; the remaining pieces stay attached at
                    the cut points, surfaces name the chain of pieces in its place.
  Note              an anchor (or arm) on a line from which a partial piece was removed afterwards hangs on the
                    piece it lies on. An anchor (or arm) that pointed to a removed line (or the removed
                    piece) stays where the line last was and names no line any more (identifier 0 = "existed, is deleted" - the notation of the scene file;
                    this is how the pre-check of the brief reports it as lost). An arm to a removed object names
                    object 0. The note itself stays. Decision wave 3 - as in the old program ("deleted ones
                    leave the anchor standing"), only now it is in the record instead of the display.
"""
import types
from dataclasses import replace

import numpy as np

from .. import notes as notes_geo
from . import model
from . import tool as wz

DELETED = 0  # identifier in a note anchor: the line (the object) existed and is deleted


def points_dissolved(scene, points):
    """Dissolve point (Del in point mode): the selected nodes [(object id, line id, position)] disappear as
    handles, the lines stay exactly as they are (tool.node_dissolved). If exactly two
    ends of two open lines meet at the point, both become ONE line (ends_connected - as in the old program).
    Ends, the seam and positions where another line otherwise hangs (crossing, T-piece) cannot be
    dissolved. -> (dissolved, of which two lines connected, rejected)"""
    je = {}
    for oid, lid, k in points:
        je.setdefault(oid, []).append((lid, k))
    made = connected = rejected = 0
    for oid, positions in je.items():
        o = scene.objects.get(oid)
        if o is None or o.kind != "lines":
            continue
        geo, fl, where = o.geo, o.surfaces, {}
        # once per point (place: positions shift when two lines become one)
        locations = []
        for lid, k in positions:
            ln = geo.line(lid)
            if ln is None or k >= len(ln.idx):
                continue
            p = geo.P[int(ln.idx[k])]
            if not any(np.array_equal(p, q) for q, _l in locations):
                locations.append((p, lid))
        for p, lid in locations:
            ln = geo.line(lid)
            k = next((j for j in range(len(ln.idx)) if np.array_equal(geo.P[int(ln.idx[j])], p)), None) if ln is not None else None
            if k is None:
                rejected += 1
                continue
            user = geo.user()[int(ln.idx[k])]
            if len(user) == 2 and len({i for i, _ in user}) == 2:
                (a, ka), (b, kb) = user
                la, lb = geo.line(a), geo.line(b)
                if ka in (0, len(la.idx) - 1) and kb in (0, len(lb.idx) - 1) and not la.closed and not lb.closed:
                    new = ends_connected(geo, fl, a, ka, b, kb)
                    if new is None:
                        rejected += 1
                    else:
                        where.setdefault(a, np.array(geo.points(la)))
                        where.setdefault(b, np.array(geo.points(lb)))
                        geo, fl = new
                        made, connected = made + 1, connected + 1
                    continue
            new = wz.node_dissolved(geo, lid, k)
            if new is None:
                rejected += 1
            else:
                geo, made = new, made + 1
        if where:  # note anchors on the two lines afterwards lie on the one
            notes = _notes_detached(scene, {oid: {lid: (pts, [(i, np.array(geo.points(geo.line(i))))
                                                                  for i in where if geo.line(i) is not None])
                                                     for lid, pts in where.items()}}, ())
        else:
            notes = {}
        if geo is not o.geo or fl is not o.surfaces:
            scene.write(oid, geo=geo, surfaces=fl)
        for nid, settings in notes.items():
            scene.write(nid, settings=settings)
    return made, connected, rejected


def ends_connected(geo, surfaces, a, ka, b, kb):
    """Two open lines that meet with their ends ka and kb in ONE point become one (as in the old program): it
    keeps the identifier of a, its shape is exactly that of both lines, the joint point is no longer a node (it was only
    the end of two lines); b is dropped. Surfaces whose border, net or cuts name both afterwards name a - for
    a curve surface the corners stay in place (patch.spec_for_points), for a fill surface the two
    members of the outline become one. If a surface names only ONE of the two (the other would run beyond its border) or
    they are not neighbours in its outline, nothing is connected (None: the border of the surface would change).
    -> (Geo, surfaces) or None"""
    from .. import patch as patch_geo
    from . import fill_surface as ff
    from . import curve_surface as kf
    la, lb = geo.line(a), geo.line(b)
    na, nb = len(la.idx), len(lb.idx)
    names = lambda fl, i: any(i in kf.members(e) for e in fl.border) or i in _net_ids(fl)
    for fl in surfaces:
        if names(fl, a) != names(fl, b):
            return None
    before_a, before_b = ka == na - 1, kb == 0  # a runs towards the joint, b away from it
    ia, wa = (la.idx, la.width) if before_a else (la.idx[::-1], la.width[::-1])
    ib, wb = (lb.idx, lb.width) if before_b else (lb.idx[::-1], lb.width[::-1])
    ka_k = {k if before_a else na - 1 - k for k in wz.node(la)}
    kb_k = {k if before_b else nb - 1 - k for k in wz.node(lb)}
    idx = np.concatenate([ia, ib[1:]])
    kn = ({k for k in ka_k if k != na - 1} | {na - 1 + k for k in kb_k if k != 0} | {0, len(idx) - 1})
    on_surface = None
    for ln in (la, lb):
        if ln.on_surface is not None:
            on_surface = (ln.on_surface[0], np.zeros((0, 2)))  # (different length: the follow rebinds via the location)
            break
    data = dict(la.data)
    if model.lies(la.data) is None and model.lies(lb.data) is not None:
        data.update({k: lb.data[k] for k in model.LIES if k in lb.data})
    if not (la.data.get("created") and lb.data.get("created")):
        data.pop("created", None)
    m = model.Line(a, idx, np.concatenate([wa, wb[1:]]), tuple(sorted(kn)), on_surface, data)
    new_geo = model.Geo(geo.P, tuple(m if x.id == a else x for x in geo.lines if x.id != b), geo.A)
    src = []
    for fl in surfaces:
        if not names(fl, a):
            src.append(fl)
            continue
        before_fl = fl
        fl = _without_double_members(wz.surfaces_with_replacement((fl,), {b: (a,)})[0])
        single = [e for e in fl.border if not isinstance(e, tuple)]
        if single.count(a) > 1:  # a and b were entries of their own: one stays
            if fl.kind == kf.KIND:
                fl = _curve_surface_new(fl, before_fl, geo, new_geo, patch_geo, kf)
            elif fl.kind == ff.KIND:
                fl = _fill_surface_new(fl, new_geo, a, ff, kf)
            if fl is None:
                return None
        src.append(fl)
    return new_geo, tuple(src)


def _net_ids(fl):
    net = fl.data.get("net")
    return {int(i) for k in ("u", "v") for ids, _at in (net or {}).get(k, ()) for i in
            (ids if isinstance(ids, (tuple, list)) else (ids,))} if net else set()


def _without_double_members(fl):
    """Chains in which the same line appears twice in a row after connecting name it once."""
    def entry(e):
        if not isinstance(e, tuple):
            return e
        out = tuple(i for n, i in enumerate(e) if n == 0 or e[n - 1] != i)
        return out[0] if len(out) == 1 else out
    border = tuple(entry(e) for e in fl.border)
    if border == fl.border:
        return fl
    data = dict(fl.data)
    net = data.get("net")
    if net is not None:
        data["net"] = dict(net, **{k: tuple((entry(tuple(ids)), at) for ids, at in net[k]) for k in ("u", "v")})
    return replace(fl, border=border, data=data)


def _curve_surface_new(fl, before_fl, prior, geo, patch_geo, kf):
    """Border of a curve surface in which a line now appears twice: once, the corners stay where they were (the
    sides from the record before_fl on the block before)."""
    sides = kf._sides(before_fl, prior)
    border = []
    for e in fl.border:
        if e not in border:
            border.append(e)
    chains = [kf.chain(geo, kf.members(e)) for e in border]
    if sides is None or any(k is None for k in chains):
        return None
    pts = [k[0] for k in chains]
    order = patch_geo.order_loop(pts)
    if order is None:
        return None
    corners = [sd[0].copy() for sd in sides]
    order = patch_geo.keep_direction(pts, order, corners)
    spec = patch_geo.spec_for_points(pts, order, corners)
    return replace(fl, border=tuple(border), data=dict(fl.data, order=tuple((int(i), bool(f)) for i, f in order),
                                                    corners=tuple((int(j), float(t)) for j, t in spec), arc=True))


def _fill_surface_new(fl, geo, a, ff, kf):
    """Outline of a fill surface in which a now appears twice: the two members (neighbours in the outline) become one,
    their cage points together. If they are not neighbours: None."""
    positions = [n for n, e in enumerate(fl.border) if e == a]
    gl = list(fl.data["members"])
    pos = [j for j, (i, _flipped) in enumerate(gl) if i in positions]
    if len(pos) != 2:
        return None
    j0, j1 = pos
    if j1 - j0 != 1 and not (j0 == 0 and j1 == len(gl) - 1):
        return None
    if j0 == 0 and j1 == len(gl) - 1:
        j0, j1 = j1, j0  # (across the start of the outline)
    counts = list(fl.data["counts"])
    gone = positions[1]
    border = [e for n, e in enumerate(fl.border) if n != gone]
    flipped_new = lambda i: i - (i > gone) if i is not None else None
    # running direction: the connected member begins where the first of the two began
    if kf.chain(geo, kf.members(a)) is None:
        return None
    new_gl = []
    for j, (i, um) in enumerate(gl):
        if j == j1:
            continue
        if j == j0:
            new_gl.append((flipped_new(positions[0]), None))
            continue
        new_gl.append((flipped_new(i), um))
    c0 = counts[j0] + counts[j1]
    counts = tuple(c0 if j == j0 else c for j, c in enumerate(counts) if j != j1)
    for um_a in (False, True):  # (the direction in which the outline is closed)
        new = replace(fl, border=tuple(border), data=dict(fl.data, counts=counts, members=tuple(
            (i, um_a if um is None else um) for i, um in new_gl)))
        if ff.outline(new, geo) is not None:
            return new
    return None


def deleted(scene, objects=(), surfaces=(), lines=(), pieces=()):
    """See module head. lines names lines AND paint strokes (both carry identifiers from the same source).
    -> report {"objects": [removed ids], "lines": count, "paint_strokes": count, "surfaces": count, "pieces": count}"""
    gone_obj = _with_drawings(scene, objects)
    je = {}  # object id -> {"lines": set, "pieces": {lid: [(a, b)]}, "surfaces": set}
    for oid, lid in lines:
        je.setdefault(oid, {"lines": set(), "pieces": {}, "surfaces": set()})["lines"].add(lid)
    for oid, lid, a, b in pieces:
        je.setdefault(oid, {"lines": set(), "pieces": {}, "surfaces": set()})["pieces"].setdefault(lid, []).append((a, b))
    for oid, fid in surfaces:
        je.setdefault(oid, {"lines": set(), "pieces": {}, "surfaces": set()})["surfaces"].add(fid)
    je = {oid: t for oid, t in je.items() if oid not in gone_obj and oid in scene.objects and scene.objects[oid].kind == "lines"}

    # 1. compute the new parts per object (write nothing yet). gone_lines: {object id: {line id: (their points
    # before, [(identifier, points) of the pieces that remain of it])}} - for the notes
    parts, gone_lines, report = {}, {}, {"objects": [], "lines": 0, "paint_strokes": 0, "surfaces": 0, "pieces": 0}
    for oid, t in je.items():
        o = scene.objects[oid]
        geo, fl, paint = o.geo, o.surfaces, o.paint
        prior = {}  # line id -> (points before, identifiers of all pieces that came from it)
        for lid, ranges in t["pieces"].items():
            if lid in t["lines"] or geo.line(lid) is None:
                continue
            prior[lid] = (np.array(geo.points(geo.line(lid))), [lid])
            for a, b in sorted(set(ranges), reverse=True):  # from the back: the positions before stay valid
                geo, fl, new_items = _without_piece(scene, geo, fl, lid, a, b)
                prior[lid][1].extend(new_items)
                report["pieces"] += bool(new_items) or geo.line(lid) is None
        for lid in t["lines"]:
            ln = geo.line(lid)
            if ln is not None:
                prior[lid] = (np.array(geo.points(ln)), [])
                geo = model.without_line(geo, lid)
                report["lines"] += 1
        if prior:
            gone_lines[oid] = {lid: (pts, [(i, np.array(geo.points(geo.line(i)))) for i in ids if geo.line(i) is not None])
                               for lid, (pts, ids) in prior.items()}
        stays = tuple(s for s in paint if s.id not in t["lines"])
        report["paint_strokes"] += len(paint) - len(stays)
        if len(stays) != len(paint):
            paint = stays
        if t["surfaces"]:
            without = tuple(f for f in fl if f.id not in t["surfaces"])
            report["surfaces"] += len(fl) - len(without)
            fl = without
        new = {k: v for k, v, old in (("geo", geo, o.geo), ("surfaces", fl, o.surfaces), ("paint", paint, o.paint)) if v is not old}
        if new:
            parts[oid] = new
    for oid in gone_obj:  # all lines of a removed object are removed lines
        o = scene.objects[oid]
        if o.kind == "lines" and o.geo.lines:
            gone_lines[oid] = {ln.id: (np.array(o.geo.points(ln)), []) for ln in o.geo.lines}

    # 2. notes that point to removed things: read now where it last was (afterwards the lines no longer exist)
    notes = _notes_detached(scene, gone_lines, gone_obj)

    # 3. write
    holder = {fid for t in je.values() for fid in t["surfaces"]}  # (surfaces of the removed objects including everything below)
    holder |= {fl.id for oid in gone_obj if oid in scene.objects for i in [oid] + scene.below(oid)
                for fl in scene.objects[i].surfaces}
    for oid, new in parts.items():
        scene.write(oid, **new)
    for oid in gone_obj:
        if oid in scene.objects:
            report["objects"] += scene.remove(oid)
    for oid, settings in notes.items():
        if oid in scene.objects:
            scene.write(oid, settings=settings)
    # what lay on removed things (drawing plane, mesh, surface - a frozen one or that of another object) lies
    # on nothing any more
    holder |= set(report["objects"])
    if holder:
        _from_holders_detached(scene, holder)
    return report


def pieces_as_lines(scene, pieces, new_id=None):
    """Partial edges become lines of their own (line commands on partial edges - copy, group, extrude ...): each line
    is split at the ends of its selected pieces (tool.split - the pieces stay connected at the cut,
    surfaces name the chain), note anchors move to the piece they lie on. The caller closes the step. pieces:
    [(object id, line id, a, b)] -> [(object id, line id)] of the lines that are exactly one selected
    piece. new_id: source of the identifiers (by default that of the scene; a drag passes its own so that every
    mouse movement assigns the same ones)."""
    new_id = new_id or scene.new_id
    je = {}
    for oid, lid, a, b in pieces:
        je.setdefault(oid, {}).setdefault(lid, []).append((int(a), int(b)))
    parts, gone_lines, out = {}, {}, []
    for oid, lines in je.items():
        o = scene.objects.get(oid)
        if o is None or o.kind != "lines":
            continue
        geo, fl = o.geo, o.surfaces
        for lid, ranges in lines.items():
            ln = geo.line(lid)
            if ln is None:
                continue
            n = len(ln.idx)
            cuts = sorted({k for ab in ranges for k in ab if 0 < k < n - 1})
            if not cuts:
                out += [(oid, lid)] if any(a == 0 and b == n - 1 for a, b in ranges) else []
                continue
            before = np.array(geo.points(ln))
            ids = {0: lid}
            for s in reversed(cuts):  # from the back: lid keeps the start, the positions before stay valid
                ids[s] = new_id()
                geo, replaced = wz.split(geo, lid, s, ids[s])
                fl = wz.surfaces_with_replacement(fl, replaced)
            starts, ends = [0] + cuts, cuts + [n - 1]
            out += [(oid, ids[a0]) for a0, b0 in zip(starts, ends) if any(a <= a0 and b0 <= b for a, b in ranges)]
            gone_lines.setdefault(oid, {})[lid] = (before, [(i, np.array(geo.points(geo.line(i)))) for i in ids.values()])
        if geo is not o.geo:
            parts[oid] = dict(geo=geo, surfaces=fl)
    notes = _notes_detached(scene, gone_lines, ())
    for oid, new in parts.items():
        scene.write(oid, **new)
    for oid, settings in notes.items():
        scene.write(oid, settings=settings)
    return out


def _with_drawings(scene, objects):
    """The objects to be removed including everything below - and the drawings of a flipbook plane go with it.
    The three fixed drawing planes and object 0 are never removed."""
    gone = []
    for oid in objects:
        o = scene.objects.get(oid)
        if o is None or o.kind == "scene" or (o.kind == "plane" and o.settings.get("preset")):
            continue
        gone += [i for i in [oid] + scene.below(oid) if i not in gone]
    planes = {i for i in gone if scene.objects[i].kind == "plane"}
    if planes:
        gone += [o.id for o in scene.objects.values() if o.kind == "lines" and o.settings.get("flipbook") in planes and o.id not in gone]
    return gone


def _without_piece(scene, geo, surfaces, lid, a, b):
    """Remove the partial piece a..b of line lid: split at its ends (tool.split - the pieces stay connected
    at the cut, surfaces name the chain), remove the piece in between.
    -> (Geo, surfaces, identifiers of the pieces newly created in the process)"""
    ln = geo.line(lid)
    n = len(ln.idx)
    if not 0 <= a < b <= n - 1:
        return geo, surfaces, []
    new_items = []
    if b < n - 1:
        new_items.append(scene.new_id())
        geo, replaced = wz.split(geo, lid, b, new_items[-1])
        surfaces = wz.surfaces_with_replacement(surfaces, replaced)
    piece = lid
    if a > 0:
        piece = scene.new_id()
        new_items.append(piece)
        geo, replaced = wz.split(geo, lid, a, piece)
        surfaces = wz.surfaces_with_replacement(surfaces, replaced)
    return model.without_line(geo, piece), surfaces, new_items


def _notes_detached(scene, gone_lines, gone_obj):
    """-> {object id: new settings} for every note (and object 0 with the shot notes) whose anchors or arms
    point to removed or shortened lines or to removed objects. gone_lines: see deleted."""
    where = {lid: (oid, pts, pieces) for oid, lines in gone_lines.items() for lid, (pts, pieces) in lines.items()}
    gone_obj = set(gone_obj)
    if not where and not gone_obj:
        return {}

    def ref(lid, t):
        """-> (line, share, world point) for an anchor that sat at share t on line lid: the piece it now lies on
        - or DELETED, with the place where the line last was."""
        oid, pts, pieces = where[lid]
        p = notes_geo.curve_point(pts, float(t))
        near = 1e-9 * max(1.0, float(np.abs(pts).max()))
        for sid, spts in pieces:
            d, i, f = wz.next_position(spts, p)
            if d <= near:
                seg = np.linalg.norm(np.diff(spts, axis=0), axis=1)
                return sid, float((seg[:i].sum() + f * seg[i]) / max(float(seg.sum()), 1e-300)), scene.objects[oid].transform.world(p)
        return DELETED, float(t), scene.objects[oid].transform.world(p)

    def detached(d):
        """An anchor or arm (dictionary) with detached reference - or the same."""
        new = {}
        if d.get("curve") in where:
            new["curve"], new["t"], new["point"] = ref(d["curve"], d.get("t", 0.0))
        if d.get("obj") in gone_obj:
            new["obj"] = DELETED
        return dict(d, **new) if new else d

    def note(nd):
        """The note with detached anchors and arms - or the same if none is affected."""
        anchor = []
        for a in nd.get("anchors") or ():
            new = detached(a)
            arms = [detached(m) for m in a.get("members") or ()]
            if any(x is not y for x, y in zip(arms, a.get("members") or ())):
                new = dict(new, members=arms)
            anchor.append(new)
        return dict(nd, anchors=anchor) if any(x is not y for x, y in zip(anchor, nd.get("anchors") or ())) else nd

    out = {}
    for o in scene.objects.values():
        if o.id in gone_obj:
            continue
        if o.kind == "note":
            new = note(o.settings)
            if new is not o.settings:
                out[o.id] = new
        elif o.kind == "scene" and (o.settings.get("timing") or {}).get("notes"):
            tm = o.settings["timing"]
            new_items = [note(nd) for nd in tm["notes"]]
            if any(x is not y for x, y in zip(new_items, tm["notes"])):
                out[o.id] = dict(o.settings, timing=dict(tm, notes=new_items))
    return out


def _from_holders_detached(scene, holder):
    """Lines and paint strokes that lay on a removed drawing plane, a removed mesh or a removed surface
    without being bound to it (model.lies: data["plane"] or data["surface"]) lie on nothing any more -
    they stay where they are."""
    without, on_surface = model.without_lies, lambda t: model.lies(t.data)
    for o in list(scene.objects.values()):
        if o.kind != "lines":
            continue
        new = {}
        if any(on_surface(ln) in holder for ln in o.geo.lines):
            new["geo"] = replace(o.geo, lines=tuple(replace(ln, data=without(ln.data)) if on_surface(ln) in holder else ln
                                                     for ln in o.geo.lines))
        if any(on_surface(s) in holder for s in o.paint):
            new["paint"] = tuple(replace(s, data=without(s.data)) if on_surface(s) in holder else s for s in o.paint)
        if new:
            scene.write(o.id, **new)


# ------------------------------------------------------------------- remove / delete points (Shift+Del, Ctrl+Del)

BRIDGE_POINTS = 12  # points of a bridge (as in the old program)


def _two_ends(geo, lid, k):
    """Do exactly two ends of two open lines hang at the position? -> ((a, ka), (b, kb)) or None."""
    user = geo.user()[int(geo.line(lid).idx[k])]
    if len(user) != 2 or len({i for i, _ in user}) != 2:
        return None
    (a, ka), (b, kb) = user
    la, lb = geo.line(a), geo.line(b)
    if ka in (0, len(la.idx) - 1) and kb in (0, len(lb.idx) - 1) and not la.closed and not lb.closed:
        return (a, ka), (b, kb)
    return None


def new_placed(geo, lid, k):
    """Relay the piece between the neighbour nodes of k (Hermite curve, the same
    point count), k is no longer a point afterwards. Tangents: at a soft neighbour the direction of the line beyond
    it, otherwise the chord. -> Geo"""
    from .move import harden
    ln = geo.line(lid)
    ks = [j for j in wz.node(ln) if j != k]
    a, b = max(j for j in ks if j < k), min(j for j in ks if j > k)
    pts = geo.points(ln)
    pa, pb = pts[a], pts[b]
    chord = pb - pa
    length = float(np.linalg.norm(chord))
    hard = harden(geo, lid, [a, b])
    new_ln = replace(ln, node=tuple(j for j in ln.node if j != k))
    geo = wz._replaced(geo, new_ln)
    if length < 1e-12:
        return geo

    def tangent(j, prior):
        if hard.get(j, 1.0) < 0.5 and 0 < j < len(pts) - 1:
            step = min(3, j) if prior else min(3, len(pts) - 1 - j)
            v = pts[j] - pts[j - step] if prior else pts[j + step] - pts[j]
            n = float(np.linalg.norm(v))
            if n > 1e-12:
                return v / n * length
        return chord

    ta, tb = tangent(a, True), tangent(b, False)
    from .. import components
    t = components._arc_t(pts[a:b + 1])[:, None]
    h00, h10, h01, h11 = 2 * t ** 3 - 3 * t ** 2 + 1, t ** 3 - 2 * t ** 2 + t, -2 * t ** 3 + 3 * t ** 2, t ** 3 - t ** 2
    new = h00 * pa + h10 * ta + h01 * pb + h11 * tb
    ln = geo.line(lid)
    return model.offset(geo, ln.idx[a + 1:b], new[1:-1])


def points_removed(scene, points):
    """Remove points (Shift+Del in point mode): the point disappears, the line runs on
    between the neighbour points anew (new_placed). If two line ends meet there, they first become one
    (ends_connected). Crossings, T-junctions, open ends and seams stay. -> (removed, rejected)"""
    je = {}
    for oid, lid, k in points:
        je.setdefault(oid, []).append((lid, k))
    made = rejected = 0
    for oid, positions in je.items():
        o = scene.objects.get(oid)
        if o is None or o.kind != "lines":
            continue
        geo, fl = o.geo, o.surfaces
        locations = []
        for lid, k in positions:
            ln = geo.line(lid)
            if ln is not None and k < len(ln.idx) and not any(np.array_equal(geo.P[int(ln.idx[k])], q) for q in locations):
                locations.append(np.array(geo.P[int(ln.idx[k])]))
        for p in locations:
            hit = [(ln.id, k) for ln in geo.lines for k in wz.node(ln) if np.array_equal(geo.P[int(ln.idx[k])], p)]
            if not hit:
                rejected += 1
                continue
            lid, k = hit[0]
            ln = geo.line(lid)
            if len(geo.user()[int(ln.idx[k])]) == 1 and 0 < k < len(ln.idx) - 1:
                geo, made = new_placed(geo, lid, k), made + 1
                continue
            pair = _two_ends(geo, lid, k)
            new = ends_connected(geo, fl, *pair[0], *pair[1]) if pair is not None else None
            if new is None:
                rejected += 1
                continue
            (a, ka), _ = pair
            na_before = len(geo.line(a).idx)
            geo, fl = new
            geo, made = new_placed(geo, a, na_before - 1), made + 1
        if geo is not o.geo or fl is not o.surfaces:
            scene.write(oid, geo=geo, surfaces=fl)
    return made, rejected


def points_deleted(scene, points):
    """Delete points (Ctrl+Del in point mode): a deleted point takes along the pieces that
    hang on it - up to the next point of the respective line, not whole lines (deleted with partial pieces: notes,
    surfaces as there). If exactly two pieces hung on it, a straight bridge afterwards connects the two neighbour points
    (it keeps shaping a surface that both neighbours shaped: its place runs straight between their places).
    If the border of a curve or fill surface runs through the point, the surface takes the outline that is still closed via its remaining
    lines, otherwise the bridge (rebuild.outline_after_delete) - a bridge only exists then if
    an outline needs it. -> (deleted, bridges, rejected)"""
    from . import rebuild
    made = bridges = rejected = 0
    locations = []  # (object id, place): positions shift when a point before them is deleted
    for oid, lid, k in points:
        o = scene.objects.get(oid)
        if o is None or o.kind != "lines" or o.geo.line(lid) is None or k not in wz.node(o.geo.line(lid)):
            rejected += 1
            continue
        p = np.array(o.geo.P[int(o.geo.line(lid).idx[k])])
        if not any(i == oid and np.array_equal(p, q) for i, q in locations):
            locations.append((oid, p))
    for oid, p in locations:
        o = scene.objects[oid]
        geo = o.geo
        row = next((int(ln.idx[kk]) for ln in geo.lines for kk in wz.node(ln) if np.array_equal(geo.P[int(ln.idx[kk])], p)), None)
        if row is None:
            made += 1  # (it hung on a point deleted just before and went with it)
            continue
        at_border = rebuild.border_through(o, row)
        pieces, neighbors = [], []
        for i, j in geo.user()[row]:
            ln = geo.line(i)
            ks = wz.node(ln)
            n = len(ln.idx)
            if ln.closed and j == 0:
                positions = [0, n - 1]
            else:
                positions = [j]
            for s in positions:
                if s not in ks:
                    continue
                pos = ks.index(s)
                for ab in [(ks[pos - 1], s) if pos > 0 else None, (s, ks[pos + 1]) if pos < len(ks) - 1 else None]:
                    if ab is None or (i, *ab) in [(x[1], x[2], x[3]) for x in pieces]:
                        continue
                    pieces.append((oid, i, *ab))
                    other = ab[0] if ab[1] == s else ab[1]
                    if int(ln.idx[other]) != row:
                        uv = None
                        if ln.on_surface is not None and len(ln.on_surface[1]) == n and (len(ln.on_surface) < 3 or ln.on_surface[2][other]):
                            uv = (ln.on_surface[0], np.array(ln.on_surface[1][other]))
                        neighbors.append((int(ln.idx[other]), np.array(geo.P[int(ln.idx[other])]), i, uv))
        if not pieces:
            rejected += 1
            continue
        deleted(scene, pieces=pieces)
        made += 1
        two = len(neighbors) == 2 and not np.array_equal(neighbors[0][1], neighbors[1][1])
        if at_border:
            bridges += rebuild.outline_after_delete(scene, oid, at_border, neighbors,
                                                   lambda: _bridge(scene, oid, neighbors) if two else None)
        elif two and _bridge(scene, oid, neighbors) is not None:
            bridges += 1
    return made, bridges, rejected


def _straight_between(geo, za, zb):
    """Does a straight piece of a line already run from row za to row zb?"""
    size = float(np.linalg.norm(geo.P[za] - geo.P[zb]))
    for lid, j in geo.user()[za]:
        ln = geo.line(lid)
        ks = wz.node(ln)
        for k in ks:
            if k == j or int(ln.idx[k]) != zb:
                continue
            q = geo.points(ln)[min(j, k):max(j, k) + 1]
            if float(np.linalg.norm(np.diff(q, axis=0), axis=1).sum()) <= size * (1 + 1e-6):
                return True
    return False


def _bridge(scene, oid, neighbors):
    """Straight bridge between the two neighbour points [(row, place, line id, (surface, uv) or None)] of a
    deleted point - connected at both; if both lay on the same surface, it lies straight between their places
    on it. -> identifier of the bridge; None: a straight line already connects the two (no second one on top of it)"""
    from .. import components
    o = scene.objects[oid]
    geo = o.geo
    (_ra, pa, la_id, uva), (_rb, pb, lb_id, uvb) = neighbors
    row = lambda p: next((int(ln.idx[kk]) for ln in geo.lines for kk in wz.node(ln)
                            if np.array_equal(geo.P[int(ln.idx[kk])], p)), None)
    za, zb = row(pa), row(pb)
    pts = np.linspace(pa, pb, BRIDGE_POINTS)
    if za is not None and zb is not None and _straight_between(geo, za, zb):
        return None
    view = lambda i: [types.SimpleNamespace(points=geo.points(geo.line(i)), widths=geo.line(i).width)] \
        if geo.line(i) is not None else []
    width = components.widths_between(pts, view(la_id), view(lb_id), 0.02)
    on_surface = None
    if uva is not None and uvb is not None and uva[0] == uvb[0] and o.surface(uva[0]) is not None:
        on_surface = (uva[0], np.linspace(uva[1], uvb[1], BRIDGE_POINTS))
    template = geo.line(la_id) or geo.line(lb_id)
    users = {kk: z for kk, z in ((0, za), (BRIDGE_POINTS - 1, zb)) if z is not None}
    lid = scene.new_id()
    geo = model.with_line(geo, lid, pts, width=width, node=(0, BRIDGE_POINTS - 1), users=users, on_surface=on_surface,
                           data=dict(template.data) if template is not None else {})
    scene.write(oid, geo=geo)
    return lid
