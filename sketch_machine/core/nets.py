"""Imported meshes on the core: a mesh is an object of kind "mesh" with its transform, the reference to its file
(settings: path, prim – for USD a mesh prim) and its triangles in the geometry block (Geo.net: geometry.Geometry,
immutable, relative to the object). The triangles are never in the scene file: it only says where they come from; on
opening, `loaded` loads them once into the block. A mesh is read through core/read/meshes.py (mesh_net,
mesh_missing, mesh_frame …) – nobody loads while reading. Moving means setting the transform, as for any object.

Here live the loading of the block (including finding a reference object from another Mule folder again,
paths.reference_path) and the creation on import (one file = one mesh; a USD file with several mesh prims as in
Solaris: one mesh per prim, above each group a null at its location, above that a null for the file, centered on
the ground)."""
import os

import numpy as np

from .. import geometry, paths
from ..i18n import tr
from . import model


def loaded(basis, settings, name="", warnings=None, missing=None):
    """The geometry block of an imported mesh (geometry.Geometry) from its file – None if it cannot be loaded (then a
    line in warnings; missing: paths that were already missing – one warning per file, not per sub-mesh)."""
    path = paths.reference_path(os.path.normpath(os.path.join(basis, settings.get("path", ""))))
    prim = settings.get("prim")
    missing = missing if missing is not None else set()
    try:
        if path in missing:
            raise OSError
        if settings.get("live") or settings.get("live_copy"):  # a part of the live review: one mesh per form, as shown there
            from .. import live_loader
            return live_loader.load(path, settings.get("purpose"))
        return geometry.load(path, prim, settings.get("purpose"))
    except Exception as exc:  # noqa: BLE001 – the scene opens even without the mesh
        if path not in missing and warnings is not None:
            warnings.append(f"{name if not prim else os.path.basename(path)}: {path} ({exc})")
        if not os.path.isfile(path):
            missing.add(path)
        return None


def imported(core, path, name_null, name_mesh=None):
    """Put a file into the core as meshes -> id of the topmost object. Errors (file unreadable, USD without visible
    meshes) come as an exception BEFORE anything is written. name_null(basis) / name_mesh(basis): free names."""
    name = os.path.splitext(os.path.basename(path))[0]
    path = os.path.abspath(path)
    name_mesh = name_mesh or (lambda b: b)
    if os.path.splitext(path)[1].lower() in geometry.USD_EXT:
        tree = geometry.usd_tree(path)
        if sum(n["kind"] == "mesh" for n in tree) > 1 or any(None not in n["purposes"] for n in tree if n["kind"] == "mesh"):
            return _usd_tree(core, path, name, tree, name_null, name_mesh)
    geo = geometry.load(path)
    oid = core.new_id()
    core.write(oid, kind="mesh", name=name_mesh(name), geo=model.Geo(net=geo),
                  settings={"path": path.replace("\\", "/")})
    return oid


def _usd_tree(core, path, name, tree, name_null, name_mesh):
    groups, meshes = {}, []
    opened = geometry.open_stage(path)  # (every prim from the same state of the file, with its stamp)
    for node in tree:
        if node["kind"] == "group":
            groups[node["path"]] = node
        else:
            for purpose in node["purposes"]:  # (a file with proxies: render and proxy form, each its own mesh)
                geo = geometry.load_usd(path, node["path"], purpose, opened)
                if geo.triangle_count or geo.scatter is not None:
                    meshes.append((node, geo, purpose))
    if not meshes:
        raise ValueError(tr("The USD file contains no visible meshes."))
    lo = np.min([g.bbox[0] for _n, g, _p in meshes], axis=0)
    hi = np.max([g.bbox[1] for _n, g, _p in meshes], axis=0)
    alive, todo = set(), [n["parent"] for n, _g, _p in meshes]
    while todo:  # groups stay if a mesh lies below them (empty prims drop out)
        p = todo.pop()
        if p is not None and p in groups and p not in alive:
            alive.add(p)
            todo.append(groups[p]["parent"])
    top = core.new_id()
    middle = (lo + hi) / 2 * np.array([1.0, 0.0, 1.0]) + np.array([0.0, lo[1], 0.0])  # centered on the ground
    # proxies_known: the import root of a Mule that reads render and proxy forms (refresh._older asks only roots without)
    core.write(top, kind="null", name=name_null(name), transform=model.Transform(np.eye(3), middle),
               settings={"kind": "null", "proxies_known": True})
    ids = {}
    for node in tree:  # (in file order: parents before children)
        if node["kind"] == "group" and node["path"] in alive:
            ids[node["path"]] = core.new_id()
            core.write(ids[node["path"]], kind="null", name=node["name"], parent=ids.get(node["parent"], top),
                          transform=model.Transform(np.asarray(node["axes"], float), np.asarray(node["origin"], float)),
                          settings={"kind": "null"})
    twins = {n["path"] for n, _g, p in meshes if p == "proxy" and len(n["purposes"]) > 1}
    for node, geo, purpose in meshes:
        oid = core.new_id()
        settings = {"path": path.replace("\\", "/"), "prim": node["path"]}
        if purpose is not None:  # render or proxy form (the viewport shows one of them: read.purpose_hidden)
            settings["purpose"] = purpose
        name = node["name"] + (" proxy" if purpose == "proxy" and node["path"] in twins else "")
        core.write(oid, kind="mesh", name=name_mesh(name), parent=ids.get(node["parent"], top),
                      geo=model.Geo(net=geo), settings=settings)
    return top
