"""Sketch Brief: hierarchy and generators – nulls (H#), mirror plane, array matrices, USD xforms."""
import json
import os
import tempfile

import numpy as np

from tests import core_build as ka
from tests.harness import H, line
from sketch_machine import brief


def test_brief_describes_generators(h: H):
    from sketch_machine.core import hierarchy
    sc = h.sc
    core = sc.core
    st = ka.object(h)
    ka.line(h, st, line([0.2, 0, 0], [1, 0, 0], 5))
    path = ka.line(h, ka.object(h), line([0, 0, 0], [0, 0, 4], 9))
    ka.done(h)
    h.edit_mode("edge")
    h.v.set_selection([st])
    sym = ka.CoreNull(h, h.v.create_null("symmetry"))
    h.v.set_selection([sym.id])
    arr = ka.CoreNull(h, h.v.create_null("array"))
    arr.params.update(mode="line", count=3, path=path, rand_rot=0.2, seed=3)
    outer = ka.CoreNull(h, ka.null(h, "Outer"))
    hierarchy.reparented(core, [arr.id], outer.id)
    ka.done(h)
    folder = tempfile.mkdtemp()
    written = brief.export(sc, h.v, folder, "test")
    data = json.load(open(os.path.join(folder, "brief.json"), encoding="utf-8"))
    here = {x["name"]: x for x in data["hierarchy"]}
    s, a, o = here[sym.name], here[arr.name], here[outer.name]
    assert s["kind"] == "symmetry" and s["parent"] == a["id"] and a["parent"] == o["id"] and o["parent"] is None
    assert s["mirror"]["normal_kept_side"] == [1.0, 0.0, 0.0]
    assert a["array"]["path"] is not None and len(a["array"]["copy_matrices"]) == a["array"]["copies_shown"] >= 2
    assert a["array"]["random"]["seed"] == 3
    obj = next(x for x in data["objects"] if x["name"] == core.objects[st].name)
    assert obj["parent"] == s["id"]
    md = open(os.path.join(folder, "brief.md"), encoding="utf-8").read()
    assert "## Components (hierarchy as in the outliner)" in md and "SYMMETRY" in md and "ARRAY" in md
    assert "scene.usd" in written and any(w.startswith("views") or "views" in w for w in written)
    from pxr import Usd
    stage = Usd.Stage.Open(os.path.join(folder, "scene.usd"))
    by_id = {p.GetAttribute("sketch:id").Get(): p for p in stage.Traverse() if p.HasAttribute("sketch:id")}
    prim = by_id[a["id"]]
    assert prim.GetTypeName() == "Xform" and prim.GetParent() == by_id[here[outer.name]["id"]],         "array as an xform in the null above it (hierarchy as in the outliner)"
    copies = prim.GetAttribute("sketch:copies").Get()
    assert len(copies) == a["array"]["copies_shown"]
    m = np.array(a["array"]["copy_matrices"][0])
    assert np.allclose(np.array(copies[0]).T, m, atol=1e-4), "USD matrix = brief matrix (USD: row vectors)"
    strokes = [p for p in stage.Traverse() if p.HasAttribute("sketch:id") and p.GetAttribute("sketch:id").Get() == obj["id"]]
    assert len(strokes) == 2 * (a["array"]["copies_shown"] + 1), "expanded: symmetry (2) × array (original + copies)"
    assert by_id[s["id"]].HasAttribute("sketch:mirror_normal")
