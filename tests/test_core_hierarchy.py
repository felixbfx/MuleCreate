"""Wave 3c – hide, settings, groups on the core, without a window (core/hierarchy.py): H, Shift+H, Alt+H,
material, bindingness, colour of a null, values of the panels – ONE undo step per gesture that brings back the same
blocks; a drag on the slider (many values, open step) is one step."""
import numpy as np

from sketch_machine.core import hierarchy as gl
from sketch_machine.core import curve_surface as kf
from sketch_machine.core.model import Geo, Transform, Object, Scene, with_line

LEVEL = "core"


def _quad(geo, ids, z=0.0):
    corners = np.array([[0, 0, z], [1, 0, z], [1, 1, z], [0, 1, z]], float)
    for k, lid in enumerate(ids):
        a, b = corners[k], corners[(k + 1) % 4]
        users = {}
        if k > 0:
            users[0] = int(geo.line(ids[k - 1]).idx[-1])
        if k == 3:
            users[9] = int(geo.line(ids[0]).idx[0])
        geo = with_line(geo, lid, np.linspace(a, b, 10), users=users)
    return geo


def _scene():
    """Scene: null 5 with line object 1 (square 11–14 and curve surface 21) beneath it, line object 2 (a line 31),
    mesh 3, own plane 4, fixed plane 6."""
    geo = _quad(Geo(), [11, 12, 13, 14])
    fl = kf.create(geo, 21, "Patch", [11, 12, 13, 14])
    objects = [Object(0, kind="scene"),
               Object(6, kind="plane", name="XY", settings={"preset": True}),
               Object(4, kind="plane", name="Ebene"),
               Object(5, kind="null", name="Null", settings={"kind": "null"}),
               Object(1, name="A", parent=5, geo=geo, surfaces=(fl,)),
               Object(2, name="B", geo=with_line(Geo(), 31, np.linspace([0, 0, 2], [1, 0, 2], 5))),
               Object(3, kind="mesh", name="M", settings={"path": "x.usda"})]
    return Scene.from_objects(objects, 100)


def _snapshot(core):
    return {i: o.parts() for i, o in core.objects.items()}


def _equal(a, b):
    return a.keys() == b.keys() and all(all(x is y for x, y in zip(a[i], b[i])) for i in a)


def test_hide_isolate_all_show(h=None):
    core = _scene()
    prior = _snapshot(core)
    # H: object 2 and line 11 in object 1
    assert gl.hidden_set(core, [2], {1: [11]}) == (1, 1)
    core.step()
    assert not core.objects[2].visible and core.objects[1].geo.line(11).data.get("hidden")
    assert core.objects[1].surfaces[0] is prior[1][6][0], "hiding a line does not touch the surface"
    # Alt+H: everything back
    assert gl.all_shown(core) == (1, 1)
    core.step()
    assert core.objects[2].visible and not core.objects[1].geo.line(11).data.get("hidden")
    assert gl.all_shown(core) == (0, 0), "nothing hidden any more"
    core.undo(), core.undo()
    assert _equal(_snapshot(core), prior), "two steps back: the same blocks"

    # Shift+H on object 2: everything else off – the null above nothing selected, mesh, own plane; the fixed one not
    assert gl.isolated(core, [2])
    core.step()
    vis = {i: o.visible for i, o in core.objects.items()}
    assert vis[2] and not vis[5] and not vis[3] and not vis[4] and vis[6]
    core.undo()
    # Shift+H on the surface: its object and the null above it stay, the object's lines go off
    assert gl.isolated(core, [21])
    core.step()
    o = core.objects[1]
    assert o.visible and core.objects[5].visible and not core.objects[2].visible
    assert all(ln.data.get("hidden") for ln in o.geo.lines) and not o.surfaces[0].settings.get("hidden")
    core.undo()
    # Shift+H on the null: everything beneath it stays (object 1 entirely, with surface and lines)
    assert gl.isolated(core, [5])
    core.step()
    assert core.objects[1].visible and not any(ln.data.get("hidden") for ln in core.objects[1].geo.lines)
    assert not core.objects[2].visible
    core.undo()
    # selected line: the object stays, its other lines go off
    assert gl.isolated(core, [], {1: [12]})
    core.step()
    ln = {l.id: bool(l.data.get("hidden")) for l in core.objects[1].geo.lines}
    assert ln == {11: True, 12: False, 13: True, 14: True} and core.objects[1].surfaces[0].settings.get("hidden")
    core.undo()
    assert _equal(_snapshot(core), prior)
    assert not gl.isolated(core, []), "nothing without a selection"


def test_settings(h=None):
    core = _scene()
    prior = _snapshot(core)
    shape = core.objects[1].grid(core.objects[1].surfaces[0])
    assert gl.material_set(core, [21, 2], "ton") == [21], "only surfaces have a material"
    core.step()
    o = core.objects[1]
    assert o.surfaces[0].settings["material"] == "ton"
    assert o.grid(o.surfaces[0]) is shape, "material computes no shape"
    assert gl.binding_set(core, [21, 5, 3, 2], "fixed") == [21, 5, 3]
    core.step()
    assert core.objects[1].surfaces[0].settings["binding"] == "fixed" and core.objects[5].settings["binding"] == "fixed"
    assert gl.binding_set(core, [5], None) == [5] and "binding" not in core.objects[5].settings, "None: erbt"
    core.step()
    assert gl.null_color_set(core, [5, 1], (200, 10, 10)) == [5]
    assert gl.null_color_set(core, [5], [200, 10, 10]) == [], "the same colour: nothing"
    core.step()
    assert tuple(core.objects[5].settings["color"]) == (200, 10, 10)
    for _ in range(4):
        core.undo()
    assert _equal(_snapshot(core), prior)


def test_drag_at_slider_is_a_step(h=None):
    """A drag on the slider writes many values into an open step; back stands the value before the drag."""
    core = _scene()
    core.write(5, settings={"kind": "array", "params": {"count": 6, "rand_rot": 0.0}})
    core.step()
    before = core.objects[5].settings
    for v in np.linspace(0.1, 0.9, 9):
        assert gl.null_value_set(core, 5, "rand_rot", float(v))
    core.step()
    assert core.objects[5].settings["params"]["rand_rot"] == 0.9
    for v in (0.2, 0.5):
        gl.settings_set(core, 21, opacity=v)
    core.step()
    core.undo()
    assert "opacity" not in core.objects[1].surfaces[0].settings
    core.undo()
    assert core.objects[5].settings is before, "one step for the whole drag"


def test_groups_create_dissolve(h=None):
    """Create null (children beneath it, transform in the world stays), dissolve (children one level up), no cycle,
    no children under an instance; one step each."""
    from sketch_machine.core.model import ONE
    core = _scene()
    prior = _snapshot(core)
    assert gl.tree_selection(core, [21, 1, 5]) == [5], "surface counts as its object that lies under the selected null"
    assert gl.tree_selection(core, [21, 2]) == [1, 2]
    lo, hi = gl.box(core, [5])
    assert np.allclose(lo, [0, 0, 0]) and np.allclose(hi, [1, 1, 0])
    nid = core.new_id()
    assert gl.null_created(core, nid, "null", gl.unique_name(core, "Null", "null"), ONE, None, [2, 5]) == [2, 5]
    core.step()
    assert core.objects[nid].name == "Null_1" and core.objects[2].parent == nid and core.objects[5].parent == nid
    assert core.objects[2].transform is prior[2][4], "reparenting moves nothing"
    assert gl.reparented(core, [nid], 1) == [] and gl.reparented(core, [nid], 5) == [], "no cycle"
    inst = core.new_id()
    gl.null_created(core, inst, "instance", "Instanz", ONE, params={"source": 1})
    assert gl.reparented(core, [2], inst) == [], "an instance has no children"
    core.step()
    assert gl.dissolved(core, [nid, inst]) == [5, 2], "the instance is no group"
    core.step()
    assert nid not in core.objects and inst in core.objects and core.objects[5].parent is None
    assert gl.mirror_side(core, ONE, "zy", [1]) == 1
    core.undo(), core.undo(), core.undo()
    assert _equal(_snapshot(core), prior)


def test_extract_and_merge(h=None):
    """Ctrl+G: lines move into a new object – a surface only entirely (otherwise its lines stay), shared
    points with remaining lines become their own; merging puts objects into the first (transform converted)."""
    from sketch_machine.core import objects
    from sketch_machine.core.model import Transform
    core = _scene()
    o = core.objects[1]
    geo = with_line(o.geo, 15, np.linspace([1, 0, 0], [3, 0, 0], 6), users={0: int(o.geo.line(11).idx[-1])})
    core.write(1, geo=geo)
    core.step()
    shape = core.objects[1].grid(core.objects[1].surfaces[0])
    prior = _snapshot(core)
    assert objects.migration(core.objects[1], [11, 15]) == ({15}, set(), {11}), "11 belongs to a half-selected surface"
    n, fl, held = objects.extracted(core, {1: [11, 12, 13, 14]}, 50, "Neu", 5)
    core.step()
    assert (n, fl, held) == (4, [21], 0)
    new, old = core.objects[50], core.objects[1]
    assert new.parent == 5 and [ln.id for ln in old.geo.lines] == [15] and not old.surfaces
    assert np.allclose(new.grid(new.surfaces[0]), shape), "the surface keeps its shape"
    assert new.geo.check() and old.geo.check() and len(old.geo.P) == 6, "the corner point is now there twice"
    core.undo()
    assert _equal(_snapshot(core), prior)
    # merge: object 2 with its own transform into object 1
    core.write(2, transform=Transform(np.eye(3) * 2.0, [0.0, 5.0, 0.0]))
    core.step()
    world_2 = core.objects[2].world()[core.objects[2].geo.line(31).idx]
    assert objects.merged(core, [1, 2]) == 1
    core.step()
    a = core.objects[1]
    assert 2 not in core.objects and {ln.id for ln in a.geo.lines} == {11, 12, 13, 14, 15, 31}
    assert np.allclose(a.world()[a.geo.line(31).idx], world_2), "in the world everything stays where it was"
    core.undo()
    assert 2 in core.objects


def test_merge_redirects_all_notes(h=None):
    """Review G3: merging (objects.moved) redirects object anchors and arms of ALL notes to the one object –
    also those of the project note and the shot notes in object 0, not only those of the notes in space."""
    from sketch_machine.core import read, notes, objects
    core = _scene()
    anchor = [notes.anchor([0.0, 0.0, 2.0], members=[notes.arm(2)]), dict(notes.anchor([0.0, 0.0, 2.0]), obj=2)]
    core.write(0, settings={"global_note": {"title": "Projekt", "board": {}, "anchors": anchor},
                            "timing": {"notes": [{"id": 90, "title": "Shot", "anchors": anchor}],
                                       "global_note": {"id": 91, "title": "Global", "anchors": anchor}}})
    core.write(7, kind="note", name="Im Raum", settings={"pos": [0, 0, 0], "anchors": anchor})
    core.step()
    assert set(read.note_ids(core)) == {7, read.PROJECT_NOTE, 90, 91}
    assert objects.merged(core, [1, 2]) == 1
    core.step()
    for nid in read.note_ids(core):
        a = notes.snapshot(core, nid)["anchors"]
        assert a[0]["members"][0]["obj"] == 1 and a[1]["obj"] == 1, (nid, a)
    core.undo()
    assert notes.snapshot(core, 90)["anchors"][1]["obj"] == 2, "Undo"
    return "space, project, shot and Global redirected"


def test_width_write_is_not_a_shape(h=None):
    """Scaling widths (width drag) replaces only the widths: the point table, the form of the lines, the surfaces part and
    what is derived of the lines (their points relative to the object) stay the same objects; no surface follows up; the
    parts differ only in widths (only_widths) - the display uploads only widths. Undo puts everything back."""
    from sketch_machine.core import model, read
    core = _scene()
    o = core.objects[1]
    geo, surfaces = o.geo, o.surfaces  # (the object is written in place: its parts before)
    before = _snapshot(core)
    points = {ln.id: read.local(o, ln) for ln in geo.lines}
    n0 = model.COUNTER["eingaben"]
    n = gl.widths_scaled(core, [(1, ln.id, np.ones(len(ln.width), bool)) for ln in geo.lines], 2.0, 10.0)
    core.step()
    new = core.objects[1]
    assert n == 4
    assert new.geo is not geo and new.geo.P is geo.P and new.geo.lines.form() is geo.lines.form()
    assert new.surfaces is surfaces, "no surface followed up: the surfaces part stays"
    assert model.COUNTER["eingaben"] == n0, "no input of a surface asked anew"
    assert model.only_widths(geo, new.geo) and not model.only_widths(geo, _quad(Geo(), [11, 12, 13, 14], z=1.0))
    for a, b in zip(geo.lines, new.geo.lines):
        assert np.allclose(b.width, 2 * a.width) and b.idx is a.idx and b.data is a.data
        assert read.local(new, b) is points[a.id], "the points relative to the object are the same field"
    core.undo()
    assert _equal(_snapshot(core), before)
