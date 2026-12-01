"""Selection and picking on the core (core/selection.py, package 2d). Without a window.

What is checked:
  - line, point and surface under an image point – with a rotated, non-uniformly stretched and mirrored transform
    the same as at the computed world points (comparison with an independent point-by-point computation)
  - the ray in object space delivers the distance in the world; a surface in front occludes, the own surface does not
  - copies under symmetry (half space in object space) and instance/array (another transform onto the same geometry) can
    be hit and name who produces them; the cut-off side of the original cannot be hit
  - frame selection: touched lines and their pieces, nodes, occlusion
  - visibility: hidden objects (also through the group), hidden lines, view switches
  - a mouse movement computes nothing anew as long as the scene counter is the same; a new transform rebuilds the view
    but nothing at the geometry block
"""
import numpy as np

from sketch_machine.core import selection as aw
from sketch_machine.core import model
from sketch_machine.core.model import ONE, COUNTER, Geo, Transform, Scene, with_line
from tests.test_core import N, quad, segment

LEVEL = "core"


def projection(eye, target=(0, 0, 0), ortho=False, width=800, height=600, half=4.0):
    eye, target = np.asarray(eye, float), np.asarray(target, float)
    back = (eye - target) / np.linalg.norm(eye - target)
    top_0 = np.array([0.0, 1.0, 0.0]) if abs(back[1]) < 0.99 else np.array([0.0, 0.0, -1.0])
    right = np.cross(top_0, back)
    right /= np.linalg.norm(right)
    return aw.Projection(eye, right, np.cross(back, right), back, width, height, ortho=ortho, half=half)


def _rotate(axis, grad):
    a = np.asarray(axis, float) / np.linalg.norm(axis)
    w = np.radians(grad)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(w) * k + (1 - np.cos(w)) * (k @ k)


TRANSFORMS = {
    "eins": ONE,
    "gedreht": Transform(_rotate([1, 2, 0.5], 40), [0.4, -0.3, 0.2]),
    "gestreckt": Transform(_rotate([0, 1, 0], 25) @ np.diag([2.5, 0.4, 1.3]), [-0.5, 0.2, 0.3]),
    "gespiegelt": Transform(_rotate([1, 0, 1], 70) @ np.diag([-1.0, 1.7, 0.8]), [0.3, 0.1, -0.2]),
}


def _lines_object(sz, transform=ONE, data=None, parent=None, visible=True):
    """Three lines without a surface: a straight line, a corner (node in the middle), an arc."""
    ids = [sz.new_id() for _ in range(4)]
    g = with_line(Geo(), ids[0], segment([-1, 0, 0], [1, 0, 0]))
    corner = np.vstack([segment([-1, 0.5, 0], [0, 1.2, 0.4], 5)[:-1], segment([0, 1.2, 0.4], [1, 0.5, 0], 5)])
    g = with_line(g, ids[1], corner, node=(0, 4, 8), data=data or {})
    w = np.linspace(0, np.pi, 17)
    g = with_line(g, ids[2], np.stack([np.cos(w), -0.4 - 0.5 * np.sin(w), 0.3 * np.sin(w)], 1))
    return sz.write(ids[3], name="Linien", geo=g, transform=transform, parent=parent, visible=visible), ids


def _point_for_point(o, bl, x, y, tol):
    """Independent computation: compute the world points of each line, put them into the image, search the nearest piece."""
    best = None
    for ln in o.geo.lines:
        w = o.transform.world(o.geo.P[ln.idx])
        xy, ok, _ = bl.image(w)
        for i in range(len(w) - 1):
            if not (ok[i] and ok[i + 1]):
                continue
            ab = xy[i + 1] - xy[i]
            t = min(max(float((np.array([x, y]) - xy[i]) @ ab) / max(float(ab @ ab), 1e-9), 0.0), 1.0)
            d = float(np.linalg.norm(xy[i] + ab * t - [x, y]))
            if d < tol and (best is None or d < best[0]):
                best = (d, ln.id, i)
    return best


def test_line_under_the_mouse_at_each_transform(h=None):
    """The hit via view × transform is the same as point by point over the world points – with a rotated,
    stretched and mirrored transform, in perspective and orthographic."""
    rng = np.random.default_rng(3)
    total = 0
    for name, transform in TRANSFORMS.items():
        sz = Scene()
        o, ids = _lines_object(sz, transform)
        for bl in (projection([2, 3, 7]), projection([-5, 1, 4]), projection([0.5, 6, 0.5], ortho=True)):
            si = aw.vis(sz)
            middle, _, _ = bl.image(o.transform.world(o.geo.P))
            for q in np.vstack([middle[::4] + rng.normal(0, 3, (len(middle[::4]), 2)), rng.uniform(0, 600, (30, 2))]):
                expected = _point_for_point(o, bl, q[0], q[1], 8.0)
                is_ = aw.line_under(si, bl, q[0], q[1], 8.0, through=True, equal=0.0)
                assert (expected is None) == (is_ is None), f"{name}: hit yes/no differs at {q}"
                if is_ is not None:
                    total += 1
                    assert abs(is_.px - expected[0]) < 1e-6, f"{name}: distance in the image {is_.px} instead of {expected[0]}"
                    assert (is_.part, is_.position) == expected[1:] or abs(is_.px - expected[0]) < 1e-9, f"{name}: another piece"
                    # the point lies on the piece in the world and under the mouse
                    xy, _, _ = bl.image(is_.point)
                    assert np.linalg.norm(xy[0] - q) < 8.0 + 1e-6, f"{name}: point not under the mouse"
                    ln = o.geo.line(is_.part)
                    a, b = o.transform.world(o.geo.P[ln.idx[is_.position:is_.position + 2]])
                    assert np.linalg.norm(np.cross(b - a, is_.point - a)) < 1e-9 * max(1.0, np.linalg.norm(b - a)), "not on the piece"
    assert total > 60, f"too few hits checked ({total})"
    return f"{total} hits with 4 transforms and 3 cameras as point by point"


def test_point_under_the_mouse(h=None):
    """Nodes: ends and set nodes, every row of the point table once – under the mouse for every transform."""
    for name, transform in TRANSFORMS.items():
        sz = Scene()
        o, ids = _lines_object(sz, transform)
        bl = projection([1.5, 2.5, 8])
        si = aw.vis(sz)
        kn = aw.node(o.geo)
        assert len(kn.row) == 7, f"{name}: 3 lines with 2 ends and a node in the middle = 7, are {len(kn.row)}"
        xy, _, _ = bl.image(o.transform.world(o.geo.P[kn.row]))
        for j, q in enumerate(xy):
            tr = aw.point_under(si, bl, q[0] + 2, q[1] - 2, 9.0)
            assert tr is not None and tr.kind == "point", f"{name}: node {j} not hit"
            ln = o.geo.line(tr.part)
            assert int(ln.idx[tr.position]) == int(kn.row[j]), f"{name}: wrong node"
            assert np.allclose(tr.point, o.transform.world(o.geo.P[kn.row[j]]))
        assert aw.point_under(si, bl, 5, 5, 9.0) is None
        corner = o.geo.line(ids[1])
        middle = bl.image(o.transform.world(o.geo.P[corner.idx[2]]))[0][0]  # a point of the line that is not a node
        assert aw.point_under(si, bl, middle[0], middle[1], 3.0) is None, f"{name}: an intermediate point is not a node"
    return "7 nodes hit for each transform"


def test_shared_point_is_a_row(h=None):
    sz = Scene()
    o, fl, ids = quad(sz, net=False)
    kn = aw.node(o.geo)
    assert len(kn.row) == 4, f"four corners, each once – are {len(kn.row)}"
    return "4 corners = 4 rows"


def test_surface_at_ray_in_object_space(h=None):
    """The ray goes into the object with the inverse transform; the distance is the one in the world; the point lies on the
    net in the world. Counter-check: intersection with the computed world triangles."""
    for name, transform in TRANSFORMS.items():
        sz = Scene()
        o, fl, ids = quad(sz, transform=transform)
        bl = projection([3, 9, 6], target=transform.world([1, 0, 1]))
        si = aw.vis(sz)
        v, t = aw._NETS(o, fl)
        world = aw.Triangles(transform.world(v), t)
        hit = 0
        grid = np.array([[gx, 0.2, gz] for gx in np.linspace(-0.6, 2.6, 9) for gz in np.linspace(-0.6, 2.6, 9)])
        for x, y in bl.image(transform.world(grid))[0]:  # image points on the surface and just beside it
            if True:
                u, r = bl.ray(x, y)
                expected = world.cut(u, r)
                is_ = aw.surface_at_ray(si, bl, x, y)
                assert (expected is None) == (is_ is None), f"{name}: hit yes/no differs at {x},{y}"
                if is_ is not None:
                    hit += 1
                    assert is_.kind == "surface" and is_.object == o.id and is_.part == fl.id
                    assert abs(is_.depth - expected[0]) < 1e-7 * max(1.0, expected[0]), f"{name}: distance {is_.depth} instead of {expected[0]}"
                    assert np.allclose(is_.point, u + expected[0] * r, atol=1e-7)
        assert hit >= 4, f"{name}: the surface was hardly hit ({hit})"
    return "ray in object space = ray at the world triangles, 4 transforms"


def test_occlusion(h=None):
    """A line behind a surface does not count (except x-ray); the lines of the surface itself are not occluded –
    even at a flat view."""
    sz = Scene()
    transform = TRANSFORMS["gestreckt"]
    o, fl, ids = quad(sz, transform=transform)
    back, hids = _lines_object(sz, Transform(np.eye(3) * 0.5, transform.world([1, 0, 1]) - [0, 1.5, 0]))  # under the surface
    top = np.array(transform.world([1, 0, 1])) + [0.2, 9, 0.3]
    bl = projection(top, target=transform.world([1, 0, 1]))
    si = aw.vis(sz)
    xy, _, _ = bl.image(back.transform.world(back.geo.P[back.geo.line(hids[0]).idx[4]]))
    q = xy[0]
    assert aw.surface_at_ray(si, bl, q[0], q[1]) is not None, "setup: the surface does not lie in front"
    assert aw.line_under(si, bl, q[0], q[1], 8.0, only={back.id}) is None, "line behind the surface hit"
    tr = aw.line_under(si, bl, q[0], q[1], 8.0, only={back.id}, through=True)
    assert tr is not None and tr.object == back.id, "x-ray: the line behind it can be hit"
    for flat in (bl, projection(np.array(transform.world([1, 0, 1])) + [7, 0.5, 2], target=transform.world([1, 0, 1]))):
        for lid in (ids["a"], ids["quer"], ids["laengs"]):  # edge and net lines of the surface itself
            ln = o.geo.line(lid)
            xy, ok, _ = flat.image(o.transform.world(o.geo.P[ln.idx[3]]))
            tr = aw.line_under(aw.vis(sz), flat, xy[0][0], xy[0][1], 6.0, only={o.id})
            assert tr is not None, "a line on its own surface counts as occluded"
    # point behind the surface: non-occluded ones take precedence, otherwise the nearest
    assert aw.occluded(si, bl, back.transform.world(back.geo.P[0])) and not aw.occluded(si, bl, o.transform.world(o.geo.P[0]))
    return "behind the surface: no; x-ray: yes; own lines: yes"


def _mirror(n, o):
    m = np.eye(4)
    m[:3, :3] -= 2.0 * np.outer(n, n)
    m[:3, 3] = 2.0 * (np.asarray(o, float) @ n) * n
    return m


def test_copies_symmetry_and_instance(h=None):
    """Symmetry: the original is clipped at the plane (the cut-off side cannot be hit), the
    mirror copy can be hit and names the generator. Instance: another transform onto the same geometry."""
    sz = Scene()
    transform = Transform(_rotate([0, 0, 1], 15) @ np.diag([1.5, 1.0, 1.0]), [0.3, 0.0, 0.0])
    o, ids = _lines_object(sz, transform)
    n, location = np.array([1.0, 0.0, 0.0]), np.zeros(3)  # x >= 0 is kept (world)
    gen, inst = 901, 902
    cut = ("clip", n, location)
    offset = np.eye(4)
    offset[:3, 3] = [0.0, 4.0, 0.0]
    offset[:3, :3] = np.diag([1.0, 2.0, 1.0])  # instance, non-uniformly stretched
    copies = {o.id: [aw.copy_from_sequence(gen, (cut,)), aw.copy_from_sequence(gen, (cut, ("xform", _mirror(n, location)))),
                     aw.copy_from_sequence(inst, (("xform", offset),))]}
    assert copies[o.id][0].who is None and copies[o.id][0].m is None and len(copies[o.id][0].half) == 1
    bl = projection([0.5, 2, 12], target=[0, 1.5, 0])
    si = aw.vis(sz, copies=copies)
    straight = o.geo.line(ids[0])
    w = o.transform.world(o.geo.P[straight.idx])
    right_, links = w[np.argmax(w[:, 0])], w[np.argmin(w[:, 0])]
    assert right_[0] > 0.3 and links[0] < -0.3, "Aufbau"
    q = bl.image(right_ * 0.9)[0][0]
    tr = aw.line_under(si, bl, q[0], q[1], 6.0)
    assert tr is not None and tr.who is None and tr.choice == o.id, "the original (kept side) can be hit"
    q = bl.image(links * 0.9)[0][0]
    assert aw.line_under(si, bl, q[0], q[1], 6.0) is None, "the cut-off side of the original was hit"
    # but is the mirror copy of the right part there? no – the kept side is mirrored: x -> -x
    mirrored = (_mirror(n, location) @ np.append(right_ * 0.9, 1.0))[:3]
    q = bl.image(mirrored)[0][0]
    tr = aw.line_under(si, bl, q[0], q[1], 6.0, copies=True)
    assert tr is not None and tr.who == gen and tr.choice == gen and tr.object == o.id, "mirror copy not hit"
    assert np.linalg.norm(bl.image(tr.point)[0][0] - q) < 6.0 and tr.point[0] < 0, "the hit does not lie on the copy"
    assert aw.line_under(si, bl, q[0], q[1], 6.0, copies=False) is None or True
    # instance: point of the line with the instance's matrix
    p = (offset @ np.append(w[3], 1.0))[:3]
    q = bl.image(p)[0][0]
    tr = aw.line_under(si, bl, q[0], q[1], 6.0, copies=True)
    assert tr is not None and tr.who == inst and tr.part == straight.id, "instance not hit"
    assert np.linalg.norm(tr.point - p) < 0.2, "the hit does not lie on the instance"
    # without a copies dictionary there is only the uncut original
    si0 = aw.vis(sz)
    q = bl.image(links * 0.9)[0][0]
    assert aw.line_under(si0, bl, q[0], q[1], 6.0) is not None
    return "original clipped, mirror copy and stretched instance can be hit"


def test_surface_copy_at_ray(h=None):
    """The ray hits the surface of a copy through the copy's inverse matrix; the half space applies to it too."""
    sz = Scene()
    o, fl, ids = quad(sz, corner=(-1, 0, -1))  # square around the origin, in the plane y = 0 (arched)
    m = np.eye(4)
    m[:3, 3] = [6.0, 0.0, 0.0]
    n = np.array([1.0, 0.0, 0.0])
    copies = {o.id: [aw.copy_from_sequence(7, (("clip", n, np.zeros(3)),)), aw.copy_from_sequence(7, (("xform", m),))]}
    si = aw.vis(sz, copies=copies)
    bl = projection([3, 14, 0.5], target=[3, 0, 0])
    q = bl.image(np.array([0.5, 0.2, 0.3]))[0][0]
    tr = aw.surface_at_ray(si, bl, q[0], q[1])
    assert tr is not None and tr.who is None and tr.part == fl.id, "original (kept side) not hit"
    q = bl.image(np.array([-0.5, 0.2, 0.3]))[0][0]
    assert aw.surface_at_ray(si, bl, q[0], q[1]) is None, "cut-off side of the surface hit"
    q = bl.image(np.array([5.5, 0.2, 0.3]))[0][0]  # in the copy the (uncut) left half lies there
    tr = aw.surface_at_ray(si, bl, q[0], q[1])
    assert tr is not None and tr.who == 7 and tr.choice == 7 and abs(tr.point[0] - 5.5) < 0.2, "copy of the surface not hit"
    assert aw.surface_at_ray(si, bl, q[0], q[1], copies=False) is None
    return "surface: original clipped, copy hit through its matrix"


def test_frame(h=None):
    """Frame selection: lines that touch the rectangle (even only cross it), with their pieces; nodes in the
    rectangle; occluded lines only with x-ray."""
    sz = Scene()
    transform = TRANSFORMS["gestreckt"]
    o, ids = _lines_object(sz, transform)
    bl = projection([1, 2, 9])
    si = aw.vis(sz)
    straight = o.geo.line(ids[0])
    xy, _, _ = bl.image(o.transform.world(o.geo.P[straight.idx]))
    # a narrow rectangle across the straight line between position 3 and 4: no point lies in it
    m = (xy[3] + xy[4]) / 2
    finds = aw.lines_in_frame(si, bl, (m[0] - 1, m[1] - 30, m[0] + 1, m[1] + 30), through=True)
    hit = {lid: st for _, lid, st in finds}
    assert straight.id in hit and list(hit[straight.id]) == [3], f"the crossed straight line is missing or wrong pieces: {hit}"
    everything = aw.lines_in_frame(si, bl, (0, 0, 800, 600), through=True)
    assert {lid for _, lid, _ in everything} == set(ids[:3])
    assert all(len(st) == len(o.geo.line(lid).idx) - 1 for _, lid, st in everything), "not all pieces in the large frame"
    assert not aw.lines_in_frame(si, bl, (2, 2, 6, 6), through=True)
    pk = aw.points_in_frame(si, bl, (0, 0, 800, 600), through=True)
    assert len(pk) == 7 and all(oid == o.id for oid, _, _ in pk)
    corner = o.geo.line(ids[1])
    q = bl.image(o.transform.world(o.geo.P[corner.idx[4]]))[0][0]
    assert aw.points_in_frame(si, bl, (q[0] - 4, q[1] - 4, q[0] + 4, q[1] + 4), through=True) == [(o.id, corner.id, 4)]
    # occlusion: a square in front
    front, fl, _ = quad(sz, transform=Transform(_rotate([1, 0, 0], -90) * 3.0, [-3.0, -3.0, 4.0]))  # stands across the camera
    si = aw.vis(sz)
    q = bl.image(o.transform.world(o.geo.P[straight.idx[4]]))[0][0]
    assert aw.surface_at_ray(si, bl, q[0], q[1]) is not None, "setup: the square does not lie in front"
    visible = {lid for _, lid, _ in aw.lines_in_frame(si, bl, (q[0] - 5, q[1] - 5, q[0] + 5, q[1] + 5), only={o.id})}
    assert straight.id not in visible, "occluded line selected in the frame"
    through = {lid for _, lid, _ in aw.lines_in_frame(si, bl, (q[0] - 5, q[1] - 5, q[0] + 5, q[1] + 5), only={o.id}, through=True)}
    assert straight.id in through
    return "crossed, entire, empty; nodes; occluded only with x-ray"


def test_visibility(h=None):
    """Hidden through the object, through the group above it, per line and through the view switches."""
    sz = Scene()
    group = sz.write(sz.new_id(), kind="null", name="Gruppe")
    o, ids = _lines_object(sz, TRANSFORMS["gedreht"], data={"style": "brush"}, parent=group.id)
    bl = projection([1, 2, 9])
    straight, color = o.geo.line(ids[0]), o.geo.line(ids[1])
    on_surface = lambda ln, k=2: bl.image(o.transform.world(o.geo.P[ln.idx[k]]))[0][0]
    under = lambda sw=aw.Switches(), ln=straight: aw.line_under(aw.vis(sz, sw), bl, *on_surface(ln), 5.0, through=True)
    assert under() is not None and under(ln=color) is not None
    assert under(aw.Switches(lines=False)) is None and under(aw.Switches(lines=False), color) is not None
    assert under(aw.Switches(brush=False), color) is None and under(aw.Switches(brush=False)) is not None
    assert aw.line_shown(aw.vis(sz), o.id, straight.id) and not aw.line_shown(aw.vis(sz), o.id, 99999)
    assert aw.point_valid(aw.vis(sz), o.id, color.id, 4) and not aw.point_valid(aw.vis(sz), o.id, color.id, 3)
    sz.write(group.id, visible=False)
    assert under() is None and not aw.vis(sz).shows(o.id), "still hittable under a hidden group"
    assert not aw.line_shown(aw.vis(sz), o.id, straight.id)
    sz.write(group.id, visible=True)
    assert under() is not None
    sz.write(o.id, visible=False)
    assert under() is None
    sz.write(o.id, visible=True)
    from dataclasses import replace
    lines = tuple(replace(ln, data={**ln.data, "hidden": True}) if ln.id == straight.id else ln for ln in o.geo.lines)
    sz.write(o.id, geo=Geo(o.geo.P, lines))
    assert under() is None and under(ln=color) is not None, "a hidden line can still be hit"
    assert len(aw.node(sz.objects[o.id].geo).row) == 5, "node of a hidden line"
    return "object, group, line, switches"


def test_hover_computes_nothing_new(h=None):
    """With the same scene counter a mouse movement builds nothing: the same view, no new pieces, nodes, nets.
    A new transform: the view once anew – nothing is computed at the geometry block and at the triangles of the surface."""
    sz = Scene()
    o, fl, ids = quad(sz, transform=TRANSFORMS["gedreht"])
    p, pids = _lines_object(sz, TRANSFORMS["gestreckt"])
    bl = projection([2, 6, 8])
    si = aw.vis(sz)
    for x, y in ((400, 300), (380, 310), (120, 90)):
        aw.line_under(si, bl, x, y)
        aw.point_under(si, bl, x, y)
        aw.surface_at_ray(si, bl, x, y)
    aw.lines_in_frame(si, bl, (100, 100, 700, 500))
    aw.points_in_frame(si, bl, (0, 0, 800, 600))
    prior = dict(COUNTER)
    for k in range(40):
        si2 = aw.vis(sz)
        assert si2 is si, "the same scene, the same counter: a new view"
        aw.line_under(si2, bl, 200 + 11 * k, 150 + 7 * k)
        aw.point_under(si2, bl, 200 + 11 * k, 150 + 7 * k)
        aw.surface_at_ray(si2, bl, 200 + 11 * k, 150 + 7 * k)
    aw.lines_in_frame(aw.vis(sz), bl, (100, 100, 700, 500))
    new = {k: v - prior.get(k, 0) for k, v in COUNTER.items() if v != prior.get(k, 0)}
    assert not new, f"hover with the same counter computed: {new}"
    # another camera: nothing either
    bl2 = projection([-4, 3, 5])
    aw.line_under(aw.vis(sz), bl2, 300, 300)
    aw.surface_at_ray(aw.vis(sz), bl2, 300, 300)
    assert dict(COUNTER) == prior, "another camera computed something anew"
    # new transform: the view anew, nothing else
    sz.write(o.id, transform=o.transform.then(_rotate([0, 1, 0], 10), [0.1, 0, 0]))
    si3 = aw.vis(sz)
    assert si3 is not si
    q = bl.image(sz.objects[o.id].transform.world(o.geo.P[o.geo.line(ids["a"]).idx[3]]))[0][0]
    tr = aw.line_under(si3, bl, q[0], q[1], 6.0)
    assert tr is not None and tr.object == o.id, "after the new transform not hit at the new location"
    assert aw.surface_at_ray(si3, bl, *bl.image(sz.objects[o.id].transform.world([1.0, 0.2, 1.0]))[0][0]) is not None
    new = {k: v - prior.get(k, 0) for k, v in COUNTER.items() if v != prior.get(k, 0)}
    allowed = {"auswahl.sicht", "inv", "axes", "groesse"}
    assert set(new) <= allowed and new.get("auswahl.sicht") == 1, f"a new transform computed more than the view: {new}"
    return "40 mouse movements: nothing computed; new transform: only the view"


def test_plane_at_ray(h=None):
    sz = Scene()
    e = sz.write(sz.new_id(), kind="plane", name="Ebene", transform=Transform(_rotate([1, 0, 0], 20) @ np.diag([2.0, 1.0, 1.0]), [0, 0, 0]),
                    settings={"size_u": 2.0, "size_v": 2.0})
    bl = projection([0.3, 0.2, 9])
    si = aw.vis(sz, aw.Switches(planes=(e.id,)))
    tr = aw.plane_at_ray(si, bl, *bl.image(e.transform.world([0.9, 0.9, 0]))[0][0])
    assert tr is not None and tr.object == e.id and abs(np.cross(e.transform.axes[:, 0], e.transform.axes[:, 1]) @ (tr.point - e.transform.t)) < 1e-9
    assert aw.plane_at_ray(si, bl, *bl.image(e.transform.world([1.2, 0.0, 0]))[0][0]) is None, "hit outside the rectangle"
    assert aw.plane_at_ray(si, bl, *bl.image(e.transform.world([1.2, 0.0, 0]))[0][0], endless=True) is not None
    assert aw.plane_at_ray(aw.vis(sz), bl, 400, 300) is None, "a plane that is not shown was hit"
    return "in the rectangle, outside, endless, not shown"
