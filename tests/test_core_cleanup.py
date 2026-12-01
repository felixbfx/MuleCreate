"""Cleanup on the core (sketch_machine/core/cleanup.py) – without a window: close gaps, ends onto lines,
merge, join crossings, the menu (inserted points, straighten, tiny, duplicate). Distances apply
in the world (measured through the transform), moving happens in the object."""
import numpy as np

from sketch_machine.core import cleanup as af
from sketch_machine.core import draw as zn
from sketch_machine.core.model import ONE, Geo, Transform, with_line, row_from

LEVEL = "core"
ALL = lambda lid, k, p: True


def _straight(a, b, n=12):
    return np.linspace(np.asarray(a, float), np.asarray(b, float), n)


def test_gap_close_and_anchor(h=None):
    """Two ends closer than the range become one point (in the middle); if something already hangs on one, the
    loose one comes to it. An end outside the range is an anchor: it stays put, the selected one comes."""
    g = with_line(Geo(), 1, _straight([0, 0, 0], [1, 0, 0]))
    g = with_line(g, 2, _straight([1.02, 0, 0], [2, 0, 1]))
    g2, n = af.ends_welded(g, ONE, 0.05, ALL)
    g2.check(strict=True)
    assert n == 2 and row_from(g2, 1, 11) == row_from(g2, 2, 0), "the ends are not one point"
    assert np.allclose(g2.P[row_from(g2, 1, 11)], [1.01, 0, 0]), "not met in the middle"
    # only line 2 in range: line 1 is an anchor and stays where it is
    g3, _ = af.ends_welded(g, ONE, 0.05, lambda lid, k, p: lid == 2)
    assert np.allclose(g3.points(g3.line(1)), g.points(g.line(1))), "the anchor moved"
    assert np.allclose(g3.P[row_from(g3, 2, 0)], [1, 0, 0])
    # too far: nothing
    assert af.ends_welded(g, ONE, 0.01, ALL)[1] == 0
    # range in the world: the same object enlarged fivefold has a gap of 0.1 – 0.05 is no longer enough
    large = Transform(np.eye(3) * 5, np.zeros(3))
    assert af.ends_welded(g, large, 0.05, ALL)[1] == 0
    assert af.ends_welded(g, large, 0.2, ALL)[1] == 2  # (counted per moved end, as in the old program)


def test_end_on_line_and_merge(h=None):
    """A loose end near a line comes exactly onto it (T joint, the line stays whole and straight). Two lines
    that continue without a kink become one – with a kink not."""
    g = with_line(Geo(), 1, _straight([0, 0, 0], [4, 0, 0], 2))
    g = with_line(g, 2, _straight([2, 0, 1], [2, 0, 0.03], 10))
    g2, n = af.ends_on_lines(g, ONE, 0.05, ALL)
    g2.check(strict=True)
    assert n == 1 and row_from(g2, 2, 9) in g2.line(1).idx, "no shared point on the line"
    assert np.abs(g2.points(g2.line(1))[:, 1:]).max() == 0.0, "the line changed its shape"
    # merge: 1 -> 3 straight on, 1 -> 4 at a right angle
    straight = with_line(with_line(Geo(), 1, _straight([0, 0, 0], [1, 0, 0])), 3, _straight([1.001, 0, 0], [2, 0, 0]))
    g3, fl, n = af.merged(straight, (), ONE, 0.01, ALL, lambda p: 0.1, 15)
    g3.check(strict=True)
    assert n == 1 and [ln.id for ln in g3.lines] == [1] and len(g3.line(1).idx) == 23, "did not become one line"
    assert np.allclose(g3.points(g3.line(1))[[0, -1]], [[0, 0, 0], [2, 0, 0]])
    kink = with_line(with_line(Geo(), 1, _straight([0, 0, 0], [1, 0, 0])), 4, _straight([1.001, 0, 0], [1, 0, 1]))
    assert af.merged(kink, (), ONE, 0.01, ALL, lambda p: 0.1, 15)[2] == 0, "merged across a corner"
    # three ends at one spot: a node, do not merge
    three = with_line(straight, 5, _straight([1.0, 0, 0], [1, 0, -1]))
    assert af.merged(three, (), ONE, 0.01, ALL, lambda p: 0.1, 15)[2] == 0


def test_crossings_and_menu(h=None):
    """Crossings of existing lines get a shared point, a loose end snaps to a near point.
    Menu: dissolve inserted points, straighten almost straight, find tiny and duplicate."""
    g = with_line(Geo(), 1, _straight([0, 0, 0], [4, 0, 0], 30))
    g = with_line(g, 2, _straight([2, 0, -1], [2, 0, 1], 30))
    g = with_line(g, 3, _straight([4.003, 0, 0.001], [5, 0, 1], 10))
    g2, ends, cross = af.crossings_connected(g, [1, 2, 3], lambda p: (0.01, 0.01))
    g2.check(strict=True)
    assert cross == 1 and set(g2.line(1).idx) & set(g2.line(2).idx), "the crossing is no shared point"
    assert ends == 2 and row_from(g2, 3, 0) == row_from(g2, 1, len(g2.line(1).idx) - 1), "the loose end does not snap"
    assert zn.topology(g2)["shared"] == 2
    # inserted point in the middle of a straight line: dissolved; the corner of an angle stays
    straight = with_line(Geo(), 7, _straight([0, 0, 0], [2, 0, 0], 21), node=(0, 10, 20))
    angle = with_line(straight, 8, np.vstack([_straight([0, 0, 1], [1, 0, 1], 11)[:-1], _straight([1, 0, 1], [1, 0, 2], 11)]),
                       node=(0, 10, 20))
    g3, n = af.pasted_dissolved(angle, ONE, [7, 8])
    assert n == 1 and g3.line(7).node == (0, 20) and 10 in g3.line(8).node
    # almost straight: exactly straight, point count stays
    curved = _straight([0, 0, 0], [1, 0, 0], 11)
    curved[5, 2] = 0.01
    g4, n = af.straightened(with_line(Geo(), 9, curved), [9])
    assert n == 1 and np.abs(g4.P[:, 2]).max() < 1e-12 and len(g4.P) == 11
    # tiny and duplicate
    g5 = with_line(with_line(straight, 10, _straight([5, 0, 5], [5.0005, 0, 5], 3)), 11, _straight([2, 0, 0], [0, 0, 0], 7))
    assert af.tiny(g5, ONE, [7, 10, 11], 0.01) == [10]
    assert af.double(g5, (), [7, 10, 11], 1e-4) == {11: 7}, "the copy running the other way is not recognized"
