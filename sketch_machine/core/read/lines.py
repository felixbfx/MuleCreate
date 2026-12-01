"""Lines and paint strokes: world points and widths, style, hardness, point attributes, local points.
(Part of core/read: the read functions on the core for readers outside the display.)"""
import numpy as np

from ... import components
from .. import curve_surface as kf
from .. import model
from . import lookup
from . import planes


def is_paint(part):
    """A paint stroke of the paint layer (otherwise a line of the geometry)."""
    return isinstance(part, model.Stroke)


def parts(o):
    """The lines and paint strokes of a line object in the order in which brief and export number them:
    all lines of the geometry, then the paint strokes that have a shape (at least two points; a paint stroke on
    a surface without a shape has none). Derived, hangs on geometry, surfaces and paint layer."""
    def compute():
        paint = [s for s in o.paint if (p := local(o, s)) is not None and len(p) >= 2]
        return tuple(o.geo.lines) + tuple(paint)
    return model.derived(o, "parts", (o.geo, o.surfaces, o.paint), compute)


def find_part(core, tid):
    """(line object, line or paint stroke with shape) for the identifier tid - or None."""
    for o in core.objects.values():
        if o.kind == "lines":
            t = next((t for t in parts(o) if t.id == tid), None)
            if t is not None:
                return o, t
    return None


def points(o, part):
    """World points of a line or paint stroke of object o (None: paint stroke without shape). Derived: once per
    geometry and transform; a paint stroke from its points relative to the object (local - the same ones the display
    draws; on a surface they hang on its computation result) and the transform."""
    if not is_paint(part):
        world = o.world()
        return model.derived(part, "welt", (world,), lambda: world[part.idx])
    lp = local(o, part)
    return model.derived(part, "welt", (lp, o.transform), lambda: None if lp is None else o.transform.world(lp))


def widths(o, part):
    """Stroke widths in the world: width x size of the transform (cube root of |det a|, Felix 28.11.: size sits on the transform)."""
    g = o.transform.size
    return part.width if g == 1.0 else part.width * g


def style(part):
    return part.data.get("style", "brush" if is_paint(part) else "pencil")


def color(part):
    f = part.data.get("color")
    return tuple(f) if f is not None else None


def part_hidden(part):
    return bool(part.data.get("hidden"))


def plane(part):
    """What the line or paint stroke lies on: surface (bound), otherwise what it merely lies on (drawing plane, mesh
    or surface: model.lies) - or None."""
    return part.on_surface[0] if part.on_surface is not None else model.lies(part.data)


def image(part):
    """Frame in the timing (flipbook) of a paint stroke, otherwise None."""
    return part.data.get("frame") if is_paint(part) else None


def order(part):
    """Paint order of a paint stroke (higher lies on top)."""
    return int(part.data.get("seq", 0))


def corners(part):
    """Inner nodes of a line (positions); a paint stroke has none."""
    if is_paint(part):
        return ()
    n = len(part.idx)
    return tuple(k for k in part.node if 0 < k < n - 1)


def node_rows(part):
    """{node position: row of the point table} - two lines that name the same row are connected."""
    return {} if is_paint(part) else {k: int(part.idx[k]) for k in part.node}


def hardness_along(o, ln):
    """Hardness per point of the line (N,): at each node the kink of the lines that cross or continue it there
    (it itself does not count), in between by arc length (components.crease_along) - measured in the world."""
    def compute():
        return kf.views_with(o.geo, o.world())
    ans, refs = model.derived(o, "ansichten_welt", (o.geo, o.transform), compute)
    return components.crease_along(ans[ln.id], refs)


def attribute(o, ln):
    """Rotation (quaternion w, x, y, z) and size per point of the line from the point attributes at its nodes
    -> (q (N, 4), s (N,)) or None if no node of the line carries one."""
    A = o.geo.A
    if A is None:
        return None
    n = len(ln.idx)
    here = [(k, A[int(ln.idx[k])]) for k in ln.node if 0 <= k < n and tuple(A[int(ln.idx[k])]) != model.NEUTRAL]
    if not here:
        return None
    q, s = np.tile([1.0, 0, 0, 0], (n, 1)), np.ones(n)
    for k, a in here:
        q[k], s[k] = a[:4], a[4]
    return q, s


# What display, drawing and snapping read per line or paint stroke (vp/...): points relative to the object as the same
# field as long as nothing about them has changed; an imagined drawing plane that is not in the scene.
def local(o, part):
    """Points of a line or paint stroke RELATIVE TO THE OBJECT - the same field as long as they are the same (that is
    how the display recognises what it uploads anew): a line keeps its field even on a new block if its
    rows have the same places there (a write that offsets other lines of the object; undo). A paint stroke on
    a surface follows its computation result. None: a paint stroke whose surface has no shape."""
    d = part.__dict__
    if not is_paint(part):
        P = o.geo.P
        hit = d.get("_lokal")
        if hit is not None and hit[0] is P:
            return hit[1]
        new = P[part.idx]
        if hit is not None and hit[1].shape == new.shape and np.array_equal(hit[1], new):
            new = hit[1]
        else:
            new.setflags(write=False)
        d["_lokal"] = (P, new)
        return new
    if part.on_surface is None:
        return part.points
    fl = o.surface(part.on_surface[0])
    if fl is None:
        return None
    try:
        e = model.result(fl, o.geo)
        source = e if e is not None else o.geo
        hit = d.get("_abg", {}).get("lokal")
        if hit is not None and hit[0][0] is source:
            return hit[1]
        # all paint strokes on the surface that lack their place in this computation result, in ONE evaluation
        on_surface = [s for s in o.paint if s.on_surface is not None and s.on_surface[0] == fl.id]
        if not any(s is part for s in on_surface):
            on_surface.append(part)
        values = model.derived_per(on_surface, "lokal", (source,), lambda missing: model.locations_on(fl, o.geo, missing))
        return next(w for s, w in zip(on_surface, values) if s is part)
    except Exception:  # noqa: BLE001 - like has_shape: not computable means not shown
        return None


def virtual_plane(middle, u, v, size=10.0, name=""):
    """A drawing plane that is NOT in the scene (the view plane of a free stroke, the plane of a
    recognised shape on a mesh): through middle, spanned by u and v (orthogonal, length 1) - to be read like
    any other (Plane), without identifier."""
    u, v = np.asarray(u, float), np.asarray(v, float)
    return planes.Plane(model.Object(None, kind="plane", name=name,
                               transform=model.Transform(np.column_stack([u, v, np.cross(u, v)]), np.asarray(middle, float)),
                               settings=model.readonly_dict({"size_u": float(size), "size_v": float(size)})))


def line_objects(core):
    """The line objects of the scene in the order of the core."""
    return [o for o in core.objects.values() if o.kind == "lines"]
