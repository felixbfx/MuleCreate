"""Automatic backups and recently opened scenes.

Backup: every N minutes (settings, default 10, can be turned off) a copy of the scene goes into the "backups" folder next to the
scene file (working folder) – only if something changed since the last backup. Unsaved scenes end up in
Documents/Mule/backups. The scene itself stays untouched: no save, no "saved" state, no videos
copied. The newest KEEP backups remain per scene. Backups of older Mule versions (before the core format, file
versions 1–6) are never counted and never deleted: they are the only way back to the old Mule for scenes that were
never converted.

Recently opened: list of recently opened or saved scenes (File menu).
"""
import glob
import hashlib
import json
import os
import time

from PySide6.QtCore import QStandardPaths

from . import assoc, prefs, scenefile

DEFAULT_MINUTES = prefs.default("backup_minutes")
MINUTES_RANGE = prefs.range_of("backup_minutes")
KEEP = prefs.default("backup_keep")  # this many backups remain per scene by default (Preferences: backup_keep)
FOLDER = "backups"
REVIEW_FOLDER = "review_backups"  # state before every submitted review (review.py)
REVIEW_KEEP = prefs.default("review_backup_keep")  # this many review backups per scene
REVIEW_KEEP_RANGE = prefs.range_of("review_backup_keep")
RECENT_MAX = 10


def _settings():
    return prefs.settings()


# --- Settings (prefs.py: Files & Backup) ---------------------------------------
def enabled():
    return prefs.get("backup_on")


def minutes():
    return prefs.get("backup_minutes")


def set_options(on, mins):
    prefs.put("backup_on", bool(on))
    prefs.put("backup_minutes", int(mins))


def review_keep():
    return prefs.get("review_backup_keep")


def set_review_keep(k):
    prefs.put("review_backup_keep", int(k))


# --- Backups -------------------------------------------------------------------
def home():
    """Where a scene without a file lives (new, unsaved): the default folder of the preferences, else Documents/Mule."""
    own = prefs.get("default_folder")
    if own:
        return own
    docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or os.path.expanduser("~")
    return os.path.join(docs, "Mule")


def folder_for(path, folder=FOLDER):
    """Backup folder: "backups" (or folder) next to the scene file (Session.location: for a converted scene, next to the
    old file under its new name); unsaved: Documents/Mule/backups."""
    if path:
        return os.path.join(os.path.dirname(os.path.abspath(path)), folder)
    return os.path.join(home(), folder)


def _base(path):
    return assoc.strip_ext(os.path.basename(path) if path else "unbenannt")


def write(scene, path, extra=None, last_hash=None, now=None, folder=FOLDER, keep=None, boards=None):
    """Write a backup of the scene if it changed since last_hash -> (file or None, hash).
    The session is not modified in the process (file.tree instead of file.save: it does not count as saved). folder/keep:
    another folder next to the scene and how many stay there (review backups; default: Preferences → backup_keep).
    boards: what the open note boards show and have not committed ({note id: values}, note_board.pending_boards) –
    it goes into the backup, not into the scene."""
    keep = prefs.get("backup_keep") if keep is None else keep
    return _write(_save_copy(scene, boards), path, extra, last_hash, now, folder, keep)


def _save_copy(scene, boards):
    """The save copy of the scene (file.save_copy), with the boards' state entered into the notes of a scratch scene
    made from the copy's blocks: the session itself is never written – no undo step, no number, no rebuild (review
    G5, B2: the backup timer committed the boards mid-word)."""
    from .core import file, model, notes
    ab = file.save_copy(scene)
    if not boards:
        return ab
    scratch = model.Scene.from_objects([model.Object(s.id, **dict(zip(model.PARTS, s[1:]))) for s in ab.core.objects])
    for nid, values in boards.items():
        notes.set_values(scratch, nid, **values)
    return ab._replace(core=scratch.snapshot()._replace(next=ab.core.next))


def _write(ab, path, extra, last_hash, now, folder, keep):
    """Pack, compare and write from a save copy of the scene (file.save_copy, immutable) -> (file or None,
    hash). Needs nothing from the scene itself: may run in the background."""
    from .core import file
    out = folder_for(path, folder)
    # paths (videos, meshes) relative to the backup folder – the copy opens directly
    data = file.tree(ab, out)
    if extra:
        data.update(extra)
    packed = scenefile.pack(data)
    digest = packed.digest()
    if digest == last_hash:
        return None, digest
    os.makedirs(out, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(now))
    target = os.path.join(out, f"{_base(path)}_{stamp}{assoc.EXT}")  # to open by double click
    scenefile.write_packed(target, packed)  # never a half-written file
    prune(path, keep, folder)
    return target, digest


def write_async(scene, path, extra, last_hash, done, now=None, folder=FOLDER, keep=None, boards=None):
    """Like write, but only the save copy of the scene (references to its immutable blocks) is taken on the main
    thread; tree, packing, comparing and writing run in the background (no stall at the automatic backup).
    done(file or None, hash) is called on the BACKGROUND THREAD – only put something down, the UI collects it. An
    error lands in scenefile.WRITER.errors."""
    ab = _save_copy(scene, boards)
    return scenefile.WRITER.submit(lambda: done(*_write(ab, path, extra, last_hash, now, folder, keep)))


def backups(path, folder=FOLDER):
    """Backups of a scene, newest first."""
    stem = os.path.join(glob.escape(folder_for(path, folder)), glob.escape(_base(path)) + "_????-??-??_??-??-??")
    found = [f for ext in (assoc.EXT, assoc.OLD_EXT) for f in glob.glob(stem + ext)]  # (older backups: .sketch.json)
    return sorted(found, key=lambda f: assoc.strip_ext(os.path.basename(f)), reverse=True)


def prune(path, keep=None, folder=FOLDER):
    """Keep the newest keep backups in the core format; older file versions are left alone (see above)."""
    from .core import file
    keep = prefs.get("backup_keep") if keep is None else keep
    for old in [f for f in backups(path, folder) if file.is_core_file(f)][keep:]:
        try:
            os.remove(old)
        except OSError:
            pass


# --- Recently opened ------------------------------------------------------------
def recent():
    """Recently opened scenes (newest first), only those still existing."""
    items = _settings().value("recent_files", [], type=list) or []
    return [p for p in items if isinstance(p, str) and os.path.isfile(p)]


def add_recent(path):
    path = os.path.abspath(path)
    norm = os.path.normcase(path)
    items = [p for p in (_settings().value("recent_files", [], type=list) or []) if os.path.normcase(p) != norm]
    _settings().setValue("recent_files", [path] + items[:RECENT_MAX - 1])


def clear_recent():
    _settings().setValue("recent_files", [])
