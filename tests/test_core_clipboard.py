"""Wave 3c – clipboard, instances and creating surfaces on the core, without a window: copy with new ids and
rewritten refs, never connected to the original; bytes between two windows; make instance independent."""
import numpy as np

from sketch_machine import instances
from sketch_machine.core import clipboard, surfaces, objects
from sketch_machine.core import fill_surface as ff
from sketch_machine.core import curve_surface as kf
from sketch_machine.core.model import Geo, Transform, Object, Scene, with_line

LEVEL = "core"


def _quad(geo, ids, z=0.0):
    corners = np.array([[0, 0, z], [1, 0, z], [1, 1, z], [0, 1, z]], float)
    for k, lid in enumerate(ids):
        users = {}
        if k > 0:
            users[0] = int(geo.line(ids[k - 1]).idx[-1])
        if k == 3:
            users[9] = int(geo.line(ids[0]).idx[0])
        geo = with_line(geo, lid, np.linspace(corners[k], corners[(k + 1) % 4], 10), users=users)
    return geo


def _scene():
    geo = _quad(Geo(), [11, 12, 13, 14])
    fl = kf.create(geo, 21, "Patch", [11, 12, 13, 14])
    transform = Transform(np.eye(3) * 1.5, [2.0, 0.0, 0.0])
    return Scene.from_objects([Object(0, kind="scene"), Object(5, kind="null", name="G", settings={"kind": "null"}),
                               Object(1, name="A", parent=5, transform=transform, geo=geo, surfaces=(fl,))], 100)


def test_copy_with_new_ids(h=None):
    core = _scene()
    ab = clipboard.copied(core, [5])
    assert [st["id"] for st in ab.objects] == [5, 1] and ab.tree == {1}
    shape = core.objects[1].grid(core.objects[1].surfaces[0])
    new, refs = clipboard.pasted(core, ab, "objects", line_object=lambda: "Stroke")
    core.step()
    g, o = (core.objects[i] for i in new)
    assert g.kind == "null" and g.name == "G_copy" and o.parent == g.id, "the copy hangs under the copy of the null"
    ids = {ln.id for ln in o.geo.lines}
    assert not ids & {11, 12, 13, 14} and set(o.surfaces[0].border) == ids, "edge names the copied lines"
    assert np.allclose(o.grid(o.surfaces[0]), shape) and o.transform is core.objects[1].transform
    # parts: only the surface – it comes with its edge lines, into a new object at the source's transform
    ab = clipboard.copied(core, [21])
    assert len(ab.parts) == 1 and len(ab.parts[0]["geo"].lines) == 4
    new, refs = clipboard.pasted(core, ab, "elements", line_object=lambda: "Stroke")
    target = core.objects[refs[0][0]]
    assert len(refs) == 4 and len(target.surfaces) == 1 and np.allclose(target.world(), core.objects[1].world())
    core.step()
    core.undo(), core.undo()
    assert set(core.objects) == {0, 5, 1}


def test_bytes_between_windows(h=None):
    core = _scene()
    ab = clipboard.copied(core, [5])
    raw = clipboard.as_bytes(ab)
    assert clipboard.from_bytes(raw) is None, "the own clipboard does not come back"
    own = clipboard.WINDOW
    try:
        clipboard.WINDOW = "anderes Fenster"
        back = clipboard.from_bytes(raw)
    finally:
        clipboard.WINDOW = own
    assert back is not None and [st["id"] for st in back.objects] == [5, 1] and back.tree == {1}
    empty = Scene.from_objects([Object(0, kind="scene")])
    new, _ = clipboard.pasted(empty, back, "objects", line_object=lambda: "Stroke")
    o = empty.objects[new[1]]
    assert o.name == "A" and o.parent == new[0], "in a foreign scene the copy keeps its name"
    assert np.allclose(o.world(), core.objects[1].world()) and o.grid(o.surfaces[0]) is not None
    assert clipboard.from_bytes(b"irgendwas") is None


def test_clipboard_of_another_version_is_reported(h=None):
    """A copy of a Mule of another version (the clipboard of core version 3 "mule-ablage", or another clipboard
    version) is never read wrongly: from_bytes reports it (clipboard.Foreign, a sentence for the artist)."""
    from sketch_machine import scenefile
    core = _scene()
    doc = scenefile.from_bytes(clipboard.as_bytes(clipboard.copied(core, [5])))
    assert doc["format"] == clipboard.FORMAT and doc["version"] == clipboard.VERSION
    old = {"format": "mule-ablage", "version": 1, "fenster": "x", "baum": [], "objekte": [], "teile": []}
    for foreign in (old, dict(doc, version=clipboard.VERSION + 1, window="x")):
        try:
            clipboard.from_bytes(scenefile.as_bytes(foreign))
        except clipboard.Foreign as exc:
            assert "Mule" in str(exc), str(exc)
        else:
            raise AssertionError(f"{foreign['format']} {foreign['version']} was not reported")
    assert clipboard.MIME not in clipboard.OLD_MIMES
    return "old clipboard and another clipboard version reported"


def test_foreign_window_translated_each_id(h=None):
    """Review G3, K3: from another window no pasted id points at something that happens to have the same id in the target –
    source of an instance, path and top of an array, plane under a line drop out if the target did not
    come along; edge and net of a surface that keeps its shape and names deleted lines get new
    ids (beneath the next free one of the target). In the same window valid refs stay."""
    from sketch_machine.core import hierarchy
    from sketch_machine.core import model
    a = Scene.from_objects([Object(0, kind="scene")], 10)
    source, l1 = a.new_id(), a.new_id()
    a.write(source, name="Quelle", geo=with_line(Geo(), l1, np.linspace([0, 0, 0], [1, 0, 0], 5)))
    inst = a.new_id()
    objects.instance_created(a, inst, source, "Instanz")
    arr = a.new_id()
    hierarchy.null_created(a, arr, "array", "Array", model.ONE, params={"path": l1, "up": l1, "count": 3})
    plane = a.new_id()
    a.write(plane, kind="plane", name="E", settings={"size_u": 1.0, "size_v": 1.0})
    tr, l2 = a.new_id(), a.new_id()
    geo = with_line(Geo(), l2, np.linspace([0, 0, 1], [1, 0, 1], 5), data={"plane": plane})
    geo = _quad(geo, [a.new_id() for _ in range(4)], z=2.0)
    border = [ln.id for ln in geo.lines[1:]]
    fl = kf.create(geo, a.new_id(), "Patch", border)
    fl = model.Surface(fl.id, fl.kind, fl.name, fl.border, dict(fl.data, shape=model.grid(fl, geo)), fl.settings)
    geo = model.without_line(geo, border[0])  # the surface keeps its shape and names the deleted edge line
    a.write(tr, name="Träger", geo=geo, surfaces=(fl,))
    a.step()
    raw = clipboard.as_bytes(clipboard.copied(a, [inst, arr, tr]))
    # window B: the same ids occupied differently
    b = Scene.from_objects([Object(0, kind="scene")], 10)
    for _ in range(40):
        k = b.new_id()
        b.write(k, name=f"B{k}", geo=with_line(Geo(), b.new_id(), np.linspace([5, 5, 5], [6, 6, 6], 3)))
    own = clipboard.WINDOW
    try:
        clipboard.WINDOW = "anderes Fenster"  # (B is another Mule)
        new, _ = clipboard.pasted(b, clipboard.from_bytes(raw), "objects", line_object=lambda: "Stroke")
    finally:
        clipboard.WINDOW = own
    b.step()
    after = {b.objects[i].name: b.objects[i] for i in new}
    assert after["Instanz"].settings["params"]["source"] is None, "the instance shows a foreign object"
    assert after["Array"].settings["params"]["path"] is None and after["Array"].settings["params"]["up"] is None
    t = after["Träger"]
    assert "plane" not in t.geo.lines[0].data, "the line lies on a foreign plane"
    named = {i for e in t.surfaces[0].border for i in (e if isinstance(e, tuple) else (e,))}
    assert all(i < b._next for i in named) and not named & set(b.objects), named
    assert sum(1 for i in named if t.geo.line(i) is None) == 1, "the deleted edge line did not get a new id"
    all_items = {i for o in b.objects.values() for i in model._ids(o)}
    assert max(all_items) < b._next
    # in the same window: valid refs outwards stay
    new, _ = clipboard.pasted(a, clipboard.copied(a, [inst, tr]), "objects", line_object=lambda: "Stroke")
    after = {a.objects[i].name: a.objects[i] for i in new}
    assert after["Instanz_copy"].settings["params"]["source"] == source
    assert after["Träger_copy"].geo.lines[0].data["plane"] == plane


def test_instance_standalone(h=None):
    core = _scene()
    nid = core.new_id()
    objects.instance_created(core, nid, 1, "A Instanz")
    assert core.objects[1].settings.get("origin") is not None, "the source gets a fixed origin"
    n = core.objects[nid]
    core.write(nid, transform=n.transform.then(np.eye(3) * 2.0, [0.0, 5.0, 0.0]))
    core.step()
    q = instances.source_transform(core.objects[1])
    m = core.objects[nid].transform.matrix() @ np.linalg.inv(q.matrix())
    expected = core.objects[1].world() @ m[:3, :3].T + m[:3, 3]
    new = objects.standalone(core, nid, lambda: "Stroke")
    core.step()
    assert nid not in core.objects and len(new) == 1
    assert np.allclose(core.objects[new[0]].world(), expected)
    core.undo()
    assert nid in core.objects and instances.source_of(core, core.objects[nid]).id == 1


def test_gaps_and_fill_surface(h=None):
    """Gap rule without a window: a short gap becomes a point, a long one a bridge; L shape folds as a curve surface."""
    geo = Geo()
    geo = with_line(geo, 1, np.linspace([0, 0, 0], [2, 0, 0], 10))
    geo = with_line(geo, 2, np.linspace([2.01, 0, 0], [2, 0, 2], 10))
    geo = with_line(geo, 3, np.linspace([2, 0, 2], [0, 0, 2], 10), users={0: int(geo.line(2).idx[-1])})
    ids = iter(range(50, 60))
    g2, lids, bridges, connected = surfaces.gaps_closed(geo, [1, 2, 3], lambda: next(ids))
    assert (bridges, connected) == (1, 1) and len(lids) == 4 and g2.check()
    loops = surfaces.outlines(g2, lids)
    fl = surfaces.fill_surfaces(g2, loops, lambda: next(ids), lambda: "F")
    assert len(fl) == 1 and fl[0].kind == ff.KIND
    ell = Geo()
    pts = [[0, 0, 0], [3, 0, 0], [3, 0, 1], [1, 0, 1], [1, 0, 3], [0, 0, 3], [0, 0, 0]]
    for k in range(6):
        users = {0: int(ell.line(k).idx[-1])} if k else {}
        if k == 5:
            users[9] = int(ell.line(1).idx[0])
        ell = with_line(ell, k + 1, np.linspace(pts[k], pts[k + 1], 10), users=users)
    hit = surfaces.curve_surface(ell, 70, "K", [1, 2, 3, 4, 5, 6])
    assert hit is not None and hit[1], "L shape: the grid folds"
