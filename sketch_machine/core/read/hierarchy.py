"""Groups and nulls: ancestors, children, descendants, hidden state, copies (symmetry, array, instance).
(Part of core/read: the read functions on the core for readers outside the display.)"""
import types

import numpy as np

from ... import generators
from .. import model
from . import lookup
from . import surfaces


def ancestors(core, oid):
    """The nulls above the object (identifier oid), the nearest first."""
    out, seen = [], set()
    o = core.objects.get(oid)
    pid = o.parent if o is not None else None
    while pid is not None and pid not in seen:
        n = core.objects.get(pid)
        if n is None or n.kind != "null":
            break
        seen.add(pid)
        out.append(n)
        pid = n.parent
    return out


def is_hidden(core, o):
    """Hidden: the object itself or via a group above (the eye of a null applies to everything below)."""
    return not o.visible or any(not n.visible for n in ancestors(core, o.id))


# An object of kind "null": group, symmetry, array or instance (settings["kind"]) with its settings
# (settings["params"]). Its place is its transform - for an instance its size is in it.
def null_kind(o):
    k = o.settings.get("kind", "null")
    return k if k in generators.NULL_KINDS else "null"


def null_parameter(o):
    """The settings of a null with the defaults of its kind (read only)."""
    def compute():
        p = {k: v for k, v in model.raw(o.settings.get("params") or {}).items() if k != "scale"}
        return types.MappingProxyType({**{k: v for k, v in generators.default_params(null_kind(o)).items() if k != "scale"}, **p})
    return model.derived(o, "null_parameter", (o.settings,), compute)


def null_color(o):
    c = o.settings.get("color")
    return tuple(int(x) for x in c) if c else None


def children(core, nid):
    """Identifiers directly below the null nid (None: top level), in outliner order: nulls, surfaces
    (that have a shape), line objects, meshes."""
    under = [o for o in core.objects.values() if o.parent == nid and o.kind in ("null", "lines", "mesh")]
    return ([o.id for o in under if o.kind == "null"]
            + [fl.id for o in under if o.kind == "lines" for fl in o.surfaces if surfaces.has_shape(o, fl)]
            + [o.id for o in under if o.kind == "lines"] + [o.id for o in under if o.kind == "mesh"])


def descendants(core, nid):
    """Identifiers of everything below the null nid (in depth; objects and their surfaces), without nid itself."""
    out, todo = [], [nid]
    while todo:
        node = todo.pop()
        for i in children(core, node):
            out.append(i)
            o = core.objects.get(i)
            if o is not None and o.kind == "null":
                todo.append(i)
    return out


def with_copies(core, oid, pts):
    """World points of a line object, a surface or a mesh (identifier oid) including its generator copies
    (symmetry, array, instance - read.copies, the same ones that display and selection show); what a generator
    cuts off (the mirror side) is dropped. ONE rule for every reader that needs a frame: the frame of an
    object includes its copies (brief: views, measures, focus; place camera)."""
    follow = copies(core).get(oid)
    pts = np.asarray(pts, float).reshape(-1, 3)
    if not follow:
        return pts
    out = []
    for _key, ops in follow:
        q = pts
        for op in ops:
            if op[0] == "clip":
                q = q[(q - op[2]) @ op[1] >= -generators.CLIP_EPS]
            else:
                q = generators.transform_points(q, op[1])
        out.append(q)
    return np.vstack(out)


def copies(core):
    """{identifier: [(key, sequence)]} of the line objects, their surfaces and the meshes under symmetry, array and
    instance (generators.copies_by_object computes which copies a generator produces) - ONCE for display, selection
    and export. Derived: the same dictionary as long as hierarchy, visibility, transform and settings of all
    objects are the same parts, plus the geometry that an array hangs on (its path and up line; with rotation
    or randomness per copy also its content - the centre of the content). A write into another geometry asks
    nothing anew. Only what has changed since the last time is looked at (Scene.changed_since): the cost
    depends on the change, not on the size of the scene."""
    hit = core.__dict__.get("_lesen_kopien")
    if hit is not None and hit[0] == core.rev:
        return hit[3]
    if hit is not None:
        objects, gone = core.changed_since(hit[0])
        if not gone and hit[2] is not None and all(o.id not in hit[2] and _same_parts(_copy_parts(o), hit[1].get(o.id))
                                                  for o in objects):
            core.__dict__["_lesen_kopien"] = (core.rev, *hit[1:])
            return hit[3]
    parts_ = {o.id: _copy_parts(o) for o in core.objects.values()}
    hangs = set()  # objects on whose geometry, surfaces or paint layer copies hang (arrays)
    for o in core.objects.values():
        if o.kind == "null" and null_kind(o) == "array":
            prm = null_parameter(o)
            for lid in (prm.get("path"), prm.get("up")):
                b = lookup.owner(core, lid) if lid is not None else None
                if b is not None:
                    hangs.add(b.id)
                elif lid is not None:  # the line does not exist (yet): any write can bring it
                    hangs = None
                    break
            if hangs is None:
                break
            if prm.get("spin") or prm.get("rand_rot") or prm.get("rand_off"):
                hangs.update(core.below(o.id))
    core.__dict__["_lesen_kopien"] = hit = (core.rev, parts_, frozenset(hangs) if hangs is not None else None,
                                            generators.copies_by_object(core))
    return hit[3]


def _copy_parts(o):
    """The parts of an object that the copies under generators and instances hang on."""
    ids = model.derived(o, "fl_folge", (o.surfaces,), lambda: tuple(fl.id for fl in o.surfaces))
    return (o.parent, o.visible, o.transform, o.settings, ids)


def _same_parts(a, b):
    return b is not None and all(x is y or (type(x) in (int, bool, tuple) and x == y) for x, y in zip(a, b))
