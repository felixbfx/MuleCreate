"""Shapes on opening, spread over several processor cores (Felix 30.11.).

The file holds nothing derived: on opening every shown surface computes its shape (model.result), and the paint
strokes on it get their points (model.locations_on) – ~12 s on one core for the harbour scene, nearly all of it in
NumPy/SciPy (Delaunay, LU), which holds the interpreter; threads therefore do not help. Both are a pure function per
surface (its record and the geometry block of its object). So processes compute: each gets objects as a tree, as in
the file (model.as_tree – blocks only, nothing derived), reads them as from the file (model.from_tree), computes the
named surfaces and returns the results. They are entered at the session's blocks (model.remember) as if the surface
had computed them itself – the same numbers, bit for bit (tests/test_precompute.py).

The processes are runs of this module (python -m sketch_machine.core.precompute; in the packaged program
Mule.exe --precompute, packaging/mule_main.py) that exchange jobs and answers over their input and output – not
multiprocessing: that reloads the main script in every process, and a script that opens a scene while loading (the
measurements under bench/) would run there once more.

One rule for every way a worker can fail (review G5, A1): Mule never depends on a worker. It stays serial (every
surface computes when someone reads it) when distributing does not pay (estimated cost), the computer has one core,
or a worker does not start, ends, writes something else, runs other code than Mule (IDENTITY), or gives no answer for
PATIENCE seconds; then all workers are killed. A surface that fails in a worker comes back as an error answer and
computes in Mule (where read.py reports it). Workers end with Mule, also when Mule is killed: on Windows they are in a
job that closes with Mule, elsewhere they watch their parent."""
import atexit
import hashlib
import os
import pickle
import queue
import struct
import subprocess
import sys
import threading
import time
import types

import numpy as np

from . import model

# estimated serial cost per surface in milliseconds, measured at the harbour scene (30.11.: fill surface 49 ms,
# loft 8 ms, curve surface 4 ms on average, each with the paint strokes on it)
COST_MS = {"fill_surface": 50, "loft": 8}
COST_MS_OTHER = 4
WORTH_MS = 1500  # distribute only when computing serially would take longer (starting workers costs 1–5 s under load)
AT_MOST = 8  # processes at most (~150 MB each; more hardly helps at the harbour scene)
PER_JOB = 12  # surfaces per job (large objects are split so that all processes compute about equally long)
PATIENCE = 30.0  # seconds without any answer from the workers: give up, kill them, compute serially
ARGUMENT = "--precompute"  # how the packaged (frozen) program starts a computing process
_ID = b"MULEVOR1"  # before every message: whatever else lands on the output is not read as an answer
COUNTER = {"verteilt": 0}  # for measuring in tests only: how many surfaces came from the processes
_STATE = {"stale": False}  # a worker ran other code than Mule: this session no longer distributes


def _identity():
    """Which code runs here – a worker must run the same as Mule (a new worker loads the code on disk; sources
    changed while Mule runs, or an update, would give it other classes): in the packaged program its executable (size
    and time), otherwise a hash over the package's sources."""
    if getattr(sys, "frozen", False):
        st = os.stat(sys.executable)
        return f"frozen:{st.st_size}:{st.st_mtime_ns}"
    digest = hashlib.blake2b(digest_size=16)
    package = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for base, dirs, files in os.walk(package):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for f in sorted(files):
            if f.endswith(".py"):
                path = os.path.join(base, f)
                digest.update(os.path.relpath(path, package).encode())
                with open(path, "rb") as fh:
                    digest.update(fh.read())
    return digest.hexdigest()


IDENTITY = _identity()  # fixed when Mule loads its code (app.py imports this module at start)


def worker():
    """How many processes may compute (0: do not distribute)."""
    n = (os.cpu_count() or 1) - 1
    return min(n, AT_MOST) if n >= 2 else 0


def cost_ms(kind):
    """Estimated serial cost of one surface of this kind."""
    return COST_MS.get(kind, COST_MS_OTHER)


def worth_distributing(kinds):
    """Does distributing these surfaces (their kinds) pay? By estimated cost, not by number."""
    return sum(cost_ms(k) for k in kinds) >= WORTH_MS


def shapes(core, shown):
    """The results of the surfaces that are shown (shown(object, surface) -> bool) and the locations of the paint
    strokes on them – spread over processes, entered at the session's blocks. -> number of surfaces computed
    elsewhere (0: nothing distributed; then every surface computes as before when it is read)."""
    jobs, kinds = [], []
    for o in core.objects.values():
        if o.kind != "lines" or not o.surfaces:
            continue
        tab = o.geo.__dict__.get("_ergebnisse", {})
        surfaces = [fl for fl in o.surfaces if shown(o, fl) and not model.frozen(fl)
                    and (tab.get(fl.id) is None or tab[fl.id][0] is not fl)]
        if not surfaces:
            continue
        tree = model.as_tree(model.Snapshot(1, (model.ObjectState(o.id, *o.parts()),)))
        for k in range(0, len(surfaces), PER_JOB):
            part = surfaces[k:k + PER_JOB]
            kinds += [fl.kind for fl in part]
            jobs.append((o.id, tree, [fl.id for fl in part], sum(cost_ms(fl.kind) for fl in part)))
    if _STATE["stale"] or not worker() or not worth_distributing(kinds):
        return 0
    jobs.sort(key=lambda a: -a[3])  # the most expensive first (fill surfaces): otherwise all wait for one at the end
    answers = _distributed([(a[1], a[2]) for a in jobs], min(worker(), len(jobs)))
    if answers is None:
        return 0
    n = 0
    for (oid, _tree, _fids, _cost), answer in zip(jobs, answers):
        o = core.objects[oid]
        for fid, error, e, stroke_ids, locations in answer:
            if error is not None:  # (computes in Mule when read, and reports there)
                continue
            fl = o.surface(fid)
            model.remember(fl, o.geo, _fixed_deep(e))
            n += 1
            if stroke_ids:
                src = dict(zip(stroke_ids, locations))
                strokes = [s for s in o.paint if s.id in src]
                model.derived_per(strokes, "lokal", (e if e is not None else o.geo,),
                                  lambda missing: [_fixed_deep(src[s.id]) for s in missing])
    COUNTER["verteilt"] += n
    return n


def _command():
    """How a computing process starts – never with a console window: on Windows with pythonw.exe (python.exe of the
    venv is only a starter whose actual Python process would get a new window without a console), plus
    CREATE_NO_WINDOW; the packaged program is itself built without a console (console=False)."""
    if getattr(sys, "frozen", False):
        return [sys.executable, ARGUMENT]
    exe = sys.executable
    if os.name == "nt":
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        exe = w if os.path.isfile(w) else exe
    return [exe, "-m", __name__]


_POOL = []  # the computing processes: started once, reused for every opening, closed on exit
_STARTER = []  # threads that are starting processes right now


def ready():
    """Start the computing processes if they are not running yet (file.open_scene calls it before reading a large
    file: a process needs about as long to start and load NumPy/SciPy as the reading). Started in threads, one per
    process: creating a process can block for a second on Windows (the virus scanner looks at the file) – the main
    thread waits for that only when it needs the processes (_wait). They stay until the program ends (close) and
    compute at every further opening."""
    _wait()
    _POOL[:] = [p for p in _POOL if p.poll() is None]  # (a process that ended drops out)
    missing = worker() - len(_POOL)
    if missing <= 0 or _STATE["stale"]:
        return
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if not _POOL:
        atexit.register(close)

    def start():
        try:
            p = subprocess.Popen(_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 cwd=root, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            return
        _bind_to_mule(p)
        p.greeted = False
        _POOL.append(p)
    _STARTER.extend(threading.Thread(target=start, daemon=True) for _ in range(missing))
    for f in _STARTER:
        f.start()


def _wait():
    """Until the started processes are created."""
    while _STARTER:
        _STARTER.pop().join()


def close():
    """End the computing processes (program end): input closed – each ends by itself –, whoever does not end within
    two seconds (all together) is killed."""
    _wait()
    procs, _POOL[:] = _POOL[:], []
    for p in procs:
        try:
            p.stdin.close()
        except OSError:
            pass
    end = time.monotonic() + 2
    for p in procs:
        try:
            p.wait(timeout=max(0.0, end - time.monotonic()))
        except subprocess.TimeoutExpired:
            p.kill()


def _kill_all():
    """A worker failed: a half-read stream is of no use any more – all go; the next opening starts new ones."""
    procs, _POOL[:] = _POOL[:], []
    for p in procs:
        p.kill()


class _Outdated(Exception):
    """The worker runs other code than Mule."""


def _distributed(jobs, number):
    """Spread jobs over the computing processes (each takes the next as soon as it is free) -> answers in the order
    of the jobs, or None (no process to be had, or one failed or gave no answer for PATIENCE seconds – then all are
    killed)."""
    ready()
    _wait()
    procs = _POOL[:number]
    if not procs:
        return None
    todo = queue.Queue()
    for i, a in enumerate(jobs):
        todo.put((i, a))
    answers, events, stop = [None] * len(jobs), queue.Queue(), []

    def operate(p):
        try:
            if not p.greeted:
                if _receive(p.stdout) != ("hello", IDENTITY):
                    raise _Outdated()
                p.greeted = True
            while not stop:
                try:
                    i, a = todo.get_nowait()
                except queue.Empty:
                    break
                _send(p.stdin, a)
                answers[i] = _receive(p.stdout)
                events.put(("answer", None))
        except Exception as exc:  # noqa: BLE001 – a process fails: everything serial
            events.put(("error", exc))
        finally:
            events.put(("done", None))

    for p in procs:
        threading.Thread(target=operate, args=(p,), daemon=True).start()
    running, failure = len(procs), None
    while running and failure is None:
        try:
            what, exc = events.get(timeout=PATIENCE)
        except queue.Empty:
            failure = TimeoutError(f"no answer for {PATIENCE} s")
            break
        if what == "done":
            running -= 1
        elif what == "error":
            failure = exc
    if failure is None:
        return answers
    stop.append(True)
    if isinstance(failure, _Outdated):
        _STATE["stale"] = True
    _kill_all()  # (the threads still reading see the end of their stream and finish)
    return None


def _bind_to_mule(p):
    """The worker ends with Mule, even when Mule is killed: on Windows in a job object that kills its processes when
    its last handle closes – the one Mule holds; elsewhere the worker watches its parent (serve)."""
    if os.name != "nt":
        return
    job = _job()
    if job is None:
        return
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = ctypes.c_void_p
    handle = k32.OpenProcess(0x0001 | 0x0100, False, p.pid)  # PROCESS_TERMINATE | PROCESS_SET_QUOTA
    if handle:
        k32.AssignProcessToJobObject(ctypes.c_void_p(job), ctypes.c_void_p(handle))
        k32.CloseHandle(ctypes.c_void_p(handle))


_JOB = []


def _job():
    """The job object of the workers (Windows), created once; its handle stays open until Mule ends."""
    if _JOB:
        return _JOB[0]
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = ctypes.c_void_p
    job = k32.CreateJobObjectW(None, None)
    if not job:
        _JOB.append(None)
        return None
    info = Extended()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k32.SetInformationJobObject(ctypes.c_void_p(job), 9, ctypes.byref(info), ctypes.sizeof(info)):
        k32.CloseHandle(ctypes.c_void_p(job))  # (9: JobObjectExtendedLimitInformation)
        job = None
    _JOB.append(job)
    return job


def _send(stream, value):
    data = pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)
    stream.write(_ID + struct.pack("<Q", len(data)) + data)
    stream.flush()


def _receive(stream):
    head = stream.read(len(_ID) + 8)
    if len(head) < len(_ID) + 8:
        raise EOFError("process ended")
    if head[:len(_ID)] != _ID:
        raise ValueError("unexpected output of a computing process")
    n = struct.unpack("<Q", head[len(_ID):])[0]
    data = stream.read(n)
    if len(data) < n:
        raise EOFError("process ended")
    return pickle.loads(data)


def serve():
    """The computing process: say which code runs here, then read jobs from the input and write answers to the
    output until the input closes. Whatever else would be written (print) goes nowhere. A failing surface is an
    answer, never the end of the process."""
    inp = sys.stdin.buffer if sys.stdin is not None else os.fdopen(0, "rb")
    out = sys.stdout.buffer if sys.stdout is not None else os.fdopen(1, "wb")
    sys.stdout = sys.stderr if sys.stderr is not None else open(os.devnull, "w")
    if os.name != "nt":
        _watch_parent()
    from . import fill_surface, curve_surface, loft_surface  # noqa: F401 – the surface kinds register themselves
    _send(out, ("hello", IDENTITY))
    while True:
        try:
            job = _receive(inp)
        except EOFError:
            return
        _send(out, _compute(job))


def _watch_parent():
    """Outside Windows: end as soon as Mule is gone (the process is handed to another parent)."""
    parent = os.getppid()

    def watch():
        while os.getppid() == parent:
            time.sleep(1)
        os._exit(0)
    threading.Thread(target=watch, daemon=True).start()


def _compute(job):
    """The named surfaces of one object (as a tree, as in the file) -> [(surface id, error or None, result, ids of
    the paint strokes on it, their points)]. The same functions as in the session; an error belongs to its surface."""
    tree, fids = job
    try:
        o = next(iter(model.from_tree(tree).objects.values()))
    except Exception as exc:  # noqa: BLE001
        return [(fid, _text(exc), None, [], []) for fid in fids]
    out = []
    for fid in fids:
        try:
            fl = o.surface(fid)
            e = model.result(fl, o.geo)
            strokes = [s for s in o.paint if s.on_surface is not None and s.on_surface[0] == fid]
            locations = model.locations_on(fl, o.geo, strokes) if strokes else []
            out.append((fid, None, e, [s.id for s in strokes], locations))
        except Exception as exc:  # noqa: BLE001
            out.append((fid, _text(exc), None, [], []))
    return out


def _text(exc):
    return f"{type(exc).__name__}: {exc}"


def _fixed_deep(v):
    """Arrays from another process arrive writeable: read-only again (as model.fixed)."""
    if isinstance(v, np.ndarray):
        v.setflags(write=False)
    elif isinstance(v, types.SimpleNamespace):
        for x in vars(v).values():
            _fixed_deep(x)
    elif isinstance(v, dict):
        for x in v.values():
            _fixed_deep(x)
    elif isinstance(v, (list, tuple)):
        for x in v:
            _fixed_deep(x)
    return v


if __name__ == "__main__":
    serve()
