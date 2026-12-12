"""Sketch Brief: export for AI-assisted further processing (e.g. rebuilding in Houdini).

A folder with
  brief.md     - concise, readable description: dimensions, objects, lines, surfaces (material, color), notes
  brief.json   - the same information structured (for scripts, e.g. Python SOPs)
  views/       - rendered views (perspective, top, front, right) without drawing aids, labeled with the
                 top-level groups; per note note_N#.png: where it points
  scene.usd    - the scene as USD (usd_export, binary): hierarchy, surfaces as polymeshes, lines as curves,
                 imported meshes referenced, symmetry/array computed out, notes as points
  notes/       - images from the note boards
Identifiers: L# lines, S# stroke objects, F# drawing surfaces, N# notes, M# imported meshes, H# nulls - the same
everywhere. Only visible things go into the brief.
"""
import contextlib
import datetime
import json
import math
import weakref
import os
import re

import numpy as np

from . import components, i18n, paths
from .camera import view_for_back
from .core import curve_surface as kf
from .core import read, loft_surface as lf, model
from .core import selection

FORMAT = "sketch-brief"
VERSION = 1
LINE_LIST_MAX = 400  # more lines: only summarized in the brief (all in JSON/USD)
VIEWS = (("persp", (0.62, 0.48, 0.62), False), ("top", (0, 1, 0), True), ("front", (0, 0, 1), True),
         ("right", (1, 0, 0), True), ("back", (0, 0, -1), True))
# Hero cameras without any of the artist's own: three default angles (view direction "back" as in VIEWS);
# named neutrally - the tool does not know where the front of the model is
DEFAULT_HEROES = (("hero_1_high", (0.62, 0.48, 0.62)), ("hero_2_high_opposite", (-0.62, 0.40, -0.62)),
                  ("hero_3_low", (-0.72, -0.10, 0.68)))
STRAIGHT_TOL = 0.01  # a line counts as straight if it deviates from the chord by at most this much (fraction of the length)
AXIS_COS = 0.9998  # direction counts as axis-parallel (up to a good 1°; 0.995 already called lines 5.7° off parallel)
TINY = 1e-3  # shorter than this (fraction of the scene size, at least 1 mm): tiny line, not in the table
# Workflow bible: cross-project, in the repo; the brief names the path on this machine, the protocol is in the file
BIBLE = paths.bible_path()


def _r(x, nd=3):
    return [round(float(v), nd) for v in np.asarray(x).ravel()]


def _length(pts):
    return float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()) if len(pts) > 1 else 0.0


def _axis_name(v):
    n = float(np.linalg.norm(v))
    if n < 1e-12:
        return None
    v = np.asarray(v) / n
    for name, axis in (("X", (1, 0, 0)), ("Y", (0, 1, 0)), ("Z", (0, 0, 1))):
        if abs(v @ np.array(axis, float)) > AXIS_COS:
            return name
    return None


def _plane_fit(pts):
    """(normal, distance, max. deviation) of a plane through the points."""
    pts = np.asarray(pts, float)
    c = pts.mean(axis=0)
    n = np.linalg.eigh((pts - c).T @ (pts - c))[1][:, 0]  # smallest scatter (3x3 instead of SVD over all points)
    if n @ np.array([0.3, 1.0, 0.2]) < 0:
        n = -n
    return n, float(n @ c), float(np.abs((pts - c) @ n).max())


def _bbox(pts):
    pts = np.asarray(pts, float)
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    return {"min": _r(lo), "max": _r(hi), "size": _r(hi - lo)}


# --- Analysis ------------------------------------------------------------------------------------------

def _visible(scene):
    """What goes into the brief: everything that is not hidden (eye in the outliner, also via a null above;
    individually hidden lines; painting on hidden surfaces/meshes) – read from the core (core/read.py):
    strokes and nulls are core objects, surfaces the surface records of their line object (owner), curves
    (line object, line or paint stroke), meshes the core objects of the kind "mesh" (their triangles: o.geo.netz)."""
    core = scene.core
    gone = lambda o: read.is_hidden(core, o)
    lines = [o for o in core.objects.values() if o.kind == "lines"]
    # flipbook drawings (timing prototype) do not belong in the brief and export yet: otherwise all frames would lie on top of each other
    strokes = [o for o in lines if not gone(o) and o.settings.get("flipbook") is None]
    # (only the surfaces shown ask for their shape: a hidden one is not computed for the brief)
    surfaces = [fl for o in lines if not gone(o) for fl in o.surfaces
                if not fl.settings.get("hidden") and read.has_shape(o, fl)]
    surface_from = {fl.id: (o, fl) for o in lines for fl in o.surfaces}
    owner = {fid: o for fid, (o, _fl) in surface_from.items()}
    # (proxy meshes - USD purpose - are a light stand-in of their render twin beside them, no part of their own: the
    # brief, its pictures and the part ids take the render form, whatever form the viewport shows; what points at a
    # proxy means the part it stands for, read.form_part)
    meshes = [o for o in core.objects.values() if o.kind == "mesh" and not gone(o)
              and o.settings.get("purpose") != "proxy"]
    stand_ins = [o for o in core.objects.values() if o.kind == "mesh" and not gone(o)
                 and o.settings.get("purpose") == "proxy"]
    nulls = [o for o in core.objects.values() if o.kind == "null" and not gone(o)]
    shown = {fl.id for fl in surfaces} | {m.id for m in meshes}

    def on_hidden_host(c):
        """Painting on a surface (with a shape) or mesh that is not shown stays out. On a proxy mesh it lies on the
        part the proxy stands for (read.form_part: render twin, or the null of a proxy-only mesh)."""
        fid = read.form_part(core, read.plane(c))
        if fid is None or fid in shown:
            return False
        if fid in surface_from:
            return read.has_shape(*surface_from[fid])
        host = core.objects.get(fid)
        return host is not None and (host.kind == "mesh" or host.kind == "null" and gone(host))
    curves = [(st, c) for st in strokes for c in read.parts(st)
              if len(read.points(st, c)) > 1 and not read.part_hidden(c)
              and not (read.is_paint(c) and on_hidden_host(c)) and read.image(c) is None]
    by_id = {**{o.id: o for o in strokes + nulls}, **{fl.id: fl for fl in surfaces}, **{m.id: m for m in meshes}}
    return {"strokes": strokes, "surfaces": surfaces, "meshes": meshes, "nulls": nulls, "curves": curves,
            "owner": owner, "by_id": by_id, "core": core, "stand_ins": stand_ins}


def _net(vis, f):
    """Net of a visible surface in the world, in the fixed build quality (read.BUILD_QUALITY, sampled by curvature):
    a build order is reproducible - it does not depend on the quality slider of the display."""
    return read.net_world(vis["owner"][f.id], f, read.BUILD_QUALITY, read.BUILD_FINE)


def _parent(vis, x):
    """Group above a part of the brief: stroke object, null (core), surface (that of its line object), mesh."""
    return vis["owner"][x.id].parent if isinstance(x, model.Surface) else x.parent


def _ancestors(vis, x):
    """Nulls above a part of the brief (core), the nearest first."""
    return read.ancestors(vis["core"], vis["owner"][x.id].id if isinstance(x, model.Surface) else x.id)


def _own_binding(x):
    """Bindingness set on the part itself in the outliner (null, surface, mesh) or None."""
    return x.settings.get("binding" if isinstance(x, model.Surface) else "binding")


def _binding(vis, x):
    """Bindingness of a part: its own or that of the nearest null above (None: none – the assignment applies)."""
    return next((b for b in [_own_binding(x)] + [n.settings.get("binding") for n in _ancestors(vis, x)] if b), None)


def _notes(scene):
    """The notes whose boards go into the brief: the notes in space, then the project note."""
    return read.notes(scene) + [read.project_note(scene)]


def _mesh_corners(m):
    lo, hi = read.mesh_frame(m)
    return np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])


def index(scene):
    """Only visible things and the identifiers (L#, S#, F#, M#, H#, N#) - fast; analyse and the USD export (usd_export)
    assign them the same way. -> (vis, maps)"""
    vis = _visible(scene)
    maps = {"lid": {c.id: f"L{k + 1}" for k, (_, c) in enumerate(vis["curves"])},
            "sid": {st.id: f"S{k + 1}" for k, st in enumerate(vis["strokes"])},
            "fid": {f.id: f"F{k + 1}" for k, f in enumerate(vis["surfaces"])},
            "mid": {m.id: f"M{k + 1}" for k, m in enumerate(vis["meshes"])},
            "hid": {n.id: f"H{k + 1}" for k, n in enumerate(vis["nulls"])},
            "nid": {n.id: f"N{k + 1}" for k, n in enumerate(read.notes(scene))}}
    return vis, maps


def analyse(scene, locate=True, focus=None):
    """Scene -> dict with all information of the brief (identifiers L#, S#, F#, N#, M#, H#) - only visible things. locate: assign fixed
    note anchors to the objects they hit; focus: ids of the objects at stake (selection on export; a
    null with everything below it) - the rest is context."""
    vis, maps = index(scene)
    core = vis["core"]
    curves = vis["curves"]
    lid, sid, fid, mid, hid = (maps[k] for k in ("lid", "sid", "fid", "mid", "hid"))
    # overall dimensions: everything visible, also imported meshes (helper surfaces are only drawing aids)
    # (with the copies of symmetry and arrays: the frame of an object includes them, read.with_copies)
    allpts = [read.with_copies(core, st.id, read.points(st, c)) for st, c in curves] +         [read.with_copies(core, f.id, m) for f in vis["surfaces"] if not model.helper_surface(f)
         for m in [_surface_points(vis, f)] if m is not None]
    allpts += [read.with_copies(core, m.id, _mesh_corners(m)) for m in vis["meshes"] if not read.mesh_missing(m)]
    data = {"format": FORMAT, "version": VERSION, "created": datetime.datetime.now().isoformat(timespec="seconds"),
            "units": "1 unit = 1 m", "up_axis": "Y",
            "ids": "L# lines, S# stroke objects, F# surfaces, N# notes, M# meshes, H# nulls/generators"}
    data["bounds"] = _bbox(np.vstack(allpts)) if allpts else None
    size = float(np.linalg.norm(np.ptp(np.vstack(allpts), axis=0))) if allpts else 1.0
    tol = max(1e-4 * size, 1e-6)
    names = {**{st.id: st.name for st in vis["strokes"]}, **{f.id: f.name for f in vis["surfaces"]},
             **{m.id: m.name for m in vis["meshes"]}, **{n.id: n.name for n in vis["nulls"]}}
    ids = {**sid, **fid, **mid, **hid}

    def path(obj):
        """Position in the hierarchy, from the top: "H5 Glider > H13 W2_L_section_002" (empty: top level)."""
        return " › ".join(f"{ids[n.id]} {n.name}" for n in reversed(_ancestors(vis, obj)) if n.id in ids)

    # lines
    lines = []
    by_pid = {}  # point (object, row) -> lines through that point (connections only go via shared points)
    for st, c in curves:
        for row in read.node_rows(c).values():
            by_pid.setdefault((st.id, row), set()).add(lid[c.id])
    tiny = max(TINY * size, 1e-3)
    for st, c in curves:
        pts = read.points(st, c)
        chord = pts[-1] - pts[0]
        length = _length(pts)
        closed = float(np.linalg.norm(chord)) < tol and len(pts) > 3
        dev = 0.0
        if not closed and np.linalg.norm(chord) > 1e-12:
            u = chord / np.linalg.norm(chord)
            rel = pts - pts[0]
            dev = float(np.linalg.norm(rel - np.outer(rel @ u, u), axis=1).max())
        straight = not closed and dev <= STRAIGHT_TOL * max(length, 1e-9)
        paint = read.is_paint(c)
        # corners: the inner knots of a line; a paint stroke has none in the core – detected on its points
        corners = sum(1 for k in components.detect_corners(pts) if 0 < k < len(pts) - 1) if paint else len(read.corners(c))
        entry = {"id": lid[c.id], "object": sid[st.id], "start": _r(pts[0]), "end": _r(pts[-1]),
                 "length": round(length, 3), "shape": "closed" if closed else "straight" if straight else "curved",
                 "points": len(pts), "corners": corners}
        color = read.color(c)
        if read.style(c) == "brush" and color is not None:  # brush stroke: color
            entry["style"] = "brush"
            entry["color"] = "#" + "".join(f"{int(round(x * 255)):02x}" for x in color)
        if paint:  # paint stroke: color on the surface, no construction line (order: higher lies on top)
            entry["paint"] = True
            entry["paint_order"] = read.order(c)
            on = read.form_part(core, read.plane(c))  # (on a proxy: the part it stands for)
            if on in fid or on in mid or on in hid:  # painted on a surface or an imported mesh (or its group)
                entry["on"] = ids[on]
        axis = _axis_name(chord) if straight else None
        if axis:
            entry["axis"] = axis
        if not straight and len(pts) > 2:
            n, off, err = _plane_fit(pts)
            if err <= 0.01 * max(length, 1e-9):
                entry["plane_normal"] = _r(n, 2)
        joins = {x for row in read.node_rows(c).values() for x in by_pid.get((st.id, row), ())} - {lid[c.id]}
        if joins:
            entry["joins"] = sorted(joins, key=lambda x: int(x[1:]))
        if length < tiny:
            entry["tiny"] = True  # jitter/remainder, hardly meant
        lines.append(entry)
    data["lines"] = lines

    # connected groups (via shared line ends and ends on other lines)
    data["groups"] = _groups([(c.id, read.points(st, c)) for st, c in curves], lid, tol)

    # stroke objects
    data["objects"] = [{"id": sid[st.id], "name": st.name, "lines": [lid[c.id] for c in read.parts(st) if c.id in lid],
                        "bounds": _bbox(read.with_copies(core, st.id, np.vstack([read.points(st, c) for c in read.parts(st)])))
                        if read.parts(st) else None}
                       for st in vis["strokes"]]

    # surfaces
    surfs = []
    for f in vis["surfaces"]:
        pts = _surface_points(vis, f)
        d = f.data
        entry = {"id": fid[f.id], "name": f.name}
        if f.kind == kf.KIND:  # curve surface: from border curves, possibly with net lines in it
            entry["kind"] = "curve_surface"
            # (a border line split into a chain of pieces is not named – as before)
            entry["boundary_lines"] = [lid[g[0]] for e in f.border for g in [kf.members(e)] if len(g) == 1 and g[0] in lid]
            net = d.get("net") or {}
            entry["net_lines"] = [lid[i] for key in ("u", "v") for chain, _ in net.get(key, ()) for i in chain
                                  if i in lid]
        elif f.kind == lf.KIND:
            entry["kind"] = "loft"
            entry["sections"] = len(d["sources"])
            entry["ring"] = bool(d["wrap"]) and len(d["sources"]) >= 3
            entry["closed_sections"] = bool(d["closed"])
            entry["section_sources"] = [None if q is None else [lid.get(i) for i in kf.members(f.border[q])]
                                        for q in d["sources"]]
        else:
            entry["kind"] = "fill"
            entry["outline_lines"] = [None if i is None else _one([lid.get(x) for x in kf.members(f.border[i])])
                                      for i, _flip in d["members"]]
        if pts is not None and len(pts) > 2:
            entry["bounds"] = _bbox(pts)
            n, off, err = _plane_fit(pts)
            if err <= 0.005 * max(float(np.linalg.norm(np.ptp(pts, axis=0))), 1e-9):
                entry["planar"] = True
                entry["plane_normal"] = _r(n, 3)
                entry["plane_offset"] = round(off, 3)
                axis = _axis_name(n)
                if axis:
                    entry["plane"] = {"X": "YZ", "Y": "XZ", "Z": "XY"}[axis] + f" at {axis.lower()}={off * (1 if n @ np.eye(3)['XYZ'.index(axis)] > 0 else -1):.3f}"
            else:
                entry["planar"] = False
            mesh = _net(vis, f)
            if mesh is not None:
                v, t = mesh[0], mesh[1]
                tri = v[t]
                entry["area"] = round(float(np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1).sum() / 2), 3)
        entry["material"] = f.settings.get("material", "paper")
        if model.helper_surface(f):
            entry["helper"] = True  # helper surface: only for drawing on, not part of the result
        if f.settings.get("tint") is not None:
            entry["color"] = [round(float(x), 3) for x in f.settings["tint"]]
        surfs.append(entry)
    data["surfaces"] = surfs

    # meshes
    data["meshes"] = [{"id": mid[m.id], "name": m.name, "file": read.mesh_path(scene, m),
                       "missing": read.mesh_missing(m), "triangles": int(read.mesh_net(m).triangle_count),
                       **_scatter_entry(read.mesh_net(m).scatter),
                       **({"prim": m.settings["prim"]} if m.settings.get("prim") else {}),
                       "bounds": _bbox(read.mesh_frame(m)) if not read.mesh_missing(m) else None} for m in vis["meshes"]]

    # hierarchy: nulls and generators (symmetry, array) - their instances are not in lines/surfaces
    for entry, obj in [(e, o) for e, o in zip(data["objects"], vis["strokes"])] + \
            [(e, o) for e, o in zip(surfs, vis["surfaces"])] + [(e, o) for e, o in zip(data["meshes"], vis["meshes"])]:
        if _parent(vis, obj) in hid:
            entry["parent"] = hid[_parent(vis, obj)]
    for entry, obj in [(e, o) for e, o in zip(surfs, vis["surfaces"])] + \
            [(e, o) for e, o in zip(data["meshes"], vis["meshes"])]:
        level = _binding(vis, obj)
        if level in TASK_LEVELS:
            entry["binding"] = level  # bindingness from the outliner (own or from the null above)
    data["hierarchy"] = [_null_entry(scene, n, ids, lid) for n in vis["nulls"]]
    # where the bindingness is set in the outliner - exceptions to the task (nulls: everything below)
    data["bindings"] = [{"id": ids[o.id], "name": o.name, "level": _own_binding(o), "group": o.id in hid}
                        for o in vis["nulls"] + vis["meshes"] + vis["surfaces"]
                        if _own_binding(o) in TASK_LEVELS and o.id in ids]

    # own helper planes (the three fixed ones are not named)
    data["planes"] = [_plane_entry(o) for o in core.objects.values() if o.kind == "plane" and not o.settings.get("preset")]

    # notes
    from . import generators
    nid = maps["nid"]
    reach = max(0.005 * size, 1e-3)  # a fixed anchor must lie this close to an object to hit it
    kinds = {**{i: "stroke object" for i in sid}, **{i: "surface" for i in fid}, **{i: "mesh" for i in mid}}
    copied = {oid for oid, seqs in read.copies(scene.core).items()
              if any(not generators.is_original(ops) for _, ops in seqs)}
    # what a note can point at: objects of the scene (not notes, settings) and surfaces; every line and paint stroke
    objects = {**{o.id: o for o in core.objects.values() if o.kind not in ("note", "scene", "brief")},
               **{fl.id: fl for o in core.objects.values() for fl in o.surfaces}}
    all_parts = {c.id for o in core.objects.values() if o.kind == "lines" for c in read.parts(o)}

    def member(m):
        """Arm of the note octopus -> entry; "missing": the part is deleted; None: hidden (never in the brief)."""
        obj = objects.get(read.form_part(core, m.obj_id))  # (an arm on a proxy: the part it stands for)
        if obj is None or (m.curve_id is not None and m.curve_id not in all_parts):
            return {"missing": True}
        if isinstance(obj, model.Object) and obj.kind == "null":  # group: everything visible in it is meant too
            below = read.descendants(core, obj.id)
            parts = [ids[i] for i in below if i in kinds]
            if obj.id not in ids or not parts:
                return None
            e = {"id": ids[obj.id], "name": names[obj.id], "kind": "group", "path": path(obj), "parts": parts}
            if any(i in copied for i in below):
                e["with_copies"] = True
            return e
        if obj.id not in kinds or (m.curve_id is not None and m.curve_id not in lid):
            return None
        e = {"id": ids[obj.id], "name": names[obj.id], "kind": kinds[obj.id], "path": path(obj)}
        if m.curve_id is not None:
            e["line"] = lid[m.curve_id]
        if obj.id in copied:
            e["with_copies"] = True  # symmetry/array: the copies are meant too
        return e

    out = []
    for n in read.notes(scene):
        anchors = []
        for a in n.anchors:
            entry = {"point": _r(a.point)}
            if a.curve_id is not None and a.curve_id in lid:
                entry["line"] = lid[a.curve_id]
                owner = next((st for st, c in curves if c.id == a.curve_id), None)
                if owner is not None:
                    entry["target"] = {"id": sid[owner.id], "name": owner.name, "kind": "stroke object",
                                       "path": path(owner)}
                entry["at"] = round(float(a.t), 3)
                entry["lost"] = bool(a.lost)
            else:
                hit = _locate(vis, a.point, reach) if locate else None
                if hit is not None:
                    kind, obj = hit
                    entry["target"] = {"id": ids[obj.id], "name": names[obj.id], "kind": kind, "path": path(obj)}
            found = [e for e in (member(m) for m in a.members) if e is not None]
            if any(e.get("missing") for e in found):
                entry["members_missing"] = sum(1 for e in found if e.get("missing"))
            found = [e for e in found if not e.get("missing")]
            if found:
                entry["members"] = found  # note octopus: further parts the anchor also means (by hand, possibly incomplete)
            anchors.append(entry)
        out.append({"id": nid[n.id], "uid": n.uid, "title": n.title or "(untitled)", "position": _r(n.pos),
                    "size": n.size,
                    "anchors": anchors, **_board_info(n.board, f"notes/board_{nid[n.id]}.png", scene),
                    **({"review_draft": True} if n.review else {})})
    data["notes"] = out
    g = read.project_note(scene)
    data["project_note"] = {"title": g.title, **_board_info(g.board, "notes/board_project.png", scene)}
    for n in out + [data["project_note"]]:  # parts of the captions: object ids -> identifiers, visible only
        cp = {f: [ids[o] for o in objs if o in ids] for f, objs in n.pop("caption_parts", {}).items()}
        if any(cp.values()):
            n["caption_parts"] = {f: v for f, v in cp.items() if v}
    # the other way round: part -> notes pointing at it (anchor or arm of the octopus) - only reliable with the octopus
    part_notes = {}
    named = {ids[k]: names[k] for k in ids if k in names}
    for n in out:
        for k, a in enumerate(n["anchors"], 1):
            for via, t in ([("anchor", a["target"])] if a.get("target") else []) + \
                    [("also meant", e) for m in a.get("members", [])  # group: also every part in it
                     for e in [m] + [{"id": i, "name": named.get(i, i)} for i in m.get("parts", [])]]:
                e = part_notes.setdefault(t["id"], {"part": t["id"], "name": t["name"], "notes": []})
                ref = {"note": n["id"], "anchor": k, "via": via}
                if ref not in e["notes"]:
                    e["notes"].append(ref)
    for n in out + [data["project_note"]]:  # images whose caption names the part
        for f, ps in n.get("caption_parts", {}).items():
            for i in ps:
                e = part_notes.setdefault(i, {"part": i, "name": named.get(i, i), "notes": []})
                if f not in e.setdefault("pictures", []):
                    e["pictures"].append(f)
    data["part_notes"] = sorted(part_notes.values(), key=lambda e: (e["part"][0], int(e["part"][1:])))
    data["_maps"] = {"lid": lid, "sid": sid, "fid": fid, "nid": nid, "mid": mid, "hid": hid}
    data["_vis"] = vis
    data["_size"] = size
    task = task_clean(read.brief(core)[0])
    if task:
        data["task"] = task
    data["_focus"] = set()
    if focus:
        # (a selected proxy: the part it stands for, once)
        picked = list({o.id: o for o in (objects.get(read.form_part(core, i)) for i in focus)
                       if o is not None and o.id in ids}.values())
        want = {o.id for o in picked}
        for o in picked:
            if o.id in hid:
                want |= {i for i in read.descendants(core, o.id) if i in ids}
        objs = [o for o in vis["strokes"] + vis["surfaces"] + vis["meshes"] if o.id in want]
        pts = _frame_points(vis, objs)
        if objs and pts:
            data["_focus"] = want
            data["focus"] = {"selected": [{"id": ids[o.id], "name": o.name} for o in picked],
                             "ids": sorted((ids[i] for i in want), key=lambda x: (x[0], int(x[1:]))),
                             "bounds": _bbox(np.vstack(pts))}
    return data


def image_captions(scene):
    """Image captions of the scene {file: text} - apply per image file, even if the image
    is on several boards (the first one found)."""
    out = {}
    for note in _notes(scene):
        for it in note.board.get("items", []):
            if it.get("kind") == "image" and it.get("caption"):
                out.setdefault(it["file"], it["caption"])
    return out


def image_caption_parts(scene):
    """Parts for the image captions {file: [object ids]} - from the same image entry as image_captions."""
    out = {}
    for note in _notes(scene):
        for it in note.board.get("items", []):
            if it.get("kind") == "image" and it.get("caption"):
                out.setdefault(it["file"], list(it.get("caption_parts", [])))
    return out


def video_names(scene):
    """{video file: name in the brief folder videos/} - identical file names from different folders get a number."""
    out = {}
    for it in read.videos(scene):
        path = it["video"]["path"]
        if path not in out:
            stem, ext = os.path.splitext(os.path.basename(path))
            name, k = stem + ext, 2
            while name in out.values():
                name, k = f"{stem}_{k}{ext}", k + 1
            out[path] = name
    return out


def _board_videos(items, scene, caps):
    """Videos of a board: file in the brief, preview (the image on the board), overview image, duration, caption."""
    if scene is None:
        return []
    names, out = video_names(scene), []
    for it in items:
        if it.get("video"):
            name = names[it["video"]["path"]]
            entry = {"file": f"videos/{name}", "poster": f"notes/{it['file']}",
                     "overview": f"videos/{os.path.splitext(name)[0]}_overview.jpg",
                     "seconds": round(it["video"].get("duration", 0) / 1000, 1)}
            if it["file"] in caps:
                entry["caption"] = caps[it["file"]]
            if not os.path.isfile(it["video"]["path"]):
                entry["missing"] = True
            out.append(entry)
    return out


def _board_info(board, board_png, scene=None):
    """Content of a note board: texts, images, screenshots from the viewport (with camera), number of painted strokes,
    images missing from the scene file, image captions, reference images without a caption (screenshots do
    not count - they show the sketch itself) and the image of the whole board (export writes it if the board has
    content)."""
    items = board.get("items", [])
    caps = image_captions(scene) if scene is not None else {}
    cparts = image_caption_parts(scene) if scene is not None else {}
    pics = [it for it in items if it.get("kind") == "image"]
    missing = [it["file"] for it in pics if scene is not None and read.board_image(scene, it["file"]) is None]
    shots = []
    for it in items:
        view = it.get("view") if it.get("kind") == "image" else None
        if view:
            rot = np.array(view["rot"], float)
            target = np.array(view["target"], float)
            shots.append({"image": f"notes/{it['file']}", "camera": {
                "eye": _r(target + float(view["dist"]) * rot[:, 2]), "target": _r(target), "look_dir": _r(-rot[:, 2]),
                "projection": "orthographic" if view.get("ortho") else "perspective"}})
    return {"text": [it["text"] for it in items if it.get("kind") == "text"],
            "images": [f"notes/{it['file']}" for it in items if it.get("kind") == "image"],
            "screenshots": shots, "drawings": sum(1 for it in items if it.get("kind") == "stroke"),
            "missing": [f"notes/{f}" for f in missing],
            "captions": {f"notes/{it['file']}": caps[it["file"]] for it in pics if it["file"] in caps},
            "caption_parts": {f"notes/{it['file']}": cparts[it["file"]] for it in pics if cparts.get(it["file"])},
            "uncaptioned": list(dict.fromkeys(f"notes/{it['file']}" for it in pics if not it.get("view")
                                              and it["file"] not in caps and it["file"] not in missing)),
            "videos": _board_videos(items, scene, caps),
            "board": board_png if items else None}


def _plane_entry(o):
    """Own drawing plane (core): centre and normal from its transform (columns: direction u, direction v), size = its own
    (size_u, size_v) times the length of the column – shown as a rectangle, v at right angles to u."""
    a, q, e = o.transform.a, o.transform.axes, o.settings
    n = np.cross(q[:, 0], q[:, 1])
    return {"name": o.name, "origin": _r(o.transform.t), "normal": _r(n / np.linalg.norm(n), 3),
            "size": [float(e.get("size_u", 10.0)) * float(np.linalg.norm(a[:, 0])),
                     float(e.get("size_v", 10.0)) * abs(float(a[:, 1] @ q[:, 1]))]}


def _null_entry(scene, n, ids, lid):
    """Null or generator for the brief: position, children and - for generators - what they produce, in Houdini terms.
    Array: additionally the finished matrices per copy (4x4, column vectors, rows here), exact even with randomness.
    n: the null in the core (position = its transform; kind and settings: read.null_kind / null_parameter). What a
    generator produces is computed on the core too (generators.py, arrays.py, instances.py)."""
    from . import arrays, generators
    core, kind = scene.core, read.null_kind(n)
    p = read.null_parameter(n)
    e = {"id": ids[n.id], "name": n.name, "kind": kind, "origin": _r(n.transform.t),
         "axes": {"x": _r(n.transform.axes[:, 0]), "y": _r(n.transform.axes[:, 1]), "z": _r(n.transform.axes[:, 2])},
         "parent": ids.get(n.parent), "children": [ids[i] for i in read.children(scene.core, n.id) if i in ids]}
    if kind == "instance":
        from . import instances
        src = instances.source_of(core, n)
        m = instances.matrix(core, n)
        e["instance"] = {"of": ids.get(src.id) if src is not None else None,
                         "matrix": [_r(row) for row in m] if m is not None else None,
                         "meaning": "shows the source (object or group with everything below it) once more: the same "
                                    "lines, surfaces and paint, placed by this 4x4 matrix (column vectors, rows here) "
                                    "applied to the source's world geometry. Editing the source changes every instance."}
    elif kind != "null":
        e["enabled"] = generators.is_on(n)
    if kind == "instance":
        pass
    elif kind != "null" and not generators.is_on(n):
        e["note"] = "generator switched off: produces nothing, its children are used as they are"
    elif kind == "symmetry":
        nrm, o = generators.mirror_plane(n)
        e["mirror"] = {"plane": p.get("plane", "zy").upper(), "origin": _r(o), "normal_kept_side": _r(nrm),
                       "clip": "everything under it is cut at the plane; only the side the normal points to is kept",
                       "houdini": "Clip SOP (keep the normal side) -> Mirror SOP (origin, direction = normal) -> "
                                  "Fuse the points on the plane"}
    elif kind == "array":
        mats = arrays.matrices(core, n)[1:]
        arr = {"mode": p.get("mode", "radial"), "count": int(p.get("count", 1)), "copies_shown": len(mats),
               "original": "stays where it is (the copies are added)"}
        if arr["mode"] == "radial":
            arr.update(angle_deg=float(p.get("angle", 360.0)), axis=_r(n.transform.axes[:, 1]), pivot=_r(n.transform.t),
                       houdini="Copy and Transform (rotate about the axis through the pivot) or Copy to Points on a circle")
        elif arr["mode"] == "linear":
            arr.update(step=_r(n.transform.axes @ np.asarray(p.get("offset", [1, 0, 0]), float)),
                       houdini="Copy and Transform (translate by step per copy)")
        else:
            arr.update(path=lid.get(p.get("path")), up_line=lid.get(p.get("up")),
                       houdini="Resample the path line (count points, by arc length), orient: x = tangent, y = up "
                               "(towards the up line, else carried along), then Copy to Points")
        if p.get("spin"):
            arr["spin_deg_per_copy"] = float(p["spin"])
        if p.get("rand_rot") or p.get("rand_off"):
            arr["random"] = {"rotate": float(p.get("rand_rot", 0.0)), "rotate_axes": list(p.get("rot_axes", [])),
                             "offset": float(p.get("rand_off", 0.0)), "offset_axes": list(p.get("off_axes", [])),
                             "seed": int(p.get("seed", 1))}
        arr["copy_matrices"] = [[_r(row, 5) for row in m] for m in mats]
        e["array"] = arr
    return e


def _one(ids):
    return ids[0] if len(ids) == 1 else ids


def _surface_points(vis, f):
    """Points of a visible surface in the world: its net as shown (read.net) – a grid surface with fewer than two
    rows has none, then its rows."""
    mesh = _net(vis, f)
    if mesh is not None and len(mesh[0]):
        return mesh[0]
    g = read.grid_world(vis["owner"][f.id], f)
    if g is None or not len(g):
        return None
    rows = g[:read.rows(f, g)]
    return np.vstack([rows[0]] + [r[1:] for r in rows[1:]])


def _seg_dist(p, a, b):
    """Distances from p to the segments a[i]-b[i]."""
    ab = b - a
    t = np.clip(np.einsum("ij,ij->i", p - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-30), 0, 1)
    return np.linalg.norm(a + ab * t[:, None] - p, axis=1)


def _tri_dist(p, v, tris):
    """Smallest distance from p to the triangles (points v, indices tris)."""
    a, b, c = v[tris[:, 0]], v[tris[:, 1]], v[tris[:, 2]]
    n = np.cross(b - a, c - a)
    nn = np.maximum(np.linalg.norm(n, axis=1), 1e-30)
    h = np.einsum("ij,ij->i", p - a, n) / nn
    q = p - (h / nn)[:, None] * n  # foot point in the plane of the triangle
    # a degenerate triangle (no area, n = 0) has no plane: only its edges count – otherwise every "inside" test
    # passes with 0 and it would lie at distance 0 from any point (a mesh with such triangles won every anchor)
    flat = np.linalg.norm(n, axis=1) <= 1e-12 * np.maximum(np.einsum("ij,ij->i", b - a, b - a)
                                                           + np.einsum("ij,ij->i", c - a, c - a), 1e-30)
    inside = ~flat & ((np.einsum("ij,ij->i", np.cross(b - a, q - a), n) >= 0) &
              (np.einsum("ij,ij->i", np.cross(c - b, q - b), n) >= 0) &
              (np.einsum("ij,ij->i", np.cross(a - c, q - c), n) >= 0))
    edge = np.minimum(np.minimum(_seg_dist(p, a, b), _seg_dist(p, b, c)), _seg_dist(p, c, a))
    return float(np.where(inside, np.abs(h), edge).min()) if len(tris) else math.inf


def _scatter_entry(sc):
    """What the brief says of a mesh's scatter (copies that are only shown): how many of how many kinds."""
    if sc is None:
        return {}
    return {"instances": int(sc.instance_count), "instance_kinds": int(sc.kinds),
            "instance_triangles": int(sc.triangle_count)}


def _scatter_dist(m, p):
    """World distance (approximately: to the boxes of its instances) from p to the scatter of mesh m - inf without."""
    sc = m.geo.net.scatter
    if sc is None or not sc.instance_count:
        return math.inf
    xform = read.mesh_matrix(m)
    a = xform[:3, :3]
    try:
        local = np.linalg.solve(a, p - xform[:3, 3])
    except np.linalg.LinAlgError:
        return math.inf
    gap = np.maximum(np.maximum(sc.lo - local, local - sc.hi), 0.0)
    return float(np.sqrt((gap * gap).sum(axis=1)).min()) * float(np.linalg.svd(a, compute_uv=False).min())


def _near_tris(m, p, reach):
    """Triangles of mesh m whose bounding box (in mesh space) comes closer than reach to p - only they can
    undercut the distance (large meshes: otherwise millions of triangles fully computed per anchor)."""
    geo, xform = m.geo.net, read.mesh_matrix(m)
    a = xform[:3, :3]
    try:
        local = np.linalg.solve(a, p - xform[:3, 3])
        r = reach / max(float(np.linalg.svd(a, compute_uv=False).min()), 1e-12)  # world distance -> mesh space, safe
    except np.linalg.LinAlgError:
        return np.asarray(geo.faces)
    if not np.isfinite(r):
        return np.asarray(geo.faces)
    faces = np.asarray(geo.faces)
    box = _TRI_BOXES.get(geo)
    if box is None or box[0] is not faces:  # once per geometry (first note on it): bounding box of all triangles
        tv = geo.vertices[faces]  # (n, 3, 3)
        box = (faces, tv.min(axis=1).astype(np.float32), tv.max(axis=1).astype(np.float32))
        _TRI_BOXES[geo] = box
    keep = np.all((box[1] <= local + r) & (box[2] >= local - r), axis=1)
    return faces[keep]


_TRI_BOXES = weakref.WeakKeyDictionary()  # geometry -> (faces, min, max) of its triangles (anchor search, _near_tris)


def _locate(vis, point, reach):
    """What lies at the fixed anchor point of a note: (kind, object) of the nearest visible surface, the nearest
    mesh or stroke object (closer than reach), otherwise None. A point on a proxy mesh means the part it stands for
    (read.form_part: its render twin, or its null as a group)."""
    p = np.asarray(point, float)
    best = (reach, None)
    stands_for = {}
    for m in vis.get("stand_ins", ()):  # (the viewport asks with what it shows - proxies included - and no stand-ins)
        meant = vis["by_id"].get(read.form_part(vis["core"], m.id))
        if meant is not None:
            stands_for[m.id] = ("mesh" if meant.kind == "mesh" else "group", meant)
    for f in vis["surfaces"]:
        mesh = _net(vis, f)
        if mesh is not None and len(mesh[1]) and not model.helper_surface(f):
            d = _tri_dist(p, np.asarray(mesh[0], float), np.asarray(mesh[1]))
            if d < best[0]:
                best = (d, ("surface", f))
    for m in list(vis["meshes"]) + [m for m in vis.get("stand_ins", ()) if m.id in stands_for]:
        if read.mesh_missing(m):
            continue
        lo, hi = read.mesh_frame(m)
        if np.any(p < lo - best[0]) or np.any(p > hi + best[0]):
            continue
        hit = stands_for.get(m.id, ("mesh", m))
        d = _scatter_dist(m, p)  # (a spot on grass or a tree: on its copies)
        if d < best[0]:
            best = (d, hit)
        if not len(m.geo.net.faces):
            continue
        tris = _near_tris(m, p, best[0])
        if not len(tris):
            continue
        used, inv = np.unique(tris, return_inverse=True)  # only the points of these triangles in world coordinates
        xform = read.mesh_matrix(m)
        v = m.geo.net.vertices[used].astype(float) @ xform[:3, :3].T + xform[:3, 3]
        d = _tri_dist(p, v, inv.reshape(tris.shape))
        if d < best[0]:
            best = (d, hit)
    for st, c in vis["curves"]:
        if not read.is_paint(c):
            pts = read.points(st, c)
            d = float(_seg_dist(p, pts[:-1], pts[1:]).min())
            if d < best[0]:
                best = (d, ("stroke object", st))
    return best[1]


def _groups(curves, lid, tol):
    """Lines connected via ends (also ends on another line) -> groups. curves: [(line id, world points)]."""
    n = len(curves)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    ends = [(k, p[e]) for k, (_, p) in enumerate(curves) for e in (0, -1)]
    if not ends:
        return []
    pts = np.array([p for _, p in ends])
    owner = np.array([k for k, _ in ends])
    for i in range(len(ends)):
        d = np.linalg.norm(pts - pts[i], axis=1)
        for j in np.flatnonzero(d < tol):
            a, b = find(owner[i]), find(owner[j])
            if a != b:
                parent[a] = b
    for k, (_, cp) in enumerate(curves):  # T-junctions: an end lies on another line
        lo, hi = cp.min(axis=0) - tol, cp.max(axis=0) + tol
        near = np.flatnonzero(np.all((pts >= lo) & (pts <= hi), axis=1) & (owner != k))  # only ends in their box
        if not len(near):
            continue
        a, ab = cp[:-1], np.diff(cp, axis=0)
        ll = np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-18)
        rel = pts[near][:, None, :] - a[None]  # (ends, pieces, 3) - all at once
        t = np.clip(np.einsum("esd,sd->es", rel, ab) / ll, 0, 1)
        dist = np.linalg.norm(rel - ab[None] * t[..., None], axis=2).min(axis=1)
        for j in owner[near][dist < tol]:
            x, y = find(j), find(k)
            if x != y:
                parent[x] = y
    groups = {}
    for k in range(n):
        groups.setdefault(find(k), []).append(k)
    out = []
    for g, members in enumerate(sorted(groups.values(), key=len, reverse=True)):
        pts_g = np.vstack([curves[k][1] for k in members])
        out.append({"id": f"G{g + 1}", "lines": [lid[curves[k][0]] for k in members], "bounds": _bbox(pts_g)})
    return out


# --- Views ------------------------------------------------------------------------------------------

@contextlib.contextmanager
def _keep_camera(vp):
    """Restore camera and view after rendering the brief images."""
    cam = vp.cam
    saved = (cam.state(), cam.ortho)
    try:
        yield cam
    finally:
        state, cam.ortho = saved
        cam.set_state(*state)
        vp.update()


def _clean_shot(vp, select=(), lines=(), aspect=None, faint=(), faint_lines=(), ids=False):
    """Image without controls, notes and drawing aids (planes, helper surfaces, axis crosses of nulls); select:
    objects highlighted as selected, lines: lines colored like selected edges; faint/faint_lines: likewise, only
    weaker (arms of the note octopus). ids: (image, color ID per pixel) as clean_image."""
    saved = vp.planes_visible
    vp.planes_visible = False
    try:
        return vp.clean_image(select, lines, aspect=aspect, faint=faint, faint_lines=faint_lines, ids=ids)
    finally:
        vp.planes_visible = saved
        vp.update()


def _object_points(vis, obj, vis_ids):
    """Points of a visible object (with its copies of symmetry and arrays, read.with_copies) - for a null those of its
    whole visible content."""
    core = vis["core"]
    if isinstance(obj, model.Surface):
        q = None if model.helper_surface(obj) else _surface_points(vis, obj)
        return None if q is None else read.with_copies(core, obj.id, q)
    if obj.kind == "mesh":  # imported mesh
        return None if read.mesh_missing(obj) else read.with_copies(core, obj.id, _mesh_corners(obj))
    if obj.kind == "lines":  # stroke object
        pts = [read.points(obj, c) for c in read.parts(obj) if not read.part_hidden(c)]
        return read.with_copies(core, obj.id, np.vstack(pts)) if pts else None
    parts = [_object_points(vis, vis["by_id"][i], vis_ids) for i in read.children(vis["core"], obj.id) if i in vis_ids]
    parts = [q for q in parts if q is not None and len(q)]
    return np.vstack(parts) if parts else None


def _top_labels(scene, data):
    """[(text, point)] for the top-level objects of the hierarchy (groups with content), top center of the object -
    deeper parts are named by the brief at their group."""
    maps, vis = data["_maps"], data["_vis"]
    ids = {**maps["sid"], **maps["fid"], **maps["mid"], **maps["hid"]}
    out = []
    for obj in vis["nulls"] + vis["strokes"] + vis["surfaces"] + vis["meshes"]:
        if _parent(vis, obj) in ids:
            continue
        pts = _object_points(vis, obj, ids)
        if pts is None or not len(pts):
            continue
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        name = obj.name if len(obj.name) <= 30 else obj.name[:28] + "…"
        out.append((f"{ids[obj.id]} {name}", np.array([(lo[0] + hi[0]) / 2, hi[1], (lo[2] + hi[2]) / 2])))
    return out


def _free(bg, r, ref, tol=22):
    """Does the rectangle in image bg lie on free background (brightness like ref, samples 6x3)?"""
    if r.left() < 0 or r.top() < 0 or r.right() >= bg.width() or r.bottom() >= bg.height():
        return False
    for i in range(6):
        for j in range(3):
            c = bg.pixelColor(int(r.left() + r.width() * (i + 0.5) / 6), int(r.top() + r.height() * (j + 0.5) / 3))
            if abs(c.lightness() - ref) > tol:
                return False
    return True


def _draw_label(p, c, text, color, dpr, left=False, taken=None, bg=None):
    """Label with leader line; taken: rectangles already occupied - the new one moves on instead of covering them
    (even the AI cannot read overlapping labels); bg: clean image - the label moves up into free
    background instead of covering geometry."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPen
    w_ = (12 + 7.6 * len(text)) * dpr
    r = (QRectF(c.x() - 8 * dpr - w_, c.y() - 4 * dpr, w_, 17 * dpr) if left
         else QRectF(c.x() + 6 * dpr, c.y() - 20 * dpr, w_, 17 * dpr))
    if bg is not None:
        ref = bg.pixelColor(4, 4).lightness()  # background (paper)
        for step in range(40):  # upward until there is room (otherwise it stays at the object)
            cand = r.translated(0, -14 * dpr * step)
            if _free(bg, cand, ref) and not any(cand.intersects(t) for t in taken or ()):
                r = cand
                break
    if taken is not None:
        for _ in range(12):
            if not any(r.intersects(t) for t in taken):
                break
            r.translate(0, 20 * dpr)
        taken.append(QRectF(r))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 215))
    p.drawRoundedRect(r, 3 * dpr, 3 * dpr)
    p.setPen(QPen(color, 1.2 * dpr))
    p.drawLine(c, QPointF(r.right(), r.top()) if left else QPointF(r.left(), r.bottom()))
    p.setBrush(QColor(255, 255, 255))
    p.drawEllipse(c, 2.5 * dpr, 2.5 * dpr)
    p.drawText(r, Qt.AlignCenter, text)


def _scale_bar(p, img, dpr, px_per_m):
    """Scale bottom right: bar with a round length (about an eighth of the image width) and a figure of 1.8 m."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPen
    want = img.width() / 8 / px_per_m
    length = next((v for v in (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500) if v >= want * 0.7), 1000)
    w = length * px_per_m
    x1, y = img.width() - 20 * dpr, img.height() - 40 * dpr
    ink = QColor(58, 56, 54)
    p.setPen(QPen(ink, 2 * dpr))
    p.drawLine(QPointF(x1 - w, y), QPointF(x1, y))
    for x in (x1 - w, x1):
        p.drawLine(QPointF(x, y - 5 * dpr), QPointF(x, y + 5 * dpr))
    p.drawText(QRectF(x1 - w, y - 24 * dpr, w, 18 * dpr), Qt.AlignCenter, f"{length:g} m")
    h = 1.8 * px_per_m  # human, 1.8 m
    if h >= 10 * dpr:
        fx, top = x1 - w - 22 * dpr, y - h
        p.setPen(QPen(ink, max(1.0, h / 40)))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(fx, top + h * 0.07), h * 0.07, h * 0.07)
        p.drawLine(QPointF(fx, top + h * 0.14), QPointF(fx, top + h * 0.55))
        p.drawLine(QPointF(fx, top + h * 0.55), QPointF(fx - h * 0.12, y))
        p.drawLine(QPointF(fx, top + h * 0.55), QPointF(fx + h * 0.12, y))
        p.drawLine(QPointF(fx - h * 0.16, top + h * 0.3), QPointF(fx + h * 0.16, top + h * 0.3))
        p.drawText(QRectF(fx - 30 * dpr, top - 18 * dpr, 60 * dpr, 16 * dpr), Qt.AlignCenter, "1.8 m")


def _painter(img):
    from PySide6.QtGui import QFont, QPainter
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    dpr = img.devicePixelRatio() or 1.0
    font = QFont()
    font.setPixelSize(int(13 * dpr))
    font.setBold(True)
    p.setFont(font)
    return p, dpr


def _caption(p, img, dpr, text):
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor
    p.setPen(QColor(58, 56, 54))
    p.drawText(QRectF(10 * dpr, img.height() - 26 * dpr, img.width() - 20 * dpr, 20 * dpr), Qt.AlignLeft, text)


def _frame_points(vis, objs):
    """Points for framing a view: lines, surfaces and (as a sample) meshes."""
    pts, core = [], vis["core"]
    for o in objs:  # (each with its copies of symmetry and arrays: read.with_copies)
        if isinstance(o, model.Surface):
            q = None if model.helper_surface(o) else _surface_points(vis, o)
            if q is not None:
                pts.append(read.with_copies(core, o.id, q))
        elif o.kind == "lines":  # stroke object
            q = [read.points(o, c) for c in read.parts(o) if not read.part_hidden(c)]
            if q:
                pts.append(read.with_copies(core, o.id, np.vstack(q)))
        elif not read.mesh_missing(o) and (len(o.geo.net.vertices) or o.geo.net.scatter is not None):  # imported mesh
            geo, xform = o.geo.net, read.mesh_matrix(o)
            v = geo.vertices[::max(1, len(geo.vertices) // 5000)].astype(float)  # a sample suffices
            if geo.scatter is not None:  # its copies: the corners of their boxes (a sample)
                sc = geo.scatter
                k = slice(None, None, max(1, sc.instance_count // 2500))
                v = np.vstack([v.reshape(-1, 3), sc.lo[k], sc.hi[k]])
            pts.append(read.with_copies(core, o.id, v @ xform[:3, :3].T + xform[:3, 3]))
    return pts


def render_views(viewport, data, folder, focus=False):
    """Four overviews (without drawing aids), framed on everything visible; the top-level objects of the hierarchy
    are labeled (where notes point is shown per leader line by render_anchor_views - in the overview it would be crowded).
    focus: the same four views framed on the focus, the focus highlighted, the context in X-ray
    (views/focus_*.png)."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor
    vp = viewport
    vis = data["_vis"]
    b = data["focus"]["bounds"] if focus else data["bounds"]
    lo, hi = (np.array(b["min"]), np.array(b["max"])) if b else (np.full(3, -5.0), np.full(3, 5.0))
    center, radius = (lo + hi) / 2, max(float(np.linalg.norm(hi - lo)) / 2, 1.0)
    chosen = data["_focus"] if focus else set()
    focus_lines = {c.id for st, c in vis["curves"] if st.id in chosen and not read.is_paint(c)}  # brushes kept their color
    objs = [o for o in vis["strokes"] + vis["surfaces"] + vis["meshes"] if not focus or o.id in chosen]
    frame_pts = _frame_points(vis, objs)
    frame_pts = np.vstack(frame_pts) if frame_pts else np.vstack([lo, hi])
    labels = [] if focus else [(text, q, False) for text, q in _top_labels(vp.scene, data)]
    files = []
    os.makedirs(folder, exist_ok=True)
    with _keep_camera(vp) as cam:
        for name, back, ortho in VIEWS:
            _frame(vp, cam, back, ortho, center, radius, frame_pts)
            saved_xray = vp.xray
            vp.xray = saved_xray or focus  # focus often lies inside (cockpit in the fuselage): context see-through
            try:
                img = _clean_shot(vp, select=sorted(chosen), lines=sorted(focus_lines) if focus else [])
            finally:
                vp.xray = saved_xray
            px_per_m = img.height() / (2 * cam.dist * math.tan(math.radians(45) / 2))  # before cropping
            img, (ox, oy) = _crop_to_content(vp, img, frame_pts) if ortho else (img, (0, 0))
            bg = img.copy()
            if not focus:  # without labels: as image input (image generation) and for comparing
                os.makedirs(os.path.join(folder, "clean"), exist_ok=True)
                bg.save(os.path.join(folder, "clean", f"{name}.png"))
                files.append(f"views/clean/{name}.png")
            p, dpr = _painter(img)
            pts = np.array([q for _, q, _ in labels]) if labels else np.zeros((0, 3))
            screen, ok = vp.project(pts) if len(pts) else (np.zeros((0, 2)), np.zeros(0, bool))
            taken = []
            for (text, _, _), (x, y), shown in zip(labels, screen, ok):
                if shown and np.isfinite(x):
                    _draw_label(p, QPointF(x * dpr - ox, y * dpr - oy), text, QColor(58, 56, 54), dpr, taken=taken,
                                bg=bg)
            if ortho:  # scale: orthographic is the same everywhere
                _scale_bar(p, img, dpr, px_per_m)
            _caption(p, img, dpr, (f"FOCUS (highlighted, context X-ray) – {name} – " if focus else f"{name.upper()} – ")
                     + f"{'orthographic' if ortho else 'perspective'} · Y up · ids as in brief.md"
                     + ("" if focus else " · where notes point: views/note_N#_k.png"))
            p.end()
            fname = f"focus_{name}.png" if focus else f"{name}.png"
            img.save(os.path.join(folder, fname))
            files.append(f"views/{fname}")
    return files


CROP_MAX_ASPECT = 3.0  # cropped overview at most as long as high (or vice versa)


def _crop_to_content(vp, img, pts):
    """Crop the orthographic overview to the geometry (margin for labels, at the bottom for scale and caption)
    - a flat wing otherwise fills only a strip of the image. -> (image, (x, y) offset in image pixels)"""
    from PySide6.QtCore import QRect
    screen, ok = vp.project(pts)
    screen = screen[ok & np.all(np.isfinite(screen), axis=1)]
    if not len(screen):
        return img, (0, 0)
    dpr = img.devicePixelRatio() or 1.0
    (x0, y0), (x1, y1) = screen.min(axis=0) * dpr, screen.max(axis=0) * dpr
    pad = max(0.08 * max(x1 - x0, y1 - y0), 50 * dpr)
    x0, x1, y0, y1 = x0 - pad, x1 + pad, y0 - pad, y1 + pad + 40 * dpr
    w, h = x1 - x0, y1 - y0
    if w > CROP_MAX_ASPECT * h:  # not into a narrow strip: make it taller
        grow = (w / CROP_MAX_ASPECT - h) / 2
        y0, y1 = y0 - grow, y1 + grow
    elif h > CROP_MAX_ASPECT * w:
        grow = (h / CROP_MAX_ASPECT - w) / 2
        x0, x1 = x0 - grow, x1 + grow
    x0, y0 = max(int(x0), 0), max(int(y0), 0)
    x1, y1 = min(int(x1), img.width()), min(int(y1), img.height())
    if (x1 - x0) * (y1 - y0) > 0.9 * img.width() * img.height():
        return img, (0, 0)  # saves hardly anything
    out = img.copy(QRect(x0, y0, x1 - x0, y1 - y0))
    out.setDevicePixelRatio(dpr)
    return out, (x0, y0)


def _frame(vp, cam, back, ortho, center, radius, frame_pts):
    """Frame the camera from direction back (toward the camera) onto frame_pts - measure the visible geometry along the
    view direction (space diagonal or corners of the overall dimensions leave a lot of empty margin with an oblique view)."""
    back = np.array(back, float)
    back /= np.linalg.norm(back)
    cam.set_state(center.copy(), radius / math.tan(math.radians(45) / 2), view_for_back(back))
    cam.ortho = ortho
    rel = frame_pts - center
    aspect = vp.width() / max(vp.height(), 1)
    t = math.tan(math.radians(45) / 2)
    need = np.maximum(np.abs(rel @ cam.up), np.abs(rel @ cam.right) / aspect) * 1.08 / t  # per corner
    depth = np.zeros(len(rel)) if ortho else rel @ cam.back  # perspective: closer to the camera = larger
    cam.set_state(center.copy(), max(float((need + depth).max()), 1.0), view_for_back(back))


def board_heroes(scene):
    """Hero cameras: screenshots in the note boards with the "hero camera" checkbox - [{name, view, aspect, source}] in
    the order of the notes (global note last)."""
    from PySide6.QtGui import QImage
    out = []
    for note in _notes(scene):
        for k, item in enumerate(i for i in note.board.get("items", []) if i.get("kind") == "image"):
            if not (item.get("hero") and item.get("view")):
                continue
            blob = read.board_image(scene, item["file"])
            img = QImage.fromData(blob) if blob else QImage()
            aspect = img.width() / img.height() if not img.isNull() and img.height() else None
            name = item.get("hero_name") or f"{note.title or 'Hero'} {k + 1}"
            out.append({"name": name, "view": item["view"], "aspect": aspect,
                        "source": "project note" if note.id == read.PROJECT_NOTE else note.title,
                        **({"prompt": item["hero_prompt"]} if item.get("hero_prompt") else {})})
    return out


def frame_all(vp, cam, data, back, ortho):
    """Frame the camera from direction back onto everything visible (like the overviews)."""
    b = data["bounds"]
    lo, hi = (np.array(b["min"]), np.array(b["max"])) if b else (np.full(3, -5.0), np.full(3, 5.0))
    vis = data["_vis"]
    pts = _frame_points(vis, vis["strokes"] + vis["surfaces"] + vis["meshes"])
    _frame(vp, cam, back, ortho, (lo + hi) / 2, max(float(np.linalg.norm(hi - lo)) / 2, 1.0),
           np.vstack(pts) if pts else np.vstack([lo, hi]))


def render_heroes(viewport, data, folder):
    """Hero cameras: one image per camera without labels (views/hero_*.png) - the scene's own, otherwise three
    default angles on everything visible. Writes data["cameras"] (position, view direction, field of view) for brief and USD."""
    vp = viewport
    scene = vp.scene
    b = data["bounds"]
    lo, hi = (np.array(b["min"]), np.array(b["max"])) if b else (np.full(3, -5.0), np.full(3, 5.0))
    center, radius = (lo + hi) / 2, max(float(np.linalg.norm(hi - lo)) / 2, 1.0)
    vis = data["_vis"]
    frame_pts = _frame_points(vis, vis["strokes"] + vis["surfaces"] + vis["meshes"])
    frame_pts = np.vstack(frame_pts) if frame_pts else np.vstack([lo, hi])
    own = board_heroes(scene)
    shots = [(h["name"], h) for h in own] if own else [(name, back) for name, back in DEFAULT_HEROES]
    files, cams, used, id_maps = [], [], set(), []
    os.makedirs(folder, exist_ok=True)
    with _keep_camera(vp) as cam:
        for name, how in shots:
            aspect = None
            if own:
                view = how["view"]
                cam.set_state(np.array(view["target"], float), float(view["dist"]), np.array(view["rot"], float))
                cam.ortho, aspect = bool(view.get("ortho")), how["aspect"]
            else:
                _frame(vp, cam, how, False, center, radius, frame_pts)
            plain = name.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
            key = re.sub(r"[^a-z0-9_]+", "_", plain).strip("_") or "hero"  # file and prim name
            key = key if key.startswith("hero") else f"hero_{key}"
            while key in used:
                key += "_"
            used.add(key)
            img, idm = _clean_shot(vp, aspect=aspect, ids=True)
            img.save(os.path.join(folder, f"{key}.png"))
            files.append(f"views/{key}.png")
            id_maps.append((key, idm))
            # clean_image keeps the vertical field of view and crops to the aspect ratio
            cams.append({"name": name, "id": key, "image": f"views/{key}.png", "default": not own,
                         **({"from": how["source"]} if own else {}),
                         **({"prompt": how["prompt"]} if own and how.get("prompt") else {}),
                         "eye": _r(cam.eye), "target": _r(cam.target), "up": _r(cam.up, 4),
                         "direction": _r(-cam.back, 4), "fov_vertical_deg": round(math.degrees(vp.fov), 2),
                         "aspect": round(aspect or vp.width() / max(vp.height(), 1), 4),
                         **({"orthographic_height": round(2 * cam.dist * math.tan(vp.fov / 2), 4)}
                            if cam.ortho else {})})
    data["cameras"] = cams
    files += _write_id_images(data, id_maps, cams, folder)
    return files


def id_palette(n):
    """n well distinguishable, rich colors (RGB 0-255) for the color ID, all different - never black (= nothing)."""
    import colorsys
    out, seen = [], set()
    for k in range(n):
        s, v = ((0.85, 0.95), (0.55, 0.85), (0.95, 0.6))[k % 3]
        rgb = tuple(round(c * 255) for c in colorsys.hsv_to_rgb((k * 0.618033988749895) % 1.0, s, v))
        while rgb in seen:  # rounded to the same: a touch different
            rgb = (rgb[0], rgb[1], (rgb[2] + 7) % 256)
        seen.add(rgb)
        out.append(rgb)
    return out


def _write_id_images(data, id_maps, cams, folder):
    """Color ID per hero camera (views/<camera>_ids.png): every visible mesh and surface flat in its own color,
    copies (symmetry/array) in that of the original, black = nothing (or only lines). Same color in all
    cameras; data["id_colors"]: color -> part -> notes pointing at it (anchor or arm of the octopus)."""
    from PySide6.QtGui import QImage
    from . import generators
    maps = data["_maps"]
    part_of = {**maps["mid"], **maps["fid"]}  # object id -> identifier (visible only)
    owner = {}  # pixel value -> identifier

    def part(v):
        if v not in owner:
            oid = int(v) if v >= 0 else None
            owner[v] = part_of.get(oid) or part_of.get(generators.vid_owner(oid)) if oid is not None else None
        return owner[v]

    found = []  # (key, values per pixel, identifier per value)
    for key, idm in id_maps:
        if idm is None:
            continue
        vals, inv = np.unique(np.round(idm).astype(np.int64), return_inverse=True)
        found.append((key, inv.reshape(idm.shape), [part(int(v)) for v in vals]))
    parts = sorted({p for _, _, ps in found for p in ps if p}, key=lambda x: (x[0] != "M", x[0], int(x[1:])))
    color = dict(zip(parts, id_palette(len(parts))))
    files = []
    for key, inv, ps in found:
        lut = np.array([color.get(p, (0, 0, 0)) for p in ps], dtype=np.uint8)
        rgb = np.ascontiguousarray(lut[inv])
        h, w = inv.shape
        QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy().save(os.path.join(folder, f"{key}_ids.png"))
        files.append(f"views/{key}_ids.png")
        cam = next(c for c in cams if c["id"] == key)
        cam["id_image"] = f"views/{key}_ids.png"
        cam["id_parts"] = [p for p in parts if p in ps]
    names = {**{e["id"]: e["name"] for e in data.get("meshes", [])}, **{e["id"]: e["name"] for e in data.get("surfaces", [])}}
    notes = {e["part"]: sorted({r["note"] for r in e["notes"]}, key=lambda n: int(n[1:]))
             for e in data.get("part_notes", [])}
    data["id_colors"] = [{"color": "#%02x%02x%02x" % color[p], "part": p, "name": names.get(p, ""),
                          **({"notes": notes[p]} if notes.get(p) else {})} for p in parts]
    return files


_OCCL_CACHE = {}  # id(Geometry) -> (Geometry, a, e1, e2) in mesh coordinates, float32


def _ray_hits(o, d, a, e1, e2, t_max):
    """Does the ray o + t·d (0 < t < t_max) hit one of the triangles (Möller-Trumbore, all at once)?"""
    p = np.cross(d, e2)
    det = np.einsum("ij,ij->i", e1, p)
    ok = np.abs(det) > 1e-12
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    s = o - a
    u = np.einsum("ij,ij->i", s, p) * inv
    q = np.cross(s, e1)
    v = (q @ d) * inv
    t = np.einsum("ij,ij->i", e2, q) * inv
    return bool(np.any(ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6) & (t < t_max)))


def _occluded(vis, eye, point):
    """Does a visible surface or mesh lie between camera and point (the object hit itself counts too -
    from behind you do not see the spot either)? The last 2 % before the point do not count (it lies on it)."""
    d = point - eye
    length = float(np.linalg.norm(d))
    if length < 1e-9:
        return False
    d = d / length
    t_max = length * 0.98
    for m in vis["meshes"]:
        if read.mesh_missing(m):
            continue
        geo = m.geo.net
        lo, hi = read.mesh_frame(m)
        seg_lo, seg_hi = np.minimum(eye, point), np.maximum(eye, point)
        if np.any(hi < seg_lo) or np.any(lo > seg_hi):
            continue
        if geo.scatter is not None:  # trees and grass hide a spot as well (exactly: the triangles of the copies)
            inv = np.linalg.inv(read.mesh_matrix(m))
            got = selection.scatter_rays(geo.scatter).cut((inv @ np.append(eye, 1.0))[:3], inv[:3, :3] @ d)
            if got is not None and got[0] < t_max:
                return True
        if not len(geo.faces):
            continue
        hit = _OCCL_CACHE.get(id(geo))
        if hit is None or hit[0] is not geo:
            if len(_OCCL_CACHE) > 512:
                _OCCL_CACHE.clear()
            v, f = geo.vertices.astype(np.float32), np.asarray(geo.faces)
            hit = _OCCL_CACHE[id(geo)] = (geo, v[f[:, 0]], v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        inv = np.linalg.inv(read.mesh_matrix(m))  # bring the ray into the mesh (t stays the same)
        lo_o = (inv @ np.append(eye, 1.0))[:3].astype(np.float32)
        lo_d = (inv[:3, :3] @ d).astype(np.float32)
        if _ray_hits(lo_o, lo_d, *hit[1:], t_max):
            return True
    for f in vis["surfaces"]:
        mesh = _net(vis, f)
        if model.helper_surface(f) or mesh is None or not len(mesh[1]):
            continue
        v, t = np.asarray(mesh[0], float), np.asarray(mesh[1])
        if np.any(v.max(0) < np.minimum(eye, point)) or np.any(v.min(0) > np.maximum(eye, point)):
            continue
        a = v[t[:, 0]]
        if _ray_hits(eye, d, a, v[t[:, 1]] - a, v[t[:, 2]] - a, t_max):
            return True
    return False


VIEW_SHARE_OK = 0.5  # this much of the object must lie in front in a view for it to be taken
VIEW_SHARE_XRAY = 0.2  # if every direction stays below that: X-ray


def _visible_share(vp, target):
    """Share of the surface or mesh (id target) that lies in front in the current camera (not occluded): its pixels in
    the pick buffer with everything, divided by its pixels when rendered alone. 0 if it is not in the image.
    The viewport names what can be picked by ids (_pickables) and hands out the pick item of an id (_pick_items: the
    same item for the same id)."""
    from PySide6.QtCore import QPointF
    if vp.renderer is None:
        return 1.0
    everything = vp._pick_items(vp._pickables())
    alone = vp._pick_items([target])
    mine = [i + 1 for i, m in enumerate(everything) if any(m is a for a in alone)]
    if not mine or not alone:
        return 1.0
    size = vp._physical(QPointF())[2]
    vp.makeCurrent()
    try:
        vp.renderer.update_pick(size, vp.cam, vp._projection(), everything)
        front = int(np.isin(np.round(vp.renderer.read_pick(0, 0, *size)[0][..., 3]), mine).sum())
        vp.renderer.update_pick(size, vp.cam, vp._projection(), alone)
        total = int((np.round(vp.renderer.read_pick(0, 0, *size)[0][..., 3]) > 0).sum())
    finally:
        vp._unbind_vao()
        vp.doneCurrent()
    return front / total if total else 0.0


def _view_dirs(first):
    """View directions (camera -> target reversed: back) to try: first from the direction of the note, then around it
    slightly from above, then from below - sorted by closeness to the first."""
    first = first / max(float(np.linalg.norm(first)), 1e-9)
    ring = []
    for elev, n in ((35, 8), (65, 4), (-25, 6)):
        e = math.radians(elev)
        for k in range(n):
            a = 2 * math.pi * k / n
            ring.append(np.array([math.cos(e) * math.cos(a), math.sin(e), math.cos(e) * math.sin(a)]))
    ring.sort(key=lambda b: -float(b @ first))
    return [first] + ring


def _fit_dist(cam, vp, pts, center, back):
    """Distance at which all points fit into the image (perspective) - as with the overviews."""
    cam.set_state(center.copy(), 1.0, view_for_back(back))
    rel = pts - center
    aspect = vp.width() / max(vp.height(), 1)
    t = math.tan(math.radians(45) / 2)
    need = np.maximum(np.abs(rel @ cam.up), np.abs(rel @ cam.right) / aspect) * 1.25 / t
    return max(float((need + rel @ cam.back).max()), 0.05)


def render_anchor_views(viewport, data, folder):
    """One image per leader line of a note: the camera shows the hit object whole (for a line: the line),
    highlighted as selected, with the note's label and a stroke to the spot. First from the direction of the note, otherwise
    around - the first view in which at least half of the object lies in front (line/point: the spot
    free); otherwise the best, and if that is poor too, with X-ray. Without an object (point in empty space): the surroundings of the
    spot. Writes "view" (and "xray") into the anchor."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPen

    from . import theme
    vp, scene = viewport, viewport.scene
    vis, maps = data["_vis"], data["_maps"]
    by_id = {**{maps["sid"][o.id]: o for o in vis["strokes"]}, **{maps["fid"][o.id]: o for o in vis["surfaces"]},
             **{maps["mid"][o.id]: o for o in vis["meshes"]}}
    curves = {c.id: (st, c) for st, c in vis["curves"]}
    files = []
    os.makedirs(folder, exist_ok=True)
    with _keep_camera(vp) as cam:
        cam.ortho = False
        for n, entry in zip(read.notes(scene), data["notes"]):
            for k, (anchor, a) in enumerate(zip(n.anchors, entry["anchors"]), 1):
                point = np.asarray(a["point"], float)
                target = by_id.get((a.get("target") or {}).get("id"))
                if a.get("line") and anchor.curve_id in curves:
                    pts = read.points(*curves[anchor.curve_id])  # line: show the line itself whole
                elif target is not None:
                    pts = _object_points(vis, target, set(_vis_ids(vis)))
                else:
                    pts = None
                if pts is None or not len(pts):
                    r = max(0.06 * data["_size"], 0.3)
                    pts = np.vstack([point - r, point + r])
                faint = [by_id[i] for m in a.get("members", []) if not m.get("line")
                         for i in m.get("parts", [m["id"]]) if i in by_id]  # group: its parts
                faint_lines = [c.curve_id for c in anchor.members if c.curve_id in curves]
                more = [q for o in faint for q in [_object_points(vis, o, set(_vis_ids(vis)))] if q is not None]
                more += [read.points(*curves[i]) for i in faint_lines]
                pts = np.vstack([pts, point[None], *more])  # the parts also meant belong in the image
                center = (pts.min(0) + pts.max(0)) / 2
                first = np.asarray(n.pos, float) - point
                if np.linalg.norm(first) < 1e-9:
                    first = np.array([0.62, 0.48, 0.62])
                pickable = target is not None and target.id not in maps["sid"]  # surface or mesh (None: no)
                best, xray = (-1.0, None), False
                for back in _view_dirs(first):
                    dist = _fit_dist(cam, vp, pts, center, back)
                    cam.set_state(center.copy(), dist, view_for_back(back))
                    if pickable:  # mesh/surface: how much of it can be seen (pick buffer)?
                        share = _visible_share(vp, target.id)
                    else:  # line or point in empty space: is the spot free?
                        share = 0.0 if _occluded(vis, center + back * dist, point) else 1.0
                    if share > best[0]:
                        best = (share, (back, dist))
                    if share >= VIEW_SHARE_OK:
                        break
                chosen = best[1]
                if best[0] < VIEW_SHARE_XRAY:  # visible well from nowhere: through the hull (X-ray)
                    xray = True
                cam.set_state(center.copy(), chosen[1], view_for_back(chosen[0]))
                saved_xray = vp.xray
                vp.xray = xray or saved_xray
                try:
                    line = anchor.curve_id if a.get("line") and anchor.curve_id in curves else None  # line: color only it
                    img = _clean_shot(vp, select=[target.id] if target is not None and line is None else [],
                                      lines=[line] if line is not None else [],
                                      faint=[o.id for o in faint], faint_lines=faint_lines)
                finally:
                    vp.xray = saved_xray
                p, dpr = _painter(img)
                screen = vp.project(point[None])[0][0]
                at = QPointF(screen[0] * dpr, screen[1] * dpr)
                text = f"{entry['id']} {entry['title']}"
                bw, bh = (16 + 7.6 * len(text)) * dpr, 20 * dpr
                corner = QPointF(14 * dpr, 14 * dpr) if at.x() > img.width() / 2 else \
                    QPointF(img.width() - bw - 14 * dpr, 14 * dpr)  # label into the corner away from the spot
                box = QRectF(corner.x(), corner.y(), bw, bh)
                color = QColor(theme.TERRACOTTA)
                p.setPen(QPen(color, 1.6 * dpr))
                p.drawLine(QPointF(box.center().x(), box.bottom()), at)
                p.setBrush(QColor(255, 255, 255))
                p.drawEllipse(at, 5 * dpr, 5 * dpr)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 255, 255, 235))
                p.drawRoundedRect(box, 3 * dpr, 3 * dpr)
                p.setPen(QPen(color, 1.4 * dpr))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(box, 3 * dpr, 3 * dpr)
                p.drawText(box, Qt.AlignCenter, text)
                t = a.get("target")
                what = f"{t['kind']} {t['id']} {t['name']}" if t else "no object (free point)"
                also = f" · also meant (lighter): {len(a['members'])} part(s)" if a.get("members") else ""
                _caption(p, img, dpr, f"{entry['id']} – arrow {k} of {len(entry['anchors'])} → {what}"
                                      + (" – highlighted" if target is not None else "") + also
                                      + (" · X-ray: hidden from every side" if xray else ""))
                p.end()
                path = f"views/note_{entry['id']}_{k}.png"
                img.save(os.path.join(folder, os.path.basename(path)))
                a["view"] = path
                if xray:
                    a["xray"] = True
                files.append(path)
    return files


def _vis_ids(vis):
    return [o.id for o in vis["strokes"] + vis["surfaces"] + vis["meshes"] + vis["nulls"]]


# --- USD ------------------------------------------------------------------------------------------------

def _point_attrs(o, c):
    """Point attributes orient/pscale (F4) and hardness (crease along the line: how strongly the lines crossing it kink,
    interpolated proportionally) as primvars per point - only if the line carries any. o: its line object in the core;
    a paint stroke carries none."""
    if read.is_paint(c) or not c.node:
        return []
    out = []
    crease = read.hardness_along(o, c)
    if crease is not None and crease.any():
        out.append(f'            float[] primvars:hardness = {_fl(crease)} (interpolation = "vertex")')
    attr = read.attribute(o, c)
    if attr is None:
        return out
    q, s = attr
    quats = ", ".join(f"({w:.5g}, {x:.5g}, {y:.5g}, {z:.5g})" for w, x, y, z in q)
    return out + [f'            quatf[] primvars:orient = [{quats}] (interpolation = "vertex")',
                  f'            float[] primvars:pscale = {_fl(s)} (interpolation = "vertex")']


def _fl(arr):
    return "[" + ", ".join(f"{x:.4g}" for x in np.asarray(arr, float).ravel()) + "]"


def write_usd(scene, data, path):
    """scene.usd in the brief: the scene as USD (usd_export) with the same identifiers, resolution as usual for the export; the
    note images lie next to it in the brief folder."""
    from . import usd_export
    usd_export.write(scene, path, data=data, image_root=True)


# --- Brief (Markdown) -------------------------------------------------------------------------------------

ARROW_LABEL = 40  # arrow label in the md at most this long - the whole text is above it in the section


def _caption_md(i, captions=None, parts=None):
    """Caption after the image, with the parts it belongs to: “ - “...” -> parts H3, M5”."""
    cap, ps = (captions or {}).get(i), (parts or {}).get(i)
    return (f" – „{cap}“" if cap else "") + (f" → parts {', '.join(ps)}" if cap and ps else "")


def _video_md(v):
    """The video details after its preview image."""
    if v.get("missing"):
        return f" – poster of a video that is MISSING (`{v['file']}`, {v['seconds']} s) – ask what it showed"
    return f" – poster of the video `{v['file']}` ({v['seconds']} s), overview sheet `{v['overview']}`"


def _image_md(i, shots, captions=None, parts=None):
    """Image on the board; screenshots are only marked as such - their camera is in brief.json (the image shows the
    view anyway)."""
    return f"`{i}`" + (" (viewport screenshot)" if i in shots else "") + _caption_md(i, captions, parts)


def _arrow_md(a):
    def end(e):
        if e is None:
            return "an empty spot"
        if "text" in e:
            text = " ".join(e["text"].split())
            if len(text) > ARROW_LABEL:  # shorten at a word boundary
                text = (text[:ARROW_LABEL].rsplit(" ", 1)[0] or text[:ARROW_LABEL]).rstrip(" ,;:–") + " …"
            return f"„{text}“"
        return f"{'screenshot' if e['screenshot'] else 'image'} `{e['image']}`"
    return f"**{a['id']}** {end(a['from'])} → {end(a['to'])}"


def _sections_md(n):
    """A board in sections: image of the excerpt, texts in reading order, images, arrows (P#). What sections
    and P# are is explained once by the reading aid; sections without text name the open points."""
    shots = {s["image"]: s["camera"] for s in n.get("screenshots", [])}
    md = [f"- whole board: `{n['board']}`"]
    for k, sec in enumerate(n["sections"], 1):
        title = f" – {sec['title']}" if sec.get("title") else ""
        md += ["", f"**Section {k}{title}** – `{sec['image']}`"]
        for t in sec["texts"]:
            md += ["", "> " + t.strip().replace("\n", "\n> ")]
        if sec["images"]:
            missing = set(n.get("missing") or ())
            videos = {v["poster"]: v for v in n.get("videos") or ()}
            md += [""] + [f"- {_image_md(i, shots, n.get('captions'), n.get('caption_parts'))}" +
                          (" – MISSING in the scene file" if i in missing else "") +
                          (_video_md(videos[i]) if i in videos else "") for i in sec["images"]]
        md += [f"- arrow {_arrow_md(a)}" for a in sec["arrows"]]
        if sec["unclear"]:
            md.append(f"- {sec['unclear']} hand-drawn strokes not clearly connected to a text or image – see the picture")
    return md


def _board_md(n):
    """Lines on images, screenshots and painting of a note board."""
    if n.get("sections"):
        return _sections_md(n)
    shots = {s["image"]: s["camera"] for s in n.get("screenshots", [])}
    md = []
    videos = {v["poster"]: v for v in n.get("videos") or ()}
    for i in n["images"]:
        md.append((f"- image: `{i}`" if i not in shots else
                   f"- viewport screenshot: `{i}` – shows the sketch the note is about")
                  + _caption_md(i, n.get("captions"), n.get("caption_parts")) + (_video_md(videos[i]) if i in videos else ""))
    if n.get("board"):
        extra = f", incl. {n['drawings']} hand-drawn marks (arrows, circles, sketches over the images)" \
            if n.get("drawings") else ""
        md.append(f"- whole note board as one picture (images, text{extra}): `{n['board']}`")
    return md


SURFACE_KINDS = {"curve_surface": "curve surface", "loft": "loft", "fill": "fill", "extrude": "extrusion"}


# --- Task (dialog on export, saved in the scene) -----------------------------------------------------
# The dialog sets only what the AI cannot clarify from the scene itself: the task in one sentence and notes on this
# export. Everything else (scope of the round, kinds of work, bindingness, tools, way of working) the AI clarifies in
# its first round from the notes, as the brief's recipe says. What is not given is missing from the task - the brief
# claims nothing about it.
# Bindingness per object (outliner column "Brief") - lines, painting and images show intent (reading aid)
TASK_LEVELS = {
    "fixed": ("Fixed – don't touch", "fixed – keep them exactly as they are; do not change or rebuild them"),
    "exact": ("Authoritative – refining allowed", "authoritative – follow them closely; refining (smoother, cleaner, "
              "more detail) is welcome"),
    "basis": ("Basis – execution open", "the basis – proportions, silhouette and placement hold; how you build "
              "them (topology, details) is up to you"),
    "guide": ("Orientation", "orientation only – look and character; you may rebuild them completely"),
}
TASK_TEXTS = ("task", "notes")


def task_clean(task):
    """Only what is given and valid from the saved task settings (empty: no task). Older fields are dropped
    silently: starting point, task parts, build stage, bindingness, environment, way of working (the AI clarifies
    them itself) and, since 2026-11-30, "discuss only" ("kind") and the look pre-stage ("parts") – discussing is
    a sentence in the notes, look pictures first is the recipe Mule Image."""
    task = task or {}
    out = {k: task[k].strip() for k in TASK_TEXTS if isinstance(task.get(k), str) and task[k].strip()}
    if isinstance(task.get("based_on"), str) and task["based_on"].strip():  # review round: brief folder of the running run (review_round.py)
        out["based_on"] = task["based_on"].strip()
    from .recipes import DEFAULT_ID
    # brief recipe (recipes.py): Mule Default is not stored; Mule Legacy ("default") is, since v0.99.305 it is a choice
    if isinstance(task.get("recipe"), str) and task["recipe"].strip() not in ("", DEFAULT_ID):
        out["recipe"] = task["recipe"].strip()
    return out


CORE_FILE = "core.md"  # Mule's old short core of earlier exports – removed from the folder on export (brief_v4)
READ_SECTION = "## Reading the scene"  # the reference material begins here (what has been clarified stands directly before it)


def _intro(data, recipe=None):
    """Reading aid (reference material): what the scene contains (depending on content) and how to read it."""
    from . import recipes
    lines = [l for l in data["lines"] if not l.get("paint")]
    parts = []
    if data["meshes"]:
        parts.append(f"**imported meshes** (M#, {len(data['meshes'])}) – existing model geometry and the starting "
                     "point: develop and build on it rather than starting over; not a finished model")
    if any(not f.get("helper") for f in data["surfaces"]):
        parts.append("**sketched surfaces** (F#) – parts the artist modelled in the tool (lofts, curve surfaces, "
                     "fills, extrusions); their display material and color hint at the intended look")
    if lines:
        parts.append("**lines** (L#, grouped into stroke objects S#) – drawn shapes, edges, paths (e.g. hoses, "
                     "branches, road axes, a camera path) and construction lines")
    if len(lines) < len(data["lines"]):
        parts.append("**paint** – color painted onto surfaces or meshes (feedback, material or detail hints)")
    if data["notes"] or (data.get("project_note") or {}).get("text"):
        parts.append("**notes** (N#) with text, reference images, viewport screenshots and hand-drawn marks – the "
                     "artist's intent; the project note applies to everything")
    # how to read notes and the sketch is the recipe's (template "reading"; Mule Default: today's reading aid)
    reading = (recipe or recipes.default()).render("reading", {})
    reading = reading.rstrip(chr(10)).split(chr(10)) + [""] if reading else []
    return ([READ_SECTION, "The scene contains:"]
            + [f"- {p}" for p in parts]
            + [""] + reading
            + ["Units: 1 unit = 1 m, Y is up. Ids: **H#** groups (nulls), **M#** meshes, **F#** surfaces, **S#** "
               "stroke objects, **L#** lines, **G#** connected line groups, **N#** notes – the same in "
               "`views/*.png`, `scene.usd` (prim names) and `brief.json`. Hidden objects are not part of this brief. "
               "`scene.usd` is the scene itself for Houdini/Blender/Maya: hierarchy as Xforms, surfaces as polymeshes "
               "(quads), lines as curves, imported meshes referenced from their files, symmetry/array copies baked.",
               ""])


def _target_md(t):
    if not t:
        return "no object (free point in space)"
    # only the group directly above - the part tree shows the whole path
    return f"{t['kind']} **{t['id']}** `{t['name']}`" + (f" (in {t['path'].split(' › ')[-1]})" if t.get("path")
                                                         else "")


def _member_md(m):
    out = f"**{m['id']}** `{m['name']}`" + (f" (line {m['line']})" if m.get("line") else "")
    if m.get("parts"):
        out += f" (group – all {len(m['parts'])} part(s) inside: {_ranges_any(m['parts'])})"
    return out + (" with its mirror/array copies" if m.get("with_copies") else "")


def _ranges(ids):
    """["F16", "F17", …, "F46", "F48"] -> "F16–F46, F48"."""
    nums = sorted(int(i[1:]) for i in ids)
    out, start = [], None
    for k, n in enumerate(nums):
        if start is None:
            start = n
        if k + 1 == len(nums) or nums[k + 1] != n + 1:
            out.append(f"{ids[0][0]}{start}" + (f"–{ids[0][0]}{n}" if n != start else ""))
            start = None
    return ", ".join(out)


def _ranges_any(ids):
    """Mixed identifiers (H#, S#, F#, M#) summarized per kind: “F16–F46, M3, S5”."""
    kinds = {}
    for i in ids:
        kinds.setdefault(i[0], []).append(i)
    return ", ".join(_ranges(v) for _, v in sorted(kinds.items()))


def _hex(c):
    return "#" + "".join(f"{int(round(x * 255)):02x}" for x in c)


def _size(b):
    return "–" if not b else f"{b['size'][0]:.2f} × {b['size'][1]:.2f} × {b['size'][2]:.2f} m"


def _count(n):
    return f"{n / 1e6:.1f} M" if n >= 1e6 else f"{n / 1e3:.1f} k" if n >= 1e3 else str(n)


def _surfaces_md(fs):
    """Surfaces of a null in one line: identifiers, kinds, material, colors, overall size (details: brief.json)."""
    from collections import Counter
    kinds = Counter(SURFACE_KINDS.get(f["kind"], f["kind"]) for f in fs)
    mats = Counter(f.get("material", "paper") for f in fs)
    colors = Counter(_hex(f["color"]) if f.get("color") else "no color" for f in fs)
    pts = [np.array([f["bounds"]["min"], f["bounds"]["max"]]) for f in fs if f.get("bounds")]
    size = _size(_bbox(np.vstack(pts))) if pts else "–"
    helper = sum(1 for f in fs if f.get("helper"))
    return (f"{_ranges([f['id'] for f in fs])}: {len(fs)} surface{'s' if len(fs) > 1 else ''} "
            f"({', '.join(f'{v} {k}' for k, v in kinds.items())}), material {', '.join(mats)}, "
            f"color {', '.join(f'{k} ×{v}' if v > 1 else k for k, v in colors.items())}, together {size}"
            + (f", {helper} helper surface(s) – drawing aids only" if helper else ""))


def _components_md(data):
    """Part tree as in the outliner: per null its meshes (name, triangles, size), surfaces (summarized) and
    stroke objects (lines, painting and what on), generators with their settings. Replaces the long lists per
    surface, line group and mesh - those are in brief.json."""
    here = {h["id"]: h for h in data.get("hierarchy", [])}
    kids = {}
    for key, entries in (("S", data["objects"]), ("F", data["surfaces"]), ("M", data["meshes"])):
        for e in entries:
            kids.setdefault(e.get("parent"), []).append((key, e))
    for h in here.values():
        kids.setdefault(h["parent"], []).append(("H", h))
    lines = {}
    for l in data["lines"]:
        lines.setdefault(l["object"], []).append(l)
    md = ["## Components (hierarchy as in the outliner)",
          "Groups (H#) with what they contain. Per surface, line and line group details: `brief.json`; exact geometry: "
          "`scene.usd`."]
    files = {}
    for m in data["meshes"]:
        files.setdefault(m["file"], []).append(m)
    for f, ms in files.items():
        tris = sum(m.get("triangles", 0) for m in ms)
        md.append(f"- imported file `{f}`: {len(ms)} meshes ({_ranges([m['id'] for m in ms])}), {_count(tris)} "
                  f"triangles" + (" – FILE MISSING" if any(m["missing"] for m in ms) else ""))

    def content(pid, pad):
        entries = kids.get(pid, [])
        ms = [e for k, e in entries if k == "M"]
        if ms:
            md.append(pad + "- meshes: " + "; ".join(
                f"**{m['id']}** `{m['name']}` ({_count(m.get('triangles', 0))} tris, {_size(m.get('bounds'))})"
                for m in ms))
        fs = [e for k, e in entries if k == "F"]
        if fs:
            md.append(pad + "- " + _surfaces_md(fs))
        for s in (e for k, e in entries if k == "S"):
            ls = lines.get(s["id"], [])
            paint = [l for l in ls if l.get("paint")]
            brush = sorted({l["color"] for l in ls if l.get("style") == "brush" and not l.get("paint")})
            on = sorted({l["on"] for l in paint if l.get("on")}, key=lambda x: (x[0], int(x[1:])))
            md.append(pad + f"- **{s['id']}** {s['name']}: {len(ls) - len(paint)} lines"
                      + (f" (brush colors {', '.join(brush)})" if brush else "")
                      + (f", {len(paint)} painted strokes" + (f" on {', '.join(on)}" if on else "") if paint else "")
                      + f", {_size(s.get('bounds'))}")
        for h in (e for k, e in entries if k == "H"):
            tree(h, pad)

    def tree(h, pad):
        what = {"null": "group", "symmetry": "SYMMETRY", "array": "ARRAY"}.get(h["kind"], h["kind"])
        md.append(f"{pad}- **{h['id']}** {h['name']} – {what}")
        inner = pad + "  "
        if "mirror" in h:
            m = h["mirror"]
            md.append(f"{inner}- mirror plane {m['plane']} through {m['origin']}, kept side normal "
                      f"{m['normal_kept_side']}; {m['clip']}. Houdini: {m['houdini']} (baked in scene.usd)")
        if "array" in h:
            a = h["array"]
            desc = {"radial": lambda: f"{a['count']} copies over {a['angle_deg']}° about axis {a['axis']} "
                                      f"through {a['pivot']}",
                    "linear": lambda: f"{a['count']} copies, step {a['step']}",
                    "line": lambda: f"{a['count']} copies along line {a['path']} (up: {a['up_line'] or 'carried'})"}
            md.append(f"{inner}- {desc[a['mode']]()}; the original {a['original']}. Houdini: {a['houdini']}"
                      + (f"; each copy turns {a['spin_deg_per_copy']}° further" if a.get("spin_deg_per_copy") else "")
                      + (f"; random rotate {a['random']['rotate']}, offset {a['random']['offset']}, seed "
                         f"{a['random']['seed']} – exact matrices in brief.json" if a.get("random") else ""))
        if h.get("note"):
            md.append(f"{inner}- {h['note']}")
        content(h["id"], inner)

    content(None, "")
    return md


def _open_points(data, lang="en"):
    """What the tool itself recognizes as open: missing images, sections only with images, strokes that cannot be assigned,
    notes without a target, missing mesh files - better to name than to silently omit. lang "de": for the
    task dialog (there first, so it can be fixed before the export)."""
    out = []
    boards = [(n["id"] + " " + n["title"], n) for n in data["notes"]]
    pn = data.get("project_note") or {}
    if pn.get("board"):
        boards.insert(0, ("Global-Notiz" if lang == "de" else "project note", pn))
    for name, n in boards:
        if n.get("missing"):
            files = ", ".join(f"`{m}`" for m in n["missing"])
            out.append((f"{name}: {len(n['missing'])} Bild(er) fehlen in der Szenendatei ({files})",
                        f"{name}: {len(n['missing'])} picture(s) missing in the scene file, not in this brief "
                        f"({files}) – ask what they showed"))
        absent = [v["file"] for v in n.get("videos") or () if v.get("missing")]
        if absent:
            out.append((f"{name}: Video-Datei nicht gefunden ({', '.join(absent)})",
                        f"{name}: video file(s) not found, not in this brief ({', '.join(absent)}) – only the poster "
                        "is left; ask what they showed"))
        if n.get("uncaptioned"):
            k = len(n["uncaptioned"])
            out.append((f"{name}: {k} Referenzbild(er) ohne Unterschrift",
                        f"{name}: {k} reference picture(s) without a caption – propose captions in your first "
                        "message (see „Captions“), open each in full when you work on its parts, and add it "
                        "to your picture list"))
        secs = n.get("sections") or []
        empty = ", ".join(str(k) for k, sec in enumerate(secs, 1) if not sec["texts"])
        if empty:
            out.append((f"{name}: Abschnitt(e) {empty} ohne Text – nur Bilder und Skizzen",
                        f"{name}: section(s) {empty} have no text – pictures and sketches only, read them from the "
                        "picture"))
        unclear = sum(sec["unclear"] for sec in secs)
        if unclear:
            out.append((f"{name}: {unclear} Strich(e) im Brett keinem Text oder Bild zuzuordnen",
                        f"{name}: {unclear} hand-drawn stroke(s) not clearly connected to a text or image"))
    for n in data["notes"]:
        name = f"{n['id']} {n['title']}"
        if n.get("review_draft"):
            out.append((f"{name}: Review-Entwurf, noch nicht durchgesehen (im Brett „✓ Übernehmen“)",
                        f"{name}: drafted by an AI from a review recording, not yet checked by the artist – treat "
                        "it as likely but ask when it matters"))
        if not n["anchors"]:
            out.append((f"{name}: zeigt auf nichts in der Szene (keine Hinweislinie)",
                        f"{name}: points at nothing in the scene (no leader line)"))
        free = ", ".join(str(k) for k, anchor in enumerate(n["anchors"], 1) if not anchor.get("target"))
        if free:
            out.append((f"{name}: Hinweislinie(n) {free} enden im Leeren (oder auf Ausgeblendetem)",
                        f"{name}: arrow(s) {free} end in empty space (no object hit)"))
        gone = sum(a.get("members_missing", 0) for a in n["anchors"])
        if gone:
            out.append((f"{name}: {gone} Arm(e) der Notizkrake zeigen auf Gelöschtes (im Notizmodus gestrichelt – "
                        "entfernen oder neu ziehen)",
                        f"{name}: {gone} „also meant“ part(s) were deleted in the sketch – ask what they were"))
    missing = [m["id"] for m in data["meshes"] if m["missing"]]
    if missing:
        out.append((f"Meshes {_ranges(missing)}: Datei fehlt", f"imported meshes {_ranges(missing)}: file missing on "
                                                                 "export"))
    return [de if lang == "de" else en for de, en in out]


def scene_text(scene, data):
    """Everything written in the scene (notes, global note, names), lowercase - for the hints in the dialog."""
    vis = data["_vis"]
    parts = [read.project_note(scene).title, *(data.get("project_note") or {}).get("text", [])]
    for n in data["notes"]:
        parts += [n["title"], *n.get("text", [])]
    parts += [o.name for o in vis["nulls"] + vis["meshes"] + vis["surfaces"] + vis["strokes"]]
    return " ".join(str(x) for x in parts if x).lower()


def part_hints(task, text):
    """Hints in the dialog: no goal recognizable."""
    task = task_clean(task)
    text = " ".join((text, task.get("task", ""), task.get("notes", ""))).lower()
    out = []
    if not task.get("task") and not text.strip():
        out.append(i18n.tr("No assignment sentence and no notes – the AI doesn't know the goal"))
    return out


def precheck(scene, data):
    """For the task dialog: open points from the scene (in the language of the interface) and the text for the hints."""
    return {"points": _open_points(data, i18n.LANG), "text": scene_text(scene, data)}


def _later_notes(data):
    """With focus (build brief, package v4): notes whose anchor and "also meant" parts all lie outside the focus
    belong in context.md (notes of later rounds, intent only). Notes without an anchor stay in the brief."""
    fc = data.get("focus")
    if not fc:
        return set()
    fid = set(fc.get("ids") or ())
    out = set()
    for n in data["notes"]:
        ids = set()
        for a in n["anchors"]:
            ids.add((a.get("target") or {}).get("id"))
            for m in a.get("members") or ():
                ids.add(m.get("id"))
                ids.update(m.get("parts") or ())
        if n["anchors"] and not ids & fid:
            out.add(n["id"])
    return out


def _v4_head(has_context, recipe=None):
    """Head of brief.md in a build brief: where the process is – from the recipe (template brief_head)."""
    from . import recipes
    text = (recipe or recipes.default()).render("brief_head", {"has_context": bool(has_context)})
    if text is None:
        text = "This file holds the notes of this round and the scene; the way of working comes with the recipe."
    return [text.rstrip("\n"), "", PRECEDENCE, ""]


# every build brief, whatever the recipe (2026-11-16): Mule's texts in brief.md never overrule the recipe – but the
# artist's own words in the notes are content and stay the artist's words
PRECEDENCE = ("**This file is content:** the scene, the artist's notes and the pictures. Where a reading aid or "
              "procedure in it disagrees with the way of working this brief came with (`CLAUDE.md` and the files it "
              "names, `project.md`), the way of working wins. The artist's own words in the notes are not reading "
              "aids – they stay what the artist asked for.")


def write_markdown(data, views, path, scene_name):
    """Write brief.md (with focus also context.md); returns whether context.md exists."""
    later = _later_notes(data)
    for n in data["notes"]:
        n.pop("later", None)
        if n["id"] in later:
            n["later"] = True
    from . import recipes
    # the way of working is the recipe's – also the reading aid and how open points and later notes are put
    recipe = recipes.get((data.get("task") or {}).get("recipe"))
    core = _v4_head(bool(later), recipe)
    md = [f"# Sketch Brief – {scene_name}", "", *core, *_intro(data, recipe)]
    ctx_head = recipe.render("context_head", {})
    ctx = [f"# Context – notes of later rounds ({scene_name})",
           ctx_head.rstrip(chr(10)) if ctx_head is not None else
           "Read for intent and for how the parts belong together; they are not built in this round.", ""]
    b = data["bounds"]
    md += ["## Overview"]
    if b:
        x, y, z = b["size"]
        md.append(f"- Overall size (all visible geometry, incl. meshes): **{x:.2f} m (X) × {y:.2f} m (Y, up) × "
                  f"{z:.2f} m (Z)**, from {b['min']} to {b['max']}")
    md.append(f"- {len(data['meshes'])} imported meshes, {len(data['surfaces'])} surfaces, {len(data['objects'])} "
              f"stroke objects with {len(data['lines'])} lines, {len(data['notes'])} notes")
    md.append(f"- {len(data['groups'])} connected line groups (G#, listed in brief.json)")
    points = _open_points(data)
    if points:
        ask = recipe.render("open_points", {})
        md += ["", "## Open points the tool noticed", *([ask.rstrip(chr(10))] if ask else []),
               *[f"- {x}" for x in points]]
    if data.get("focus"):
        fc = data["focus"]
        x, y, z = fc["bounds"]["size"]
        md += ["", "## Focus – what to build",
               "The artist selected these parts for this task: "
               + ", ".join(f"**{s['id']}** {s['name']}" for s in fc["selected"])
               + f" ({_ranges_any(fc['ids'])}). **Build only these.** Everything else in the scene is context – fit, "
               "scale, style, connections – not to be rebuilt.",
               f"- focus size: {x:.2f} m (X) × {y:.2f} m (Y) × {z:.2f} m (Z), from {fc['bounds']['min']} to "
               f"{fc['bounds']['max']}",
               "- focus views (highlighted): " + ", ".join(f"`{v}`" for v in views if "focus_" in v)]
    if views:  # live (MCP scene_brief): no rendered files - images are available there via tools
        md += ["", "## Views", *[f"- `{v}`" for v in views if not v.startswith("views/clean/")]]
    if any(v.startswith("views/clean/") for v in views):
        md.append("- the same without labels, caption and scale (for image input or side-by-side comparison): "
                  "`views/clean/*.png`")
    cams = data.get("cameras") or []
    if cams:
        md += ["", "## Hero cameras", ("Standard angles – the artist set none: " if cams[0]["default"] else
                                       "The artist's key angles (screenshots marked as hero camera): ")
               + "use them for look development and image generation and to compare your result from exactly the "
               "same camera. Clean pictures (no labels); the cameras themselves (position, lens, aspect) are in "
               "`scene.usd` under `/sketch/cameras` and in `brief.json`."]
        md += [f"- **{c['name']}**" + (f" (from the board of „{c['from']}“)" if c.get("from") else "")
               + f" `{c['image']}`" + (" – orthographic" if c.get("orthographic_height") else "")
               + (f" · Color-ID `{c['id_image']}`" if c.get("id_image") else "") for c in cams]
        if data.get("id_colors"):
            md += ["", "**Color-ID** (`views/<camera>_ids.png`, same camera and size as the hero picture): every visible "
                   "mesh and surface flat in its own colour, symmetry/array copies in the colour of their original, "
                   "black = nothing or lines only (lines and paint are not in it). No shading, no anti-aliasing – a "
                   "pixel's exact colour value names exactly one part (read the values, e.g. with Python – with many "
                   "parts some colours look alike). Use it to tell which part you see where in the hero picture "
                   "(and in generated look images from that camera). Colour → part → notes that point at it: "
                   "`brief.json` → `id_colors`, per camera `cameras[].id_parts`."]
    md += _approved_md(data.get("approved_pictures"))
    md.append("")
    pn = data.get("project_note") or {}
    if pn.get("text") or pn.get("images") or pn.get("drawings"):
        md += [f"## Project note – {pn['title']} (applies to the whole sketch)"]
        for t in [] if pn.get("sections") else pn["text"]:
            md += ["", "> " + t.replace("\n", "\n> ")]
        md += _board_md(pn)
        md.append("")
    if data["notes"]:
        md += ["## Notes (artist intent)"]
        if later:
            ctx += ["## Notes (artist intent)"]
        keep = md
        for n in data["notes"]:
            md = ctx if n.get("later") else keep
            md.append(f"### {n['id']} – {n['title']}")
            for k, a in enumerate(n["anchors"], 1):
                pic = f" – picture `{a['view']}`" + (" (X-ray)" if a.get("xray") else "") if a.get("view") else ""
                if "line" in a:
                    md.append(f"- ({k}) points at line {a['line']} at {a['at']:.0%} of its length"
                              f"{' (line was deleted)' if a.get('lost') else ''}, part of {_target_md(a.get('target'))}"
                              f"{pic}")
                else:
                    md.append(f"- ({k}) points at {_target_md(a.get('target'))} – point {a['point']}{pic}")
                if a.get("members"):
                    md.append("  - also meant: " + ", ".join(_member_md(m) for m in a["members"])
                              + " – marked by the artist, may be incomplete; similar parts are likely meant too")
            for t in [] if n.get("sections") else n["text"]:
                md += ["", "> " + t.replace("\n", "\n> ")]
            md += _board_md(n)
            md.append("")
        md = keep
    if later:
        md += ["", f"Notes of later rounds ({', '.join(sorted(later, key=lambda x: int(x[1:])))}): `context.md`."]
    if data.get("shots"):
        from . import timing_export
        md += timing_export.markdown(data["shots"])
    md += [""] + _components_md(data)
    md += ["", "## Lines"]
    if len(data["lines"]) > LINE_LIST_MAX:
        md.append(f"({len(data['lines'])} lines – listed in brief.json and scene.usd only)")
    else:
        md.append("id | object | shape | length | start → end | notes")
        md.append("---|---|---|---|---|---")
        tiny = [l["id"] for l in data["lines"] if l.get("tiny")]
        for l in data["lines"]:
            if l.get("tiny"):
                continue
            extra = []
            if l.get("joins"):
                extra.append(f"joins {', '.join(l['joins'])}")
            if l.get("axis"):
                extra.append(f"∥{l['axis']}")
            if l.get("corners"):
                extra.append(f"{l['corners']} corners")
            if l.get("plane_normal"):
                extra.append(f"planar n={l['plane_normal']}")
            if l.get("style") == "brush":
                extra.append(f"brush stroke {l['color']}")
            if l.get("paint"):
                extra.append(f"painted{' on ' + l['on'] if l.get('on') else ''} (not a construction line, "
                             f"order {l['paint_order']})")
            md.append(f"{l['id']} | {l['object']} | {l['shape']} | {l['length']} | {l['start']} → {l['end']} | {', '.join(extra)}")
        if tiny:
            md.append(f"({len(tiny)} tiny lines left out – shorter than {max(TINY * data['_size'], 1e-3):.3g} m: "
                      f"{', '.join(tiny)})")
    if data["planes"]:
        md += ["", "## Helper planes (drawing aids)"]
        md += [f"- {p['name']}: origin {p['origin']}, normal {p['normal']}, size {p['size']}" for p in data["planes"]]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")
    cpath = os.path.join(os.path.dirname(path), "context.md")
    if later:
        with open(cpath, "w", encoding="utf-8") as fh:
            fh.write("\n".join(ctx) + "\n")
    elif os.path.isfile(cpath):
        os.remove(cpath)
    return bool(later)


# --- Note boards in sections ------------------------------------------------------------------

SECTION_TEXT_PX = 14  # excerpts so large that the smallest text in them is at least this high (pixels)
SECTION_MAX = 2400  # longest side of an excerpt (pixels)


def _board_sections(scene, board, key, folder):
    """Board into sections (board_links.sections: backdrops, otherwise by proximity): per section a readable image, title
    of the backdrop, texts in reading order, images and the arrows (label or image -> spot, numbered P#
    as in the image). Markings and strokes that cannot be assigned are only counted - better unclear than wrong;
    the image shows them."""
    from PySide6.QtWidgets import QGraphicsScene

    from . import board_links
    from .note_board import TEXT_PX, ImageItem, TextBlock, _populate, render_region

    def end(item):
        if isinstance(item, TextBlock):
            return {"text": item.toPlainText().strip().split("\n")[0].strip()}
        if isinstance(item, ImageItem):
            return {"image": f"notes/{item.file}", "screenshot": bool(item.view)}
        return None

    g = QGraphicsScene()
    _populate(g, scene, board)
    out, num = [], 0
    for k, sec in enumerate(board_links.sections(g), 1):
        texts = [i for i in sec["items"] if isinstance(i, TextBlock)]
        arrows, badges, marks, unclear = [], [], 0, 0
        for _, link in sec["links"]:
            if link["kind"] in ("link", "image"):
                num += 1
                arrow = {"id": f"P{num}", "from": end(link["source"]), "to": end(link["target"])}
                if link["uv"] is not None:
                    arrow["at"] = [round(link["uv"][0], 2), round(link["uv"][1], 2)]
                arrows.append(arrow)
                badges.append((link["tip"], arrow["id"]))
            elif link["kind"] == "mark":
                marks += 1
            else:
                unclear += 1
        rect = sec["rect"].adjusted(-24, -24, 24, 24)
        small = min((t.scale() for t in texts), default=1.0)
        scale = min(max(SECTION_TEXT_PX / (TEXT_PX * small), 0.6), 2.0,
                    SECTION_MAX / max(rect.width(), rect.height()))
        path = f"notes/board_{key}_{k}.png"
        render_region(g, rect, scale, badges).save(os.path.join(folder, path))
        out.append({"image": path, "title": sec["title"], "texts": [t.toPlainText() for t in texts],
                    "images": [f"notes/{i.file}" for i in sec["items"] if isinstance(i, ImageItem)],
                    "arrows": arrows, "marks": marks, "unclear": unclear})
    g.clear()
    return out


# --- Export ---------------------------------------------------------------------------------------------

def _export_videos(scene, folder):
    """Videos of the boards into videos/ (files of the same size already there not again), one overview image each; files
    of earlier exports that no longer occur are removed. The AI reads the images from them only on request."""
    import shutil
    from PySide6.QtWidgets import QApplication

    from . import video
    target, written, keep = os.path.join(folder, video.FOLDER), [], set()
    for path, name in video_names(scene).items():
        if not os.path.isfile(path):
            continue
        os.makedirs(target, exist_ok=True)
        dest = os.path.join(target, name)
        if not os.path.exists(dest) or os.path.getsize(dest) != os.path.getsize(path):
            shutil.copy2(path, dest)
        keep.add(name)
        written.append(f"{video.FOLDER}/{name}")
        sheet = video.overview(path) if QApplication.instance() is not None and video.available() else None
        if sheet is not None:
            name = os.path.splitext(name)[0] + "_overview.jpg"
            sheet.save(os.path.join(target, name), "JPG", 85)
            keep.add(name)
            written.append(f"{video.FOLDER}/{name}")
    if os.path.isdir(target):
        for name in set(os.listdir(target)) - keep:
            os.remove(os.path.join(target, name))
    return written


# MCP tools for the AI in the brief folder: the entries from the repo (.mcp.json for Claude Code, .codex/config.toml
# for Codex) - a session in the brief folder has the same tools, without repo and project memory (blind test)
TOOL_CONFIG_DIR = paths.tool_config_dir()
SKETCH_MCP_URL = "http://127.0.0.1:8770/mcp"  # = mcp_server.PORT


def _toml_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{_toml_key(k)} = {_toml_value(x)}" for k, x in v.items()) + " }"
    return json.dumps(str(v), ensure_ascii=False)


def _toml_key(k):
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k, ensure_ascii=False)


def _toml_dump(data, prefix=()):
    """Small TOML writer: values first, sub-tables as [a.b] (enough for config.toml)."""
    lines = [f"{_toml_key(k)} = {_toml_value(v)}" for k, v in data.items() if not isinstance(v, dict)]
    for k, v in data.items():
        if isinstance(v, dict):
            path = prefix + (k,)
            if any(not isinstance(x, dict) for x in v.values()) or not v:
                lines += ["", "[" + ".".join(_toml_key(p) for p in path) + "]"]
            lines += _toml_dump(v, path)
    return lines


def write_tool_config(folder, source=None):
    """MCP entries into the brief folder: .mcp.json and .codex/config.toml with the servers from source (repo); the
    Mule server always. What is already there stays - only these servers are set. Returns the files."""
    import tomllib
    source = source or TOOL_CONFIG_DIR

    def read_json(path):
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def read_toml(path):
        try:
            with open(path, "rb") as fh:
                return tomllib.load(fh)
        except (OSError, ValueError):
            return {}

    claude = dict(read_json(os.path.join(source, ".mcp.json")).get("mcpServers") or {})
    claude.setdefault("sketch_machine", {"type": "http", "url": SKETCH_MCP_URL})
    codex = dict(read_toml(os.path.join(source, ".codex", "config.toml")).get("mcp_servers") or {})
    codex.setdefault("sketch_machine", {"url": SKETCH_MCP_URL})
    path = os.path.join(folder, ".mcp.json")
    data = read_json(path)
    data.setdefault("mcpServers", {}).update(claude)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.makedirs(os.path.join(folder, ".codex"), exist_ok=True)
    path = os.path.join(folder, ".codex", "config.toml")
    data = read_toml(path)
    data.setdefault("mcp_servers", {}).update(codex)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(_toml_dump(data)).lstrip("\n") + "\n")
    return [".mcp.json", ".codex/config.toml"]


EXPORT_DIRS = ("views", "notes", "shots")  # written only by the export - emptied beforehand (gen/ etc. stay)


def _clear_old_export(folder):
    """Old export in the same folder: remove its images so that nothing outdated stays behind (a note image or a
    hero camera that no longer exists). Only if a brief really lies there; gen/ (generated look images)
    and everything else stay."""
    import shutil
    if not any(os.path.isfile(os.path.join(folder, f)) for f in ("brief.md", "brief.json")):
        return
    for sub in EXPORT_DIRS:
        shutil.rmtree(os.path.join(folder, sub), ignore_errors=True)


APPROVED_DIR = "image/approved"  # what the artist picked in an image brief (recipe Mule Image)


def approved_pictures(folder, cameras=()):
    """Look pictures the artist approved in this brief folder: [{"image", "camera"?, "sketch"?}] – with the hero
    camera they were made from where the file name says it."""
    d = os.path.join(folder, *APPROVED_DIR.split("/"))
    if not os.path.isdir(d):
        return []
    by_key = {}
    for c in cameras or ():
        by_key[c["id"]] = by_key[c["id"].removeprefix("hero_")] = c
    out = []
    for f in sorted(os.listdir(d), key=str.casefold):
        stem, ext = os.path.splitext(f)
        if ext.lower() not in (".png", ".jpg", ".jpeg", ".webp") or not os.path.isfile(os.path.join(d, f)):
            continue
        cam = by_key.get(stem.lower())
        out.append({"image": f"{APPROVED_DIR}/{f}", **({"camera": cam["name"], "sketch": cam["image"]} if cam else {})})
    return out


def _approved_md(pics):
    if not pics:
        return []
    return ["", f"## Approved look pictures ({len(pics)})",
            "Made from this sketch and picked by the artist in the picture step before. They answer **how it looks and "
            "is made**: materials, construction, density of detail, atmosphere. **Position, size and outline come from "
            "the sketch**, never from these pictures; a form that is only in a picture is the image model's idea. The "
            "artist's words in the task and the notes stand above them. Other generated pictures in this folder are "
            "not approved.",
            *[f"- `{p['image']}`" + (f" – camera „{p['camera']}“, same view of the sketch: `{p['sketch']}`"
                                     if p.get("camera") else "") for p in pics]]


def export(scene, viewport, folder, scene_name="sketch", focus=None, data=None, review_round=False, switch=False,
           saved=None):
    """Write the Sketch Brief into folder; returns the list of written files. focus: ids of the selected
    objects - the brief names them as what is to be built (the rest is context). data: analysis already done
    (task dialog) - reused without focus, the task is read anew. review_round: folder is a
    review round (review_round.py) - only review.md (what is new) and the current state, no brief.md, no package.
    switch: the brief in folder changes its type (recipe) on purpose, also when a run has begun.
    saved (a list) gets the recipe files that had been changed in this brief and were put aside (work/_kept)."""
    os.makedirs(folder, exist_ok=True)
    _clear_old_export(folder)
    if data is None or focus:
        data = analyse(scene, focus=focus)
    else:
        data.pop("task", None)
        task = task_clean(read.brief(scene.core)[0])
        if task:
            data["task"] = task
    if not review_round:
        # a run in progress keeps its recipe (brief_v4.install leaves its files alone): brief.md and project.md are
        # then written with that recipe's texts too, never another one's – e.g. Mule Default into a running Legacy run
        from . import brief_v4, recipes
        from . import review_round as rr
        (data.get("task") or {}).pop("based_on", None)  # a brief of its own – nothing it builds on
        data.pop("rounds_before", None)
        if rr.rounds(folder):  # rounds of an earlier export here: the next one compares with this brief, not with them
            data["rounds_before"] = rr.rounds(folder)[-1][0]
        own = None if switch else brief_v4.recipe_of(folder)
        if own is not None and brief_v4.running(folder, own) and \
                own.id != recipes.get((data.get("task") or {}).get("recipe")).id:
            data["task"] = {**(data.get("task") or {}), "recipe": own.id}
    written = []
    views = render_views(viewport, data, os.path.join(folder, "views")) if viewport is not None else []
    if viewport is not None and data.get("focus"):
        views += render_views(viewport, data, os.path.join(folder, "views"), focus=True)
    written += views
    if viewport is not None:
        written += render_anchor_views(viewport, data, os.path.join(folder, "views"))
        written += render_heroes(viewport, data, os.path.join(folder, "views"))
    note_dir = os.path.join(folder, "notes")
    for n in _notes(scene):
        for item in n.board.get("items", []):
            if item.get("kind") == "image":
                blob = read.board_image(scene, item["file"])
                if blob is not None:
                    os.makedirs(note_dir, exist_ok=True)
                    with open(os.path.join(note_dir, item["file"]), "wb") as fh:
                        fh.write(blob)
                    written.append(f"notes/{item['file']}")
    written += _export_videos(scene, folder)
    from . import timing_export
    if timing_export.has_timing(scene):  # Shots (prototype): cameras, shot notes, flipbook drawings, images
        images, files = timing_export.render_images(scene, viewport, folder)
        boards, more = timing_export.render_boards(scene, folder)
        written += files + more
        data["shots"] = timing_export.brief_data(scene, read.shots(scene).interp, images, boards)
    else:
        data.pop("shots", None)
    # whole boards as an image (painting over the images is only seen this way by the AI) - needs a running Qt application
    from PySide6.QtWidgets import QApplication
    qt = QApplication.instance() is not None
    if qt:
        from .note_board import render_board
    keys = list(data["_maps"]["nid"].values()) + ["project"]
    for n, entry, key in zip(_notes(scene), data["notes"] + [data["project_note"]], keys):
        img = render_board(scene, n.board) if entry.get("board") and qt else None
        if img is None:
            entry["board"] = None
            continue
        os.makedirs(note_dir, exist_ok=True)
        img.save(os.path.join(folder, entry["board"]))
        written.append(entry["board"])
        entry["sections"] = _board_sections(scene, n.board, key, folder)
        written += [sec["image"] for sec in entry["sections"]]
    write_usd(scene, data, os.path.join(folder, "scene.usd"))
    if review_round:  # feedback for the running run: no new brief, no rules
        from . import review_round as rr
        public = {k: v for k, v in data.items() if not k.startswith("_")}
        with open(os.path.join(folder, "brief.json"), "w", encoding="utf-8") as fh:
            json.dump(public, fh, indent=1, ensure_ascii=False)
        return [rr.write(public, folder, scene_name), "brief.json", "scene.usd"] + written
    data["approved_pictures"] = approved_pictures(folder, data.get("cameras"))
    if not data["approved_pictures"]:
        del data["approved_pictures"]
    has_context = write_markdown(data, views, os.path.join(folder, "brief.md"), scene_name)
    data.pop("_notice", None)
    # the way of working (recipe: rules, roles, hooks, tools …)
    from . import brief_v4, recipes
    wanted = (data.get("task") or {}).get("recipe")
    recipe = recipes.get(wanted)
    brief_v4.remove_old_core(folder)
    files, notice = brief_v4.install(folder, scene_name, recipe, switch, saved)
    if wanted and recipe.id != wanted:  # said, never silent (the app asks before; MCP exports read it here)
        notice = (notice + " " if notice else "") + (f"The recipe „{wanted}“ is not installed or not usable – "
                                                     "the brief was made with Mule Default.")
    project = brief_v4.write_project(data, scene_name, folder, has_context, recipe)
    written += files + ([project] if project else [])
    if has_context:
        written.append("context.md")
    if notice:
        data["_notice"] = notice
    clarified = read.brief(scene.core)[1]
    if clarified.get("summary") or clarified.get("answers"):  # what was clarified with the AI (MCP) still applies
        from . import brief_ai
        brief_ai.write_clarified(folder, clarified.get("summary", ""), [(a["question"], a["answer"])
                                                                      for a in clarified.get("answers", [])],
                                 json_too=False, history=[(a["question"], a["answer"])
                                                          for a in clarified.get("history", [])])
        data["clarified"] = clarified
    public = {k: v for k, v in data.items() if not k.startswith("_")}
    with open(os.path.join(folder, "brief.json"), "w", encoding="utf-8") as fh:
        json.dump(public, fh, indent=1, ensure_ascii=False)
    return ["brief.md", "brief.json", "scene.usd"] + written + write_tool_config(folder)
