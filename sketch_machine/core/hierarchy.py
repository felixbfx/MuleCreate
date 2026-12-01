"""Name, visibility, place in the hierarchy and settings – what the outliner writes (rename, eye, reparent,
material, binding level, color of a null, panel values), plus hide/isolate (H, Shift+H, Alt+H).

Pure functions on the core scene: each writes through Scene.write and says whether it changed anything; the caller
closes the undo step (Scene.step). An id is an object or a surface (surfaces belong to their line object: their record
is replaced – renaming or hiding one recomputes no shape, model.same_inputs)."""
from dataclasses import replace

import numpy as np

from . import read, model
from .read import find
from .model import _same_tree

REPARENTABLE = ("lines", "null", "mesh")  # kinds with a place in the hierarchy (planes and notes do not)


def _with_surface(core, o, new):
    core.write(o.id, surfaces=tuple(new if f.id == new.id else f for f in o.surfaces))


def renamed(core, id, name):
    """New name of an object or a surface. Fixed drawing planes and flipbook drawings keep their names; an empty name
    changes nothing. -> changed?"""
    hit = find(core, id)
    name = (name or "").strip()
    if hit is None or not name:
        return False
    o, fl = hit
    if fl is not None:
        if fl.name == name:
            return False
        _with_surface(core, o, replace(fl, name=name))
        return True
    if o.name == name or (o.kind == "plane" and o.settings.get("preset")) or o.kind not in REPARENTABLE + ("plane",):
        return False
    core.write(o.id, name=name)
    return True


def visible_set(core, id, visible):
    """Eye: show/hide an object (a null counts for everything below it) or a surface. -> changed?"""
    hit = find(core, id)
    if hit is None:
        return False
    o, fl = hit
    visible = bool(visible)
    if fl is not None:
        if (not fl.settings.get("hidden")) == visible:
            return False
        e = {k: v for k, v in fl.settings.items() if k != "hidden"}
        _with_surface(core, o, replace(fl, settings=e if visible else dict(e, hidden=True)))
        return True
    if bool(o.visible) == visible or (o.kind == "plane" and o.settings.get("preset")):
        return False
    core.write(o.id, visible=visible)
    return True


def paint_visible_set(core, oid, visible):
    """Eye on the "painting" row: show/hide the paint layer of a line object. -> changed?"""
    o = core.objects.get(oid)
    if o is None or o.kind != "lines" or (not o.settings.get("paint_hidden")) == bool(visible):
        return False
    e = {k: v for k, v in o.settings.items() if k != "paint_hidden"}
    core.write(oid, settings=e if visible else dict(e, paint_hidden=True))
    return True


def reparented(core, ids, parent):
    """Reparent objects under the null parent (None: top level). The transform stays (it is stored in the world, not
    relative to the group). Not reparentable: surfaces (they belong to their object), planes and notes, flipbook
    drawings, a null under itself or anything below it. -> ids of the reparented objects."""
    if parent is not None and (getattr(core.objects.get(parent), "kind", None) != "null"
                               or core.objects[parent].settings.get("kind") == "instance"):
        return []  # (an instance has no children: it shows its source)
    out = set()
    if parent is not None:  # what is above the target cannot go below it (no cycle)
        n = core.objects[parent]
        while n is not None:
            out.add(n.id)
            n = core.objects.get(n.parent) if n.parent is not None else None
    gone = []
    for i in dict.fromkeys(ids):
        o = core.objects.get(i)
        if o is None or o.kind not in REPARENTABLE or i in out or o.parent == parent \
                or (o.kind == "lines" and o.settings.get("flipbook") is not None):
            continue
        core.write(i, parent=parent)
        gone.append(i)
    return gone


def write_brief(core, task=None, clarified=None):
    """Write the task (brief dialog) and/or clarified answers (AI via MCP) of the Sketch Brief: into the one object of
    kind "brief" (created if there is none yet). No undo step (model.WITHOUT_UNDO). It is read with read.brief."""
    b = next((o for o in core.objects.values() if o.kind == "brief"), None)
    e = dict(b.settings) if b is not None else {}
    if task is not None:
        e["task"] = task
    if clarified is not None:
        e["clarified"] = clarified
    core.write(b.id if b is not None else core.new_id(), kind="brief", settings=e)
# ------------------------------------------------------------------------------------------------ Hiding (H, Shift+H, Alt+H)

def _with_lines_data(core, oid, lids, fn):
    """Lines of object oid with new data (fn(data) -> data or None: stays) – one write. -> count."""
    o = core.objects.get(oid)
    if o is None or o.kind != "lines":
        return 0
    lids, new, n = set(lids), [], 0
    for ln in o.geo.lines:
        d = fn(ln.data) if ln.id in lids else None
        if d is not None and not _same_tree(d, ln.data):
            ln = replace(ln, data=d)
            n += 1
        new.append(ln)
    if n:
        core.write(oid, geo=replace(o.geo, lines=tuple(new)))
    return n


def _line_hidden(hidden):
    def fn(d):
        rest = {k: v for k, v in d.items() if k != "hidden"}
        return dict(rest, hidden=True) if hidden else rest
    return fn


def hidden_set(core, ids, lines=None):
    """H: hide the objects and surfaces ids, plus single lines ({object id: [line id]}; in edit mode).
    Fixed drawing planes stay. -> (count of objects/surfaces, count of lines)"""
    n = sum(visible_set(core, k, False) for k in dict.fromkeys(ids))
    m = sum(_with_lines_data(core, oid, lids, _line_hidden(True)) for oid, lids in (lines or {}).items())
    return n, m


def isolated(core, ids, lines=None):
    """Shift+H: show only the selection – hide everything else. ids: selected objects and surfaces; lines:
    {object id: [line id]} selected lines. Stays visible: what is selected, everything below a selected null, the
    nulls above anything that stays (else their eye would hide it). An object is an island: a selected line object
    keeps its surfaces and lines. A selected surface keeps its object visible; the object's other surfaces and its
    lines (except selected ones) are hidden – the surface is what shows. Selected lines keep their object visible;
    its other lines are hidden. Fixed drawing planes and notes stay as they are. -> True if there was something to
    isolate."""
    lines = {oid: set(l) for oid, l in (lines or {}).items() if l}
    whole, surfaces = set(), {}  # objects that stay whole; object -> surfaces that stay
    for k in ids:
        hit = find(core, k)
        if hit is None:
            continue
        o, fl = hit
        if fl is not None:
            surfaces.setdefault(o.id, set()).add(fl.id)
        else:
            whole.add(o.id)
            whole.update(core.below(o.id))
    part = set(surfaces) | set(lines)
    if not whole and not part:
        return False
    stays = whole | part
    for oid in list(stays):  # the nulls above
        n = core.objects[oid]
        while n.parent is not None and n.parent in core.objects:
            n = core.objects[n.parent]
            stays.add(n.id)
    for o in list(core.objects.values()):
        if o.kind in ("scene", "brief", "note") or (o.kind == "plane" and o.settings.get("preset")):
            continue
        if o.id not in stays:
            visible_set(core, o.id, False)
            continue
        if o.id in whole or o.kind != "lines":
            continue
        fl_stays = surfaces.get(o.id, set())
        for fl in o.surfaces:
            if fl.id not in fl_stays:
                visible_set(core, fl.id, False)
        lin_stays = lines.get(o.id, set())
        _with_lines_data(core, o.id, [ln.id for ln in o.geo.lines if ln.id not in lin_stays], _line_hidden(True))
    return True


def all_shown(core):
    """Alt+H: show everything again – objects (fixed planes too), surfaces, single lines. The paint layer stays as it
    is (it has its own eye). -> (count of objects/surfaces, count of lines)"""
    n = m = 0
    for o in list(core.objects.values()):
        if o.kind in ("scene", "brief"):
            continue
        if not o.visible:
            core.write(o.id, visible=True)
            n += 1
        if o.kind != "lines":
            continue
        for fl in o.surfaces:
            n += visible_set(core, fl.id, True)
        o = core.objects[o.id]
        m += _with_lines_data(core, o.id, [ln.id for ln in o.geo.lines if ln.data.get("hidden")],
                               _line_hidden(False))
    return n, m


# ------------------------------------------------------------------------------------------------ Settings

# Which setting lives on which kind (in the core as the file carries it): the binding level for the brief is called
# "binding" on a surface, "binding" on nulls and meshes; the color bar of a null is "color".
BINDING = {"surface": "binding", "null": "binding", "mesh": "binding"}


def settings_set(core, id, **values):
    """Set settings of an object or a surface (None: remove the entry) – replaces only the settings, nothing else.
    Recomputes no shape, unless a kind reads the value (model.same_inputs: resolution of the fill surface).
    -> changed?"""
    hit = find(core, id)
    if hit is None:
        return False
    o, fl = hit
    old = (fl if fl is not None else o).settings
    e = {k: v for k, v in old.items() if k not in values}
    e.update({k: v for k, v in values.items() if v is not None})
    if fl is None:
        return core.write(o.id, settings=e).settings is not old
    new = replace(fl, settings=e)
    if _same_tree(new.settings, fl.settings):
        return False
    _with_surface(core, o, new)
    return True


def material_set(core, ids, material):
    """Material of the surfaces ids (helper surfaces have none). -> ids of the changed surfaces."""
    out = []
    for k in dict.fromkeys(ids):
        hit = find(core, k)
        if hit is not None and hit[1] is not None and not model.helper_surface(hit[1]) \
                and settings_set(core, k, material=material):
            out.append(k)
    return out


def binding_set(core, ids, level):
    """Binding level for the brief (None: inherits from the job or from the null above) on meshes, nulls and surfaces
    (without helper surfaces); changes nothing about the look. -> ids of the changed ones."""
    out = []
    for k in dict.fromkeys(ids):
        hit = find(core, k)
        if hit is None:
            continue
        o, fl = hit
        kind = "surface" if fl is not None else o.kind
        if kind not in BINDING or (fl is not None and model.helper_surface(fl)):
            continue
        if settings_set(core, k, **{BINDING[kind]: level}):
            out.append(k)
    return out


def null_color_set(core, ids, rgb):
    """Color bar of the nulls ids (None: none, as above). -> ids of the changed ones."""
    rgb = tuple(int(x) for x in rgb) if rgb else None
    return [k for k in dict.fromkeys(ids) if getattr(core.objects.get(k), "kind", None) == "null"
            and settings_set(core, k, color=rgb)]


def null_value_set(core, nid, key, value):
    """A setting of a generator (symmetry, array, instance) under "params". -> changed?"""
    o = core.objects.get(nid)
    if o is None or o.kind != "null":
        return False
    params = dict(o.settings.get("params") or {})
    params[key] = value
    return settings_set(core, nid, params=params)


# ------------------------------------------------------------------------------------------------ Groups (nulls)

def unique_name(core, basis, kind):
    """basis, or basis_1, basis_2 … – the first name that no object of this kind carries."""
    assign = {o.name for o in core.objects.values() if o.kind == kind}
    name, n = basis, 0
    while name in assign:
        n += 1
        name = f"{basis}_{n}"
    return name


def tree_selection(core, ids):
    """The selected objects that have a place in the hierarchy – a selected surface counts as its line object (it
    belongs to it) –, without those whose null is selected too, and without flipbook drawings.
    -> ids in selection order."""
    out = []
    for k in ids:
        hit = find(core, k)
        if hit is None:
            continue
        o = hit[0]
        if o.kind in REPARENTABLE and not (o.kind == "lines" and o.settings.get("flipbook") is not None) and o.id not in out:
            out.append(o.id)
    selected = set(out)
    return [i for i in out if not any(n.id in selected for n in _over(core, i))]


def _over(core, oid):
    out, n = [], core.objects.get(oid)
    while n is not None and n.parent is not None and n.parent in core.objects and len(out) < len(core.objects):
        n = core.objects[n.parent]
        out.append(n)
    return out


def shared_parent(core, ids):
    """The null that holds all ids – only if it is the same for all, else None."""
    parent = {core.objects[i].parent for i in ids if i in core.objects}
    return parent.pop() if len(parent) == 1 else None


def box(core, ids):
    """(lo, hi) in the world around the points of the line objects and the nets of the meshes under ids (including
    everything under a null) – or None. A mesh whose file is missing counts with the origin of its transform."""
    pts = []
    for i in dict.fromkeys(j for k in ids for j in [k] + core.below(k)):
        o = core.objects.get(i)
        if o is None:
            continue
        if o.kind == "lines" and len(o.geo.P):
            w = o.world()
            pts += [w.min(axis=0), w.max(axis=0)]
        elif o.kind == "mesh":
            pts += [o.transform.t] if read.mesh_missing(o) else list(read.mesh_frame(o))
    if not pts:
        return None
    return np.min(pts, axis=0), np.max(pts, axis=0)


PLANES = {"zy": 0, "xz": 1, "xy": 2}  # Mirror plane of a symmetry -> axis of the null that is its normal (generators)


def mirror_side(core, transform, plane, ids):
    """Kept side of a new symmetry: the one its children lie on (on average) -> 1 or -1."""
    n = transform.a[:, PLANES.get(plane, 0)]
    n = n / max(float(np.linalg.norm(n)), 1e-12)
    pts = [core.objects[i].world() for k in ids for i in [k] + core.below(k)
           if core.objects[i].kind == "lines" and len(core.objects[i].geo.P)]
    if not pts:
        return 1
    return 1 if float(np.mean((np.vstack(pts) - transform.t) @ n)) >= 0 else -1


def null_created(core, nid, kind, name, transform, parent=None, children=(), params=None):
    """New null (kind: null, symmetry, array, instance) with this transform in the null parent; the objects children
    go below it (reparented). params: settings of the generator. -> ids of the reparented children."""
    settings = {"kind": kind}
    if params:
        settings["params"] = dict(params)
    core.write(nid, kind="null", name=name, parent=parent, transform=transform, settings=settings)
    return reparented(core, children, nid)


def dissolved(core, nids):
    """Dissolve nulls (Shift+G): what is below moves up one level and stays where and as it is (the transform is
    stored in the world). Instances are not groups and are not dissolved. -> ids of the children."""
    children = []
    for nid in dict.fromkeys(nids):
        n = core.objects.get(nid)
        if n is None or n.kind != "null" or n.settings.get("kind") == "instance":
            continue
        for o in [o for o in core.objects.values() if o.parent == nid]:
            core.write(o.id, parent=n.parent)
            children.append(o.id)
        core.remove(nid)
    return children


# ------------------------------------------------------------------------------------------------ Color

def tint_set(core, fids, rgb):
    """Tint surfaces (rgb) or back to their material (None); helper surfaces have none. -> changed ones."""
    rgb = tuple(float(x) for x in rgb) if rgb is not None else None
    return [k for k in dict.fromkeys(fids) if (hit := find(core, k)) is not None and hit[1] is not None
            and not model.helper_surface(hit[1]) and settings_set(core, k, tint=rgb)]


def lines_tinted(core, lines, rgb=None, style=None):
    """Recolor lines ({object id: [line id]}) (rgb, brush lines only) or convert them (style "brush" with color rgb,
    "pencil" without color). Shape, connections and width stay. -> count of changed lines."""
    def fn(d):
        old = d.get("style", "pencil")
        if style is None:
            return dict(d, color=tuple(float(x) for x in rgb)) if old == "brush" else None
        if old == style:
            return None
        rest = {k: v for k, v in d.items() if k not in ("style", "color")}
        return dict(rest, style="brush", color=tuple(float(x) for x in rgb)) if style == "brush" else rest
    return sum(_with_lines_data(core, oid, lids, fn) for oid, lids in lines.items())


# ------------------------------------------------------------------------------------------------ Line width

def widths_scaled(core, targets, factor, at_most):
    """Scale stroke widths: targets = [(object id, id of a line or paint stroke, mask of its positions)].
    Ratios within a line stay; no width becomes larger in the world than at_most. Shape and connections stay, no
    surface recomputes: a changed part is the same part with other widths (with_width) - its points and everything
    derived from them stay, the display uploads only the widths. Per object one pass in arrays over all its parts.
    -> count of changed lines and paint strokes."""
    je = {}
    for oid, tid, mask in targets:
        je.setdefault(oid, {})[tid] = mask
    n = 0
    for oid, masks in je.items():
        o = core.objects.get(oid)
        if o is None or o.kind != "lines":
            continue
        bottom, top = 1e-4 / o.transform.size, max(float(at_most), 1e-4) / o.transform.size
        parts = [p for p in (*o.geo.lines, *o.paint) if p.id in masks and len(masks[p.id]) == len(p.width)]
        if not parts:
            continue
        old = np.concatenate([p.width for p in parts])
        mask = np.concatenate([np.asarray(masks[p.id], bool) for p in parts])
        width = np.where(mask, np.clip(old * factor, bottom, top), old)
        ends = np.cumsum([len(p.width) for p in parts])
        starts = ends - np.array([len(p.width) for p in parts])
        other = np.add.reduceat(width != old, starts) > 0 if len(old) else np.zeros(len(parts), bool)
        new = {p.id: model.with_width(p, width[a:e]) for p, a, e, x in zip(parts, starts, ends, other) if x}
        if not new:
            continue
        written = {}
        if any(ln.id in new for ln in o.geo.lines):
            written["geo"] = replace(o.geo, lines=o.geo.lines.with_widths(tuple(new.get(ln.id, ln) for ln in o.geo.lines)))
        if any(s.id in new for s in o.paint):
            written["paint"] = tuple(new.get(s.id, s) for s in o.paint)
        core.write(oid, **written)
        n += len(new)
    return n
