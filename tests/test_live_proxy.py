"""Live parts with proxies (USD purpose): the loader reads render and proxy form, the part gets a null of its own with the
render and the proxy twin under it - the same structure as an import. Live parts show the proxy form (the null "Live"
starts with that choice), per part the outliner choice switches it, the Imports switch reaches them too; pictures for
the agents show the render form; a new version keeps the part's choice; a delivery without proxies is as always; the
saved scene opens with both forms."""
import os
import shutil
import tempfile

import numpy as np

from tests.harness import H
from tests.test_live import _Run
from tests.test_proxy import BOX, TRI, _mesh
from sketch_machine import geometry, live_loader
from sketch_machine.core import file, read


def _forms(path, render=1.0, proxy=True, instancer=None):
    """A part: a box of size render (purpose "render") with a small proxy triangle (purpose "proxy") and a ground
    triangle (purpose "default", in both forms). instancer: "both" (prototype with render and proxy mesh) or "plain"
    (prototype without purposes) - three trees."""
    from pxr import Gf, Usd, UsdGeom
    tmp = path + ".build.usda"
    stage = Usd.Stage.CreateNew(tmp)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.Xform.Define(stage, "/part")
    _mesh(stage, "/part/ground", ([(-5, 0, -5), (5, 0, -5), (0, 0, 5)], [3], [0, 1, 2]))
    big = ([tuple(render * np.array(q)) for q in BOX[0]], BOX[1], BOX[2])
    _mesh(stage, "/part/house", big, "render" if proxy else None)
    if proxy:
        _mesh(stage, "/part/stand_in", TRI, "proxy")
    if instancer:
        inst = UsdGeom.PointInstancer.Define(stage, "/part/trees")
        _mesh(stage, "/part/trees/protos/tree/render", BOX, "render" if instancer == "both" else None)
        if instancer == "both":
            _mesh(stage, "/part/trees/protos/tree/proxy", TRI, "proxy")
        inst.CreatePrototypesRel().AddTarget("/part/trees/protos/tree")
        inst.CreatePositionsAttr([Gf.Vec3f(x, 0, 6) for x in (-4.0, 0.0, 4.0)])
        inst.CreateProtoIndicesAttr([0, 0, 0])
    stage.Save()
    del stage
    with open(tmp, "rb") as f:
        data = f.read()
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)
    os.remove(tmp)


def _drop(r, name, **kw):
    _forms(os.path.join(r.folder, "parts", name + ".usda"), **kw)


def _shown(h):
    return sorted(o.name for o in h.v._visible_meshes())


def _twin(h, r, name):
    return h.sc.core.objects.get(r.live.twin_of(r.part(name)))


def test_delivery_with_proxies_shows_the_proxy(h: H):
    with _Run(h) as r:
        _drop(r, "barn")
        r.until(lambda: r.part("barn").version == 1, "part shown")
        core, p = h.sc.core, r.part("barn")
        o, twin = core.objects[p.object], _twin(h, r, "barn")
        assert twin is not None, [x.name for x in core.objects.values()]
        holder = core.objects[o.parent]
        assert holder.kind == "null" and holder.name == "barn" and core.objects[holder.parent].name == "Live"
        assert twin.parent == holder.id and o.settings["purpose"] == "render" and twin.settings["purpose"] == "proxy"
        assert o.geo.net.triangle_count == 13 and twin.geo.net.triangle_count == 2, \
            (o.geo.net.triangle_count, twin.geo.net.triangle_count)
        assert core.objects[holder.parent].settings.get(read.PURPOSE_KEY) == "proxy", "Live starts with the proxy form"
        assert _shown(h) == ["barn proxy"], _shown(h)
        assert read.form_part(core, twin.id) == p.object and r.live.part_of(twin.id) is p
        assert read.has_proxies(core) and h.w.purpose_buttons["proxy"].isEnabled(), "the Imports switch knows them"
        h.v._clean_frame = True  # pictures for the agents: the render form
        try:
            assert _shown(h) == ["barn"], _shown(h)
        finally:
            h.v._clean_frame = False
        h.camera([0, 0.5, 0], 12.0, (0.0, 0.0, 1.0))
        h.pump(0.3)
        r.click([0, 0.5, 0])  # on the proxy triangle
        m = r.live.draft.marks[-1] if r.live.draft is not None else {}
        assert m.get("part") == "barn" and m.get("form") == "proxy" and m.get("prim") == "/part/stand_in", m
        r.live.discard()


def test_switch_per_part_and_the_imports_switch(h: H):
    with _Run(h) as r:
        _drop(r, "barn")
        _drop(r, "silo")
        r.until(lambda: r.part("barn").version == 1 and r.part("silo").version == 1, "parts shown")
        core = h.sc.core
        steps = len(core._undo)
        h.v.set_purpose_view("render", _twin(h, r, "barn").id)  # (a right click on the twin: its null's choice)
        assert _shown(h) == ["barn", "silo proxy"], _shown(h)
        assert len(core._undo) == steps + 1
        h.w.history(redo=False)
        assert _shown(h) == ["barn proxy", "silo proxy"], _shown(h)
        h.w.history(redo=True)
        assert _shown(h) == ["barn", "silo proxy"], _shown(h)
        h.v.set_purpose_view("proxy", r.part("barn").object)  # per part: stays when the scene's choice changes
        h.w.choose_purpose("render")
        assert _shown(h) == ["barn proxy", "silo"], _shown(h)
        root = core.objects[r.live.root]
        assert read.PURPOSE_KEY not in root.settings, "the scene's choice reaches the live parts"
        h.w.choose_purpose("proxy")
        assert _shown(h) == ["barn proxy", "silo proxy"], _shown(h)


def test_without_proxies_as_always_and_the_choice_stays_over_versions(h: H):
    with _Run(h) as r:
        _drop(r, "barn", proxy=False)
        r.until(lambda: r.part("barn").version == 1, "part shown")
        core, p = h.sc.core, r.part("barn")
        o = core.objects[p.object]
        assert core.objects[o.parent].name == "Live" and "purpose" not in o.settings and r.live.twin_of(p) is None
        assert sum(x.kind == "mesh" for x in core.objects.values()) == 1 and _shown(h) == ["barn"]
        _drop(r, "barn", render=1.5)  # now with proxies: null and twin
        r.until(lambda: p.version == 2, "second version")
        holder = core.objects[p.object].parent
        assert core.objects[holder].kind == "null" and _shown(h) == ["barn proxy"], _shown(h)
        h.v.set_purpose_view("render", holder)
        _drop(r, "barn", render=2.0)
        r.until(lambda: p.version == 3, "third version")
        assert core.objects[p.object].parent == holder and _shown(h) == ["barn"], "the part's choice stays"
        assert abs(core.objects[p.object].geo.net.bbox[1][1] - 4.0) < 1e-5
        assert _twin(h, r, "barn").geo.net is p.proxy[0]
        _drop(r, "barn", proxy=False, render=3.0)  # without proxies again: as always
        r.until(lambda: p.version == 4, "fourth version")
        o = core.objects[p.object]
        assert core.objects[o.parent].name == "Live" and holder not in core.objects and r.live.twin_of(p) is None
        assert "purpose" not in o.settings and sum(x.kind == "mesh" for x in core.objects.values()) == 1


def test_instancer_with_proxy_prototype(h: H):
    base = tempfile.mkdtemp()
    old = geometry.SCATTER_FROM
    try:
        path = os.path.join(base, "forest.usda")
        _forms(path, instancer="both")
        arrays, info = live_loader.read(path)
        assert info["triangles"] == 1 + 12 + 36 and info["proxy"][1]["triangles"] == 1 + 1 + 3, \
            (info["triangles"], info["proxy"][1]["triangles"])
        geometry.SCATTER_FROM = 2  # heavy: scatter - in the proxy form with the light prototype
        arrays, info = live_loader.read(path)
        pa, pi = info["proxy"]
        assert info["scatter"] == ["/part/trees"] and pi["scatter"] == ["/part/trees"] and pi["instances"] == 3
        sc = geometry.Scatter(*(pa["s_" + k] for k in geometry.SCATTER_ARRAYS), parts=pi["scatter"])
        assert sc.triangle_count == 3, sc.triangle_count  # (3 copies of the 1-triangle proxy, not of the box)
        geometry.SCATTER_FROM = old
        _forms(path, instancer="plain")  # prototypes without proxies: the trees stay in the proxy form
        geometry._STAGES.clear()
        arrays, info = live_loader.read(path)
        assert info["proxy"][1]["triangles"] == 1 + 1 + 36, info["proxy"][1]["triangles"]
        _forms(path, proxy=False, instancer="plain")
        geometry._STAGES.clear()
        assert live_loader.read(path)[1]["proxy"] is None
    finally:
        geometry.SCATTER_FROM = old
        geometry._STAGES.clear()
        shutil.rmtree(base, ignore_errors=True)
    with _Run(h) as r:
        _drop(r, "forest", instancer="both")
        r.until(lambda: r.part("forest").version == 1, "part shown")
        assert _twin(h, r, "forest").geo.net.triangle_count == 5 and _shown(h) == ["forest proxy"], _shown(h)


def test_saved_scene_opens_with_both_forms(h: H):
    with _Run(h) as r:
        _drop(r, "barn")
        r.until(lambda: r.part("barn").version == 1, "part shown")
        h.v.set_purpose_view("render", r.part("barn").object)
        path = os.path.join(r.base, "scene.mule")
        file.save(h.sc, path)
        r.live.stop()
        scene, _ = file.open_scene(path)
        assert not scene.warnings, scene.warnings
        meshes = {o.name: o for o in scene.core.objects.values() if o.kind == "mesh"}
        assert set(meshes) == {"barn", "barn proxy"}, set(meshes)
        assert read.mesh_net(meshes["barn"]).triangle_count == 13 and read.mesh_net(meshes["barn proxy"]).triangle_count == 2
        h.v.set_scene(scene)
        assert _shown(h) == ["barn"], "the part's choice is saved"
        r.live.start(r.folder)
        p = r.part("barn")
        r.until(lambda: p.net is not None, "shown again")
        h.pump(1.0)
        assert p.object == meshes["barn"].id and r.live.twin_of(p) == meshes["barn proxy"].id
        assert sum(x.kind == "mesh" for x in scene.core.objects.values()) == 2 and _shown(h) == ["barn"], _shown(h)


def test_approve_takes_both_forms_into_the_scene(h: H):
    with _Run(h) as r:
        _drop(r, "barn")
        r.until(lambda: r.part("barn").version == 1, "part shown")
        core, p = h.sc.core, r.part("barn")
        render, twin = p.object, r.live.twin_of(p)
        holder = core.objects[render].parent
        r.live.approve(["barn"])
        r.until(lambda: r.live.fixed_version("barn") == 1, "taken into the scene")
        assert core.objects[holder].parent is None and core.objects[holder].settings.get(read.PURPOSE_KEY) == "proxy"
        assert core.objects[twin].settings.get("live_copy") == "barn" and "live" not in core.objects[twin].settings
        assert core.objects[twin].settings["path"] == core.objects[render].settings["path"]
        assert read.form_part(core, twin) == render and _shown(h) == ["barn proxy"], _shown(h)
        assert not any(o.settings.get("live_root") for o in core.objects.values()), "Live goes when empty"
        assert r.live.unfix("barn")
        r.until(lambda: p.object == render and p.net is not None and r.live.twin_of(p) == twin, "live again")
        assert core.objects[core.objects[holder].parent].settings.get("live_root")
        assert core.objects[twin].settings.get("live") == "barn" and _shown(h) == ["barn proxy"], _shown(h)


def _box_net(at, size=1.0):
    pts = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], float) * size / 2 + at
    faces = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                      [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    return geometry.Geometry(pts, faces)


def _twins_proxy_first(h):
    """A live part whose proxy twin (far away, at x = 100) comes before its render twin in the scene."""
    from sketch_machine.core import model
    h.new_scene()
    core = h.sc.core
    holder, proxy, render = core.new_id(), core.new_id(), core.new_id()
    st = {"path": "versions/barn/v001.usda", "live": "barn"}
    core.write(holder, kind="null", name="barn", settings={"kind": "null"})
    core.write(proxy, kind="mesh", name="barn proxy", parent=holder, geo=model.Geo(net=_box_net((100, 0, 0))),
               settings={**st, "purpose": "proxy"})
    core.write(render, kind="mesh", name="barn", parent=holder, geo=model.Geo(net=_box_net((0, 0.5, 0))),
               settings={**st, "purpose": "render"})
    core.step()
    return core, holder, proxy, render


def test_mcp_and_align_scale_take_the_render_twin(h: H):
    from sketch_machine import align_scale, mcp_server
    from tests.test_mcp_server import _call
    core, holder, proxy, render = _twins_proxy_first(h)
    assert list(core.objects).index(proxy) < list(core.objects).index(render)
    assert {proxy, render} <= align_scale.live_ids(core)
    _sketch, delivery = align_scale.sizes(core, h.v._extent)
    assert delivery is not None and delivery[1][0] < 50, ("the stand-in is no part of the delivery's size", delivery)
    server = mcp_server.Server(h.w, port=0).start()
    try:
        r = _call(h, server, "part_note", part="barn", text="Barn from the side")
        assert not r["isError"], r
        n = next(n for n in read.notes(h.sc) if n.title.startswith("Barn from"))
        assert np.linalg.norm(np.asarray(n.anchors[0].point) - np.array([0, 0.5, 0])) < 2, n.anchors[0].point
    finally:
        server.stop()


def test_twins_move_together_imports_and_live_alike(h: H):
    from sketch_machine.core import gizmo_target
    from tests.test_proxy import _farm, _parts
    core, holder, proxy, render = _twins_proxy_first(h)  # live
    t = gizmo_target.CoreTarget(h.sc, [proxy])
    t.translate(np.array([0.0, 0.0, 3.0]))
    t.end_rigid()
    assert np.allclose(core.objects[render].transform.t, (0, 0, 3)) and np.allclose(core.objects[proxy].transform.t, (0, 0, 3))
    h.v.undo()
    assert np.allclose(core.objects[render].transform.t, 0), "one step for both"
    h.new_scene()  # import
    top = h.v.import_mesh(_farm(tempfile.mkdtemp()))
    parts = _parts(h, top)
    before = {k: np.array(o.transform.t, float) for k, o in parts.items()}
    t = gizmo_target.CoreTarget(h.sc, [parts["trees"].id])  # (an instancer with both forms: twins of one prim)
    t.translate(np.array([2.0, 0.0, 0.0]))
    t.end_rigid()
    got = _parts(h, top)
    assert np.allclose(got["trees proxy"].transform.t - before["trees proxy"], (2, 0, 0)), "the twin follows"
    assert np.allclose(got["proxy"].transform.t, before["proxy"]), "other parts stay"


# --- the structure comes back from the state (review 11.12.: undo, outliner, deleting split a part, it went unseen)

def _whole(h, r, name, shown=None):
    """Part name stands whole: render mesh and its one proxy twin side by side in the part's null under "Live"."""
    core, p = h.sc.core, r.part(name)
    o = core.objects.get(p.object)
    twins = [x for x in core.objects.values() if x.kind == "mesh" and x.settings.get("live") == name
             and x.settings.get("purpose") == "proxy"]
    if o is None or len(twins) != 1 or twins[0].parent != o.parent or o.parent not in core.objects:
        return False
    holder = core.objects[o.parent]
    return (holder.kind == "null" and holder.name == name and holder.parent == r.live.root
            and np.array_equal(twins[0].transform.matrix(), o.transform.matrix())
            and (shown is None or _shown(h) == shown))


def _nulls(h):
    return sorted(o.name for o in h.sc.core.objects.values() if o.kind == "null")


def test_undo_to_before_the_proxies_keeps_the_part(h: H):
    from sketch_machine.core import gizmo_target
    with _Run(h) as r:
        _drop(r, "barn", proxy=False)
        r.until(lambda: r.part("barn").version == 1, "v1")
        p = r.part("barn")
        t = gizmo_target.CoreTarget(h.sc, [p.object])  # (an undo step that remembers the mesh under "Live")
        t.translate(np.array([0.0, 0.0, 3.0]))
        t.end_rigid()
        _drop(r, "barn", render=1.5)
        r.until(lambda: p.version == 2, "v2")
        h.w.history(redo=False)
        r.until(lambda: _whole(h, r, "barn", ["barn proxy"]), "undo: the part whole and seen", seconds=5)
        h.w.history(redo=True)
        r.until(lambda: _whole(h, r, "barn", ["barn proxy"]), "redo: the part whole and seen", seconds=5)
        _drop(r, "barn", render=2.0)
        r.until(lambda: p.version == 3, "v3")
        assert _whole(h, r, "barn", ["barn proxy"]) and _nulls(h) == ["Live", "barn"], _nulls(h)


def test_twin_moved_in_the_outliner_goes_back(h: H):
    with _Run(h) as r:
        _drop(r, "barn")
        r.until(lambda: r.part("barn").version == 1, "v1")
        twin = r.live.twin_of(r.part("barn"))
        h.v.set_parent([twin], None)
        r.until(lambda: _whole(h, r, "barn", ["barn proxy"]) and r.live.twin_of(r.part("barn")) == twin,
                "the twin back beside its mesh", seconds=5)
        for redo in (False, True, False):
            h.w.history(redo=redo)
            r.until(lambda: _whole(h, r, "barn", ["barn proxy"]), f"redo={redo}: whole", seconds=5)


def test_deleting_the_shown_twin_takes_the_part(h: H):
    with _Run(h) as r:
        _drop(r, "barn")
        r.until(lambda: r.part("barn").version == 1, "v1")
        core, p = h.sc.core, r.part("barn")
        render = p.object
        core.remove(r.live.twin_of(p))
        core.step()
        r.until(lambda: render not in core.objects, "the part goes with the form the artist saw", seconds=5)
        assert not [n for n in _shown(h) if n.startswith("barn")], _shown(h)
        h.w.history(redo=False)
        r.until(lambda: _whole(h, r, "barn", ["barn proxy"]) and p.object == render, "undo: both again", seconds=5)
        h.w.history(redo=True)
        r.until(lambda: render not in core.objects and not _shown(h), "redo: gone again", seconds=5)
        h.w.history(redo=False)
        r.until(lambda: _whole(h, r, "barn", ["barn proxy"]), "undo again", seconds=5)


def test_deleting_the_render_mesh_and_undo(h: H):
    with _Run(h) as r:
        _drop(r, "barn")
        r.until(lambda: r.part("barn").version == 1, "v1")
        core, p = h.sc.core, r.part("barn")
        core.remove(p.object)
        core.step()
        r.until(lambda: r.live.twin_of(p) is None and not _shown(h), "the twin goes with it", seconds=5)
        h.w.history(redo=False)
        r.until(lambda: _whole(h, r, "barn", ["barn proxy"]), "undo: both again", seconds=5)


def test_pasted_render_copy_takes_no_twin(h: H):
    from sketch_machine.core import gizmo_target
    from tests.test_proxy import _farm, _parts
    h.new_scene()
    top = h.v.import_mesh(_farm(tempfile.mkdtemp()))
    core = h.sc.core
    render = _parts(h, top)["trees"]
    twin = read.proxy_twin(core, render.id)
    before = set(core.objects)
    h.v.selection = [render.id]
    clip = []
    h.v.copy_selection(objects_only=True, clip=clip)
    h.v.paste("objects", clip[0])
    copy = next(i for i in core.objects if i not in before and core.objects[i].kind == "mesh")
    assert core.objects[copy].parent == render.parent
    assert read.purpose_twin(core, copy) is None and read.proxy_twin(core, render.id) == twin
    t0 = np.array(core.objects[twin].transform.t, float)
    t = gizmo_target.CoreTarget(h.sc, [copy])
    t.translate(np.array([5.0, 0.0, 0.0]))
    t.end_rigid()
    assert np.allclose(core.objects[twin].transform.t, t0), "the original's twin stays"


def test_opening_reads_the_proxy_form_alone(h: H):
    base = tempfile.mkdtemp()
    real, calls = live_loader._form, []
    try:
        path = os.path.join(base, "barn.usda")
        _forms(path)
        live_loader._form = lambda *a, **k: calls.append(1) or real(*a, **k)
        geo = live_loader.load(path, "proxy")
        assert geo.triangle_count == 2 and len(calls) == 1, ("the heavy render form read for the proxy twin", len(calls))
        assert live_loader.load(path, "render").triangle_count == 13 and len(calls) == 2
        _forms(path, proxy=False)
        geometry._STAGES.clear()
        assert live_loader.load(path, "proxy").triangle_count == 13, "no proxies: the render form"
    finally:
        live_loader._form = real
        geometry._STAGES.clear()
        shutil.rmtree(base, ignore_errors=True)


def test_twin_lookup_is_linear(h: H):
    import time
    from sketch_machine.core import model
    core = model.Scene()
    for k in range(3000):
        holder, a, b = core.new_id(), core.new_id(), core.new_id()
        core.write(holder, kind="null", name=f"n{k}", settings={"kind": "null"})
        for oid, form in ((a, "render"), (b, "proxy")):
            core.write(oid, kind="mesh", name=f"m{oid}", parent=holder,
                       settings={"path": "a.usd", "prim": f"/p{k}", "purpose": form})
    ids = [o.id for o in core.objects.values() if o.kind == "mesh"]
    t = time.perf_counter()
    got = [read.purpose_twin(core, i) for i in ids]
    took = time.perf_counter() - t
    assert got[0] == ids[1] and got[1] == ids[0] and None not in got
    assert took < 0.1, f"{took:.2f} s for 6000 meshes (was 0.95 s: a search through the scene per mesh)"


def _render_only(path):
    """A live part: ground (default) and stones from a point instancer whose prototype has only a render mesh."""
    from pxr import Gf, Usd, UsdGeom
    tmp = path + ".build.usda"
    stage = Usd.Stage.CreateNew(tmp)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    inst = UsdGeom.PointInstancer.Define(stage, "/part/stones")
    _mesh(stage, "/part/stones/protos/stone/render", BOX, "render")
    inst.CreatePrototypesRel().AddTarget("/part/stones/protos/stone")
    inst.CreatePositionsAttr([Gf.Vec3f(x, 0, 6) for x in (-4.0, 0.0, 4.0)])
    inst.CreateProtoIndicesAttr([0, 0, 0])
    stage.Save()
    del stage
    os.replace(tmp, path)


def test_render_only_live_part_starts_hidden(h: H):
    with _Run(h) as r:
        _render_only(os.path.join(r.folder, "parts", "stones.usda"))
        r.until(lambda: r.part("stones").version == 1, "part shown")
        core, p = h.sc.core, r.part("stones")
        assert core.objects[p.object].geo.net.triangle_count == 36
        drawn = [o.name for o in h.v._visible_meshes() if read.mesh_net(o).triangle_count
                 or read.mesh_net(o).scatter is not None]
        assert drawn == [], ("a render-only part starts hidden in the proxy view (empty proxy twin)", drawn)
        assert r.live.shown_form(p) == "proxy" and _twin(h, r, "stones").geo.net.triangle_count == 0
        assert read.has_proxies(core) and h.w.purpose_buttons["proxy"].isEnabled()
        h.w.choose_purpose("render")
        assert _shown(h) == ["stones"], _shown(h)
