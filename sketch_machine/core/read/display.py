"""What the draw lists read per line object (vp/display_lists.py): border lines, outlines, hidden ids.
(Part of core/read: the read functions on the core for readers outside the display.)"""
import numpy as np

from .. import fill_surface as ff
from .. import curve_surface as kf
from .. import loft_surface as lf
from .. import model
from . import hierarchy


# What the draw lists per line object read from the core (vp/display_lists.py). Everything derived on the parts of the
# object: the same parts -> the same answer, without anyone declaring anything invalid.
def matrix34(transform):
    """3x4 local -> world (float32) for the transform table of the display - derived, the same field per transform."""
    return model.derived(transform, "m34", (transform,), lambda: np.ascontiguousarray(np.hstack([transform.a, transform.t[:, None]]), "f4"))


def border_lines(fl, which=None):
    """Line ids of the border entries (all or those with these numbers; a chain: its pieces) - without numbers: the
    lines that describe the surface (border, outline, cross sections, side lines; not what merely lies on it)."""
    border = fl.border if which is None else [fl.border[i] for i in which if i is not None and 0 <= i < len(fl.border)]
    return [i for e in border for i in kf.members(e)]


def associated(o):
    """{line or paint stroke id: [surface ids]} - which surfaces of the object a line belongs to (besides the one it
    lies on): it lies on it, is its outline (fill surface), cross section or side line (loft), border line
    (curve surface). On these surfaces the line stays visible, behind others it does not."""
    def compute():
        out = {}
        for fl in o.surfaces:
            d = fl.data
            ids = [ln.id for ln in o.geo.on_surface(fl.id)] + [s.id for s in o.paint if s.on_surface is not None and s.on_surface[0] == fl.id]
            if fl.kind == ff.KIND:
                ids += border_lines(fl, [i for i, _flipped in d["members"]])
            elif fl.kind == lf.KIND:
                ids += border_lines(fl, [ri for ri, _col in d["rails"]]) + border_lines(fl, d["sources"])
            else:
                ids += border_lines(fl)
            for i in ids:
                at = out.setdefault(i, [])
                if fl.id not in at:
                    at.append(fl.id)
        return out
    return model.derived(o, "zugehoerig", (o.geo.lines, o.surfaces, o.paint), compute)


def outlines(fl, geo):
    """Line ids that bound the surface on the outside: curve surface - its border lines; fill surface - its outline; loft -
    first and last cross section (ring: none), with open cross sections also the two side lines. Middle
    cross sections and longitudinal lines lie inside."""
    d = fl.data
    if fl.kind == kf.KIND:
        return border_lines(fl)
    if fl.kind == ff.KIND:
        return border_lines(fl, [i for i, _flipped in d["members"]])
    if bool(d["wrap"]) and len(d["sources"]) >= 3:
        return []
    q = list(d["sources"])
    out = border_lines(fl, q[:1] + q[-1:] if len(q) > 1 else q)
    if not bool(d["closed"]):
        shape = model.grid(fl, geo)
        m = np.shape(shape)[1] if shape is not None else 0
        out += border_lines(fl, [ri for ri, col in d["rails"] if int(col) in (0, m - 1)])
    return out


def hidden_ids(core):
    """Identifiers of everything that is not shown: objects (hidden themselves or via a group above) and
    surfaces (hidden themselves or with their object)."""
    out = set()
    for o in core.objects.values():
        gone = hierarchy.is_hidden(core, o)
        if gone:
            out.add(o.id)
        if o.kind == "lines" and o.surfaces:
            out.update(fl.id for fl in o.surfaces if gone or fl.settings.get("hidden"))
    return frozenset(out)
