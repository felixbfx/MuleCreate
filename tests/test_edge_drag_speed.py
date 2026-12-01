"""Draw lists per line object: a change to one object reassembles only its entries – in a large scene a rebuild of all
objects per frame cost seconds (harbour, import_silos, 10.11.)."""
import numpy as np

from sketch_machine.core import move
from tests import core_build as ka
from tests.harness import H
from tests.test_group_surfaces import _two_objects


def test_entries_per_line_object_stay_when_nothing_happens(h: H):
    a, b, qa1, qa2, qb1, qb2 = _two_objects(h)
    h.v._changed()
    h.grab()
    calls = []
    real = type(h.v)._owner_entries
    type(h.v)._owner_entries = lambda self, o, *args: (calls.append(o.id), real(self, o, *args))[1]
    verify = type(h.v).VERIFY_LISTS
    type(h.v).VERIFY_LISTS = False  # (the check itself reassembles)
    try:
        core = h.sc.core
        core.write(a, geo=move.lines_dragged(core.objects[a].geo, [qa1[0][0]], push=np.array([0.0, 0.1, 0.0])))
        ka.done(h)
        h.v.update()
        h.grab()
        assert calls == [a], f"only the changed line object is reassembled ({calls})"
    finally:
        type(h.v)._owner_entries = real
        type(h.v).VERIFY_LISTS = verify
