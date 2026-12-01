"""Build test scenes on the core: a window test file creates its starting scene through Scene.write; what comes
back are ids. h.sc is the session (core/session.py), h.sc.core the core.

    oid = object(h)                                   # new line object (becomes the active one)
    a = line(h, oid, points)                          # line (world points); a node exactly on an existing
                                                      # point of the object is the same point (connected)
    fid = fill_surface(h, oid, [a, b, c, d])          # fill surface from lines of the object (outline in any direction)
    fid = curve_surface(h, oid, [a, b, c, d])         # curve surface
    done(h)                                           # close undo step, bring the display to the state
"""
from dataclasses import replace

import numpy as np

from sketch_machine import patch as patch_geo
from sketch_machine.core import fill_surface as ff
from sketch_machine.core import curve_surface as kf
from sketch_machine.core import draw as zn

WIDTH = 0.02


def object(h, name=None, parent=None):
    """New line object in the core (under the null parents, otherwise top level); it becomes the active one -> id."""
    sc = h.sc
    oid = zn.new_object(sc.core, parent=parent)
    if name is not None:
        sc.core.write(oid, name=name)
    sc.active_object = oid
    return oid


def line(h, oid, points, width=WIDTH, plane=None, on_surface=None, node=None, connect=True, **data):
    """A line (points in the world) in the object oid -> line id. Nodes at ends and corners; a node exactly on
    an existing point of the object is the same point (core/draw.stroke, without magnet and crossings).
    on_surface: id of a surface of the object (following binds the line to it). data: stil, farbe, verborgen …
    node (spots) or connect=False: the line exactly so, without the rule (own points, even where it lies on an
    existing one; only these nodes)."""
    from sketch_machine.core import model
    core = h.sc.core
    o = core.objects[oid]
    lid = core.new_id()
    if node is not None or not connect:
        d = dict(data, **({"plane": plane} if plane is not None else {}))
        geo = model.with_line(o.geo, lid, o.transform.local(np.asarray(points, float)), width=width / o.transform.size,
                               node=node, on_surface=(on_surface, np.zeros((0, 2))) if on_surface is not None else None, data=d)
        core.write(oid, geo=geo)
        return lid
    geo, report = zn.stroke(o.geo, lid, o.transform.local(np.asarray(points, float)), np.asarray(width, float) / o.transform.size,
                             on_surface=(on_surface, np.zeros((0, 2))) if on_surface is not None else None,
                             data=dict(data, **({"plane": plane} if plane is not None else {})))
    assert report is not None, "line without length"
    core.write(oid, geo=geo)
    return lid


def paint_stroke(h, oid, points, width=WIDTH, plane=None, **data):
    """A paint stroke (points in the world) in the paint layer of the object oid -> id. plane: drawing plane or
    mesh it lies on. data: stil, farbe, seq, verborgen …"""
    from sketch_machine.core import painting
    core = h.sc.core
    o = core.objects[oid]
    sid = core.new_id()
    d = dict({"seq": painting.next_order(core)}, **data, **({"plane": plane} if plane is not None else {}))
    width = np.asarray(width, float) / o.transform.size
    s = painting.paint_stroke(o, sid, o.transform.local(np.asarray(points, float)), width if width.ndim else float(width), data=d)
    core.write(oid, paint=o.paint + (s,))
    return sid


def task(sc, task):
    """Write the Sketch Brief's task (brief dialog) into the scene."""
    from sketch_machine.core import hierarchy
    hierarchy.write_brief(sc.core, task=task)


def text_note(h, title, *texts, pos=(1.0, 2.0, 0.0)):
    """A note without a leader line with text sections on its board -> id."""
    from sketch_machine.core import notes
    nid = notes.created(h.sc.core, title, pos, board={
        "items": [{"kind": "text", "x": 0, "y": 80 * k, "text": t} for k, t in enumerate(texts)]})
    done(h)
    return nid


def anchor_added(sc, nid, point):
    """Give the note nid another leader line to a fixed point (world)."""
    from sketch_machine.core import notes
    notes.set_values(sc.core, nid, anchors=list(notes.snapshot(sc.core, nid).get("anchors") or ()) + [notes.anchor(point)])


def reopened(sc):
    """Save the session into a file (without marking it as saved) and open from it -> new session."""
    import os
    import tempfile
    from sketch_machine import scenefile
    from sketch_machine.core import file
    path = os.path.join(tempfile.mkdtemp(prefix="mule_test_"), "szene.mule")
    scenefile.write(path, file.tree(file.save_copy(sc), os.path.dirname(path)))
    return file.open_scene(path)[0]


def _members(geo, lids):
    """Outline from lines in any order and direction -> [(line id, reversed?)] in running direction."""
    order = patch_geo.order_loop([geo.points(geo.line(i)) for i in lids])
    assert order is not None, "the lines do not close an outline"
    return [(lids[int(i)], bool(f)) for i, f in order]


def fill_surface(h, oid, lids, name="Fill", **settings):
    """Fill surface from lines of the object -> surface id. settings: (seed, material, toenung …)."""
    core = h.sc.core
    o = core.objects[oid]
    fl = ff.create(o.geo, core.new_id(), name, _members(o.geo, lids))
    assert fl is not None, "no closed outline"
    if settings:
        fl = replace(fl, settings=dict(fl.settings, **settings))
    core.write(oid, surfaces=o.surfaces + (fl,))
    return fl.id


def curve_surface(h, oid, lids, name="Patch", **settings):
    """Curve surface from edge lines of the object -> surface id."""
    core = h.sc.core
    o = core.objects[oid]
    fl = kf.create(o.geo, core.new_id(), name, list(lids))
    assert fl is not None, "no closed outline"
    if settings:
        fl = replace(fl, settings=dict(fl.settings, **settings))
    core.write(oid, surfaces=o.surfaces + (fl,))
    return fl.id


def done(h):
    """Finish the build as one undo step and bring the display to the state."""
    h.sc.core.step()
    h.v._changed()


class Ref:
    """A line or a paint stroke of the core via the ids (object, part) – reads the state of RIGHT NOW on every access."""

    def __init__(self, h, oid, lid):
        self.h, self.oid, self.id = h, oid, lid

    @property
    def _o(self):
        return self.h.sc.core.objects[self.oid]

    @property
    def line(self):
        """The line (model.Line) or the paint stroke (model.Stroke)."""
        from sketch_machine.core import read
        return read.line(self.h.sc.core, self.id)[1]

    @property
    def points(self):
        """World points (N, 3)."""
        from sketch_machine.core import read
        return read.points(self._o, self.line)

    def pid(self, k):
        """Row of spot k of a line in the point table (connected = same row)."""
        idx = self.line.idx
        return int(idx[k % len(idx)])

    def node(self):
        from sketch_machine.core.tool import node
        return node(self.line)


def node_near(h, middle, r=0.05):
    """(rows, [(ref, spot)]) of all nodes closer than r to mid (world) in all line objects."""
    from sketch_machine.core.tool import node
    out = []
    for o in h.sc.core.objects.values():
        if o.kind != "lines":
            continue
        w = o.world()
        for ln in o.geo.lines:
            out += [(Ref(h, o.id, ln.id), k) for k in node(ln) if np.linalg.norm(w[ln.idx[k]] - middle) < r]
    return {(r_.oid, r_.pid(k)) for r_, k in out}, out


def null(h, name="Null", parent=None, kind="null", origin=(0.0, 0.0, 0.0), **params):
    """New null (kind: null, symmetry, array, instance) in the core -> id. params: settings of the generator."""
    from sketch_machine.core.model import Transform
    core = h.sc.core
    nid = core.new_id()
    settings = {"kind": kind}
    if params:
        settings["params"] = params
    core.write(nid, kind="null", name=name, parent=parent, transform=Transform(np.eye(3), origin), settings=settings)
    return nid


def kinds(h, kind):
    """Ids of all objects of this kind in the core (order of the outliner)."""
    return [o.id for o in h.sc.core.objects.values() if o.kind == kind]


def children(h, oid):
    """Ids of the objects directly under oid."""
    return [o.id for o in h.sc.core.objects.values() if o.parent == oid]


def world(h, oid):
    """World points of all lines of the object oid (in the order of the lines) – a list of fields."""
    o = h.sc.core.objects[oid]
    w = o.world()
    return [w[ln.idx] for ln in o.geo.lines]


class _Params(dict):
    """Settings of a generator: read like a dictionary, write through the viewport (set_null_param, one
    undo step per value) – the core is the truth."""

    def __init__(self, null):
        super().__init__(null._o.settings.get("params") or {})
        self._null = null

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self._null._h.v.set_null_param(self._null.id, key, value)

    def update(self, *args, **kw):
        for k, v in dict(*args, **kw).items():
            self[k] = v


class CoreNull:
    """A null via its id, read at the core: id, name, kind, params (writable, see _Params), origin, axes,
    parent."""

    def __init__(self, h, nid):
        self._h, self.id = h, nid

    @property
    def _o(self):
        return self._h.sc.core.objects[self.id]

    name = property(lambda self: self._o.name)
    kind = property(lambda self: self._o.settings.get("kind", "null"))
    params = property(lambda self: _Params(self))
    origin = property(lambda self: np.array(self._o.transform.t))
    axes = property(lambda self: np.array(self._o.transform.axes))
    parent = property(lambda self: self._o.parent)

    def __eq__(self, other):
        return getattr(other, "id", other) == self.id

    def __hash__(self):
        return hash(self.id)
