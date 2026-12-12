"""From the image brief to the build brief in one folder (Felix, 2026-12-04): "Builds on" with another recipe changes the
brief's type, picking the brief folder itself updates it instead of nesting a second one, the build brief names the look
pictures the artist approved, and nothing a run wrote is lost."""
import json
import os
import shutil
import tempfile

from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

from tests import core_build as ka
from tests.harness import H
from tests.test_brief_content import _scene
from tests.test_recipes import _recipe, _user
from sketch_machine import brief, brief_dialog, brief_v4, recipes, review_round
from sketch_machine.brief_dialog import BriefDialog


def _read(*p):
    with open(os.path.join(*p), encoding="utf-8") as fh:
        return fh.read()


def _write(text, *p):
    os.makedirs(os.path.dirname(os.path.join(*p)), exist_ok=True)
    with open(os.path.join(*p), "w", encoding="utf-8") as fh:
        fh.write(text)


def _image_brief(h, root, name="harbour"):
    """Image brief with results: one approved picture per kind of name, the run's own script and a changed one."""
    sc = _scene(h)
    ka.task(sc, {"recipe": "mule_image"})
    folder = os.path.join(root, f"{name}_brief")
    brief.export(sc, h.v, folder, name)
    key = json.loads(_read(folder, "brief.json"))["cameras"][0]["id"].removeprefix("hero_")
    _write("png", folder, "image", "approved", f"{key}.png")
    _write("png", folder, "image", "approved", "global_mood.png")
    _write("no picture", folder, "image", "approved", "notes.txt")
    _write("png", folder, "gen", "01_a.png")
    _write("# changed by the run\n", folder, "image", "build_prompts.py")
    _write("# the run's words\n", folder, "CLAUDE.md")
    return sc, folder, key


def _kept(folder):
    out = {}
    top = os.path.join(brief_v4.work_dir(folder), recipes.KEPT_DIR)
    for d, _dirs, files in os.walk(top):
        for f in files:
            rel = os.path.relpath(os.path.join(d, f), top).replace(os.sep, "/")
            out[rel.split("/", 1)[1]] = _read(d, f)
    return out


def _check_build_brief(folder, key):
    assert recipes.read_lock(folder)["id"] == recipes.DEFAULT_ID
    assert "START_HERE.md" in _read(folder, "CLAUDE.md") and "Image brief" not in _read(folder, "project.md")
    md, project = _read(folder, "brief.md"), _read(folder, "project.md")
    data = json.loads(_read(folder, "brief.json"))
    assert [p["image"] for p in data["approved_pictures"]] == \
        sorted([f"image/approved/{key}.png", "image/approved/global_mood.png"], key=str.casefold)
    assert "## Approved look pictures (2)" in md and \
        f"same view of the sketch: `{data['cameras'][0]['image']}`" in md
    assert "Position, size and outline come from the sketch" in md and "notes.txt" not in md
    assert "**Approved look pictures:** 2 in `image/approved/`" in project
    assert "based_on" not in (data.get("task") or {})
    # results stay, with the scripts they were made with – also the changed one
    for f in ("image/approved/global_mood.png", "gen/01_a.png", "image/fal_image.py", "image/parts/bind.txt"):
        assert os.path.isfile(os.path.join(folder, *f.split("/"))), f
    assert _read(folder, "image", "build_prompts.py") == "# changed by the run\n"
    assert _kept(folder).get("brief/CLAUDE.md") == "# the run's words\n", "changed files are saved before they go"
    assert not any(f.endswith("_brief") for f in os.listdir(folder)) and not review_round.rounds(folder)


def test_folder_choice_never_nests(h=None):
    root = tempfile.mkdtemp()
    b = os.path.join(root, "a_brief")
    for f in ("brief.json", "brief.md"):
        _write("{}", b, f)
    _write("{}", b, "review_rounds", "review_01_2026-12-01", "brief.json")
    os.makedirs(os.path.join(b, "image", "approved"))
    for d in (b, os.path.join(b, "image", "approved"), os.path.join(b, "review_rounds"),
              os.path.join(b, "review_rounds", "review_01_2026-12-01")):
        assert review_round.export_target(d, "a") == b, d
        assert review_round.export_target(d, "a_004") == b, "also from a scene with another name"
    assert review_round.export_target(root, "a") == b, "the folder around it as always"
    assert review_round.export_target(root, "c") == os.path.join(root, "c_brief")
    shutil.rmtree(root)


def test_dialog_changes_the_type(h: H):
    _user()
    root = tempfile.mkdtemp()
    _sc, folder, _key = _image_brief(h, root)
    other = os.path.join(root, "new_brief")
    dlg = BriefDialog(None, {"based_on": folder}, 0, None, "harbour", other)
    combo = dlg.recipe_combo
    assert combo.currentData() == "mule_image" and dlg.round_folder() and not dlg.switch_folder(), \
        "without picking a recipe: review round with the brief's own"
    assert "recipe" not in dlg.values(), "which does not become the recipe for new briefs"
    combo.setCurrentIndex(combo.findData(recipes.DEFAULT_ID))
    assert dlg.switch_folder() == os.path.abspath(folder) and dlg.round_folder() is None
    assert "Mule Image" in dlg.based_on_info.text() and "Mule Default" in dlg.based_on_info.text()
    text = dlg.prompt.toPlainText()
    assert "START_HERE.md" in text and os.path.normpath(folder) in text and "review.md" not in text
    combo.setCurrentIndex(combo.findData("mule_image"))
    assert dlg.round_folder() and not dlg.switch_folder(), "back to its own recipe: review round again"
    # the other order: recipe first, then "Builds on" – the pick stays
    dlg = BriefDialog(None, {}, 0, None, "harbour", other)
    dlg.recipe_combo.activated.emit(dlg.recipe_combo.currentIndex())  # Mule Default, shown already, chosen again
    dlg.based_on.setText(folder)
    assert dlg.recipe_combo.currentData() == recipes.DEFAULT_ID and dlg.switch_folder()
    # not picked: follows the brief and goes back
    dlg = BriefDialog(None, {}, 0, None, "harbour", other)
    dlg.based_on.setText(folder)
    assert dlg.recipe_combo.currentData() == "mule_image" and dlg.round_folder()
    dlg.based_on.setText("")
    assert dlg.recipe_combo.currentData() == recipes.DEFAULT_ID
    # "Choose …": the folder around the brief and a folder inside it lead to the brief
    old = QFileDialog.getExistingDirectory
    try:
        for d in (root, os.path.join(folder, "image", "approved"), folder):
            QFileDialog.getExistingDirectory = staticmethod(lambda *a, _d=d, **k: _d)
            dlg._pick_based_on()
            assert dlg.based_on.text() == os.path.normpath(folder), d
    finally:
        QFileDialog.getExistingDirectory = old
    shutil.rmtree(root, ignore_errors=True)


def _export_in_app(h, name, based_on="", recipe=None, folder=None, answer=QMessageBox.Yes):
    """Ctrl+E with the dialog filled in -> (questions, infos, clipboard)."""
    asked, told, copied = [], [], [""]

    class Clipboard:  # never the real one: the artist may be copying something right now
        def setText(self, text):
            copied.append(text)
    clipboard = QApplication.clipboard
    keep = (brief_dialog.BriefDialog.exec, QFileDialog.getExistingDirectory, QMessageBox.question,
            QMessageBox.information, h.w.scene_base)

    def fill(dlg):
        dlg.based_on.setText(based_on)
        if recipe:
            k = dlg.recipe_combo.findData(recipe)
            dlg.recipe_combo.setCurrentIndex(k)
            dlg.recipe_combo.activated.emit(k)
        dlg.copy_prompt.setChecked(True)
        return QDialog.Accepted

    def pick(*a, **k):
        assert folder, "no folder picker expected"
        return folder
    try:
        brief_dialog.BriefDialog.exec = fill
        QFileDialog.getExistingDirectory = staticmethod(pick)
        QMessageBox.question = staticmethod(lambda _p, _t, text, *a: (asked.append(text), answer)[1])
        QMessageBox.information = staticmethod(lambda _p, _t, text, *a: told.append(text))
        h.w.scene_base = lambda: name
        QApplication.clipboard = staticmethod(Clipboard)
        h.w.export_brief()
    finally:
        QApplication.clipboard = clipboard
        (brief_dialog.BriefDialog.exec, QFileDialog.getExistingDirectory, QMessageBox.question,
         QMessageBox.information) = keep[:4]
        del h.w.scene_base
    return asked, told, copied[-1]


def test_all_ways_lead_to_the_same_build_brief(h: H):
    """The three ways the artist tried: "Builds on" + recipe, the brief folder itself, the folder around it."""
    _user()
    for way in ("builds on", "brief folder", "around"):
        root = tempfile.mkdtemp()
        _sc, folder, key = _image_brief(h, root)
        asked, told, text = _export_in_app(h, "harbour", folder if way == "builds on" else "", recipes.DEFAULT_ID,
                                           {"brief folder": folder, "around": root}.get(way))
        assert not asked, (way, asked)
        _check_build_brief(folder, key)
        assert len(told) == 1 and recipes.KEPT_DIR in told[0], way
        assert os.path.normpath(folder) in text and "START_HERE.md" in text, (way, text)
        assert sorted(os.listdir(root)) == ["harbour_brief", "work_harbour"], way
        shutil.rmtree(root, ignore_errors=True)


def test_after_the_switch_it_is_a_review_round_again(h: H):
    _user()
    root = tempfile.mkdtemp()
    sc, folder, _key = _image_brief(h, root)
    brief.export(sc, h.v, review_round.next_folder(folder), "harbour", review_round=True)  # a round of the image step
    _export_in_app(h, "harbour", folder, recipes.DEFAULT_ID)
    assert recipes.read_lock(folder)["id"] == recipes.DEFAULT_ID
    assert json.loads(_read(folder, "brief.json"))["rounds_before"] == 1
    assert review_round.previous(folder)[1] == os.path.abspath(folder), "compared with the new brief, not the old round"
    _asked, _told, text = _export_in_app(h, "harbour", folder)
    n, target = review_round.rounds(folder)[-1]
    assert n == 2 and "Compared with the last export (`../..`)" in _read(target, "review.md") and "review.md" in text
    assert review_round.previous(folder)[1] == target
    shutil.rmtree(root, ignore_errors=True)


def test_other_name_asks_before_updating(h: H):
    _user()
    root = tempfile.mkdtemp()
    _sc, folder, _key = _image_brief(h, root)
    before = _read(folder, "brief.md")
    asked, _t, _c = _export_in_app(h, "harbour_004", "", recipes.DEFAULT_ID, folder, QMessageBox.No)
    assert len(asked) == 1 and "harbour_004" in asked[0] and _read(folder, "brief.md") == before
    _export_in_app(h, "harbour_004", "", recipes.DEFAULT_ID, folder)
    assert "harbour_004" in _read(folder, "brief.md") and recipes.read_lock(folder)["id"] == recipes.DEFAULT_ID
    assert sorted(os.listdir(root)) == ["harbour_brief", "work_harbour"]
    shutil.rmtree(root, ignore_errors=True)


def test_switch_of_a_running_legacy_brief(h: H):
    """A run with hooks has begun: changing the type asks once, then really changes it; the run's files stay."""
    _user()
    root = tempfile.mkdtemp()
    sc = _scene(h)
    ka.task(sc, {"recipe": recipes.LEGACY_ID})
    folder = os.path.join(root, "x_brief")
    brief.export(sc, h.v, folder, "x")
    work = brief_v4.work_dir(folder)
    _write("started", work, "review", "gate", "agents.log")
    asked, _t, _c = _export_in_app(h, "x", folder, recipes.DEFAULT_ID, answer=QMessageBox.No)
    assert len(asked) == 1 and os.path.isfile(os.path.join(folder, "rules.md"))
    _export_in_app(h, "x", folder, recipes.DEFAULT_ID)
    assert recipes.read_lock(folder)["id"] == recipes.DEFAULT_ID and not os.path.exists(os.path.join(folder, "rules.md"))
    assert "hooks" not in json.loads(_read(folder, ".claude", "settings.json"))
    assert os.path.isfile(os.path.join(folder, "CONTRACT.md")) and _read(work, "review", "gate", "agents.log") == "started"
    shutil.rmtree(root, ignore_errors=True)


def test_exporting_again_saves_what_the_run_changed(h: H):
    """Same recipe, same folder: changed files go aside, unchanged ones do not pile up; a tool the run fixed stays."""
    _user()
    root = tempfile.mkdtemp()
    sc = _scene(h)
    ka.task(sc, {})
    folder = os.path.join(root, "x_brief")
    brief.export(sc, h.v, folder, "x")
    brief.export(sc, h.v, folder, "x")
    assert not _kept(folder), "nothing changed, nothing saved"
    tool = (brief_v4.work_dir(folder), "tools", "sketch_overlay", "sketch_overlay.py")
    _write("my contract\n", folder, "CONTRACT.md")
    _write("# fixed\n", *tool)
    saved = []
    brief.export(sc, h.v, folder, "x", saved=saved)
    assert _kept(folder) == {"brief/CONTRACT.md": "my contract\n"} and saved == ["brief/CONTRACT.md"]
    assert "seven commitments" in _read(folder, "CONTRACT.md") and _read(*tool) == "# fixed\n"
    assert "Approved look pictures" not in _read(folder, "project.md") + _read(folder, "brief.md")
    shutil.rmtree(root, ignore_errors=True)


def test_leave_and_project_md_of_an_earlier_recipe(h: H):
    """A recipe without a project template does not keep the old project.md; `leave` only under brief/."""
    root_r = _user()
    _recipe(root_r)
    p = os.path.join(root_r, "lean", "recipe.toml")
    toml = "\n".join(l for l in _read(p).splitlines() if not l.startswith("project "))
    _write(toml, p)
    r = recipes.Recipe(os.path.dirname(p))
    assert r.ok and "project" not in r.templates, r.problems
    root = tempfile.mkdtemp()
    sc, folder, _key = _image_brief(h, root)
    ka.task(sc, {"recipe": "lean"})
    brief.export(sc, h.v, folder, "harbour", switch=True)
    assert not os.path.exists(os.path.join(folder, "project.md"))
    assert "## Approved look pictures (2)" in _read(folder, "brief.md"), "whatever the recipe"
    for bad in ("work/x/", "brief/", "brief/../x"):
        _write(f"leave = ['{bad}']\n" + toml, p)
        assert not recipes.Recipe(os.path.dirname(p)).ok, bad
    _user()
    shutil.rmtree(root, ignore_errors=True)
