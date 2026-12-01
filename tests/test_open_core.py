"""Opening on the core (PLAN_2, package 4b): shapes are only computed when someone shows or reads a surface.
A hidden object (itself or through a null) and a hidden surface cost no shape on opening and in the first image;
when shown, exactly their shapes are computed, and the image is the same as for a scene that was never
hidden. Every shape is computed once on opening."""
import os

from tests.harness import H, OUT, SCENES
from sketch_machine.core import file, read, model


def _open_scene(h: H, path):
    h.w.viewport.scene.dirty = False
    scene, _data = file.open_scene(path)
    h.v.set_scene(scene)
    h.v._changed()
    h.pump(0.05)
    return h.sc


def _grid(fn):
    z = model.COUNTER["gitter"]
    fn()
    return model.COUNTER["gitter"] - z


def test_a_hidden_computes_no_shape(h: H):
    sc = _open_scene(h, os.path.join(SCENES, "watering_can.mule"))
    core = sc.core
    lines = [o for o in core.objects.values() if o.kind == "lines" and o.surfaces]
    all_items = sum(len(o.surfaces) for o in core.objects.values())
    # one object hidden itself, one through a null, one surface of a third hidden
    a, b, c = lines[0], lines[1], lines[2]
    nid = core.new_id()
    core.write(nid, kind="null", name="Gruppe", settings={"kind": "null"})
    core.write(b.id, parent=nid)
    core.step()
    h.v._changed()
    image_all = h.grab()
    core.write(nid, visible=False)
    core.write(a.id, visible=False)
    fl = c.surfaces[0]
    from dataclasses import replace
    core.write(c.id, surfaces=tuple(replace(f, settings=dict(f.settings, hidden=True)) if f is fl else f
                                       for f in c.surfaces))
    core.step()
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "oeffnen_verborgen.mule")
    file.save(sc, path)
    gone = len(a.surfaces) + len(b.surfaces) + 1

    computed = _grid(lambda: (_open_scene(h, path), h.grab()))
    assert computed == all_items - gone, f"opening and first image: {computed} shapes computed, shown are {all_items - gone}"
    sc, v = h.sc, h.v
    hidden_ids = read.hidden_ids(sc.core)
    assert {a.id, b.id, fl.id} <= hidden_ids and c.id not in hidden_ids, "hidden is not hidden after opening"
    # show: exactly the shapes of what was shown
    assert _grid(lambda: (v.set_hidden(a.id, False), h.grab())) == len(a.surfaces)
    assert _grid(lambda: (v.set_hidden(nid, False), h.grab())) == len(b.surfaces), "Null einblenden"
    assert _grid(lambda: (v.set_hidden(fl.id, False), h.grab())) == 1
    assert all(read.shown(sc.core, f.id) for o in sc.core.objects.values() for f in o.surfaces)
    n = h.diff(image_all, h.grab())
    assert 0 <= n <= 2, f"shown: different image than never hidden ({n})"
    # hide again and undo: nothing is computed anew (the results are at the block)
    assert _grid(lambda: (v.set_hidden(nid, True), h.grab(), v.undo(), h.grab())) == 0
    return f"{all_items} surfaces, hidden {gone}: {computed} shapes on opening"


def test_b_each_shape_once(h: H):
    """Open the core format and first image: every surface exactly one shape."""
    sc = _open_scene(h, os.path.join(SCENES, "topology.mule"))
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "oeffnen_einmal.mule")
    file.save(sc, path)
    all_items = sum(len(o.surfaces) for o in sc.core.objects.values())
    computed = _grid(lambda: (_open_scene(h, path), h.grab()))
    assert computed == all_items, (computed, all_items)
    return f"{all_items} surfaces, {computed} shapes"
