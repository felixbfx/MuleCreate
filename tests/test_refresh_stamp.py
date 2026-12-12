"""Stamps of imported meshes (Load Latest, refresh.py): every import carries the stamp of what it was read from - for USD
every file layer the stage used (references, sublayers, payloads, the package of a .usdz) with its time and size; a
changed, deleted or older layer copied back counts as a change and is read again, with fresh layers (no stale USD
cache). Without the window."""
import os
import shutil
import tempfile
import time

from sketch_machine import geometry, refresh
from sketch_machine.core import model, nets
from sketch_machine.core.model import Object, Scene

LEVEL = "core"

BOX = ([(-1, 0, -1), (1, 0, -1), (1, 0, 1), (-1, 0, 1), (-1, 2, -1), (1, 2, -1), (1, 2, 1), (-1, 2, 1)],
       [4] * 6, [0, 1, 2, 3, 4, 7, 6, 5, 0, 4, 5, 1, 1, 5, 6, 2, 2, 6, 7, 3, 3, 7, 4, 0])  # 12 triangles
TRI = ([(-1, 0, 0), (1, 0, 0), (0, 2, 0)], [3], [0, 1, 2])  # 1 triangle
TRI2 = ([(-2, 0, 0), (2, 0, 0), (0, 3, 0)], [3], [0, 1, 2])  # 1 triangle, same size in the file as TRI
QUAD = ([(-1, 0, 0), (1, 0, 0), (1, 2, 0), (-1, 2, 0)], [4], [0, 1, 2, 3])  # 2 triangles
NONE = ([(-1, 0, 0), (1, 0, 0), (0, 2, 0)], [], [])  # no faces


def core():
    return Scene.from_objects([Object(0, kind="scene")], 1)


def put(path, meshes=None, refs=None, payloads=None, default=None, purposes=None):
    """Write a USD file as another program does: a new file put in place. meshes {prim: shape}, refs/payloads {prim:
    file}, default: default prim."""
    from pxr import Usd, UsdGeom
    tmp = path + f".{time.time_ns()}.usda"
    stage = Usd.Stage.CreateNew(tmp)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    for prim, shape in (meshes or {}).items():
        m = UsdGeom.Mesh.Define(stage, prim)
        m.CreatePointsAttr(shape[0])
        m.CreateFaceVertexCountsAttr(shape[1])
        m.CreateFaceVertexIndicesAttr(shape[2])
        if (purposes or {}).get(prim):
            m.CreatePurposeAttr(purposes[prim])
    for prim, f in (refs or {}).items():
        stage.DefinePrim(prim).GetReferences().AddReference(f)  # (typeless: the referenced prim says what it is)
    for prim, f in (payloads or {}).items():
        stage.DefinePrim(prim).GetPayloads().AddPayload(f)
    if default:
        stage.SetDefaultPrim(stage.GetPrimAtPath(default))
    stage.GetRootLayer().Save()
    del stage
    os.replace(tmp, path)
    return path


def whole(c, path):
    """A mesh object that reads the whole file (no prim)."""
    oid = c.new_id()
    c.write(oid, kind="mesh", name="m", geo=model.Geo(net=geometry.load(path)), settings={"path": path.replace("\\", "/")})
    c.step()
    return oid


def tris(c, oid):
    return c.objects[oid].geo.net.triangle_count


def _changed(c):
    return sorted(oid for oid, _p in refresh.changed(c, ""))


def test_multi_prim_import_is_stamped_and_read_again(h=None):
    """MUSS 1: an import with several prims (nets._usd_tree) carries stamps - a changed file is found and read again."""
    folder = tempfile.mkdtemp()
    try:
        path = put(os.path.join(folder, "two.usda"), {"/g/a": BOX, "/g/b": BOX})
        c = core()
        top = nets.imported(c, path, lambda b: b)
        c.step()
        meshes = sorted(i for i in c.below(top) if c.objects[i].kind == "mesh")
        assert len(meshes) == 2, meshes
        put(path, {"/g/a": TRI, "/g/b": QUAD})  # (changed before anyone asked: the stamp of the import counts)
        assert _changed(c) == meshes, (_changed(c), [getattr(c.objects[i].geo.net, "stamp", None) for i in meshes])
        n, warnings = refresh.reload(c, "")
        assert n == 2 and not warnings, (n, warnings)
        assert [tris(c, i) for i in meshes] == [1, 2], [tris(c, i) for i in meshes]
        assert _changed(c) == []
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_every_import_has_a_stamp(h=None):
    """OBJ, a USD with one mesh, with several prims, with proxies, proxy forms added later, a scene opened again: every
    imported mesh knows what it was read from."""
    from pxr import Usd
    from sketch_machine.core import file, session
    folder = tempfile.mkdtemp()
    try:
        obj = os.path.join(folder, "t.obj")
        with open(obj, "w") as f:
            f.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        one = put(os.path.join(folder, "one.usda"), {"/a": BOX})
        two = put(os.path.join(folder, "two.usda"), {"/g/a": BOX, "/g/b": TRI})
        farm = put(os.path.join(folder, "farm.usda"), {"/f/r": BOX, "/f/p": TRI, "/f/only": QUAD},
                   purposes={"/f/r": "render", "/f/p": "proxy", "/f/only": "proxy"})
        c = core()
        for p in (obj, one, two, farm):
            nets.imported(c, p, lambda b: b)
        c.step()
        # an older import of the farm (before Mule knew proxies): its proxy forms come later
        older = nets.imported(c, farm, lambda b: b)
        for i in c.below(older):
            o = c.objects[i]
            if o.settings.get("purpose") == "proxy":
                c.remove(i)
            elif o.kind == "mesh":
                c.write(i, settings={k: v for k, v in o.settings.items() if k != "purpose"})
            else:
                c.write(i, settings={k: v for k, v in o.settings.items() if k != "proxies_known"})
        c.step()
        added = refresh.add_proxy_forms(c, "")
        c.step()
        meshes = [o for o in c.objects.values() if o.kind == "mesh"]
        unstamped = [o.name for o in meshes if getattr(o.geo.net, "stamp", None) is None]
        assert not unstamped, unstamped
        assert len(meshes) == 10 and added == 2, (len(meshes), added)
        path = os.path.join(folder, "s.mule")
        file.save(session.Session(c, folder), path)
        s, _data = file.open_scene(path)
        meshes = [o for o in s.core.objects.values() if o.kind == "mesh"]
        unstamped = [o.name for o in meshes if getattr(o.geo.net, "stamp", None) is None]
        assert len(meshes) == 10 and not unstamped and not s.warnings, (len(meshes), unstamped, s.warnings)
        assert refresh.changed(s.core, folder) == []
        _ = Usd
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_a_mesh_without_stamp_counts_as_changed(h=None):
    """A mesh whose stamp is unknown (a scene from an older Mule) is read again - it does not silently count as current:
    the file may have changed before anyone looked."""
    folder = tempfile.mkdtemp()
    try:
        path = put(os.path.join(folder, "a.usda"), {"/a": BOX})
        c = core()
        oid = c.new_id()
        old = geometry.load(path)
        c.write(oid, kind="mesh", name="m", geo=model.Geo(net=geometry.Geometry(old.vertices, old.faces)),
                settings={"path": path.replace("\\", "/")})
        c.step()
        put(path, {"/a": TRI})
        assert _changed(c) == [oid], _changed(c)
        refresh.reload(c, "")
        assert tris(c, oid) == 1 and _changed(c) == [], (tris(c, oid), _changed(c))
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_referenced_layer_changes(h=None):
    """MUSS 3: a.usda references b.usda - only b changed: found and read again with the new b (not USD's old layer);
    both changed; an older b copied back (older time, same size); b deleted."""
    folder = tempfile.mkdtemp()
    try:
        b = put(os.path.join(folder, "b.usda"), {"/b": TRI}, default="/b")
        a = put(os.path.join(folder, "a.usda"), {"/own": BOX}, refs={"/r": "./b.usda"})
        keep = os.path.join(folder, "b_first.usda")
        shutil.copy2(b, keep)
        c = core()
        oid = whole(c, a)
        assert tris(c, oid) == 13 and _changed(c) == [], (tris(c, oid), _changed(c))
        time.sleep(0.02)
        put(b, {"/b": QUAD}, default="/b")
        assert _changed(c) == [oid], ("only b changed", _changed(c), c.objects[oid].geo.net.stamp)
        refresh.reload(c, "")
        assert tris(c, oid) == 14, ("new b read", tris(c, oid))
        assert _changed(c) == []
        put(b, {"/b": BOX}, default="/b")
        put(a, {"/own": TRI}, refs={"/r": "./b.usda"})
        assert _changed(c) == [oid]
        refresh.reload(c, "")
        assert tris(c, oid) == 13, ("both changed", tris(c, oid))
        # the first b back (copied with its older time): a change, too
        put(b, {"/b": TRI2}, default="/b")
        refresh.reload(c, "")
        assert tris(c, oid) == 2 and os.path.getsize(b) == os.path.getsize(keep), (tris(c, oid), os.path.getsize(b),
                                                                                    os.path.getsize(keep))
        shutil.copy2(keep, b)
        assert os.path.getmtime(b) < os.path.getmtime(a)
        assert _changed(c) == [oid], ("older b copied back", _changed(c))
        refresh.reload(c, "")
        v = c.objects[oid].geo.net.vertices
        assert tris(c, oid) == 2 and abs(float(v[:, 1].max()) - 2.0) < 1e-6, (tris(c, oid), v.tolist())
        # b deleted: a change - read again without it
        os.remove(b)
        assert _changed(c) == [oid], ("b deleted", _changed(c))
        refresh.reload(c, "")
        assert tris(c, oid) == 1, ("without b", tris(c, oid))
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_payload_and_sublayer_change(h=None):
    folder = tempfile.mkdtemp()
    try:
        p = put(os.path.join(folder, "p.usda"), {"/p": TRI}, default="/p")
        s = put(os.path.join(folder, "s.usda"), {"/s": TRI})
        a = put(os.path.join(folder, "a.usda"), {"/own": BOX}, payloads={"/x": "./p.usda"})
        from pxr import Sdf
        layer = Sdf.Layer.FindOrOpen(a)
        layer.subLayerPaths.append("./s.usda")
        layer.Save()
        del layer
        c = core()
        oid = whole(c, a)
        assert tris(c, oid) == 14, tris(c, oid)
        put(p, {"/p": BOX}, default="/p")
        assert _changed(c) == [oid], ("payload changed", _changed(c))
        refresh.reload(c, "")
        assert tris(c, oid) == 25, ("new payload", tris(c, oid))
        put(s, {"/s": QUAD})
        assert _changed(c) == [oid], ("sublayer changed", _changed(c))
        refresh.reload(c, "")
        assert tris(c, oid) == 26, ("new sublayer", tris(c, oid))
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_usdz_package(h=None):
    """A .usdz: its layers are stamped by the package; a new package is read again with its new inner layers."""
    from pxr import UsdUtils
    folder = tempfile.mkdtemp()
    try:
        src = os.path.join(folder, "src")
        os.makedirs(src)
        put(os.path.join(src, "b.usda"), {"/b": TRI}, default="/b")
        a = put(os.path.join(src, "a.usda"), {"/own": BOX}, refs={"/r": "./b.usda"})
        z = os.path.join(folder, "pkg.usdz")
        UsdUtils.CreateNewUsdzPackage(a, z)
        c = core()
        oid = whole(c, z)
        assert tris(c, oid) == 13, tris(c, oid)
        stamp = c.objects[oid].geo.net.stamp
        assert [os.path.normcase(e[0]) for e in stamp] == [os.path.normcase(os.path.normpath(z))], stamp
        put(os.path.join(src, "b.usda"), {"/b": QUAD}, default="/b")
        tmp = os.path.join(folder, "new.usdz")
        UsdUtils.CreateNewUsdzPackage(a, tmp)
        os.replace(tmp, z)
        assert _changed(c) == [oid], _changed(c)
        refresh.reload(c, "")
        assert tris(c, oid) == 14, ("new inner layer of the package", tris(c, oid))
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_empty_prim_comes_back(h=None):
    """A prim that becomes empty, then has faces again: the empty state carries its own stamp, the filled one is
    found and read again."""
    folder = tempfile.mkdtemp()
    try:
        path = put(os.path.join(folder, "two.usda"), {"/g/a": BOX, "/g/b": TRI})
        c = core()
        top = nets.imported(c, path, lambda b: b)
        c.step()
        a = next(i for i in c.below(top) if c.objects[i].name == "a")
        put(path, {"/g/a": NONE, "/g/b": TRI})
        refresh.reload(c, "")
        assert tris(c, a) == 0, tris(c, a)
        assert c.objects[a].geo.net is not geometry.EMPTY and c.objects[a].geo.net.stamp
        put(path, {"/g/a": QUAD, "/g/b": TRI})
        assert a in _changed(c), _changed(c)
        refresh.reload(c, "")
        assert tris(c, a) == 2, tris(c, a)
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_live_loader_reads_the_new_referenced_layer(h=None):
    """live_loader: a delivery that refers to another file is flattened with the current state of that file, and read
    with it."""
    from sketch_machine import live_loader
    folder = tempfile.mkdtemp()
    try:
        b = put(os.path.join(folder, "b.usda"), {"/b": TRI}, default="/b")
        a = put(os.path.join(folder, "a.usda"), {"/own": BOX}, refs={"/r": "./b.usda"})
        versions = os.path.join(folder, "versions")
        _n, f1, _s, _t = live_loader.take(a, versions)
        assert live_loader.read(f1, rays=False)[1]["triangles"] == 13
        geometry._open_stage(a)  # (the delivered file is known to this process with its old b)
        put(b, {"/b": QUAD}, default="/b")
        _n, f2, _s, _t = live_loader.take(a, versions)
        assert live_loader.read(f2, rays=False)[1]["triangles"] == 14, live_loader.read(f2, rays=False)[1]["triangles"]
        assert live_loader.read(a, rays=False)[1]["triangles"] == 14
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_a_layer_written_while_it_is_read(h=None):
    """A layer that changes while the stage is read (a Houdini export writes its layers one after another): the stamp is
    the state from before the reading, so Load Latest still finds the change - the first time a file is read and when a
    known file is read again."""
    from pxr import Usd
    folder = tempfile.mkdtemp()
    opened = Usd.Stage.Open
    try:
        b = put(os.path.join(folder, "b.usda"), {"/b": TRI}, default="/b")
        a = put(os.path.join(folder, "a.usda"), {"/own": BOX}, refs={"/r": "./b.usda"})
        later = []

        def open_then_write(*args, **kw):
            stage = opened(*args, **kw)
            for shape in later[:1]:
                put(b, {"/b": shape}, default="/b")  # (the rest of the export lands right after USD read b)
            later[:1] = []
            return stage
        Usd.Stage.Open = open_then_write
        c = core()
        later.append(QUAD)
        oid = whole(c, a)
        assert tris(c, oid) == 13 and _changed(c) == [oid], ("first reading", tris(c, oid), _changed(c))
        refresh.reload(c, "")
        assert tris(c, oid) == 14 and _changed(c) == [], (tris(c, oid), _changed(c))
        put(a, {"/own": TRI}, refs={"/r": "./b.usda"})
        later.append(BOX)
        refresh.reload(c, "")
        assert tris(c, oid) == 3 and _changed(c) == [oid], ("read again", tris(c, oid), _changed(c))
        refresh.reload(c, "")
        assert tris(c, oid) == 13 and _changed(c) == [], (tris(c, oid), _changed(c))
    finally:
        Usd.Stage.Open = opened
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_layers_are_looked_up_once_per_reading(h=None):
    """Load Latest of an import with many prims from a file with many layers: each layer's file is looked up a few
    times per click, not once per mesh."""
    folder = tempfile.mkdtemp()
    calls = []
    looked = geometry._stat
    try:
        refs = {f"/root/r{i}": put(os.path.join(folder, f"l{i}.usda"), {f"/g/m{j}": BOX for j in range(4)}, default="/g")
                for i in range(6)}
        path = put(os.path.join(folder, "root.usda"), refs=refs)
        c = core()
        nets.imported(c, path, lambda b: b)
        c.step()
        put(path, refs=refs)
        geometry._stat = lambda f: calls.append(f) or looked(f)
        n, _w = refresh.reload(c, "")
        assert n == 24 and len(calls) <= 4 * 7, (n, len(calls))
    finally:
        geometry._stat = looked
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)
