"""Review G4, N3: a gesture ends cleanly when the input is taken away from it (viewport.py, "The gesture has the
input"): Alt+Tab, a click or shortcut outside the viewport, a lost release. It ends adopted
– a drag as on release, a modal tool as on the confirming click –, afterwards no step is open any more
and foreign writers (MCP, note board) write."""
import json
import threading
import urllib.request

import numpy as np
from PySide6.QtCore import QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from tests import core_build as ka
from tests.harness import H, QPointF, Qt, line
from tests.test_viewer import _handle, _select


def _scene(h: H):
    """A line object, selected, gizmo move -> (id, gizmo target)."""
    h.new_scene()
    oid = ka.object(h)
    ka.line(h, oid, line([-0.5, 0, 0], [0.5, 0, 0], 11))
    ka.done(h)
    h.camera([0.0, 0.0, 0.0], 4, [0.3, 0.5, 0.8])
    h.key(Qt.Key_T)
    return oid, _select(h, "edge", selection=[oid])


def _half_drag(h: H, target):
    """Press at the x arrow and drag halfway (key held) -> (handle, target of the whole drag)."""
    v = h.v
    handle, further = _handle(h, target)
    h.move(handle)
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, QPoint(int(handle.x()), int(handle.y())))
    h.app.processEvents()
    for k in range(1, 9):
        h.move(handle + (further - handle) * (k / 16), Qt.LeftButton)
    assert v._mode == "transform" and h.sc.core.open, "the half drag wrote nothing"
    return handle, further


def _post(server, name, args):
    """An MCP call from a side thread (like Claude), without waiting for it -> (thread, result box)."""
    box = {}

    def run():
        msg = {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": name, "arguments": args}}
        req = urllib.request.Request(f"http://127.0.0.1:{server.port}/mcp", json.dumps(msg).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            box["result"] = json.loads(resp.read())["result"]
    t = threading.Thread(target=run)
    t.start()
    return t, box


def test_old_tab_middle_in_drag(h: H):
    """Gizmo drag, the application becomes inactive (Alt+Tab): the drag is adopted (one undo step, the object stands
    where it last was), the step is closed, a waiting MCP writer runs – afterwards nothing follows the
    mouse any more, and the late release changes nothing."""
    from sketch_machine import mcp_server
    oid, target = _scene(h)
    v, core = h.v, h.sc.core
    transform_0, u0 = core.objects[oid].transform, len(core._undo)
    server = mcp_server.Server(h.w, port=0).start()
    try:
        handle, further = _half_drag(h, target)
        transform_half = core.objects[oid].transform
        strand, box = _post(server, "write_clarified", {"answers": [{"question": "Q?", "answer": "A."}]})
        h.pump(0.3)
        assert strand.is_alive() and "result" not in box, "the MCP writer wrote in the middle of the drag"
        h.app.applicationStateChanged.emit(Qt.ApplicationInactive)  # Alt+Tab
        assert v._mode is None and not v.gizmo.dragging and not core.open, "the drag keeps the step open"
        assert core.objects[oid].transform is transform_half and len(core._undo) == u0 + 1, "the drag is not adopted"
        for _ in range(100):
            if not strand.is_alive():
                break
            h.pump(0.02)
        strand.join(1)
        assert box.get("result") and not box["result"]["isError"], box
        from sketch_machine.core import read
        assert any(a.get("answer") == "A." for a in read.brief(core)[1].get("answers", [])), "MCP wrote nothing"
        h.app.applicationStateChanged.emit(Qt.ApplicationActive)
        h.move(further, Qt.LeftButton)  # (the key is still down, the release comes late)
        QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, QPoint(int(further.x()), int(further.y())))
        h.pump(0.02)
        assert core.objects[oid].transform is transform_half and len(core._undo) == u0 + 1 and not core.open
        h.key(Qt.Key_Z, Qt.ControlModifier)  # (the clarification is in the core without undo: object "brief")
        assert core.objects[oid].transform is transform_0, "Ctrl+Z: the adopted drag is not a step"
    finally:
        server.stop()
    return "Alt+Tab adopts the half drag, MCP writes afterwards"


def test_lost_release(h: H):
    """The mouse moves without a pressed key, the drag is still running (the release was lost): it ends there as
    on release, the object does not follow the mouse without a key."""
    oid, target = _scene(h)
    v, core = h.v, h.sc.core
    u0 = len(core._undo)
    handle, further = _half_drag(h, target)
    transform_half = core.objects[oid].transform
    h.move(further)  # without a key
    assert v._mode is None and not core.open and len(core._undo) == u0 + 1
    assert core.objects[oid].transform is transform_half, "the movement without a key still dragged the object"
    h.move(handle)
    assert core.objects[oid].transform is transform_half and not core.open
    return "moving without a key ends the drag"


def test_click_beside_finished_the_drag(h: H):
    """A click on another widget (a panel, the toolbar) ends the drag adopted before the click
    takes effect – its command never closes the drag's open step."""
    oid, target = _scene(h)
    v, core = h.v, h.sc.core
    button = QPushButton("anderswo", h.w)
    button.move(4, 4)
    button.show()
    seen = []
    button.pressed.connect(lambda: seen.append((v._mode, core.open)))
    u0 = len(core._undo)
    try:
        _half_drag(h, target)
        transform_half = core.objects[oid].transform
        QTest.mousePress(button, Qt.LeftButton)
        assert seen == [(None, False)], f"the click took effect in the middle of the drag: {seen}"
        QTest.mouseRelease(button, Qt.LeftButton)
        assert core.objects[oid].transform is transform_half and len(core._undo) == u0 + 1
    finally:
        button.deleteLater()
    return "click on a widget ends the drag first"


def test_modal_tool_ends_at_withdrawal(h: H):
    """Extruding runs without a key (modal): the mouse without a key does NOT end it (that is its way of operating), a click
    on another widget confirms it – one undo step, no open step; likewise a menu shortcut."""
    from tests.test_extrude import _rect, _select_lines
    v = h.v
    button = QPushButton("anderswo", h.w)
    button.move(4, 4)
    button.show()
    try:
        for how in ("klick", "alt_tab"):
            oid, lids = _rect(h)
            core = h.sc.core
            _select_lines(h, oid, lids[:1])
            u0 = len(core._undo)
            h.move(QPointF(v.width() / 2, v.height() / 2))
            v.start_extrude()
            assert v._mode == "extrude"
            for k in range(6):
                h.move(QPointF(v.width() / 2, v.height() / 2 - 10 * k))  # without a key: the tool follows
            assert v._mode == "extrude" and core.open, "the mouse without a key ended the modal tool"
            n = len(core.objects[oid].geo.lines)
            if how == "klick":
                QTest.mouseClick(button, Qt.LeftButton)
            else:
                h.app.applicationStateChanged.emit(Qt.ApplicationInactive)
                h.app.applicationStateChanged.emit(Qt.ApplicationActive)
            assert v._mode is None and not core.open and len(core._undo) == u0 + 1, (how, v._mode, core.open)
            assert len(core.objects[oid].geo.lines) == n > len(lids), "the extruded part is not adopted"
    finally:
        button.deleteLater()
    return "extruding: click beside and Alt+Tab confirm"


def test_watch_only_in_gesture(h: H):
    """The filter over the whole application hangs only while a gesture is running (no event outside costs
    Python anything)."""
    oid, target = _scene(h)
    v = h.v
    assert not v._withdrawal.users
    handle, further = _half_drag(h, target)
    assert v._withdrawal.users
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, QPoint(int(further.x()), int(further.y())))
    h.pump(0.02)
    assert not v._withdrawal.users and v._mode is None
    return "guard on during the drag, off afterwards"


def test_occlusion_in_open_step_sees_the_camera(h: H):
    """Review G4, N5: the occlusion of notes and marks (Viewport._occlusion) does not ask anew in the open step
    at every new number of the core (a drag writes at every movement) – but it does when the camera
    changes (zooming with the wheel during a modal tool)."""
    import types
    oid, _target = _scene(h)
    v, core = h.v, h.sc.core
    asked = []
    r = types.SimpleNamespace(_frame_vp=np.eye(4, dtype="f4"), _frame_size=(10, 10),
                              points_visible=lambda p: (asked.append(len(p)), np.ones(len(p), bool))[1])
    real = v.renderer
    v.renderer = r
    try:
        pts = np.zeros((3, 3))
        v._occlusion({"marken": pts}, [])
        v._occlusion({"marken": pts}, [])
        assert len(asked) == 1, "without a change it asks anew"
        core.write(oid, name="in drag 1")
        v._occlusion({"marken": pts}, [])
        core.write(oid, name="in drag 2")  # (in the open step: every movement a new number)
        v._occlusion({"marken": pts}, [])
        assert core.open and len(asked) == 1, asked
        r._frame_vp = np.eye(4, dtype="f4") * 2  # the camera changes, the step is still open
        v._occlusion({"marken": pts}, [])
        assert len(asked) == 2, "a camera change in the open step does not ask anew"
    finally:
        v.renderer = real
        core.discard()
    return "in the open step: counter irrelevant, camera not"
