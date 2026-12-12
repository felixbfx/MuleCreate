"""Imported meshes: net, frame, matrix, normals, path.
(Part of core/read: the read functions on the core for readers outside the display.)"""
import os

import numpy as np

from ... import geometry, paths
from .. import model


# An object of kind "mesh" carries the loaded triangles in its geometry block (Geo.net: geometry.Geometry,
# immutable, relative to the object). They are not in the file - there it says where they come from (settings: path,
# prim); core/file.py loads them on opening. If they could not be loaded: Geo.net is None.
def mesh_missing(o):
    """The file of the imported mesh could not be loaded (it shows nothing, but stays in the scene)."""
    return o.geo.net is None


def mesh_net(o):
    """The triangle block of an imported mesh (geometry.Geometry; empty if it is missing)."""
    return o.geo.net if o.geo.net is not None else geometry.EMPTY


def mesh_frame(o):
    """(smallest, largest corner) of the mesh in the world - derived."""
    def compute():
        lo, hi = mesh_net(o).bbox
        corners_ = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        world = o.transform.world(corners_)
        return world.min(axis=0), world.max(axis=0)
    return model.derived(o, "mesh_rahmen", (o.geo, o.transform), compute)


def mesh_matrix(o):
    """4x4 local -> world of a mesh - derived, the same field per transform."""
    return model.derived(o.transform, "m44", (o.transform,), lambda: model.readonly(o.transform.matrix()))


def mesh_normals(o, points_world):
    """Normal (world, length 1) at the nearest point of the mesh for each of the points (world)."""
    n = mesh_net(o).normals_near(o.transform.local(points_world)) @ o.transform.inv
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)


def mesh_path(session, o):
    """Absolute path of the file of an imported mesh."""
    return paths.reference_path(os.path.normpath(os.path.join(session.basis, o.settings.get("path", ""))))


# Render and proxy form (USD purpose): an import from a file with proxy meshes holds both forms as meshes
# (settings "purpose": "render" | "proxy"); the viewport shows one of them - the scene's choice (object 0,
# settings "purpose_view"), overridden per import by the nearest null above that names one. The choice belongs to a
# null, never to a mesh: render and proxy twin sit side by side under the same null and so always follow the same
# choice - one of them shown, never both, never none (a key stored on a mesh by an older version counts for nothing).
# A live part with proxies is built the same way (live.py): its own null above the render and the proxy twin; the null
# "Live" starts with the choice "proxy" (Felix 11.12.: live parts show their proxy form unless chosen otherwise).
# Display only: pictures for the agents, the Sketch Brief and all other readers take the render form.
PURPOSE_KEY = "purpose_view"


def purpose_view(core, o=None):
    """"render" or "proxy": the form the viewport shows - of the scene, or for the mesh/null o (the choice of the
    nearest null above it, a null's own included)."""
    from .hierarchy import ancestors
    for n in ((o, *ancestors(core, o.id)) if o is not None else ()):
        if n.kind == "mesh":
            continue
        v = n.settings.get(PURPOSE_KEY)
        if v in ("render", "proxy"):
            return v
    s = core.objects.get(0)
    return "proxy" if s is not None and s.settings.get(PURPOSE_KEY) == "proxy" else "render"


def purpose_holder(core, oid):
    """The object that holds the render/proxy choice for oid: oid itself unless it is a mesh, else the nearest null
    above it (None: a mesh without one - its choice is the scene's)."""
    from .hierarchy import ancestors
    o = core.objects.get(oid)
    if o is None or o.kind != "mesh":
        return oid if o is not None else None
    up = ancestors(core, oid)
    return up[0].id if up else None


def _twin_pairs(core):
    """{mesh id: its twin id} for every render/proxy pair of the scene - one pass, kept per state of the scene (core.rev).
    Twins are fixed by what they are, not by searching: same parent, same file, same prim, same live name; of several
    with that key (a render mesh copied and pasted into the same null) the oldest render mesh pairs with the oldest
    proxy mesh, the second with the second … - a pasted copy never takes the original's twin."""
    rev = getattr(core, "rev", None)
    kept = getattr(core, "_purpose_twins", None)
    if rev is not None and kept is not None and kept[0] == rev and kept[1] is core.objects:
        return kept[2]
    groups = {}
    for o in core.objects.values():
        form = o.settings.get("purpose") if o.kind == "mesh" else None
        if form in ("render", "proxy"):
            key = (o.parent, o.settings.get("path"), o.settings.get("prim"), o.settings.get("live"))
            groups.setdefault(key, ([], []))[form == "proxy"].append(o.id)
    pairs = {}
    for render, proxy in groups.values():
        for a, b in zip(sorted(render), sorted(proxy)):
            pairs[a], pairs[b] = b, a
    if rev is not None:
        try:
            core._purpose_twins = (rev, core.objects, pairs)
        except AttributeError:
            pass
    return pairs


def form_part(core, oid):
    """The part oid stands for in the brief, the MCP and review feedback: a proxy mesh is no part of its own but a
    stand-in - for its render twin (an instancer with both forms: same file and prim, side by side) or else for the
    null that holds its choice (purpose_holder; a proxy-only mesh beside its render siblings). Everything else: oid."""
    o = core.objects.get(oid) if oid is not None else None
    if o is None or o.kind != "mesh" or o.settings.get("purpose") != "proxy":
        return oid
    twin = _twin_pairs(core).get(oid)
    return twin if twin is not None else purpose_holder(core, oid)


def proxy_twin(core, oid):
    """The proxy twin of the render mesh oid (form_part the other way round: same file and prim, side by side under the
    same null) - or None."""
    o = core.objects.get(oid) if oid is not None else None
    if o is None or o.kind != "mesh" or o.settings.get("purpose") != "render":
        return None
    return _twin_pairs(core).get(oid)


def purpose_twin(core, oid):
    """The other form of the same part: the proxy twin of a render mesh, the render twin of a proxy mesh - or None.
    Twins are one part in two forms: they move together (gizmo_target), so switching the form never makes it jump."""
    o = core.objects.get(oid) if oid is not None else None
    if o is None or o.kind != "mesh" or o.settings.get("purpose") not in ("render", "proxy"):
        return None
    return _twin_pairs(core).get(oid)


def purpose_hidden(core, o):
    """The mesh o is the form the viewport does not show right now (render form while proxies are shown or the other
    way round)."""
    p = o.settings.get("purpose") if o.kind == "mesh" else None
    return p is not None and p != purpose_view(core, o)


def has_proxies(core, below=None):
    """Is there anything that switches form (a mesh of an explicit purpose "render" or "proxy": render-only meshes
    vanish from the proxy view, twin or not) - in the scene, or below the object below (itself included)?"""
    from .hierarchy import descendants
    pool = core.objects.values() if below is None else \
        [o for i in (below, *descendants(core, below)) for o in [core.objects.get(i)] if o is not None]
    return any(o.kind == "mesh" and o.settings.get("purpose") in ("render", "proxy") for o in pool)
