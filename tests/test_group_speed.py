"""Rotating/scaling a group quickly: rigid motions reuse normals (rotated along) and bindings instead of recomputing
them – the result must be the same as recomputed."""
import numpy as np

from tests.harness import H
from tests.test_material import _square
from sketch_machine.camera import rot_axis
from sketch_machine.renderer import _corner_normals, _rigid_rotation


def test_rigid_motion_detected_otherwise_not(h: H):
    rng = np.random.default_rng(1)
    P = rng.random((300, 3)) * 50
    R = rot_axis(np.array([1.0, 2.0, 0.5]) / np.linalg.norm([1.0, 2.0, 0.5]), 0.7)
    assert np.allclose(_rigid_rotation(P, (P @ R.T) * 1.3 + 4), R)
    flat = P * np.array([1, 0, 1])
    assert np.allclose(_rigid_rotation(flat, flat @ R.T), R), "planar shape"
    assert _rigid_rotation(P, P * np.array([-1, 1, 1])) is None, "mirrored"
    assert _rigid_rotation(P, P * np.array([1, 2, 1])) is None, "scaled non-uniformly"
    Q = P @ R.T
    Q[17] += 0.01
    assert _rigid_rotation(P, Q) is None, "one point deformed"


def test_rotated_normals_equal_recomputed(h: H):
    h.new_scene()
    _oid, fid = _square(h, y=0.0, x0=-1.0, size=2.0)
    h.grab()
    rend = h.v.renderer
    from sketch_machine.core import read
    o, fl = read.find(h.sc.core, fid)
    verts, tris = (np.array(x) for x in read.net_world(o, fl)[:2])
    verts[:, 1] += 0.2 * verts[:, 0] ** 2 + 0.1 * verts[:, 2]  # curved: normals differ
    rend._corner_data(verts, tris, {}, sid=999)
    R = rot_axis(np.array([0.0, 1.0, 0.0]), 0.9) @ rot_axis(np.array([1.0, 0.0, 0.0]), 0.4)
    moved = (verts - 1.0) @ R.T * 2.0 + 5.0
    corner, _calm = rend._corner_data(moved, tris, {}, sid=999)
    fresh = _corner_normals(moved, tris)[0].reshape(-1, 3)
    assert np.allclose(corner, fresh, atol=1e-6)
