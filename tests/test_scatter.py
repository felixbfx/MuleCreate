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


def test_scatter_ray_tests_only_the_instances_it_passes(h: H):
    """Orbit and zoom start turn around the point under the cursor - a view ray against the scatters. Farm 12.12.
    (millions of instances): every ray tested ALL instance boxes, ~0.4 s at every orbit/zoom start (pan has no ray, it
    ran smoothly). Now the ray tests group boxes first and only the instances of the groups it passes - and still finds
    exactly what testing all boxes finds (also at a slant, through many blades)."""
    import time
    from sketch_machine import counters
    n = 500
    v = np.array(PYRAMID[0], np.float32)
    faces = np.array([[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4], [3, 2, 1], [3, 1, 0]])
    rng = np.random.default_rng(3)
    m = np.zeros((n * n, 3, 4), np.float32)
    m[:, 0, 0] = m[:, 1, 1] = m[:, 2, 2] = 1
    m[:, 0, 3], m[:, 2, 3] = rng.uniform(0, 2 * n, n * n), rng.uniform(0, 2 * n, n * n)  # unordered, like a real scatter
    sc = geometry.Scatter(v, faces, np.ones_like(v), np.zeros((0, 2)), [[0, 5]], [[0, 6]], [[0, 0]], [0], m, np.zeros(n * n))
    rays = selection.scatter_rays(sc)

    def brute(u, r):  # every instance box, front to back - what the ray must find
        best = None
        for a, i in selection._from_front(sc.lo, sc.hi, u, r):
            if best is not None and a > best[0]:
                break
            mm = sc.matrices[i].astype(np.float64)
            inv = np.linalg.inv(mm[:, :3])
            hit = rays._proto(0).cut(inv @ (u - mm[:, 3]), inv @ r)
            if hit is not None and (best is None or hit[0] < best[0]):
                best = (hit[0], i)
        return best

    down = (np.array([m[777, 0, 3], 10.0, m[777, 2, 3]]), np.array([0.0, -1.0, 0.0]))
    slant = (np.array([-50.0, 30.0, 400.0]), np.array([1.0, -0.06, 0.3]) / np.linalg.norm([1.0, -0.06, 0.3]))
    graze = (np.array([-50.0, 0.5, 10.0]), np.array([1.0, 0.0, 0.9]) / np.linalg.norm([1.0, 0.0, 0.9]))
    tested, took = [], []
    for u, r in (down, slant, graze):
        with counters.measure() as got:
            t = time.perf_counter()
            hit = rays.cut(u, r)
            took.append(round((time.perf_counter() - t) * 1000, 2))
        tested.append(got["strahl_instanzen"])
        want = brute(u, r)
        assert (hit is None) == (want is None) and (hit is None or (abs(hit[0] - want[0]) < 1e-9 and hit[1] == want[1])), (
            hit, want)
    # (a ray grazing along the flat field passes a long strip of it: more groups, still a small part)
    assert all(0 < k < n * n / lim for k, lim in zip(tested, (100, 100, 5))), (
        f"instance boxes tested per ray {tested} of {n * n} (ms {took}) - a ray must not test every instance")

def test_scatter_ray_groups_skip_broken_and_keep_file_order(h: H):
    """Review 12.12.: an instance with NaN in its matrix must not spoil the group box of its neighbours (they stayed
    unpickable), and of two instances at the same place the ray finds the first in the file - as before the groups."""
    v = np.array(PYRAMID[0], np.float32)
    faces = np.array([[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4], [3, 2, 1], [3, 1, 0]])
    n = 600
    m = np.zeros((n, 3, 4), np.float32)
    m[:, 0, 0] = m[:, 1, 1] = m[:, 2, 2] = 1
    m[:, 0, 3] = np.arange(n) * 3.0
    m[5] = np.nan  # broken instance
    m[400, :, 3] = m[401, :, 3] = (900.0, 0.0, 50.0)  # (two at the same place, off the row: 400 comes first)
    sc = geometry.Scatter(v, faces, np.ones_like(v), np.zeros((0, 2)), [[0, 5]], [[0, 6]], [[0, 0]], [0], m, np.zeros(n))
    rays = selection.scatter_rays(sc)
    for k in (3, 4, 6, 7):  # the neighbours of the broken one
        u = np.array([m[k, 0, 3], 10.0, 0.0])
        hit = rays.cut(u, np.array([0.0, -1.0, 0.0]))
        assert hit is not None and hit[1] == k, (k, hit)
    hit = rays.cut(np.array([900.0, 10.0, 50.0]), np.array([0.0, -1.0, 0.0]))
    assert hit is not None and hit[1] == 400, hit
