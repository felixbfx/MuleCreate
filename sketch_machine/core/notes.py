"""Writing notes on the core: create, title, location, size, rotation, anchors and arms (octopus), note board,
draft of a review, delete – plus the images of the note boards (assets) and the note size of the scene.

Where a note lives in the core – three places, one notation (the file's dict); the lookup for it is
read.note_location:
  - an ordinary note is an object of kind "note": title = name, everything else in settings
    (pos, size, yaw, anchors, board, review, uid);
  - the project note (read.PROJECT_NOTE) lives in object 0 under settings["global_note"] (title, board);
  - shot notes live in object 0 under settings["timing"]["notes"] (with "id"), the shot note "Global" under
    settings["timing"]["global_note"].
An anchor is {"point", "curve", "t", "members"?} (anchor), an arm {"obj", "curve", "t", "point"} (arm) – the note tool
hands them in as these dicts too. A note is read through read.note (records, locations derived); snapshot is the
raw dict for read-modify-write here. Pure functions: they write through Scene.write, the caller closes the undo
step (a drag – moving, rotating a note – writes every mouse movement into the open step; absolute values, so
"from the start")."""
import uuid

import numpy as np

from . import read, model


def _list(v):
    return [float(x) for x in np.asarray(v, float).reshape(-1)]


def anchor(point, curve=None, t=0.0, members=()):
    """An anchor as a dict (point: world point; curve: line id or None)."""
    d = {"point": _list(point), "curve": curve, "t": float(t)}
    if members:
        d["members"] = [dict(m) for m in members]
    return d


def arm(obj, curve=None, point=None, t=0.0):
    """An arm as a dict (obj: id of the part; curve: a single line in it or None)."""
    return {"obj": obj, "curve": curve, "t": float(t), "point": None if point is None else _list(point)}


def snapshot(core, nid):
    """The note as a plain dict (title, pos, size, yaw, anchors, board, review …) – or None."""
    location = read.note_location(core, nid)
    if location is None:
        return None
    kind, x = location
    if kind == "note":
        return dict(model.raw(x.settings), title=x.name)
    e = model.raw(core.objects[0].settings)
    if kind == "project":
        return dict(e.get("global_note") or {})
    tm = e.get("timing") or {}
    return dict(tm.get("global_note") or {}) if kind == "shot_global" else dict(tm["notes"][x])


def set_values(core, nid, **arrays):
    """Replace fields of note nid (title, pos, size, yaw, anchors, board, review; None for review: remove).
    -> changed?"""
    location = read.note_location(core, nid)
    if location is None:
        return False
    kind, x = location
    if "pos" in arrays:
        arrays["pos"] = _list(arrays["pos"])
    if "anchors" in arrays:
        arrays["anchors"] = [dict(a) for a in arrays["anchors"]]
    old = snapshot(core, nid)
    new = dict(old, **arrays)
    if new.get("review") is None:
        new.pop("review", None)
    if model._same_tree(model.readonly_tree(new), model.readonly_tree(old)):
        return False
    if kind == "note":
        title = new.pop("title", x.name)
        core.write(x.id, name=title or "", settings=new)
        return True
    e = model.raw(core.objects[0].settings)
    if kind == "project":
        e["global_note"] = new
    else:
        tm = dict(e.get("timing") or {})
        if kind == "shot_global":
            tm["global_note"] = new
        else:
            notes = list(tm["notes"])
            notes[x] = new
            tm["notes"] = notes
        e["timing"] = tm
    core.write(0, settings=e)
    return True


def created(core, title, pos, size="m", yaw=None, anchors=(), shot=False, board=None, review=None):
    """New note (shot: a shot note in the timing; board: its board; review: draft of a review) -> id."""
    nid = core.new_id()
    nd = {"uid": uuid.uuid4().hex, "pos": _list(pos), "size": size, "yaw": yaw,
          "anchors": [dict(a) for a in anchors], "board": dict(board or {}),
          **({"review": dict(review)} if review else {})}
    if not shot:
        core.write(nid, kind="note", name=title or "", settings=nd)
        return nid
    e = model.raw(core.objects[0].settings)
    tm = dict(e.get("timing") or {})
    tm["notes"] = list(tm.get("notes") or ()) + [dict(nd, id=nid, title=title or "")]
    e["timing"] = tm
    core.write(0, settings=e)
    return nid


def removed(core, nid):
    """Delete a note (the project note and "Global" stay). -> deleted?"""
    location = read.note_location(core, nid)
    if location is None or location[0] in ("project", "shot_global"):
        return False
    if location[0] == "note":
        core.remove(nid)
        return True
    e = model.raw(core.objects[0].settings)
    tm = dict(e["timing"])
    tm["notes"] = [nd for k, nd in enumerate(tm["notes"]) if k != location[1]]
    e["timing"] = tm
    core.write(0, settings=e)
    return True


# ------------------------------------------------------------------------------------------------ Anchors, arms

def _anchor(core, nid):
    nd = snapshot(core, nid)
    return None if nd is None else list(nd.get("anchors") or ())


def anchor_set(core, nid, j, new):
    """Replace anchor j of the note (new: dict, anchor) – j = number of anchors: append; new None: remove.
    -> changed?"""
    entry_list = _anchor(core, nid)
    if entry_list is None or j > len(entry_list) or (new is None and j >= len(entry_list)):
        return False
    if new is None:
        del entry_list[j]
    elif j == len(entry_list):
        entry_list.append(dict(new))
    else:
        entry_list[j] = dict(new)
    return set_values(core, nid, anchors=entry_list)


def anchor_emptied(core, nid):
    """Detach all leader lines of the note. -> changed?"""
    return bool(_anchor(core, nid)) and set_values(core, nid, anchors=[])


def arms_attached(core, nid, j, new_items):
    """Attach arms (dicts, arm) to anchor j – without those it already has (same part, same line), and without the
    line it sits on itself. -> number attached."""
    entry_list = _anchor(core, nid)
    if entry_list is None or j >= len(entry_list):
        return 0
    a = entry_list[j]
    arms = list(a.get("members") or ())
    added = []
    for m in new_items:
        if m["curve"] is not None and m["curve"] == a.get("curve"):
            continue
        if not any(x.get("obj") == m["obj"] and x.get("curve") == m["curve"] for x in arms + added):
            added.append(dict(m))
    if not added:
        return 0
    entry_list[j] = dict(a, members=arms + added)
    set_values(core, nid, anchors=entry_list)
    return len(added)


def arms_removed(core, nid, j, i=None):
    """Remove arm i of anchor j (i None: all). -> changed?"""
    entry_list = _anchor(core, nid)
    if entry_list is None or j >= len(entry_list):
        return False
    a = entry_list[j]
    arms = list(a.get("members") or ())
    if not arms or (i is not None and i >= len(arms)):
        return False
    stay = [] if i is None else [m for k, m in enumerate(arms) if k != i]
    entry_list[j] = dict(a, members=stay) if stay else {k: v for k, v in a.items() if k != "members"}
    return set_values(core, nid, anchors=entry_list)


# ------------------------------------------------------------------------------------------------ Scene

def asset_stored(core, name, data):
    """Put an image of the note boards (name by its content) into the scene – in object 0 under settings["assets"]."""
    e = model.raw(core.objects[0].settings)
    assets = dict(e.get("assets") or {})
    if name in assets:
        return False
    assets[name] = bytes(data)
    e["assets"] = assets
    core.write(0, settings=e)
    return True


def size_set(core, factor):
    """Note size of the scene: factor on the font sizes of all notes (object 0, settings["note_scale"]).
    -> changed?"""
    factor = max(0.01, min(float(factor), 10000.0))
    if abs(factor - read.note_size(core)) < 1e-9:
        return False
    core.write(0, settings=dict(model.raw(core.objects[0].settings), note_scale=factor))
    return True
