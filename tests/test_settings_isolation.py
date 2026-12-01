"""Rule: the self-test and the tests never touch the artist's real settings (registry on Windows).

Under Qt 6, QSettings("SketchMachine", "SketchMachine") ignores QSettings.setDefaultFormat – the old
selftest.use_throwaway_settings() therefore read and wrote the real settings. Now every module gets its settings from
prefs.settings(), and prefs.use_throwaway(path) redirects them all into a throwaway INI file.
"""
import os
import re
import subprocess
import sys
import tempfile

LEVEL = "core"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _real_settings():
    from tests.harness import _OrigSettings  # the unpatched class: the machine's real settings
    s = _OrigSettings("SketchMachine", "SketchMachine")
    return {k: repr(s.value(k)) for k in s.allKeys()}


def test_nobody_builds_qsettings_but_prefs(h):
    """Only prefs.settings() constructs QSettings – otherwise use_throwaway cannot catch it."""
    bad = []
    pkg = os.path.join(ROOT, "sketch_machine")
    for d, subs, files in os.walk(pkg):
        subs[:] = [s for s in subs if s not in ("__pycache__", "legacy_1_6", "fassungen_1_6", "brief_package")]
        for f in files:
            if f.endswith(".py") and f != "prefs.py":
                src = open(os.path.join(d, f), encoding="utf-8").read()
                bad += [f"{os.path.relpath(os.path.join(d, f), ROOT)}" for _ in re.finditer(r"\bQSettings\s*\(", src)]
    assert not bad, f"QSettings built outside prefs.py: {sorted(set(bad))}"


def test_throwaway_redirects_org_settings(h):
    """After use_throwaway_settings, prefs.settings() is the INI file, not the registry."""
    code = ("from sketch_machine import selftest, prefs; selftest.use_throwaway_settings(); "
            "print(prefs.settings().fileName())")
    env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True,
                         timeout=120).stdout.strip()
    assert out.endswith("settings.ini") and "mule_selftest_settings_" in out, out


def test_selftest_leaves_real_settings_unchanged(h):
    before = _real_settings()
    out = os.path.join(tempfile.mkdtemp(prefix="mule_selftest_check_"), "result.json")
    env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8")
    code = subprocess.run([sys.executable, "-m", "sketch_machine", "--selftest", out], cwd=ROOT, env=env,
                          capture_output=True, timeout=300).returncode
    after = _real_settings()
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    assert not changed, f"the self-test changed real settings: {changed}"
    return f"self-test exit {code}, {len(before)} real keys unchanged"
