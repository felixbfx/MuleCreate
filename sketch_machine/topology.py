"""Do two lines lie on top of each other (same_shape)? – the cleanup finds lines drawn twice with it
(core/cleanup.py: same shape, in either direction, with any number of points)."""
import numpy as np


def _sample(points, n=9):
    seg = np.linalg.norm(np.diff(points, axis=0), axis=1)
    arc = np.concatenate([[0.0], np.cumsum(seg)])
    if arc[-1] <= 0:
        return points[[0]]
    t = np.linspace(0, arc[-1], n)
    return np.stack([np.interp(t, arc, points[:, j]) for j in range(points.shape[1])], axis=1)


def _dist_to_polyline(pts, poly):
    a, b = poly[:-1], poly[1:]
    ab = b - a
    t = np.clip(np.einsum("pmj,mj->pm", pts[:, None] - a[None], ab) / np.maximum((ab * ab).sum(1), 1e-18)[None], 0, 1)
    return np.linalg.norm(a[None] + t[..., None] * ab[None] - pts[:, None], axis=2).min(axis=1)


def same_shape(a, b, tol):
    """Do two lines (in either direction) practically lie on top of each other?"""
    if len(a.points) < 2 or len(b.points) < 2:
        return False
    return (_dist_to_polyline(_sample(a.points), b.points).max() <= tol
            and _dist_to_polyline(_sample(b.points), a.points).max() <= tol)

