"""Surfaces: shape, grid, net (relative to the object and in the world), outlines, resolution.
(Part of core/read: the read functions on the core for readers outside the display.)"""
import numpy as np

from ... import fill, loft
from ...i18n import tr
from .. import fill_surface as ff
from .. import curve_surface as kf
from .. import loft_surface as lf
from .. import model
from . import hierarchy
from . import lines


# Surface kind of the core -> kind as brief and export name it (as in the old program: "patch" is called
# "curve_surface")
KIND_NAME = {kf.KIND: "patch", lf.KIND: "loft", ff.KIND: "fill"}


# The fixed build quality (Felix 29.11.): Sketch Brief and export ALWAYS read the net of a surface with this factor
# on its own resolution, sampled by curvature - not with the quality slider of the display. A build job must
# yield the same, regardless of how the display is currently set. (net / net_world without argument: this quality.)
BUILD_QUALITY, BUILD_FINE = 1.0, True


def has_shape(o, fl):
    """Can the surface be shown (does it have a shape)? One whose shape cannot be computed does not appear in display,
    brief and export."""
    try:
        return model.grid(fl, o.geo) is not None
    except Exception:  # noqa: BLE001 - as in the display: not computable means not shown
        return False


def without_shape(core):
    """Texts for the shown surfaces that cannot be shown (no shape, or their computation fails) - for the
    message after opening. Hidden ones are not asked (its shape is only computed by whoever shows it)."""
    out = []
    for o in core.objects.values():
        if o.kind != "lines" or not o.surfaces or hierarchy.is_hidden(core, o):
            continue
        for fl in o.surfaces:
            if fl.settings.get("hidden"):
                continue
            try:
                shape = model.result(fl, o.geo)
                shape = shape.shape if shape is not None else fl.data.get("shape")
            except Exception as exc:  # noqa: BLE001
                out.append(f"{fl.name} ({o.name}): {type(exc).__name__}: {exc}")
                continue
            if shape is None:
                out.append(f"{fl.name} ({o.name}): keine Form")
    return out


def grid_surface(fl):
    """Curve surface or loft: the shape is a grid (otherwise fill surface: a net)."""
    return fl.kind in (kf.KIND, lf.KIND)


def ring(fl, shape):
    """A ring-shaped loft (the last row is the first - as in the core: from three cross sections)."""
    d = fl.data
    return fl.kind == lf.KIND and bool(d["wrap"]) and len(d["sources"]) >= 3 and len(shape) - 1 >= 3


def to(fl):
    """The cross sections of a loft are closed (the columns run all the way round)."""
    return fl.kind == lf.KIND and bool(fl.data["closed"])


def rows(fl, shape):
    """Number of grid rows without the repeated first one of a ring."""
    return len(shape) - 1 if fl.kind == lf.KIND and bool(fl.data["wrap"]) and len(fl.data["sources"]) >= 3 else len(shape)


def hard_rows(fl, geo):
    """Rows and columns of the grid at which a curve surface kinks (hard net lines) -> (rows, columns);
    when sampling they are treated separately so that the kink stays. From the computation result."""
    e = model.result(fl, geo) if fl.kind == kf.KIND else None
    if e is None:
        return (), ()
    rows, cols, hard_u, hard_v, _fis = e.hardness
    return ([r for r, h in zip(rows, hard_u) if np.asarray(h).max() > 1e-3],
            [c for c, h in zip(cols, hard_v) if np.asarray(h).max() > 1e-3])


def resolution(fl):
    """Own resolution of the surface (slider in the outliner, 0.25 ... 4) - only the shown net, the shape stays."""
    return float(fl.settings.get("resolution", 1.0))


def _holder(fl, geo):
    """-> (what the derived data of a surface hangs on, its shape): its computation result (model.result - ONE per
    surface and block). A surface that a write does not touch (model.change / touched) keeps the same computation result on the new
    block - thus the same net, the same fields; by this (is the same object) the
    display recognises that nothing is to be rebuilt and nothing uploaded. Undo resets the block, on which the results
    from before are still present. If none can be computed: the record itself (its last shape is in it)."""
    e = model.result(fl, geo)
    if e is not None:
        return e, e.shape
    return fl, fl.data.get("shape")


def net(fl, geo, quality=1.0, fine=True):
    """The triangle net of the surface relative to the object, as the display draws it -> (points, triangles, uv) or
    None. quality: factor on the own resolution (quality of the display); fine: sampled by curvature
    (loft.adaptive_grid) - a fill surface that is flat has only its border triangulated. Derived, hangs on the
    computation result of the surface (_holder): the same result -> the same fields, also on a new block."""
    tr, shape = _holder(fl, geo)
    if shape is None:
        return None
    res = resolution(fl) * float(quality)
    hit = tr.__dict__.get("_netze")
    if hit is None or hit[0] is not shape or len(hit[1]) > 4:  # (few fine details side by side: display, brief, export)
        hit = tr.__dict__["_netze"] = (shape, {})
    key = (res, bool(fine))
    if key not in hit[1]:
        model.COUNTER["net"] += 1
        if not grid_surface(fl):
            flat = fill.flat_fill(shape) if fine else None
            out = shape if flat is None else flat
        elif rows(fl, shape) < 2:
            out = None
        else:
            g = np.asarray(shape, float)
            round = ring(fl, shape)
            if not round and rows(fl, shape) < len(shape):
                g = g[:-1]  # (ring of two cross sections: shown without the repeated first row)
            if fine or res != 1.0:
                br, bc = hard_rows(fl, geo)
                g = (loft.adaptive_grid if fine else loft.resample_grid)(g, res, to(fl), br, bc, ring=round)
            out = loft.build(None, to(fl), g=g)
        hit[1][key] = out
    return hit[1][key]


def fill_outline(fl, geo, shape):
    """The pieces of the outline of a fill surface: from the current lines - if it is interrupted or the surface
    frozen, the border of the net."""
    pieces = ff.outline(fl, geo) if not model.frozen(fl) else None
    if pieces is None:
        border = fill.boundary_loop(np.asarray(shape[1]))
        pieces = [np.asarray(shape[0])[np.append(border, border[:1])]] if border is not None else []
    return [np.asarray(p, float) for p in pieces]


def outline(fl, geo):
    """Outline lines of the surface relative to the object (shown when it is selected or being drawn on):
    fill surface - its outline from the current lines as one closed run; curve surface and loft - the border of the
    grid. Derived, hangs on the computation result (without one the outline of a fill surface follows the lines: on the block)."""
    tr, shape = _holder(fl, geo)
    if shape is None:
        return []
    source = shape if tr is not fl else geo
    hit = tr.__dict__.get("_umriss")
    if hit is not None and hit[0] is source:
        return hit[1]
    if not grid_surface(fl):
        pts = []
        for p in fill_outline(fl, geo, shape):
            pts.extend(p if not pts else p[1:])  # (shared corner not twice)
        loop = np.asarray(pts, float)
        out = [np.vstack([loop, loop[:1]])] if len(loop) > 1 else []
    elif rows(fl, shape) < 2:
        out = []
    else:
        g = np.asarray(shape, float)
        if not ring(fl, shape) and rows(fl, shape) < len(shape):
            g = g[:-1]
        out = [np.vstack([g[0], g[0][:1]]), np.vstack([g[-1], g[-1][:1]])] if to(fl) else [g[0], g[-1], g[:, 0], g[:, -1]]
    tr.__dict__["_umriss"] = (source, out)
    return out


_WORLD_NETS = {}  # id(points of a net relative to its object) -> (those points, transform, the net in the world)


def net_world(o, fl, quality=1.0, fine=True):
    """The net of the surface in the world (points, triangles, uv) or None - derived, once per transform: the same
    net and the same transform give the same arrays, also for the next version of the object (a stroke painted
    into it changes neither - what is derived from the world net, like the search tree of its normals, stays)."""
    local = net(fl, o.geo, quality, fine)
    if local is None:
        return None

    def compute():
        hit = _WORLD_NETS.get(id(local[0]))
        if hit is not None and hit[0] is local[0] and hit[1] is o.transform:
            return hit[2]
        out = (o.transform.world(local[0]), *local[1:])
        if len(_WORLD_NETS) >= 256:
            for k in list(_WORLD_NETS)[:128]:
                del _WORLD_NETS[k]
        _WORLD_NETS[id(local[0])] = (local[0], o.transform, out)
        return out
    return model.derived(o, ("netz_welt", fl.id), (local, o.transform), compute)


def grid_world(o, fl):
    """The grid of a curve surface or loft in the world (R, M, 3) - None for fill surfaces and without shape."""
    if not grid_surface(fl):
        return None
    shape = model.grid(fl, o.geo)
    if shape is None:
        return None
    return model.derived(o, ("gitter_welt", fl.id), (shape, o.transform),
                             lambda: o.transform.world(np.asarray(shape, float).reshape(-1, 3)).reshape(np.shape(shape)))
