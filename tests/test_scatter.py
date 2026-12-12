"""Scatter (geometry.Scatter): heavy point instancers (grass, corn, forest) are shown with their real plants, drawn
instanced and hit exactly by a click - light ones (fences, facades) are expanded into a normal mesh as before. The
same decision for an import and for the live review (geometry.instancer)."""
import os
import tempfile

import numpy as np

from tests.harness import H
from sketch_machine import geometry
from sketch_machine.core import model, read, selection


PYRAMID = ([(-0.5, 0, -0.5), (0.5, 0, -0.5), (0.5, 0, 0.5), (-0.5, 0, 0.5), (0, 2, 0)],
           [3, 3, 3, 3, 4], [0, 1, 4, 1, 2, 4, 2, 3, 4, 3, 0, 4, 3, 2, 1, 0])  # 6 triangles


def _farm(folder, grass=20):
    """USD file: a ground, a light instancer (3 fence posts) and a heavy one (grass x grass blades on a grid)."""
    from pxr import Gf, Usd, UsdGeom
    path = os.path.join(folder, "farm.usda")
    stage = Usd.Stage.CreateNew(path)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.Xform.Define(stage, "/farm")
    g = UsdGeom.Mesh.Define(stage, "/farm/ground")
    g.CreatePointsAttr([(-30, 0, -30), (30, 0, -30), (30, 0, 30), (-30, 0, 30)])
    g.CreateFaceVertexCountsAttr([4])
    g.CreateFaceVertexIndicesAttr([0, 1, 2, 3])
    for name, positions in (("fence", [(-25, 0, -25), (-22, 0, -25), (-19, 0, -25)]),
                            ("grass", [(x, 0, z) for x in np.linspace(-10, 10, grass) for z in np.linspace(-10, 10, grass)])):
        inst = UsdGeom.PointInstancer.Define(stage, f"/farm/{name}")
        m = UsdGeom.Mesh.Define(stage, f"/farm/{name}/protos/p/mesh")
        m.CreatePointsAttr(PYRAMID[0])
        m.CreateFaceVertexCountsAttr(PYRAMID[1])
        m.CreateFaceVertexIndicesAttr(PYRAMID[2])
        m.CreateDisplayColorAttr([(0.2, 0.7, 0.2) if name == "grass" else (0.5, 0.3, 0.1)])
        inst.CreatePrototypesRel().AddTarget(f"/farm/{name}/protos/p")
        inst.CreatePositionsAttr([Gf.Vec3f(*map(float, p)) for p in positions])
        inst.CreateProtoIndicesAttr([0] * len(positions))
    stage.GetRootLayer().Save()
    return path


def _heavy_from(n):
    old = geometry.SCATTER_FROM
    geometry.SCATTER_FROM = n
    return old


def test_light_instancer_is_a_mesh_heavy_one_scatter(h: H):
    folder = tempfile.mkdtemp()
    old = _heavy_from(100)  # fence: 3 x 6 = 18 triangles (expanded) - grass: 400 x 6 = 2400 (scatter)
    try:
        h.new_scene()
        top = h.v.import_mesh(_farm(folder))
    finally:
        geometry.SCATTER_FROM = old
    core = h.sc.core
    parts = {core.objects[i].name: core.objects[i] for i in core.below(top) if core.objects[i].kind == "mesh"}
    assert set(parts) == {"ground", "fence", "grass"}, set(parts)  # (no prototype as an object of its own)
    fence, grass = parts["fence"].geo.net, parts["grass"].geo.net
    assert fence.scatter is None and fence.triangle_count == 18
    assert grass.triangle_count == 0 and grass.scatter.instance_count == 400 and grass.scatter.kinds == 1
    assert grass.scatter.triangle_count == 2400
    lo, hi = read.mesh_frame(parts["grass"])  # the frame includes the copies (framing, Align Scale, brief)
    assert hi[1] - lo[1] > 1.9 and hi[0] - lo[0] > 20.9, (lo, hi)
    assert parts["grass"].settings["prim"] == "/farm/grass"
    again = geometry.load_usd(parts["grass"].settings["path"], "/farm/grass")  # (opening the scene: the same again)
    assert again.scatter is not None or geometry.SCATTER_FROM > 2400


def test_scatter_is_seen_and_hit_exactly(h: H):
    folder = tempfile.mkdtemp()
    old = _heavy_from(100)
    try:
        h.new_scene()
        top = h.v.import_mesh(_farm(folder))
    finally:
        geometry.SCATTER_FROM = old
    core = h.sc.core
    grass = next(core.objects[i] for i in core.below(top) if core.objects[i].name == "grass")
    ground = next(core.objects[i] for i in core.below(top) if core.objects[i].name == "ground")
    sc = grass.geo.net.scatter
    front, beside = 19, 39  # (front row toward the camera: x = -10 and the next x, z = 10)
    tip = grass.transform.world(np.array([sc.matrices[front, :, 3] + [0, 1.0, 0]]))[0]  # inside a blade
    h.frame([tip - [3, 0, 3], tip + [3, 2, 3]], back=(0.0, 0.3, 1.0))
    pos = h.scr(tip)
    obj, point, _ = h.v._mesh_under(pos)
    assert obj == grass.id, (obj, grass.id, ground.id)  # the blade, not the ground behind it
    assert np.linalg.norm(point - tip) < 1.0, (point, tip)
    # between two blades near their tips there is nothing: the ray goes on behind (no box around a blade)
    gap = grass.transform.world(np.array([(sc.matrices[front, :, 3] + sc.matrices[beside, :, 3]) / 2 + [0, 1.9, 0]]))[0]
    obj, p, _d = h.v._mesh_under(h.scr(gap))
    assert obj != grass.id or np.linalg.norm(p - gap) > 1.0, (obj, p, gap)
    # drawn: the blade has its green where the camera looks at it
    img = h.grab()
    r, g, b = h.pixel(img, pos)[:3]
    assert g > r + 20 and g > b + 20, (r, g, b)


def test_scatter_rides_along_undo_and_copies(h: H):
    import copy
    folder = tempfile.mkdtemp()
    old = _heavy_from(100)
    try:
        h.new_scene()
        top = h.v.import_mesh(_farm(folder))
    finally:
        geometry.SCATTER_FROM = old
    core = h.sc.core
    grass = next(core.objects[i] for i in core.below(top) if core.objects[i].name == "grass")
    sc = grass.geo.net.scatter
    assert copy.deepcopy(grass.geo).net.scatter is sc  # (undo snapshots share the immutable net)
    core.step()
    core.remove(grass.id)
    core.step()
    assert grass.id not in core.objects
    core.undo()
    assert core.objects[grass.id].geo.net.scatter is sc


def test_scatter_rays_are_exact_and_fast(h: H):
    """A ray against 40,000 instances: boxes first, then the triangles of the few that are in front."""
    import time
    n = 200
    v = np.array(PYRAMID[0], np.float32)
    faces = np.array([[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4], [3, 2, 1], [3, 1, 0]])
    xs, zs = np.meshgrid(np.arange(n) * 2.0, np.arange(n) * 2.0)
    m = np.zeros((n * n, 3, 4), np.float32)
    m[:, 0, 0] = m[:, 1, 1] = m[:, 2, 2] = 1
    m[:, 0, 3], m[:, 2, 3] = xs.ravel(), zs.ravel()
    sc = geometry.Scatter(v, faces, np.ones_like(v), np.zeros((0, 2)), [[0, 5]], [[0, 6]], [[0, 0]], [0], m, np.zeros(n * n))
    rays = selection.scatter_rays(sc)
    t = time.perf_counter()
    hit = rays.cut(np.array([20.0, 10.0, 30.0]), np.array([0.0, -1.0, 0.0]))  # straight down onto the tip of one blade
    took = time.perf_counter() - t
    assert hit is not None and abs(hit[0] - 8.0) < 1e-6, hit
    k = hit[1]
    assert np.allclose(sc.matrices[k, :, 3], (20, 0, 30)), sc.matrices[k]
    assert rays.cut(np.array([21.0, 10.0, 31.0]), np.array([0.0, -1.0, 0.0])) is None  # between the blades
    assert took < 0.25, took
