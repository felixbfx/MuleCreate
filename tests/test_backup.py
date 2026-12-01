"""Automatic backup (folder "backups" next to the scene, only on changes, settings) and "Recently opened"."""
import os
import tempfile

import numpy as np

from tests.harness import H, ROOT, Qt
from sketch_machine import backup
from sketch_machine.core import file, read, model


def _scene_file(h: H):
    """Saved scene with one stroke in a fresh folder -> path."""
    h.new_scene()
    h.stroke_world(np.array([[-1.0, 0, 0], [1.0, 0.5, 0]]))
    path = os.path.join(tempfile.mkdtemp(), "probe.sketch.json")
    h.w.path = path
    assert h.w.save_scene()
    return path


def test_backup_only_on_change_in_the_folder_next_to_the_scene(h: H):
    path = _scene_file(h)
    assert h.w.auto_backup() is None, "saved and unchanged: no backup"
    h.stroke_world(np.array([[-1.0, 1, 0], [1.0, 1.5, 0]]))
    target = h.w.auto_backup()
    assert target and os.path.dirname(target) == os.path.join(os.path.dirname(path), "backups")
    assert os.path.basename(target).startswith("probe_") and target.endswith(".mule")
    assert h.sc.dirty, "the backup does not save the scene (it stays unsaved)"
    assert h.w.auto_backup() is None, "nothing changed since the last backup: no second one"
    core = file.open_scene(target)[0].core
    assert sum(len(o.geo.lines) for o in read.line_objects(core)) == 2, "the backup can be opened and has the new stroke"
    assert backup.backups(path) == [target]


def test_backup_in_the_background_packs_the_state_of_the_moment(h: H):
    """Tempo 2: the main thread takes only the snapshot of the scene (refs to its immutable blocks); tree,
    packing and writing run in the background. If the scene keeps being written while the backup runs, the backup contains
    the state from triggering – bit for bit the same as when writing in the foreground."""
    from sketch_machine import scenefile
    path = _scene_file(h)
    h.stroke_world(np.array([[-1.0, 1, 0], [1.0, 1.5, 0]]))
    box, gate = [], __import__("threading").Event()
    scenefile.WRITER.submit(gate.wait)  # (the writer is busy: the backup runs only after the next stroke)
    backup.write_async(h.sc, path, {"views": {}}, None, lambda t, d: box.append((t, d)), now=1_700_000_000)
    h.stroke_world(np.array([[-1.0, 2, 0], [1.0, 2.5, 0]]))
    gate.set()
    scenefile.WRITER.wait()
    target, digest = box[0]
    core = file.open_scene(target)[0].core
    assert sum(len(o.geo.lines) for o in read.line_objects(core)) == 2, "the state from triggering, without the third stroke"
    h.key(Qt.Key_Z, Qt.ControlModifier)  # (back to the state from triggering; the id counter keeps going)
    front, _ = backup.write(h.sc, path, {"views": {}}, None, now=1_700_000_060)
    objects = lambda f: scenefile.pack(model.as_tree(file.open_scene(f)[0].core.snapshot())["objects"]).digest()
    assert objects(front) == objects(target), "differs from the foreground"


def test_converted_scene_knows_where_it_belongs(h: H):
    """Review G4, N4: a converted scene (file of an older Mule) stands from opening on for <Name>_kern.mule
    next to the old file (Session.location): backups lie there under this name, the brief export goes into this
    folder, title and name carry it. Saving suggests it and never overwrites the old file. Cleaning up
    the backups applies per scene."""
    import shutil
    from sketch_machine import app as app_mod
    folder = tempfile.mkdtemp()
    src = os.path.join(folder, "alt.mule")
    shutil.copyfile(os.path.join(ROOT, "tests", "scenes_alt", "fassung_6.mule"), src)
    before = open(src, "rb").read()
    h.w.load_path(src)
    sc = h.sc
    location = os.path.join(folder, "alt_kern.mule")
    assert h.w.path is None and sc.source == src and sc.location == location, (h.w.path, sc.source, sc.location)
    assert h.w.scene_base() == "alt_kern" and h.w.windowTitle().startswith("alt_kern.mule")
    h.stroke_world(np.array([[-1.0, 1, 0], [1.0, 1.5, 0]]))
    target = h.w.auto_backup()
    assert target and os.path.dirname(target) == os.path.join(folder, "backups"), target
    assert os.path.basename(target).startswith("alt_kern_"), target
    suggestion = []
    keep = app_mod.QFileDialog.getSaveFileName
    app_mod.QFileDialog.getSaveFileName = lambda *a, **k: (suggestion.append(a[2]), ("", ""))[1]
    try:
        assert not h.w.save_scene(), "abgebrochen"
    finally:
        app_mod.QFileDialog.getSaveFileName = keep
    assert suggestion == [location], suggestion
    h.w.path = src  # (like "Save as" onto the old file)
    try:
        h.w.save_scene(quiet=True)
    except file.OldVersion:
        pass
    else:
        raise AssertionError("the old file was overwritten")
    h.w.path = None
    assert open(src, "rb").read() == before
    # a second converted scene in the same folder: own backups, cleaning up one leaves the other
    two = os.path.join(folder, "zwei.mule")
    shutil.copyfile(src, two)
    h.w.load_path(two)
    for k in range(3):
        h.stroke_world(np.array([[-1.0, k, 0], [1.0, k + 0.5, 0]]))
        backup.write(h.sc, h.sc.location, now=1_700_000_000 + 60 * k, keep=2)
    assert len(backup.backups(os.path.join(folder, "zwei_kern.mule"))) == 2
    assert backup.backups(location) == [target], "cleaning up one scene deleted the backups of the other"
    brief = h.w.export_brief_to(None)
    assert brief == os.path.join(folder, "zwei_kern_brief") and os.path.isfile(os.path.join(brief, "brief.md")), brief
    h.w.last_brief = None
    shutil.rmtree(folder, ignore_errors=True)
    return "backups, brief and name under <Name>_kern, source unchanged"


def test_old_backups_are_thinned_out(h: H):
    path = _scene_file(h)
    for k in range(5):
        h.stroke_world(np.array([[-1.0, k, 0], [1.0, k + 0.5, 0]]))
        backup.write(h.sc, path, now=1_700_000_000 + 60 * k)
    backup.prune(path, keep=3)
    left = backup.backups(path)
    assert len(left) == 3 and left == sorted(left, reverse=True)


def test_settings_and_timer(h: H):
    assert backup.enabled() and backup.minutes() == 10, "default: on, every 10 minutes"
    backup.set_options(True, 3)
    h.w._restart_backup_timer()
    assert h.w._backup_timer.isActive() and h.w._backup_timer.interval() == 3 * 60 * 1000
    backup.set_options(False, 3)
    h.w._restart_backup_timer()
    assert not h.w._backup_timer.isActive()
    backup.set_options(True, 10)
    h.w._restart_backup_timer()


def test_recently_opened(h: H):
    backup.clear_recent()
    a = _scene_file(h)
    b = _scene_file(h)
    assert backup.recent()[:2] == [b, a], "most recently saved first"
    h.w.load_path(a)
    assert backup.recent()[0] == a, "opening moves it to the front, without duplicates"
    assert len(backup.recent()) == 2
    os.remove(b)
    assert backup.recent() == [a], "files that no longer exist drop out"
    h.w._fill_recent_menu()
    texts = [act.text() for act in h.w.recent_menu.actions()]
    assert any(os.path.basename(a) in t for t in texts)
    h.sc.dirty = False
    h.w.open_recent(a)
    assert h.w.path == a
