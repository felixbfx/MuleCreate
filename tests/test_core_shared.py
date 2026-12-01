"""Shared points of free lines on a surface (in the old matching Scene._derive_shared_uv): if two free
lines on a curve surface or a loft share a point, or a free line shares a point with an edge or net line,
the point gets ONE location on the surface; the line's uv in between goes along proportionally. Without a window – compared
with the old program on two small scenes, and session against loaded file.

The old program built the scenes once (curve surface with transverse and longitudinal line; tube through three circles with
longitudinal lines); converted they are in the core format under tests/assets/kern_gemeinsam_*.mule. What the old program did
with the same free lines and connections is in tests/assets/kern_gemeinsam_alt.json – recorded at
state 2e2711c, before the old scene model was deleted."""
import json
import os
import tempfile

import numpy as np

from sketch_machine import scenefile
from sketch_machine.core import move as bw, file, curve_surface as kf, loft_surface as lf, model
from sketch_machine.core.model import as_tree, from_tree, with_line, connected, row_from

LEVEL = "core"
EMPTY = np.zeros((0, 2))
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


def _old(part):
    with open(os.path.join(ASSETS, "kern_gemeinsam_alt.json"), encoding="utf-8") as f:
        return json.load(f)[part]


def _loaded(sz):
    path = os.path.join(tempfile.mkdtemp(prefix="mule_kern_"), "szene.mule")
    scenefile.write_binary(path, as_tree(sz.snapshot()))
    return from_tree(scenefile.read_binary(path))


def _with_free_lines(d, file_name):
    """The starting scene (core format) and on it the free lines of the recorded state, bound (only the surface
    named, following binds) and still unconnected -> (scene, object). Bound as in the old program."""
    sz = file.open_scene(os.path.join(ASSETS, file_name))[0].core
    obj = sz.objects[d["object"]]
    fl = obj.surfaces[0]
    assert fl.id == d["surface"]
    geo = obj.geo
    for ln in d["lines"].values():
        geo = with_line(geo, ln["id"], np.array(ln["points"]), width=np.array(ln["breiten"]), node=ln["node"],
                        on_surface=(fl.id, EMPTY))
    sz.write(obj.id, geo=geo)
    bound = {n: float(np.abs(obj.geo.line(ln["id"]).on_surface[1] - np.array(ln["uv_gebunden"])).max())
                for n, ln in d["lines"].items()}
    assert max(bound.values()) < 1e-9, f"precondition: bound the same as in the old program ({bound})"
    return sz, obj


def _connect(d, sz, obj):
    """Connect the pairs of the recorded state: (stays, goes) – the second spot moves onto the first."""
    geo = obj.geo
    for a, ka, b, kb in d["paare"]:
        geo = connected(geo, row_from(geo, a, ka), row_from(geo, b, kb))
    sz.write(obj.id, geo=geo)
    obj.geo.check(strict=True)


def _both(connect=True):
    """Curve surface with net, four free lines on it, bound; then connected – with net line, edge and
    each other, as in the old program. -> (recorded state, scene, object, {name: line id})"""
    d = _old("quadrat")
    sz, obj = _with_free_lines(d, "kern_gemeinsam_quadrat.mule")
    free = {n: ln["id"] for n, ln in d["lines"].items()}
    if not connect:
        return d, sz, obj, free
    _connect(d, sz, obj)
    for cid, p in d["kurven_nach_verbinden"].items():
        dd = float(np.abs(obj.geo.points(obj.geo.line(int(cid))) - np.array(p)).max())
        assert dd < 1e-12, f"precondition: the same points as in the old program (line {cid}: {dd:.3g})"
    return d, sz, obj, free


def test_shared_points_how_in_old_program(h=None):
    """After connecting, every shared point has ONE location on the surface. Against the old program: at shared
    ENDS (net line, edge, two free lines) bit-identical. At shared INNER nodes the old program counts the
    shift twice (Scene._derive_shared_uv: the piece before and the piece after both add it) –
    the node lands on the other side of its location. The core computes it once; if in the old program the right location is put in
    at exactly these nodes, the surface is the same too (recorded counter-check)."""
    _d, _sz, before, _f = _both(connect=False)
    d, sz, obj, free = _both()
    fl = obj.surfaces[0]
    uv_before = {n: before.geo.line(i).on_surface[1] for n, i in free.items()}
    uv_old = {n: np.array(d["uv_nach_verbinden"][n]) for n in free}
    uv_new = {n: obj.geo.line(i).on_surface[1] for n, i in free.items()}
    net = {i: obj.geo.line(i).on_surface[1] for k in "uv" for e, _ in fl.data["net"][k] for i in e}
    across, lengthwise = (next(uv for uv in net.values() if np.ptp(uv[:, a]) < 1e-9) for a in (0, 1))
    # 1. end on a net line: exactly its row; end on the edge: exactly the edge
    assert abs(uv_new["f1"][0][0] - across[0][0]) < 1e-12 and abs(uv_before["f1"][0][0] - across[0][0]) > 0.5, \
        "the end on the transverse line does not lie on its row"
    assert abs(uv_new["f2"][-1][1] - (fl.data["net"]["m"] - 1)) < 1e-12, "the end on the edge does not lie on the edge"
    # 2. two free lines share an end: one location, the middle of the two
    assert np.array_equal(uv_new["f1"][-1], uv_new["f2"][0]), "shared end: two locations on the surface"
    assert np.allclose(uv_new["f1"][-1], (uv_before["f1"][-1] + uv_before["f2"][0]) / 2, atol=1e-12)
    # 3. inner node on the longitudinal line: exactly its column
    assert abs(uv_new["f3"][29][1] - lengthwise[0][1]) < 1e-12, "the inner node on the longitudinal line does not lie on its column"
    # 4. two free lines share an inner point: one location
    assert np.allclose(uv_new["f1"][29], uv_new["f4"][29], atol=1e-12), "shared inner point: two locations"
    # in between the uv goes along proportionally: the neighbor of a shifted end has moved almost as far as the end
    jerk = uv_new["f1"] - uv_before["f1"]
    assert np.allclose(jerk[1], jerk[0] * (28 / 29) + jerk[29] * (1 / 29), atol=1e-12), "the uv in between did not go along proportionally"
    # against the old program
    d2 = float(np.abs(uv_new["f2"] - uv_old["f2"]).max())
    assert d2 == 0.0, f"f2 (only ends shared): uv deviates by {d2:.3g} grid steps"
    inner = {}
    for n in ("f1", "f3", "f4"):
        ab = np.abs(uv_new[n] - uv_old[n]).max(axis=1)
        assert float(np.delete(ab, 29).max()) < 1e-12, f"{n}: uv deviates also beside the inner node ({np.delete(ab, 29).max():.3g})"
        double = uv_before[n][29] + 2 * (uv_new[n][29] - uv_before[n][29])
        assert np.allclose(uv_old[n][29], double, atol=1e-9), f"{n}: the old program is not at \"shift doubled\""
        inner[n] = float(ab[29])
    dg = float(np.abs(obj.grid(fl) - np.array(d["gitter_nach_verbinden"])).max())
    # the counter-check: in the old program the core's location was put in at the three inner nodes -> the same surface
    gp = d["gegenprobe"]
    for n in free:
        assert np.allclose(uv_new[n], gp["uv_eingesetzt"][n], atol=1e-12), f"{n}: the core computes a different location today than the one that was put in"
        assert np.allclose(gp["uv_danach"][n], uv_new[n], atol=1e-9), f"{n}: the location put in was not stable in the old program"
    rest = float(np.abs(obj.grid(fl) - np.array(gp["gitter_danach"])).max())
    assert rest < 1e-9, f"even with the location put in the surface deviates by {rest:.3g}"
    return (f"shared ends bit-identical; inner nodes in the old program by " + ", ".join(f"{n} {v:.2f}" for n, v in inner.items())
            + f" grid steps off (surface thereby {dg:.3f} at edge length 2); with location put in surface equal ({rest:.1e})")


def test_old_program_pendelt_at_inner_node(h=None):
    """The finding behind "deliberately different": in the old program the uv of an inner node of a free line
    that lies on a net line jumped to the other side of its location on every new computation (recorded over four
    computations). In the core the function is finished after one – applying it a second time changes nothing."""
    d, sz, obj, free = _both()
    fl = obj.surfaces[0]
    column = float(obj.geo.line(free["f3"]).on_surface[1][29][1])
    sequence = [x - column for x in d["pendeln_f3_29_spalte"]]
    assert all(abs(abs(x) - abs(sequence[0])) < 1e-9 for x in sequence) and sequence[0] * sequence[1] < 0, f"an oscillation was measured: {sequence}"
    e = model.result(fl, obj.geo)
    free_z = {int(q) for ln in obj.geo.on_surface(fl.id) if ln.id not in e.fixed_uv for q in ln.idx}
    geo2 = kf.shared_locations(obj.geo, fl.id, kf._fixed_locations(fl, obj.geo, e, free_z), e.fixed_uv)
    assert geo2 is obj.geo, "in the core a second application still changes something"
    return "old program, distance of the inner node from its column over four computations: " + ", ".join(f"{x:+.2f}" for x in sequence)


def test_session_equal_file(h=None):
    """The location of shared points is a pure function of the current geometry: what the session shows, the
    loaded file shows; and the same gestures afterwards lead to the same result in both."""
    _d, sz, obj, free = _both()

    def equal(a, b, where):
        for x, y in zip(a.geo.lines, b.geo.lines):
            assert (x.on_surface is None) == (y.on_surface is None) and (x.on_surface is None or np.array_equal(x.on_surface[1], y.on_surface[1])), f"{where}: uv of line {x.id}"
        assert np.array_equal(a.grid(a.surfaces[0]), b.grid(b.surfaces[0])), f"{where}: grid"

    new = _loaded(sz)
    o2 = new.objects[obj.id]
    equal(obj, o2, "geladen")
    f1, f2, f4 = free["f1"], free["f2"], free["f4"]
    steps = [
        ("drag shared end", lambda o: bw.points_dragged(o.geo, [(f1, 58)], push=[0.05, 0.2, -0.04])),
        ("drag shared inner point", lambda o: bw.points_dragged(o.geo, [(f4, 29)], push=[-0.03, 0.15, 0.05])),
        ("drag whole line", lambda o: bw.lines_dragged(o.geo, [f2], push=[0.0, 0.1, 0.0])),
        ("Alt: detach end", lambda o: bw.points_dragged(o.geo, [(f2, 0)], push=[0.1, 0.0, 0.1], separate=True)),
        ("reconnect", lambda o: connected(o.geo, row_from(o.geo, f1, 58), row_from(o.geo, f2, 0))),
    ]
    for name, tu in steps:
        sz.write(obj.id, geo=tu(obj))
        new.write(o2.id, geo=tu(o2))
        obj.geo.check(strict=True)
        equal(obj, o2, name)
        new = _loaded(sz)  # and from here on freshly loaded
        o2 = new.objects[obj.id]
        equal(obj, o2, name + ", loaded")
    assert np.array_equal(obj.geo.line(f1).on_surface[1][-1], obj.geo.line(f2).on_surface[1][0]), "after reconnecting: one location again"


def pipe():
    """A tube through three circles with longitudinal lines as a curve net, built once in the old program (like
    tests/test_tube.py) and converted; on a longitudinal line and a circle there is already one node each for
    attaching. -> (recorded state, scene, object); d["kreise"]: the three cross sections."""
    d = _old("schlauch")
    sz = file.open_scene(os.path.join(ASSETS, "kern_gemeinsam_schlauch.mule"))[0].core
    return d, sz, sz.objects[d["object"]]


def test_shared_points_on_the_hose(h=None):
    """The same on a loft with a curve net (tube): ends of free lines on a longitudinal line, on a
    cross section and on each other get a location – bit-identical with the old program; session equals file."""
    d, sz, obj = pipe()
    fl = obj.surfaces[0]
    assert fl.kind == lf.KIND and float(np.abs(obj.grid(fl) - np.array(d["gitter"])).max()) < 1e-9, "precondition: the same grid"
    sz, obj = _with_free_lines(d, "kern_gemeinsam_schlauch.mule")
    free = {n: ln["id"] for n, ln in d["lines"].items()}
    prior = {n: obj.geo.line(i).on_surface[1] for n, i in free.items()}
    _connect(d, sz, obj)
    uv_new = {n: obj.geo.line(i).on_surface[1] for n, i in free.items()}
    uv_old = {n: np.array(d["uv_nach_verbinden"][n]) for n in free}
    column = d["spalte_der_laengslinie"]
    assert abs(uv_new["g1"][0][1] - column) < 1e-12 and abs(prior["g1"][0][1] - column) > 0.3, "end on the longitudinal line: not its column"
    assert abs(uv_new["g2"][-1][0] - d["span"]) < 1e-12, "end on the cross section: not its row"
    assert np.array_equal(uv_new["g1"][-1], uv_new["g2"][0]), "shared end: two locations"
    ab = {n: float(np.abs(uv_new[n] - uv_old[n]).max()) for n in uv_new}
    assert max(ab.values()) < 1e-9, f"uv deviates from the old program: {ab}"
    dg = float(np.abs(obj.grid(obj.surfaces[0]) - np.array(d["gitter_nach_verbinden"])).max())
    assert dg < 1e-9, f"the tube deviates by {dg:.3g}"
    new = _loaded(sz).objects[obj.id]
    assert np.array_equal(new.grid(new.surfaces[0]), obj.grid(obj.surfaces[0])), "session and file differ"
    # and the same gesture afterwards in the session and in the loaded scene
    new_sz = _loaded(sz)
    new = new_sz.objects[obj.id]
    drag = lambda o: bw.points_dragged(o.geo, [(free["g1"], 29)], push=[0.0, 0.1, 0.2])
    sz.write(obj.id, geo=drag(obj))
    new_sz.write(new.id, geo=drag(new))
    assert np.array_equal(new.grid(new.surfaces[0]), obj.grid(obj.surfaces[0])), "after the drag: session and file differ"
    assert all(np.array_equal(new.geo.line(i).on_surface[1], obj.geo.line(i).on_surface[1]) for i in free.values())
    return f"uv equal to the old program ({max(ab.values()):.1e}), tube equal ({dg:.1e})"
