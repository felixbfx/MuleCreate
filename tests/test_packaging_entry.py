"""The packaged program starts its computing workers with `Mule.exe <precompute.ARGUMENT>`; packaging/mule_main.py must
recognise exactly that argument and serve – otherwise every worker opens a second Mule window. Checked without
building a package: the worker command of a frozen program is fed through mule_main.py itself."""
import os
import sys

LEVEL = "core"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = os.path.join(ROOT, "packaging", "mule_main.py")


def test_frozen_worker_command_is_served_by_mule_main(h):
    from sketch_machine.core import precompute
    frozen = getattr(sys, "frozen", None)
    sys.frozen = True
    try:
        cmd = precompute._command()
    finally:
        if frozen is None:
            del sys.frozen
        else:
            sys.frozen = frozen
    assert cmd == [sys.executable, precompute.ARGUMENT], cmd
    calls = []
    real_serve = precompute.serve
    from sketch_machine import launch
    real_main = launch.main
    precompute.serve = lambda: calls.append("serve")
    launch.main = lambda: calls.append("window")
    argv = sys.argv
    sys.argv = list(cmd)
    try:
        code = compile(open(MAIN, encoding="utf-8").read(), MAIN, "exec")
        try:
            exec(code, {"__name__": "__main__"})
        except SystemExit:
            pass
    finally:
        sys.argv, precompute.serve, launch.main = argv, real_serve, real_main
    assert calls == ["serve"], f"mule_main with the worker command did {calls} (a window means: second Mule window)"


def test_normal_start_opens_the_window(h):
    from sketch_machine import launch
    real_main = launch.main
    calls = []
    launch.main = lambda: calls.append("window")
    argv = sys.argv
    sys.argv = ["Mule.exe"]
    try:
        exec(compile(open(MAIN, encoding="utf-8").read(), MAIN, "exec"), {"__name__": "__main__"})
    finally:
        sys.argv, launch.main = argv, real_main
    assert calls == ["window"], calls


def test_spec_collects_the_package(h):
    spec = open(os.path.join(ROOT, "packaging", "mule.spec"), encoding="utf-8").read()
    assert 'collect_submodules("sketch_machine")' in spec, "hidden imports must cover every module of the package"
    for old in ("kern", "vorrechnen"):
        assert old not in spec, f"mule.spec still names {old!r}"
