"""Old scenes show in the core the shape that Mule showed after opening up to v0.99.304 (report 8_formen.md).

One small scene per cause, made from a copy of Felix's files (tests/scenes/formen_*.sketch.json, version 5, only the
affected surfaces and the lines of the scene). The target is the frozen state, opened as main opens it
(Scene.load, match twice – without translating into islands, without saving and reopening). Measured against main
(v0.99.304): equal, except for the size of the grid, which the frozen state measures rotation-proof (netsurf._extent, third
review finding 4 – intended; loft 4_copy thereby 2.4e-3 beside main). What is compared are world points – the transform of
the objects does not count as a deviation.

  - formen_loft_schnitt_ohne_kette (testlauf_skizzen/haus): the lines of a loft section exist, but they form
    no chain (one line twice). The old program showed the section in its last shape; the core had
    no shape (4 lofts were missing). Now the loft lives on its last shape, as in the core when a section
    cannot be computed.
  - formen_loft_gehalten (netz_probelauf/arc_test_scetch): a loft whose edge, after translating into islands, does not
    lie in its object comes with its shape. That was the shape of the reopened state without matching (without the
    deformation by the lines on it, 1.8 % off); now the one shown after opening.
"""
import glob
import os

import numpy as np

LEVEL = "core"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCENES = sorted(glob.glob(os.path.join(ROOT, "tests", "scenes", "formen_*.sketch.json")))


def _how_main(path):
    """{id in the core: shape in the world} – the frozen state, opened as main opens it. (The surfaces are in
    the same order as in the core's reader; the ids not always: a surface that up to
    version 5 carried its outline itself gets a new one when read.)"""
    from sketch_machine import scenefile
    from sketch_machine.legacy_1_6 import read
    from sketch_machine.legacy_1_6.scene import Scene
    read._counter_from_front()
    sc, _ = Scene.load(path)
    for _ in range(2):
        sc.sync_lofts()
    loaded = read.read(scenefile.read(path), path)
    assert [type(s).__name__ for s in sc.surfaces] == [type(s).__name__ for s in loaded.surfaces]
    return {g.id: _shape(s) for s, g in zip(sc.surfaces, loaded.surfaces)}


def _shape(s):
    """The shown shape of a surface of the old model (world): grid or points of the fill net – or None."""
    if type(s).__name__ in ("PatchSurface", "LoftSurface"):
        return np.asarray(s.grid(), float)
    if getattr(s, "kind", None) == "fill":
        mesh = s.netmesh if s.netmesh is not None and s.rest is not None else s.fill_mesh()
        return None if mesh is None else np.asarray(mesh[0], float)
    return None


def _core(path):
    """{id: (surface, shape in the world)} after opening in the core."""
    from sketch_machine.core import file, fill_surface as ff, model
    seat, _ = file.open_scene(path)
    out = {}
    for o in seat.core.objects.values():
        for fl in o.surfaces:
            g = model.grid(fl, o.geo)
            if g is not None:
                g = o.transform.world(np.asarray(g[0] if fl.kind == ff.KIND else g, float))
            out[fl.id] = (fl, g, o)
    return seat, out


def _deviation(expected, is_):
    expected = np.asarray(expected, float).reshape(-1, 3)
    is_ = np.asarray(is_, float).reshape(-1, 3)
    assert expected.shape == is_.shape, f"different sampling {is_.shape} instead of {expected.shape}"
    return float(np.abs(is_ - expected).max()) / max(float(np.linalg.norm(np.ptp(expected, axis=0))), 1e-12)


def test_old_scenes_show_the_shape_from_main(h=None):
    from sketch_machine.core import read
    assert len(SCENES) >= 2, SCENES
    n = 0
    for path in SCENES:
        name = os.path.basename(path)
        expected = _how_main(path)
        seat, core = _core(path)
        assert not read.without_shape(seat.core), f"{name}: surface without shape: {read.without_shape(seat.core)}"
        for sid, shape in expected.items():
            if shape is None:
                continue
            assert sid in core and core[sid][1] is not None, f"{name}: surface {sid} is missing in the core or has no shape"
            d = _deviation(shape, core[sid][1])
            assert d < 1e-6, f"{name}: \"{core[sid][0].name}\" deviates from main by {d:.2e} of the surface size"
            n += 1
    return f"{len(SCENES)} scenes, {n} surfaces equal to main"


def test_loft_with_cut_without_chain_holds_its_shape(h=None):
    """The section forms no chain: the core computes no loft from it (compute -> None), the shape is in the
    record – and stays through saving and reopening."""
    import shutil
    import tempfile
    from sketch_machine.core import file, loft_surface as lf, model
    path = os.path.join(ROOT, "tests", "scenes", "formen_loft_schnitt_ohne_kette.sketch.json")
    seat, core = _core(path)
    lofts = [(fl, o) for fl, g, o in core.values() if fl.kind == lf.KIND]
    assert len(lofts) == 4, len(lofts)
    for fl, o in lofts:
        assert lf.compute(fl, o.geo) is None and fl.data.get("shape") is not None, fl.name
    folder = tempfile.mkdtemp(prefix="mule_formen_")
    try:
        target = os.path.join(folder, "haus_kern.mule")
        file.save(seat, target)
        again, _ = file.open_scene(target)
        for fl, o in lofts:
            o2 = again.core.objects[o.id]
            g2 = model.grid(o2.surface(fl.id), o2.geo)
            assert g2 is not None and np.array_equal(g2, model.grid(fl, o.geo)), fl.name
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return "4 lofts keep their shape, also after saving and reopening"


def test_tension_hangs_not_at_the_direction_in_space(h=None):
    """The intended deviation from main (report 8_formen.md): the tension of a curve surface with a line resting on it
    measures the size of the grid rotation-proof (netsurf._extent, third review finding 4); main took the diagonal of the
    axis-parallel frame. That is why old net surfaces with lines on them deviate from main by up to ~2 % (net_close_lines
    1.9 %, glider_owl "curve surface 2" 1 %) – and why a surface drawn at an angle in space is the same
    as the one drawn straight and rotated. Here: surface with a raised line, all points rotated skewed -> the
    rotated grid (with the frame they deviated by 1e-3 at edge length 2)."""
    from tests import test_core as tk
    from sketch_machine import loft
    from sketch_machine.core.model import Geo, Scene, with_line, offset, row_from
    sz = Scene()
    obj, fl, ids = tk.quad(sz)
    lid = sz.new_id()
    uv0 = np.stack([np.linspace(4, 12, 7), np.linspace(5, 9, 7)], 1)
    sz.write(obj.id, geo=with_line(obj.geo, lid, loft.evaluate_grid(uv0, obj.grid(fl), False), on_surface=(fl.id, np.zeros((0, 2)))))
    row = row_from(obj.geo, lid, 3)
    sz.write(obj.id, geo=offset(obj.geo, [row], [obj.geo.P[row] + [0, 0.3, 0]]))
    assert obj.geo.line(lid).on_surface is not None
    g1 = obj.grid(obj.surfaces[0])
    a, ax = np.radians(50.0), np.array([1.0, 2.0, 3.0]) / np.sqrt(14.0)
    k = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]])
    R = np.eye(3) + np.sin(a) * k + (1 - np.cos(a)) * k @ k
    sz.write(obj.id, geo=Geo(obj.geo.P @ R.T, obj.geo.lines))
    d = float(np.abs(obj.grid(obj.surfaces[0]) - g1 @ R.T).max())
    assert d < 1e-9, f"computed from rotated lines the surface deviates by {d:.2e} from the rotated grid"
    return f"computed rotated = computed and rotated ({d:.0e})"
