"""The fill surface on the new model - computed with the existing compute cores (cage.py, netfill.py).

What the surface is:
    definition          border (lines or chains of its outline), data["members"]: the outline in running direction -
                        per member (number in border or None = straight gap, reversed?)
    not computable      data["counts"] and data["rest"]: the cage as it was distributed on linking (points per
                        member, rest outline flat); data["shape"]: the last net, as long as none can be
                        computed from the lines (outline interrupted, line missing) or the surface was never linked
    derived             the net (grid): (points, triangles, uv) - the cage from the current outline carries the
                        rest net, lines on the surface shape it (net lines exactly from border to border, the others
                        taut in between)

Lines on the surface shape it and are never moved by it (as with the curve surface); their place in the cage (uv) is stored
on the line.
"""
from dataclasses import replace

import numpy as np

from .. import cage, components, netfill, netsurf
from . import curve_surface as kf
from . import model
from .model import COUNTER, Result, Surface, readonly

KIND = "fill_surface"
SETTINGS_INPUTS = ("resolution",)  # (the density of the net: model.same_inputs)


def create(geo, fid, name, members):
    """Record from the outline: members = [(line id | chain | None for a straight gap, reversed?)] in
    running direction - or None if the outline is not closed."""
    border, gl = [], []
    for e, um in members:
        if e is None:
            gl.append((None, False))
        else:
            gl.append((len(border), bool(um)))
            border.append(e if isinstance(e, int) else tuple(e))
    fl = Surface(fid, KIND, name, tuple(border), {"members": tuple(gl), "counts": (), "rest": None})
    pieces = outline(fl, geo)
    if pieces is None:
        return None
    lengths = [float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) for p in pieces]
    counts = tuple(int(c) for c in cage.allocate(lengths))
    return replace(fl, data=dict(fl.data, counts=counts, rest=readonly(cage.flat(cage.build(pieces, counts)))))


def data_from(d):
    out = {"members": tuple((None if i is None else int(i), bool(um)) for i, um in d["members"]),
           "counts": tuple(int(c) for c in d["counts"]),
           "rest": readonly(np.asarray(d["rest"], float).reshape(-1, 2)) if d.get("rest") is not None else None}
    if d.get("shape") is not None:
        v, t, uv = d["shape"]
        out["shape"] = (readonly(v), readonly(t, np.int32), readonly(uv))
    return out


def shapes(fl, lines):
    """Which lines determine the shape (model.Lines.inputs) -> (identifiers of the lines of the outline, of the lines on
    it).
    If a line of the outline is missing (or the surface was never linked), it holds its whole last shape (follow,
    data["shape"]) - then no line determines anything, not even one on it. An outline that is merely apart (outline:
    unterbrochen) still counts: if it moves together again, the surface follows it."""
    border = kf.border_ids(fl)
    if fl.data["rest"] is None or not border or any(ln is None or len(ln.idx) < 2 for ln in map(lines.line, border)):
        return (), ()
    return border, [ln.id for ln in lines.on_surface(fl.id)]


def outline(fl, geo):
    """The pieces of the outline from the current lines (gaps as straight pieces) or None: line missing or the
    outline is interrupted. (like Scene._fill_pieces)"""
    lines = []
    for i, um in fl.data["members"]:
        if i is None:
            lines.append(None)
            continue
        k = kf.chain(geo, kf.members(fl.border[i]))
        if k is None:
            return None
        lines.append(k[0][::-1] if um else k[0])
    known = [p for p in lines if p is not None]
    if not known:
        return None
    size = float(np.linalg.norm(np.ptp(np.vstack(known), axis=0)))
    tol = max(1e-4 * size, 1e-7)
    n = len(lines)
    pieces = []
    for k, pts in enumerate(lines):
        if pts is None:  # straight gap from the end of the previous to the start of the next piece
            prev = next(lines[(k - j) % n] for j in range(1, n + 1) if lines[(k - j) % n] is not None)
            nxt = next(lines[(k + j) % n] for j in range(1, n + 1) if lines[(k + j) % n] is not None)
            pieces.append(np.array([prev[-1], nxt[0]]))
            continue
        follow = lines[(k + 1) % n]
        if follow is not None and n > 1 and np.linalg.norm(pts[-1] - follow[0]) > tol:
            return None
        pieces.append(np.asarray(pts, float))
    return pieces


def _net_ids(fl, geo):
    """Net lines of a fill surface: chains of lines on it that hang on the outline at both ends (two different points).
    -> ids of their pieces"""
    border = set(kf.border_ids(fl))
    border_rows = set()
    for i in border:
        ln = geo.line(i)
        if ln is not None:
            border_rows.update(int(r) for r in ln.idx)
    out = set()
    for ids, _pts, rows, _st in kf._net_chains(fl, geo, border):
        a, b = int(rows[0]), int(rows[-1])
        if a in border_rows and b in border_rows and a != b:
            out |= set(ids)
    return out


def compute(fl, geo):
    """The computation result from record and geometry - a pure function. -> result or None.
        .shape    the net (points, triangles, uv)        .cage_data  the cage from the current outline (for the painting)"""
    rest = fl.data["rest"]
    pieces = outline(fl, geo) if rest is not None else None
    if pieces is None or len(fl.data["counts"]) != len(pieces):
        return None
    cage_now = cage.build(pieces, list(fl.data["counts"]))
    dom = netfill.domain(rest, netfill.DENSITY * float(fl.settings.get("resolution", 1.0)))
    base = dom.weights @ cage_now
    ans, refs = kf.views(geo)
    nets = _net_ids(fl, geo)
    uv, target, group, hard, fnet = [], [], [], [], []
    for ln in geo.on_surface(fl.id):
        if len(ln.on_surface[1]) != len(ln.idx):
            continue
        v = ans[ln.id]
        idx = netsurf.samples(v.points, ln.on_surface[1], None, components.knots(v))
        if len(idx):
            uv.append(ln.on_surface[1][idx])
            target.append(v.points[idx])
            group.append(np.full(len(idx), ln.id))
            hard.append(components.crease_along(v, refs)[idx])
            fnet.append(np.full(len(idx), ln.id in nets))
    if uv:
        uv_a, tg_a, gr_a, hd_a = np.vstack(uv), np.vstack(target), np.concatenate(group), np.concatenate(hard)
        net = np.concatenate(fnet)
        normal = cage.normal(cage_now)
        if net.any():  # net lines shape exactly and round (pure sheet metal)
            base = base + netfill.solve(dom, base, uv_a[net], tg_a[net], gr_a[net], normal, hard=hd_a[net], stiff=None)
        if not net.all():  # the others span in between; the net lines hold
            base = base + netfill.solve(dom, base, uv_a, tg_a, gr_a, normal, hard=hd_a)
    return Result(shape=(readonly(base), dom.tris, dom.points), cage_data=cage_now)


def evaluate(fl, geo, uv):
    """Place in the cage -> points on the current shape (painting follows the surface). If the surface holds its last shape
    (data["shape"]: outline interrupted), on that - it is computed on the same rest net. None: no shape /
    never linked."""
    e, rest = model.result(fl, geo), fl.data["rest"]
    if rest is None:
        return None
    dom = netfill.domain(rest, netfill.DENSITY * float(fl.settings.get("resolution", 1.0)))
    if e is None:
        shape = fl.data.get("shape")
        if shape is None or len(shape[0]) != len(dom.points):
            return None
        verts = np.asarray(shape[0], float)
        return netfill.evaluate(dom, verts, uv, lambda q: verts[np.argmin(
            np.linalg.norm(dom.points[None] - np.asarray(q, float)[:, None], axis=2), axis=1)])
    return netfill.evaluate(dom, e.shape[0], uv, lambda q: cage.evaluate(q, rest, e.cage_data))


def follow(fl, geo, prior=None):
    """After a change of the geometry that touches the surface: -> (record, geometry, None), the net anew
    (entered on the block). The binding of a line on the fill surface is its place in the cage; unlike the
    curve surface it is determined ANEW when someone moves the line (like Scene._sync_fills) - and always on the
    cage of NOW: the points of a line are where it is now, so its place in the surface is searched as it is
    now. If only the outline moves, the binding stays - then the line shapes the surface. The surface never moves
    points.
    (Decision package 2e, unlike the old program: there, if line and outline moved in the same step, the cage BEFORE
    was searched - that comes from the painting that follows the surface, and is the wrong place for a line: if one dragged outline
    and line together, the surface deformed instead of going along (review R, A1).)"""
    COUNTER["nachfuehren"] += 1
    rest, counts = fl.data["rest"], list(fl.data["counts"])
    pieces = outline(fl, geo) if rest is not None else None
    if pieces is None or len(counts) != len(pieces):
        shape = model.shape_before(fl, prior)  # the last shape stays - in the record
        new = replace(fl, data=dict(fl.data, shape=shape)) if shape is not None else replace(fl)
        model.remember(new, geo, None)
        return new, geo, None
    cage_data = None
    lines = []
    border = set(kf.border_ids(fl))
    for ln in geo.lines:
        if ln.on_surface is not None and ln.on_surface[0] == fl.id and ln.id not in border:
            old = prior.line(ln.id) if prior is not None else None
            moved = old is None or old.on_surface is None or old.on_surface[0] != fl.id or not np.array_equal(prior.points(old), geo.points(ln))
            if len(ln.on_surface[1]) != len(ln.idx) or (moved and old is not None):
                cage_data = cage.build(pieces, counts) if cage_data is None else cage_data
                ln = replace(ln, on_surface=(fl.id, cage.bind(geo.points(ln), cage_data, rest)))
        lines.append(ln)
    if any(a is not b for a, b in zip(lines, geo.lines)):
        geo = replace(geo, lines=tuple(lines))
    new = replace(fl, data={k: v for k, v in fl.data.items() if k != "shape"})
    COUNTER["gitter"] += 1
    model.remember(new, geo, compute(new, geo))
    return new, geo, None


model.KINDS[KIND] = __import__("sys").modules[__name__]
