"""Transform per object and file: a line object has a transform, its point table is relative to it. The file holds the
transform, the points relative to the object and each point once per object, binary as number blocks or as text version.
(Moving, undo and the round trip of the transform are checked by the core tests test_core_transform and test_core without a window.)"""
import json
import os
import tempfile

import numpy as np

from sketch_machine import scenefile
from sketch_machine.core import file, read, model
from tests import core_build as ka
from tests.harness import H, line


def _rot(axis, angle):
    axis = np.asarray(axis, float) / np.linalg.norm(axis)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * k @ k


def _object(h, n=4, name=None):
    """Line object with n lines and a fifth that joins at the end of the first (a shared point)."""
    oid = ka.object(h, name=name)
    for k in range(n):
        ka.line(h, oid, line([0.0, 0.2 * k, 0.0], [1.0, 0.2 * k, 0.5 + 0.1 * k], 7))
    ka.line(h, oid, line([1.0, 0.0, 0.5], [2.0, 1.0, 1.0], 5))
    ka.done(h)
    return oid


def _roundtrip(h, name):
    path = os.path.join(tempfile.mkdtemp(prefix="mule_lage_"), name)
    h.save(path)
    return path, file.open_scene(path)[0].core


def test_file_holds_transform_and_each_point_once(h: H):
    oid = _object(h, name="Turm")
    core = h.sc.core
    core.write(oid, transform=core.objects[oid].transform.then(_rot([0, 1, 0], 0.6), np.array([2.0, 1.0, -3.0])))
    ka.done(h)
    o = core.objects[oid]
    world = ka.world(h, oid)
    total = sum(len(p) for p in world)
    assert len(o.geo.P) == total - 1, "the shared point is one row"
    path, new = _roundtrip(h, "szene.mule")
    assert scenefile.is_binary(path), "default is the binary file"
    lo = new.objects[oid]
    assert lo.name == "Turm" and np.array_equal(lo.transform.a, o.transform.a) and np.array_equal(lo.transform.t, o.transform.t)
    assert np.array_equal(lo.geo.P, o.geo.P), "points relative to the object not bit-identical after loading"
    w = lo.world()
    for ln, p in zip(lo.geo.lines, world):
        assert np.allclose(w[ln.idx], p, atol=1e-12), "not at the same location after loading"
    assert lo.geo.lines[0].idx[-1] == lo.geo.lines[4].idx[0], "shared point separated after loading"
    # derselbe Stand als Textfassung
    tpath, t_new = _roundtrip(h, "szene.mulea")
    assert not scenefile.is_binary(tpath)
    with open(tpath, encoding="utf-8") as f:
        text = json.load(f)
    assert text["format"] == model.FORMAT and text["version"] == model.VERSION
    tw = t_new.objects[oid].world()
    for ln, p in zip(t_new.objects[oid].geo.lines, world):
        assert np.allclose(tw[ln.idx], p, atol=1e-12)


def test_save_in_background(h: H):
    from sketch_machine import backup
    sc = h.sc
    _object(h)
    sc.dirty = True
    folder = tempfile.mkdtemp(prefix="mule_backup_")
    path = os.path.join(folder, "szene.mule")
    done = []
    backup.write_async(sc, path, None, None, lambda target, digest: done.append((target, digest)))
    scenefile.WRITER.wait()
    assert done and done[0][0] and os.path.isfile(done[0][0]) and scenefile.is_binary(done[0][0])
    core = file.open_scene(done[0][0])[0].core
    assert len(read.line_objects(core)) == len(read.line_objects(sc.core)) == 1
    again = []
    backup.write_async(sc, path, None, done[0][1], lambda target, digest: again.append((target, digest)))
    scenefile.WRITER.wait()
    assert again and again[0][0] is None and again[0][1] == done[0][1], "unchanged scene was saved once more"
