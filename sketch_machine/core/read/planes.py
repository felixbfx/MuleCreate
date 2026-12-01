"""Drawing planes and flipbook planes with their drawings and images.
(Part of core/read: the read functions on the core for readers outside the display.)"""
import numpy as np

from .. import model
from . import lines
from . import lookup


class Plane:
    """A drawing plane as drawing, selection and display read it - derived from the transform and the
    settings of the object of kind "plane" (drawing_plane): columns of the transform = direction u, direction v, normal;
    place = centre; its measures in the world are the own ones (size_u, size_v) times the length of the column. It is shown
    as a rectangle: v orthogonal to u. Read only - whoever moves a plane writes the transform of its object."""
    __slots__ = ("id", "name", "origin", "axis_u", "axis_v", "normal", "size_u", "size_v", "preset", "hidden",
                 "picture", "flipbook", "blank_keys")

    def __init__(self, o):
        a, q, e = o.transform.a, o.transform.axes, o.settings
        u, v = model.readonly(q[:, 0]), model.readonly(q[:, 1])
        n = np.cross(u, v)
        values = dict(id=o.id, name=o.name, origin=o.transform.t, axis_u=u, axis_v=v, normal=model.readonly(n / np.linalg.norm(n)),
                     size_u=float(e.get("size_u", 10.0)) * float(np.linalg.norm(a[:, 0])),
                     size_v=float(e.get("size_v", 10.0)) * abs(float(a[:, 1] @ q[:, 1])),
                     preset=bool(e.get("preset")), hidden=not o.visible,
                     picture=model.raw(e["picture"]) if e.get("picture") else None, flipbook=bool(e.get("flipbook")),
                     blank_keys=tuple(sorted(int(k) for k in e.get("blank_keys") or ())))
        for k, w in values.items():
            object.__setattr__(self, k, w)

    def __setattr__(self, name, value):
        raise AttributeError("A drawing plane is derived: its object is written only through Scene.write")

    def corners(self):
        hu, hv = self.axis_u * self.size_u / 2, self.axis_v * self.size_v / 2
        o = self.origin
        return np.array([o - hu - hv, o + hu - hv, o + hu + hv, o - hu + hv])

    def bounds(self):
        c = self.corners()
        return c.min(axis=0), c.max(axis=0)

    def contains(self, point):
        d = point - self.origin
        return abs(d @ self.axis_u) <= self.size_u / 2 and abs(d @ self.axis_v) <= self.size_v / 2


def drawing_plane(o):
    """The drawing plane for an object of kind "plane" (Plane) - derived, the same as long as transform, settings,
    name and visibility are the same. None for every other object."""
    if o is None or o.kind != "plane":
        return None
    hit = o.__dict__.get("_ebene")
    if hit is None or hit[0] is not o.transform or hit[1] is not o.settings or hit[2] != (o.name, o.visible):
        hit = o.__dict__["_ebene"] = (o.transform, o.settings, (o.name, o.visible), Plane(o))
    return hit[3]


def planes(core):
    """The drawing planes of the scene: first the three fixed ones, then the own ones (order of the core)."""
    all_items = [o for o in core.objects.values() if o.kind == "plane"]
    return [drawing_plane(o) for o in all_items if o.settings.get("preset")] + \
        [drawing_plane(o) for o in all_items if not o.settings.get("preset")]


# A flipbook plane is a drawing plane whose drawings change per frame: paint strokes on it with a frame
# (data["frame"]), plus empty drawings (setting blank_keys of the plane).
def flipbook_planes(core):
    """The flipbook planes in the order of the drawing planes."""
    return [e for e in planes(core) if e.flipbook]


def _drawings(core):
    """({plane id: sorted frames of all drawings}, {plane id: frames with a painted drawing}) of the
    flipbook planes - computed once per state of the core."""
    hit = core.__dict__.get("_lesen_zeichnungen")
    if hit is None or hit[0] != core.rev:
        flip = flipbook_planes(core)
        painted = {}
        if flip:
            target = {e.id for e in flip}
            for o in core.objects.values():
                if o.kind == "lines" and o.paint:
                    for t in lines.parts(o):
                        if lines.is_paint(t) and lines.image(t) is not None and lines.plane(t) in target:
                            painted.setdefault(lines.plane(t), set()).add(int(lines.image(t)))
        all_items = {e.id: sorted(set(e.blank_keys) | painted.get(e.id, set())) for e in flip}
        hit = core.__dict__["_lesen_zeichnungen"] = (core.rev, all_items, painted)
    return hit[1], hit[2]


def drawing_images(core):
    """{plane id: sorted frames of its drawings} per flipbook plane - painted and empty drawings. A
    drawing applies from its frame until the next one of the same plane comes (timing.held_key). Read only."""
    return _drawings(core)[0]


def painted_images(core):
    """{plane id: set of frames with a painted drawing} - only flipbook planes on which something is painted. Read only."""
    return _drawings(core)[1]


def note_planes(core, n):
    """The flipbook planes that a (shot) note hangs on: via its leader lines (line of a drawing or
    point on the plane) and the arms - in the order of the planes."""
    all_items = {e.id: e for e in flipbook_planes(core)}
    ids = set()

    def over_line(lid):
        hit = lookup.line(core, lid)
        if hit is not None and lines.plane(hit[1]) in all_items:
            ids.add(lines.plane(hit[1]))

    for a in n.anchors:
        if a.curve_id is not None:
            over_line(a.curve_id)
        else:
            for e in all_items.values():  # point on a flipbook plane
                rel = np.asarray(a.point, float) - e.origin
                on_its = abs(float(rel @ e.normal)) < 1e-4 * max(e.size_u, e.size_v, 1.0)
                if on_its and abs(rel @ e.axis_u) <= e.size_u / 2 + 1e-6 and abs(rel @ e.axis_v) <= e.size_v / 2 + 1e-6:
                    ids.add(e.id)
        for m in a.members:
            if m.obj_id in all_items:
                ids.add(m.obj_id)
            elif m.curve_id is not None:
                over_line(m.curve_id)
            else:
                o = core.objects.get(m.obj_id)
                if o is not None and o.kind == "lines" and o.settings.get("flipbook") in all_items:
                    ids.add(o.settings["flipbook"])
    return [e for eid, e in all_items.items() if eid in ids]
