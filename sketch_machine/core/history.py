"""Undo history of the scene: a step collects the old references of every object written since the last step;
undo/redo swap them back. Mixed into model.Scene (HistoryMixin)."""
import contextlib
import time

import numpy as np

from . import model


MERGE = 0.3  # seconds: picks closer together than this belong to one action (arrow keys, quick outliner clicks, a frame)
clock = time.monotonic


class Pick:
    """A selection change in the history list (between the scene steps, so the order is right): before/after are
    opaque, immutable states handed in by the viewer – the core does not know what a selection is and is not written
    (no rev, nothing dirty). Undo/redo hand the state back (Scene.restored)."""
    __slots__ = ("before", "after", "time")

    def __init__(self, before, after):
        self.before, self.after, self.time = before, after, clock()


class HistoryMixin:
    _quiet = False  # quietly(): what is written now belongs to no undo step
    restored = None  # after undo/redo: the selection state of a Pick that was played back, else None

    def pick(self, before, after):
        """Record a selection change as its own light entry. Picks that follow each other within MERGE seconds with no
        scene step between them are one action and one entry (arrow keys, quick outliner clicks, a frame that selects
        several times); separate clicks stay separate entries, as in Blender. No entry in the middle of a gesture
        (open step) and none for an unchanged selection. Redo stays: a selection is no scene change (only step()
        discards what was undone, as in Blender)."""
        if self._open or before == after:
            return
        if self._undo and isinstance(self._undo[-1], Pick) and self._undo[-1].after == before                 and clock() - self._undo[-1].time <= MERGE:
            first = self._undo[-1].before
            if first == after:  # back at the start: nothing left to undo
                self._undo.pop()
            else:
                self._undo[-1] = Pick(first, after)  # (new time: the window slides with the action)
            return
        self._undo.append(Pick(before, after))

    @contextlib.contextmanager
    def quietly(self):
        """Writes inside belong to no undo step: parts that come in from outside while the artist works (live.py), not
        an action of the hand. Only while no step is open (when_idle) – otherwise a cancelled gesture would mix them up.
        An older step can still bring back what it remembered of such an object - except the triangles of a mesh read
        from a file (Load Latest, refresh.py): undo/redo keep the current ones as long as the mesh comes from the same
        source (_swap, _same_source). A live part whose file changes with every version is looked after by its writer
        (live.LiveSession._restore)."""
        assert not self._open, "in the middle of a step"
        self._quiet = True
        try:
            yield
        finally:
            self._quiet = False

    def _remember(self, oid, parts):
        if self._quiet:
            return
        if not self._open:
            self._order = tuple(self.objects)  # order before the step: once per step (audit A7)
        if oid not in self._open:
            self._open[oid] = parts

    def step(self):
        """Close the running step (one action of the user). There are no empty steps: if every object of the step
        stands exactly as before (a drag that ends at its starting point), nothing remains – redo stays as well. Only a
        step that changed something discards what was undone (not already the first write: a gesture that is cancelled –
        discard – leaves redo standing; audit G2, K1/K2)."""
        if not self._open:
            return
        if tuple(self.objects) == self._order and all(
                old is not None and oid in self.objects and _same_parts(old, self.objects[oid].parts())
                for oid, old in self._open.items()):
            self._open = {}
            return self._free_become()
        self._undo.append((self._open, self._order))
        self._open = {}
        self._redo.clear()
        if model.CHECK:
            self.check(strict=True)
        self._free_become()

    def discard(self):
        """Take back the running step as if it had never happened: per object the references from before, without an
        undo or redo entry (resetting references costs nothing). Two callers:
          - a cancelled action;
          - EVERY mouse move of a drag: a drag writes from its beginning – first discard (the scene stands again as before
            the drag), then write with the whole motion since the beginning. For following the surfaces, "before" is
            therefore always the beginning of the drag, never the previous frame: the result does not depend on how many
            mouse moves the hand needed to get there. Only step() (release) turns it into an undo step."""
        if self._open:
            self._swap((self._open, self._order))
            self._open = {}
            self._free_become()

    @property
    def open(self):
        """Is a step open? Then it belongs to the gesture that opened it (a drag of the gizmo, a tool that writes from
        the beginning, a stroke) – until that gesture closes it (step) or takes it back (discard)."""
        return bool(self._open)

    def when_idle(self, writer):
        """A writer that is not the hand (an MCP tool, the timer of the note board) only writes when no step is open:
        otherwise it waits until the gesture has ended (free). It then writes in its own undo step (writer() writes, then
        step()). So nobody closes the open step of someone else – a drag that writes from its beginning would otherwise
        stay half in a foreign step and move twice (audit G3, K1)."""
        self._waiting.append(writer)
        self.free()

    def _free_become(self):
        """The open step is closed (step, discard) – no matter who closed it (the viewport, a panel, a menu command):
        if someone is waiting, the event handling runs free() after the current input (TRIGGER), never in the middle of
        it – a handler that closes the step is not done yet. Without event handling (tests without a window) the waiting
        caller runs free() itself."""
        if self._waiting and model.TRIGGER is not None:
            model.TRIGGER(self.free)

    def free(self):
        """Run waiting writers if no step is open – one after the other, each in its own step. Triggered when a step
        closes (_free_become); when_idle calls it itself. If a writer fails, what it started is taken back and the error
        propagates."""
        while self._waiting and not self._open:
            writer = self._waiting.pop(0)
            try:
                writer()
            except BaseException:
                self.discard()
                raise
            self.step()

    def _swap(self, step):
        """Play a step back -> counter step. Per object only references are reset."""
        parts, order = step
        against = ({}, tuple(self.objects))
        for oid, old in parts.items():
            o = self.objects.get(oid)
            against[0][oid] = o.parts() if o is not None else None
            if old is None:
                if o is not None:
                    del self.objects[oid]
                    self._after_rev.pop(oid, None)
                    self.rev += 1
                    self._gone[oid] = self.rev
                    self._gone.move_to_end(oid)
            else:
                back = dict(zip(model.PARTS, old))
                if o is None:
                    o = self.objects[oid] = model.Object(oid)
                elif _same_source(o, back):  # (the file's triangles are not the history's: the ones read last stay)
                    back["geo"] = o.geo
                self._set(o, back)
        if tuple(self.objects) != order and set(order) == set(self.objects):
            self.objects = {oid: self.objects[oid] for oid in order}
        return against

    def undo(self, picks=True):
        """Play back the last entry. picks=False: selection entries on top are dropped first (a caller that takes back
        its own scene step, not what the user selected since)."""
        self.step()
        self.restored = None
        if not picks:
            while self._undo and isinstance(self._undo[-1], Pick):
                self._undo.pop()
        if self._undo:
            entry = self._undo.pop()
            if isinstance(entry, Pick):
                self._redo.append(entry)
                self.restored = entry.before
                return True
            self._redo.append(self._swap(entry))
            if model.CHECK:
                self.check(strict=True)
            return True
        return False

    def redo(self):
        self.step()  # (an open step that changed something discards redo)
        self.restored = None
        if self._redo:
            entry = self._redo.pop()
            if isinstance(entry, Pick):
                self._undo.append(entry)
                self.restored = entry.after
                return True
            self._undo.append(self._swap(entry))
            if model.CHECK:
                self.check(strict=True)
            return True
        return False


SOURCE = ("path", "prim", "purpose", "live", "live_copy")  # settings of a mesh that say which file state it shows


def _same_source(o, back):
    """Is the mesh o, played back to the parts back, read from the same source as now? Then its geometry block stays
    what the file gave last (Load Latest) - a step that changed the source (path, prim, purpose) brings back its own."""
    if o.kind != "mesh" or back["kind"] != "mesh":
        return False
    now, then = o.settings or {}, back["settings"] or {}
    return all(now.get(k) == then.get(k) for k in SOURCE)


def _same_parts(old, new):
    """Does an object (parts in the order PARTS) stand as before? The same records – or a transform or a geometry
    with the same values (a drag back to the starting point rebuilds them, but equal)."""
    for k, a, b in zip(model.PARTS, old, new):
        if a is b:
            continue
        if k == "transform":
            if not (np.array_equal(a.a, b.a) and np.array_equal(a.t, b.t)):
                return False
        elif k == "geo":
            if a.lines is not b.lines or not np.array_equal(a.P, b.P) or \
                    not ((a.A is None and b.A is None) or (a.A is not None and b.A is not None and np.array_equal(a.A, b.A))):
                return False
        elif k in ("kind", "name", "parent", "visible"):
            if a != b:
                return False
        else:
            return False
    return True
