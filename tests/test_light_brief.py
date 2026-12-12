"""Mule Default since v0.99.305 is the light brief (brief_recipes/mule_light): it says what is built, not how. An export
brings START_HERE.md, CONTRACT.md, LESSONS.md, the library lessons/, one-line entry files for every agent program, the
measuring tools in the work folder – and no hooks, roles or levels. The earlier package stays choosable as Mule Legacy
under its old id "default", so lock files of older briefs still name exactly it and their review rounds go on with it."""
import json
import os
import shutil
import tempfile

from tests.harness import H
from tests.test_brief_content import _scene
from tests import core_build as ka
from tests.test_recipes import _user
from sketch_machine import brief, brief_v4, recipes, review_round
from sketch_machine.brief_dialog import autoprompt

ENTRY = "Read `START_HERE.md` first – it leads to the brief and the contract.\n"
LEGACY_ONLY = ("rules.md", "levels.md", "conductor.md", "roles", ".claude/hooks", ".claude/agents", ".claude/skills")


def _export_light(h, root, name="bike"):
    sc = _scene(h)
    ka.task(sc, {"task": "Build the bike"})  # no recipe chosen: Mule Default
    folder = os.path.join(root, f"{name}_brief")
    files = brief.export(sc, h.v, folder, name)
    return sc, folder, files


def test_light_export_brings_the_contract_and_no_hooks(h: H):
    root = tempfile.mkdtemp(prefix="light_")
    _sc, folder, files = _export_light(h, root)
    work = brief_v4.work_dir(folder)
    for f in ("START_HERE.md", "CONTRACT.md", "LESSONS.md", "lessons/subd_surfaces.md", "lessons/scenes_and_export.md",
              "CLAUDE.md", "AGENTS.md", "GEMINI.md", "project.md", "brief.md", "brief.json", "scene.usd",
              ".claude/settings.json", recipes.LOCK_FILE):
        assert f in files and os.path.isfile(os.path.join(folder, *f.split("/"))), f
    for f in LEGACY_ONLY:
        assert not os.path.exists(os.path.join(folder, *f.split("/"))), f"no {f} in a light brief"
    for f in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
        assert open(os.path.join(folder, f), encoding="utf-8").read() == ENTRY, f"{f}: one line, no rules"
    settings = json.load(open(os.path.join(folder, ".claude", "settings.json"), encoding="utf-8"))
    assert "hooks" not in settings and "statusLine" not in settings
    assert settings["permissions"]["additionalDirectories"] == [work.replace(os.sep, "/")]
    assert recipes.summary(recipes.default())["hooks"] == [], "no hook commands at all"
    lock = recipes.read_lock(folder)
    assert lock["id"] == recipes.DEFAULT_ID == "mule_light" and lock["name"] == "Mule Default"
    assert brief_v4.recipe_of(folder).id == "mule_light"
    # the tools come from Mule Legacy's kits, one copy; their own guide on top
    for f in ("README_FIRST.md", "sketch_overlay/sketch_overlay.py", "subd_topology/README.md", "vis_map/vis_map.py"):
        assert os.path.isfile(os.path.join(work, "tools", *f.split("/"))), f
    start = open(os.path.join(folder, "START_HERE.md"), encoding="utf-8").read()
    assert "“bike”" in start and work.replace(os.sep, "/") in start and "{{" not in start
    assert "`lessons/`" in start and "`review_rounds/`" in start
    contract = open(os.path.join(folder, "CONTRACT.md"), encoding="utf-8").read()
    assert "## The seven commitments" in contract and contract.count("\n7. **") == 1
    assert "submarine" not in contract.lower() and "For this test only" not in contract
    lessons = open(os.path.join(folder, "LESSONS.md"), encoding="utf-8").read()
    assert "lessons/subd_surfaces.md" in lessons and "submarine" not in lessons.lower()
    assert "harbour" not in lessons.lower() and len(lessons.splitlines()) < 40, "short reading"
    project = open(os.path.join(folder, "project.md"), encoding="utf-8").read()
    assert "**In one sentence:** Build the bike" in project and "`CONTRACT.md`" in project and "{{" not in project
    assert work.replace(os.sep, "/") in project
    # the live folder for a Live Review in Mule (05.12.): made with the export, project.md points at it, Mule uses it
    live_dir = os.path.join(work, "live")
    for f in ("README.md", "mule_live.py", "parts", "versions", "feedback"):
        assert os.path.exists(os.path.join(live_dir, f)), f
    assert brief_v4.live_dir(folder) == live_dir and "`live/`" in project and "`live/README.md`" in project
    from sketch_machine import live
    was = h.w.last_brief
    h.w.last_brief = folder
    try:
        assert os.path.normcase(live.brief_folder(h.w)) == os.path.normcase(live_dir), "a scene with a brief: no choosing"
    finally:
        h.w.last_brief = was
    for word in ("rules.md", "conductor.md", "gate.conf", "SET: level", "round_qc", "QC"):
        assert word not in project, f"no process of the package in project.md: {word}"
    md = open(os.path.join(folder, "brief.md"), encoding="utf-8").read()
    assert "`CONTRACT.md`" in md and "`conductor.md`" not in md and "rule 9" not in md
    assert "commitment 2" in md, "the reading aid points at the contract for how closely lines bind"
    shutil.rmtree(root, ignore_errors=True)


def test_short_first_message_and_units_map(h: H):
    """The first message is short (commitment 1, FIRST_MESSAGE.md): the run brief goes to plan.md; the work folder's
    units_map.py colours the colour-ID maps by the division - one overview picture instead of piece names."""
    import subprocess
    import sys
    from PySide6.QtGui import QColor, QImage
    root = tempfile.mkdtemp(prefix="light_units_")
    _sc, folder, files = _export_light(h, root)
    assert "FIRST_MESSAGE.md" in files
    contract = open(os.path.join(folder, "CONTRACT.md"), encoding="utf-8").read()
    assert "`plan.md`" in contract and "short first message" in contract and "plan_confirmed_RR.md" in contract
    start = autoprompt("bike", folder, {})
    assert "plan.md" in start and "FIRST_MESSAGE.md" in start
    tool = os.path.join(brief_v4.work_dir(folder), "tools", "units_map.py")
    assert os.path.isfile(tool)
    data = json.load(open(os.path.join(folder, "brief.json"), encoding="utf-8"))
    parts = [e["part"] for e in data["id_colors"]]
    assert parts, data["id_colors"]
    units = os.path.join(root, "units.json")
    json.dump({"Wing": parts[:1], "Gone": ["M99"]}, open(units, "w", encoding="utf-8"))
    out = os.path.join(root, "pics")
    run = subprocess.run([sys.executable, tool, folder, units, "--out", out], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr + run.stdout
    assert "M99" in run.stdout, "what the maps can't show is named"
    cam = next(c for c in data["cameras"] if c.get("id_image"))
    img = QImage(os.path.join(out, f"units_{cam['id']}.png"))
    ids = QImage(os.path.join(folder, cam["id_image"]))
    assert img.width() == ids.width() + 260, "picture plus legend column"
    first = QColor(data["id_colors"][0]["color"]).rgb() & 0xFFFFFF
    spot = next(((x, y) for y in range(0, ids.height(), 3) for x in range(0, ids.width(), 3)
                 if (ids.pixel(x, y) & 0xFFFFFF) == first), None)
    assert spot is not None
    c = QColor(img.pixel(*spot))
    assert c.red() > c.blue() + 60, ("first piece in the first palette colour (orange)", c.getRgb())
    run = subprocess.run([sys.executable, tool, folder, units, "--out", out, "--only", parts[0]],
                         capture_output=True, text=True)
    assert run.returncode == 0 and os.path.isfile(os.path.join(out, f"only_{parts[0]}_{cam['id']}.png")), run.stderr
    # the frame line always names time and budget; the first round's frozen plan has a fixed name
    shape = open(os.path.join(folder, "FIRST_MESSAGE.md"), encoding="utf-8").read()
    assert "time and budget always" in contract and "time and budget always" in shape
    assert "RR = 00 for the first round, otherwise the review round number" in contract
    readme = open(os.path.join(brief_v4.work_dir(folder), "tools", "README_FIRST.md"), encoding="utf-8").read()
    assert "`python tools/units_map.py --help`" in readme, "run from the work folder, as the README says"
    shutil.rmtree(root, ignore_errors=True)


def test_first_message_comes_first(h: H):
    """The first message within minutes (11.12.: a run sent it after 22 minutes - spec, audit and gate helpers ran
    before it): the contract, START_HERE.md, FIRST_MESSAGE.md and LESSONS.md say what is read before it, and that the
    library, helpers and checks come after the artist's answer; project.md names the pictures for the first message."""
    root = tempfile.mkdtemp(prefix="light_first_")
    _sc, folder, _files = _export_light(h, root)
    read = lambda f: open(os.path.join(folder, f), encoding="utf-8").read()  # noqa: E731
    contract, start, shape, lessons, project = (read(f) for f in (
        "CONTRACT.md", "START_HERE.md", "FIRST_MESSAGE.md", "LESSONS.md", "project.md"))
    one = contract[contract.index("1. **Understand"):contract.index("\n2. **")]
    rule = one[one.index("**The first message comes within minutes:**"):one.index("**`plan.md`**")]
    assert "the artist's answer is its check" in rule
    before, after = rule.split("Everything else")
    for f in ("`FIRST_MESSAGE.md`", "`project.md`", "`brief.md`", "`LESSONS.md`", "`plan.md`"):
        assert f in before, f"read or written before the first message: {f}"
    for f in ("`lessons/`", "helpers", "checks of `plan.md` or the message", "commitment 5"):
        assert f in after and f not in before, f"after the artist's answer: {f}"
    assert one.index("within minutes") < one.index("Nothing is built before the artist confirms")
    assert "within minutes" in start and "after the artist's answer" in start
    assert "after the artist's answer, open one only when your build touches" in start, "lessons/ after the answer"
    assert "within minutes" in shape and "the artist's answer is its check" in shape
    assert "the first message has one check, the artist's answer" in lessons
    assert "## Pictures to open before your first message" in project
    for word in ("Claude", "Gemini", "Codex", "Antigravity", "teamwork"):
        assert word not in rule + shape + lessons, f"no product names in the recipe texts: {word}"
    shutil.rmtree(root, ignore_errors=True)


def _run_units_map(tool, *args):
    """units_map.py as in Mule's own Python: PySide6 but no Pillow, and no font folder set by anyone."""
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_FONTDIR"}
    env["PYTHONIOENCODING"] = "utf-8"
    code = ("import runpy, sys; sys.modules['PIL'] = None; sys.argv = sys.argv[1:]; "
            "runpy.run_path(sys.argv[0], run_name='__main__')")
    return subprocess.run([sys.executable, "-c", code, tool, *args], capture_output=True, text=True,
                          encoding="utf-8", env=env)


def test_units_map_holds_up(h: H):
    """units_map.py (check of v0.99.349): without Pillow the legend is readable text, not boxes; a piece name with
    "/" still gives a file; a picture that can't be saved is an error, not a success; units.json may carry a BOM; a
    string instead of a list is refused with a clear message; parts in no piece are visibly mid grey; --help shows
    the whole usage."""
    from PySide6.QtGui import QColor, QImage
    root = tempfile.mkdtemp(prefix="light_units2_")
    _sc, folder, _files = _export_light(h, root)
    tool = os.path.join(brief_v4.work_dir(folder), "tools", "units_map.py")
    data = json.load(open(os.path.join(folder, "brief.json"), encoding="utf-8"))
    parts = [e["part"] for e in data["id_colors"]]
    cam = next(c for c in data["cameras"] if c.get("id_image"))
    ids = QImage(os.path.join(folder, cam["id_image"]))
    w, row_h = ids.width(), 26
    out = os.path.join(root, "pics")
    units = os.path.join(root, "units.json")
    with open(units, "w", encoding="utf-8-sig") as fh:  # Notepad and PowerShell write a BOM
        json.dump({"Wing": parts[:1], "Tail": ["M98"], "Keel": ["M99"]}, fh)
    run = _run_units_map(tool, folder, units, "--out", out)
    assert run.returncode == 0, run.stderr + run.stdout
    img = QImage(os.path.join(out, f"units_{cam['id']}.png"))

    def ink(k):  # dark pixels of legend row k (k = -1: the title)
        y0 = 8 + row_h * (k + 1)
        return [(x - w, y - y0) for y in range(y0, y0 + row_h) for x in range(w + 38, w + 250)
                if QColor(img.pixel(x, y)).lightness() < 170]

    assert len(ink(-1)) > 20 and len(ink(0)) > 20, ("legend text drawn", len(ink(-1)), len(ink(0)))
    # rows 1 and 2: "Tail (not visible here)" and "Keel (not visible here)" - same length, other letters
    assert ink(1) and ink(1) != ink(2), "legend is readable text, not the same boxes for every letter"
    # parts in no piece: mid grey in the picture and a grey swatch in the legend (here: every part)
    json.dump({"Tail": ["M98"]}, open(units, "w", encoding="utf-8"))
    run = _run_units_map(tool, folder, units, "--out", out, "--camera", cam["id"])
    assert run.returncode == 0, run.stderr + run.stdout
    img = QImage(os.path.join(out, f"units_{cam['id']}.png"))
    keys = {QColor(e["color"]).rgb() & 0xFFFFFF for e in data["id_colors"]}
    spot = next(((x, y) for y in range(0, ids.height(), 3) for x in range(0, ids.width(), 3)
                 if (ids.pixel(x, y) & 0xFFFFFF) in keys), None)
    assert spot is not None, "a part is visible in the camera"
    c = QColor(img.pixel(*spot))
    assert 110 <= c.red() <= 190 and max(c.red(), c.green(), c.blue()) - min(c.red(), c.green(), c.blue()) < 12, (
        "part in no piece is mid grey", c.getRgb())
    sw = QColor(img.pixel(w + 21, 8 + row_h * 2 + 10))  # row 0: Tail (not visible here), row 1: in no piece
    assert 110 <= sw.red() <= 190 and sw.red() == sw.green() == sw.blue(), ("grey swatch", sw.getRgb())
    # a piece name with "/" still gives the file it prints
    json.dump({"Wing/left": parts[:1], "Wing_left": parts[1:2]}, open(units, "w", encoding="utf-8"))
    run = _run_units_map(tool, folder, units, "--out", out, "--only", "Wing/left", "--camera", cam["id"])
    printed = [ln for ln in run.stdout.splitlines() if ln.endswith(".png")]
    assert run.returncode == 0 and printed and all(os.path.isfile(p) for p in printed), (run.returncode, run.stdout,
                                                                                        run.stderr)
    # ... and never the file of another name that looks the same once cleaned
    run2 = _run_units_map(tool, folder, units, "--out", out, "--only", "Wing_left", "--camera", cam["id"])
    printed2 = [ln for ln in run2.stdout.splitlines() if ln.endswith(".png")]
    assert run2.returncode == 0 and printed2 and set(printed2).isdisjoint(printed), ("own file per name", printed,
                                                                                     printed2)
    assert all(os.path.isfile(p) for p in printed + printed2)
    # a picture that can't be written is an error
    blocked = os.path.join(root, "blocked")
    os.makedirs(os.path.join(blocked, f"only_{parts[0]}_{cam['id']}.png"))
    run = _run_units_map(tool, folder, units, "--out", blocked, "--only", parts[0])
    assert run.returncode != 0 and "could not write" in run.stderr, (run.returncode, run.stdout, run.stderr)
    # a string instead of a list of part ids
    json.dump({"Hull": parts[0]}, open(units, "w", encoding="utf-8"))
    run = _run_units_map(tool, folder, units, "--out", out)
    assert run.returncode != 0 and "list" in run.stderr and "Hull" in run.stderr, (run.returncode, run.stderr)
    run = _run_units_map(tool, "--help")
    assert run.returncode == 0 and '{"Hull": ["M1", "M3"]' in run.stdout and "--only NAME" in run.stdout, run.stdout
    shutil.rmtree(root, ignore_errors=True)


def test_legacy_lock_stays_legacy(h: H):
    """A brief folder that locked the old Mule Default (id "default", name "Mule Default", an older version) stays
    with exactly that package: lookup, run marker, review-round sentence and package update are Mule Legacy's."""
    root = tempfile.mkdtemp(prefix="legacy_")
    sc = _scene(h)
    ka.task(sc, {})
    folder = os.path.join(root, "old_brief")
    os.makedirs(folder)
    brief_v4.install(folder, "old", recipes.legacy())
    lock_path = os.path.join(folder, recipes.LOCK_FILE)
    lock = json.load(open(lock_path, encoding="utf-8"))
    assert lock["id"] == "default"
    json.dump(dict(lock, name="Mule Default", version="v5.4"), open(lock_path, "w", encoding="utf-8"))  # as before
    r = brief_v4.recipe_of(folder)
    assert r.id == "default" and r.builtin and r.path == recipes.legacy().path
    with open(os.path.join(folder, "brief.json"), "w", encoding="utf-8") as fh:
        fh.write("{}")
    text = autoprompt("old", review_round.next_folder(folder), {"based_on": folder})
    assert "conductor.md" in text and "CONTRACT.md" not in text, "review-round sentence of the brief's recipe"
    pkg = brief_v4.update_package(folder, "old")
    assert pkg and pkg["recipe"].id == "default" and pkg["new"] == brief_v4.VERSION
    assert os.path.isfile(os.path.join(folder, "rules.md")) and not os.path.exists(os.path.join(folder, "CONTRACT.md"))
    assert json.load(open(lock_path, encoding="utf-8"))["id"] == "default"
    # briefs from before recipes (only .claude/package_version) are Mule Legacy too
    pre = os.path.join(root, "pre_brief")
    os.makedirs(os.path.join(pre, ".claude"))
    open(os.path.join(pre, ".claude", "package_version"), "w").write("v4.2")
    assert brief_v4.recipe_of(pre).id == "default"
    shutil.rmtree(root, ignore_errors=True)


def test_review_round_on_a_light_brief(h: H):
    """„Builds on“ a light brief: review.md and the chat sentence come from Mule Default – a new round under
    commitment 1, no rules, no hooks; a newer version of the recipe comes along with the round."""
    root = tempfile.mkdtemp(prefix="light_rr_")
    sc, base, _files = _export_light(h, root, "cart")
    ka.text_note(h, "Wheel", "Wheels bigger")
    target = review_round.next_folder(base)
    files = brief.export(sc, h.v, target, "cart", review_round=True)
    assert "review.md" in files and not os.path.exists(os.path.join(target, "CONTRACT.md"))
    md = open(os.path.join(target, "review.md"), encoding="utf-8").read()
    assert "not a new brief and not a new run" in md and "`CONTRACT.md` (commitment 1)" in md
    assert "„Wheel“" in md and "rules" not in md and "hooks" not in md and "level" not in md
    text = autoprompt("cart", target, {"based_on": base})
    assert "review.md" in text and "CONTRACT.md" in text and "GATE STATUS" not in text and "Builder" not in text
    # an older Mule Default in the brief: the round brings the newer one, with its changes
    lock_path = os.path.join(base, recipes.LOCK_FILE)
    lock = json.load(open(lock_path, encoding="utf-8"))
    json.dump(dict(lock, version="v0.9"), open(lock_path, "w", encoding="utf-8"))
    open(os.path.join(base, "CONTRACT.md"), "w", encoding="utf-8").write("old contract\n")
    target2 = review_round.next_folder(base)
    brief.export(sc, h.v, target2, "cart", review_round=True)
    md2 = open(os.path.join(target2, "review.md"), encoding="utf-8").read()
    assert f"## The brief's files were updated: Mule Default v0.9 → {recipes.default().version}" in md2
    assert "## v1.0" in md2 and "rules were updated" not in md2
    assert "The seven commitments" in open(os.path.join(base, "CONTRACT.md"), encoding="utf-8").read()
    shutil.rmtree(root, ignore_errors=True)


def test_borrowed_files_only_from_recipes_that_come_with_mule(h=None):
    """„@<id>/…“ in [files] takes a file of a recipe that comes with Mule (one copy of a shared kit) – never one of
    the user's recipes, never a path out of it."""
    root = _user()

    def mk(name, files):
        p = os.path.join(root, name)
        os.makedirs(os.path.join(p, "t"))
        open(os.path.join(p, "t", "s.md"), "w", encoding="utf-8").write("ok\n")
        with open(os.path.join(p, "recipe.toml"), "w", encoding="utf-8") as fh:
            fh.write(f"id='{name}'\n[templates]\nstart='t/s.md'\n[files]\n{files}")
        return recipes.Recipe(p)

    good = mk("borrow", "'@default/tools/vis_map/' = 'work/tools/vis_map/'\n'@mule_light/CONTRACT.md' = 'brief/C.md'\n")
    assert good.ok, good.problems
    targets = [t for _s, t in recipes.plan(good)]
    assert "work/tools/vis_map/vis_map.py" in targets and "brief/C.md" in targets
    for k, src in enumerate(("@default/../recipes.py", "@borrow/t/s.md", "@nobody/x.md", "@default/", "@/x")):
        r = mk(f"bad{k}", f"'{src}' = 'brief/x.md'\n")
        assert not r.ok, f"accepted {src!r}"
    _user()
