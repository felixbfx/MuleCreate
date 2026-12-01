"""Rebuilding objects as a whole (wave 3c): extract lines into a new object and merge objects (Ctrl+G).

Pure functions on the core scene; writing goes through Scene.write / remove, the caller closes the undo step. The
island rule applies: a surface belongs wholly to one object – it moves wholly or stays wholly, and with it its
painting and the lines on it. Nothing is attached across object boundaries: where a moving line shared a point with
a staying one, each has its own afterwards (at the same place).
"""
import numpy as np

from .. import instances
from . import model
from . import tool as wz


def _part(geo, lids):
    """The block with only the lines lids (rows that none of them names drop out)."""
    return model._densified(geo.P, tuple(ln for ln in geo.lines if ln.id in lids), geo.A)


def migration(o, lids):
    """What moves along with the lines lids from object o -> (lines that move, surfaces that move, lines that must
    stay). A surface moves if ALL its input lines (border, outline, cross-sections, lines on it) move; of a surface
    of which only a part is selected, the lines stay with it (this can make further surfaces half selected – until
    nothing more is added). Lines ON a staying surface stay with it."""
    selected = {i for i in lids if o.geo.line(i) is not None}
    defs = [(fl, set(o.geo.lines.inputs(fl)[2])) for fl in o.surfaces if not model.helper_surface(fl)]
    held, more = set(), True
    while more:
        more = False
        for _fl, ids in defs:
            part = (ids & selected) - held
            if part and not ids <= selected - held:
                held |= part
                more = True
    goes = selected - held
    surfaces = {fl.id for fl, ids in defs if ids and ids <= goes}
    stay = {fl.id for fl in o.surfaces} - surfaces
    held |= {i for i in goes if (o.geo.line(i).on_surface or (None,))[0] in stay}
    return goes - held, surfaces, held


def extracted(scene, lines, new_id, name, parent=None):
    """Ctrl+G: put lines ({object id: [line id]}) into a new line object new_id (transform of the first object, in the
    null parent). Surfaces move along per `migration`, together with their painting. Objects that become empty
    disappear. -> (number of moved lines, ids of surfaces that moved along, number of kept lines); 0 lines: nothing
    written."""
    parts, held_n, surfaces_all = [], 0, []
    for oid, lids in lines.items():
        o = scene.objects.get(oid)
        if o is None or o.kind != "lines":
            continue
        goes, surfaces, held = migration(o, lids)
        held_n += len(held)
        if goes:
            parts.append((o, goes, surfaces))
    if not parts:
        return 0, [], held_n
    new, with_ = None, []
    for o, goes, surfaces in parts:
        paint_goes = tuple(s for s in o.paint if s.on_surface is not None and s.on_surface[0] in surfaces)
        part = model.Object(new_id, transform=o.transform, geo=_part(o.geo, goes),
                             surfaces=tuple(fl for fl in o.surfaces if fl.id in surfaces), paint=paint_goes)
        if new is None:
            new = part
        else:  # (lines from several objects: converted into the transform of the first)
            t, _report = wz.merged(new, part)
            new = model.Object(new_id, transform=new.transform, **t)
        with_ += sorted(surfaces)
        rest = {ln.id for ln in o.geo.lines} - goes
        if not rest and len(surfaces) == len(o.surfaces) and not any(x.parent == o.id for x in scene.objects.values()):
            scene.remove(o.id)  # became empty: disappears
            continue
        scene.write(o.id, geo=_part(o.geo, rest), surfaces=tuple(fl for fl in o.surfaces if fl.id not in surfaces),
                       paint=tuple(s for s in o.paint if s not in paint_goes))
    scene.write(new_id, kind="lines", name=name, parent=parent, transform=new.transform, geo=new.geo, surfaces=new.surfaces,
                   paint=new.paint)
    return sum(len(g) for _o, g, _f in parts), with_, held_n


def merged(scene, ids):
    """Ctrl+G without selected lines: put the line objects ids into the first one (name, place and transform stay; the
    others are converted into its transform and disappear). Surfaces and painting move along; copies of a border line
    (origin) become one line again if they still lie congruent. Whoever named a vanished object –
    an instance as source, a note anchor – names the one afterwards. -> id of the one or None."""
    ids = [i for i in dict.fromkeys(ids) if getattr(scene.objects.get(i), "kind", None) == "lines"
           and scene.objects[i].settings.get("flipbook") is None]
    if len(ids) < 2:
        return None
    a = scene.objects[ids[0]]
    for b in ids[1:]:
        t, _report = wz.merged(a, scene.objects[b])
        a = model.Object(a.id, kind="lines", name=a.name, parent=a.parent, visible=a.visible, transform=a.transform,
                          settings=a.settings, **t)
    for b in ids[1:]:
        for kind in [x for x in scene.objects.values() if x.parent == b]:  # (a line object has no children – better safe than sorry)
            scene.write(kind.id, parent=a.parent)
        scene.remove(b)
    scene.write(a.id, geo=a.geo, surfaces=a.surfaces, paint=a.paint)
    moved(scene, {b: a.id for b in ids[1:]})
    return a.id


def moved(scene, where_to):
    """Redirect references to objects ({old: new}): source of an instance, object anchors and arms of notes – of all
    notes, wherever they live (in space, project note, shot notes: read.note_ids; audit G3)."""
    from . import read, notes
    for o in list(scene.objects.values()):
        if o.kind == "null" and (o.settings.get("params") or {}).get("source") in where_to:
            p = dict(o.settings["params"])
            p["source"] = where_to[p["source"]]
            scene.write(o.id, settings=dict(o.settings, params=p))
    for nid in read.note_ids(scene):
        nd = notes.snapshot(scene, nid)
        new = _anchor_redirected(nd, where_to)
        if new is not nd:
            notes.set_values(scene, nid, anchors=new["anchors"])


def _anchor_redirected(nd, where_to):
    def one(d):
        return dict(d, obj=where_to[d["obj"]]) if d.get("obj") in where_to else d
    anchor = []
    for a in nd.get("anchors") or ():
        n = one(a)
        arms = [one(m) for m in a.get("members") or ()]
        if any(x is not y for x, y in zip(arms, a.get("members") or ())):
            n = dict(n, members=arms)
        anchor.append(n)
    return dict(nd, anchors=anchor) if any(x is not y for x, y in zip(anchor, nd.get("anchors") or ())) else nd



# ------------------------------------------------------------------------------------------------ Instances

# An instance is read through instances.py (is_instance, source_of, source_transform, matrix); here it is written.

def instance_created(core, nid, src_id, name, parent=None, transform=None):
    """Create an instance of src_id – at the place of the source (transform: another one). A line object without a
    fixed origin gets one (the center of its points): the transform of every instance hangs on it, it must not
    wander with every stroke."""
    src = core.objects[src_id]
    if src.kind == "lines" and src.settings.get("origin") is None and len(src.geo.P):
        lo, hi = src.geo.P.min(axis=0), src.geo.P.max(axis=0)
        src = core.write(src_id, settings=dict(src.settings, origin=(lo + hi) / 2))
    q = instances.source_transform(src)
    transform = transform or model.Transform(instances.similar(q.a), q.t)
    core.write(nid, kind="null", name=name, parent=parent, transform=transform,
                  settings={"kind": instances.KIND, "params": {"source": src_id}})
    return nid


def standalone(core, nid, line_object):
    """Alt+C on an instance: real copy of the source at its place (transform of the copy = transform of the instance ×
    transform of the source⁻¹ × transform of the original; the size is in the transform). For a group as source: the
    instance null becomes an ordinary null above the copies; otherwise it is dropped. -> new object ids ([]: no
    source)."""
    from . import clipboard
    n = core.objects.get(nid)
    src = instances.source_of(core, n) if instances.is_instance(n) else None
    if src is None:
        return []
    q = instances.source_transform(src)
    m_a = n.transform.a @ q.inv
    m_t = n.transform.t - m_a @ q.t
    if src.kind == "null":
        ids = [i for i in core.below(src.id) if not instances.is_instance(core.objects[i])]
    else:
        ids = [src.id]
    ab = clipboard.copied(core, ids)
    new, _refs = clipboard.pasted(core, ab, "objects", line_object=line_object)
    for oid in new:
        o = core.objects[oid]
        core.write(oid, transform=model.Transform(m_a @ o.transform.a, m_a @ o.transform.t + m_t))
    top = [i for i in new if core.objects[i].parent not in new]
    if src.kind == "null":
        e = {k: v for k, v in n.settings.items() if k != "params"}
        core.write(nid, settings=dict(e, kind="null"))
        for i in top:
            core.write(i, parent=nid)
    else:
        for i in top:
            core.write(i, parent=n.parent)
        core.remove(nid)
    return new
