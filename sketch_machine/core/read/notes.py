"""Notes: records for arms, anchors, notes and boards; project note, positions, videos.
(Part of core/read: the read functions on the core for readers outside the display.)"""
import os
import types

import numpy as np

from ... import notes as notes_geo
from ...i18n import tr
from .. import model
from . import hierarchy
from . import lines
from . import lookup
from . import meshes
from . import scene
from . import surfaces


# A note is an object of kind "note": heading = name, everything else in the settings, as it is in the
# file (pos, size, yaw, anchors, board, review, uid). It is read as a note: the same fields, places as
# fields - and the ends of the leader lines where their line is NOW (derived: anchor = line + share t of the
# arc length; the note itself follows its first anchor). The project note and the shot notes are in the
# settings of the scene (object 0).
PROJECT_NOTE, SHOT_NOTE = -1, -2  # derived identifiers: the project note; the shot note "Global" without its own


class _Record:
    """A record for reading: fields set on building, not afterwards."""
    __slots__ = ()

    def __init__(self, **values):
        for k, w in values.items():
            object.__setattr__(self, k, w)

    def __setattr__(self, name, value):
        raise AttributeError(f"{type(self).__name__}.{name}: derived – written only through Scene.write")


class Arm(_Record):
    """Arm of the note octopus: a further part that the anchor means (object or a single line in it)."""
    __slots__ = ("obj_id", "curve_id", "point", "t")


class Anchor(_Record):
    """End of a leader line: on a line (curve_id, t = share of its arc length - point is where that is now)
    or a fixed point. lost: the line no longer exists - the anchor stays where it last was."""
    __slots__ = ("point", "curve_id", "t", "lost", "members")


class Note(_Record):
    __slots__ = ("id", "title", "pos", "size", "yaw", "anchors", "board", "review", "uid")


def _note(session, nid, d, title):
    """Note from its entry d (settings of the object or entry of the scene)."""
    core = session.core
    array = lambda a: model.readonly(np.asarray(a, float).reshape(3))
    pos = array(d.get("pos", (0.0, 0.0, 0.0)))
    anchor = []
    for k, a in enumerate(d.get("anchors") or ()):
        point, lid, t, lost = array(a["point"]), a.get("curve"), float(a.get("t", 0.0)), False
        if lid is not None:
            hit = lookup.line(core, lid)
            pts = lines.points(*hit) if hit is not None else None
            if pts is None or len(pts) < 2:
                lost = True
            else:
                now = notes_geo.curve_point(pts, t)
                if k == 0:
                    pos = model.readonly(pos + (now - point))  # the note follows its first anchor
                point = model.readonly(now)
        arms = []
        for m in a.get("members") or ():
            mp, ml = (None if m.get("point") is None else array(m["point"])), m.get("curve")
            if ml is not None:
                hit = lookup.line(core, ml)
                pts = lines.points(*hit) if hit is not None else None
                if pts is not None and len(pts) >= 2:
                    mp = model.readonly(notes_geo.curve_point(pts, float(m.get("t", 0.0))))
            arms.append(Arm(obj_id=m.get("obj", 0), curve_id=ml, point=mp, t=float(m.get("t", 0.0))))
        anchor.append(Anchor(point=point, curve_id=lid, t=t, lost=lost, members=tuple(arms)))
    board = _board(session, d.get("board") or {})
    return Note(id=nid, title=title, pos=pos, size=d.get("size", "m"), yaw=d.get("yaw"), anchors=tuple(anchor),
                 board=board, review=model.raw(d["review"]) if d.get("review") else None,
                 uid=str(d["uid"]) if d.get("uid") else f"n{nid}")


def _board(session, board):
    """Note board for reading: ordinary dictionaries, paths of the videos absolute (in the file: relative to it)."""
    board = model.raw(board)
    for it in board.get("items") or ():
        if it.get("video"):
            it["video"] = {**it["video"], "path": os.path.normpath(os.path.join(session.basis, it["video"]["path"]))}
    return board


def _anchor_sources(core, d):
    """What the ends of the leader lines of a note entry hang on: geometry, surfaces and transform of the line objects
    whose lines it names (None: the line does not exist)."""
    out = []
    for a in d.get("anchors") or ():
        for lid in [a.get("curve")] + [m.get("curve") for m in a.get("members") or ()]:
            if lid is not None:
                o = lookup.owner(core, lid)
                out += [None] if o is None else [o.geo, o.surfaces, o.paint, o.transform]
    return out


def _read(session, holder, key, nid, d, title):
    """The note for an entry - the same as long as the entry and the lines of its anchors are the same."""
    return model.derived(holder, ("note", key, session.basis), (d, title, *_anchor_sources(session.core, d)),
                             lambda: _note(session, nid, d, title))


def notes(session):
    """The notes of the scene (objects of kind "note") in the order of the core."""
    return [_read(session, o, "", o.id, o.settings, o.name) for o in session.core.objects.values() if o.kind == "note"]


def project_note(session):
    """The project note (board "Global"): is in the settings of the scene, not in space."""
    o = session.core.objects.get(0)
    d = (o.settings.get("global_note") if o is not None else None) or types.MappingProxyType({})
    holder = o if o is not None else session.core
    return _read(session, holder, "project", PROJECT_NOTE, d, d.get("title", tr("Project")))


def note_ids(core):
    """The identifiers of ALL notes - in space, the project note, the shot notes (including "Global"): the directory
    for note_location. Whoever goes over all notes (objects.moved) goes over these."""
    out = [o.id for o in core.objects.values() if o.kind == "note"] + [PROJECT_NOTE]
    scene = core.objects.get(0)
    tm = (scene.settings.get("timing") if scene is not None else None) or {}
    if tm.get("global_note"):
        out.append(tm["global_note"].get("id", SHOT_NOTE))
    return out + [nd["id"] for nd in tm.get("notes") or () if nd.get("id") is not None]


def note_location(core, nid):
    """Where the note nid is in the core - the one directory for readers (note) and writers (core/notes.py):
    ("note", object) | ("project", None) | ("shot", position in settings["timing"]["notes"]) | ("shot_global", None) -
    or None: it does not exist."""
    if nid is None:
        return None
    o = core.objects.get(nid)
    if o is not None:
        return ("note", o) if o.kind == "note" else None
    if nid == PROJECT_NOTE:
        return "project", None
    scene = core.objects.get(0)
    tm = (scene.settings.get("timing") if scene is not None else None) or {}
    if (tm.get("global_note") or {}).get("id", SHOT_NOTE) == nid:
        return "shot_global", None
    for i, nd in enumerate(tm.get("notes") or ()):
        if nd.get("id") == nid:
            return "shot", i
    return None


def note(session, nid):
    """Note for an identifier - ordinary, project or shot note - or None."""
    location = note_location(session.core, nid)
    if location is None:
        return None
    if location[0] == "note":
        return _read(session, location[1], "", nid, location[1].settings, location[1].name)
    if location[0] == "project":
        return project_note(session)
    return scene.shots(session).note_by_id(nid)


def is_shot_note(session, nid):
    location = note_location(session.core, nid)
    return location is not None and location[0] in ("shot", "shot_global")


def board_image(session, file):
    """Bytes of an image of the note boards (are in the settings of the scene) - or None."""
    o = session.core.objects.get(0)
    data = ((o.settings.get("assets") if o is not None else None) or {}).get(file)
    return None if data is None else bytes(data)


def all_notes(session):
    """All notes with a board: those in space, the project note, the shot notes."""
    return notes(session) + [project_note(session)] + scene.shots(session).all_notes()


def videos(session):
    """The video entries of all note boards (paths absolute)."""
    return [it for n in all_notes(session) for it in n.board.get("items", []) if it.get("video")]


def note_size(core):
    """Factor of the scene on the font sizes of the notes."""
    o = core.objects.get(0)
    return max(0.01, float((o.settings.get("note_scale", 1.0) if o is not None else 1.0) or 1.0))


def part_points(core, id):
    """World points of a part that a note points to (end of an arm, anchor point on a part): mesh - its
    corners; surface - its net; line object - its lines and paint strokes; null - everything below. None: the
    part does not exist, or it has nothing to show (a drawing plane, a mesh without file, a surface without shape)."""
    hit = lookup.find(core, id)
    if hit is None:
        return None
    o, fl = hit
    if fl is not None:
        mesh = surfaces.net_world(o, fl) if surfaces.has_shape(o, fl) else None
        return None if mesh is None else np.asarray(mesh[0], float)
    if o.kind == "mesh":
        net = meshes.mesh_net(o)
        corners_ = net.vertices.astype(float)
        if net.scatter is not None and net.scatter.instance_count:  # its copies: the middle of each (at most 5000)
            sc = net.scatter
            k = slice(None, None, max(1, sc.instance_count // 5000))
            corners_ = np.vstack([corners_.reshape(-1, 3), (sc.lo[k] + sc.hi[k]) / 2])
        return o.transform.world(corners_) if len(corners_) else None
    if o.kind == "lines":
        pts = [p for t in lines.parts(o) for p in [lines.points(o, t)] if p is not None and len(p)]
        return np.vstack(pts) if pts else None
    if o.kind == "null":
        pts = [p for i in hierarchy.descendants(core, id) if lookup.kind(core, i) != "null"
               for p in [part_points(core, i)] if p is not None and len(p)]
        return np.vstack(pts) if pts else None
    return None
