"""Kits that learn (kit_harvest.py, 2026-11-26): a run improves its copy of tools/subd_topology; at every export Mule
takes proven changes of every known run back into the recipe's kit, raises its version one step and merges LEARNED.md
by section. The package update of a running brief is three-way (recipes.install): what the run changed itself stays,
or is kept aside when the package changed it too."""
import json
import os
import shutil
import tempfile
import time

from tests.harness import H
from sketch_machine import kit_harvest, recipes

PROOF = "| pattern | r |\n|---|---|\n| loft | PASS |\n| seam | PASS |\n"


def _setup():
    root = tempfile.mkdtemp(prefix="kit_harvest_")
    own = os.path.join(root, "recipe", "tools", "subd_topology")
    os.makedirs(os.path.join(own, "proof"))
    for name, text in (("subd_patterns.py", "A = 1\n"), ("README.md", "readme\n"),
                       ("LEARNED.md", "# LEARNED\nintro\n\n## 2026-11-01 old – first\n- x\n"),
                       ("proof/PROOF.md", PROOF)):
        with open(os.path.join(own, name), "w", encoding="utf-8") as fh:
            fh.write(text)
    work = os.path.join(root, "work")
    shutil.copytree(own, os.path.join(work, "tools", "subd_topology"))
    os.makedirs(os.path.join(work, "__pycache__"), exist_ok=True)
    return root, os.path.join(root, "recipe"), work


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def test_unchanged_run_reports_nothing(h: H):
    root, rdir, work = _setup()
    _write(os.path.join(work, "tools", "subd_topology", "__pycache__", "x.pyc"), "b")
    assert kit_harvest.harvest(work, rdir) == []
    shutil.rmtree(root)


def test_unproven_change_stays_and_is_kept(h: H):
    root, rdir, work = _setup()
    run_kit = os.path.join(work, "tools", "subd_topology")
    _write(os.path.join(run_kit, "subd_patterns.py"), "A = 2\n")
    rep = kit_harvest.harvest(work, rdir)
    assert len(rep) == 1 and not rep[0]["taken"] and "no full selftest" in rep[0]["why"]
    assert open(os.path.join(rdir, "tools", "subd_topology", "subd_patterns.py")).read() == "A = 1\n"
    # selftest older than the change, or partial, or failing: still not taken
    _write(os.path.join(work, "review", "topo", "selftest", "PROOF.md"), "| loft | PASS |\n")
    rep = kit_harvest.harvest(work, rdir)
    assert not rep[0]["taken"] and "covers 1 patterns" in rep[0]["why"]
    _write(os.path.join(work, "review", "topo", "selftest", "PROOF.md"), PROOF.replace("seam | PASS", "seam | FAIL"))
    assert "FAIL rows: seam" in kit_harvest.harvest(work, rdir)[0]["why"]
    assert "not taken" in kit_harvest.markdown(rep)
    shutil.rmtree(root)


def test_proven_change_goes_back_and_learned_merges(h: H):
    root, rdir, work = _setup()
    run_kit = os.path.join(work, "tools", "subd_topology")
    own_kit = os.path.join(rdir, "tools", "subd_topology")
    _write(os.path.join(run_kit, "subd_patterns.py"), "A = 2\n")
    _write(os.path.join(run_kit, "new_pattern.py"), "B = 1\n")
    old = time.time() - 60
    for f in ("subd_patterns.py", "new_pattern.py"):
        os.utime(os.path.join(run_kit, f), (old, old))
    _write(os.path.join(work, "review", "topo", "selftest", "PROOF.md"), PROOF)
    # another run got its entry in first: both survive, the new one on top
    _write(os.path.join(own_kit, "LEARNED.md"),
           "# LEARNED\nintro\n\n## 2026-11-20 boat – other run\n- y\n\n## 2026-11-01 old – first\n- x\n")
    _write(os.path.join(run_kit, "LEARNED.md"),
           "# LEARNED\nintro\n\n## 2026-11-26 sub – flank slot\n- z\n\n## 2026-11-01 old – first\n- x\n")
    rep = kit_harvest.harvest(work, rdir, "sub")
    assert rep[0]["taken"], rep
    assert open(os.path.join(own_kit, "subd_patterns.py")).read() == "A = 2\n"
    assert os.path.isfile(os.path.join(own_kit, "new_pattern.py"))
    learned = open(os.path.join(own_kit, "LEARNED.md"), encoding="utf-8").read()
    assert learned.index("flank slot") < learned.index("other run") < learned.index("first")
    assert learned.count("## 2026-11-01") == 1 and learned.startswith("# LEARNED\nintro\n")
    assert "taken into Mule's own kit" in kit_harvest.markdown(rep)
    shutil.rmtree(root)


def test_default_recipe_ships_the_kit_and_skill(h: H):
    r = recipes.legacy()  # the kits live in Mule Legacy; Mule Default borrows them (one copy)
    assert os.path.normcase(os.path.abspath(recipes.kits_root(recipes.default()))) == \
        os.path.normcase(os.path.abspath(os.path.join(r.path, "tools")))
    kit = os.path.join(r.path, "tools", "subd_topology")
    for f in ("README.md", "LEARNED.md", "subd_patterns.py", "selftest.py", "topo_check.py", "proof/PROOF.md"):
        assert os.path.isfile(os.path.join(kit, f)), f
    assert os.path.isfile(os.path.join(r.path, "_claude", "skills", "subd-topology", "SKILL.md"))
    assert "Improve the kit" in open(os.path.join(kit, "README.md"), encoding="utf-8").read()


def _recipe_copy(root):
    """A throwaway copy of Mule Legacy, the recipe that holds the kits (never write into the real one)."""
    dst = os.path.join(root, "default_copy")
    shutil.copytree(recipes.legacy().path, dst, ignore=shutil.ignore_patterns("_runs", "__pycache__", "tests"))
    return recipes.Recipe(dst, builtin=True)


def test_three_way_package_update(h: H):
    root = tempfile.mkdtemp(prefix="kit_3way_")
    r = _recipe_copy(root)
    brief_dir, work = os.path.join(root, "x_brief"), os.path.join(root, "work_x")
    os.makedirs(brief_dir)
    tokens = {"project_name": "x", "work_dir": work, "brief_dir": brief_dir}
    recipes.install(r, brief_dir, work, tokens, True)
    lock = recipes.read_lock(brief_dir)
    assert lock["hashes"]["work/tools/vis_map/vis_map.py"]
    vm = os.path.join(work, "tools", "vis_map", "vis_map.py")
    ov = os.path.join(work, "tools", "sketch_overlay", "sketch_overlay.py")
    rules = os.path.join(brief_dir, "rules.md")
    with open(vm, "a", encoding="utf-8") as fh:
        fh.write("# run fix\n")  # the run fixed a tool; the package leaves it alone
    with open(ov, "a", encoding="utf-8") as fh:
        fh.write("# run fix\n")  # the run fixed this one, and so does the package
    with open(os.path.join(r.path, "tools", "sketch_overlay", "sketch_overlay.py"), "a", encoding="utf-8") as fh:
        fh.write("# package fix\n")
    with open(os.path.join(r.path, "rules.md"), "a", encoding="utf-8") as fh:
        fh.write("\nNew rule.\n")  # the run did not touch rules.md: the new one goes in
    merge = []
    recipes.install(recipes.Recipe(r.path, builtin=True), brief_dir, work, tokens, False, merge)
    assert open(vm, encoding="utf-8").read().endswith("# run fix\n")
    assert open(ov, encoding="utf-8").read().endswith("# package fix\n")
    assert open(rules, encoding="utf-8").read().endswith("New rule.\n")
    acts = {m["target"]: m for m in merge}
    assert acts["work/tools/vis_map/vis_map.py"]["action"] == "kept_run"
    rep = acts["work/tools/sketch_overlay/sketch_overlay.py"]
    assert rep["action"] == "replaced" and open(rep["backup"], encoding="utf-8").read().endswith("# run fix\n")
    assert "rules.md" not in " ".join(acts)
    assert "kept in" in kit_harvest.merge_markdown(merge)
    # a lock from before hashes: whatever differs is kept aside before it is replaced
    lock = recipes.read_lock(brief_dir)
    lock.pop("hashes")
    with open(os.path.join(brief_dir, recipes.LOCK_FILE), "w", encoding="utf-8") as fh:
        json.dump(lock, fh)
    merge = []
    recipes.install(recipes.Recipe(r.path, builtin=True), brief_dir, work, tokens, False, merge)
    assert [m["target"] for m in merge] == ["work/tools/vis_map/vis_map.py"] and merge[0]["action"] == "replaced"
    shutil.rmtree(root)


def test_every_export_learns_from_known_runs(h: H):
    root = tempfile.mkdtemp(prefix="kit_all_")
    r = _recipe_copy(root)
    old_version = r.version
    brief_dir, work = os.path.join(root, "boat_brief"), os.path.join(root, "work_boat")
    os.makedirs(brief_dir)
    recipes.install(r, brief_dir, work, {"work_dir": work}, True)
    kit_harvest.register(brief_dir, work, r.id)
    assert kit_harvest.harvest_all(r) == {}  # nothing changed yet
    kit = os.path.join(work, "tools", "subd_topology")
    with open(os.path.join(kit, "subd_patterns.py"), "a", encoding="utf-8") as fh:
        fh.write("# better fillet\n")
    old = time.time() - 60
    os.utime(os.path.join(kit, "subd_patterns.py"), (old, old))
    proof = open(os.path.join(r.path, "tools", "subd_topology", "proof", "PROOF.md"), encoding="utf-8").read()
    _write(os.path.join(work, "review", "topo", "selftest", "PROOF.md"), proof)
    out = kit_harvest.harvest_all(r)
    assert out[os.path.abspath(brief_dir)][0]["taken"], out
    assert open(os.path.join(r.path, "tools", "subd_topology", "subd_patterns.py"),
                encoding="utf-8").read().endswith("# better fillet\n")
    r2 = recipes.Recipe(r.path, builtin=True)
    assert recipes.version_key(r2.version) > recipes.version_key(old_version) and r2.ok, r2.problems
    assert f"## {r2.version}" in open(os.path.join(r.path, r.changes), encoding="utf-8").read()
    # a second run that still has the old file and changed it differently is a conflict, not an overwrite
    b2, w2 = os.path.join(root, "ship_brief"), os.path.join(root, "work_ship")
    os.makedirs(b2)
    recipes.install(r, b2, w2, {"work_dir": w2}, True)  # r: old lock hashes would be the pre-take kit
    lock = recipes.read_lock(b2)
    lock["hashes"]["work/tools/subd_topology/subd_patterns.py"] = recipes.file_hash(
        os.path.join(root, "work_ship", "tools", "subd_topology", "subd_patterns.py")) + "x"
    with open(os.path.join(b2, recipes.LOCK_FILE), "w", encoding="utf-8") as fh:
        json.dump(lock, fh)
    with open(os.path.join(w2, "tools", "subd_topology", "subd_patterns.py"), "a", encoding="utf-8") as fh:
        fh.write("# other idea\n")
    os.utime(os.path.join(w2, "tools", "subd_topology", "subd_patterns.py"), (old, old))
    _write(os.path.join(w2, "review", "topo", "selftest", "PROOF.md"), proof)
    kit_harvest.register(b2, w2, r.id)
    rep = kit_harvest.harvest_all(r2)[os.path.abspath(b2)][0]
    assert not rep["taken"] and "merge by hand" in rep["why"]
    shutil.rmtree(root)
    kit_harvest.harvest_all(r2)
    assert kit_harvest.runs() == []  # gone runs are dropped


def test_settings_hash_includes_the_work_folder(h: H):
    """Mule writes the work folder into settings.json after installing: the lock's hash is of that file, so the next
    update does not take it for a change of the run."""
    from sketch_machine import brief_v4
    root = tempfile.mkdtemp(prefix="kit_settings_")
    folder = os.path.join(root, "y_brief")
    os.makedirs(folder)
    brief_v4.install(folder, "y")
    lock = recipes.read_lock(folder)
    assert lock["hashes"]["brief/.claude/settings.json"] == recipes.file_hash(
        os.path.join(folder, ".claude", "settings.json"))
    shutil.rmtree(root)


def test_learned_template_in_a_comment_stays_in_the_head(h: H):
    """LEARNED.md's template is an HTML comment with a '## ' line in it: it is not an entry, new entries go below it;
    text files changed after the selftest do not block a proven code change."""
    own = "# LEARNED\nintro\n\n<!-- Template:\n## date project – title\n- x\n-->\n"
    run = own + "\n## b024 – slot\n- new\n"
    merged = kit_harvest.merge_learned(run, own)
    assert merged.index("-->") < merged.index("## b024") and merged.count("## date project") == 1
    root, rdir, work = _setup()
    kit = os.path.join(work, "tools", "subd_topology")
    _write(os.path.join(kit, "subd_patterns.py"), "A = 3\n")
    old = time.time() - 60
    os.utime(os.path.join(kit, "subd_patterns.py"), (old, old))
    _write(os.path.join(work, "review", "topo", "selftest", "PROOF.md"), PROOF)
    _write(os.path.join(kit, "README.md"), "readme with the new pattern\n")  # after the selftest
    assert kit_harvest.harvest(work, rdir)[0]["taken"]
    shutil.rmtree(root)
