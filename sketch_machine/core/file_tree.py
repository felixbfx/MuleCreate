"""The file tree of the core format: as_tree (scene snapshot -> tree of dicts/arrays for the block writer) and
from_tree (tree -> Scene), with the version rule and the upgraders. Re-exported by model.py."""
import numpy as np

from . import model
from .blocks import (KINDS, Geo, Line, Stroke, Surface, Transform, frozen_from, readonly_dict, readonly_tree)

# Version rule of the core format (Felix 29.11.):
# - VERSION goes up as soon as a Mule of the previous version would read a file of the new one wrongly: an entry
# moves, changes its meaning or becomes mandatory. A new entry that an older Mule may skip (it is simply missing
# there) does not raise it.
# - With every raise, UPGRADE gets a function "tree of version n -> tree of version n+1"; from_tree applies
# them in order. From version 3 on no version is dropped (FIRST), an upgrade function is never changed
# afterwards, and per version a real file lies under tests/scenes_alt (tests/test_old_versions.py).
# - A file from a newer Mule (version > VERSION) is rejected with a clear message, never guessed.
# - Saving always writes VERSION. Files before the core format (versions 1–6) are read by core/from_legacy.py.
#
# Version 2 (package 2b, prototypes only): every object carries its place ONLY in its transform. No longer read
# (Felix 30.11.: version 2 was never in a released Mule; version 3 is the first that is read).
# Version 3 (G3, finding 10): the helper surface lives in the frozen state; what a line or paint stroke merely lies on
# is named by a plane OR a surface key.
# Version 4 (30.11.): the keys of the tree, of settings and data, the object and surface kinds and the material
# values are English ("mule-kern" -> "mule-core", "objekte" -> "objects", "kurvenflaeche" -> "curve_surface" ...);
# nothing else changes (_version_4).
FORMAT, VERSION = "mule-core", 4
FORMATS = (FORMAT, "mule-kern")  # "mule-kern": the name of the format up to version 3


def is_core(tree):
    """Is the tree (the top of a file) in the core format - of any version?"""
    return isinstance(tree, dict) and tree.get("format") in FORMATS


# Version 3 -> 4: one table for keys (tree, settings, data - at any depth), one for the values of the kinds and of the
# material. Frozen: never changed afterwards (version rule).
_KEYS_4 = {
    "objekte": "objects", "naechste_id": "next_id", "art": "kind", "eltern": "parent", "sichtbar": "visible",
    "lage": "transform", "linien": "lines", "flaechen": "surfaces", "mal": "paint", "einst": "settings",
    "daten": "data", "breite": "width", "knoten": "node", "auf": "on_surface", "rand": "border", "punkte": "points",
    "bedienung": "handling",
    "eingefroren": "frozen", "hilfe": "helper", "form": "shape", "harte": "hard_at", "hart": "hard",
    "ebene": "plane", "flaeche": "surface", "stil": "style", "farbe": "color", "verborgen": "hidden",
    "erzeugt": "created", "normalen": "normals", "anheben": "lift", "herkunft": "origin", "netz": "net",
    "bogen": "arc", "ecken": "corners", "glieder": "members", "quellen": "sources", "fest": "fixed", "zu": "closed",
    "bindung": "binding", "aufloesung": "resolution", "deckkraft": "opacity", "toenung": "tint",
    "mal_verborgen": "paint_hidden", "achsen": "axes", "ursprung": "origin", "aufgabe": "task",
    "geklaert": "clarified",
}
_KINDS_4 = {"linien": "lines", "ebene": "plane", "szene": "scene", "notiz": "note",
            "kurvenflaeche": "curve_surface", "fuellflaeche": "fill_surface"}
_MATERIALS_4 = {"papier": "paper", "stoff": "fabric", "pappe": "cardboard", "holz": "wood",
                "spruehfarbe": "spray_paint"}
_FREE_4 = ("assets",)  # keys below these are not ours (file names of the images)


def _keys_4(v):
    if isinstance(v, dict):
        return {_KEYS_4.get(k, k): (x if k in _FREE_4 else _keys_4(x)) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_keys_4(x) for x in v]
    return v


def _version_4(tree):
    """Version 3 -> 4: keys and kind/material values English (tables above). Top-level entries that are not the
    core's (views ...) stay as they are."""
    def kinds(d):
        d = dict(d)
        if d.get("kind") in _KINDS_4:
            d["kind"] = _KINDS_4[d["kind"]]
        return d

    def settings(e):
        if isinstance(e, dict) and e.get("material") in _MATERIALS_4:
            e = dict(e, material=_MATERIALS_4[e["material"]])
        return e

    objects = []
    for d in tree["objekte"]:
        d = kinds(_keys_4(d))
        d["surfaces"] = [kinds(dict(f, settings=settings(f.get("settings")))) for f in d.get("surfaces", ())]
        objects.append(d)
    out = {_KEYS_4.get(k, k) if k in ("naechste_id", "bedienung") else k: v for k, v in tree.items() if k != "objekte"}
    return dict(out, format=FORMAT, version=4, objects=objects)


UPGRADE = {3: _version_4}
FIRST = 3  # the oldest core version that is read


def upgraded(tree):
    """A tree of any readable core version -> the tree of VERSION (UPGRADE in order). Unreadable for a file of a
    newer Mule or of a prototype version."""
    if not is_core(tree):
        raise ValueError("no scene in the core format")
    version = tree.get("version")
    if not isinstance(version, int) or version > VERSION:
        from ..i18n import tr
        raise Unreadable(tr("This scene comes from a newer Mule (core version {0}); this Mule reads up to version "
                            "{1}.").format(version, VERSION))
    if version < FIRST:
        from ..i18n import tr
        raise Unreadable(tr("This scene has core version {0} from a prototype and is no longer read. Mule still "
                            "opens the scene it was converted from.").format(version))
    while version < VERSION:
        tree, version = UPGRADE[version](tree), version + 1
    return tree


def as_tree(snapshot):
    """A snapshot of the scene (Scene.snapshot) as a tree for the file: the same blocks as in memory, nothing derived.
    Runs on any thread: the snapshot holds only immutable blocks."""
    return {"format": FORMAT, "version": VERSION, "next_id": snapshot.next, "objects": [{
        "id": o.id, "kind": o.kind, "name": o.name, "parent": o.parent, "visible": bool(o.visible),
        "transform": {"a": o.transform.a, "t": o.transform.t},
        "P": o.geo.P, **({"A": o.geo.A} if o.geo.A is not None else {}),
        "lines": [{"id": ln.id, "idx": ln.idx, "width": ln.width, "node": list(ln.node),
                    **({"on_surface": list(ln.on_surface)} if ln.on_surface is not None else {}),
                    **({"data": _tree(ln.data)} if ln.data else {})} for ln in o.geo.lines],
        "surfaces": [{"id": f.id, "kind": f.kind, "name": f.name, "border": _tree(f.border), "data": _tree(f.data),
                      "settings": _tree(f.settings)} for f in o.surfaces],
        "paint": [{"id": s.id, "width": s.width, "data": _tree(s.data),
                 **({"on_surface": list(s.on_surface)} if s.on_surface is not None else {"points": s.points})} for s in o.paint],
        "settings": _tree(o.settings),
    } for o in snapshot.objects]}


def _tree(v):
    """Read-only dicts back as ordinary ones (for the block writer)."""
    if hasattr(v, "items"):
        return {k: _tree(x) for k, x in v.items()}
    if isinstance(v, (tuple, list)):
        return [_tree(x) for x in v]
    return v


def _data_from(kind, d):
    """data of a surface from the file: that of the kind (KINDS[kind].data_from) and what is the same for every kind (frozen)."""
    d = dict(d)
    fz = d.pop("frozen", None)
    out = KINDS[kind].data_from(d)
    if fz is not None:
        out["frozen"] = frozen_from(fz)
    return out


class Unreadable(ValueError):
    """A file Mule does not open – the message is written for the artist (file.open_scene wraps every other error
    while reading into one of these)."""


def from_tree(tree, mesh=None):
    """Tree of a file (any readable core version: upgraded) -> Scene. mesh(settings, name) -> geometry block of an
    imported mesh (core/nets.loaded) or None."""
    tree = upgraded(tree)
    objects = []
    for d in tree["objects"]:
        lines = tuple(Line(ln["id"], ln["idx"], ln["width"], tuple(ln["node"]),
                             tuple(ln["on_surface"]) if ln.get("on_surface") else None, ln.get("data") or {}) for ln in d["lines"])
        surfaces = tuple(Surface(f["id"], f["kind"], f["name"], tuple(f["border"]), _data_from(f["kind"], f["data"]),
                                 dict(f["settings"])) for f in d["surfaces"])
        # (no following: the file is the storage model – the records apply as they stand)
        objects.append(model.Object(d["id"], kind=d.get("kind", "lines"), name=d["name"], parent=d["parent"],
                              visible=d["visible"], transform=Transform(d["transform"]["a"], d["transform"]["t"]),
                              geo=Geo(d["P"], lines, d.get("A"),
                                      mesh(d.get("settings") or {}, d["name"]) if mesh and d.get("kind") == "mesh" else None),
                              surfaces=surfaces,
                              settings=readonly_dict(readonly_tree(d.get("settings") or {})),
                              paint=tuple(Stroke(s["id"], s["width"], tuple(s["on_surface"]) if s.get("on_surface") else None,
                                               s.get("points"), s.get("data") or {}) for s in d.get("paint", ()))))
    return model.Scene.from_objects(objects, tree.get("next_id", 1))
