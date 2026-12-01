"""Timing (prototype): flipbook planes and timing cameras.

Everything holds, nothing is interpolated:
- A drawing on a flipbook plane applies from its frame until the next drawing of the same plane comes (even an
  empty one). Which frames have drawings is read at the core (core/read.drawing_images).
- A camera has poses (position, view direction, focal length) from one frame each; before the first one the first applies.
  Cameras run in parallel over the whole timeline (no cuts) and are attached to timing notes.

Pure data and calculations, no Qt: the records as the scene file carries them (Timing, TimingCam, Pose; read at the
core with core/read.shots, written with core/shots.py). The controls are in timing_ui.py and vp/timing_view.py.
"""
import bisect
import math
from dataclasses import dataclass, field

import numpy as np

START, END, FPS = 1001, 1100, 24  # VFX standard: starts at 1001
SENSOR_W = 36.0  # mm display: full-frame width, image format GATE (fitted horizontally)
GATE = 16 / 9  # image format of the timing cameras (viewfinder, images)
MM_RANGE = (8.0, 600.0)  # focal length slider (500 mm and more: almost orthographic)
CAM_COLOR = (0.33, 0.45, 0.58)  # default color of new cameras – tinting (categories) only by hand
CAM_COLORS = [(0.33, 0.45, 0.58), (0.78, 0.30, 0.25), (0.86, 0.58, 0.18), (0.36, 0.62, 0.32),
              (0.55, 0.38, 0.70), (0.25, 0.62, 0.66), (0.80, 0.42, 0.62), (0.45, 0.45, 0.45)]
CAM_SIZE_RANGE = (0.1, 5.0)  # icon size: global and per camera (factor)
ONION_FADE = 0.3  # onion skin: opacity of the previous drawing (when painting on you see what changes)
ONION_NEXT_FADE = 0.12  # … of the next drawing (only hinted)

# --- Focal length --------------------------------------------------------------
def mm_to_tan(mm):
    """Focal length (mm) -> tan of half the vertical angle of view in the image format GATE."""
    return (SENSOR_W / GATE) / 2 / max(float(mm), 1e-3)


def tan_to_mm(tan_half):
    return (SENSOR_W / GATE) / 2 / max(float(tan_half), 1e-9)


# --- Data -------------------------------------------------------------------
@dataclass(eq=False)
class Pose:
    """Pose of a camera from frame: camera state (Camera.state) and focal length. On the board of its shot note
    it appears as a screenshot (board entry with "shot": {"cam", "pose"})."""
    id: int
    frame: int
    target: np.ndarray
    dist: float
    rot: np.ndarray
    mm: float

    def state(self):
        return self.target.copy(), float(self.dist), self.rot.copy()

    def matches(self, state, tol=1e-6):
        target, dist, rot = state
        return (np.allclose(target, self.target, atol=tol * max(1.0, self.dist)) and abs(dist - self.dist) <= tol * max(1.0, self.dist)
                and np.allclose(rot, self.rot, atol=1e-6))


@dataclass(eq=False)
class TimingCam:
    id: int
    name: str
    poses: list = field(default_factory=list)  # sorted by frame, at least one
    color: tuple | None = None  # None = default color CAM_COLOR
    size: float = 1.0  # icon size (factor on the global camera size)
    note: int | None = None  # id of the shot note whose board holds its screenshots

    @property
    def rgb(self):
        return tuple(self.color) if self.color else CAM_COLOR


@dataclass(eq=False)
class Timing:
    """Shots: range, cameras and shot notes. Shot notes are notes like in the Notes tab (heading in space, leader
    lines to the flipbook planes, board) – only their own, separate from the normal ones."""
    start: int = START
    end: int = END
    fps: int = FPS
    frame: int = START  # the frame stored in a scene file of version 6; the current frame of a session is Session.image
    cam_size: float = 1.0  # global icon size of the cameras
    onion: bool = True
    interp: str = "step"  # export of the cameras: "step" (stepped, as in Mule) or "linear" (export dialog)
    notes: list = field(default_factory=list)  # shot notes
    global_note: object = None  # global shot note ("Global" panel, not in space)
    cams: list = field(default_factory=list)  # TimingCam, each attached to a note (cam.note)

    def all_notes(self):
        return [self.global_note] + list(self.notes)

    def note_by_id(self, nid):
        return next((n for n in self.all_notes() if n.id == nid), None)

    def cameras(self):
        """[(note, camera)] of all cameras – in note order (global first)."""
        order = {n.id: k for k, n in enumerate(self.all_notes())}
        cams = sorted(self.cams, key=lambda c: order.get(c.note, len(order)))
        return [(self.note_by_id(c.note) or self.global_note, c) for c in cams]

    def cams_of(self, note):
        return [c for c in self.cams if c.note == note.id]

    def camera_by_id(self, cid):
        return next((c for c in self.cams if c.id == cid), None)

    def note_of(self, cam):
        return self.note_by_id(cam.note) if cam is not None else None

    def clamp(self, frame):
        return int(min(max(int(frame), self.start), self.end))


# --- Cameras on the boards --------------------------------------------------
def shot_ref(entry):
    """(camera id, pose id) of a board entry or None."""
    s = entry.get("shot") if entry.get("kind") == "image" else None
    return (int(s["cam"]), int(s["pose"])) if s else None


def pose_by_id(cam, pid):
    return next((p for p in cam.poses if p.id == pid), None)


def sync_boards(tm):
    """The board is authoritative: poses whose screenshot is no longer on any board drop out (cameras without
    a pose entirely); a camera belongs to the note on whose board its images lie. Entries whose camera no
    longer exists become normal images. -> True if something changed."""
    seen, where, changed = {}, {}, False
    cams = {c.id: c for c in tm.cams}
    for note in tm.all_notes():
        items = note.board.get("items", [])
        fixed = None
        for k, entry in enumerate(items):
            ref = shot_ref(entry)
            if ref is None:
                continue
            cam = cams.get(ref[0])
            if cam is None or pose_by_id(cam, ref[1]) is None:
                fixed = fixed if fixed is not None else [dict(i) for i in items]
                fixed[k].pop("shot", None)
                continue
            seen.setdefault(cam.id, set()).add(ref[1])
            where.setdefault(cam.id, note.id)
        if fixed is not None:
            note.board = {**note.board, "items": fixed}
            changed = True
    keep = []
    for cam in tm.cams:
        poses = [p for p in cam.poses if p.id in seen.get(cam.id, ())]
        if len(poses) != len(cam.poses):
            cam.poses, changed = poses, True
        if not poses:
            changed = True
            continue
        if cam.note != where[cam.id]:
            cam.note, changed = where[cam.id], True
        keep.append(cam)
    tm.cams = keep
    return changed


# --- Cameras -----------------------------------------------------------------
def pose_index_at(cam, frame):
    """Index of the pose that applies at frame (before the first: the first)."""
    frames = [p.frame for p in cam.poses]
    return max(bisect.bisect_right(frames, int(frame)) - 1, 0)


def pose_at(cam, frame):
    return cam.poses[pose_index_at(cam, frame)] if cam.poses else None


def focal_dist(dist, mm_old, mm_new):
    """Distance that holds the framing when the focal length changes: the target point stays, the subject there stays
    the same size (only the perspective changes)."""
    return float(dist) * mm_to_tan(mm_old) / mm_to_tan(mm_new)


def clamp_mm(mm):
    return float(min(max(mm, MM_RANGE[0]), MM_RANGE[1]))


def pose_view(pose):
    """Camera of a pose in the format of the board screenshots (note_board.camera_view)."""
    return {"target": [round(float(x), 5) for x in pose.target], "dist": round(float(pose.dist), 5),
            "rot": [[round(float(x), 6) for x in row] for row in np.asarray(pose.rot, float)], "ortho": False}


def is_move(cam):
    """Move: more than one pose."""
    return len(cam.poses) > 1


def unique_cam_name(timing, base="Kamera"):
    names = {c.name for _, c in timing.cameras()}
    n = 1
    while f"{base} {n}" in names:
        n += 1
    return f"{base} {n}"


# --- Flipbook drawings ------------------------------------------------------
def held_key(frames, t):
    """Drawing that applies at t (last <= t), otherwise None – before the first drawing the plane is empty."""
    i = bisect.bisect_right(frames, int(t)) - 1
    return frames[i] if i >= 0 else None


def neighbor_keys(frames, t):
    """(previous, next) drawing around the one currently applying – for onion skin and ↑/↓."""
    shown = held_key(frames, t)
    if shown is None:
        return None, (frames[0] if frames else None)
    i = frames.index(shown)
    return (frames[i - 1] if i > 0 else None), (frames[i + 1] if i + 1 < len(frames) else None)


# --- Saving ---------------------------------------------------------------
def _r(a, digits=6):
    return [round(float(x), digits) for x in np.ravel(a)]


def pose_dict(p):
    return {"id": p.id, "frame": p.frame, "target": _r(p.target), "dist": round(float(p.dist), 6), "rot": _r(p.rot),
            "mm": round(float(p.mm), 4)}


def pose_from(d):
    """Pose from its entry in the scene file."""
    return Pose(int(d["id"]), int(d["frame"]), np.array(d["target"], float), float(d["dist"]),
                np.array(d["rot"], float).reshape(3, 3), float(d.get("mm", 35.0)))


def cam_from(d):
    """Camera from its entry in the scene file (poses sorted by frame)."""
    return TimingCam(int(d["id"]), d.get("name", "Kamera"), sorted((pose_from(p) for p in d.get("poses", [])),
                                                                  key=lambda q: q.frame),
                     tuple(d["color"]) if d.get("color") else None, float(d.get("size", 1.0)), d.get("note"))


def from_dict(data):
    """Timing from the scene file (without the notes). Entries without an id (early files) are numbered after the
    largest id present."""
    cams = [dict(c, poses=[dict(p) for p in c.get("poses", [])]) for c in data.get("cams", []) if c.get("poses")]
    all_items = [x for c in cams for x in [c] + c["poses"]]
    free = max((int(x.get("id") or 0) for x in all_items), default=0) + 1
    for x in all_items:
        if not x.get("id"):
            x["id"], free = free, free + 1
    t = Timing(int(data.get("start", START)), int(data.get("end", END)), int(data.get("fps", FPS)),
               int(data.get("frame", START)), float(data.get("cam_size", 1.0)), bool(data.get("onion", True)))
    t.frame = t.clamp(t.frame)
    t.interp = data.get("interp", "step") if data.get("interp") in ("step", "linear") else "step"
    t.cams = [cam_from(c) for c in cams]
    return t


def frustum(pose, size, aspect=GATE):
    """Pyramid of a pose in world coordinates: (tip, 4 corners of the image plane) – length size, opening from the
    focal length (long focal length = narrow, long pyramid)."""
    rot = np.asarray(pose.rot, float)
    right, up, back = rot[:, 0], rot[:, 1], rot[:, 2]
    eye = np.asarray(pose.target, float) + float(pose.dist) * back
    tv = mm_to_tan(pose.mm)
    th = tv * aspect
    center = eye - back * size
    corners = [center + right * (sx * th * size) + up * (sy * tv * size) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return eye, corners


def base_size(pose):
    """Base size of the camera icon in world units: a share of the distance to the target point (fits every scene)."""
    return max(float(pose.dist) * 0.12, 1e-3)


def pose_range_label(cam, pose, end):
    """“F1003–F1019”: frames in which the pose applies (until just before the next, the last until the end); a camera with
    only one pose is a still – only its frame."""
    if len(cam.poses) < 2:
        return frame_label(pose.frame)
    k = cam.poses.index(pose)
    last = cam.poses[k + 1].frame - 1 if k + 1 < len(cam.poses) else end
    return frame_label(pose.frame) if last <= pose.frame else f"{frame_label(pose.frame)}–{frame_label(last)}"


def frame_label(frame):
    return f"F{int(frame)}"


def gate_fit(tan_v, width, height):
    """Viewport (width x height) through a camera with vertical tan_v in the image format GATE: (tan_half of the viewport,
    rectangle of the image format in pixels (x, y, w, h)). Wider than GATE: the image format fills the height, otherwise the width."""
    aspect = width / max(height, 1)
    if aspect >= GATE:
        t = tan_v
        gh = float(height)
    else:
        t = tan_v * GATE / aspect
        gh = height * tan_v / t
    gw = gh * GATE
    return t, ((width - gw) / 2, (height - gh) / 2, gw, gh)


def vfov_deg(mm):
    return math.degrees(2 * math.atan(mm_to_tan(mm)))
