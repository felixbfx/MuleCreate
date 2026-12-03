"""The computing workers while opening (core/precompute.py) must never hold Mule up or outlive it (review G5, A1):
a hung worker is given up after PATIENCE seconds and killed, an error on one surface comes back as an answer, a worker
running other code than Mule is not used, workers end with Mule even when Mule is killed, the packaged program shows
no traceback window, and distributing starts by estimated cost, not by the number of surfaces."""
import glob
import os
import subprocess
import sys
import tempfile
import threading
import time
import types

LEVEL = "core"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _alive(pid):
    """Is the process still running? (Windows: without touching it; os.kill would terminate it)"""
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    import ctypes
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = ctypes.c_void_p
    handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    k32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
    k32.CloseHandle(ctypes.c_void_p(handle))
    return code.value == 259  # STILL_ACTIVE


def _wait_dead(pids, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end and any(_alive(p) for p in pids):
        time.sleep(0.1)
    return [p for p in pids if _alive(p)]


def _pids_file():
    fd, path = tempfile.mkstemp(suffix=".txt")
    os.close(fd)
    return path


def _hanging(path):
    """A worker that writes its own process id and then hangs (the real Python process, not the venv starter)."""
    return [sys.executable, "-c",
            f"import os,time; open({path!r}+'.'+str(os.getpid()),'w').close(); time.sleep(3600)"]


def _read_pids(path, n, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        # (a file each: two processes appending to the same one at the same moment overwrite each other on Windows)
        pids = [int(f.rsplit(".", 1)[1]) for f in glob.glob(glob.escape(path) + ".*")]
        if len(pids) >= n:
            return pids
        time.sleep(0.1)
    raise AssertionError(f"only {pids} of {n} workers started")


class _Patched:
    """Set module attributes for one test, restore them afterwards and close the pool."""

    def __init__(self, mod, **values):
        self.mod, self.values, self.old = mod, values, {}

    def __enter__(self):
        for k, v in self.values.items():
            self.old[k] = getattr(self.mod, k, _Patched)
            setattr(self.mod, k, v)
        self.mod.close()
        return self.mod

    def __exit__(self, *exc):
        self.mod.close()
        for k, v in self.old.items():
            if v is _Patched:
                delattr(self.mod, k)
            else:
                setattr(self.mod, k, v)
        if hasattr(self.mod, "_STATE"):
            self.mod._STATE["stale"] = False


def test_hung_worker_is_given_up_and_killed(h):
    """A worker that never answers: after PATIENCE seconds Mule computes serially (None) and the worker is killed –
    before, opening waited for ever on the main thread."""
    from sketch_machine.core import precompute
    path = _pids_file()
    started, bind = [], precompute._bind_to_mule
    with _Patched(precompute, _command=lambda: _hanging(path), worker=lambda: 2, PATIENCE=4.0,
                  _bind_to_mule=lambda p: started.append(p) or bind(p)):
        box = {}
        t0 = time.monotonic()
        th = threading.Thread(target=lambda: box.setdefault("r", precompute._distributed(
            [({"x": 1}, [1]), ({"x": 2}, [2])], 2)), daemon=True)
        th.start()
        th.join(15)
        assert not th.is_alive(), "still waiting for a hung worker after 15 s"
        assert box["r"] is None and time.monotonic() - t0 < 12
        assert not precompute._POOL and len(started) == 2
        pids = [p.pid for p in started] + _read_pids(path, 0)  # (started and real Python process, if it got that far)
        assert not _wait_dead(pids), "the hung workers still run"
    for f in glob.glob(glob.escape(path) + "*"):
        os.remove(f)


def test_error_on_one_surface_comes_back_as_an_answer(h):
    """An exception while computing one surface is that surface's answer (it then computes in Mule, where
    read.py reports it) – the worker does not end, the other surfaces of the job are computed."""
    from sketch_machine.core import model, precompute
    obj = types.SimpleNamespace(surface=lambda fid: fid, paint=(), geo=None)
    fake = types.SimpleNamespace(objects={1: obj})

    def result(fl, geo):
        if fl == "bad":
            raise ZeroDivisionError("broken surface")
        return "shape of " + fl
    old = model.from_tree, model.result
    model.from_tree, model.result = (lambda tree: fake), result
    try:
        out = precompute._compute(("tree", ["bad", "good"]))
    finally:
        model.from_tree, model.result = old
    assert [a[0] for a in out] == ["bad", "good"]
    assert "ZeroDivisionError" in out[0][1] and out[0][2] is None
    assert out[1][1] is None and out[1][2] == "shape of good"
    model.from_tree = lambda tree: 1 / 0
    try:
        out = precompute._compute(("tree", ["a", "b"]))
    finally:
        model.from_tree = old[0]
    assert [(a[0], bool(a[1])) for a in out] == [("a", True), ("b", True)], "an unreadable object: every surface fails"


def test_packaged_program_shows_no_traceback_window(h):
    """Built without a console, an unhandled exception would open a traceback window that keeps the process (and a
    worker, and so opening) waiting."""
    spec = open(os.path.join(ROOT, "packaging", "mule.spec"), encoding="utf-8").read()
    assert "disable_windowed_traceback=True" in spec


_PARENT = r"""
import sys, time
sys.path.insert(0, {root!r})
from sketch_machine.core import precompute
precompute._command = lambda: {cmd!r}
precompute.worker = lambda: 2
precompute.ready()
precompute._wait()
print("ready", flush=True)
time.sleep(3600)
"""


def test_workers_end_when_mule_is_killed(h):
    """Mule killed hard (Task Manager, crash): its workers end with it, also a worker that is busy or hangs."""
    path = _pids_file()
    src = _PARENT.format(root=ROOT, cmd=_hanging(path))
    parent = subprocess.Popen([sys.executable, "-c", src], stdout=subprocess.PIPE, text=True)
    try:
        assert parent.stdout.readline().strip() == "ready"
        pids = _read_pids(path, 2)
        assert all(_alive(p) for p in pids)
    finally:
        parent.kill()
        parent.wait()
    left = _wait_dead(pids)
    for p in left:
        subprocess.run(["taskkill", "/F", "/PID", str(p)] if os.name == "nt" else ["kill", "-9", str(p)],
                       capture_output=True)
    for f in glob.glob(glob.escape(path) + "*"):
        os.remove(f)
    assert not left, f"workers {left} outlived Mule"


def test_worker_with_other_code_is_not_used(h):
    """A worker reports which code it runs; if that is not Mule's (sources changed on disk while Mule runs, or an
    update), it is killed and this session computes serially – a new worker would load the same other code."""
    from sketch_machine.core import precompute
    with _Patched(precompute, worker=lambda: 2, IDENTITY="other code", PATIENCE=30.0):
        assert precompute._distributed([({"x": 1}, [1])], 1) is None
        assert precompute._STATE["stale"], "the session no longer distributes"
        assert not precompute._POOL
        precompute.ready()
        assert not precompute._POOL, "no new workers once the code differs"


def test_distributing_starts_by_cost_not_by_count(h):
    """Starting workers costs 1–5 s; 40 small curve surfaces compute in ~0.15 s, 40 fill surfaces in ~2 s
    (harbour scene: fill ~49 ms, loft ~8 ms, curve ~4 ms each)."""
    from sketch_machine.core import precompute
    assert not precompute.worth_distributing(["curve_surface"] * 40)
    assert not precompute.worth_distributing(["loft"] * 40)
    assert precompute.worth_distributing(["fill_surface"] * 40)
    assert precompute.worth_distributing(["curve_surface"] * 400)
