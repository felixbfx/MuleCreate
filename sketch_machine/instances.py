"""Instances (rebuild plan step 5): the same lines, surfaces and painting once more, with a transform of their own.

An instance is a null of kind "instance": it has no children and no geometry of its own, only a transform (origin,
axes, size) and the reference to its source (params["source"]: a line object, a mesh or a null with everything
below it). The source is shown and exported one more time - by the same route as the copies of the generators
(generators.copies_by_object), with the matrix

    transform of the instance  x  (transform of the source)^-1

The transform of the source is, for a line object, its transform including its origin (settings["origin"]), for a null its
transform, for a mesh its transform without distortion. If you move the source, the instance stays put; if you change the source
(draw, drag points, move a child in the group), every instance changes with it - whoever edits an instance
edits all of them. It becomes independent only on command (Alt+C, core/objects.standalone): then
a real copy is made in its place.

Scaling an instance stays in its transform (params["scale"]) and affects only that one; the stroke widths
stay as they are.
"""
import numpy as np

KIND = "instance"


def _read():
    from .core import read
    return read


# --- reading (core) -------------------------------------------------------------------------------------------

def is_instance(o):
    """A null of kind "instance" (core object)?"""
    return o is not None and o.kind == "null" and _read().null_kind(o) == KIND


def source_of(core, null):
    """Source of an instance (line object, mesh or null) or None (deleted, or the instance would lie inside its
        own source)."""
    read = _read()
    src = core.objects.get(read.null_parameter(null).get("source"))
    if src is None or src is null or is_instance(src) or src.kind not in ("lines", "mesh", "null"):
        return None
    if src.kind == "null" and any(a is src for a in read.ancestors(core, null.id)):
        return None
    return src


def source_transform(src):
    """Transform of the source: what the transform of an instance is measured against (core.model.Transform)."""
    from .core.model import Transform
    if src.kind == "null":
        # the transform of the group as it is - its size also belongs to the source, not to the instance: if you move, rotate or
        # scale the source as a whole, the instance stays as it is
        return src.transform
    if src.kind == "mesh":
        return Transform(similar(src.transform.a), src.transform.t)
    u = src.settings.get("origin")  # line object: its transform, position = its origin (without one: the transform)
    return src.transform if u is None else Transform(src.transform.a, src.transform.world(np.asarray(u, float)))


def source_frame(src):
    """4x4 local -> world of the source (source_transform as a matrix)."""
    return source_transform(src).matrix()


def similar(a):
    """Only the rotation x uniform size of a 3x3 (an instance's transform cannot be more than that): a non-uniformly
        scaled or mirrored mesh would otherwise already stay distorted as a fresh instance."""
    a = np.asarray(a, float)
    k = float(np.cbrt(abs(np.linalg.det(a)))) or 1.0
    q, r = np.linalg.qr(a / k)
    q = q * np.sign(np.diag(r))
    if np.linalg.det(q) < 0:
        q[:, 2] = -q[:, 2]
    return q * k


def frame(null):
    """4x4 of the instance: its transform (the size is in it)."""
    return null.transform.matrix()


def matrix(core, null):
    """Matrix with which the source is shown for this instance, or None."""
    src = source_of(core, null)
    if src is None:
        return None
    return frame(null) @ np.linalg.inv(source_frame(src))


def members(core, src):
    """What belongs to the source (core objects): itself (a line object together with its surfaces, a mesh), for a
        null all line objects and meshes below it (without instances inside)."""
    if src.kind == "null":
        return [o for o in (core.objects[i] for i in core.below(src.id)) if o.kind in ("lines", "mesh")]
    return [src]


def all_instances(core):
    return [o for o in core.objects.values() if is_instance(o)]


def of_source(core, src):
    read = _read()
    return [n for n in all_instances(core) if read.null_parameter(n).get("source") == src.id]


def copies(core, generator_seqs):
    """{id of an object: [(key, operations)]} of the instances - in addition to what the generators supply.
        generator_seqs(object, until) -> sequences of the generators between object and the null `until` (without those above it);
        generator_seqs(null, None) -> sequences of all generators above a null (including itself, if it is one).
        An instance under an array is multiplied along with it."""
    read = _read()
    out = {}
    for null in all_instances(core):
        if read.is_hidden(core, null):
            continue
        src = source_of(core, null)
        if src is None:
            continue
        m = frame(null) @ np.linalg.inv(source_frame(src))
        above = generator_seqs(null, None)
        for obj in members(core, src):
            inner = generator_seqs(obj, src) if src.kind == "null" else [((), ())]
            for key, ops in inner:
                for akey, aops in above:
                    out.setdefault(obj.id, []).append((key + ((null.id, 1),) + akey, ops + (("xform", m),) + aops))
    return out
