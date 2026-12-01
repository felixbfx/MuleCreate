"""Open and save: the file is the storage model (PLAN_2).

What is saved is the core as it is (model.as_tree: the same blocks, nothing derived), plus the operation state of the
session. The core format is opened directly (older core versions via model.from_tree, version rule there);
a file of versions 1-6 (Mule up to v0.99.304, prototypes of stage 2) goes through the converter once: the
frozen snapshot sketch_machine/legacy_1_6 reads it, core/from_legacy.py translates into the core. That is the one
entrance for old files. The core format is always what is saved; the program never overwrites the old file in doing so
(app.load_path: <name>_core.mule; app.save_scene_as: backup twin if the target is an old file).

Paths (imported meshes, videos of the note boards) are stored in the core relative to the folder of the session (Session.basis) and
in the file relative to it. The triangles of an imported mesh are not in the file: its geometry block
is loaded from the named file on opening (core/nets.loaded)."""
import collections
import os
import re

import numpy as np

from .. import light, scenefile
from ..i18n import tr
from . import model, nets
from . import fill_surface, curve_surface, loft_surface  # noqa: F401 - the surface kinds register in model.KINDS; without them a file reads no surface
from .session import Session


def empty():
    """The empty start scene: the three fixed drawing planes and the settings of the scene (object 0)."""
    x, y, z = np.eye(3)
    plane = lambda oid, name, u, v: model.Object(
        oid, kind="plane", name=name, transform=model.Transform(np.column_stack([u, v, np.cross(u, v)]), np.zeros(3)),
        settings=model.readonly_dict(model.readonly_tree({"preset": True, "size_u": 10.0, "size_v": 10.0})))
    scene = model.Object(0, kind="scene", settings=model.readonly_dict(model.readonly_tree(
        {"global_note": {"title": tr("Project"), "board": {}}, "sun": list(light.SUN_DEFAULT), "light_bands": 0,
         "assets": {}})))
    core = model.Scene.from_objects([scene, plane(1, tr("Ground (XZ)"), z, x), plane(2, "Front (XY)", x, y),
                                      plane(3, tr("Side (ZY)"), y, z)])
    return Session(core)


LARGE = 2_000_000  # bytes: from this size the computing processes start before reading (precompute.ready)


def open_scene(path):
    """Open a scene file -> (session, tree of the file - for the views under "views"). The core format
    (format "mule-core", up to version 3 "mule-kern") directly - the returned tree is the upgraded one; the file versions 1-6 via the converter (from_legacy.session_from_file).
    A file that cannot be opened reports model.Unreadable with one sentence for the artist (audit G4, N5:
    not "Expecting value: line 1 column 1") - regardless of where in reading it fails; a disk error
    (OSError) remains what it is."""
    path = os.path.abspath(path)
    from . import read, precompute
    if os.path.isfile(path) and os.path.getsize(path) > LARGE:
        precompute.ready()  # (the computing processes start while the file is being read)
    try:
        session, data = _open_scene(path)
    except (OSError, model.Unreadable):
        raise
    except Exception as exc:
        raise model.Unreadable(tr("„{0}“ cannot be opened: the file is damaged or not a Mule scene.")
                              .format(os.path.basename(path)) + f" ({type(exc).__name__}: {exc})") from exc
    # the shapes of the shown surfaces right away, on several processor cores (the file contains nothing derived)
    core = session.core
    precompute.shapes(core, lambda o, fl: not fl.settings.get("hidden") and not read.is_hidden(core, o))
    return session, data


def _open_scene(path):
    data = scenefile.read(path)
    if not isinstance(data, dict):
        raise ValueError(f"{type(data).__name__} instead of a tree")
    basis = os.path.dirname(path)
    if model.is_core(data):
        data = model.upgraded(data)  # (an older core version: its tree in the keys of today - also for "handling")
        warnings, missing = [], set()
        core = model.from_tree(data, mesh=lambda settings, name: nets.loaded(basis, settings, name, warnings, missing))
        session = Session(core, basis, data.get("handling"), path=path, source=path)
        session.warnings = warnings
        return session, data
    from . import from_legacy
    session = from_legacy.session_from_file(data, path)
    session.source = path  # (path stays None: saving asks for the name, Session.location proposes it)
    return session, data


# What goes from a session into the file, as an immutable state: the core (model.Snapshot), the folder of the
# session (paths in the core are relative to it) and the operation state
SaveCopy = collections.namedtuple("SaveCopy", "core basis handling")


def save_copy(session):
    """The snapshot of the session as it is now - only references, nothing computed (main thread). What builds the tree
    from it (tree) and packs it may run on another thread (backup.write_async)."""
    return SaveCopy(session.core.snapshot(), session.basis, session.handling())


def tree(ab, base_dir, videos=None):
    """The tree for the file from a snapshot (save_copy): the core as it is (model.as_tree), and the operation state. Only
    the paths of the meshes and videos are relative to the target folder. videos: {path of a video (absolute): its copy
    next to the file} - the copy goes into the file (save)."""
    out = model.as_tree(ab.core)
    out["handling"] = ab.handling
    videos = videos or {}
    absolute = lambda p: videos.get(os.path.normpath(os.path.join(ab.basis, p)),
                                   os.path.normpath(os.path.join(ab.basis, p)))

    def rel(p):
        try:
            return os.path.relpath(absolute(p), base_dir).replace("\\", "/")
        except ValueError:  # another drive
            return absolute(p).replace("\\", "/")

    def board(board):
        items = board.get("items") or ()
        if not any(it.get("video") for it in items):
            return board
        return {**board, "items": [{**it, "video": {**it["video"], "path": rel(it["video"]["path"])}}
                                   if it.get("video") else it for it in items]}

    named = model.named_images((d["kind"], d["settings"]) for d in out["objects"])
    for d in out["objects"]:
        e = d["settings"]
        if d["kind"] == "scene" and e.get("assets"):
            # Images that no board and no drawing plane names any more do not go into the file (in the core they stay
            # as long as an undo can bring them back)
            e["assets"] = {k: v for k, v in e["assets"].items() if k in named}
        if d["kind"] == "mesh" and e.get("path"):
            e["path"] = rel(e["path"])
        elif d["kind"] == "note" and e.get("board"):
            e["board"] = board(e["board"])
        elif d["kind"] == "scene":
            for holder in (e, e.get("timing") or {}):
                gn = holder.get("global_note")
                if gn and gn.get("board"):
                    gn["board"] = board(gn["board"])
            for nd in (e.get("timing") or {}).get("notes") or ():
                if nd.get("board"):
                    nd["board"] = board(nd["board"])
    return out


def _videos_carried(session, folder):
    """The videos of the note boards travel with the scene: one copy per video in folder/videos (video.adopt - if
    it is already there, it stays). -> {path in the core (absolute): copy}. The core itself stays untouched
    (saving is not an undo step); when opened, the file names the copy. If a video cannot be copied (disk
    full), it stays linked - with a warning."""
    from .. import video
    from . import read
    out = {}
    for it in read.videos(session):
        p = it["video"]["path"]
        if p in out or not os.path.isfile(p):
            continue
        try:
            out[p] = os.path.normpath(video.adopt(p, folder))
        except OSError as exc:
            session.warnings.append(f"{os.path.basename(p)}: {exc}")
    return out


OLD_FORMAT = "sketch-machine-scene"  # "format" of the file versions 1-6 (legacy_1_6/scene.FILE_FORMAT)


class OldVersion(OSError):
    """Saving onto a scene of an older Mule (versions 1-6): rejected (save)."""


class NoScene(OSError):
    """Saving onto an existing file that is not a readable Mule scene (damaged or another format):
    rejected (save)."""


def _format(path):
    """The "format" entry at the start of the file - or None. Only the start is read: "format" is the first
    entry of the tree (model.as_tree, likewise in the old Mule) - in the binary file right after the preamble
    (scenefile.MAGIC, length of the header)."""
    try:
        with open(path, "rb") as f:
            start = f.read(256)
    except OSError:
        return None
    if start.startswith(scenefile.MAGIC):
        start = start[len(scenefile.MAGIC) + 8:]
    m = re.match(rb'\s*\{\s*"format"\s*:\s*"([^"]{1,64})"', start)
    return m.group(1).decode("utf-8", "replace") if m else None


def is_core_file(path):
    """Is the file in the core format (any version)?"""
    return _format(path) in model.FORMATS


def save(session, path, extra=None):
    """Write the session into a file (extra: further entries of the tree, e.g. the views "views"); the
    videos of the boards come as a copy next to the file (_videos_carried).

    An existing file that is not in the core format is never overwritten: a scene of versions 1-6
    (OldVersion) - with it Felix can go back to the old Mule at any time; a file that is not a readable Mule scene
    (NoScene) - perhaps a damaged one whose remainder can still be rescued. Only an empty file (0 bytes) carries
    nothing and is overwritten. A converted scene gets its own name on the first save
    (Session.location proposes <name>_core.mule)."""
    if os.path.isfile(path) and os.path.getsize(path) and not is_core_file(path):
        name = os.path.basename(path)
        if _format(path) == OLD_FORMAT:
            raise OldVersion(tr("{0} is a scene from an older Mule. It is not overwritten – please save under "
                                 "another name.").format(name))
        raise NoScene(tr("{0} is not a readable Mule scene (damaged or another format). It is not overwritten – "
                            "please save under another name.").format(name))
    folder = os.path.dirname(os.path.abspath(path))
    data = tree(save_copy(session), folder, _videos_carried(session, folder))
    if extra:
        data.update(extra)
    scenefile.write(path, data)
    session.saved = session.core.rev
    session.path = path  # (the session now belongs to this file)
