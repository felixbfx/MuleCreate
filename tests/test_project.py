"""Mule project (Felix 06.12.): File > New Mule Project lays out a project folder; a scene saved in it has its brief and
live folder in 05_built from the start, and brief export and Live Review find them without asking."""
import json
import os
import tempfile

import numpy as np

from sketch_machine import app, live, live_panel, project, review_round
from tests import core_build as ka
from tests.harness import H, line


def test_layout_and_finding_the_project(h=None):
    root = os.path.join(tempfile.mkdtemp(prefix="mule_project_"), "Boat")
    project.create(root)
    assert sorted(n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n))) == [n for n, _ in project.FOLDERS]
    assert json.load(open(os.path.join(root, project.MARKER), encoding="utf-8"))["name"] == "Boat"
    assert "04_mule/" in open(os.path.join(root, "README.md"), encoding="utf-8").read()
    with open(os.path.join(root, "README.md"), "w", encoding="utf-8") as f:
        f.write("mine")
    os.makedirs(os.path.join(root, "01_references", "maps"))
    project.create(root)  # again: nothing that is there is touched
    assert open(os.path.join(root, "README.md"), encoding="utf-8").read() == "mine"
    assert os.path.isdir(os.path.join(root, "01_references", "maps"))
    scene = os.path.join(root, "04_mule", "boat.mule")
    assert project.find(scene) == root and project.find(os.path.join(root, "05_built", "work_boat", "live")) == root
    assert project.find(os.path.dirname(root)) is None and project.find(tempfile.gettempdir()) is None
    assert project.brief_home(scene) == os.path.join(root, "05_built", "Boat_brief"), "named after the project"
    assert project.brief_home(os.path.join(root, "04_mule", "boat_REVIEW_002.mule")) == project.brief_home(scene)
    assert project.brief_home(os.path.join(tempfile.gettempdir(), "x.mule")) is None
    # the empty brief folder the project made is the export target itself, not a folder for a second brief inside it
    home = project.brief_home(scene)
    assert review_round.export_target(home, "Boat") == home
    assert project.export_target(scene, home, "boat") == home, "picked the project's brief folder"
    assert project.export_target(scene, os.path.dirname(home), "boat") == home, "picked 05_built"
    other = os.path.join(os.path.dirname(root), "elsewhere")
    assert project.export_target(scene, other, "boat") == os.path.join(other, "boat_brief"), "a second brief elsewhere"


def test_new_project_save_brief_and_live_review(h: H):
    h.new_scene()
    h.w.last_brief = None  # (a brief exported by an earlier test in this window)
    ka.line(h, ka.object(h), line([0, 0, 0], [1, 0, 0], 5))
    ka.done(h)
    base = tempfile.mkdtemp(prefix="mule_project_")
    root = os.path.join(base, "Boat")
    os.makedirs(root)
    scene = os.path.join(root, "04_mule", "Boat.mule")
    asked, folder = [], {"pick": root}
    dialogs = (app.QFileDialog.getExistingDirectory, app.QFileDialog.getSaveFileName)
    assert app.QFileDialog is live_panel.QFileDialog
    app.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: asked.append("folder?") or folder["pick"])
    app.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (asked.append(a[2]) or scene, ""))
    try:
        assert h.w.init_project_action.isEnabled()
        h.w.init_project_action.trigger()
        assert asked == ["folder?", os.path.join(root, "04_mule", "Boat.mule")], asked
        assert os.path.isfile(scene) and h.w.path == scene and project.find(scene) == root
        work_live = os.path.join(root, "05_built", "work_Boat", "live")
        assert os.path.isdir(os.path.join(root, "05_built", "Boat_brief")), "brief folder there from the first save"
        assert os.path.isfile(os.path.join(work_live, "README.md")) and os.path.isdir(os.path.join(work_live, "parts"))
        assert h.w.brief_start() == os.path.join(root, "05_built", "Boat_brief")
        assert "work_Boat" in h.w.live_panel._where(), h.w.live_panel._where()
        # Live Review before any brief: the project's live folder, no dialog
        asked.clear()
        folder["pick"] = ""
        h.w.live_panel.choose()
        assert not asked and h.w.live.active
        assert os.path.normcase(h.w.live.folder.path) == os.path.normcase(work_live)
        h.w.live.end()
        # the brief goes into the project's brief folder, its live folder is the same
        target = h.w.export_brief_to()
        assert os.path.normcase(target) == os.path.normcase(os.path.join(root, "05_built", "Boat_brief"))
        assert review_round.is_brief(target) and not os.path.isdir(os.path.join(target, "Boat_brief"))
        assert os.path.normcase(live.brief_folder(h.w)) == os.path.normcase(work_live)
        # a second scene of the project (Felix 07.12.: REVIEW_002 …) shares brief and work folder – no new ones
        scene2 = os.path.join(root, "04_mule", "Boat_REVIEW_002.mule")
        app.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (scene2, ""))
        assert h.w.save_scene_as() and h.w.path == scene2
        assert sorted(os.listdir(os.path.join(root, "05_built"))) == ["Boat_brief", "work_Boat"]
        assert h.w.brief_start() == os.path.join(root, "05_built", "Boat_brief")
        h.w.last_brief = None
        assert os.path.normcase(live.brief_folder(h.w)) == os.path.normcase(work_live)
        app.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (asked.append(a[2]) or scene, ""))
        # a folder with content: asked first; a folder inside a project: refused
        folder["pick"] = root
        h.w.init_project_action.trigger()  # (the same project again: no save dialog, nothing saved anew)
        assert asked == ["folder?"], asked
        folder["pick"] = os.path.join(root, "01_references")
        from sketch_machine.app import QMessageBox
        warned = []
        old_warn = QMessageBox.warning
        QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a[2]))
        try:
            assert h.w.init_project() is False and warned, "no project inside a project"
        finally:
            QMessageBox.warning = old_warn
        assert not os.path.isfile(os.path.join(root, "01_references", project.MARKER))
    finally:
        app.QFileDialog.getExistingDirectory, app.QFileDialog.getSaveFileName = [staticmethod(d) for d in dialogs]
        h.w.viewport.scene.path = None
