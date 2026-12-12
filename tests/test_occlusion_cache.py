"""Coverage map (render/occlusion.py) only on change: a repaint with still camera and unchanged scene (hover, outliner,
overlay) reuses the map of the last frame - camera, size, meshes, surfaces (shape, table, visibility) make it anew, and
then it is the same as a freshly computed one."""
import numpy as np

from tests.harness import H
from tests.test_look import _cube
from tests.test_material import _square
from tests.test_mesh_block import _grid_scene
from sketch_machine import counters


def _counting(r):
    """Count the draws into the coverage map (both passes, meshes and surfaces) on the renderer r."""
    n = {"draws": 0}
    render_mesh, draw_block, surface_vao = r._render_mesh, r._draw_block, r._surface_vao

    def mesh(name, prog, geo):
        if name in ("occl", "occl_acc"):
            n["draws"] += 1
        return render_mesh(name, prog, geo)

    def block(b, name, vp, *a, **k):
        if name in ("occl", "occl_acc"):
            n["draws"] += 1
        return draw_block(b, name, vp, *a, **k)

    def surf(prog):
        if prog is r.occl_surf_prog or prog is r.occl_acc_surf_prog:
            n["draws"] += 1
        return surface_vao(prog)
    r._render_mesh, r._draw_block, r._surface_vao = mesh, block, surf
    return n


def _maps(r):
    return r._occl[1].read(), r._occl[4].read()


def _fresh(h):
    """The maps of the current frame computed without the cache."""
    h.v.renderer._occl_key = None
    h.grab()
    return _maps(h.v.renderer)


def _frame(h, n, action=None):
    """(draws into the map, maps built) for action (if any) and the frame after it."""
    before, built = n["draws"], counters.C["verdeckung_neu"]
    if action is not None:
        action()
    h.grab()
    return n["draws"] - before, counters.C["verdeckung_neu"] - built


def test_coverage_map_only_on_change(h: H):
    _cube(h)
    _oid, fid = _square(h, y=1.2, x0=-1.5, size=3.0)  # a surface above the cube: both cover
    h.camera((0, 0, 0), 9.0, (0.55, 0.6, 0.6))
    h.grab()
    r = h.v.renderer
    n = _counting(r)
    h.grab()
    first = _maps(r)
    draws, built = _frame(h, n)
    assert (draws, built) == (0, 0), f"still camera, same scene: map drawn {draws} times, built {built} times"
    h.v.update()
    draws, built = _frame(h, n)
    assert (draws, built) == (0, 0), f"plain repaint: map drawn {draws} times, built {built} times"
    assert _maps(r) == first

    draws, built = _frame(h, n, lambda: h.camera((0, 0, 0), 9.0, (0.65, 0.5, 0.55)))  # camera
    assert draws > 0 and built == 1, (draws, built)
    moved = _maps(r)
    assert moved != first and moved == _fresh(h), "camera moved: the map of the new view"

    # only the surface table changes (opacity of the front layer)
    draws, built = _frame(h, n, lambda: h.v.set_surface_opacity(fid, 0.5))
    assert built == 1, built
    half = _maps(r)
    assert half[1] != moved[1] and half == _fresh(h), "opacity changed: the new opacity map"

    draws, built = _frame(h, n, lambda: h.v.set_hidden(fid, True))  # the surface goes
    assert built == 1, built
    gone = _maps(r)
    assert gone[0] != half[0] and gone == _fresh(h), "surface hidden: the map without it"

    draws, built = _frame(h, n, lambda: (h.w.resize(h.w.width() - 80, h.w.height()), h.pump(0.05)))  # viewport size
    assert built == 1, built
    assert _maps(r) == _fresh(h)


def _move(h, ids, shift):
    core = h.sc.core
    for m in ids:
        core.write(m, transform=core.objects[m].transform.then(np.eye(3), np.asarray(shift, float)))
    core.step()
    h.v._changed()


def test_coverage_map_follows_moved_meshes(h: H):
    ids = _grid_scene(h)  # (more than BLOCK_MIN: the meshes in one block)
    h.grab()
    r = h.v.renderer
    assert r._block is not None
    n = _counting(r)
    h.grab()
    first = _maps(r)
    assert _frame(h, n) == (0, 0)
    draws, built = _frame(h, n, lambda: _move(h, ids[:5], (0.0, 0.6, 0.0)))  # parts of the block move
    assert built == 1, (draws, built)
    moved = _maps(r)
    assert moved != first and moved == _fresh(h), "block parts moved: the map follows"


def test_coverage_map_follows_a_single_mesh(h: H):
    ids = _grid_scene(h, n=2)  # (fewer than BLOCK_MIN: single meshes)
    h.grab()
    r = h.v.renderer
    assert r._block is None
    n = _counting(r)
    h.grab()
    first = _maps(r)
    assert _frame(h, n) == (0, 0)
    draws, built = _frame(h, n, lambda: _move(h, ids[:1], (0.0, 0.6, 0.0)))
    assert built == 1, (draws, built)
    moved = _maps(r)
    assert moved != first and moved == _fresh(h), "mesh moved: the map follows"


def _same_as_fresh(h, n, label, action):
    """action, then: the map built at most once (once if it differs from before), equal to a fresh one, and the
    picture with the cached map equal to the picture with the fresh one. -> number built."""
    r = h.v.renderer
    before = _maps(r)
    draws, built = _frame(h, n, action)
    cached, img = _maps(r), h.grab()
    fresh = _fresh(h)
    assert cached == fresh, f"{label}: cached map differs from a fresh one"
    assert img == h.grab(), f"{label}: picture with the cached map differs"
    assert built <= 1 and (built == 1 or cached == before), f"{label}: built {built} times"
    return built


def test_coverage_map_view_opacity_xray_and_id_map(h: H):
    import math
    _cube(h)
    _square(h, y=1.2, x0=-1.5, size=3.0)
    h.camera((0, 0, 0), 9.0, (0.55, 0.6, 0.6))
    h.grab()
    v, r = h.v, h.v.renderer
    n = _counting(r)
    h.grab()

    def setting(name, value):
        return lambda: (setattr(v, name, value), v.update())
    old_fov = v.fov
    assert _same_as_fresh(h, n, "field of view", setting("fov", math.radians(20))) == 1
    assert _same_as_fresh(h, n, "field of view back", setting("fov", old_fov)) == 1
    # semi-transparent meshes do not cover (the renderer passes no meshes) - with X-Ray they do again
    assert _same_as_fresh(h, n, "mesh opacity 0.5", setting("surface_opacity", 0.5)) == 1
    assert _same_as_fresh(h, n, "X-Ray on", setting("xray", True)) == 1
    assert _same_as_fresh(h, n, "X-Ray off", setting("xray", False)) == 1
    assert _same_as_fresh(h, n, "mesh opacity 1", setting("surface_opacity", 1.0)) == 1
    # id_map (color ID for brief and MCP: clean_image(ids=True)) between two frames: with semi-transparent meshes
    # it builds a map with all meshes - the next frame must not keep it
    for opacity in (0.5, 1.0):
        v.surface_opacity = opacity
        v.update()
        h.grab()
        frame_map = _maps(r)
        _img, ids = v.clean_image(ids=True)
        assert (ids >= 0).any()
        _same_as_fresh(h, n, f"after id_map, opacity {opacity}", lambda: None)
        assert _maps(r) == frame_map, f"after id_map, opacity {opacity}: the map of the frame again"


def test_coverage_map_follows_the_purpose_form(h: H):
    import tempfile
    from tests.test_proxy import _farm
    h.new_scene()
    h.v.import_mesh(_farm(tempfile.mkdtemp()))
    h.camera((0, 1, 3), 14.0, (0.4, 0.5, 0.75))
    h.grab()
    n = _counting(h.v.renderer)
    h.grab()
    render = _maps(h.v.renderer)
    assert _frame(h, n) == (0, 0)
    assert _same_as_fresh(h, n, "proxy form", lambda: h.v.set_purpose_view("proxy")) == 1
    proxy = _maps(h.v.renderer)
    assert proxy != render, "the proxy form covers differently (triangles instead of boxes)"
    assert _same_as_fresh(h, n, "render form", lambda: h.v.set_purpose_view("render")) == 1
    assert _maps(h.v.renderer) == render


def test_coverage_map_follows_new_geometry_under_the_same_id(h: H):
    """A mesh keeps its id and gets other triangles (reload of an import): the map follows the geometry itself."""
    from sketch_machine.core import model
    from tests.test_mesh_block import _box
    ids = _grid_scene(h, n=2)
    h.grab()
    n = _counting(h.v.renderer)
    h.grab()
    first = _maps(h.v.renderer)

    def bigger():
        h.sc.core.write(ids[0], geo=model.Geo(net=_box(1.2)))
        h.sc.core.step()
        h.v._changed()
    assert _same_as_fresh(h, n, "new geometry, same id", bigger) == 1
    assert _maps(h.v.renderer) != first
