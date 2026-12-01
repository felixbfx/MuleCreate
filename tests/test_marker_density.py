"""Point marks in edit mode shrink when they are dense in the image (artist 12.11.: zoomed out they clumped into
black blotches over the object)."""
import numpy as np

from tests import core_build as ka
from tests.harness import H


class _St:
    def __init__(self, h, oid):
        self.id, self._h = oid, h

    def points(self):
        return np.vstack(ka.world(self._h, self.id))


def _grid(h: H, n=14):
    h.new_scene()
    st = ka.object(h)
    for i in range(n):
        ka.line(h, st, np.linspace([0.0, 0.0, 0.1 * i], [1.0, 0.0, 0.1 * i], 4))
    ka.done(h)
    return _St(h, st)


def test_marks_full_size_when_near_and_smaller_when_far(h: H):
    st = _grid(h)
    v = h.v
    pts = st.points()
    h.edit_mode("point")
    v.selection = [st.id]
    v._changed()
    h.frame(pts, back=(0.0, 1.0, 0.05), margin=1.3)
    shared, free, rest = v._net_marks()
    all_items = shared + free + rest
    assert len(all_items) >= 20, "precondition of the test: points are shown"
    near = v._mark_crowd(all_items)
    assert near == 1.0, f"zoomed in close, the marks have their full size ({near:.2f})"
    h.frame(pts, back=(0.0, 1.0, 0.05), margin=60)
    far = v._mark_crowd(all_items)
    assert v.MARK_CROWD_MIN <= far < 0.6, f"zoomed far out, the marks shrink clearly ({far:.2f})"
    h.frame(pts, back=(0.0, 1.0, 0.05), margin=8)
    middle = v._mark_crowd(all_items)
    assert far <= middle <= near, f"in between, the size lies in between ({far:.2f} ≤ {middle:.2f} ≤ {near:.2f})"
    h.grab()  # draws with shrunken marks, without error


def test_few_points_always_stay_full_size(h: H):
    st = _grid(h, 1)
    h.edit_mode("point")
    h.v.selection = [st.id]
    h.v._changed()
    h.frame(st.points(), margin=80)
    shared, free, rest = h.v._net_marks()
    assert h.v._mark_crowd(shared + free + rest) == 1.0, "a single line: its two points stay large"
