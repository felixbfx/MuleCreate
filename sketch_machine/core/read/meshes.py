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
