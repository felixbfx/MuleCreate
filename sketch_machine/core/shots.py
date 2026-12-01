"""Writing shots on the core: range and settings, cameras and their poses, flipbook planes and their drawings.

Where the shots live in the core:
  - Range, frame rate, camera size, onion skin, kind of camera export and the cameras with their poses live in
    object 0 under settings["timing"] – as the file carries them (timing.cam_dict / pose_dict). The shot notes
    stand next to it (settings["timing"]["notes"], ["global_note"]); core/notes.py writes them.
  - A camera belongs to the shot note on whose board the images of its poses lie (board entry with
    "shot": {"cam", "pose"}). The board decides: there is no pose without an image (matched). Whoever creates a
    camera or pose therefore writes its image onto the board in the same step.
  - A flipbook plane is a drawing plane with settings["flipbook"]; its drawings are paint strokes with an image
    (data["frame"]) in the line object with settings["flipbook"] = id of the plane, plus empty drawings
    (settings["blank_keys"] of the plane).
The current image is handling (Session.image) and does not live here.

Pure functions: they write through Scene.write, the caller closes the undo step (a drag – slider of the
focal length, of the camera size – writes every movement with absolute values into the open step)."""
from dataclasses import replace

import numpy as np

from .. import timing
from . import delete, painting, model
from .read import SHOT_NOTE

SETTINGS = ("start", "end", "fps", "cam_size", "onion", "interp")


def snapshot(core):
    """The shots as a plain dict, as they live in object 0 (with the defaults for everything missing) – for the
    read-modify-write of a writer. Otherwise read through read.shots."""
    tm = model.raw(core.objects[0].settings.get("timing") or {})
    return {"start": timing.START, "end": timing.END, "fps": timing.FPS, "cam_size": 1.0, "onion": True,
            "interp": "step", "cams": [], **tm}


def _written(core, tm):
    core.write(0, settings=dict(core.objects[0].settings, timing=tm))


def set_values(core, **arrays):
    """Replace settings of the shots: start, end (first, last image), fps, cam_size (size of all camera symbols),
    onion, interp ("step" | "linear")."""
    assert set(arrays) <= set(SETTINGS), set(arrays) - set(SETTINGS)
    tm = snapshot(core)
    for k, v in arrays.items():
        tm[k] = {"cam_size": float, "onion": bool, "interp": str}.get(k, int)(v)
    if tm["end"] <= tm["start"]:
        tm["end"] = tm["start"] + 1
    _written(core, tm)


# ------------------------------------------------------------------------------------------------ Cameras, poses

def _camera(tm, cid):
    return next((c for c in tm["cams"] if c.get("id") == cid), None)


def _pose(core, image, state, mm):
    target, distance, rot = state
    return timing.pose_dict(timing.Pose(core.new_id(), int(image), np.array(target, float), float(distance),
                                        np.array(rot, float), float(mm)))


def camera_created(core, name, image, state, mm, note, color=None, size=1.0):
    """New camera of the shot note note with its first pose from image: state = (target point, distance, rotation)
    of the view (Camera.state), mm = focal length. -> the camera as it is written (dict; timing.cam_from)"""
    tm = snapshot(core)
    cam = {"id": core.new_id(), "name": str(name), "size": round(float(size), 4), "note": note,
           **({"color": [round(float(x), 4) for x in color]} if color else {}), "poses": [_pose(core, image, state, mm)]}
    tm["cams"] = list(tm["cams"]) + [cam]
    _written(core, tm)
    return cam


def camera_set(core, cid, **arrays):
    """Name (name), color (color: (r, g, b) or None for the default) or symbol size (size) of a camera.
    -> changed?"""
    assert set(arrays) <= {"name", "color", "size"}, arrays
    tm = snapshot(core)
    cam = _camera(tm, cid)
    if cam is None:
        return False
    if "name" in arrays:
        cam["name"] = str(arrays["name"])
    if "size" in arrays:
        cam["size"] = round(float(arrays["size"]), 4)
    if "color" in arrays:
        cam.pop("color", None)
        if arrays["color"]:
            cam["color"] = [round(float(x), 4) for x in arrays["color"]]
    _written(core, tm)
    return True


def pose_created(core, cid, image, state):
    """New pose of the camera from image (move) with this view; it inherits the focal length of the pose that applied
    there so far. If there is one at image already, it gets the view. -> the pose as it is written
    (dict; timing.pose_from) – or None if the camera does not exist."""
    tm = snapshot(core)
    cam = _camera(tm, cid)
    if cam is None or not cam["poses"]:
        return None
    prior = [p for p in cam["poses"] if p["frame"] <= int(image)]
    valid = prior[-1] if prior else cam["poses"][0]
    if valid["frame"] == int(image):
        return pose_set(core, cid, valid["id"], state=state)
    new = _pose(core, image, state, valid["mm"])
    cam["poses"] = sorted(list(cam["poses"]) + [new], key=lambda p: p["frame"])
    _written(core, tm)
    return new


def pose_set(core, cid, pid, state=None, image=None, mm=None, distance=None):
    """Change a pose: its view (state = (target point, distance, rotation)), the image from which it applies, its
    focal length (mm) or only its distance. The poses stay ordered by image; whether there is one at image already
    is checked by the caller. -> the pose as it is written, or None (it does not exist)."""
    tm = snapshot(core)
    cam = _camera(tm, cid)
    old = next((p for p in cam["poses"] if p.get("id") == pid), None) if cam is not None else None
    if old is None:
        return None
    p = timing.pose_from(old)
    if state is not None:
        p.target, p.dist, p.rot = np.array(state[0], float), float(state[1]), np.array(state[2], float)
    if distance is not None:
        p.dist = float(distance)
    if mm is not None:
        p.mm = float(mm)
    if image is not None:
        p.frame = int(image)
    new = timing.pose_dict(p)
    cam["poses"] = sorted([new if q is old else q for q in cam["poses"]], key=lambda q: q["frame"])
    _written(core, tm)
    return new


def matched(core):
    """The board decides (timing.sync_boards): poses whose image no longer lies on any board of a shot note
    drop out (cameras without a pose entirely); a camera belongs to the note on whose board its images lie. Call it
    after writing boards of shot notes or removing a shot note – in the same step. -> changed?"""
    tm = snapshot(core)
    at, where = {}, {}
    gn = tm.get("global_note") or {}
    for nd in [gn] + list(tm.get("notes") or ()):
        for e in (nd.get("board") or {}).get("items") or ():
            ref = timing.shot_ref(e)
            if ref is not None:
                at.setdefault(ref[0], set()).add(ref[1])
                where.setdefault(ref[0], nd.get("id", SHOT_NOTE))
    cams = []
    for cam in tm["cams"]:
        poses = [p for p in cam["poses"] if p.get("id") in at.get(cam.get("id"), ())]
        if poses:
            cams.append(dict(cam, poses=poses, note=where[cam["id"]]))
    if cams == tm["cams"]:
        return False
    tm["cams"] = cams
    _written(core, tm)
    return True


# ------------------------------------------------------------------------------------------------ Flipbook

def flipbook_plane_created(core, middle, u, v, size):
    """New flipbook plane through middle, spanned by u and v (orthogonal, length 1), edge length size – together with the
    line object for its drawings. -> (id of the plane, id of the line object)"""
    names = {o.name for o in core.objects.values() if o.kind == "plane"}
    n = 1
    while f"Flipbook {n}" in names:
        n += 1
    u, v = np.asarray(u, float), np.asarray(v, float)
    eid = core.new_id()
    core.write(eid, kind="plane", name=f"Flipbook {n}", transform=model.Transform(np.column_stack([u, v, np.cross(u, v)]),
                                                                           np.asarray(middle, float)),
                  settings={"size_u": float(size), "size_v": float(size), "flipbook": True})
    return eid, drawing_object(core, eid)


def drawing_object(core, eid):
    """Id of the line object with the drawings of the flipbook plane eid – if there is none, it is created (it is
    named like the plane)."""
    o = painting.flipbook_object(core, eid)
    if o is not None:
        return o.id
    oid = core.new_id()
    core.write(oid, kind="lines", name=core.objects[eid].name, settings={"flipbook": eid})
    return oid


def _empty_set(core, eid, images):
    e = core.objects[eid]
    core.write(eid, settings=dict(e.settings, blank_keys=sorted(int(k) for k in images)))


def _empty(core, eid):
    return {int(k) for k in core.objects[eid].settings.get("blank_keys") or ()}


def empty_drawing(core, eid, image):
    """Empty drawing at image: the plane is empty from there on (something vanishes)."""
    _empty_set(core, eid, _empty(core, eid) | {int(image)})


def drawing_shifted(core, eid, src, after):
    """The drawing of plane eid from image src to image after (change timing without repainting). Whether there is
    one at after already is checked by the caller (otherwise both would belong to after)."""
    src, after = int(src), int(after)
    je = {}
    for oid, s in painting.drawings(core, eid).get(src, []):
        je.setdefault(oid, set()).add(s.id)
    for oid, ids in je.items():
        o = core.objects[oid]
        core.write(oid, paint=tuple(replace(s, data=dict(s.data, frame=after)) if s.id in ids else s for s in o.paint))
    empty = _empty(core, eid)
    if src in empty:
        _empty_set(core, eid, (empty - {src}) | {after})


def drawing_removed(core, eid, image):
    """Delete the drawing of plane eid at image (its paint strokes and the empty drawing) – the previous one then
    applies for longer."""
    image = int(image)
    strokes = [(oid, s.id) for oid, s in painting.drawings(core, eid).get(image, [])]
    if strokes:
        delete.deleted(core, lines=strokes)
    empty = _empty(core, eid)
    if image in empty:
        _empty_set(core, eid, empty - {image})
