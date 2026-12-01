"""Test scenes watering_can, teacup and horse_head: can clean mesh models be built from them?

Each scene is built with today's tools on the core (lofts from cross-section lines, side lines, fill surfaces; every
part its own line object), saved under tests/scenes/ (to look at in the app) and checked: every surface has a valid
net and longitudinal lines, saving/loading loses nothing. (Joints between the parts – their rings sharing points with
the body – no longer exist: there are no connections between objects, decision 11.11., object islands.)

Built scenes end up in tests/_out; the fixed scenes in tests/scenes (basis of the pixel comparison) are rewritten by the
test only with SKETCH_UPDATE_SCENES=1 (afterwards: tests/run.py render --update-baseline).
"""
import os
from dataclasses import replace

import numpy as np

from sketch_machine.core import file, surfaces, read
from sketch_machine.core import loft_surface as lf
from tests import core_build as ka
from tests.harness import H, OUT, SCENES


# --- building blocks ---
def ring(center, normal, rx, ry=None, n=33, side=(1.0, 0.0, 0.0)):
    """Closed ellipse around center perpendicular to normal; rx along side (projected onto the plane)."""
    c, nrm = np.asarray(center, float), np.asarray(normal, float)
    nrm = nrm / np.linalg.norm(nrm)
    u = np.asarray(side, float) - nrm * (np.asarray(side, float) @ nrm)
    if np.linalg.norm(u) < 1e-6:
        u = np.cross(nrm, [0.0, 0.0, 1.0])
    u /= np.linalg.norm(u)
    v = np.cross(nrm, u)
    t = np.linspace(0, 2 * np.pi, n)
    return c + np.outer(np.cos(t), u) * rx + np.outer(np.sin(t), v) * (rx if ry is None else ry)


def smooth_path(points, n=40, rounds=4):
    """Smooth path through support points (Chaikin), resampled evenly."""
    p = np.asarray(points, float)
    for _ in range(rounds):
        q = np.empty((2 * len(p) - 2, 3))
        q[0::2] = 0.75 * p[:-1] + 0.25 * p[1:]
        q[1::2] = 0.25 * p[:-1] + 0.75 * p[1:]
        p = np.vstack([points[0], q, points[-1]])
    arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
    t = np.linspace(0, arc[-1], n)
    return np.stack([np.interp(t, arc, p[:, i]) for i in range(3)], axis=1)


class Builder:
    """Builds the parts of a scene on the core: every part its own line object (named like the part)."""

    def __init__(self, h):
        self.h, self.parts = h, {}

    def loft(self, name, sections, rails=True, view=(0.3, 0.4, 1.0)):
        """Loft through the cross sections (core/loft_surface.py, longitudinal lines towards the view direction; rails=False:
        none) -> (surface id, [Ref] of the cross sections)."""
        h = self.h
        oid = ka.object(h, name=name)
        lids = [ka.line(h, oid, np.asarray(sec, float)) for sec in sections]
        core = h.sc.core
        o = core.objects[oid]
        geo, fl, text = surfaces.loft(o.geo, core.new_id(), name, [[i] for i in lids], core.new_id,
                                      projection=np.asarray(view, float), lengthwise=None if rails else ())
        assert fl is not None, f"{name}: {text}"
        core.write(oid, geo=geo, surfaces=o.surfaces + (fl,))
        ka.done(h)
        lines = [ka.Ref(h, oid, i) for i in lids]
        self.parts[name] = (fl.id, lines)
        return fl.id, lines

    def along(self, name, path, radii, count=7, side=(0.0, 0.0, 1.0)):
        """Loft from rings perpendicular to a path (spout, handle, ear); radii: (rx, ry) per ring or a number."""
        idx = np.linspace(0, len(path) - 1, count).round().astype(int)
        secs = []
        for j, i in enumerate(idx):
            tangent = path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]
            r = radii[j]
            rx, ry = (r, r) if np.isscalar(r) else r
            secs.append(ring(path[i], tangent, rx, ry, n=25, side=side))
        return self.loft(name, secs)

    def fill(self, curve):
        """Fill surface over a closed line (Ref) in its object."""
        fid = ka.fill_surface(self.h, curve.oid, [curve.id])
        ka.done(self.h)
        return fid


def build_watering_can(h):
    b = Builder(h)
    y_up = (0, 1.0, 0)
    body = [(0.0, 1.0), (0.12, 1.06), (0.9, 1.12), (1.55, 1.0), (1.8, 0.72)]
    _, lines = b.loft("Body", [ring((0, y, 0), y_up, r, r * 0.8) for y, r in body])
    b.fill(lines[0])  # bottom
    b.loft("Neck", [lines[-1].points, ring((0, 1.95, 0), y_up, 0.6, 0.5), ring((0, 2.02, 0), y_up, 0.64, 0.54)], rails=False)
    spout = smooth_path([[0.8, 0.45, 0], [1.6, 1.0, 0], [2.3, 1.75, 0], [2.6, 2.1, 0]])
    b.along("Spout", spout, [0.24, 0.2, 0.16, 0.13, 0.11, 0.09, 0.08])
    tip, d = spout[-1], spout[-1] - spout[-3]
    b.loft("Rose", [ring(tip, d, 0.08), ring(tip + d * 0.6, d, 0.2), ring(tip + d * 0.9, d, 0.24)])
    handle = smooth_path([[-0.85, 1.55, 0], [-1.5, 1.6, 0], [-1.65, 1.05, 0], [-1.45, 0.45, 0], [-1.0, 0.35, 0]])
    b.along("Handle", handle, [(0.09, 0.07)] * 7)
    return b, "Body", ["Spout", "Handle"]


def build_teacup(h):
    b = Builder(h)
    y_up = (0, 1.0, 0)
    cup = [(0.0, 0.45), (0.05, 0.5), (0.4, 0.62), (0.8, 0.75), (0.9, 0.78)]
    _, lines = b.loft("Cup", [ring((0, y, 0), y_up, r) for y, r in cup])
    b.fill(lines[0])
    b.loft("Saucer", [ring((0, -0.06, 0), y_up, 0.5), ring((0, -0.03, 0), y_up, 1.0), ring((0, 0.06, 0), y_up, 1.25)])
    handle = smooth_path([[0.68, 0.75, 0], [0.98, 0.8, 0], [1.1, 0.55, 0], [0.95, 0.3, 0], [0.56, 0.2, 0]])
    b.along("Handle", handle, [(0.07, 0.05)] * 7)
    return b, "Cup", ["Handle"]


def build_horse_head(h):
    b = Builder(h)
    axis = smooth_path([[0, 0, -0.7], [0, 0.9, -0.45], [0, 1.6, 0.0], [0, 1.5, 0.6], [0, 1.1, 1.2], [0, 0.8, 1.65]], n=60)
    sizes = [(0.5, 0.7), (0.42, 0.62), (0.4, 0.56), (0.37, 0.5), (0.3, 0.4), (0.27, 0.33), (0.25, 0.28)]
    idx = np.linspace(0, len(axis) - 1, len(sizes)).round().astype(int)
    secs = []
    for (rx, ry), i in zip(sizes, idx):
        tangent = axis[min(i + 1, len(axis) - 1)] - axis[max(i - 1, 0)]
        secs.append(ring(axis[i], tangent, rx, ry, side=(1.0, 0, 0)))
    _, lines = b.loft("Head", secs)
    b.fill(lines[-1])  # muzzle
    for sx, name in ((1, "Right ear"), (-1, "Left ear")):
        ear = smooth_path([[0.2 * sx, 1.75, -0.05], [0.26 * sx, 2.05, -0.02], [0.3 * sx, 2.3, -0.08]], n=20)
        b.along(name, ear, [(0.11, 0.07), (0.1, 0.06), (0.07, 0.04), (0.02, 0.012)], count=4, side=(0, 0, 1.0))
    return b, "Head", ["Right ear", "Left ear"]


BUILDERS = {"watering_can": build_watering_can, "teacup": build_teacup, "horse_head": build_horse_head}


def _materials(h):
    """Every surface a different material (display), so that the images show them all."""
    from sketch_machine import theme
    keys = [k for k, _ in theme.MATERIALS]
    core, k = h.sc.core, 0
    for o in read.line_objects(core):
        new = []
        for fl in o.surfaces:
            # fixed offset: the images stay the same
            new.append(replace(fl, settings=dict(fl.settings, material=keys[k % len(keys)], seed=17.0 * (k + 1))))
            k += 1
        core.write(o.id, surfaces=tuple(new))
    ka.done(h)


def _all(core):
    """[(object, surface)] of all surfaces."""
    return [(o, fl) for o in read.line_objects(core) for fl in o.surfaces]


def _make(h: H, key):
    h.new_scene()
    b, body, parts = BUILDERS[key](h)
    _materials(h)
    verts = np.vstack([np.asarray(read.net_world(o, fl)[0]) for o, fl in _all(h.sc.core)])
    h.frame(verts, back=[0.75, 0.35, 0.9], margin=1.25)
    return b, body, parts


def _check_build(h: H, key):
    b, body, parts = _make(h, key)
    core = h.sc.core
    for o, fl in _all(core):
        net = read.net_world(o, fl)
        assert net is not None and len(net[0]) and np.isfinite(np.asarray(net[0])).all(), f"{fl.name}: no valid net"
    lofts = [fl for o, fl in _all(core) if fl.kind == lf.KIND and fl.data["rails"]]
    assert lofts and all(len(fl.data["rails"]) >= 2 for fl in lofts), "longitudinal lines missing"
    # rewrite the fixed test scenes (tests/scenes, basis of the pixel comparison) only on request – otherwise the
    # pixel comparison would depend on which code the previous run built them with
    target = SCENES if os.environ.get("SKETCH_UPDATE_SCENES") else OUT
    os.makedirs(target, exist_ok=True)
    path = os.path.join(target, f"{key}.mule")
    file.save(h.sc, path, extra={"views": h.w.views.state()})
    new = file.open_scene(path)[0].core
    number = lambda k: (len(_all(k)), sum(len(o.geo.lines) for o in read.line_objects(k)))
    assert number(new) == number(core), "saving/loading loses nothing"
    h.save_image(f"szene_{key}.png")
    n_loft = sum(fl.kind == lf.KIND for _o, fl in _all(core))
    n_lines, n_surf = number(core)[1], number(core)[0]
    return f"{n_lines} lines, {n_loft} lofts, {n_surf - n_loft} fill surfaces"


def test_watering_can_build(h: H):
    return _check_build(h, "watering_can")


def test_teacup_build(h: H):
    return _check_build(h, "teacup")


def test_horse_head_build(h: H):
    return _check_build(h, "horse_head")
