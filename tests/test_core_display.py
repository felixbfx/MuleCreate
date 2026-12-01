"""PLAN_2 step D, without a window: what the display reads at the core (core/read/), depends on the parts of the core –
a write costs what it touches, and undo/redo cost nothing."""
import os

import numpy as np

from tests.harness import SCENES
from sketch_machine.core import selection, file, read, model

LEVEL = "core"


def _object(name="watering_can"):
    sc, _ = file.open_scene(os.path.join(SCENES, f"{name}.mule"))
    core = sc.core
    o = max((o for o in core.objects.values() if o.kind == "lines"), key=lambda o: len(o.surfaces))
    return sc, core, o


def test_net_hangs_at_computed_result(h=None):
    """The display net of a surface that a write does not touch is THE SAME at the new block (the same fields);
    only that of the touched ones is built. Undo resets the block – nothing is built. The outline likewise."""
    sc, core, o = _object()
    geo0, fl0 = o.geo, o.surfaces
    net = lambda: {fl.id: read.net(fl, core.objects[o.id].geo) for fl in core.objects[o.id].surfaces}
    outline = lambda: {fl.id: read.outline(fl, core.objects[o.id].geo) for fl in core.objects[o.id].surfaces}
    n0, u0 = net(), outline()
    assert all(n is not None for n in n0.values())
    probe = lambda z: sum(model.touched(fl, geo0, geo0, model.change(
        geo0, model.offset(geo0, [z], geo0.P[z] + [0.0, 0.04, 0.0]))) for fl in fl0)
    row = next(z for z in range(len(geo0.P)) if 0 < probe(z) < len(fl0))
    z0 = model.COUNTER["net"]
    core.write(o.id, geo=model.offset(geo0, [row], geo0.P[row] + [0.0, 0.04, 0.0]))
    core.step()
    n1, u1 = net(), outline()
    other = [fid for fid in n1 if n1[fid] is not n0[fid]]
    assert 0 < len(other) < len(fl0) and model.COUNTER["net"] - z0 == len(other)
    assert all((u1[fid] is u0[fid]) == (fid not in other) for fid in n1), "outline: new exactly at the touched surfaces"
    assert all(not np.array_equal(n1[fid][0], n0[fid][0]) for fid in other if n1[fid][0].shape == n0[fid][0].shape)
    z1 = model.COUNTER["net"]
    core.undo()
    assert all(a is b for a, b in zip(net().values(), n0.values())) and model.COUNTER["net"] == z1, "undo built nets"
    core.redo()
    assert all(a is b for a, b in zip(net().values(), n1.values())) and model.COUNTER["net"] == z1, "redo built nets"
    return f"{len(other)} of {len(fl0)} nets new"


def test_untouched_stays_same_part(h=None):
    """After a write that shifts a point, at the core all lines are the same records, paint layer and
    transform the same parts, and every surface that it did not touch is the same record with THE SAME
    compute result and net (that is how the display recognizes what it uploads) – also across undo and redo. The world points of a line (read.points) are
    derived: computed once per state, where the core has the line; only the lines at the shifted point stand
    elsewhere."""
    sc, core, o = _object()
    geo0, surfaces_0, paint_0, transform_0 = o.geo, o.surfaces, o.paint, o.transform
    world_0 = {ln.id: read.points(o, ln) for ln in geo0.lines}
    res_0 = {fl.id: model.result(fl, geo0) for fl in o.surfaces}
    probe = lambda z: sum(model.touched(fl, geo0, geo0, model.change(
        geo0, model.offset(geo0, [z], geo0.P[z] + [0.0, 0.04, 0.0]))) for fl in o.surfaces)
    row = next(z for z in range(len(geo0.P)) if 0 < probe(z) < len(o.surfaces))  # touches one surface, not all
    core.write(o.id, geo=model.offset(geo0, [row], geo0.P[row] + [0.0, 0.04, 0.0]))
    core.step()
    o1 = core.objects[o.id]
    assert o1.geo.lines is geo0.lines and o1.paint is paint_0 and o1.transform is transform_0
    moved = {ln.id for ln in geo0.lines if row in ln.idx}
    world_1 = {ln.id: read.points(o1, ln) for ln in o1.geo.lines}
    assert {i for i in world_1 if not np.array_equal(world_1[i], world_0[i])} == moved, "elsewhere: exactly the lines at the point"
    assert all(np.array_equal(world_1[ln.id], o1.transform.world(o1.geo.P[ln.idx])) for ln in o1.geo.lines)
    assert all(read.points(o1, ln) is world_1[ln.id] for ln in o1.geo.lines), "world points computed twice"
    res_1 = {fl.id: model.result(fl, o1.geo) for fl in o1.surfaces}
    touched = {i for i in res_1 if res_1[i] is not res_0[i]}
    mask = model.change(geo0, o1.geo)
    assert touched == {fl.id for fl in surfaces_0 if model.touched(fl, geo0, geo0, mask)}, "recomputed: exactly the touched ones"
    untouched = [fl for fl in surfaces_0 if fl.id not in touched]
    assert untouched and all(o1.surface(fl.id) is fl for fl in untouched), "untouched surface: different record"
    assert all(read.net(fl, o1.geo) is read.net(fl, geo0) for fl in untouched)
    core.undo()
    o2 = core.objects[o.id]
    assert o2.geo is geo0 and all(model.result(fl, o2.geo) is res_0[fl.id] for fl in o2.surfaces), "Undo: anderer Block"
    assert all(np.array_equal(read.points(o2, ln), world_0[ln.id]) for ln in o2.geo.lines)
    core.redo()
    o3 = core.objects[o.id]
    assert o3.geo is o1.geo and all(model.result(fl, o3.geo) is res_1[fl.id] for fl in o3.surfaces), "Redo: anderer Block"
    return f"{len(moved)} of {len(world_0)} lines moved, {len(touched)} of {len(res_0)} surfaces recomputed"


def test_marks_hang_at_the_lines(h=None):
    """Point marks (point and edge mode): which points they are depends on the lines part – a shifted point asks
    nothing anew; only free line ends are open."""
    sc, core, o = _object()
    sw = selection.Switches()
    fixed_, free = selection.marks(o, sw)
    user = o.geo.user()
    assert len(fixed_) and len(set(fixed_.tolist())) == len(fixed_) and not set(fixed_.tolist()) & set(free.tolist())
    assert all(len(user[z]) == 1 for z in free.tolist())
    row = int(fixed_[0])
    core.write(o.id, geo=model.offset(o.geo, [row], o.geo.P[row] + [0.0, 0.04, 0.0]))
    a, b = selection.marks(core.objects[o.id], sw)
    assert a is fixed_ and b is free, "shifted points: the marks were determined anew"
    return f"{len(fixed_)} connected, {len(free)} open"
