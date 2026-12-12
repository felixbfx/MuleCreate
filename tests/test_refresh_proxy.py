"""Proxy forms for older imports (refresh._older, add_proxy_forms): only an import from before Mule knew proxies (its
root without the mark "proxies_known", or meshes without purpose whose prim has forms now) gets them - per import, not
per file. A fresh import whose proxy part was deleted, or whose proxy has no triangles, is left alone. Without the
window."""
import os
import shutil
import tempfile

from sketch_machine import geometry, refresh
from sketch_machine.core import nets
from tests.test_refresh_stamp import BOX, NONE, QUAD, TRI, core, put

LEVEL = "core"


def _farm(folder, proxy=TRI):
    return put(os.path.join(folder, "farm.usda"), {"/f/house/r": BOX, "/f/house/p": proxy, "/f/only": QUAD},
               purposes={"/f/house/r": "render", "/f/house/p": "proxy", "/f/only": "proxy"})


def _make_older(c, top):
    """As an import of v0.99.344 looks: no purposes, no proxy meshes, no mark."""
    for i in c.below(top) + [top]:
        o = c.objects[i]
        if o.settings.get("purpose") == "proxy":
            c.remove(i)
        elif o.kind == "mesh":
            c.write(i, settings={k: v for k, v in o.settings.items() if k != "purpose"})
        else:
            c.write(i, settings={k: v for k, v in o.settings.items() if k != "proxies_known"})
    c.step()


def _proxies(c, top):
    return sorted(c.objects[i].settings["prim"] for i in c.below(top)
                  if c.objects[i].kind == "mesh" and c.objects[i].settings.get("purpose") == "proxy")


def test_fresh_import_with_a_deleted_proxy_part(h=None):
    """The artist deleted a proxy part of a fresh import: switching to Proxy does not bring it back (under some null)."""
    folder = tempfile.mkdtemp()
    try:
        c = core()
        top = nets.imported(c, _farm(folder), lambda b: b)
        c.step()
        gone = next(i for i in c.below(top) if c.objects[i].settings.get("prim") == "/f/only")
        c.remove(gone)
        c.step()
        assert not refresh.unknown_purposes(c, ""), refresh._older(c, "")
        assert refresh.add_proxy_forms(c, "") == 0
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_proxy_without_triangles_is_not_missing_forever(h=None):
    folder = tempfile.mkdtemp()
    try:
        path = put(os.path.join(folder, "e.usda"), {"/f/r": BOX, "/f/p": NONE}, purposes={"/f/r": "render", "/f/p": "proxy"})
        c = core()
        top = nets.imported(c, path, lambda b: b)
        c.step()
        assert not refresh.unknown_purposes(c, ""), ("fresh import", refresh._older(c, ""))
        _make_older(c, top)
        assert refresh.unknown_purposes(c, "")
        assert refresh.add_proxy_forms(c, "") == 0
        c.step()
        assert not refresh.unknown_purposes(c, ""), ("asked once: nothing to add", refresh._older(c, ""))
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_same_file_imported_twice(h=None):
    """Two older imports of the same file: each gets its own proxy forms, beside its own meshes."""
    folder = tempfile.mkdtemp()
    try:
        path = _farm(folder)
        c = core()
        one = nets.imported(c, path, lambda b: b + "1")
        two = nets.imported(c, path, lambda b: b + "2")
        c.step()
        _make_older(c, one)
        _make_older(c, two)
        assert _proxies(c, one) == [] == _proxies(c, two)
        added = refresh.add_proxy_forms(c, "")
        c.step()
        assert added == 4 and _proxies(c, one) == ["/f/house/p", "/f/only"] == _proxies(c, two), \
            (added, _proxies(c, one), _proxies(c, two))
        assert not refresh.unknown_purposes(c, "")
        # a fresh third import beside an older one: only the older one is asked about
        three = nets.imported(c, path, lambda b: b + "3")
        c.step()
        _make_older(c, one)
        assert sorted(refresh._older(c, "")) == [(os.path.normpath(path), one)], refresh._older(c, "")
        _ = three
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def _counts(c, times=3):
    out = []
    for _switch in range(times):
        refresh.add_proxy_forms(c, "")
        c.step()
        out.append(sum(o.kind == "mesh" and o.settings.get("purpose") == "proxy" for o in c.objects.values()))
    return out


def _four(folder):
    return put(os.path.join(folder, "f.usda"), {"/f/a": BOX, "/f/b": QUAD, "/f/p": TRI, "/f/q": TRI},
               purposes={"/f/a": "render", "/f/p": "proxy", "/f/q": "proxy"})


def test_duplicated_part_in_an_older_import(h=None):
    """A part duplicated (Ctrl+D) inside an older import: the proxy parts come once, switching again adds nothing."""
    folder = tempfile.mkdtemp()
    try:
        c = core()
        top = nets.imported(c, _four(folder), lambda b: b)
        c.step()
        _make_older(c, top)
        o = next(c.objects[i] for i in c.below(top) if c.objects[i].settings.get("prim") == "/f/b")
        c.write(c.new_id(), kind="mesh", name="b copy", parent=o.parent, transform=o.transform, geo=o.geo,
                settings=dict(o.settings))
        c.step()
        counts = _counts(c)
        assert counts == [2, 2, 2] and not refresh.unknown_purposes(c, ""), (counts, refresh._older(c, ""))
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_foreign_objects_in_an_older_import(h=None):
    """A group and a stroke of the artist inside an older import's null: the import stays one."""
    folder = tempfile.mkdtemp()
    try:
        c = core()
        top = nets.imported(c, _four(folder), lambda b: b)
        c.step()
        _make_older(c, top)
        group = next(c.objects[i].parent for i in c.below(top) if c.objects[i].kind == "mesh")  # (the null of /f)
        for where in (top, group):
            c.write(c.new_id(), kind="null", name="mine", parent=where, settings={"kind": "null"})
            c.write(c.new_id(), kind="lines", name="stroke", parent=where)
            oid = nets.imported(c, put(os.path.join(folder, f"other{where}.usda"), {"/o": BOX}), lambda b: b)
            c.write(oid, parent=where)
        c.step()
        counts = _counts(c)
        assert counts == [2, 2, 2] and not refresh.unknown_purposes(c, ""), (counts, refresh._older(c, ""))
        assert len(_proxies(c, top)) == 2
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_two_older_imports_under_one_group(h=None):
    """Two older imports of one file in a group of the artist: two imports, each gets its proxy parts once."""
    folder = tempfile.mkdtemp()
    try:
        path = _four(folder)
        c = core()
        one = nets.imported(c, path, lambda b: b + "1")
        two = nets.imported(c, path, lambda b: b + "2")
        group = c.new_id()
        c.write(group, kind="null", name="farmyard", settings={"kind": "null"})
        c.write(one, parent=group)
        c.write(two, parent=group)
        c.step()
        _make_older(c, one)
        _make_older(c, two)
        counts = _counts(c)
        assert counts == [4, 4, 4] and _proxies(c, one) == ["/f/p", "/f/q"] == _proxies(c, two), \
            (counts, _proxies(c, one), _proxies(c, two))
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)
