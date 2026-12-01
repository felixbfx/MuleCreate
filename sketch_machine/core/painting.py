"""Painting and erasing on the core – pure functions that return new parts; the caller writes them with
Scene.write (once per object) and closes the step.

The paint layer belongs to the object (Object.paint: paint strokes, model.Stroke). A paint stroke on a surface of the
object carries only its location in the surface parameter (on_surface = (surface, uv)) – its points follow the surface by
themselves. Otherwise (on a drawing plane, an imported mesh, or a piece that does not lie on the surface) it carries
its points relative to the object, plus the normals (data["normals"], relative to the object: with the inverse
transpose of its transform) and, on a mesh, the lift (data["lift"]).

    stroke = paint_stroke(obj, scene.new_id(), points_local, width, fid=…, data=…)
    scene.write(obj.id, paint=obj.paint + (stroke,))

Erasing cuts lines and paint strokes into pieces (runs: per piece the positions on the old sequence as numbers –
3.25 means: a quarter of the way from point 3 to point 4). Each piece gets a new id (as in the old program: what was
erased is a new line – a surface whose border it was keeps its shape).
"""
from dataclasses import replace

import numpy as np

from .. import cage, loft
from . import fill_surface as ff
from . import curve_surface as kf
from . import loft_surface as lf
from . import model
from .model import Line, Stroke

RAISE = 0.3  # painting on an imported mesh: this far (fraction of the stroke width) above the surface


def bound(fl, geo, points):
    """Location of the points (relative to the object) in the surface parameter – (uv, do all lie on it?) – or None if
    the surface has no shape. The same binding as for lines when following (curve surface, loft: in the grid;
    fill surface: in the cage). Nothing binds to a frozen surface (None): what is painted on it lies only on it."""
    if model.frozen(fl):
        return None
    pts = np.asarray(points, float).reshape(-1, 3)
    if fl.kind == ff.KIND:
        e = model.result(fl, geo)
        if e is None or fl.data["rest"] is None:
            return None
        return cage.bind(pts, e.cage_data, fl.data["rest"]), True
    g = model.grid(fl, geo)
    if g is None:
        return None
    g = np.asarray(g, float)
    size = float(np.linalg.norm(np.ptp(g.reshape(-1, 3), axis=0)))
    to = bool(fl.data.get("closed")) if fl.kind == lf.KIND else False
    uv, on = loft.bind(pts, None, to, kf.BIND_TOL * size, g=g)
    return uv, bool(on.all())


def paint_stroke(o, sid, points, width, fid=None, data=None, normals=None):
    """A new paint stroke of object o (points relative to o). fid: painted on this surface of the object – if all points
    lie on it, it carries only its location on it; otherwise its points (and normals, relative to the object). normals
    may also be a function that gives them: asked only when the stroke carries its points (on its surface it needs
    none - computing them cost the most when putting down a stroke on a fine net). -> stroke"""
    pts = np.asarray(points, float).reshape(-1, 3)
    width = np.full(len(pts), float(width)) if np.ndim(width) == 0 else np.asarray(width, float)
    data = dict(data or {})
    fl = o.surface(fid) if fid is not None else None
    if fl is not None:
        b = bound(fl, o.geo, pts)
        if b is not None and b[1]:
            data = model.without_lies(data)
            data.pop("normals", None)
            return Stroke(sid, width, (fl.id, b[0]), None, data)
        if model.frozen(fl):
            data["surface"] = fl.id  # lies on it like on a drawing plane
    if callable(normals):
        normals = normals()
    if normals is not None:
        data["normals"] = np.asarray(normals, float).reshape(-1, 3)
    return Stroke(sid, width, None, pts, data)


def next_order(scene):
    """Number for the next paint stroke: the newest lies on top (Scene.next_paint_seq) – across all objects."""
    return 1 + max((int(s.data.get("seq", 0)) for o in scene.objects.values() if o.kind == "lines" for s in o.paint),
                   default=0)


def normals_local(transform, normals_world):
    """Normals from the world into an object (the inverse of Transform.direction: with aᵀ), length as before."""
    n = np.asarray(normals_world, float).reshape(-1, 3)
    out = n @ transform.a
    return out * (np.linalg.norm(n, axis=1, keepdims=True) / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-300))


def home(scene, id):
    """Which line object does painting on the canvas id belong to? Painting always follows the surface under the
    brush (Felix 30.11.): it belongs to the object of the surface – whichever object is being edited, even on a
    surface of the backdrop; it does not change the shape. -> id of the object, or None: drawing plane, imported mesh,
    helper surface belong to no object, the painting goes into the active one. (Lines follow another rule:
    draw.home.)"""
    from . import draw
    hit = draw.own_surface(scene, id)
    return hit[0].id if hit is not None else None


# ------------------------------------------------------------------------------------------------ Erasing

def _an(values, q):
    """Values (N, …) at the positions q (numbers on the sequence 0 … N-1) – linear between the neighbours."""
    values = np.asarray(values, float)
    i = np.clip(np.floor(q).astype(int), 0, len(values) - 1)
    j = np.minimum(i + 1, len(values) - 1)
    t = (np.asarray(q, float) - i).reshape((-1,) + (1,) * (values.ndim - 1))
    return values[i] + t * (values[j] - values[i])


def erased_stroke(o, stroke, runs, new_id):
    """What remains of the paint stroke when the eraser hits it: per run a new paint stroke with the same data –
    on a surface with its location on it, otherwise with points (and normals) at the positions of the run.
    -> tuple of the new paint strokes (empty: gone entirely)"""
    out = []
    n = len(stroke.width)
    for q in runs:
        q = np.clip(np.asarray(q, float), 0, n - 1)
        if len(q) < 2:
            continue
        data = dict(stroke.data)
        if data.get("normals") is not None:
            nn = _an(data["normals"], q)
            data["normals"] = nn / np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-300)
        if stroke.on_surface is not None:
            out.append(Stroke(new_id(), _an(stroke.width, q), (stroke.on_surface[0], _an(stroke.on_surface[1], q)), None, data))
        else:
            out.append(Stroke(new_id(), _an(stroke.width, q), None, _an(stroke.points, q), data))
    return tuple(out)


def erased_line(geo, lid, runs, new_id):
    """What remains of the line when the eraser hits it: per run a new line. Its points at whole positions are the old
    rows (whoever was attached there – at an end, at a crossing – stays attached), the cut positions get their own
    points. Nodes of the old line within the run stay nodes, the ends of the run are nodes. A binding to a surface
    goes along (uv at the same positions). The old line is dropped. -> (Geo, [new line ids])"""
    ln = geo.line(lid)
    n = len(ln.idx)
    P, new_p, lines, ids = geo.P, [], [], []
    for q in runs:
        q = np.clip(np.asarray(q, float), 0, n - 1)
        if len(q) < 2:
            continue
        whole = np.isclose(q, np.round(q), rtol=0, atol=1e-9)
        idx = np.empty(len(q), np.int32)
        for k, (x, g) in enumerate(zip(q, whole)):
            if g:
                idx[k] = ln.idx[int(round(x))]
            else:
                idx[k] = len(P) + len(new_p)
                new_p.append(_an(P[ln.idx], np.array([x]))[0])
        old_node = {int(round(x)): k for k, (x, g) in enumerate(zip(q, whole)) if g}
        kn = {0, len(q) - 1} | {old_node[j] for j in ln.node if j in old_node}
        on_surface = None
        if ln.on_surface is not None:
            if len(ln.on_surface[1]) == n:
                on_surface = (ln.on_surface[0], _an(ln.on_surface[1], q)) + ((_an(ln.on_surface[2].astype(float), q) > 0.5,) if len(ln.on_surface) > 2 else ())
            else:
                on_surface = (ln.on_surface[0], np.zeros((0, 2)))
        nid = new_id()
        ids.append(nid)
        lines.append(Line(nid, idx, _an(ln.width, q), tuple(sorted(kn)), on_surface, ln.data))
    rest = []
    for x in geo.lines:
        rest += lines if x.id == lid else [x]
    P = np.vstack([P, np.array(new_p).reshape(-1, 3)])
    lines_new = model.with_junction(tuple(rest), [int(r) for ln2 in lines for r in ln2.idx])
    return model._densified(P, lines_new, model._with_rows(geo.A, len(new_p))), ids


# ------------------------------------------------------------------------------------------------ Flipbook

def flipbook_object(scene, plane_id):
    """The line object with the drawings of a flipbook plane (settings["flipbook"]) – or None."""
    return next((o for o in scene.objects.values() if o.kind == "lines" and o.settings.get("flipbook") == plane_id), None)


def drawings(scene, plane_id):
    """{image: [(object id, paint stroke)]} of the drawings of a flipbook plane."""
    out = {}
    for o in scene.objects.values():
        if o.kind == "lines":
            for s in o.paint:
                if s.data.get("frame") is not None and s.data.get("plane") == plane_id:
                    out.setdefault(int(s.data["frame"]), []).append((o.id, s))
    return out


def drawing_copied(scene, plane_id, src, after):
    """The drawing of image `src` as a new drawing at image `after` (keep painting: the pose stays, one erases and
    paints on it) – into the flipbook object of the plane. Writes into the scene. -> {old id: new id}"""
    o = flipbook_object(scene, plane_id)
    if o is None:
        return {}
    new, idmap = [], {}
    for _oid, s in drawings(scene, plane_id).get(int(src), []):
        n = replace(s, id=scene.new_id(), data=dict(s.data, frame=int(after)))
        idmap[s.id] = n.id
        new.append(n)
    if new:
        scene.write(o.id, paint=o.paint + tuple(new))
    return idmap
