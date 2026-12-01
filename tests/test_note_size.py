"""Notes in large scenes (artist 12.11., harbour scene): in notes mode the text stays readable and graspable, and the
scene has a factor for the note size (right-click menu) that is saved with it."""
import numpy as np

from sketch_machine import note_tool
from sketch_machine.core import read
from tests import core_build as ka
from tests.harness import H, Qt


def _note_far_away(h: H):
    """A scene of kilometres, notes mode, a note in the middle -> its id."""
    h.new_scene()
    oid = ka.object(h)
    ka.line(h, oid, np.linspace([0.0, 0.0, 0.0], [3000.0, 0.0, 2000.0], 12))
    ka.done(h)
    h.camera([1500.0, 0.0, 1000.0], 2500, [0.4, 0.6, 0.7])
    if not h.v.notes_mode:
        h.key(Qt.Key_N)
    assert h.v.notes_mode
    nid = ka.text_note(h, "Kai", "text", pos=(1500.0, 0.0, 1000.0))
    h.grab()
    return nid


def _row_px(h: H, note):
    g = h.v.notes_tool.geometry(note)
    return g["k"] * g["h"] / h.v.notes_tool._wpp(note.pos)


def test_readable_in_notes_mode_small_outside(h: H):
    nid = _note_far_away(h)
    note = read.note(h.sc, nid)
    assert _row_px(h, note) >= note_tool.MIN_LINE_PX_NOTES[note.size] - 0.5,         f"in notes mode the text is only {_row_px(h, note):.1f} px high"
    h.key(Qt.Key_N)  # leave the mode: the very small limit again
    assert not h.v.notes_mode
    assert _row_px(h, note) < 5.0, "outside the mode the distant note may become very small"


def test_scene_note_size_takes_effect_and_is_saved(h: H):
    nid = _note_far_away(h)
    note = lambda: read.note(h.sc, nid)
    h.key(Qt.Key_N)  # outside the mode: the true size in world units counts
    h.camera(note().pos, 30, [0.4, 0.6, 0.7])  # close up: no minimum size in play
    before = h.v.notes_tool.geometry(note())["k"]
    h.v.notes_tool.set_scene_scale(10)
    assert abs(h.v.notes_tool.geometry(note())["k"] / before - 10) < 1e-6, "the factor does not affect the font size"
    assert h.sc.dirty
    assert read.note_size(ka.reopened(h.sc).core) == 10
    h.v.notes_tool.set_scene_scale(1)
    assert read.note_size(ka.reopened(h.sc).core) == 1.0
    h.sc.dirty = False
