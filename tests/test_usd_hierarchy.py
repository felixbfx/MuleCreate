"""USD import as in Solaris: one mesh per mesh prim, one null per group – hide/show individually, saved with
prim path."""
import os
import shutil
import tempfile

import numpy as np

from tests.harness import H, Qt

USDA = '''#usda 1.0
(
    upAxis = "Y"
    metersPerUnit = 1
)
def Xform "Root"
{
    double3 xformOp:translate = (2, 0, 0)
    uniform token[] xformOpOrder = ["xformOp:translate"]
    def Xform "Wing"
    {
        double3 xformOp:translate = (0, 1, 0)
        uniform token[] xformOpOrder = ["xformOp:translate"]
        def Mesh "Plate"
        {
            int[] faceVertexCounts = [4]
            int[] faceVertexIndices = [0, 1, 2, 3]
            point3f[] points = [(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)]
        }
    }
    def Mesh "Body"
    {
        int[] faceVertexCounts = [3]
        int[] faceVertexIndices = [0, 1, 2]
        point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    }
    def Mesh "Hidden"
    {
        token visibility = "invisible"
        int[] faceVertexCounts = [3]
        int[] faceVertexIndices = [0, 1, 2]
        point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    }
    def Xform "Empty"
    {
    }
}
'''


def _usd():
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "part.usda")
    with open(path, "w", encoding="utf-8") as f:
        f.write(USDA)
    return folder, path


def _tree(h):
    """{name: core object} of the nulls and meshes."""
    return {o.name: o for o in h.sc.core.objects.values() if o.kind in ("null", "mesh")}


def _over(core, o):
    out = []
    while o.parent is not None:
        o = core.objects[o.parent]
        out.append(o.name)
    return out


def test_usd_import_builds_the_hierarchy(h: H):
    """On the core (core/nets.py): per mesh prim one mesh object with a reference to file and prim, per group a null at
    its location, above them a null for the file; the net is the mesh's block (Geo.net – never in the scene file)."""
    from sketch_machine.core import file, read
    folder, path = _usd()
    h.new_scene()
    top = h.v.import_mesh(path)
    core = h.sc.core
    assert core.objects[top].kind == "null" and core.objects[top].name == "part"
    names = _tree(h)
    assert set(names) == {"part", "Root", "Wing", "Plate", "Body"}, sorted(names)  # without the invisible one, empty group
    plate, body = names["Plate"], names["Body"]
    assert plate.kind == "mesh" and plate.settings["prim"] == "/Root/Wing/Plate"
    assert _over(core, plate) == ["Wing", "Root", "part"]
    assert _over(core, body)[0] == "Root"
    assert np.allclose(names["Wing"].transform.t, [2, 1, 0]), "null at the position of the prim"
    geo = read.mesh_net(plate)
    assert np.allclose(geo.bbox[0], [2, 1, 0]), "geometry in world space (group transforms included)"
    assert len(geo.edges) == 4, "wireframe: the quad, no diagonal"
    h.v.set_hidden(names["Wing"].id, True)
    assert read.is_hidden(core, core.objects[plate.id]) and not read.is_hidden(core, core.objects[body.id]),         "the null's eye applies to everything below it"
    h.v.set_hidden(names["Wing"].id, False)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    h.key(Qt.Key_Z, Qt.ControlModifier)
    assert not _tree(h), "import is one undo step"
    h.key(Qt.Key_Y, Qt.ControlModifier)
    # save/load: every mesh loads its prim again
    scene_path = os.path.join(folder, "scene.mule")
    h.save(scene_path)
    again = file.open_scene(scene_path)[0]
    meshes = {m.name: m for m in again.core.objects.values() if m.kind == "mesh"}
    assert meshes["Plate"].settings["prim"] == "/Root/Wing/Plate"
    assert read.mesh_net(meshes["Plate"]).triangle_count == 2
    assert read.mesh_net(meshes["Body"]).triangle_count == 1 and not again.warnings
    assert _over(again.core, meshes["Plate"]) == ["Wing", "Root", "part"]
    # file gone: one warning for the file, not one per mesh
    shutil.move(path, path + ".gone")
    missing = file.open_scene(scene_path)[0]
    assert all(read.mesh_missing(m) for m in missing.core.objects.values() if m.kind == "mesh")
    assert len(missing.warnings) == 1, missing.warnings


def test_import_hierarchy_is_in_the_outliner_under_import(h: H):
    """The groups of an imported file are under "Import" (like single meshes), not under "Groups";
    a null with its own lines stays a group."""
    from tests import core_build as ka
    _, path = _usd()
    h.new_scene()
    top = h.v.import_mesh(path)
    ka.null(h, "Null 1")
    ka.done(h)
    h.pump(0.05)
    out = h.w.outliner
    out.rebuild()
    names = lambda root: [root.child(i).text(0) for i in range(root.childCount())]
    assert out.meshes_root.text(0) == "Import"
    name = h.sc.core.objects[top].name
    assert name in names(out.meshes_root) and name not in names(out.groups_root)
    assert names(out.groups_root) == ["Null 1"], names(out.groups_root)


def test_usd_with_one_mesh_stays_one_object(h: H):
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "single.usda")
    with open(path, "w", encoding="utf-8") as f:
        f.write(USDA.split('    def Mesh "Body"')[0] + "}\n")
    h.new_scene()
    oid = h.v.import_mesh(path)
    core = h.sc.core
    assert core.objects[oid].kind == "mesh" and core.objects[oid].settings.get("prim") is None
    assert not [o for o in core.objects.values() if o.kind == "null"]
