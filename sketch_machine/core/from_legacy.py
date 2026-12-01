"""Converter: a scene of the old model -> scene of the core. The only entrance for files before the core format.

A file of versions 1-6 (everything that Mule up to v0.99.304 and the prototypes of stage 2 wrote) is read
by the frozen snapshot sketch_machine/legacy_1_6 (legacy_1_6.read.lies); this module translates the read
scene into the core. It is the only piece of the core that knows the old model - and only that of the frozen
reader (its classes; an old model in the program no longer exists).

What is carried over: per line object the transform, the point table (a net point = one row: nodes with the same
point ID share it) including point attributes, the lines with their properties, the surfaces (curve surface, fill surface,
loft) as records, the paint layer; plus nulls (groups, symmetry, array, instances), drawing planes, imported
meshes, notes and the settings of the scene as objects without geometry. Identifiers stay. What is NOT carried over
is in the report (report["missing"]).
"""
import collections
import os
from dataclasses import replace

import numpy as np

from ..legacy_1_6 import network  # (only the computation with quaternions)
from ..legacy_1_6 import scene as old_model

from . import fill_surface as ff
from . import loft_surface as lf
from . import curve_surface as kf
from . import model
from ..i18n import tr
from .model import ONE, Surface, Geo, Transform, Line, Object, Stroke, Scene, readonly_tree, readonly_dict


def _attribute_local(transform, value):
    """Rotation (quaternion) and size of a point from the world into the transform of the object."""
    q = tuple(float(x) for x in value[:4])
    axes = transform.axes
    if np.linalg.det(axes) > 0 and not np.allclose(axes, np.eye(3), rtol=0, atol=1e-12):
        q = tuple(float(x) for x in network.quat_mul(network.quat_of(axes.T), q))
    return (*q, float(value[4]) / transform.size)


def from_file(data, path):
    """Tree of a file of versions 1-6 -> (scene of the core, report, the read old scene). It is read with
    the frozen snapshot (legacy_1_6.read.lies: open like the old program, translate into object islands,
    save and open again). The core computes every shape itself from border and data; what it takes over from the old model
    is in the file (lines, bindings, border and net of the surfaces, the held shape of a surface without a
    complete border), plus the point IDs (which nodes are the same point) and the assignment of surfaces to
    their line objects. data is modified."""
    from ..legacy_1_6 import read
    old = read.read(data, path)
    return (*from_scene(old, os.path.dirname(os.path.abspath(path))), old)


def _session(old, core, report, basis):
    from .session import Session
    session = Session(core, basis, {"active_plane": old.active_plane.id, "active_mesh": getattr(old.active_mesh, "id", None),
                                    "active_stroke": getattr(old.active_stroke, "id", None),
                                    "frame": old.timing.frame, "multi_ids": list(old.multi_ids)})
    session.report, session.warnings = report, list(old.load_warnings)
    return session


def session_from_file(data, path):
    """File of versions 1-6 -> session on the converted core. The paths of the meshes and videos are relative
    to the folder of the file: that is the folder of the session (as when opening a file in the core format)."""
    core, report, old = from_file(data, path)
    return _session(old, core, report, os.path.dirname(os.path.abspath(path)))


def _is(x, *classes):
    """Exactly this class of the frozen reader (not a derived one: PatchSurface is also a LoftSurface)."""
    return type(x) in classes


def from_scene(old, basis="."):
    """-> (scene of the core, report). old is only read. basis: folder to which the paths of the meshes and videos
    are relative (the folder of the session)."""
    objects = {}  # id -> object (finished records; the scene is built from them at the end in one drag)
    missing = collections.Counter()
    surfaces_from = collections.defaultdict(list)
    frozen_from = collections.defaultdict(list)  # helper surfaces and other frozen ones: only their net
    held = collections.Counter()  # surfaces that come only with their shape (_held)
    orphans = []  # surfaces without a line object (surface with its own outline, border in no object): their shape
    only_shape_ids = set()
    for s in old.surfaces:
        transferable = _is(s, old_model.PatchSurface, old_model.LoftSurface) or (_is(s, old_model.SurfaceObject) and s.kind == "fill")
        if s.frozen is not None and s.owner is not None:
            frozen_from[s.owner].append(s)
        elif transferable and s.owner is not None:
            surfaces_from[s.owner].append(s)
        elif s.owner is None and (s.frozen is not None or transferable):
            orphans.append(s)
        else:
            missing[(tr("Surface {0}/{1}") if s.owner is not None else tr("Surface {0}/{1} without an object"))
                    .format(type(s).__name__, s.kind)] += 1
    for st in old.strokes:
        # surfaces of this object that cannot be carried over with their lines: what lies on them keeps
        # its points (as on a frozen surface) - determined in advance, because the lines depend on it
        for s in surfaces_from.get(st.id, ()):
            if not _with_lines(old, s, {c.id for c in st.curves if not c.paint and len(c.points) >= 2}):
                only_shape_ids.add(s.id)
        if isinstance(st, old_model.SurfaceObject):
            continue
        xf = st.xf
        transform = Transform(xf.a, xf.t) if xf is not None else ONE
        own = {s.id: s for s in surfaces_from.get(st.id, ()) if s.id not in only_shape_ids}
        only_shape = [s for s in surfaces_from.get(st.id, ()) if s.id in only_shape_ids]
        row_id, points, lines, painted, attribute = {}, [], [], [], {}
        for c in st.curves:
            if c.paint:
                painted.append(c)
                continue
            if len(c.points) < 2:
                continue
            local = c.local_points() if c.__dict__.get("_xf") is xf else (xf.local(c.points) if xf is not None else c.points)
            pids = c.pids or {}
            idx = np.empty(len(local), np.int32)
            for k in range(len(local)):
                pid = pids.get(k)
                if pid is not None and pid in row_id:
                    idx[k] = row_id[pid]
                    continue
                if k == len(local) - 1 and k > 1 and np.array_equal(local[0], local[k]):
                    idx[k] = idx[0]  # closed, but without a shared point ID at the seam: ONE row in the core
                    if pid is not None:
                        row_id[pid] = idx[0]
                    continue
                idx[k] = len(points)
                points.append(local[k])
                if pid is not None:
                    row_id[pid] = idx[k]
            on_surface = None
            s = own.get(c.plane_id)
            if s is not None:
                att = s.attached.get(c.id)
                uv = np.asarray(att["uv"], float).reshape(-1, 2) if att is not None and len(att["uv"]) == len(local) \
                    else np.zeros((0, 2))
                on = np.asarray(att["on"], bool) if att is not None and "on" in att else None
                on_surface = (s.id, uv) if on is None or on.all() or len(on) != len(uv) else (s.id, uv, on)
            data = {}
            if c.style != "pencil":
                data["style"] = c.style
            if c.color is not None:
                data["color"] = tuple(float(x) for x in c.color)
            if c.hidden:
                data["hidden"] = True
            if c.generated:
                data["created"] = True
            if c.plane_id is not None and s is None:
                data["plane"] = int(c.plane_id)  # (plane, mesh or surface: _lies_clarified sorts)
            for pid, value in (c.pattr or {}).items():
                if pid in row_id:  # (in the old model in the world; in the core relative to the object - like the points)
                    attribute[int(row_id[pid])] = _attribute_local(transform, value)
            if (idx[1:] == idx[0]).all():  # all positions on one point: a line without length does not exist in the core
                missing[tr("Line without length (all points on one)")] += 1
                continue
            # Two consecutive positions with the same point ID (possible in the old model): in the core no
            # line names a row twice in a row (Geo.check strict). The second position gets a row of its own at the
            # same place - omitting the position would change the shape of the surfaces that the line borders (harbour: up to 9 %).
            for k in np.flatnonzero(idx[1:] == idx[:-1]) + 1:
                idx[k] = len(points)
                points.append(local[k])
            lines.append(Line(c.id, idx, np.asarray(c.widths, float), tuple(sorted(pids)), on_surface, data))
        A = None
        if attribute:
            A = np.tile(model.NEUTRAL, (len(points), 1))
            for row, value in attribute.items():
                A[row] = value
        geo = model._densified(np.array(points, float).reshape(-1, 3), tuple(lines), A)  # (rows of omitted lines)
        present = {ln.id for ln in lines}
        surfaces = []
        for s in own.values():
            fl = _curve_surface(old, s, present) if _is(s, old_model.PatchSurface) else \
                _loft(old, s, present, transform) if _is(s, old_model.LoftSurface) else _fill_surface(old, s, present, transform)
            if fl is None:
                missing[tr("{0} with a border outside its object or without a border").format(type(s).__name__)] += 1
            else:
                surfaces.append(fl)
        existing = {f.id: own[f.id] for f in surfaces}
        surfaces += [_frozen(s, transform) for s in frozen_from.get(st.id, ())]  # (if the surface could not be carried over, the stroke keeps its points)
        for s in only_shape:
            fl = _held(old, s, transform)
            if fl is None:
                missing[tr("{0} with a border outside its object or without a border").format(type(s).__name__)] += 1
            else:
                surfaces.append(fl)
                held[tr("{0} with a border outside its object or without a border").format(type(s).__name__)] += 1
        settings = {}
        # Axes for the gizmo: in the core RELATIVE to the transform (the old model held them in the world and rotated them with every
        # movement) - they are only there if they deviate from the axes of the transform. (The file holds the axes
        # rounded to 5 places: up to 1e-4 they are the same - before, every rotated object of an old
        # file kept an "axes" from rounding noise.)
        axes = transform.inv @ np.asarray(st.axes, float)
        if not np.allclose(axes, np.eye(3), rtol=0, atol=1e-4):
            settings["axes"] = axes
        if st.origin is not None:
            settings["origin"] = np.asarray(st.origin, float)
        if st.flipbook is not None:
            settings["flipbook"] = int(st.flipbook)
        if st.paint_hidden:
            settings["paint_hidden"] = True
        geo = _net_bound(geo, surfaces)
        objects[st.id] = Object(st.id, name=st.name, parent=st.parent, visible=not st.hidden, transform=transform,
                                geo=geo, surfaces=tuple(surfaces), paint=tuple(_stroke(c, xf, existing) for c in painted),
                                settings=readonly_dict(readonly_tree(settings)))
    _without_geometry(old, objects, basis)
    _lies_clarified(objects)
    # order as in the outliner of the old model: scene, planes, then line objects, meshes, nulls, notes
    order = [0] + [p.id for p in old.planes] + [o.id for o in old.strokes + old.meshes + old.nulls] + [n.id for n in old.notes]
    scene = Scene.from_objects([objects[i] for i in order if i in objects])
    shapes = []
    for s in orphans:
        fl = _frozen(s, ONE) if s.frozen is not None else _held(old, s, ONE)
        if fl is None:
            missing[tr("Surface {0}/{1} without an object").format(type(s).__name__, s.kind)] += 1
        else:
            shapes.append(fl)
            if (idx[1:] == idx[0]).all():  # all positions on one point: a line without length does not exist in the core
                missing[tr("Line without length (all points on one)")] += 1
        scene.write(scene.new_id(), kind="lines", name=tr("Surfaces without lines"), surfaces=tuple(shapes))
    if old.brief_task or old.brief_clarified:
        scene.write(scene.new_id(), kind="brief", settings={"task": old.brief_task or {}, "clarified": old.brief_clarified or {}})
    return scene, {"missing": dict(missing), "held": dict(held), "objects": len(scene.objects),
                   "surfaces": sum(len(o.surfaces) for o in scene.objects.values())}


def _lies_clarified(objects):
    """What a line or paint stroke merely lies on was named by the old model with ONE identifier (plane_id): drawing plane,
    mesh or surface. In the core a surface is under data["surface"], a plane or a mesh under data["plane"]
    (model.LIES). If plane_id names nothing that exists in the core (a surface that could not be carried over), the
    part lies on nothing. objects is replaced in place (records before the scene)."""
    surfaces = {f.id for o in objects.values() for f in o.surfaces}
    planes = {o.id for o in objects.values() if o.kind in ("plane", "mesh")}

    def data(d):
        k = d.get("plane")
        d = model.without_lies(d)
        return {**d, **({"surface": k} if k in surfaces else {"plane": k} if k in planes else {})}
    for oid, o in list(objects.items()):
        if o.kind != "lines":
            continue
        lines = tuple(replace(ln, data=data(ln.data)) if ln.data.get("plane") is not None else ln for ln in o.geo.lines)
        paint = tuple(replace(s, data=data(s.data)) if s.data.get("plane") is not None else s for s in o.paint)
        if any(a is not b for a, b in zip(lines, o.geo.lines)) or any(a is not b for a, b in zip(paint, o.paint)):
            objects[oid] = Object(oid, **dict(zip(model.PARTS, o.parts()), geo=replace(o.geo, lines=lines), paint=paint))


def _net_bound(geo, surfaces):
    """The binding of a net line of a curve surface is, in the core, the one computed from the net (Result.fixed_uv) -
    entered as after every follow. The file of version 6 holds it only to five places (the old program
    recomputed it on loading in its reconciliation); without this step the first write on the surface would rebind
    the lines. The computation results remain valid on the new block (model.remember) - every shape is computed
    here once, not again on display."""
    new, results = {}, []
    for fl in surfaces:
        if fl.kind != kf.KIND:
            continue
        e = model.result(fl, geo)
        results.append((fl, e))
        if e is None or e.held:
            continue
        for ln in geo.on_surface(fl.id):
            uv = e.fixed_uv.get(ln.id)
            if uv is not None and len(ln.on_surface) <= 2 and uv.shape == ln.on_surface[1].shape and not np.array_equal(uv, ln.on_surface[1]):
                new[ln.id] = replace(ln, on_surface=(fl.id, uv))
    if not new:
        return geo
    geo = replace(geo, lines=tuple(new.get(ln.id, ln) for ln in geo.lines))
    for fl, e in results:
        model.remember(fl, geo, e)
    return geo


def _curve_surface(old, s, present):
    pieces = lambda cid: old.split_pieces(cid)
    border = [pieces(cid) for cid in s.patch_lines]
    if not border or not s.patch_corners or any(i not in present for r in border for i in (r or ())):
        return None
    shape = None
    hard = None
    if any(r is None for r in border):  # a border line is missing: the surface lives on its last rest shape
        if len(s.curves) < 2:
            return None
        shape = old.object_by_id(s.owner).xf
        rows = np.asarray(s.base_grid(), float)  # (the rest shape: the lines on the surface keep shaping it in the core)
        shape = rows if shape is None else shape.local(rows.reshape(-1, 3)).reshape(rows.shape)
        border = [r if r is not None else (0,) for r in border]
        geo = getattr(s, "_net_geo", None)
        if geo is not None:
            hard = (np.asarray(geo["hard_u"], float), np.asarray(geo["hard_v"], float))
    net = None
    # A held surface (border line missing) whose net the old program no longer knows (after loading: no
    # _net_geo): there ALL lines on it shape the rest shape, also the former net lines - so take over without net
    if s.net and s.net.get("r") and not (shape is not None and hard is None):
        def entries(key):
            out = []
            for ids, at in s.net.get(key, []):
                sub = [i for cid in ids for i in (pieces(cid) or [])]
                out.append((tuple(sub), int(at)))
            return tuple(out)
        net = {"r": int(s.net["r"]), "m": int(s.net["m"]), "u": entries("u"), "v": entries("v"),
                "fis": tuple((int(a["n"]), np.asarray(a["fi"], float)) for a in s.net.get("idx") or ())}
    data = {"order": tuple((int(i), bool(f)) for i, f in s.patch_order),
             "corners": tuple((int(j), float(t)) for j, t in s.patch_corners), "arc": bool(s.patch_arc), "net": net,
             **({"shape": shape} if shape is not None else {}), **({"hard": hard} if hard is not None else {})}
    settings = _settings(s)
    return Surface(s.id, kf.KIND, s.name, tuple(r[0] if len(r) == 1 else tuple(r) for r in border), kf.data_from(data), settings)


def _fill_surface(old, s, present, transform):
    border, members = [], []
    broken = s.rest is None or not s.links
    for cid, um in s.links:
        if cid is None:
            members.append((None, False))
            continue
        ids = [i for c in old.link_ids(cid) for i in (old.split_pieces(c) or [None])]
        if any(i is None for i in ids):
            broken = True
            ids = [0]
        elif any(i not in present for i in ids):
            return None  # outline in another object
        members.append((len(border), bool(um)))
        border.append(ids[0] if len(ids) == 1 else tuple(ids))
    data = {"members": members, "counts": list(s.counts), "rest": s.rest}
    if broken or old._fill_pieces(s) is None:  # never linked or outline interrupted: the surface lives on its last shape
        mesh = s.netmesh if s.netmesh is not None and s.rest is not None else s.fill_mesh()
        if mesh is None:
            return None
        uv = mesh[2] if mesh[2] is not None else np.zeros((len(mesh[0]), 2))
        data["shape"] = (transform.local(np.asarray(mesh[0], float)), np.asarray(mesh[1], np.int32), np.asarray(uv, float))
    settings = _settings(s)
    return Surface(s.id, ff.KIND, s.name, tuple(border), ff.data_from(data), settings)


def _loft(old, s, present, transform):
    border, sources, fixed_, broken = [], [], [], False
    for k, (src, sec) in enumerate(zip(s.sources, s.curves)):
        if src is None:
            sources.append(None)
            fixed_.append((k, transform.local(np.asarray(sec.points, float))))
            continue
        if src[0] != "lines":
            return None  # source "other surface": not yet carried over
        ids = [i for cid in src[1] for i in (old.split_pieces(cid) or [None])]
        if any(i is None for i in ids):
            broken, ids = True, [0]
        elif any(i not in present for i in ids):
            return None
        elif old.loft_source_points(src) is None:
            # The lines of the cut exist, but they form no chain (branch, duplicate line): the old program
            # showed the cut in its last form - the loft lives on its last shape, as in the core when
            # a cut cannot be computed (loft_surface.compute -> None)
            broken = True
        sources.append(len(border))
        border.append(ids[0] if len(ids) == 1 else tuple(ids))
    rails = []
    for cid, col in s.rails:
        ids = old.split_pieces(cid)
        if ids and all(i in present for i in ids):
            rails.append((len(border), int(col)))
            border.append(ids[0] if len(ids) == 1 else tuple(ids))
    data = {"sources": sources, "rails": rails, "span": int(s.span), "wrap": bool(s.wrap), "closed": bool(s.closed),
             "fixed": fixed_}
    if len(s.curves) < 2:
        return None
    if broken:  # the shape that the old program showed
        g = _shown(old, s)
        if g is None:
            return None
        data["shape"] = transform.local(g.reshape(-1, 3)).reshape(g.shape)
    settings = _settings(s)
    return Surface(s.id, lf.KIND, s.name, tuple(border), lf.data_from(data), settings)


def _with_lines(old, s, present):
    """Can the surface be carried over with its lines (its border lies in its own object)? The same check as
    in _curve_surface, _loft and _fill_surface - there it decides, here in advance for the bindings."""
    transform = ONE
    fl = _curve_surface(old, s, present) if _is(s, old_model.PatchSurface) else \
        _loft(old, s, present, transform) if _is(s, old_model.LoftSurface) else _fill_surface(old, s, present, transform)
    return fl is not None


def _shown(old, s):
    """The shape of the surface that the old program showed after opening (in the world; read._shape) - from the reader
    (old.shown), for a scene built in memory (tests) its current one."""
    from ..legacy_1_6.read import _shape
    gez = (getattr(old, "shown", None) or {}).get(s.id)
    return gez if gez is not None else _shape(s)


def _held(old, s, transform):
    """A surface that cannot be carried over with its lines (its border lies in another object or
    is missing, it has no line object, or it owns its outline itself as up to version 4): it comes with the shape
    that the old program showed, as a frozen fill surface - nothing visible is lost; it no longer follows any
    line. Curve surface and loft: their grid as net; fill surface: their net. None: to have no shape.
    The shape is the one the old program showed after opening (read.lies: old.shown); a scene built in
    memory (tests) has its current one."""
    gez = _shown(old, s)
    if gez is None:
        return None
    if isinstance(gez, tuple):  # fill surface: its net
        verts, tris, uv = gez
    else:  # curve surface, loft: its grid as net
        g = gez
        n, m = g.shape[:2]
        verts = g.reshape(-1, 3)
        a = (np.arange(n - 1)[:, None] * m + np.arange(m - 1)[None, :]).ravel()
        tris = np.concatenate([np.stack([a, a + m, a + 1], 1), np.stack([a + 1, a + m, a + m + 1], 1)]).astype(np.int32)
        u, v = np.meshgrid(np.linspace(0.0, 1.0, m), np.linspace(0.0, 1.0, n))
        uv = np.stack([u, v], -1).reshape(-1, 2)
    if not np.isfinite(verts).all():
        return None
    return _as_frozen(s, verts, tris, uv, transform)


def _as_frozen(s, verts, tris, uv, transform):
    shape = (transform.local(np.asarray(verts, float)), np.asarray(tris, np.int32), np.asarray(uv, float))
    data = ff.data_from({"members": (), "counts": (), "rest": None})
    data["frozen"] = model.frozen_from({"shape": shape, "helper": bool(s.aid)})  # (helper surface: model.helper_surface)
    return Surface(s.id, ff.KIND, s.name, (), data, _settings(s))


def _frozen(s, transform):
    """A frozen surface (helper surface) of the old model holds only its net in the world - which shape its
    lines would give is not in the file. It becomes a frozen fill surface without outline with this net
    (relative to the object): it shows and holds exactly the net and follows no line; thawing leaves it in its shape.
    What lies on it lies there only (data["surface"]): it does not belong to the surfaces to which the
    converter binds lines and painting."""
    (verts, tris, uv), _outlines, _sample = s.frozen
    return _as_frozen(s, verts, tris, np.zeros((len(verts), 2)) if uv is None else uv, transform)


def _stroke(c, xf, own):
    """Paint stroke: on a surface of the own object only its binding, otherwise its points relative to the object."""
    data = {"style": c.style, "seq": int(c.seq)}
    if c.color is not None:
        data["color"] = tuple(float(x) for x in c.color)
    if c.frame is not None:
        data["frame"] = int(c.frame)
    if c.hidden:
        data["hidden"] = True
    s = own.get(c.plane_id)
    att = s.attached.get(c.id) if s is not None else None
    if att is not None and len(att["uv"]) == len(c.points) and ("on" not in att or np.asarray(att["on"]).all()):
        return Stroke(c.id, np.asarray(c.widths, float), (s.id, np.asarray(att["uv"], float).reshape(-1, 2)), None, data)
    if c.plane_id is not None:
        data["plane"] = int(c.plane_id)
    if c.lift:
        data["lift"] = float(c.lift)
    if c.normals is not None and len(c.normals) == len(c.points):
        data["normals"] = np.asarray(xf.dirs_local(c.normals) if xf is not None else c.normals, float)
    local = c.local_points() if c.__dict__.get("_xf") is xf else (xf.local(c.points) if xf is not None else c.points)
    return Stroke(c.id, np.asarray(c.widths, float), None, local, data)


# The materials of the old program carry German names; the core names them in English (like file_tree._version_4)
MATERIALS = {"papier": "paper", "stoff": "fabric", "pappe": "cardboard", "holz": "wood", "spruehfarbe": "spray_paint"}


def _settings(s):
    """Settings of a surface (display, brief)."""
    out = {"material": MATERIALS.get(s.material, s.material), "seed": float(s.seed), "opacity": float(s.opacity), "resolution": float(s.resolution)}
    if s.tint is not None:
        out["tint"] = tuple(float(x) for x in s.tint)
    if s.hidden:
        out["hidden"] = True
    if s.picture:
        out["bild"] = s.picture
    if s.binding:
        out["binding"] = s.binding
    return out


def _without_geometry(old, objects, basis):
    """Nulls, drawing planes, imported meshes, notes and the settings of the scene as objects without geometry
    (entered in objects). Their settings are the entries that the old model writes into the file
    (Scene.to_dict - raw: number fields unrounded, images as bytes, as in the binary file; without raw the images would come
    as Base64 text in settings["assets"], and every board, the brief and the image tools would break - audit G4, N1)."""
    tree = old.to_dict(basis, raw=True)

    def place(oid, kind, name, settings, **parts):
        objects[oid] = Object(oid, kind=kind, name=name, settings=readonly_dict(readonly_tree(settings)), **parts)

    without = lambda d, *keys: {k: v for k, v in d.items() if k not in ("id", "name", "parent", "hidden") + keys}
    # The place of every object is stored ONLY in its transform (what the old model writes into the file for it is dropped):
    # Drawing plane  columns of the transform = direction u, direction v, normal; place = centre. size_u/size_v stay their
    # measures in own units (in the world: times the length of the column)
    # Null           axis cross and place; for an instance its size (params.scale) is in the transform
    #   Mesh          its matrix
    for p, d in zip(old.planes, tree["planes"]):
        u, w = np.asarray(p.axis_u, float), np.asarray(p.axis_v, float)
        place(p.id, "plane", p.name, without(d, "origin", "axis_u", "axis_v"), visible=not p.hidden,
             transform=Transform(np.column_stack([u, w, np.cross(u, w)]), np.asarray(p.origin, float)))
    for n, d in zip(old.nulls, tree["nulls"]):
        e = without(d, "origin", "axes")
        k = 1.0
        if n.kind == "instance":
            k = float((n.params or {}).get("scale", 1.0)) or 1.0
            e["params"] = {key: v for key, v in (e.get("params") or {}).items() if key != "scale"}
        place(n.id, "null", n.name, e, parent=n.parent, visible=not n.hidden,
             transform=Transform(np.asarray(n.axes, float) * k, np.asarray(n.origin, float)))
    for m, d in zip(old.meshes, tree["meshes"]):
        x = np.asarray(m.xform, float)
        place(m.id, "mesh", m.name, without(d, "xform"), parent=m.parent, visible=not m.hidden, transform=Transform(x[:3, :3], x[:3, 3]),
             geo=Geo(net=None if m.missing else m.geo))  # (the loaded triangles: the geometry block of the mesh)
    for n, d in zip(old.notes, tree["notes"]):
        place(n.id, "note", d.get("title", ""), without(d))
    # Content of the scene. Not here: what is active and the running image (operation state of the session), task
    # and clarifications of the Sketch Brief (own object "brief" without undo, from_scene)
    settings = {k: tree[k] for k in ("global_note", "sun", "light_bands", "note_scale", "timing", "assets") if k in tree}
    if "timing" in settings:
        settings["timing"] = {k: v for k, v in settings["timing"].items() if k != "frame"}
    place(0, "scene", "", settings)
