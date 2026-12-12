"""Live review (prototype): agents build, Mule shows every part as soon as it is delivered, the artist walks through it,
clicks and talks – and each message goes straight back to the agents.

Everything travels through one folder, so any agent can take part (live_kit/README.md is the agreement, Mule copies it
into the folder):

  parts/<name>.usdc       an agent (over)writes it whenever the part is better than before; <name>.json beside it is optional
                          ({"answers": ["F003"], "note": "...", "by": "..."}) and belongs to the next delivery
  versions/<name>/v001…   Mule archives every delivery and shows the archived copy – the file in parts/ is never kept open
  feedback/F001/          one message of the artist: feedback.json, message.md, pictures with the marks, voice.wav;
                          agents add taken.json (working on it) and done.json (answered without a new part)
  status.json             what Mule shows: per part version, state, error; per message its state

LiveFolder: the folder itself, without a window. LiveSession: the running live review on the main window – loading
(processes and threads of its own: the view never waits for a file), swapping (core objects of kind "mesh", written
quietly: not an undo step), states and colors, messages (cut out of the running review recording, review.py)."""
import datetime
import filecmp
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import weakref

import numpy as np
from PySide6.QtCore import QEvent, QEventLoop, QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication

from . import align_scale, geometry, live_loader, paths, prefs, project, review
from .core import hierarchy, model, read, selection
from .i18n import tr

KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live_kit")
KIT_FILES = ("README.md", "mule_live.py")
USD = (".usdc", ".usda", ".usd", ".usdz")
SCAN_MS = 400  # look into the folder this often
APPLY_MS = 120  # at most one part is swapped per this time (the view stays fluid when many arrive)
ALIVE_S = 10.0  # touch status.json at least this often: the agents see that Mule is looking
GONE_S = 4.0  # a file missing this long is meant to be gone (not: being replaced right now)
BEFORE_S = 25.0  # talk before the first click that can belong to the message …
PAUSE_S = 2.5  # … as long as it connects to it without a pause longer than this
TEXT_WAIT_S = 90.0  # a message goes out without text if the transcript takes longer
STOP_WAIT_S = 8.0  # ending waits this long for the words of the last message
CATCH_S = 120.0  # Load New Deliveries gives up after this (a part that never settles)
LOAD_S = 240.0  # reading a part longer than this: the process hangs
LINE_POINTS = 48
PICTURE_MAX = 1600
MOMENTS = 4  # pictures of spoken "here"/"there" per message, at most (a cursor resting makes none)
MOMENT_GAP_S = 1.5  # … not this close to a mark or another moment
TRACK_MAX = 400  # camera and cursor entries kept per message (track.json, for "look --at")
LOOK_PICTURES = 6  # pictures per look request, at most
LOOK_WAIT_S = 30.0  # a look request waits this long for a delivery that is still being loaded
CLICK_PX = 6  # a left press and release closer than this: a click (counts as having looked at the part)

# States of a part and how they look (Felix 10.12.): a light tint over the whole part (optionally also an outline on its
# own inner edge) – only while a Live Review runs (recording or waiting for answers) and "Show colors" is on.
# new: never looked at - flashes purple, stays purple · updated: a new version of a part you gave feedback on - flashes
# purple, then green · draft: in the message you are making (orange) · sent/working: being built (red) · seen: clicked
# once, nothing open - no color · approved: turquoise, only with "Show approved" · fixed: approved and taken into the
# scene for good (a copy outside the live folder, an ordinary mesh) - no longer a live part, never tinted
DRAFT, SENT, WORKING, APPROVED, NEW, SEEN, UPDATED, FIXED = (
    "draft", "sent", "working", "approved", "new", "seen", "updated", "fixed")
COLORS = {DRAFT: (1.0, 0.56, 0.10), SENT: (0.86, 0.20, 0.18), WORKING: (0.86, 0.20, 0.18), APPROVED: (0.10, 0.70, 0.76),
          NEW: (0.60, 0.32, 0.88), SEEN: (0.55, 0.55, 0.55), UPDATED: (0.20, 0.68, 0.32), FIXED: (0.10, 0.70, 0.76)}
STEADY = {DRAFT: 0.42, SENT: 0.34, WORKING: 0.34, NEW: 0.32, UPDATED: 0.32, APPROVED: 0.30}  # strength of the tint
FLASH_COLOR, FLASH_STRENGTH, FLASH_S = NEW, 0.65, 2.5  # a delivery flashes purple, then shows its state


_cleaned = False  # once per Mule: what earlier ones left behind


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def write_json(path, data):
    """In one piece: a reader sees the old file or the new one. (Windows refuses while someone reads: try again.)"""
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    for k in range(20):
        try:
            os.replace(tmp, path)
            return True
        except PermissionError:
            time.sleep(0.01)
    os.remove(tmp)
    return False


def read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


class Part:
    """A delivered component: one USD file, one object in the scene."""

    def __init__(self, name):
        self.name = name
        self.object = None  # id of its mesh in the core
        self.net = None  # what is shown (geometry.Geometry) - of a part with proxies its render form
        self.rays = None  # … prepared for view rays (selection.Triangles)
        self.proxy = None  # a part with proxies (USD purpose): (net, rays, information) of its proxy form, else None
        self.twin = None  # … the id of its proxy twin, as last seen (LiveSession._heal)
        self.away = None  # … the form _heal took away because the artist deleted the other one ("render" | "twin")
        self.version = 0  # shown
        self.latest = 0
        self.file = None  # archived file of the shown version
        self.info = {}  # triangles, parts, notes, up, meters (live_loader) of the shown version
        self.news = {}  # … of the newest one
        self.arrays = None  # folder of its arrays
        self.seen = False  # its file lay in parts/ during this session
        self.sha1 = None
        self.delivered = None  # stamp of the last delivery that was looked at (modification time, size)
        self.approved = 0  # this version is accepted
        self.reviewed = 0  # the artist has clicked this version (or a later one)
        self.error = None
        self.by = self.note = ""
        self.arrived = -1e9
        self.flash = None  # (state, start)
        self.gone_since = None

    def as_status(self, state, held=False, fixed=0):
        info = self.news or self.info
        out = {**({"fixed_version": fixed} if fixed else {}), "version": self.latest, "shown_version": self.version or None, "held": held, "state": state,
               "approved_version": self.approved or None, "file": self.file, "triangles": info.get("triangles"),
               "instances": info.get("instances") or None,
               "sha1": self.sha1, "delivered": self.delivered, "reviewed_version": self.reviewed}
        if info.get("notes"):
            out["notes"] = info["notes"]
        if self.error:
            out["error"] = self.error
        return out


class Message:
    """Feedback that was sent: which parts are still open."""

    def __init__(self, fid, parts, created=""):
        self.id, self.parts, self.created = fid, list(parts), created
        self.open = set(parts)  # parts without an answer (a message without a part: open until done)
        self.elsewhere = False  # answered with another part
        self.taken = None
        self.done = None

    def settle(self, names):
        """These parts were delivered as an answer. A part the message is not about (the shed that was asked for while
        clicking on the crane) settles all of it."""
        self.elsewhere = self.elsewhere or bool(set(names) - set(self.parts))
        self.open -= set(names)

    @property
    def closed(self):
        return self.done is not None or self.elsewhere or bool(self.parts) and not self.open

    @property
    def state(self):
        return "answered" if self.closed else WORKING if self.taken else SENT


class LiveFolder:
    """The folder between Mule and the agents: what is in it, and who wrote what."""

    def __init__(self, path):
        self.path = os.path.abspath(path)
        for d in ("parts", "versions", "feedback"):
            os.makedirs(os.path.join(self.path, d), exist_ok=True)
        for f in KIT_FILES:
            shutil.copyfile(os.path.join(KIT, f), os.path.join(self.path, f))
        self.parts = {}  # name -> Part
        self.messages = {}  # id -> Message
        self.said_back = ""  # last answer in words (done.json)
        self.retired = {}  # name -> when an agent took the part out of the live view (mule_live.py retire)
        self._load()

    def sub(self, *names):
        return os.path.join(self.path, *names)

    def _load(self):
        """States of earlier sessions."""
        status = read_json(self.sub("status.json")) or {}
        self.retired = {str(k): v for k, v in (status.get("retired") or {}).items()}
        for name, d in (status.get("parts") or {}).items():
            if not isinstance(d, dict) or not live_loader.versions(self.sub("versions", name)):
                continue
            p = self.parts[name] = Part(name)
            p.latest = live_loader.versions(self.sub("versions", name))[-1][0]
            p.approved = int(d.get("approved_version") or 0)
            p.reviewed = int(d.get("reviewed_version") or 0)
            p.sha1 = d.get("sha1")
        for n in os.listdir(self.sub("feedback")):  # complete, but Mule ended before it could be renamed
            if re.fullmatch(r"\.F\d{3,}", n) and os.path.isfile(self.sub("feedback", n, "message.md")):
                try:
                    os.rename(self.sub("feedback", n), self.sub("feedback", n[1:]))
                except OSError:
                    pass
        for fid in sorted(os.listdir(self.sub("feedback"))):
            if fid.startswith("."):
                continue
            data = read_json(self.sub("feedback", fid, "feedback.json"))
            if data is None:
                continue
            m = self.messages[fid] = Message(fid, [c["name"] for c in data.get("parts", ())], data.get("created", ""))
            m.settle(read_json(self.sub("feedback", fid, "answered.json")) or {})
        self.look_at_feedback()

    def retirements(self):
        """{name: (record file, data)} of the parts agents took out of the live view (retire/<name>.json)."""
        out = {}
        try:
            names = os.listdir(self.sub("retire"))
        except OSError:
            return out
        for n in names:
            name, ext = os.path.splitext(n)
            if ext.lower() == ".json" and not name.startswith((".", "~")) and name.strip():
                data = read_json(self.sub("retire", n))
                if data is not None:
                    out[name] = (self.sub("retire", n), data)
        return out

    def deliveries(self):
        """{name: (file, (modification time, size))} of what lies in parts/ – of two files with one name the newer."""
        out = {}
        try:
            entries = list(os.scandir(self.sub("parts")))
        except OSError:
            return None
        for e in entries:
            name, ext = os.path.splitext(e.name)
            if ext.lower() not in USD or name.startswith((".", "~")) or not name.strip():
                continue
            try:
                st = e.stat()
            except OSError:
                continue
            stamp = (st.st_mtime_ns, st.st_size)
            if st.st_size and (name not in out or stamp > out[name][1]):
                out[name] = (e.path, stamp)
        return out

    def note_for(self, name, stamp):
        """The note beside the delivery with this stamp, taken out of parts/ -> dict. mule_live.py names the note after the
        delivery (crane.<time>.json), written by hand it is crane.json. Deliveries that were overwritten before Mule could
        look: what they answered is answered by this one."""
        out, answers = None, []
        found = []
        for n in os.listdir(self.sub("parts")):
            hit = re.fullmatch(re.escape(name) + r"(?:\.(\d{12,}))?\.json", n)
            if hit and (hit.group(1) is None or int(hit.group(1)) <= stamp[0]):
                found.append((int(hit.group(1) or 0), n))
        for _t, n in sorted(found):
            data = read_json(self.sub("parts", n))
            if data is None:
                continue
            answers += [str(a) for a in data.get("answers") or ()]
            out = data
            try:
                os.remove(self.sub("parts", n))
            except OSError:
                pass
        return None if out is None else {**out, "answers": list(dict.fromkeys(answers))}

    def look_at_feedback(self):
        """What the agents wrote about messages -> did something change?"""
        changed = False
        for m in self.messages.values():
            if m.closed:
                continue
            if m.taken is None:
                m.taken = read_json(self.sub("feedback", m.id, "taken.json"))
                changed |= m.taken is not None
            m.done = read_json(self.sub("feedback", m.id, "done.json"))
            if m.done is not None:
                changed = True
                text = " ".join(str(m.done.get("text") or "").split())
                if text:
                    self.said_back = f"{m.id}: {text[:400]}"  # (the panel shows it)
        return changed

    def open_for(self, name):
        """Messages about this part that are still waiting for an answer."""
        return [m for m in self.messages.values() if not m.closed and name in m.open]

    def answered(self, name, version, answers=None):
        """A new version of the part is there: which messages does it answer? answers: ids named by the agent, also of
        messages about something else (None: it named nothing at all – then everything open about this part)."""
        for m in self.open_for(name) if answers is None else [m for m in self.messages.values() if m.id in answers]:
            if not m.closed:
                m.settle([name])
                path = self.sub("feedback", m.id, "answered.json")
                write_json(path, {**(read_json(path) or {}), name: version})

    def next_id(self):
        taken = [int(n[1:]) for n in os.listdir(self.sub("feedback")) if re.fullmatch(r"F\d{3,}", n)]
        return f"F{max(taken, default=0) + 1:03d}"

    def put(self, data, files):
        """Write a message in one piece -> Message. files: {name: bytes or source path}."""
        fid = self.next_id()
        tmp = self.sub("feedback", f".{fid}")
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        for name, src in files.items():
            if isinstance(src, bytes):
                with open(os.path.join(tmp, name), "wb") as f:
                    f.write(src)
            elif os.path.isfile(src):
                shutil.copyfile(src, os.path.join(tmp, name))
        data = {"id": fid, "created": now(), **data}
        with open(os.path.join(tmp, "feedback.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        with open(os.path.join(tmp, "message.md"), "w", encoding="utf-8") as f:
            f.write(message_text(data))
        for k in range(20):  # (Windows refuses while anyone has a file in it open)
            try:
                os.rename(tmp, self.sub("feedback", fid))
                break
            except OSError:
                if k == 19:
                    raise
                time.sleep(0.02)
        m = self.messages[fid] = Message(fid, [c["name"] for c in data["parts"]], data["created"])
        return m

    def in_use(self):
        """Does another Mule show this folder right now?"""
        s = read_json(self.sub("status.json")) or {}
        return s.get("mule") == "running" and s.get("pid") not in (None, os.getpid()) and _alive(int(s["pid"]))

    def save(self, state, running=True, held=lambda name: False, fixed=lambda name: 0):
        """status.json for the agents (and for the next session)."""
        write_json(self.sub("status.json"), {
            "mule": "running" if running else "closed", "pid": os.getpid(), "updated": now(),
            "parts": {n: p.as_status(state(p), held(n), fixed(n)) for n, p in sorted(self.parts.items()) if p.latest or p.error},
            "retired": dict(sorted(self.retired.items())),
            "feedback": {m.id: {"state": m.state, "parts": m.parts} for m in self.messages.values()}})


def _remove_file(path):
    try:
        os.remove(path)
    except OSError:
        pass


def color_name(text):
    """"#rrggbb" of the marker pen -> its name for the agent ("magenta"), or the code."""
    names = {review.hex_color(rgb): name.lower() for rgb, name in review.MARK_COLORS}
    return names.get(text or review.hex_color(review.MARK_COLOR), text)


def message_text(d):
    """A message as short text for an agent: what was said, where it was pointed, which pictures."""
    num = lambda p: "(" + ", ".join(f"{x:.3f}" for x in p) + ")"
    lines = [f"# {d['id']} – " + (", ".join(f"{c['name']} (v{c['version']})" for c in d["parts"]) or "the whole scene"), ""]
    if d.get("text"):
        lines += ["Said: " + d["text"], ""]
    if d.get("typed"):
        lines += ["Written: " + d["typed"], ""]
    if not d.get("text") and not d.get("typed"):
        lines += ["(no words – look at the marks" + (", the voice is in voice.wav" if d.get("voice") else "") + ")", ""]
    for c in d["parts"]:
        if c.get("version") != c.get("latest"):
            lines.append(f"The artist looked at v{c['version']} of {c['name']}; v{c['latest']} had already arrived.")
        if c.get("moved"):
            lines.append(f"The artist moved {c['name']} in Mule; matrix local -> world (Mule's axes): {c['moved']}")
    for m in d["marks"]:
        what = f"Mark {m['n']}" + (f" (a stroke the artist drew over it in {color_name(m.get('color'))}, in "
                                   f"{d.get('strokes_picture') or 'the picture'} and as points in feedback.json)"
                                   if m.get("stroke") is not None else " (a picture the artist painted on)"
                                   if m.get("sketch") else "")
        if m.get("part"):
            what += f" on {m['part']}" + (f", {m['prim']}" if m.get("prim") else "")
            what += f", at {num(m['point_in_file'])} in the file's own space" if m.get("point_in_file") else ""
        elif m.get("object"):
            what += f" on the artist's own „{m['object']}“"
        elif m.get("picture_on_board"):
            what += f" on a picture on a note board ({m['picture_on_board']})"
        else:
            what += " on empty space"
        if m.get("part") and d["parts"] and m["part"] != d["parts"][0]["name"]:
            what += " – only pointed at as an example, the message is not about it"
        if m.get("said"):
            what += f" – while saying: „{m['said']}“"
        lines.append(f"- {what}" + (f" – picture: {m['image']}" if m.get("image") else ""))
    for s in d.get("drawn", ()):
        lines.append(f"- The artist drew a line from {num(s['points'][0])} to {num(s['points'][-1])} "
                     f"({len(s['points'])} points in feedback.json, Mule's axes: Y up, meters)")
    for m in d.get("moments", ()):
        lines.append(f"- At {m['t']:g} s the artist said „{m['word']}“ with the cursor at the ring – picture: {m['image']}")
    if d.get("view"):
        lines.append(f"- The view with what was drawn: {d['view']}")
    if d.get("strokes_picture"):
        lines.append(f"- All strokes of this message together, as the artist saw them: {d['strokes_picture']} (they "
                     "tell one improvement together)")
    lines += ["", "To see your next version from these views: python mule_live.py look " + d["id"]
              + (" (--at SECONDS: any moment of the message, times as in feedback.json)" if d.get("track") else "")]
    return "\n".join(lines) + "\n"


# --- Processes of its own ------------------------------------------------------------------------------------------
def _python_window_free():
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return w if os.name == "nt" and os.path.isfile(w) else exe


def loader_command():
    if getattr(sys, "frozen", False):
        return [sys.executable, live_loader.ARGUMENT]
    return [_python_window_free(), "-m", "sketch_machine.live_loader"]


def whisper_command():
    py = review.whisper_python()
    if py is None:
        return None
    return [py, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "review_transcribe.py"), "--serve", review.MODEL]


class Worker(QObject):
    """A process that answers one JSON line per JSON line, in a thread of its own. A job that kills it is answered with
    an error; the next job starts it anew."""
    answer = Signal(object, object)  # job, answer

    def __init__(self, command, parent=None, finish=None, greets=False):
        super().__init__(parent)
        self.command, self.finish, self.greets = command, finish, greets
        self.jobs, self.proc, self.stopped = queue.Queue(), None, False
        self.since = None  # the running job began (monotonic)
        threading.Thread(target=self._run, daemon=True).start()

    def put(self, job):
        self.jobs.put(job)

    def look_after(self, seconds):
        """A job that takes longer than this hangs: end the process, the job is answered with an error."""
        since = self.since
        if since is not None and time.monotonic() - since > seconds and self.proc is not None:
            self.proc.kill()

    def start_process(self):
        self.jobs.put(None)

    def stop(self):
        self.stopped = True
        self.jobs.put(None)
        if self.proc is not None:
            self.proc.kill()

    def _open(self):
        if self.proc is not None and self.proc.poll() is None:
            return
        from .core import precompute
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.proc = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     cwd=root, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        precompute._bind_to_mule(self.proc)
        if self.greets and not self.proc.stdout.readline():
            raise OSError("the process did not start")

    def _run(self):
        while not self.stopped:
            job = self.jobs.get()
            if self.stopped:
                return
            try:
                self._open()
                if job is None:
                    continue
                self.since = time.monotonic()
                send = {k: v for k, v in job.items() if not k.startswith("_")}
                self.proc.stdin.write((json.dumps(send) + "\n").encode())
                self.proc.stdin.flush()
                line = self.proc.stdout.readline()
                if not line:
                    raise OSError("the process ended")
                reply = json.loads(line)
                if self.finish is not None:
                    reply = self.finish(job, reply)
            except Exception as exc:  # noqa: BLE001 - the thread goes on, the job is answered
                if self.proc is not None:
                    self.proc.kill()
                reply = {"ok": False, "why": "broken", "error": str(exc)[-300:], "died": True}
            self.since = None
            if job is not None and not self.stopped:
                self.answer.emit(job, reply)


def arrays_to_net(job, reply):
    """(thread) The arrays of the loader as the geometry block of the object and its rays: read through the file system
    (mmap), so nothing is copied twice and only what is looked at stays in memory. A file with proxies: the same for its
    proxy form ("_proxy": (net, rays, information))."""
    if not reply.get("ok"):
        return reply
    net, rays = _net_of(job["out"], reply)
    proxy = reply.get("proxy")
    if proxy:
        proxy = (*_net_of(os.path.join(job["out"], live_loader.PROXY_DIR), proxy), proxy)
    return {**reply, "_net": net, "_rays": rays, "_proxy": proxy or None}


def _net_of(folder, info):
    names = live_loader.ARRAYS + (live_loader.SCATTER if info.get("scatter") else ())
    a = {k: np.asarray(np.load(os.path.join(folder, k + ".npy"), mmap_mode="r")) for k in names}
    net = live_loader.to_geometry(a, info)
    rays = None
    if len(a["faces"]):
        rays = selection.Triangles.__new__(selection.Triangles)
        for k in ("v0", "e1", "e2", "lo", "hi"):
            setattr(rays, k, a[k])
        rays.box = (rays.lo.min(axis=0), rays.hi.max(axis=0))
    return net, rays


# --- The running live review ---------------------------------------------------------------------------------------
class Draft:
    """The message being made: from the first mark until it is sent."""

    def __init__(self, t):
        self.start = t  # first click (seconds of the recording)
        self.marks = []  # log entries of the marks
        self.typed = ""

    def parts(self, live):
        """The part the message is about: the first one marked (a message per part – what is marked on others is
        pointed at as an example, the agent working on them is not stopped)."""
        return next(([m["part"]] for m in self.marks if m.get("part")), [])

    def others(self):
        """Other parts marked as well (only pointed at)."""
        first = self.parts(None)
        return [n for n in dict.fromkeys(m["part"] for m in self.marks if m.get("part")) if n not in first]

    def count(self, kind):
        return sum(1 for m in self.marks if (m.get("stroke") is not None) == (kind == "stroke")
                   and bool(m.get("sketch")) == (kind == "sketch"))


class LiveSession(QObject):
    changed = Signal()  # states, draft, switches: panel and bar look again
    said = Signal(str)  # for the status bar
    delivered = Signal(str, int, list)  # a new version is shown: part, version, messages it answers
    align_offer = Signal(float)  # the first delivery in this scene is this many times as large as the sketch

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.active = False  # watching the folder (recording, or winding down after Stop)
        self.recording = False  # the live review records: marks and words become messages
        self.winding = False  # stopped, but messages are still open: deliveries and answers keep coming in (end())
        self.catching = False  # "Load New Deliveries": no review, only what is new in the folder, then it ends by itself
        self.watching = False  # "Watch Live Folder": like catching, but stays on until switched off (Felix 05.12.)
        self._caught, self._catch_t, self._pending = 0, 0.0, set()
        self.folder = None
        self.scene = None
        self.draft = None
        self.follow = True  # swap parts as they arrive (off: collect them)
        self.show_colors = True  # "Show colors": the states as a tint while a Live Review runs
        self.show_approved = False  # approved parts turquoise (off: like seen)
        self.outline = False  # also an outline on the inner edge of the part
        self._press = None  # (viewport, position) of a left press: a click on a part counts as looked at
        self.sending = []  # messages waiting for their transcript: [{"parts", …}]
        self.ready = {}  # name -> loaded answer that waits for its swap
        self.root = None
        self._asked = set()  # names being loaded
        self._busy = {}  # name -> look again after this time
        self._stamps = {}  # name -> stamp at the last look
        self._saved_at = 0.0
        self._last_end = 0.0  # seconds of the recording: what was said before belongs to an earlier message
        self._lines = []  # lines drawn since (log entries)
        self._targets = []
        self._track = []  # camera and cursor of the recording (for moments and "look --at")
        self._looks = {}  # token of a look request -> when it was first seen
        self._cache = None
        self._old_caches = []
        self._resume_watch = None  # (folder, scene): watching that a Live Review interrupted
        self._align_check = False  # the first deliveries into this scene: compare their size with the sketch
        self.tidier, self.tidied = None, []  # the last tidying of versions/ (thread) and what it deleted
        self._shown = {}  # (scene, object id) -> what the loader made of the shown version (kept beyond one session)
        self._fixed = {}  # name -> (object id, version) of parts taken into the scene for good (_refresh_fixed)
        self._count = 0
        self._proxy_index = (None, {})  # ((core, rev), {part name: [proxy mesh ids]}) - _proxies
        self._dirty_status = False
        self._stopping = False
        self.loader = self.ears = None
        self._scan = QTimer(self, interval=SCAN_MS)
        self._scan.timeout.connect(self.look)
        self._apply = QTimer(self, interval=APPLY_MS)
        self._apply.timeout.connect(self._swap_next)
        self._flash = QTimer(self, interval=50)
        self._flash.timeout.connect(self._tint)
        global _cleaned
        if not _cleaned:
            _cleaned = True
            threading.Thread(target=clean_old_caches, daemon=True).start()

    # --- on and off ---
    def start(self, path, record=True):
        # a Live Review started while watching: watching comes back on when it is over (Felix 07.12.)
        prior, self._resume_watch = self._resume_watch, None  # (the end() just below must not bring it back yet)
        resume = self.folder.path if self.active and self.watching and record else None
        if self.active:
            self.end()
        if record:
            self._resume_watch = (resume, self.window.viewport.scene) if resume else prior
        folder = LiveFolder(path)
        if folder.in_use():
            raise OSError(tr("another Mule window is showing it"))
        self.folder = folder
        self.scene = self.window.viewport.scene
        self.active, self.draft, self.ready, self.sending = True, None, {}, []
        self.recording, self.winding, self.catching, self.watching = bool(record), False, False, False
        self._asked, self._busy, self._lines, self._targets, self._last_end = set(), {}, [], [], 0.0
        self._track, self._looks = [], {}
        clean_old_caches()
        self._cache = os.path.join(tempfile.gettempdir(), f"mule_live_{os.getpid()}")
        os.makedirs(self._cache, exist_ok=True)
        self._adopt()
        self._align_check = not getattr(self.scene, "align_asked", False) and not any(
            o.kind == "mesh" and o.settings.get("live") for o in self.core.objects.values())
        self.loader = Worker(loader_command(), self, finish=arrays_to_net)
        self.loader.answer.connect(self._loaded)
        rv = self.window.review
        if record:
            if rv.active:
                rv.stop(transcribe=False)
            rv.listener = self._hear
            rv.stroke_pictures = False  # (strokes: one picture with all of them when the message is sent)
            rv.start()
            self._open_ears()
        QApplication.instance().installEventFilter(self)
        review.warm_picking(self.window.viewport)  # (clicks on parts answer at once)
        self._scan.start()
        self._apply.start()
        self.look()
        self._save()
        self.changed.emit()

    def catch_up(self, path):
        """Load New Deliveries (Felix 05.12.): bring in what the agents delivered while no Live Review ran – without
        recording, marking or a sentence for the agents. Ends by itself when nothing new is left (end())."""
        self.start(path, record=False)
        remember_live(getattr(self.window, "location", None), path)
        self.catching, self._caught, self._catch_t = True, 0, time.monotonic()
        self.said.emit(tr("Looking for new deliveries in {0} …").format(short_folder(path)))
        self.changed.emit()

    def watch(self, path):
        """Watch Live Folder (Felix 05.12.): the scene is open to look at, no review runs – everything the agents
        deliver comes in by itself (same quick look as a Live Review, nothing recorded or sent) until switched off."""
        self.catch_up(path)
        self.watching = True
        self.said.emit(tr("Watching {0} – new deliveries come in by themselves").format(short_folder(path)))
        self.changed.emit()

    def _open_ears(self):
        """The speech recognition (also if it is set up while the live review runs)."""
        rv = self.window.review
        if self.ears is None and rv.active and rv.audio is not None and rv.audio.ok:
            cmd = whisper_command()
            if cmd is not None:
                self.ears = Worker(cmd, self, greets=True)
                self.ears.answer.connect(self._understood)
                self.ears.start_process()  # load the model now, not at the first message

    def stop(self):
        """Stop Live Review: no more recording or marking. While messages are still open, Mule keeps watching the folder
        (winding down): what the agents deliver is still swapped in, their answers still show. It ends by itself when
        every message is answered, or by hand (end(); a second Stop)."""
        if not self.active or self._stopping:
            return
        if not self.recording:
            return self.end()
        self._stop_recording()
        left = self.open_messages()
        if not left:
            return self.end()
        self.winding = True
        self._save()
        self.said.emit(tr("Live Review stopped – Mule keeps loading what the agents still deliver ({0} open "
                          "message(s))").format(left))
        self.changed.emit()

    def open_messages(self):
        """Messages no agent has answered yet."""
        return sum(1 for m in self.folder.messages.values() if not m.closed) if self.folder is not None else 0

    def _stop_recording(self):
        self._stopping = True
        self._flash.stop()
        if self.draft is not None:  # nothing the artist said gets lost: an open message is sent …
            self.send()
        end = time.monotonic() + STOP_WAIT_S
        while self.sending and self.ears is not None and time.monotonic() < end:  # … with its words, if they come soon
            QApplication.processEvents(QEventLoop.ExcludeUserInputEvents, 50)
        for s in list(self.sending):
            self._write(s, None)
        rv = self.window.review
        rv.listener = None
        rv.stroke_pictures = True
        QApplication.instance().removeEventFilter(self)
        self.draft = None
        if rv.active:
            rv.stop(transcribe=False)
        if self.ears is not None:
            self.ears.stop()
        self.ears = None
        self.recording = self._stopping = False
        self._tint()

    def end(self):
        """Stop watching the folder (what arrives later loads at the next live review)."""
        if not self.active or self._stopping:
            return
        if self.recording:
            self._stop_recording()
        self._scan.stop()
        self._apply.stop()
        self._flash.stop()
        self.active = self.winding = self.catching = self.watching = False
        if self.loader is not None:
            self.loader.stop()
        self.loader = None
        self.ready = {}
        self.folder.save(self.state, running=False)
        self.window.viewport.ws.live_outline = {}
        self.window.viewport.ws.live_tint = {}
        for vp in self.window.viewport.ws.viewports:
            vp._meshes_dirty = True
        self.window.viewport.update()
        self.changed.emit()
        self._tidy_versions()
        resume, self._resume_watch = self._resume_watch, None
        if resume is not None and resume[1] is self.window.viewport.scene:
            QTimer.singleShot(0, lambda: self._watch_again(*resume))

    def _tidy_versions(self):
        """At the end of a session: versions/ let go of what nobody can go back to any more (tidy_versions) – in the
        background; what this scene shows now, accepted versions and those of open messages stay."""
        folder, basis = self.folder, getattr(self.scene, "basis", None) or ""
        keep = [os.path.join(basis, o.settings["path"]) for o in self.core.objects.values()
                if o.kind == "mesh" and o.settings.get("path")]
        for p in folder.parts.values():
            have = dict(self.versions(p.name))
            keep += [p.file, have.get(p.approved), have.get(p.version)]
        for m in folder.messages.values():
            if not m.closed:
                data = read_json(folder.sub("feedback", m.id, "feedback.json")) or {}
                keep += [d.get("file") for d in data.get("parts") or () if isinstance(d, dict)]
        location = getattr(self.window, "location", None) if getattr(self.window, "path", None) else None
        if not location:
            return  # (a scene not saved yet: its backups lie among those of every unsaved scene – nothing goes)
        places = {os.path.dirname(location)}
        root = project.find(location)
        if root:
            places.add(project.mule_folder(root))
        try:
            d = json.loads(prefs.settings().value("live_folders") or "{}")
        except (TypeError, ValueError):
            d = {}
        places |= {os.path.dirname(k) for k, v in (d.items() if isinstance(d, dict) else ())
                   if os.path.normcase(os.path.abspath(v)) == os.path.normcase(folder.path)}
        def run():
            self.tidied = tidy_versions(folder.path, keep, scene_files(sorted(places)))
        self.tidier = threading.Thread(target=run, daemon=True)
        self.tidier.start()

    def _watch_again(self, path, scene):
        if self.active or self.window.viewport.scene is not scene or not os.path.isdir(os.path.join(path, "parts")):
            return
        try:
            self.watch(path)
        except OSError:
            pass

    def prompt(self):
        """What the artist pastes into the chat with the agent."""
        return tr("Live review with Mule: read {0} first, deliver every part there and react to my feedback until I say stop.") \
            .format(os.path.join(self.folder.path, "README.md"))

    # --- parts in the scene ---
    @property
    def core(self):
        return self.scene.core

    def _adopt(self):
        """Parts of this folder that are already in the scene (saved with it, or from a session before)."""
        self._refresh_fixed()
        self.root = next((o.id for o in self.core.objects.values() if o.kind == "null" and o.settings.get("live_root")), None)
        for o in self.core.objects.values():
            name = o.settings.get("live") if o.kind == "mesh" and o.settings.get("purpose") != "proxy" else None
            if name and name not in self.folder.retired and self._from_here(o):
                p = self.folder.parts.setdefault(name, Part(name))
                p.object = p.object or o.id
                # Read in a session before in this Mule and still shown: taken as it is – not every part read again at
                # each start (harbour 05.12.: 45 parts, 1 GB, read anew at every Live Review / Load New Deliveries)
                s = self._shown.get((id(self.scene), o.id))
                if (p.net is None and p.object == o.id and s is not None and s["scene"]() is self.scene and o.geo is not None
                        and o.geo.net is s["net"]):
                    p.net, p.rays, p.info, p.version, p.file, p.arrays, p.proxy = (
                        s["net"], s["rays"], s["info"], s["version"], s["file"], s["arrays"], s.get("proxy"))
                    self._rays(o.id, p.net, p.rays)
        # what no object shows any more is let go (its arrays are deleted as soon as nothing maps them)
        for (sid, oid), s in list(self._shown.items()):
            mine = s["scene"]() is self.scene
            o = self.core.objects.get(oid) if mine else None
            if s["scene"]() is None or mine and (o is None or o.geo is None or o.geo.net is not s["net"]):
                del self._shown[(sid, oid)]
                if s["arrays"] and all(p.arrays != s["arrays"] for p in self.folder.parts.values()):
                    self._old_caches.append(s["arrays"])
        self._tidy()

    def _from_here(self, o):
        """Does this mesh come from this folder (also if scene and folder were moved together)?"""
        path = os.path.normpath(os.path.join(getattr(self.scene, "basis", None) or "", o.settings.get("path") or ""))
        mine = self.folder.sub("versions", str(o.settings["live"]), os.path.basename(path))
        return os.path.normcase(os.path.abspath(path)) == os.path.normcase(mine) or not os.path.isfile(path) and os.path.isfile(mine)

    def look(self):
        """Look into the folder: deliveries, what the agents say; and whether the scene still shows what it should."""
        if not self.active:
            return
        if self.window.viewport.scene is not self.scene:  # another scene was opened
            self._resume_watch = None
            self.said.emit(tr("Live review ended: another scene is open"))
            return self.end()
        self._retire_asked()
        found = self.folder.deliveries()
        if found is None:
            return
        t = time.monotonic()
        self._pending = {n for n, (_, stamp) in found.items()
                         if (self.folder.parts.get(n) is None or self.folder.parts[n].delivered != list(stamp))}
        for name, (path, stamp) in found.items():
            if self.folder.retired.pop(name, None) is not None:  # delivered again after it was retired: a part again
                self._dirty_status = True
            p = self.folder.parts.get(name)
            if p is None:
                p = self.folder.parts[name] = Part(name)
            p.gone_since, p.seen = None, True
            if p.delivered == list(stamp) or name in self._asked or self._busy.get(name, 0) > t:
                continue
            if self._stamps.get(name) != stamp:  # two looks in a row the same: nobody is writing any more
                self._stamps[name] = stamp
                continue
            self._asked.add(name)
            self._count += 1
            self.loader.put({"do": "take", "src": path, "versions": self.folder.sub("versions", name), "known": p.sha1,
                             "out": os.path.join(self._cache, str(self._count)), "_name": name, "_stamp": list(stamp)})
        for name, p in list(self.folder.parts.items()):
            if name in found or name in self._asked:
                continue
            p.gone_since = p.gone_since or t
            if p.seen and t - p.gone_since > GONE_S and p.object is not None and not self.holds(name) and not self.core.open:
                self._remove(p)
        self.loader.look_after(LOAD_S)
        if hasattr(self.ears, "look_after"):
            self.ears.look_after(TEXT_WAIT_S)
        if self.folder.look_at_feedback():
            self._dirty_status = True
        self._restore()
        self._answer_looks()
        if self._dirty_status:
            self._save()
            self._tint()
            self.changed.emit()
        elif t - self._saved_at > ALIVE_S:
            self._save()
            if self.recording:
                self._open_ears()
        if self._align_check and not self._pending and not self.ready and not self._asked                 and any(p.net is not None for p in self.folder.parts.values()):
            self._align_check = False  # (once per scene: when the first loading has settled)
            self.scene.align_asked = True
            k = align_scale.factor(self.core, self.window.viewport._extent)
            if align_scale.off(k):
                QTimer.singleShot(0, lambda: self.align_offer.emit(k))
        if self.winding and not self.open_messages() and not self.ready and not self._asked:
            self.said.emit(tr("Live Review ended: every message is answered"))
            self.end()
        elif self.catching and not self.watching and (not self._pending and not self.ready and not self._asked or t - self._catch_t > CATCH_S):
            n = self._caught
            self.end()
            self.said.emit(tr("{0} new part(s) loaded").format(n) if n else tr("Nothing new in the live folder"))

    def _loaded(self, job, r):
        name = job["_name"]
        self._asked.discard(name)
        if not self.active:
            return
        if name in self.folder.retired:  # (retired while it was being read)
            self._old_caches.append(job["out"])
            return
        p = self.folder.parts.setdefault(name, Part(name))
        if job["do"] == "take":
            if not r["ok"] and r["why"] == "busy":
                self._busy[name] = time.monotonic() + 0.5
                return
            p.delivered = list(r.get("stamp") or job["_stamp"])  # (what was read may be newer than what was seen)
            if not r["ok"] and r["why"] == "same":
                p.error = None
                self._dirty_status = True
                note = self.folder.note_for(name, p.delivered)
                if note:
                    self.folder.answered(name, p.latest, note["answers"])
                if p.net is None:  # known from an earlier session: show the newest version again
                    self.show_version(name, None)
                return
        if not r["ok"]:
            p.error = r.get("error") or "?"
            self._dirty_status = True
            self.said.emit(tr("“{0}” cannot be read: {1}").format(name, p.error))
            if job["do"] == "take":
                have = self.versions(name)
                if r.get("died") and have and have[-1][0] > p.latest:  # it brought the process down: no version
                    try:
                        os.replace(have[-1][1], have[-1][1] + ".unreadable")
                    except OSError:
                        pass
                if p.net is None:  # the last good one
                    self.show_version(name, None)
            return None
        if job["do"] == "take":
            p.error = None
            p.latest, p.sha1 = r["version"], r["sha1"]
            p.news = {k: r[k] for k in ("triangles", "notes")}
            note = self.folder.note_for(name, p.delivered)
            r["_note"] = note
            self._keep_note(name, r["version"], note)
            self.folder.answered(name, p.latest, None if note is None else note["answers"])
        if self.fixed_version(name):  # taken into the scene for good: archived, shown after "Make Live Again"
            self._old_caches.append(job["out"])
            self._dirty_status = True
            self.changed.emit()
            return None
        r["_new"] = job["do"] == "take"
        r["_out"] = job["out"]
        if job.get("_hold"):
            r["_wanted"] = True
        if name in self.ready:  # (never shown)
            self._old_caches.append(self.ready[name]["_out"])
        self.ready[name] = r
        self._dirty_status = True
        self.changed.emit()

    def _keep_note(self, name, version, note):
        if note:
            write_json(self.folder.sub("versions", name, f"v{version:03d}.json"), note)

    def holds(self, name):
        """Is this part not to be swapped now: the artist is just talking about it."""
        return self.draft is not None and name in self.draft.parts(self)

    def waiting(self):
        """Names of the parts that have arrived and are not shown yet."""
        return [n for n, r in self.ready.items() if r["_new"]]

    def _swap_next(self):
        if not self.active or not self.ready or QApplication.mouseButtons() != Qt.NoButton:
            return
        for name, r in self.ready.items():
            if not self.holds(name) and (self.follow or r.get("_wanted") or self.winding or self.catching):
                break
        else:
            return
        del self.ready[name]
        self.core.when_idle(lambda: self._swap(name, r))

    def _swap(self, name, r):
        """Show a loaded version: the same object gets the new triangles – what points at it stays."""
        if not self.active:
            return
        if self.fixed_version(name):  # (fixed while it waited)
            self._old_caches.append(r["_out"])
            return self._tidy()
        core, p = self.core, self.folder.parts[name]
        clean = not self.scene.dirty
        proxy = r.get("_proxy")
        settings = {"path": r["file"].replace("\\", "/"), "live": name, **({"purpose": "render"} if proxy else {})}
        with core.quietly():
            self._make_root()
            if p.object is None or p.object not in core.objects:
                p.object = core.new_id()
                core.write(p.object, kind="mesh", name=hierarchy.unique_name(core, name, "mesh"), parent=self.root,
                           geo=model.Geo(net=r["_net"]), settings=settings)
            else:  # (a part the artist moved: the agent was told, the new version stands where it belongs)
                core.write(p.object, geo=model.Geo(net=r["_net"]), settings=settings,
                           **({"transform": model.ONE} if r["_new"] else {}))
            self._write_twin(p, proxy, settings, r["_new"])
        self._rays(p.object, r["_net"], r["_rays"])
        p.net, p.rays, p.version, p.file, p.proxy = r["_net"], r["_rays"], r["version"], r["file"], proxy
        p.info = {k: r[k] for k in ("triangles", "parts", "notes", "up", "meters")}
        self._shown[(id(self.scene), p.object)] = {"net": p.net, "rays": p.rays, "info": p.info, "version": p.version,
                                                   "file": p.file, "arrays": r["_out"], "scene": weakref.ref(self.scene),
                                                   "proxy": proxy}
        if r["_new"]:
            p.arrived = time.monotonic()
            note = r.get("_note") or {}
            p.by, p.note = str(note.get("by") or ""), str(note.get("note") or "")
            self._start_flash(p, NEW)
            self._caught += 1
            self.delivered.emit(name, int(r["version"]), [str(a) for a in note.get("answers") or ()])
        if clean:
            self.scene.saved = core.rev  # (a delivery alone is no reason to ask for saving: it lies in the folder)
        if p.arrays:
            self._old_caches.append(p.arrays)
        p.arrays = r["_out"]
        r = None
        self._tidy()
        self._dirty_status = True
        self.window.viewport._changed()
        self._tint()
        self.changed.emit()

    def _make_root(self):
        """The null "Live" above the parts (inside a quiet write or a step). It starts with the choice "proxy": live parts
        with proxies show their light form until the artist chooses otherwise (the Imports switch, or per part)."""
        if self.root is None or self.root not in self.core.objects:
            self.root = self.core.new_id()
            self.core.write(self.root, kind="null", name=hierarchy.unique_name(self.core, "Live", "null"),
                            settings={"kind": "null", "live_root": True, read.PURPOSE_KEY: "proxy"})

    def _proxies(self):
        """{part name: [ids of its proxy meshes from this folder]} - fixed by live name and form (never by where they
        hang: _heal puts them back), one pass per state of the scene (core.rev)."""
        core = self.core
        key = (id(core), core.rev, id(self.folder))
        if self._proxy_index[0] != key:
            out = {}
            for o in core.objects.values():
                name = o.settings.get("live") if o.kind == "mesh" and o.settings.get("purpose") == "proxy" else None
                if name and self._from_here(o):
                    out.setdefault(name, []).append(o.id)
            self._proxy_index = (key, out)
        return self._proxy_index[1]

    def _twin_among(self, p, ids):
        """Of the proxy meshes ids of part p its twin: the one beside its render mesh, else the oldest."""
        if not ids:
            return None
        o = self.core.objects.get(p.object)
        return next((i for i in ids if o is not None and self.core.objects[i].parent == o.parent), min(ids))

    def _twins(self):
        """{part name: object id of its proxy twin} - the proxy mesh of the part (USD purpose)."""
        index = self._proxies()
        return {p.name: t for p in self.folder.parts.values() if p.object in self.core.objects
                for t in [self._twin_among(p, index.get(p.name))] if t is not None}

    def twin_of(self, p):
        return self._twin_among(p, self._proxies().get(p.name)) if p.object in self.core.objects else None

    def _shown_object(self, p):
        """The object that shows the part now: its proxy twin while the view shows the proxy form, else its mesh."""
        twin = self.twin_of(p)
        if twin is not None and not read.purpose_hidden(self.core, self.core.objects[twin]):
            return twin
        return p.object

    def _write_twin(self, p, proxy, settings, new):
        """(inside a quiet write) A part with proxies: its proxy form as a twin beside its render form, both under a null
        of their own that holds the part's choice of form - kept over new versions, so the choice stays. Without
        proxies (no longer): twin and null go, the mesh takes the null's place."""
        core = self.core
        o = core.objects[p.object]
        twin = self.twin_of(p)
        p.away = None
        if proxy is None:
            if twin is not None:
                holder = core.objects.get(o.parent)
                for i in self._proxies().get(p.name, ()):
                    if i in core.objects:
                        core.remove(i)
                if holder is not None and holder.id != self.root:
                    core.write(p.object, parent=holder.parent if holder.parent is not None else self.root)
                    if not read.children(core, holder.id):
                        core.remove(holder.id)
            p.twin = None
            return
        own = {**settings, "purpose": "proxy"}
        if twin is None:
            twin = self._new_twin(p, proxy, own)
        else:
            core.write(twin, geo=model.Geo(net=proxy[0]), settings=own, **({"transform": model.ONE} if new else {}))
            self._rays(twin, proxy[0], proxy[1])
        p.twin = twin

    def _new_twin(self, p, proxy, settings, oid=None):
        """(inside a quiet write) The proxy twin of part p beside its render mesh - in a null of the part's own (made if
        the mesh hangs right under "Live" or at the top: it holds the part's choice of form)."""
        core = self.core
        o = core.objects[p.object]
        if o.parent is None or o.parent == self.root or o.parent not in core.objects:
            holder = core.new_id()
            core.write(holder, kind="null", name=hierarchy.unique_name(core, p.name, "null"),
                       parent=o.parent if o.parent is None or o.parent in core.objects else self.root,
                       settings={"kind": "null"})
            core.write(p.object, parent=holder)
        twin = oid if oid is not None and oid not in core.objects else core.new_id()
        core.write(twin, kind="mesh", name=hierarchy.unique_name(core, p.name + " proxy", "mesh"),
                   parent=core.objects[p.object].parent, transform=core.objects[p.object].transform,
                   geo=model.Geo(net=proxy[0]), settings=settings)
        self._rays(twin, proxy[0], proxy[1])
        return twin

    def _rays(self, oid, net, rays):
        if rays is None:  # (only scatter: its rays come with it)
            return
        model.derived(self.core.objects[oid], "auswahl.dreiecke", (net.vertices, net.faces), lambda: rays)

    def _restore(self):
        """Undo can bring back an older shape of a part (an older step remembered it): show the current one again. Or a
        whole part that has been replaced or taken away since: it goes again."""
        if self.core.open:
            return
        self._refresh_fixed()
        fixed = {oid for oid, _v in self._fixed.values()}
        for p in self.folder.parts.values():  # (redo of a fix, undo of an unfix: the object is an ordinary mesh again)
            if p.object in fixed:
                p.object = None
        mine = {p.object for p in self.folder.parts.values()}
        ghosts = []
        for o in list(self.core.objects.values()):
            if o.kind != "mesh" or not o.settings.get("live") or o.id in mine or not self._from_here(o) \
                    or o.settings.get("purpose") == "proxy":
                continue
            p = self.folder.parts.get(o.settings["live"])
            if p is not None and p.object not in self.core.objects and (p.net is not None or not p.seen):
                p.object = o.id
                mine.add(o.id)
            elif p is not None or o.settings["live"] in self.folder.retired:  # (a retired part: from a scene saved before)
                ghosts.append(o.id)
        # proxy meshes: of a part whose shown version has proxies (or is not read yet), else gone - where they hang and
        # how many there are is put right by _heal, never by deleting the part's form
        for name, ids in self._proxies().items():
            p = self.folder.parts.get(name)
            if p is None or p.net is not None and p.proxy is None:
                ghosts.extend(ids)
        if ghosts:
            clean = not self.scene.dirty
            with self.core.quietly():
                for oid in ghosts:
                    self.core.remove(oid)
            if clean:
                self.scene.saved = self.core.rev
            self.window.viewport._changed()
        self._heal()
        twins = self._twins()
        objects = self.core.objects
        wrong = [p for p in self.folder.parts.values() if p.net is not None and p.object in objects
                 and (objects[p.object].geo.net is not p.net
                      or p.proxy is not None and p.name in twins and objects[twins[p.name]].geo.net is not p.proxy[0])]
        if not wrong:
            return
        clean = not self.scene.dirty
        with self.core.quietly():
            for p in wrong:
                settings = {"path": p.file.replace("\\", "/"), "live": p.name, **({"purpose": "render"} if p.proxy else {})}
                self.core.write(p.object, geo=model.Geo(net=p.net), settings=settings)
                self._rays(p.object, p.net, p.rays)
                if p.proxy is not None and p.name in twins:
                    self.core.write(twins[p.name], geo=model.Geo(net=p.proxy[0]), settings={**settings, "purpose": "proxy"})
                    self._rays(twins[p.name], p.proxy[0], p.proxy[1])
        if clean:
            self.scene.saved = self.core.rev
        self.window.viewport._changed()

    def _heal(self):
        """A live part with proxies is its render mesh (p.object) and its proxy twin side by side in a null of their own.
        Undo and redo (quiet writes - the twin, its null - belong to no step), the outliner and deleting can split that:
        the structure is put back from the state (quietly), never by deleting a form silently:
        - twin and mesh in different places: the mesh goes back into the twin's null when it sits right beside it (undo
          to before the part had proxies), else the twin goes beside the mesh (moved in the outliner);
        - the twin takes the mesh's transform; a second proxy mesh of the part goes;
        - a form missing: deleted by the artist (p.twin known, not taken by us), the whole part goes - the other form is
          taken away too and comes back when undo brings back the deleted one (p.away); otherwise it is built anew."""
        core, index, todo = self.core, self._proxies(), []
        for p in self.folder.parts.values():
            if p.net is None or p.proxy is None or p.object is None:
                continue
            ids = [i for i in index.get(p.name, ()) if i in core.objects]
            o = core.objects.get(p.object)
            if o is not None and ids:
                t = core.objects[self._twin_among(p, ids)]
                if len(ids) > 1 or t.parent != o.parent or p.twin != t.id or p.away is not None or not (
                        t.transform is o.transform or np.array_equal(t.transform.matrix(), o.transform.matrix())):
                    todo.append((p, ids))
            elif o is not None or ids:
                todo.append((p, ids))
        if not todo:
            return
        clean = not self.scene.dirty
        with core.quietly():
            for p, ids in todo:
                self._heal_part(p, ids)
        if clean:
            self.scene.saved = core.rev
        self.window.viewport._changed()

    def _heal_part(self, p, ids):
        core = self.core
        settings = {"path": p.file.replace("\\", "/"), "live": p.name, "purpose": "render"}
        o = core.objects.get(p.object)
        if o is None:  # the render mesh is missing
            if p.away != "render":  # the artist deleted it: the part goes
                for i in ids:
                    core.remove(i)
                p.twin, p.away = (p.twin if p.twin in ids else min(ids)), "twin"
                return
            twin = p.twin if p.twin in ids else min(ids)  # undo brought back the twin the artist deleted: both again
            t = core.objects[twin]
            core.write(p.object, kind="mesh", name=hierarchy.unique_name(core, p.name, "mesh"), parent=t.parent,
                       transform=t.transform, geo=model.Geo(net=p.net), settings=settings)
            self._rays(p.object, p.net, p.rays)
            o = core.objects[p.object]
        elif not ids:  # the twin is missing
            if p.away != "twin" and p.twin is not None:  # the artist deleted it (the form he saw): the part goes
                core.remove(p.object)
                p.away = "render"
                return
            p.twin, p.away = self._new_twin(p, p.proxy, {**settings, "purpose": "proxy"}, p.twin), None
            return
        twin = self._twin_among(p, ids) if p.away is None or p.twin not in ids else p.twin
        for i in ids:
            if i != twin:
                core.remove(i)
        t = core.objects[twin]
        if t.parent != o.parent:
            home = core.objects.get(t.parent)
            if home is not None and home.kind == "null" and home.id != self.root and home.parent == o.parent:
                core.write(p.object, parent=home.id)  # (undo to before the part had proxies: back into its null)
            else:
                core.write(twin, parent=o.parent)
        o = core.objects[p.object]
        core.write(twin, transform=o.transform)
        p.twin, p.away = twin, None

    def _retire_asked(self):
        """Parts an agent took out of the live view (mule_live.py retire: merged into another part): the object leaves the
        scene - no undo step, as deliveries - the part leaves status.json; its versions stay in the archive, messages
        about it stay readable. A record older than a delivery of the same name is void (delivered again). While the
        part's file cannot be deleted yet (held open), the record waits for the next look - otherwise the file would come
        back as a new delivery."""
        for name, (record, data) in self.folder.retirements().items():
            if self.core.open:
                return  # (next look)
            try:
                at = os.stat(record).st_mtime_ns
            except OSError:
                continue
            delivered = (self.folder.deliveries() or {}).get(name)
            if delivered is not None and delivered[1][0] > at:
                _remove_file(record)
                continue
            left = [self.folder.sub("parts", name + ext) for ext in USD]  # (written by hand: the file may be there)
            for f in left:
                _remove_file(f)
            if any(os.path.exists(f) for f in left):
                continue
            p = self.folder.parts.pop(name, None)
            answers = [str(a) for a in data.get("answers") or ()]
            if answers:
                self.folder.answered(name, p.latest if p is not None else 0, answers)
            if p is not None:
                clean = not self.scene.dirty
                self._remove(p)
                if clean:
                    self.scene.saved = self.core.rev
                old = self.ready.pop(name, None)
                if old is not None:
                    self._old_caches.append(old["_out"])
            self._stamps.pop(name, None)
            self.folder.retired[name] = str(data.get("at") or now())
            _remove_file(record)
            self._dirty_status = True
            self._tint()
            self.said.emit(tr("“{0}” left the live review – its versions stay in the archive").format(name))

    def _remove(self, p):
        """The agent took the part out of parts/: it leaves the scene (with its proxy twin and their null), its versions
        stay in the archive."""
        twin = self.twin_of(p)
        proxies = list(self._proxies().get(p.name, ()))
        oid, p.object, p.net, p.rays, p.version, p.proxy = p.object, None, None, None, 0, None
        p.twin = p.away = None
        p.delivered = p.sha1 = None
        self._shown.pop((id(self.scene), oid), None)
        if p.arrays:
            self._old_caches.append(p.arrays)
            p.arrays = None
        if oid in self.core.objects or proxies:
            o = self.core.objects.get(oid)
            holder = o.parent if o is not None and twin is not None and o.parent != self.root else None
            with self.core.quietly():
                for i in (*proxies, oid):
                    if i is not None and i in self.core.objects:
                        self.core.remove(i)
                if holder in self.core.objects and not read.children(self.core, holder):
                    self.core.remove(holder)
            self.window.viewport._changed()
        self._dirty_status = True

    def _tidy(self):
        """Arrays of shapes that are no longer shown: gone as soon as nothing holds them."""
        for d in list(self._old_caches):
            shutil.rmtree(d, ignore_errors=True)  # (Windows: refuses as long as they are mapped)
            if not os.path.isdir(d):
                self._old_caches.remove(d)

    def versions(self, name):
        return live_loader.versions(self.folder.sub("versions", name))

    def show_version(self, name, number):
        """Show an archived version (None: the newest) – until the next one arrives or another is chosen."""
        have = self.versions(name)
        path = dict(have).get(number) if number else (have[-1][1] if have else None)
        if path is None or name in self._asked or self.fixed_version(name):
            return False
        p = self.folder.parts[name]
        self._asked.add(name)
        self._count += 1
        self.loader.put({"do": "load", "src": path, "sha1": p.sha1, "out": os.path.join(self._cache, str(self._count)),
                         "_name": name, "_hold": True})
        return True

    def set_follow(self, on):
        self.follow = bool(on)
        self.changed.emit()

    def set_colors(self, on=None, approved=None, outline=None):
        """The switches of the panel: show colors at all, approved ones too, an outline as well."""
        if on is not None:
            self.show_colors = bool(on)
        if approved is not None:
            self.show_approved = bool(approved)
        if outline is not None:
            self.outline = bool(outline)
        self._tint()
        self.changed.emit()

    def colored(self):
        """Are the states shown now: a Live Review runs (recording, or waiting for the answers) and colors are on."""
        return self.active and (self.recording or self.winding) and self.show_colors

    def looked_at(self, oid):
        """The artist clicked the part with this object: its version counts as looked at (new -> no color)."""
        p = self.part_of(oid)
        if p is None or p.reviewed >= p.version:
            return
        p.reviewed = p.version
        self._save()
        self._tint()
        self.changed.emit()

    # --- states and colors ---
    def state(self, p):
        if self.fixed_version(p.name):
            return FIXED
        if self.holds(p.name) or any(p.name in s["names"] for s in self.sending):
            return DRAFT if self.holds(p.name) else SENT
        waiting = self.folder.open_for(p.name)
        if waiting:
            return WORKING if any(m.taken for m in waiting) else SENT
        if p.approved and p.approved == p.latest:
            return APPROVED
        if p.latest > p.reviewed:  # not looked at yet: an answer to feedback, or something new
            return UPDATED if any(p.name in m.parts for m in self.folder.messages.values()) else NEW
        return SEEN

    def part_of(self, oid):
        """The live part of an object: its mesh, or its proxy twin (read.form_part: the render twin it stands for)."""
        if not self.active or oid is None:
            return None
        oid = read.form_part(self.core, oid) if oid in self.core.objects else oid
        return next((p for p in self.folder.parts.values() if p.object == oid), None)

    def _start_flash(self, p, state):
        p.flash = (state, time.monotonic())
        self._flash.start()

    def _tint(self):
        """States of the parts for the display: a tint per part (ws.live_tint, mixed into the mesh colors) and, if
        switched on, the same as outlines (ws.live_outline, drawn by the renderer)."""
        tint, t, flashing = {}, time.monotonic(), False
        show = self.colored()
        twins = self._twins() if show else {}
        for p in self.folder.parts.values() if show else ():
            if p.object is None:
                continue
            state = self.state(p)
            a = STEADY.get(state, 0.0) if state != APPROVED or self.show_approved else 0.0
            color = COLORS[state]
            if p.flash is not None:
                start = p.flash[1]
                k = 1.0 - (t - start) / FLASH_S
                if k <= 0:
                    p.flash = None
                else:
                    flashing = True
                    kind = p.flash[0]
                    c = COLORS[FLASH_COLOR] if kind == NEW else COLORS[kind]
                    w = min(1.0, 2.0 * k)  # (purple at first, then it turns into the color of the state)
                    color = tuple(x * w + y * (1 - w) for x, y in zip(c, color))
                    a = max(a, FLASH_STRENGTH * k)
            if a > 0.004:
                tint[p.object] = (*color, round(a, 3))
                if p.name in twins:  # (whichever form is shown)
                    tint[twins[p.name]] = tint[p.object]
        if show and self.show_approved:  # taken into the scene: approved for good – turquoise with the same switch
            for oid, _v in self._fixed.values():
                if oid in self.core.objects:
                    for i in (oid, read.proxy_twin(self.core, oid)):
                        if i is not None:
                            tint[i] = (*COLORS[APPROVED], STEADY[APPROVED])
        if not flashing:
            self._flash.stop()
        ws = self.window.viewport.ws
        outline = {k: (*v[:3], min(1.0, v[3] * 2.5)) for k, v in tint.items()} if self.outline else {}
        if tint != ws.live_tint or outline != ws.live_outline:
            ws.live_tint, ws.live_outline = tint, outline
            for vp in ws.viewports:
                vp._meshes_dirty = True
            self.window.viewport.update_view(all_views=True)

    def _save(self):
        self._dirty_status, self._saved_at = False, time.monotonic()
        self.folder.save(self.state, fixed=lambda name: self.fixed_version(name),
                         held=lambda name: self.fixed_version(name) > 0
                         or name in self.ready and (self.holds(name) or not self.follow))

    # --- the message being made ---
    def _hear(self, e):
        """Every entry of the running recording."""
        typ = e["typ"]
        if typ in ("marke", "brettmarke"):
            if self.draft is None:
                self.draft = Draft(e["t"])
            self.draft.marks.append(self._mark_entry(e))
            p = self.folder.parts.get(self.draft.marks[-1].get("part"))
            if p is not None:
                p.reviewed = max(p.reviewed, p.version)
        elif typ == "marke_weg" and self.draft is not None:
            self.draft.marks = [m for m in self.draft.marks if m["n"] != e["n"]]
            if not self.draft.marks and not self.draft.typed.strip():
                self.draft = None
        elif typ == "linien":
            self._lines.append(e)
            return
        elif typ == "ziel":
            self._targets = self._targets[-200:] + [e]
            return
        elif typ in ("kamera", "maus"):
            self._track = self._track[-4000:] + [e]
            return
        else:
            return
        self._tint()
        self.changed.emit()

    def _mark_entry(self, e):
        m = {"n": e["n"], "t": e["t"], "_image": e.get("bild"), "_xy": (e.get("x"), e.get("y"))}
        if e["typ"] == "brettmarke":
            return {**m, "picture_on_board": e.get("unterschrift") or e.get("datei") or "?", "uv": e.get("uv")}
        vp = list(self.window.viewport.ws.viewports)[e["vp"]] if e.get("vp") is not None else self.window.viewport
        m["_camera"], m["_vp"] = review.camera_entry(vp), vp
        if e.get("x") is not None:
            m["screen"] = [e["x"], e["y"]]  # (fractions of the view; "look" draws the ring there again)
        if e.get("strich"):  # drawn stroke: its picture shows it already
            m["stroke"], m["_xy"] = e["strich"], (None, None)
            m.pop("screen", None)
            m["stroke_screen"] = e.get("strich_xy")
            m["color"], m["width"] = e.get("farbe") or review.hex_color(review.MARK_COLOR), e.get("breite") or review.MARK_WIDTH
        if e.get("skizze"):  # a picture the artist painted on
            m["sketch"], m["_xy"] = True, (None, None)
            m.pop("screen", None)
        p = self.part_of(e.get("obj"))
        if p is not None:
            m.update(part=p.name, version=p.version, point=e["point"], point_in_file=self.in_file(p, e["point"]))
            if m.get("stroke") is not None:
                m["stroke_in_file"] = [self.in_file(p, q) for q in m["stroke"]]
            if e.get("x") is not None and not m.get("sketch") and m.get("stroke") is None:
                m["prim"] = self.prim_at(vp, p, e["x"] * vp.width(), e["y"] * vp.height())
            if self.shown_form(p) == "proxy":  # (marked on the light stand-in: prim and look are those of the proxy)
                m["form"] = "proxy"
        elif e.get("obj") is not None:
            m.update(object=read.name(self.core, e["obj"]) or "?", point=e.get("point"))
        if m.get("point") is None and e.get("x") is not None:
            u, r = vp._cam_projection().ray(e["x"] * vp.width(), e["y"] * vp.height())
            m["ray"] = {"origin": review._r3(u), "direction": review._r3(r)}
        return m

    def in_file(self, p, point):
        """A world point of Mule (Y up, meters) in the space of the part's file."""
        q = np.asarray(self.core.objects[self._shown_object(p)].transform.local(np.asarray(point, float)[None]))[0]
        q = q / (p.info.get("meters") or 1.0)
        if p.info.get("up") == "Z":
            q = q @ geometry.Z_UP_TO_Y_UP
        return review._r3(q)

    def shown_form(self, p):
        """"proxy" while the view shows the part's proxy twin, else "render"."""
        return "proxy" if p.proxy is not None and self._shown_object(p) != p.object else "render"

    def prim_at(self, vp, p, x, y):
        """Path of the prim under the cursor - in the form the view shows (shown_form)."""
        oid = self._shown_object(p)
        net, rays = (p.proxy[0], p.proxy[1]) if oid != p.object and p.proxy is not None else (p.net, p.rays)
        if net is None or (rays is None and net.scatter is None):
            return None
        u, r = vp._cam_projection().ray(x, y)
        o = self.core.objects[oid]
        inv = o.transform.inv
        ul, rl = inv @ (np.asarray(u) - o.transform.t), inv @ np.asarray(r)
        hit = rays.cut(ul, rl) if rays is not None else None
        other = selection.scatter_rays(net.scatter).cut(ul, rl) if net.scatter is not None else None
        if other is not None and (hit is None or other[0] < hit[0]):
            return net.scatter.part_of(other[1])
        if hit is None:
            return None
        names, first = net.live_parts
        return names[int(np.searchsorted(first, hit[1], side="right")) - 1]

    def set_typed(self, text):
        if self.draft is not None:
            self.draft.typed = text

    def discard(self):
        """The message is not sent."""
        if self.draft is None:
            return
        self._end_draft()
        self._tint()
        self.changed.emit()

    def _end_draft(self):
        self.draft = None
        self._lines = []
        self._last_end = self.window.review.elapsed() if self.window.review.active else 0.0
        self.window.viewport.ws.review_pins = []
        self.window.viewport.update_view(all_views=True)

    def approve(self, names=None):
        """These parts (default: the marked ones) are good as they are: open messages about them are settled."""
        if names is None:
            names = self.draft.parts(self) if self.draft is not None else []
            if not names:
                return []
            self._end_draft()
        for name in names:
            p = self.folder.parts[name]
            p.approved = p.reviewed = p.version if p.version else p.latest
            self.folder.answered(name, p.approved)
        if not self.fix(names):
            self.said.emit(tr("Approved: {0}").format(", ".join(names)))
        self._save()
        self._tint()
        self.changed.emit()
        return names

    # --- parts taken into the scene for good (Felix 10.12.: approved is no longer temporary) ---
    def _refresh_fixed(self):
        """{name: (object id, version)} of this folder's parts that were approved and taken into the scene: an ordinary
        mesh (settings live_fixed, live_version, live_folder, path of the copy). The scene is the truth – undo and redo
        of a fix need nothing else."""
        here = os.path.normcase(self.folder.path)
        out = {}
        for o in self.core.objects.values():
            name = o.settings.get("live_fixed") if o.kind == "mesh" else None
            if not name:
                continue
            f = o.settings.get("live_folder") or ""
            if os.path.normcase(os.path.abspath(f)) == here or not os.path.isdir(f):  # (or folder moved with the scene)
                out[name] = (o.id, int(o.settings.get("live_version") or 0))
        self._fixed = out
        return out

    def fixed_version(self, name):
        return self._fixed.get(name, (None, 0))[1]

    def fixed_object(self, name):
        return self._fixed.get(name, (None, 0))[0]

    def fixed_home(self):
        """Where approved parts are copied: in a Mule project 03_assets/live_approved/<work folder>/, otherwise
        approved_parts/ beside the live folder."""
        root = project.find(self.folder.path) or project.find(getattr(self.window, "location", None))
        if root:
            work = os.path.basename(os.path.dirname(self.folder.path)) or "live"
            return os.path.join(root, project.ASSETS, "live_approved", work)
        return os.path.join(os.path.dirname(self.folder.path), "approved_parts")

    def _fixed_copy(self, p):
        """Copy the shown version of p out of the live folder -> path of the copy (an equal file there is taken again,
        another one of the same name is never overwritten)."""
        base = os.path.join(self.fixed_home(), p.name)
        os.makedirs(base, exist_ok=True)
        stem, ext = f"{p.name}_v{p.version:03d}", os.path.splitext(p.file)[1]
        k = 1
        while True:
            dst = os.path.join(base, stem + (f"_{k}" if k > 1 else "") + ext)
            if not os.path.exists(dst):
                shutil.copyfile(p.file, dst)
                break
            if filecmp.cmp(p.file, dst, shallow=False):
                break
            k += 1
        note = os.path.splitext(p.file)[0] + ".json"
        if os.path.isfile(note):
            shutil.copyfile(note, os.path.splitext(dst)[0] + ".json")
        return os.path.abspath(dst)

    def fix(self, names):
        """Take approved parts into the scene for good: a copy of the shown version outside the live folder, the object
        becomes an ordinary mesh at the top level (out of "Live", which goes when empty) – one undo step. Deliveries for
        it are archived but not shown until Make Live Again."""
        jobs, failed = [], []
        for name in names:
            p = self.folder.parts.get(name)
            if p is None or p.object not in self.core.objects or not p.file or self.fixed_version(name):
                continue
            try:
                jobs.append((p, self._fixed_copy(p)))
            except OSError as exc:
                failed.append(f"{name}: {exc}")
        if failed:
            self.said.emit(tr("Approved, but could not be copied (stays live): {0}").format("; ".join(failed)))
        if not jobs:
            return []

        def write():
            core = self.core
            root = core.objects.get(self.root) if self.root is not None else None
            for p, dst in jobs:
                o = core.objects.get(p.object)
                if o is None:
                    continue
                twin = self.twin_of(p)
                e = {k: v for k, v in o.settings.items() if k not in ("live", "path")}
                e.update(path=dst.replace("\\", "/"), live_copy=p.name, live_fixed=p.name, live_version=int(p.version),
                         live_folder=self.folder.path.replace("\\", "/"))
                # with proxies the part's null leaves "Live" (with the form it shows now, so that nothing changes)
                top = core.objects[o.parent] if twin is not None else o
                if twin is not None and top.settings.get(read.PURPOSE_KEY) is None:
                    hierarchy.settings_set(core, top.id, **{read.PURPOSE_KEY: read.purpose_view(core, o)})
                if top.parent is not None and root is not None and top.parent == root.id:
                    core.write(top.id, parent=root.parent)
                core.write(p.object, settings=e)
                if twin is not None:  # (a copy, no fixed part of its own: path and name only)
                    t = core.objects[twin]
                    core.write(twin, settings={**{k: v for k, v in t.settings.items() if k not in ("live", "path")},
                                               "path": e["path"], "live_copy": p.name})
                for x in (o, core.objects[twin] if twin is not None else None):
                    if x is not None and x.geo.net is not None:  # what Load Latest compares: the copy stands alone
                        x.geo.net.stamp = geometry.file_stamp(dst)
                p.object = None  # (p.net stays: undo brings the live object back and _restore takes it again)
            if root is not None and not read.children(core, root.id):
                core.remove(root.id)
            self._refresh_fixed()
            self.window.viewport._changed()
            self._dirty_status = True
            self._tint()
            self.changed.emit()
            self.said.emit(tr("Approved and taken into the scene: {0} (copy in {1})").format(
                ", ".join(p.name for p, _d in jobs), short_folder(self.fixed_home())))
        self.core.when_idle(write)
        return [p.name for p, _d in jobs]

    def unfix(self, name):
        """Make a fixed part live again: the object goes back under "Live", points into versions/ again (the fixed copy
        goes back there if that version was tidied away) and shows the newest version – one undo step."""
        oid = self.fixed_object(name)
        o = self.core.objects.get(oid)
        if o is None:
            return False
        version = int(o.settings.get("live_version") or 0)
        copy = os.path.normpath(os.path.join(getattr(self.scene, "basis", None) or "", o.settings.get("path") or ""))
        src = dict(self.versions(name)).get(version)
        if src is None:
            if not os.path.isfile(copy):
                self.said.emit(tr("“{0}” cannot be made live: its file is missing").format(name))
                return False
            src = self.folder.sub("versions", name, f"v{version:03d}{os.path.splitext(copy)[1]}")
            os.makedirs(os.path.dirname(src), exist_ok=True)
            shutil.copyfile(copy, src)
        p = self.folder.parts.setdefault(name, Part(name))

        def write():
            core = self.core
            self.folder.retired.pop(name, None)  # (a retired part made live again is a part again)
            self._make_root()
            path = src.replace("\\", "/")
            twin = read.proxy_twin(core, oid)
            e = {k: v for k, v in o.settings.items() if not k.startswith("live_") and k != "path"}
            if twin is not None:  # with proxies: their null goes back under "Live", the twin points into versions/ again
                core.write(o.parent, parent=self.root)
                t = core.objects[twin]
                core.write(twin, settings=dict({k: v for k, v in t.settings.items() if not k.startswith("live_")
                                                and k != "path"}, path=path, live=name))
                core.write(oid, settings=dict(e, path=path, live=name))
            else:
                core.write(oid, parent=self.root, settings=dict(e, path=path, live=name))
            p.object, p.version, p.file = oid, version, os.path.abspath(src)
            p.latest = max(p.latest, version)
            self._refresh_fixed()
            self.window.viewport._changed()
            self._dirty_status = True
            self.show_version(name, None)
            self.changed.emit()
        self.core.when_idle(write)
        return True

    def send(self):
        """Send the message: cut it out of the recording and write it into the folder once its words are there."""
        d, rv = self.draft, self.window.review
        if d is None:
            return None
        if rv.active:
            rv._changes()  # (lines drawn within the last moment)
        names = d.parts(self)
        views = self.window.viewport.ws.viewports
        vp = next((m["_vp"] for m in reversed(d.marks) if m.get("_vp") in views), self.window.viewport)
        s = {"names": names, "marks": d.marks, "typed": d.typed.strip(), "click": d.start, "files": {}, "drawn": self._drawn(d.start - BEFORE_S),
             "from": max(self._last_end, d.start - BEFORE_S), "review": rv.folder, "parts": [], "since": time.monotonic(),
             "targets": [e for e in self._targets if e["t"] >= d.start - PAUSE_S]}
        start = max(self._last_end, d.start - BEFORE_S)
        before = [e for e in self._track if e["typ"] == "kamera" and e["t"] < start][-1:]  # the view at the start
        s["track"] = before + [e for e in self._track if e["t"] >= start]
        for name in names:
            p = self.folder.parts[name]
            versions_seen = [m["version"] for m in d.marks if m.get("part") == name]
            c = {"name": name, "version": versions_seen[0], "latest": p.latest, "file": self._file_of(name, versions_seen[0])}
            o = self.core.objects.get(self._shown_object(p)) if p.object in self.core.objects else None
            if o is not None and not (np.allclose(o.transform.a, np.eye(3)) and np.allclose(o.transform.t, 0)):
                c["moved"] = [[round(float(x), 5) for x in row] for row in o.transform.matrix()]
            s["parts"].append(c)
        if s["drawn"]:
            from .note_board import snapshot
            s["files"]["view.jpg"] = snapshot(vp)[0]
        if any(m.get("stroke") is not None for m in d.marks):  # all strokes of the message in one picture (05.12.)
            from .note_board import snapshot
            try:
                s["files"]["strokes.jpg"] = rv.strokes_on(vp, snapshot(vp)[0])
            except Exception:
                pass
        s["end"] = rv.elapsed() if rv.active else 0.0
        wav = os.path.join(self._cache, f"voice_{self._count}_{int(time.monotonic() * 1000)}.wav")
        length = rv.audio.clip(s["from"], s["end"], wav, rv.elapsed()) if rv.active and hasattr(rv.audio, "clip") else 0.0
        self._end_draft()
        self.sending.append(s)
        if length > 0.3:
            s["wav"] = wav
        if length > 0.3 and self.ears is not None:
            self.ears.put({"wav": wav, "language": None, "_send": s})
            QTimer.singleShot(int(TEXT_WAIT_S * 1000), lambda: s in self.sending and self._write(s, None))
        else:
            self._write(s, None)
        self._tint()
        self.changed.emit()
        return s

    def _file_of(self, name, version):
        return dict(self.versions(name)).get(version)

    def _drawn(self, since):
        """Lines the artist drew for this message (not long before the first click), as points in the world."""
        out = []
        for cid in [c for e in self._lines if e["t"] >= since for c in e.get("neu", ())]:
            hit = read.find_part(self.core, cid)
            if hit is None:
                continue
            pts = np.asarray(read.points(*hit), float)
            if len(pts) < 2:
                continue
            k = np.unique(np.linspace(0, len(pts) - 1, min(LINE_POINTS, len(pts))).astype(int))
            out.append({"points": [review._r3(q) for q in pts[k]]})
        return out

    def _understood(self, job, reply):
        s = job["_send"]
        if s in self.sending:
            self._write(s, reply if "segments" in reply else None)

    def _write(self, s, transcript):
        """The message into the folder (transcript None: without words, the sound is there)."""
        segs = connected(transcript["segments"], s["click"] - s["from"]) if transcript else []
        files = dict(s["files"])
        marks = []
        for m in s["marks"]:
            q = {k: v for k, v in m.items() if not k.startswith("_")}
            at = m["t"] - s["from"]
            said = " ".join(g["text"] for g in segs if g["start"] - 1.0 <= at <= g["end"] + 1.0)
            if said:
                q["said"] = said
            if m.get("_camera"):
                q["camera"] = m["_camera"]
            src = os.path.join(s["review"], m["_image"]) if m.get("_image") and s["review"] else None
            if src and os.path.isfile(src):
                q["image"] = f"mark_{m['n']}.jpg"
                files[q["image"]] = marked_picture(src, m["_xy"], m["n"])
            q["t"] = round(at, 2)
            marks.append(q)
        moments, track = self._moments(s, segs, marks, files), self._track_of(s)
        if track["cameras"]:
            files["track.json"] = json.dumps(track, ensure_ascii=False).encode("utf-8")
        pointing = []
        for e in s["targets"]:
            p = self.part_of(e.get("obj")) if self.active else None
            if p is not None and p.object in self.core.objects and (not pointing or pointing[-1]["part"] != p.name
                                  or np.linalg.norm(np.subtract(pointing[-1]["point"], e["point"])) > 0.25):
                pointing.append({"t": round(e["t"] - s["from"], 2), "part": p.name, "point": e["point"],
                                 "point_in_file": self.in_file(p, e["point"])})
        data = {"text": " ".join(g["text"] for g in segs), "typed": s["typed"], "parts": s["parts"], "marks": marks,
                "segments": segs, "pointing": pointing[:20], "drawn": s["drawn"],
                "axes": "point, pointing, drawn, camera, ray: Mule's world (Y up, meters). point_in_file: as in the part's USD file"}
        if "view.jpg" in files:
            data["view"] = "view.jpg"
        if "strokes.jpg" in files:
            data["strokes_picture"] = "strokes.jpg"
        if moments:
            data["moments"] = moments
        if "track.json" in files:
            data["track"] = "track.json"
        if s.get("wav"):
            files["voice.wav"] = s["wav"]
            data["voice"] = "voice.wav"
        try:
            m = self.folder.put(data, files)
        except OSError as exc:
            self.said.emit(tr("The message could not be written: {0}").format(exc))
            QTimer.singleShot(2000, lambda: s in self.sending and self._write(s, transcript))  # it is kept: again
            return None
        self.sending.remove(s)
        if s.get("wav"):
            try:
                os.remove(s["wav"])
            except OSError:
                pass
        for name in s["names"]:  # (feedback on something accepted: it is open again)
            self.folder.parts[name].approved = 0
        self._save()
        self._tint()
        words = data["text"] or data["typed"]
        self.said.emit(tr("{0} sent: {1}").format(m.id, (words[:90] + " …" if len(words) > 90 else words) or
                                                  ", ".join(s["names"])))
        self.changed.emit()
        return m

    def _moments(self, s, segs, marks, files):
        """Spoken "here", "there" …: a picture from the camera of that moment with a ring at the cursor (only words – a
        cursor that rests makes no picture). Not right next to a mark: that has its picture."""
        words = {"segments": [{**g, "words": [[w[0], w[1] + s["from"], w[2] + s["from"]] for w in g.get("words") or ()]}
                              for g in segs]}
        out, taken = [], [m["t"] + s["from"] for m in marks]
        for w in review.word_pointings(s["track"], words):
            if len(out) >= MOMENTS or any(abs(w["t"] - t) < MOMENT_GAP_S for t in taken):
                continue
            cam = review.at_time(s["track"], "kamera", w["t"])
            img = self.render_from(cam)
            if img is None:
                continue
            taken.append(w["t"])
            n = len(out) + 1
            name = f"moment_{n}.jpg"
            files[name] = drawn_picture(img, rings=[((w["x"], w["y"]), "")])
            out.append({"n": n, "t": round(w["t"] - s["from"], 2), "word": w["wort"], "image": name,
                        "screen": [w["x"], w["y"]], "camera": {k: v for k, v in cam.items() if k not in ("t", "typ")}})
        return out

    def _track_of(self, s):
        """Camera and cursor of the message (times from its start) – what "look --at" needs, thinned out."""
        def thin(rows):
            if len(rows) <= TRACK_MAX:
                return rows
            k = np.unique(np.linspace(0, len(rows) - 1, TRACK_MAX).astype(int))
            return [rows[i] for i in k]
        t0 = s["from"]
        cams = [{"t": round(max(e["t"] - t0, 0.0), 2), **{k: v for k, v in e.items() if k not in ("t", "typ")}}
                for e in s["track"] if e["typ"] == "kamera"]
        mice = [{"t": round(e["t"] - t0, 2), "vp": e.get("vp"), "x": e["x"], "y": e["y"]}
                for e in s["track"] if e["typ"] == "maus" and e["t"] >= t0]
        return {"cameras": thin(cams), "cursor": thin(mice)}

    def render_from(self, cam):
        """The scene as Mule shows it now, from a recorded camera, without controls and state colors -> QImage or None."""
        if not cam or "rot" not in cam:
            return None
        from . import brief
        views = list(self.window.viewport.ws.viewports)
        vp = views[cam["vp"]] if isinstance(cam.get("vp"), int) and 0 <= cam["vp"] < len(views) else self.window.viewport
        with brief._keep_camera(vp) as c:
            c.set_state(np.array(cam["target"], float), float(cam["dist"]), np.array(cam["rot"], float))
            c.ortho = bool(cam.get("ortho"))
            saved = vp.planes_visible
            vp.planes_visible = False
            try:
                return vp.clean_image(aspect=max(cam.get("w", 1), 1) / max(cam.get("h", 1), 1))
            finally:
                vp.planes_visible = saved
                vp.update()

    def _answer_looks(self):
        """An agent asks (mule_live.py look F003): its parts as Mule shows them now, from the cameras of the message."""
        for fid in sorted(self.folder.messages)[-100:]:
            ask = read_json(self.folder.sub("feedback", fid, "look.json"))
            if not ask or not ask.get("token"):
                continue
            done = read_json(self.folder.sub("feedback", fid, "after.json")) or {}
            if done.get("token") == ask["token"]:
                continue
            data = read_json(self.folder.sub("feedback", fid, "feedback.json")) or {}
            names = [c["name"] for c in data.get("parts", ())]
            first = self._looks.setdefault(ask["token"], time.monotonic())
            if time.monotonic() - first < LOOK_WAIT_S and any(self._loading(n) for n in names):
                continue  # (the answer the agent just delivered comes first)
            self._looks.pop(ask["token"], None)
            try:
                self._look_for(fid, data, ask)
            except Exception as exc:  # (a look must never stop the live review)
                write_json(self.folder.sub("feedback", fid, "after.json"), {"token": ask["token"], "made": now(),
                                                                            "error": f"{type(exc).__name__}: {exc}"})

    def _loading(self, name):
        """Is a newer delivery of this part on its way into the scene?"""
        p = self.folder.parts.get(name)
        if p is None:
            return False
        if name in self._asked or name in self.ready:
            return not self.holds(name)
        stamp = (self.folder.deliveries() or {}).get(name)
        return stamp is not None and list(stamp[1]) != p.delivered

    def _look_for(self, fid, data, ask):
        base = self.folder.sub("feedback", fid)
        for n in os.listdir(base):
            if re.fullmatch(r"after_\d+\.jpg", n):
                try:
                    os.remove(os.path.join(base, n))
                except OSError:
                    pass
        shots = []  # [(camera, rings, strokes, what)]
        times = [float(t) for t in ask.get("at") or ()]
        if times:
            track = read_json(os.path.join(base, data.get("track") or "track.json")) or {}
            cams, mice = track.get("cameras") or [], track.get("cursor") or []
            for t in times:
                cam = review.at_time([{**c, "typ": "kamera"} for c in cams], "kamera", t)
                mouse = review.at_time([{**c, "typ": "maus"} for c in mice], "maus", t)
                rings = [((mouse["x"], mouse["y"]), "")] if mouse and cam and mouse.get("vp") == cam.get("vp") else []
                if cam:
                    shots.append((cam, rings, [], f"at {t:g} s"))
        else:
            for m in list(data.get("marks") or ()) + list(data.get("moments") or ()):
                cam = m.get("camera")
                if not cam:
                    continue
                is_moment = "word" in m
                label = f"moment {m['n']} („{m['word']}“)" if is_moment else f"mark {m['n']}"
                ring = [] if m.get("screen") is None else [(m["screen"], "" if is_moment else m["n"])]
                stroke = [(m["stroke_screen"], m["n"], review.color_of(m.get("color")))] if m.get("stroke_screen") else []
                view = {k: v for k, v in cam.items() if k != "vp"}
                same = next((s for s in shots if {k: v for k, v in s[0].items() if k != "vp"} == view), None)
                if same is not None:  # several marks from one view: one picture
                    same[1].extend(ring)
                    same[2].extend(stroke)
                    same[3].append(label)
                else:
                    shots.append((cam, ring, stroke, [label]))
        pictures = []
        for k, (cam, rings, strokes, what) in enumerate(shots[:LOOK_PICTURES], 1):
            img = self.render_from(cam)
            if img is None:
                continue
            name = f"after_{k}.jpg"
            with open(os.path.join(base, name), "wb") as f:
                f.write(drawn_picture(img, rings, strokes))
            pictures.append({"image": name, "from": what if isinstance(what, str) else ", ".join(what)})
        shown = {n: {"shown_version": p.version, "latest": p.latest, "held": self.holds(n)}
                 for n, p in self.folder.parts.items() if n in [c["name"] for c in data.get("parts", ())]}
        write_json(os.path.join(base, "after.json"), {"token": ask["token"], "made": now(), "parts": shown,
                                                       "pictures": pictures, "missing": len(shots) - len(pictures)})

    # --- keys ---
    def _clicked(self, vp, e):
        pos = e.position() if hasattr(e, "position") else e.localPos()
        if e.type() == QEvent.MouseButtonPress:
            self._press = (vp, pos) if _no_keys(e) else None
            return
        press, self._press = self._press, None
        if press is None or press[0] is not vp or (pos - press[1]).manhattanLength() > CLICK_PX or not self.active:
            return
        try:
            oid = vp._mesh_under(pos)[0]
        except Exception:  # noqa: BLE001 - a click that finds nothing changes nothing
            return
        if oid is not None:
            self.looked_at(oid)

    def eventFilter(self, obj, e):
        """Enter sends the message (while the view has the focus; in the text field of the bar it does so itself). A
        plain left click on a part (not a drag) counts as having looked at it."""
        typ = e.type()
        if typ in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease) and e.button() == Qt.LeftButton:
            if obj in self.window.viewport.ws.viewports:
                self._clicked(obj, e)
            return False
        if self.draft is None or typ not in (QEvent.KeyPress, QEvent.ShortcutOverride):
            return False
        if e.key() not in (Qt.Key_Return, Qt.Key_Enter) or (e.modifiers() & ~Qt.KeypadModifier) != Qt.NoModifier:
            return False
        if obj not in self.window.viewport.ws.viewports:
            return False
        turning = getattr(getattr(obj, "notes_tool", None), "drag", None)
        if getattr(obj, "_val", None) is not None or turning and turning.get("kind") == "rotate":
            return False  # (a tool in the hand waits for this Enter)
        e.accept()
        if e.type() == QEvent.KeyPress and not e.isAutoRepeat():
            self.send()
        return True


def _no_keys(e):
    return (e.modifiers() & (Qt.AltModifier | Qt.ControlModifier | Qt.ShiftModifier)) == Qt.NoModifier


def connected(segments, click):
    """Of what was said, the part that belongs to the message: everything after the first click, and before it only what
    leads up to it without a long pause."""
    before = [s for s in segments if s["end"] <= click]
    rest = [s for s in segments if s["end"] > click]
    edge = min([click] + [s["start"] for s in rest])
    keep = []
    for s in reversed(before):
        if edge - s["end"] > PAUSE_S:
            break
        keep.insert(0, s)
        edge = s["start"]
    return keep + rest


def marked_picture(src, xy, n):
    """The picture of a mark with a ring and its number at the spot -> JPEG bytes."""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
    img = QImage(src).convertToFormat(QImage.Format_RGB32)
    if max(img.width(), img.height()) > PICTURE_MAX:
        img = img.scaled(PICTURE_MAX, PICTURE_MAX, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if xy[0] is not None:
        g = QPainter(img)
        g.setRenderHint(QPainter.Antialiasing)
        x, y, r = xy[0] * img.width(), xy[1] * img.height(), max(img.width(), img.height()) / 60
        font = QFont()
        font.setPixelSize(int(r * 1.3))
        font.setBold(True)
        g.setFont(font)
        for color, w in ((QColor(255, 255, 255), 6), (QColor(225, 0, 160), 3)):
            g.setPen(QPen(color, w))
            g.drawEllipse(QPointF(x, y), r, r)
        g.drawText(QPointF(x + r * 1.2, y - r * 0.6), str(n))
        g.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "JPG", 88)
    return bytes(buf.data())


def drawn_picture(img, rings=(), strokes=()):
    """A rendered QImage with magenta rings [((x, y), number)] and strokes [([[x, y], …], number)] (fractions of the
    picture) -> JPEG bytes."""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
    img = img.convertToFormat(QImage.Format_RGB32)
    if max(img.width(), img.height()) > PICTURE_MAX:
        img = img.scaled(PICTURE_MAX, PICTURE_MAX, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    W, H = img.width(), img.height()
    r = max(W, H) / 60
    g = QPainter(img)
    g.setRenderHint(QPainter.Antialiasing)
    font = QFont()
    font.setPixelSize(int(r * 1.3))
    font.setBold(True)
    g.setFont(font)
    for xy, n, *rest in strokes:
        mark = rest[0] if rest else review.MARK_COLOR
        if not xy or len(xy) < 2:
            continue
        path = QPainterPath(QPointF(xy[0][0] * W, xy[0][1] * H))
        for x, y in xy[1:]:
            path.lineTo(QPointF(x * W, y * H))
        for color, w in ((QColor(255, 255, 255), r / 2.5), (QColor(*mark), r / 6)):
            g.setPen(QPen(color, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            g.drawPath(path)
        if n:
            g.drawText(QPointF(xy[-1][0] * W + r * 0.6, xy[-1][1] * H - r * 0.4), str(n))
    for (x, y), n in rings:
        if x is None:
            continue
        x, y = x * W, y * H
        for color, w in ((QColor(255, 255, 255), 6), (QColor(*review.MARK_COLOR), 3)):
            g.setPen(QPen(color, w))
            g.drawEllipse(QPointF(x, y), r, r)
        if n:
            g.drawText(QPointF(x + r * 1.2, y - r * 0.6), str(n))
    g.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "JPG", 88)
    return bytes(buf.data())


KEEP_VERSIONS = 3  # the newest deliveries of each part that always stay in versions/


def scene_files(folders):
    """Scene files (.mule, .mulea) in these folders and the backup folders beside the scenes – what may name archived
    versions."""
    from . import backup
    out = set()
    for d in folders:
        if not d or not os.path.isdir(d):
            continue
        for root, dirs, files in os.walk(d):
            dirs[:] = [x for x in dirs if x in (backup.FOLDER, backup.REVIEW_FOLDER)]
            out.update(os.path.join(root, f) for f in files if f.lower().endswith((".mule", ".mulea")))
    return sorted(out)


def _mesh_files(path):
    """Absolute files of the meshes a scene file names (paths in it are relative to its folder)."""
    from . import scenefile
    data = scenefile.read_head(path)
    here = os.path.dirname(path)
    return {os.path.normcase(os.path.normpath(os.path.join(here, (o.get("settings") or {})["path"])))
            for o in data.get("objects") or () if o.get("kind") == "mesh" and (o.get("settings") or {}).get("path")}


def tidy_versions(live_folder, keep=(), scenes=(), n=KEEP_VERSIONS):
    """Felix 07.12.: versions/ keeps what can still be gone back to – and lets go of the rest. Stays: the newest n of
    each part, every file in keep (shown now, accepted, named by an open message …) and every version a saved scene
    or a backup names (the 10-minute backups are the in-between states; when a backup is rotated out, its versions are
    free). Nothing is deleted if one of the scene files cannot be read. -> deleted files"""
    keep = {os.path.normcase(os.path.normpath(p)) for p in keep if p}
    try:
        for s in scenes:
            keep |= _mesh_files(s)
    except Exception:  # noqa: BLE001 – a scene that cannot be read might need any version: keep everything
        return []
    gone = []
    root = os.path.join(live_folder, "versions")
    for name in (os.listdir(root) if os.path.isdir(root) else ()):
        have = live_loader.versions(os.path.join(root, name))
        for number, path in have[:-n] if n else have:
            if os.path.normcase(os.path.normpath(path)) in keep:
                continue
            try:
                os.remove(path)
            except OSError:
                continue
            gone.append(path)
            side = os.path.splitext(path)[0] + ".json"
            if os.path.isfile(side):
                try:
                    os.remove(side)
                except OSError:
                    pass
    return gone


def clean_old_caches():
    """Arrays of earlier runs (a Mule that still runs keeps its own)."""
    base = tempfile.gettempdir()
    try:
        names = [n for n in os.listdir(base) if n.startswith("mule_live_") and n != f"mule_live_{os.getpid()}"]
    except OSError:
        return
    for n in names:
        pid = n.rsplit("_", 1)[-1]
        if pid.isdigit() and not _alive(int(pid)):
            shutil.rmtree(os.path.join(base, n), ignore_errors=True)


def _alive(pid):
    """Does a process with this number run?"""
    if os.name == "nt":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k32.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))
        k32.CloseHandle(ctypes.c_void_p(h))
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _briefs():
    try:
        d = json.loads(prefs.settings().value("brief_folders") or "{}")
    except (TypeError, ValueError):
        d = {}
    return d if isinstance(d, dict) else {}


def _scene_key(location):
    return os.path.normcase(os.path.abspath(location))


def remember_brief(location, folder):
    """Every brief export: which brief belongs to this scene file – also when it lies elsewhere (05_built …), so a Live
    Review after a restart still finds the brief's live folder."""
    if not location or not folder:
        return
    d = _briefs()
    d[_scene_key(location)] = os.path.abspath(folder)
    prefs.settings().setValue("brief_folders", json.dumps(d))


def remember_live(location, folder):
    """Every live review and every load: this scene's live folder – so Load New Deliveries finds it again, also in a
    scene that has no live part and no brief yet (never the folder of another scene)."""
    if not location or not folder:
        return
    try:
        d = json.loads(prefs.settings().value("live_folders") or "{}")
    except (TypeError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    d[_scene_key(location)] = os.path.abspath(folder)
    prefs.settings().setValue("live_folders", json.dumps(d))


def remembered_live(window):
    """The live folder last used with the open scene file, None if there is none (or it is gone)."""
    location = getattr(window, "location", None)
    if not location:
        return None
    try:
        d = json.loads(prefs.settings().value("live_folders") or "{}")
    except (TypeError, ValueError):
        return None
    f = d.get(_scene_key(location)) if isinstance(d, dict) else None
    return f if f and os.path.isdir(os.path.join(f, "parts")) else None


def short_folder(folder):
    """A live folder as the artist recognises it: its parent and itself (work_harbour_003/live)."""
    folder = os.path.normpath(folder)
    return os.path.join(os.path.basename(os.path.dirname(folder)), os.path.basename(folder))


def brief_folder(window):
    """The live folder of the open scene's brief, made if it is missing (briefs of an older Mule): of the last export
    in this window, else of <scene>_brief beside the scene. None: the scene has no brief (then the artist chooses)."""
    from . import brief_v4
    location = getattr(window, "location", None)
    for b in (getattr(window, "last_brief", None),
              _briefs().get(_scene_key(location)) if location else None,
              project.brief_home(location),
              os.path.join(window.scene_folder(), f"{window.scene_base()}_brief") if location else None):
        if b and os.path.isfile(os.path.join(b, "brief.md")):
            return brief_v4.make_live_folder(brief_v4.work_dir(b))
    return None


def project_folder(window):
    """The live folder of a saved scene in a Mule project (05_built/work_<scene>/live), made if missing; None outside
    one."""
    location = getattr(window, "location", None)
    return project.prepare_scene(location) if location and getattr(window, "path", location) else None


def parts_folder(window):
    """The live folder the scene's live parts came from (their versions/<name>/vNNN file), None if it has none."""
    sc = window.viewport.scene
    basis = getattr(sc, "basis", None) or ""
    for o in sc.core.objects.values():
        if o.kind == "mesh" and o.settings.get("live") and o.settings.get("path"):
            path = os.path.normpath(os.path.join(basis, o.settings["path"]))
            folder = os.path.dirname(os.path.dirname(os.path.dirname(path)))
            if os.path.isdir(os.path.join(folder, "parts")):
                return folder
    for o in sc.core.objects.values():  # (all of them taken into the scene for good: where they came from)
        folder = o.settings.get("live_folder") if o.kind == "mesh" and o.settings.get("live_fixed") else None
        if folder and os.path.isdir(os.path.join(folder, "parts")):
            return os.path.normpath(folder)
    return None


def default_folder(scene_location):
    """Suggestion for the live folder: beside the scene, otherwise in Mule's user folder."""
    if scene_location:
        stem = os.path.basename(scene_location).split(".")[0]
        return os.path.join(os.path.dirname(scene_location), f"{stem}_live")
    return os.path.join(paths.user_dir(), "Live")
