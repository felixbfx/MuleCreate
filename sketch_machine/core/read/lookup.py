"""Find a part by its id: owner, name, kind, shown state.
(Part of core/read: the read functions on the core for readers outside the display.)"""
from .. import model
from . import hierarchy


# Find the part for an identifier. Derived: per object the identifiers of its parts (hangs on them), for the surfaces
# a directory per state of the core.
def find(core, id):
    """(object, surface or None) for an identifier - an object or a surface of a line object -, or None."""
    o = core.objects.get(id)
    if o is not None:
        return o, None
    hit = core.__dict__.get("_lesen_flaechen")
    if hit is None or hit[0] != core.rev:
        hit = core.__dict__["_lesen_flaechen"] = (core.rev, {fl.id: o.id for o in core.objects.values()
                                                             if o.kind == "lines" for fl in o.surfaces})
    o = core.objects.get(hit[1].get(id))
    return None if o is None else (o, o.surface(id))


def line(core, lid):
    """(line object, line or paint stroke) for the identifier lid - or None. (Also a paint stroke without shape.)"""
    for o in core.objects.values():
        if o.kind != "lines":
            continue
        ids = model.derived(o, "teil_ids", (o.geo.lines, o.paint),
                                lambda: {**{s.id: s for s in o.paint}, **{ln.id: ln for ln in o.geo.lines}})
        t = ids.get(lid)
        if t is not None:
            return o, t
    return None


def owner(core, lid):
    """The line object that the line or paint stroke lid belongs to - or None."""
    hit = line(core, lid)
    return hit[0] if hit is not None else None


def name(core, id):
    hit = find(core, id)
    return "" if hit is None else (hit[1].name if hit[1] is not None else hit[0].name)


def kind(core, id):
    """"lines", "null", "plane", "mesh", "note", "scene", "brief" - or "surface"; None: does not exist."""
    hit = find(core, id)
    return None if hit is None else ("surface" if hit[1] is not None else hit[0].kind)


def shown(core, id):
    """Is the object or surface visible (eye - itself, via the line object, via a group)?"""
    hit = find(core, id)
    if hit is None or hierarchy.is_hidden(core, hit[0]):
        return False
    return hit[1] is None or not hit[1].settings.get("hidden")
