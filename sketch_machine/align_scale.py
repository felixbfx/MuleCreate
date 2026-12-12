"""Align Scale (Felix 07.12.): the agents build in real meters, the sketch was drawn roughly – when the first
deliveries are in, Mule compares the size of the delivery with the sketch and offers to scale the SKETCH to it.
Only uniformly (one factor for all three axes, never per axis: proportions are the artist's), around the world origin
(the brief gave the agents world coordinates), as one undo step. The delivered parts stay as they are.

What scales: every top-level object that is not a live part (lines, meshes, nulls with what is below them, own
drawing planes – not the three fixed ones) and the notes (place, anchor points; anchors on lines follow their line
anyway). A note that points only at live parts stays where it is."""
import numpy as np

from .core import model, read

LOW, HIGH = 0.8, 1.25  # within this the sketch counts as the right size: nothing is offered


def _live_part(o):
    return o is not None and o.kind == "mesh" and bool(o.settings.get("live") or o.settings.get("live_fixed"))


def live_ids(core):
    """Ids of what the Live Review brought in: its root null and every live mesh - with its proxy twin, the part it
    stands for (read.form_part), also once taken into the scene - and what is below them."""
    roots = {o.id for o in core.objects.values()
             if (o.kind == "null" and o.settings.get("live_root"))
             or _live_part(o) or o.kind == "mesh" and _live_part(core.objects.get(read.form_part(core, o.id)))}
    out, changed = set(roots), True
    while changed:
        changed = False
        for o in core.objects.values():
            if o.id not in out and o.parent in out:
                out.add(o.id)
                changed = True
    return out


def _bounds(boxes):
    boxes = [b for b in boxes if b is not None]
    if not boxes:
        return None
    return np.min([b[0] for b in boxes], axis=0), np.max([b[1] for b in boxes], axis=0)


def sizes(core, extent):
    """(sketch box, delivery box) in the world, each (lo, hi) or None. extent(o): the viewport's frame of an object."""
    live = live_ids(core)
    sketch = _bounds(extent(o) for o in core.objects.values()
                     if o.kind in ("lines", "mesh") and o.id not in live and o.visible)
    # (a proxy twin is a stand-in, no part of its own: the size is that of the render form)
    delivery = _bounds(extent(o) for o in core.objects.values() if o.kind == "mesh" and o.id in live and o.visible
                       and read.form_part(core, o.id) == o.id)
    return sketch, delivery


def factor(core, extent):
    """How many times the delivery is as large as the sketch (diagonals of their boxes), None if one is missing."""
    sketch, delivery = sizes(core, extent)
    if sketch is None or delivery is None:
        return None
    a, b = np.linalg.norm(sketch[1] - sketch[0]), np.linalg.norm(delivery[1] - delivery[0])
    return float(b / a) if a > 1e-9 and b > 1e-9 else None


def off(k):
    return k is not None and not (LOW <= k <= HIGH)


def apply(core, k):
    """Scale the sketch by k around the origin – one undo step."""
    k = float(k)
    live = live_ids(core)
    a = np.eye(3) * k
    scaled = lambda p: None if p is None else [float(x) * k for x in p]
    for o in list(core.objects.values()):
        if o.id in live or o.parent is not None or o.kind in ("scene", "note"):
            continue
        if o.kind == "plane" and o.settings.get("preset"):
            continue
        core.write(o.id, transform=o.transform.then(a, np.zeros(3)))
    for o in list(core.objects.values()):
        if o.kind != "note":
            continue
        d = model.raw(o.settings)
        anchors = d.get("anchors") or []
        arms = [m for an in anchors for m in an.get("members") or ()]
        if arms and all(m.get("obj") in live for m in arms):
            continue  # (a note on the delivery: it stays with it)
        d["pos"] = scaled(d.get("pos"))
        for an in anchors:
            an["point"] = scaled(an.get("point"))
            for m in an.get("members") or ():
                if m.get("obj") not in live:
                    m["point"] = scaled(m.get("point"))
        core.write(o.id, settings=d)
    core.step()
