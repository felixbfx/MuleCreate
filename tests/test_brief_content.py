"""Sketch Brief: only what is visible, overall dimensions with meshes, note anchors hit objects, one view per note."""
import json
import os
import tempfile

import numpy as np

from tests import core_build as ka
from tests.harness import H, line
from sketch_machine import brief
from sketch_machine.geometry import Geometry
from sketch_machine.core import read, notes


def _box(lo, hi):
    """Box as a triangle net (corners lo..hi)."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    v = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    f = np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))], np.int32)
    return Geometry(v, f)


def _obj_file(geo, name):
    """A net as an OBJ file (a mesh in the core refers to its file, core/nets.py) -> path."""
    folder = tempfile.mkdtemp(prefix="mule_brief_")
    path = os.path.join(folder, name + ".obj")
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(f"v {x} {y} {z}\n" for x, y, z in geo.vertices)
        f.writelines(f"f {a + 1} {b + 1} {c + 1}\n" for a, b, c in geo.faces)
    return path


def _scene(h: H):
    """A line, a hidden line object, a mesh in a null, a hidden mesh, a note pointing at the mesh -> session."""
    h.new_scene()
    a = ka.object(h, parent=None)
    ka.line(h, a, line([0, 0, 0], [1, 0, 0], 5))
    hidden = ka.object(h, parent=None)
    ka.line(h, hidden, line([0, 0, 50], [1, 0, 50], 5))
    ka.done(h)
    core = h.sc.core
    core.write(hidden, visible=False)
    group = ka.null(h, "Wing")
    ka.done(h)
    wing = h.v.import_mesh(_obj_file(_box([2, 0, 0], [20, 0.5, 2]), "Wing_L"))
    gone = h.v.import_mesh(_obj_file(_box([0, 0, -80], [1, 1, -79]), "Old"))
    core.write(wing, parent=group)
    core.write(gone, visible=False)
    notes.created(core, "Wing", np.array([10.0, 5.0, 1.0]), anchors=[notes.anchor([11.0, 0.5, 1.0])])
    ka.done(h)
    return h.sc


def test_brief_only_visible_and_dimensions_with_meshes(h: H):
    sc = _scene(h)
    folder = tempfile.mkdtemp()
    files = brief.export(sc, h.v, folder, "test")
    data = json.load(open(os.path.join(folder, "brief.json"), encoding="utf-8"))
    md = open(os.path.join(folder, "brief.md"), encoding="utf-8").read()
    assert len(data["lines"]) == 1 and len(data["objects"]) == 1, "hidden stroke object is missing from the brief"
    assert [m["name"] for m in data["meshes"]] == ["Wing_L"], "hidden mesh is missing from the brief"
    size = data["bounds"]["size"]
    assert abs(size[0] - 20) < 1e-6 and abs(size[2] - 2) < 1e-6, f"dimensions with mesh, without hidden ones: {size}"
    target = data["notes"][0]["anchors"][0]["target"]
    assert target["id"] == "M1" and target["kind"] == "mesh" and "Wing" in target["path"], target
    assert "mesh **M1** `Wing_L` (in H1 Wing)" in md
    assert "views/note_N1_1.png" in files and os.path.isfile(os.path.join(folder, "views", "note_N1_1.png"))
    assert "picture `views/note_N1_1.png`" in md, "one picture per leader line, named in the brief"
    assert "lines are the design" not in md and "`project.md`" in md
    assert "It is a prompt" in open(os.path.join(folder, "project.md"), encoding="utf-8").read()
    from pxr import Usd, UsdGeom
    stage = Usd.Stage.Open(os.path.join(folder, "scene.usd"))
    assert sum(p.IsA(UsdGeom.BasisCurves) and p.GetName().startswith("L") for p in stage.Traverse()) == 1, \
        "USD without hidden lines"


def test_brief_anchor_without_object_and_paint_on_surface(h: H):
    sc = _scene(h)
    core = sc.core
    ka.anchor_added(sc, read.notes(sc)[0].id, [0.0, 30.0, 0.0])
    data = brief.analyse(sc)
    assert "target" not in data["notes"][0]["anchors"][1], "point in empty space hits nothing"
    mesh = ka.kinds(h, "mesh")[0]
    ka.paint_stroke(h, ka.object(h), line([3, 0.6, 0.5], [5, 0.6, 0.5], 5), plane=mesh)
    ka.done(h)
    data = brief.analyse(sc)
    painted = [l for l in data["lines"] if l.get("paint")]
    assert painted and painted[0]["on"] == "M1", "paint names the mesh it lies on"
    core.write(mesh, visible=False)
    ka.done(h)
    assert not any(l.get("paint") for l in brief.analyse(sc)["lines"]), "paint on a hidden mesh is missing"


def test_brief_names_open_points(h: H):
    """What the tool itself recognizes as open is at the top of the brief: missing picture, section without text, note without
    leader line, leader line into empty space – instead of silently leaving it out."""
    sc = _scene(h)
    nid = read.notes(sc)[0].id
    ka.anchor_added(sc, nid, [0.0, 30.0, 0.0])
    notes.set_values(sc.core, nid, board={"items": [{"kind": "image", "x": 0, "y": 0, "scale": 1.0, "file": "lost.jpg"}]})
    notes.created(sc.core, "General", np.array([0.0, 5.0, 0.0]))
    ka.done(h)
    folder = tempfile.mkdtemp()
    brief.export(sc, h.v, folder, "open")
    md = open(os.path.join(folder, "brief.md"), encoding="utf-8").read()
    block = md[md.index("## Open points the tool noticed"):md.index("## Views")]
    assert "N1 Wing: 1 picture(s) missing" in block and "lost.jpg" in block, block
    assert "N1 Wing: section(s) 1 have no text" in block, block
    assert "N1 Wing: arrow(s) 2 end in empty space" in block, block
    assert "N2 General: points at nothing" in block, block
    assert "MISSING in the scene file" in md
    # reading aid and workflow (findings from the glider project) are in every brief
    assert "**How to read the sketch:**" in md and "is the starting point" in md
    # build brief: the way of working (checker, report) is in the package, no longer in the brief
    # build brief: what binds is in the recipe's files (Mule Default: CONTRACT.md), no longer in the brief
    assert "## How to work with the artist" not in md and "`CONTRACT.md`" in md
    assert "The seven commitments" in open(os.path.join(folder, "CONTRACT.md"), encoding="utf-8").read()


def test_line_connections_tiny_and_axes(h: H):
    """Line table: connections via shared points ("joins"), tiny lines only counted, ∥ only up to a good 1°."""
    h.load("tests/scenes/topology.mule")
    sc = h.sc
    oid = ka.object(h)
    ka.line(h, oid, line([50, 0, 0], [50.0004, 0, 0], 3), connect=False)  # tiny
    ka.line(h, oid, line([60, 0, 0], [61, np.tan(np.radians(3)), 0], 5), connect=False)  # 3° slanted: not ∥X
    ka.line(h, oid, line([70, 0, 0], [71, np.tan(np.radians(0.5)), 0], 5), connect=False)  # 0.5°: ∥X
    ka.done(h)
    data = brief.analyse(sc)
    joined = [l for l in data["lines"] if l.get("joins")]
    assert joined, "topology scene: lines share points"
    a = joined[0]
    b = next(l for l in data["lines"] if l["id"] == a["joins"][0])
    assert a["id"] in b.get("joins", []), "connection in both directions"
    tail = data["lines"][-3:]
    assert tail[0].get("tiny") and "axis" not in tail[1] and tail[2].get("axis") == "X", tail
    folder = tempfile.mkdtemp()
    brief.write_markdown({**data, "_size": data["_size"]}, [], os.path.join(folder, "b.md"), "t")
    md = open(os.path.join(folder, "b.md"), encoding="utf-8").read()
    rows = [r.split(" | ")[0] for r in md.splitlines() if " | " in r]
    assert f"joins {', '.join(a['joins'])}" in md, "connections in the table"
    assert tail[0]["id"] not in rows and tail[1]["id"] in rows, "tiny line not in the table"
    assert "tiny lines left out" in md and tail[0]["id"] in md.split("tiny lines left out")[1]


def test_frame_includes_the_copies_of_generators(h: H):
    """Felix 30.11.: the frame of an object includes its generator copies (read.with_copies) – ONE rule for
    brief (dimensions, views, focus) and aim camera. One half under a symmetry: the brief's front view
    covers both halves, not only the built one."""
    from tests import core_build as ka
    from tests.harness import line
    from sketch_machine import brief
    from sketch_machine.core import hierarchy
    h.new_scene()
    oid = ka.object(h, "Half")
    ka.line(h, oid, line([0.5, 0, 0], [2.0, 1.0, 0], 6))
    ka.line(h, oid, line([2.0, 1.0, 0], [1.0, 2.0, 0.5], 6))
    sym = ka.null(h, "Symmetry", kind="symmetry")
    hierarchy.reparented(h.sc.core, [oid], sym)
    ka.done(h)
    data = brief.analyse(h.sc)
    lo, hi = np.array(data["bounds"]["min"]), np.array(data["bounds"]["max"])
    copies = [ops for _k, ops in read.copies(h.sc.core)[oid]]
    assert len(copies) == 2, "original and mirror image"
    assert lo[0] < -1.9 and hi[0] > 1.9, f"both halves in the frame: {lo} {hi}"
    obj = next(o for o in data["objects"] if o["name"] == "Half")
    assert obj["bounds"]["min"][0] < -1.9, "also the object's frame"
    data = brief.analyse(h.sc, focus=[oid])
    assert data["focus"]["bounds"]["min"][0] < -1.9, "also the focus"
    lo, hi = h.v._extent(h.sc.core.objects[oid])
    assert lo[0] < -1.9 and hi[0] > 1.9, "aim camera takes the copy along"


def test_degenerate_triangles_do_not_catch_anchors(h: H):
    """A mesh with triangles without area (common in imported props) must not lie at distance 0 from every point:
    in the harbour such a mesh came first and took every note anchor within reach."""
    v = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0], [0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    assert abs(brief._tri_dist(np.array([500.0, 300.0, 0.0]), v, np.array([[0, 1, 2]])) - np.hypot(498, 300)) < 1e-6, \
        "a flat triangle counts by its edges"
    assert abs(brief._tri_dist(np.array([0.2, 0.2, 5.0]), v, np.array([[3, 4, 5]])) - 5.0) < 1e-9, "normal triangle"
