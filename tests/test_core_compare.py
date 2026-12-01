"""The new core (sketch_machine/core) computes for every surface of the test scenes the same shape as Mule today.
(The same on the harbour scene: python bench/core_compare.py)"""
import glob
import importlib.util
import os

LEVEL = "core"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_core_computes_the_test_scenes_how_mule(h=None):
    spec = importlib.util.spec_from_file_location("core_compare", os.path.join(ROOT, "bench", "core_compare.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    good = all_items = 0
    for path in sorted(glob.glob(os.path.join(ROOT, "tests", "scenes", "*.mule"))):
        a, b = mod.compare(path)
        assert a == b, f"{os.path.basename(path)}: only {a} of {b} surfaces equal"
        good, all_items = good + a, all_items + b
    assert all_items >= 37, f"only {all_items} surfaces compared – the converter transfers less than before"
    return f"{good} of {all_items} surfaces equal"
