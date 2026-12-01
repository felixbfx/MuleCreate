"""What a gizmo drag must not cost (artist's recording of 12.11.: 300-650 ms per frame, Ctrl+Z 1.8-2.5 s): the shadow
ribbons of all strokes are built in one go - with the same result as line by line. (That uninvolved surfaces do not
count as changed after a drag was a test of the old scene model; on the core a drag writes only the transform -
tests/test_core_transform.py.)"""
import numpy as np

from sketch_machine import renderer

LEVEL = "core"


def _ribbons_single(lines, sun, min_w, r):
    """The computation line by line (version up to v0.99.198) as a comparison."""
    sun = np.asarray(sun, float)
    tris = []
    for pts, w in lines:
        hw = np.maximum(np.broadcast_to(np.asarray(w, float), (len(pts),)), min_w) * 0.5
        pts = pts - sun * hw[:, None]
        a, b = pts[:-1], pts[1:]
        t = b - a
        t = t / np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-12)
        a, b = a - t * hw[:-1, None], b + t * hw[1:, None]
        side = np.cross(t, sun)
        ln = np.linalg.norm(side, axis=1, keepdims=True)
        side = np.where(ln > 1e-9, side / np.maximum(ln, 1e-12), r)
        sa, sb = side * hw[:-1, None], side * hw[1:, None]
        q = [a - sa, a + sa, b + sb, b - sb]
        tris.append(np.stack([q[0], q[1], q[2], q[0], q[2], q[3]], axis=1).reshape(-1, 3))
    return np.vstack(tris).astype("f4")


def test_shadow_ribbons_in_one_go_like_individually(h=None):
    rng = np.random.default_rng(7)
    lines = [(rng.random((n, 3)) * 20, rng.random(n) * 0.4 if n % 2 else 0.07) for n in (2, 3, 11, 2, 60, 5, 8)]
    lines.append((np.array([[0, 0, 0], [0, 0, 0], [1, 0, 0]], float), 0.1))  # segment without length
    sun = np.array([0.3, 0.8, 0.5])
    sun /= np.linalg.norm(sun)
    across = np.array([1.0, 0.0, 0.0])
    all_items = renderer.shadow_ribbons(lines, sun, 0.02, across)
    assert np.array_equal(all_items, _ribbons_single(lines, sun, 0.02, across)), "shadow ribbons differ from the individual computation"
    with_short = lines[:2] + [(np.zeros((1, 3)), 0.1)] + lines[2:]  # a line made of one point casts no shadow
    assert np.array_equal(renderer.shadow_ribbons(with_short, sun, 0.02, across), all_items)
    assert renderer.shadow_ribbons([], sun, 0.02, across).shape == (0, 3)
