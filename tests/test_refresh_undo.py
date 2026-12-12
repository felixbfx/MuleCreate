"""Undo and file geometry (history._swap): the triangles of an imported mesh belong to its file, not to the undo
history - undo/redo of a step after Load Latest keeps the geometry read last; a step that changed where the mesh
comes from (path, prim, purpose) or a deletion brings back the old geometry with it. Without the window."""
import os
import shutil
import tempfile

from sketch_machine import geometry, refresh
from sketch_machine.core import model, nets
from tests.test_refresh_stamp import BOX, QUAD, TRI, core, put, tris

LEVEL = "core"


def _one(folder):
    path = put(os.path.join(folder, "a.usda"), {"/a": BOX})
    c = core()
    oid = nets.imported(c, path, lambda b: b)
    c.step()
    return c, oid, path


def test_undo_and_redo_after_load_latest_keep_the_new_geometry(h=None):
    folder = tempfile.mkdtemp()
    try:
        c, oid, path = _one(folder)
        c.write(oid, name="renamed")
        c.step()
        put(path, {"/a": TRI})
        assert refresh.reload(c, "")[0] == 1 and tris(c, oid) == 1
        assert c.undo() and c.objects[oid].name == "a", c.objects[oid].name
        assert tris(c, oid) == 1, ("undo brought back the old file geometry", tris(c, oid))
        assert c.redo() and c.objects[oid].name == "renamed"
        assert tris(c, oid) == 1, ("redo", tris(c, oid))
        assert refresh.changed(c, "") == []
        c.undo()
        c.undo()  # (the import itself: the mesh goes)
        assert oid not in c.objects
        c.redo()
        assert tris(c, oid) == 1, ("redo of the import: as it was when it went", tris(c, oid))
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)


def test_undo_of_a_source_change_or_a_deletion_brings_the_old_geometry(h=None):
    folder = tempfile.mkdtemp()
    try:
        c, oid, path = _one(folder)
        other = put(os.path.join(folder, "b.usda"), {"/b": QUAD})
        old = c.objects[oid].geo.net
        st = c.objects[oid].settings
        c.write(oid, geo=model.Geo(net=geometry.load(other)), settings={**st, "path": other.replace("\\", "/")})
        c.step()
        assert tris(c, oid) == 2
        c.undo()
        assert c.objects[oid].geo.net is old, ("undo of a path change", tris(c, oid))
        c.redo()
        assert tris(c, oid) == 2
        c.undo()
        c.write(oid, geo=model.Geo(net=geometry.load(path, None, "proxy")), settings={**st, "purpose": "proxy"})
        c.step()
        c.undo()
        assert c.objects[oid].geo.net is old and "purpose" not in c.objects[oid].settings, "undo of a purpose change"
        c.remove(oid)
        c.step()
        c.undo()
        assert c.objects[oid].geo.net is old, "undo of a deletion"
    finally:
        geometry._STAGES.clear()
        shutil.rmtree(folder, ignore_errors=True)
