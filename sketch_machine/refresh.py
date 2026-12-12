"""Load Latest (Felix 10.12.): one button in the top bar, wherever the artist is - every imported file that changed on
disk since it was read (a USD reworked in Houdini, an approved live part's copy) is read again, and the newest
deliveries of the live folder come in. Reading again is no action of the hand: no undo step (core.quietly)."""
import os

from . import geometry
from .core import model, nets


def changed(core, basis, only=None):
    """[(object id, absolute path)] of the imported meshes whose files changed since they were read (geometry.restat
    of their stamp: only times and sizes are looked up, no file is opened). Live parts (settings "live") are the live
    folder's business; a mesh whose file is missing stays as it is. A mesh without a stamp (a scene converted from an
    older Mule, core/from_legacy.py) counts as changed: which state of the file it shows is unknown."""
    out, now = [], {}
    for oid, o in core.objects.items():
        if only is not None and oid not in only:
            continue
        st = o.settings or {}
        net = getattr(o.geo, "net", None) if o.geo is not None else None
        if o.kind != "mesh" or not st.get("path") or st.get("live") or net is None:
            continue
        path = os.path.normpath(os.path.join(basis, st["path"]))
        if not os.path.isfile(path):
            continue
        stamp = getattr(net, "stamp", None)
        if stamp is None:
            out.append((oid, path))
            continue
        if stamp not in now:  # (the meshes of one file share its stamp: its files are looked up once)
            now[stamp] = geometry.restat(stamp) != stamp
        if now[stamp]:
            out.append((oid, path))
    return out


def is_import(o):
    """An imported mesh read from a file (not a live part - the live folder brings those)."""
    return o.kind == "mesh" and bool((o.settings or {}).get("path")) and not o.settings.get("live")


def reload_roots(core):
    """{object id: "import" | "live"} - the rows that get the reload symbol in the outliner: the Live group, and the
    topmost object of each import (everything below it is imported, the object above holds other things too or there
    is none)."""
    out = {}
    pure = {}  # object id -> (has imports below/itself, only imports and their groups below/itself)
    kids = {}
    for o in core.objects.values():
        kids.setdefault(o.parent, []).append(o.id)

    def walk(oid):
        o = core.objects[oid]
        has, only = is_import(o), is_import(o) or o.kind == "null"
        if o.kind == "mesh" and not is_import(o) or o.kind not in ("mesh", "null"):
            only = False
        for c in kids.get(oid, ()):
            h, p = walk(c)
            has, only = has or h, only and p
        pure[oid] = (has, only)
        return has, only
    for oid in kids.get(None, ()):
        walk(oid)
    for oid, o in core.objects.items():
        if o.kind == "null" and (o.settings or {}).get("live_root"):
            out[oid] = "live"
            continue
        has, only = pure.get(oid, (False, False))
        if not (has and only) or o.kind == "plane":
            continue
        parent = pure.get(o.parent)
        if parent is None or not parent[1]:
            out[oid] = "import"
    return out


def reload(core, basis, only=None):
    """Read the changed imports again (only: these object ids) -> (number reloaded, [warnings]). Call when no step
    is open (when_idle)."""
    todo = changed(core, basis, only)
    warnings, done = [], 0
    nets_by_oid = {}
    with geometry.one_reading():  # (many prims of one file: its layers are looked up once)
        for oid, _path in todo:
            o = core.objects[oid]
            net = nets.loaded(basis, o.settings, o.name, warnings)
            if net is not None:
                nets_by_oid[oid] = net
    if nets_by_oid:
        with core.quietly():
            for oid, net in nets_by_oid.items():
                core.write(oid, geo=model.Geo(net=net))
                done += 1
    return done, warnings



_TREES = {}  # path -> (stamp, {prim: purposes}) of USD files asked about proxies


def _purposes(path):
    """{mesh prim: purposes} of a USD file (geometry.usd_tree), cached per state of its layers; {} if unreadable."""
    hit = _TREES.get(path)
    if hit is None or geometry.restat(hit[0]) != hit[0]:
        try:
            stamp = geometry.open_stage(path)[2]
            tree = {n["path"]: n["purposes"] for n in geometry.usd_tree(path) if n["kind"] == "mesh"}
        except Exception:  # noqa: BLE001 - a missing or broken file: nothing to add
            stamp, tree = geometry.file_stamp(path), {}
        hit = _TREES[path] = (stamp, tree)
    return hit[1]


KNOWN = "proxies_known"  # mark at the root of an import that was read with render and proxy forms (nets._usd_tree)


def _import_root(core, oid, path, basis, splits):
    """The root of the import a mesh of the USD file path belongs to: the nearest object above (or the mesh itself)
    with the mark - else the topmost null above it, unless a null on the way holds two imports of the file: then the
    child of that null it lies in. Two imports are told apart only like this - two groups below one null that share
    prims of the file; a duplicated part, a group or stroke of the artist, meshes of other files in the import do not
    split it. splits: cache {(null, path): bool}."""
    chain, q = [], oid
    while q is not None:
        if KNOWN in (core.objects[q].settings or {}):
            return q
        chain.append(q)
        q = core.objects[q].parent
    root = oid
    for below, q in zip(chain, chain[1:]):
        if (q, path) not in splits:
            splits[(q, path)] = _holds_two(core, q, path, basis)
        if splits[(q, path)]:
            return below
        root = q
    return root


def _holds_two(core, q, path, basis):
    """Do two groups directly below q hold the same prim of the file path (two imports of it side by side)?"""
    seen = set()
    for c in [o for o in core.objects.values() if o.parent == q and o.kind == "null"]:
        prims = set()
        for i in core.below(c.id):
            st = core.objects[i].settings or {}
            if core.objects[i].kind == "mesh" and st.get("prim") and not st.get("live") and st.get("path") \
                    and os.path.normpath(os.path.join(basis, st["path"])) == path:
                prims.add(st["prim"])
        if prims & seen:
            return True
        seen |= prims
    return False


def _older(core, basis):
    """{(path, import root): (older object ids, missing proxy prims, {prim: [object ids]})} of USD imports that do not
    have the render/proxy forms a fresh import has: meshes with a prim and no purpose setting whose prim has render/proxy
    forms (read before v0.99.345, or the file got proxies since), and the proxy-only prims of the file the import never
    got - asked only for an import with such meshes, or one whose root has no mark (KNOWN) and still holds meshes without
    purpose (what Mule adds, proxies, always has one: they never start it again). An import of today whose proxy part
    the artist deleted, or whose proxy has no triangles, is left alone. Grouped per import: the same file imported
    twice is two."""
    groups, splits = {}, {}
    for oid, o in core.objects.items():
        st = o.settings or {}
        if o.kind != "mesh" or not st.get("prim") or st.get("live") \
                or os.path.splitext(st.get("path", ""))[1].lower() not in geometry.USD_EXT:
            continue
        path = os.path.normpath(os.path.join(basis, st["path"]))
        root = _import_root(core, oid, path, basis, splits)
        groups.setdefault((path, root), {}).setdefault(st["prim"], []).append(oid)
    out = {}
    for (path, root), have in groups.items():
        tree = _purposes(path)
        mine = [oid for oids in have.values() for oid in oids]
        older = [oid for oid in mine if "purpose" not in core.objects[oid].settings
                 and tree.get(core.objects[oid].settings["prim"], (None,)) != (None,)]
        missing = []
        if older or KNOWN not in (core.objects[root].settings or {}) \
                and any("purpose" not in core.objects[oid].settings for oid in mine):
            missing = [prim for prim, pur in tree.items() if pur == ("proxy",) and prim not in have]
        if older or missing:
            out[(path, root)] = (older, missing, have)
    return out


def unknown_purposes(core, basis):
    """Are there older imports that could still get their render/proxy forms?"""
    return bool(_older(core, basis))


def add_proxy_forms(core, basis):
    """Older imports get what a fresh import has (nets._usd_tree): each such mesh its purpose, a proxy twin where an
    instancer has both forms, the proxy-only meshes beside their render siblings, and the mark at the import root (a
    proxy without triangles is not asked about again). Writes into the open step -> number of proxy meshes added."""
    from .core import hierarchy
    added = 0
    for (path, root), (older, missing, have) in _older(core, basis).items():
        tree = _purposes(path)

        def put(prim, name, near):
            nonlocal added
            geo = geometry.load_usd(path, prim, "proxy")
            if geo.triangle_count or geo.scatter is not None:
                o = core.objects[near]
                st = {k: v for k, v in o.settings.items() if k not in ("purpose", KNOWN)}
                core.write(core.new_id(), kind="mesh", name=hierarchy.unique_name(core, name, "mesh"), parent=o.parent,
                           transform=o.transform, geo=model.Geo(net=geo), settings={**st, "prim": prim, "purpose": "proxy"})
                added += 1
        for oid in older:
            o = core.objects[oid]
            purposes = tree[o.settings["prim"]]
            core.write(oid, settings={**o.settings, "purpose": purposes[0]})
            if len(purposes) > 1:
                put(o.settings["prim"], o.name + " proxy", oid)
        for prim in missing:
            parent = prim.rsplit("/", 1)[0]
            while parent and not any(p.startswith(parent + "/") for p in have):
                parent = parent.rsplit("/", 1)[0]
            near = next((oids[0] for p, oids in have.items() if p.startswith(parent + "/")), next(iter(have.values()))[0])
            put(prim, prim.rsplit("/", 1)[1], near)
        core.write(root, settings={**core.objects[root].settings, KNOWN: True})
    return added
