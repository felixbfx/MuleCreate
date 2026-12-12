"""Clipboard in the core format (wave 3c): copy, paste, duplicate - also between two Mule windows.

A clipboard holds records of the core as they were when copying (the parts of an object are immutable -
a clipboard remembers the parts, not the object that Scene.write keeps writing later):
  - whole objects (line objects with surfaces and paint layer, nulls with everything below, meshes, own planes);
  - parts of line objects: selected lines and selected surfaces - a surface comes with everything that describes it
    (border, outline, cuts, lines and painting on it), so that the copy is again a whole surface.
On pasting, every identifier of the block goes through the same translation (Translation): whatever came along or
is merely named gets a new identifier (Scene.new_id); a reference outward (parent, source of an instance, path of an
array, plane under a line) points to the copy, otherwise - only in the same window - to the target if it is the
right one there, otherwise to nothing. A copy is never connected to the original (own points, object islands).

Between two windows: the same clipboard as bytes (block format of the file, scenefile.pack) - no detour via the old
model (Scene.to_dict) any more. Paths of the meshes are absolute there.
"""
import os
import uuid
from dataclasses import replace

import numpy as np

from . import model
from . import curve_surface as kf
from . import tool as wz
from .model import PARTS, Object

WINDOW = uuid.uuid4().hex  # this Mule window: its own clipboard does not come back via the system clipboard
MIME = "application/x-mule-core"
OLD_MIMES = ("application/x-mule-kern",)  # up to core version 3 (format "mule-ablage")
FORMAT, VERSION = "mule-clipboard", 2  # version 2: the objects in core version 4


class Foreign(ValueError):
    """The system clipboard holds a copy of a Mule of another version: it is not pasted (never read wrongly) - the
    message is for the artist."""

    def __init__(self):
        from ..i18n import tr
        super().__init__(tr("Paste: the clipboard comes from another Mule version and cannot be pasted here."))


class Clipboard:
    def __init__(self, objects=(), parts=(), tree=frozenset(), window=WINDOW):
        self.objects = list(objects)  # [{part: value} including "id"] of whole objects, in scene order
        self.parts = list(parts)  # [{part: value} including "id" (of the source object)]: only the copied lines/surfaces
        self.tree = frozenset(tree)  # identifiers of the objects that came along under a copied null
        self.window = window

    @property
    def empty(self):
        return not self.objects and not self.parts


def _snapshot(o, **replacement):
    d = dict(zip(PARTS, o.parts()))
    d.update(replacement)
    d["id"] = o.id
    return d


def _absolute(settings, basis):
    if settings.get("path") and basis is not None:
        return dict(settings, path=os.path.normpath(os.path.join(basis, settings["path"])).replace("\\", "/"))
    return settings


def _own(settings):
    """A copy of a part of the live review (live.py) is a mesh like any other: newer versions go to the original."""
    if "live" in settings or "live_root" in settings or "live_fixed" in settings:  # (a copy of a fixed part is no fixed part)
        settings = {("live_copy" if k == "live" else k): v for k, v in settings.items()
                    if k not in ("live_root", "live_fixed", "live_version", "live_folder")}
    return settings


def copied(core, ids, lines=None, basis=None):
    """What is selected -> clipboard. ids: selected objects and surfaces; lines: {object id: [line id]}. A null
    comes with everything below it, a line object with its surfaces and its painting (they belong to it). basis: folder
    of the scene (paths of the meshes become absolute). Fixed drawing planes, notes, scene and brief are not copied."""
    from . import read
    whole, tree, surfaces = [], set(), {}
    for k in dict.fromkeys(ids):
        hit = read.find(core, k)
        if hit is None:
            continue
        o, fl = hit
        if fl is not None:
            surfaces.setdefault(o.id, []).append(fl)
            continue
        if o.kind in ("scene", "brief", "note") or (o.kind == "plane" and o.settings.get("preset")):
            continue
        whole.append(o.id)
        if o.kind == "null":
            under = core.below(o.id)
            tree.update(under)
            whole += under
    whole = [i for i in core.objects if i in set(whole)]  # (scene order)
    objects = [_snapshot(core.objects[i], settings=_own(_absolute(core.objects[i].settings, basis))) for i in whole]
    parts = []
    for oid in dict.fromkeys(list(surfaces) + list(lines or {})):
        if oid in whole:
            continue
        o = core.objects.get(oid)
        if o is None or o.kind != "lines":
            continue
        fls = surfaces.get(oid, [])
        lids = {i for i in (lines or {}).get(oid, ()) if o.geo.line(i) is not None}
        for fl in fls:
            lids |= set(o.geo.lines.inputs(fl)[2])
        if not lids and not fls:
            continue
        fids = {fl.id for fl in fls}
        geo = model._densified(o.geo.P, tuple(ln for ln in o.geo.lines if ln.id in lids), o.geo.A)
        paint = tuple(s for s in o.paint if s.on_surface is not None and s.on_surface[0] in fids)
        parts.append(_snapshot(o, geo=geo, surfaces=tuple(fl for fl in o.surfaces if fl.id in fids), paint=paint))
    return Clipboard(objects, parts, tree)


# ------------------------------------------------------------------------------------------------ new identifiers

class Translation:
    """ONE rule for every identifier in the pasted block (audit G3, K3) - identifiers apply per scene:
      - Whatever comes along (objects, lines, surfaces, paint strokes) and whatever a part of the block merely names
        without it having come along (border and net of a surface that holds its shape and names deleted lines) gets a new
        identifier (new): such an identifier names nothing in the target scene and is never assigned there.
      - A reference outward (parent, source of an instance, path and top of an array, plane or surface under a
        line, flipbook plane) points to the copy if the target came along; otherwise - only in the same window - to the target itself,
        if it is the right one there (valid); otherwise to nothing. From another window nothing ever points to an
        identifier that happens to have the same name there.
    So after pasting, every identifier lies below the next free one of the target."""

    def __init__(self, core, clipboard):
        self.core, self.card = core, {}
        self.here = clipboard.window == WINDOW

    def new(self, k):
        """The new identifier for k (assigned on first request)."""
        if k not in self.card:
            self.card[k] = self.core.new_id()
        return self.card[k]

    def ref(self, k, valid):
        """A reference outward -> identifier in the target scene or None. valid(core, k): is k the right one there?"""
        if k is None:
            return None
        if k in self.card:
            return self.card[k]
        return k if self.here and valid(self.core, k) else None


def _is_null(core, k):
    return k in core.objects and core.objects[k].kind == "null"


def _is_object(core, k):
    return k in core.objects


def _is_line(core, k):
    from . import read
    return read.line(core, k) is not None


def _is_plane_or_mesh(core, k):
    return k in core.objects and core.objects[k].kind in ("plane", "mesh")


def _is_surface(core, k):
    from . import read
    return read.kind(core, k) == "surface"


def _is_plane(core, k):
    return k in core.objects and core.objects[k].kind == "plane"


def _named(snapshot):
    """Identifiers that the surfaces of a snapshot name in border and net."""
    for fl in snapshot["surfaces"]:
        yield from (i for e in fl.border for i in (e if isinstance(e, tuple) else (e,)))
        net = fl.data.get("net")
        if net:
            yield from (int(i) for k in ("u", "v") for ids, _at in net[k] for i in (ids if isinstance(ids, (tuple, list)) else (ids,)))


def _new_ids(snapshot, ue):
    """New identifiers for lines, surfaces and paint strokes of a snapshot and for everything its surfaces name."""
    for k in [ln.id for ln in snapshot["geo"].lines] + [fl.id for fl in snapshot["surfaces"]] + [s.id for s in snapshot["paint"]]:
        ue.new(k)
    for k in _named(snapshot):
        ue.new(k)


def _entry(e, ue):
    return tuple(ue.new(i) for i in e) if isinstance(e, tuple) else ue.new(e)


def _data_flipped(d, ue):
    """Data of a line or paint stroke: rewrite plane/mesh or surface below it (model.lies) and
    origin."""
    d = dict(d)
    for key, valid in (("plane", _is_plane_or_mesh), ("surface", _is_surface)):
        if d.get(key) is not None:
            k = ue.ref(d[key], valid)
            if k is None:
                del d[key]
            else:
                d[key] = k
    origin = d.get(wz.ORIGIN)
    if origin is not None:
        if origin[0] in ue.card and origin[1] in ue.card:
            d[wz.ORIGIN] = (ue.card[origin[0]], ue.card[origin[1]])
        else:
            del d[wz.ORIGIN]  # (the original did not come along: the copy is an ordinary line)
    return d


def _with_new_ids(snapshot, ue):
    """Geometry, surfaces and paint layer of a snapshot with the new identifiers."""
    geo, card = snapshot["geo"], ue.card
    lines = tuple(replace(ln, id=card[ln.id], data=_data_flipped(ln.data, ue),
                           on_surface=(card[ln.on_surface[0]],) + tuple(ln.on_surface[1:]) if ln.on_surface is not None and ln.on_surface[0] in card
                           else None) for ln in geo.lines)
    surfaces = []
    for fl in snapshot["surfaces"]:
        data = dict(fl.data)
        net = data.get("net")
        if net is not None:
            data["net"] = dict(net, **{k: tuple((_entry(tuple(ids), ue), at) for ids, at in net[k]) for k in ("u", "v")})
        surfaces.append(replace(fl, id=card[fl.id], border=tuple(_entry(e, ue) for e in fl.border), data=data))
    paint = tuple(replace(s, id=card[s.id], data=_data_flipped(s.data, ue),
                        on_surface=(card[s.on_surface[0]], s.on_surface[1]) if s.on_surface is not None else None) for s in snapshot["paint"])
    return model.Geo(geo.P, lines, geo.A, net=geo.net), tuple(surfaces), paint


def copy_name(core, name, kind):
    """The name of a copy: like the original if it does not exist in the scene (pasted into another scene),
    otherwise name_copy, name_copy2 ..."""
    assign = {o.name for o in core.objects.values() if o.kind == kind}
    if name not in assign:
        return name
    k, n = f"{name}_copy", 2
    while k in assign:
        k, n = f"{name}_copy{n}", n + 1
    return k


def _settings_flipped(kind, settings, ue):
    e = dict(model.raw(settings))
    if kind == "null":
        p = dict(e.get("params") or {})
        for key, valid in (("path", _is_line), ("up", _is_line), ("source", _is_object)):
            if p.get(key) is not None:
                p[key] = ue.ref(p[key], valid)
        if p:
            e["params"] = p
    if kind == "plane":
        e.pop("preset", None)
    if kind == "lines" and e.get("flipbook") is not None:
        fb = ue.ref(e["flipbook"], _is_plane)
        if fb is None:
            e.pop("flipbook")
        else:
            e["flipbook"] = fb
    return e


# ------------------------------------------------------------------------------------------------ paste

def pasted(core, clipboard, mode="elements", duplicate=False, active=None, line_object=None):
    """Paste the clipboard (at the same place). -> (new object ids, new lines [(object id, line id)]).
    mode "elements" (viewport): lines go into a line object - when duplicating into their source object (if it
    exists), otherwise into the active one (active) or a new one; wholly copied line objects outside a null give
    only their lines here. "objects" (outliner): whole objects as new objects, lines into ONE new line object.
    Duplicating together with objects or surfaces: lines per source object into a new object of their own beside it (otherwise
    copy and original would sit in the same object). line_object(): name of a new line object."""
    ue = Translation(core, clipboard)
    new, refs = [], []
    objects, loose = [], [dict(t) for t in clipboard.parts]
    for st in clipboard.objects:
        if mode == "elements" and st["kind"] == "lines" and st["id"] not in clipboard.tree:
            loose.append(st)  # (in the viewport: only the lines)
        else:
            objects.append(st)
    for st in objects:
        ue.new(st["id"])
    for st in objects + loose:
        _new_ids(st, ue)
    # whole objects
    for st in objects:
        oid = ue.card[st["id"]]
        geo, surfaces, paint = _with_new_ids(st, ue)
        core.write(oid, kind=st["kind"], name=copy_name(core, st["name"], st["kind"]),
                      parent=ue.ref(st["parent"], _is_null),
                      visible=st["visible"], transform=st["transform"], geo=geo, surfaces=surfaces, paint=paint,
                      settings=_settings_flipped(st["kind"], st["settings"], ue))
        new.append(oid)
    # loose lines (and surfaces) - one part per source object
    parts = []
    for st in loose:
        geo, surfaces, paint = _with_new_ids(st, ue)
        parts.append((st, Object(0, transform=st["transform"], geo=geo, surfaces=surfaces, paint=paint)))
    if not parts:
        return new, refs
    if mode == "objects" or (duplicate and (objects or any(part.surfaces for _st, part in parts))):
        groups = [parts] if mode == "objects" else [[t] for t in parts]
        for group in groups:
            source = core.objects.get(group[0][0]["id"]) if mode != "objects" else None
            oid = core.new_id()
            target = Object(oid, transform=group[0][1].transform)
            for _st, part in group:
                t, _ = wz.merged(target, part)
                target = Object(oid, transform=target.transform, **t)
            name = copy_name(core, source.name, "lines") if source is not None else line_object()
            core.write(oid, kind="lines", name=name, parent=source.parent if source is not None else None,
                          transform=target.transform, geo=target.geo, surfaces=target.surfaces, paint=target.paint)
            new.append(oid)
            refs += [(oid, ln.id) for ln in target.geo.lines]
        return new, refs
    for st, part in parts:
        target = core.objects.get(st["id"]) if duplicate else None
        if target is None or target.kind != "lines":
            target = core.objects.get(active) if active is not None else None
        if target is None or target.kind != "lines":
            oid = core.new_id()
            core.write(oid, kind="lines", name=line_object(), transform=part.transform)
            target = core.objects[oid]
            active = oid
        t, _ = wz.merged(target, part)
        core.write(target.id, **t)
        refs += [(target.id, ln.id) for ln in part.geo.lines]
    return new, refs


# ------------------------------------------------------------------------------------------------ between windows

def as_bytes(clipboard):
    """The clipboard as bytes for the system clipboard (block format of the file)."""
    from .. import scenefile

    def tree(st):
        scene = model.Scene.from_objects([Object(st["id"], **{k: st[k] for k in PARTS})])
        return model.as_tree(scene.snapshot())["objects"][0]

    doc = {"format": FORMAT, "version": VERSION, "window": clipboard.window, "tree": sorted(clipboard.tree),
           "objects": [tree(st) for st in clipboard.objects], "parts": [tree(st) for st in clipboard.parts]}
    return scenefile.as_bytes(doc)


def from_bytes(raw):
    """Clipboard of another Mule window -> clipboard; None if it is the own one or cannot be read. Foreign: a copy of
    a Mule of another version (another clipboard version, or the clipboard of the core format up to version 3)."""
    from .. import scenefile
    try:
        doc = scenefile.from_bytes(bytes(raw))
    except Exception:  # noqa: BLE001 - foreign or broken data: paste as if nothing came
        return None
    if not isinstance(doc, dict):
        return None
    if doc.get("format") == "mule-ablage" or (doc.get("format") == FORMAT and doc.get("version") != VERSION):
        raise Foreign()
    if doc.get("format") != FORMAT or doc.get("window") == WINDOW:
        return None
    try:
        from . import nets
        read = lambda ds: [_snapshot(o) for o in model.from_tree(
            {"format": model.FORMAT, "version": model.VERSION, "objects": list(ds)},
            mesh=lambda settings, name: nets.loaded("", settings, name)).objects.values()]  # (paths are absolute)
        return Clipboard(read(doc["objects"]), read(doc["parts"]), doc.get("tree") or (), doc.get("window"))
    except Exception:  # noqa: BLE001 - foreign or broken data: paste as if nothing came
        return None
