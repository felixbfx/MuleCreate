"""Kits that learn from runs (user, 2026-11-26): a run works on its own copy of a recipe kit in its work folder
(work/tools/<kit>) and may improve it – its README says how (new pattern, worked example, full selftest, a section in
LEARNED.md). Mule takes proven changes back into the recipe's own kit, so every later brief starts with them – on
this computer; the built-in recipe lives in Mule's folder (for us: the repository, where the change shows as an
uncommitted diff to review and commit).

When: at every brief export – a new brief or a review round – Mule looks at every run it has exported (runs.json in
Mule's user folder) and takes what is proven. A take raises the recipe's version by one step (v5.3 -> v5.3.1) with a
section in its changes file, so running briefs get it with their next review round.

Proven means: the run's full selftest (work/review/topo/selftest/PROOF.md) is newer than every changed code file, lists at
least as many patterns as the recipe's own proof and none of them FAILs. A file the recipe changed since the run got
it (another run's improvement) is not overwritten: that run is reported as a conflict to merge by hand. Unproven
changes stay in the run; the three-way package update (recipes.install) leaves them in place. LEARNED.md is merged by
section, so the entries of every run survive."""
import datetime
import filecmp
import os
import re
import shutil

KITS = {"subd_topology": "review/topo/selftest/PROOF.md"}  # kit -> its full selftest proof in the work folder
SKIP_DIRS = {"__pycache__", "proof", "diagrams"}  # generated or the recipe's own pictures
LEARNED = "LEARNED.md"


def _files(root):
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for n in names:
            if not n.endswith((".pyc", ".pyo")):
                yield os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/")


def changed_files(run_kit, own_kit):
    """Files of the run's kit that are new or differ from the recipe's kit (relative, '/')."""
    out = []
    for rel in sorted(_files(run_kit)):
        own = os.path.join(own_kit, rel)
        if not os.path.isfile(own) or not filecmp.cmp(os.path.join(run_kit, rel), own, shallow=False):
            out.append(rel)
    return out


def _proof_rows(path):
    rows = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if line.startswith("|") and cells[-1] in ("PASS", "FAIL"):
                    rows.append((cells[0], cells[-1]))
    except OSError:
        pass
    return rows


def proven(work, kit, run_kit, own_kit, changed):
    """-> (True, "") or (False, why)."""
    proof = os.path.join(work, KITS[kit])
    rows = _proof_rows(proof)
    if not rows:
        return False, f"no full selftest in {KITS[kit]}"
    if any(r == "FAIL" for _, r in rows):
        return False, "selftest has FAIL rows: " + ", ".join(n for n, r in rows if r == "FAIL")
    need = len(_proof_rows(os.path.join(own_kit, "proof", "PROOF.md")))
    if len(rows) < need:
        return False, f"selftest covers {len(rows)} patterns, the kit has {need} – run it in full"
    t = os.path.getmtime(proof)
    late = [rel for rel in changed if rel.endswith(".py") and os.path.getmtime(os.path.join(run_kit, rel)) > t]
    if late:
        return False, "changed after the last selftest: " + ", ".join(late)
    return True, ""


def _sections(text):
    """(head, [sections]) – a section starts at a '## ' line outside an HTML comment (the file's template sits in
    one and stays in the head)."""
    head, secs, cur, in_comment = [], [], None, False
    for line in text.splitlines(keepends=True):
        if not in_comment and line.startswith("## "):
            cur = [line]
            secs.append(cur)
        else:
            (cur if cur is not None else head).append(line)
        if "<!--" in line and "-->" not in line.split("<!--", 1)[1]:
            in_comment = True
        elif "-->" in line:
            in_comment = False
    return "".join(head), ["".join(c) for c in secs]


def merge_learned(run_text, own_text):
    """The recipe's LEARNED.md plus the run's sections it lacks, newest (the run's) first."""
    head, own = _sections(own_text)
    _, run = _sections(run_text)
    known = {s.splitlines()[0].strip() for s in own}
    new = [s for s in run if s.splitlines()[0].strip() not in known]
    if not new:
        return own_text
    body = "".join(s if s.endswith("\n") else s + "\n" for s in new + own)
    return head.rstrip("\n") + "\n\n" + body


def harvest(work, recipe_dir, project="", base=None, kits=None):
    """Take the proven kit changes of one run into the recipe. base: the brief lock's hashes (file as installed),
    to see whether the recipe changed a file since. kits: the folder that holds the recipe's kits (recipes.kits_root;
    default recipe_dir/tools). -> [{"kit", "changed", "taken", "why", "project"}]."""
    report = []
    for kit in KITS:
        run_kit = os.path.join(work, "tools", kit)
        own_kit = os.path.join(kits or os.path.join(recipe_dir, "tools"), kit)
        if not (os.path.isdir(run_kit) and os.path.isdir(own_kit)):
            continue
        changed = changed_files(run_kit, own_kit)
        if not changed:
            continue
        code = [c for c in changed if c != LEARNED]
        ok, why = proven(work, kit, run_kit, own_kit, changed) if code else (True, "")
        if ok and base:
            from .recipes import file_hash
            moved = [rel for rel in code if base.get(f"work/tools/{kit}/{rel}")
                     and file_hash(os.path.join(own_kit, rel)) != base[f"work/tools/{kit}/{rel}"]]
            if moved:
                ok, why = False, ("Mule's kit changed these since the run got them (another run's improvement) – "
                                  "merge by hand: " + ", ".join(moved))
        if ok:
            try:
                for rel in code:
                    dst = os.path.join(own_kit, rel)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(os.path.join(run_kit, rel), dst)
                if LEARNED in changed:
                    own_l = os.path.join(own_kit, LEARNED)
                    own_text = open(own_l, encoding="utf-8").read() if os.path.isfile(own_l) else ""
                    with open(os.path.join(run_kit, LEARNED), encoding="utf-8") as fh:
                        merged = merge_learned(fh.read(), own_text)
                    with open(own_l, "w", encoding="utf-8") as fh:
                        fh.write(merged)
            except OSError as exc:  # e.g. Mule installed in a read-only folder
                ok, why = False, f"recipe folder not writable: {exc}"
        report.append({"kit": kit, "changed": changed, "taken": ok, "why": why, "project": project})
    return report


def markdown(report, merge=()):
    """Lines for review.md: what Mule took back, and what stayed in the run and why."""
    if not report:
        return ""
    md = ["## Kit improvements from this run"]
    for r in report:
        files = ", ".join(f"`{c}`" for c in r["changed"])
        if r["taken"]:
            md.append(f"- `tools/{r['kit']}`: taken into Mule's own kit ({files}) – later briefs start with it.")
        else:
            md.append(f"- `tools/{r['kit']}`: **not taken** – {r['why']} ({files}). Prove it as its README says "
                      "(\"Improve the kit\"); it is taken at the next review round.")
    return "\n".join(md) + "\n"


def merge_markdown(merge):
    """Lines for review.md: the run's own versions of package files that the update kept or put aside."""
    if not merge:
        return ""
    md = ["## Your run's own changes to package files"]
    for m in merge:
        if m["action"] == "kept_run":
            md.append(f"- `{m['target']}`: changed by this run, unchanged in the package – left as the run has it.")
        else:
            md.append(f"- `{m['target']}`: the package has a newer version; the run's version is kept in "
                      f"`{m['backup'].replace(os.sep, '/')}`. Carry over what it still needs.")
    return "\n".join(md) + "\n"


# ---- the runs Mule exported, and taking from all of them

def runs_file():
    """runs.json next to the user's recipe folder (MULE_RECIPES moves both – tests)."""
    from . import recipes
    return os.path.join(os.path.dirname(recipes.user_dir(create=False)), "runs.json")


def runs():
    import json
    try:
        with open(runs_file(), encoding="utf-8") as fh:
            data = json.load(fh)
        return [r for r in data if isinstance(r, dict) and r.get("brief") and r.get("work")]
    except (OSError, ValueError):
        return []


def register(brief, work, recipe_id):
    """Remember an exported run (new brief or review round) so later exports can learn from it."""
    import json
    brief, work = os.path.abspath(brief), os.path.abspath(work)
    rows = [r for r in runs() if os.path.normcase(r["brief"]) != os.path.normcase(brief)]
    rows.append({"brief": brief, "work": work, "recipe": recipe_id})
    try:
        os.makedirs(os.path.dirname(runs_file()), exist_ok=True)
        with open(runs_file(), "w", encoding="utf-8") as fh:
            json.dump(rows, fh, indent=1, ensure_ascii=False)
    except OSError:
        pass


def harvest_all(recipe):
    """Take what every known run of this recipe has proven (runs whose folders are gone are dropped), then raise the
    recipe's version once if anything was taken. -> {brief folder: report}."""
    from . import recipes
    out, keep = {}, []
    for r in runs():
        if not (os.path.isdir(r["brief"]) and os.path.isdir(r["work"])):
            continue
        keep.append(r)
        if r.get("recipe") != recipe.id:
            continue
        lock = recipes.read_lock(r["brief"]) or {}
        rep = harvest(r["work"], recipe.path, os.path.basename(r["brief"]), lock.get("hashes"), recipes.kits_root(recipe))
        if rep:
            out[r["brief"]] = rep
    if len(keep) != len(runs()):
        import json
        try:
            with open(runs_file(), "w", encoding="utf-8") as fh:
                json.dump(keep, fh, indent=1, ensure_ascii=False)
        except OSError:
            pass
    taken = [x for rep in out.values() for x in rep if x["taken"] and any(c != LEARNED for c in x["changed"])]
    if taken:
        bump_version(recipe, taken)
        for other in sharing(recipe):  # Mule Default and Mule Legacy share one copy of the kits: both get the news
            bump_version(other, taken)
    return out


def sharing(recipe):
    """The other recipes that come with Mule and install their kits from the same folder as recipe."""
    from . import recipes
    root = os.path.normcase(os.path.abspath(recipes.kits_root(recipe)))
    out = []
    for r in (recipes.default(), recipes.legacy()):
        if r.ok and r.id != recipe.id and os.path.normcase(os.path.abspath(recipes.kits_root(r))) == root:
            out.append(r)
    return out


def bump_version(recipe, taken):
    """recipe.toml version one step up (v5.3 -> v5.3.1, v5.3.1 -> v5.3.2) and a section in its changes file, so that
    running briefs take the improved kit with their next review round. -> new version or None."""
    import re as _re
    toml = os.path.join(recipe.path, "recipe.toml")
    try:
        with open(toml, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return None
    mt = _re.search(r'(?m)^version\s*=\s*"v?([\d.]+)"', text)
    if not mt:
        return None
    nums = mt.group(1).split(".")
    nums = nums + ["0"] * (2 - len(nums)) if len(nums) < 2 else nums
    nums = nums[:2] + [str(int(nums[2]) + 1 if len(nums) > 2 else 1)]
    new = "v" + ".".join(nums)
    lines = [f"## {new}", "The kits learned from running projects (taken by Mule; details in each kit's `LEARNED.md`)."]
    for x in taken:
        lines.append(f"- **`tools/{x['kit']}`** from {x['project']}: " + ", ".join(f"`{c}`" for c in x["changed"]))
    lines.append("- *Take over:* nothing to redo; the kit is replaced, a run's own unproven changes stay in place.")
    try:
        if recipe.changes:
            cp = os.path.join(recipe.path, recipe.changes)
            with open(cp, encoding="utf-8") as fh:
                ch = fh.read()
            i = ch.find("\n## ")
            ch = (ch + "\n\n" if i < 0 else ch[:i + 1]) + "\n".join(lines) + "\n\n" + (ch[i + 1:] if i >= 0 else "")
            with open(cp, "w", encoding="utf-8") as fh:
                fh.write(ch)
        with open(toml, "w", encoding="utf-8") as fh:
            fh.write(text[:mt.start(1) - (1 if text[mt.start(1) - 1] == "v" else 0)] + new + text[mt.end(1):])
    except OSError:
        return None
    return new


if __name__ == "__main__":  # python -m sketch_machine.kit_harvest <work folder> [recipe folder] | --all
    import sys
    from . import recipes
    if sys.argv[1] == "--all":
        for b, rep in harvest_all(recipes.legacy()).items():
            for r in rep:
                print(("TAKEN " if r["taken"] else "NOT TAKEN ") + r["kit"], b, r["why"])
        sys.exit(0)
    rdir = sys.argv[2] if len(sys.argv) > 2 else recipes.legacy().path
    for r in harvest(sys.argv[1], rdir, os.path.basename(sys.argv[1])):
        print(("TAKEN " if r["taken"] else "NOT TAKEN ") + r["kit"], r["why"], ", ".join(r["changed"]))
    # python -m sketch_machine.kit_harvest --all : every known run of Mule Legacy, version raised on a take
