"""Scene-wide settings: Sketch Brief task, sun and light steps, image area, shots.
(Part of core/read: the read functions on the core for readers outside the display.)"""
import types

import numpy as np

from ... import light
from ... import timing as timing_mod
from .. import model
from . import notes


def brief(core):
    """(task, clarified answers) of the Sketch Brief - from the object of kind "brief" (empty if there is none)."""
    b = next((o for o in core.objects.values() if o.kind == "brief"), None)
    if b is None:
        return {}, {}
    return model.raw(b.settings.get("task") or {}), model.raw(b.settings.get("clarified") or {})


def sun(core):
    """(azimuth, elevation) of the sun in degrees."""
    o = core.objects.get(0)
    s = o.settings.get("sun") if o is not None else None
    return tuple(float(x) for x in s)[:2] if s else light.SUN_DEFAULT


def light_steps(core):
    o = core.objects.get(0)
    return int((o.settings.get("light_bands", 0) if o is not None else 0) or 0)


def image_area(core):
    """(first, last frame) of the shots."""
    o = core.objects.get(0)
    td = (o.settings.get("timing") if o is not None else None) or {}
    return int(td.get("start", timing_mod.START)), int(td.get("end", timing_mod.END))


def shots(session):
    """The shots of the scene (timing.Timing: range, frame rate, cameras, shot notes) - read from the settings
    of the scene (object 0, "timing"). Derived, read only: writing happens on object 0. The running frame is
    NOT here (operation state: Session.image)."""
    core = session.core
    o = core.objects.get(0)
    td = (o.settings.get("timing") if o is not None else None) or None
    holder = o if o is not None else core
    entries = list((td or {}).get("notes") or ())
    sources = [td] + [q for nd in entries for q in notes._anchor_sources(core, nd)]

    def compute():
        if not td:
            tm = timing_mod.Timing(global_note=notes.Note(id=notes.SHOT_NOTE, title="Global", pos=model.readonly(np.zeros(3)), size="m",
                                                     yaw=None, anchors=(), board={}, review=None, uid="shot"))
            tm.frame = None
            return tm
        tm = timing_mod.from_dict(model.raw(td))
        gd = td.get("global_note") or {}
        raw_ = [types.SimpleNamespace(id=gd.get("id", notes.SHOT_NOTE), board=notes._board(session, gd.get("board") or {}))]
        raw_ += [types.SimpleNamespace(id=nd.get("id"), board=notes._board(session, nd.get("board") or {})) for nd in entries]
        tm.global_note, tm.notes = raw_[0], raw_[1:]
        timing_mod.sync_boards(tm)  # (the board decides: poses without a frame are dropped, frames without a camera are ordinary ones)
        boards = {n.id: n.board for n in raw_}
        tm.global_note = notes.Note(id=raw_[0].id, title=gd.get("title", "Global"), pos=model.readonly(np.zeros(3)), size="m",
                               yaw=None, anchors=(), board=boards[raw_[0].id], review=None, uid="shot")
        tm.notes = [_replaced(notes._note(session, nd.get("id"), nd, nd.get("title", "")), board=boards[nd.get("id")])
                    for nd in entries]
        tm.frame = None  # (the running frame is operation state: Session.image)
        return tm
    return model.derived(holder, ("shots", session.basis), sources, compute)


def _replaced(record, **values):
    return type(record)(**{**{k: getattr(record, k) for k in record.__slots__}, **values})
