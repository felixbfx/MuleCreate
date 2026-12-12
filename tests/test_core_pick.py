"""Selection in the undo history (core.pick): its own light entry between the scene steps; the scene is not written.
Without a window."""
from sketch_machine.core import history
from sketch_machine.core.model import Scene

LEVEL = "core"


def _scene():
    sc = Scene()
    sc.oid = sc.new_id()
    sc.write(sc.oid, name="a")
    sc.step()
    return sc


def test_pick_is_an_entry_and_does_not_write_the_scene(h=None):
    sc = _scene()
    rev = sc.rev
    sc.pick("A", "B")
    assert sc.rev == rev and len(sc._undo) == 2
    assert sc.undo() and sc.restored == "A" and sc.rev == rev
    assert sc.redo() and sc.restored == "B"
    assert sc.oid in sc.objects, "undo of a pick leaves the scene alone"


def test_order_between_scene_steps(h=None):
    sc = _scene()
    sc.pick("A", "B")
    sc.write(sc.oid, name="b")
    sc.step()
    sc.undo()
    assert sc.restored is None and sc.objects[sc.oid].name == "a"
    sc.undo()
    assert sc.restored == "A"


class _Clock:
    """Fake clock: t advances by hand."""
    def __init__(self):
        self.t = 100.0
        self._old = history.clock
        history.clock = lambda: self.t

    def __enter__(self):
        return self

    def __exit__(self, *a):
        history.clock = self._old


def test_picks_apart_in_time_stay_separate(h=None):
    sc = _scene()
    n = len(sc._undo)
    with _Clock() as c:
        sc.pick("A", "B")
        c.t += 1.0
        sc.pick("B", "C")
        c.t += 1.0
        sc.pick("C", "D")
    assert len(sc._undo) == n + 3
    sc.undo()
    assert sc.restored == "C"
    sc.undo()
    assert sc.restored == "B"


def test_consecutive_picks_merge(h=None):
    sc = _scene()
    n = len(sc._undo)
    for a, b in (("A", "B"), ("B", "C"), ("C", "D")):
        sc.pick(a, b)
    assert len(sc._undo) == n + 1
    sc.undo()
    assert sc.restored == "A"
    sc.redo()
    assert sc.restored == "D"
    sc.pick("D", "E")
    sc.pick("E", "D")
    assert len(sc._undo) == n + 1 and sc._undo[-1].after == "D"


def test_picks_do_not_merge_over_a_scene_step(h=None):
    sc = _scene()
    sc.pick("A", "B")
    sc.write(sc.oid, name="b")
    sc.step()
    sc.pick("B", "C")
    assert len(sc._undo) == 4


def test_back_to_start_leaves_no_entry(h=None):
    sc = _scene()
    n = len(sc._undo)
    sc.pick("A", "B")
    sc.pick("B", "A")
    assert len(sc._undo) == n


def test_no_pick_in_an_open_step(h=None):
    sc = _scene()
    n = len(sc._undo)
    sc.write(sc.oid, name="drag")
    assert sc.open
    sc.pick("A", "B")
    assert len(sc._undo) == n


def test_redo_survives_a_pick(h=None):
    sc = _scene()
    sc.write(sc.oid, name="b")
    sc.step()
    sc.undo()
    assert sc._redo
    sc.pick("A", "B")
    assert sc._redo, "a selection does not discard what was undone"
    sc.undo()  # takes back the pick
    assert sc.restored == "A"
    assert sc.redo() and sc.redo()  # the pick again, then the scene step
    assert sc.objects[sc.oid].name == "b"


def test_drop_picks_for_an_own_step(h=None):
    sc = _scene()
    sc.write(sc.oid, name="b")
    sc.step()
    sc.pick("A", "B")
    sc.undo(picks=False)
    assert sc.restored is None and sc.objects[sc.oid].name == "a"


def test_ray_preparation_of_a_big_mesh_is_exact_and_uses_its_known_box(h=None):
    """Harbour 05.12.: the first pick took 3.5 s – every mesh's points looked at again for a box the mesh already knew,
    and the triangles prepared through an (M, 3, 3) table. Same result, from the known box and three flat tables."""
    import numpy as np
    from sketch_machine.core import selection
    from sketch_machine.geometry import Geometry
    rng = np.random.default_rng(3)
    v = rng.normal(size=(500, 3)) * 10
    f = rng.integers(0, 500, size=(1000, 3))
    t = selection.Triangles(v, f)
    corners = v[f]
    start = np.arange(0, len(f), selection.BLOCK)
    assert np.array_equal(t.v0, corners[:, 0]) and np.array_equal(t.e2, corners[:, 2] - corners[:, 0])
    assert np.array_equal(t.lo, np.minimum.reduceat(corners.min(axis=1), start, axis=0))
    assert np.array_equal(t.hi, np.maximum.reduceat(corners.max(axis=1), start, axis=0))
    g = Geometry(v, f)

    class _Mesh:
        geo = type("G", (), {"net": g})()
    assert selection._known_box(_Mesh(), g.vertices) is g.bbox, "a mesh's own points: its box"
    assert selection._known_box(_Mesh(), g.vertices.copy()) is None, "other points: looked at"
