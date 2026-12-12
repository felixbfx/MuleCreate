"""Live review with Mule, the agents' side (README.md beside this file). Python 3, standard library only.

  publish FILE [--name crane] [--by WHO] [--note TEXT] [--answers F001 F002] [--seconds 60]
  retire NAME [--by WHO] [--answers F001] [--seconds 60]
  wait [--by WHO] [--seconds 120] [--part NAME ...] [--no-take]
  done F001 [--by WHO] [--text TEXT]
  look F001 [--at SECONDS ...] [--seconds 60]
  status"""
import argparse
import datetime
import json
import os
import shutil
import sys
import time

ROOT = os.environ.get("MULE_LIVE") or os.path.dirname(os.path.abspath(__file__))


def at(*names):
    return os.path.join(ROOT, *names)


def read(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def replace(src, dst, seconds=10):
    """Move over the old file; Mule may be copying it just now (Windows): try again."""
    end = time.monotonic() + seconds
    while True:
        try:
            return os.replace(src, dst)
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(0.1)


def remove(path, seconds=10):
    """Delete a file; Mule may be copying it just now (Windows): try again."""
    end = time.monotonic() + seconds
    while True:
        try:
            return os.remove(path)
        except FileNotFoundError:
            return None
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(0.1)


def write(path, data):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    replace(tmp, path)


def status():
    return read(at("status.json")) or {}


def running(s):
    """Does Mule look at this folder? (It touches status.json at least every 10 seconds.)"""
    try:
        return s.get("mule") == "running" and time.time() - os.path.getmtime(at("status.json")) < 45
    except OSError:
        return False


USD = (".usd", ".usda", ".usdc", ".usdz")


def checked(name, answers):
    """Exit with a reason if the part name cannot be used or a message does not exist."""
    if not name.strip() or any(c in name for c in '\\/:*?"<>|') or name.startswith((".", "~")):
        sys.exit(f"not a usable part name: {name!r}")
    known = {m for m in os.listdir(at("feedback"))} if os.path.isdir(at("feedback")) else set()
    wrong = [f for f in answers if f not in known]
    if wrong:
        sys.exit(f"no such message: {', '.join(wrong)}")


def publish(a):
    ext = os.path.splitext(a.file)[1].lower()
    if ext not in USD:
        sys.exit("only USD files (.usdc, .usda, .usd, .usdz)")
    name = a.name or os.path.splitext(os.path.basename(a.file))[0]
    checked(name, a.answers)
    os.makedirs(at("parts"), exist_ok=True)
    before = ((status().get("parts") or {}).get(name) or {}).get("version") or 0
    tmp = at("parts", f".{name}.{os.getpid()}.tmp")
    shutil.copyfile(a.file, tmp)
    os.utime(tmp)  # (the time of delivery, not of the file it came from)
    st = os.stat(tmp)
    stamp = [st.st_mtime_ns, st.st_size]
    write(at("parts", f"{name}.{os.stat(tmp).st_mtime_ns}.json"),  # (named after this delivery: several agents may deliver)
          {"answers": a.answers, "note": a.note, "by": a.by, "at": now()})
    target = at("parts", name + ext)
    replace(tmp, target)
    for other in USD:  # the same part delivered in another format before
        if other != ext and os.path.exists(at("parts", name + other)):
            os.remove(at("parts", name + other))
    end = time.monotonic() + a.seconds
    if not running(status()):
        print(f"{name}: delivered. Mule is not looking at the moment; it will load the part when the live review starts.")
        return 0
    while time.monotonic() < end:
        p = (status().get("parts") or {}).get(name) or {}
        if (p.get("delivered") or [0])[0] > stamp[0]:
            print(f"{name}: another delivery of this part came right after yours and replaced it")
            return 0
        if p.get("delivered") == stamp:
            if p.get("error"):
                print(f"{name}: NOT shown, Mule cannot read the file: {p['error']}")
                return 1
            same = " (identical to the version before)" if p.get("version") == before else ""
            print(f"{name}: v{p.get('version')} is in Mule, {p.get('triangles') or 0:,} triangles{same}")
            if p.get("held"):
                print(f"  the artist still looks at v{p.get('shown_version')} (is talking about it or collects new versions)")
            for n in p.get("notes") or ():
                print("  note:", n)
            return 0
        time.sleep(0.25)
    print(f"{name}: delivered, but Mule has not confirmed it within {a.seconds:g} s (it may still be loading)")
    return 0


def retire(a):
    """The part leaves the live view in Mule (merged into another part): its file goes out of parts/, Mule takes the object
    out of the scene. Its versions stay in versions/, messages about it stay readable."""
    name = a.name
    checked(name, a.answers)
    there = [at("parts", name + ext) for ext in USD if os.path.exists(at("parts", name + ext))]
    if name not in (status().get("parts") or {}) and not there:
        sys.exit(f"no such part: {name}")
    os.makedirs(at("retire"), exist_ok=True)
    write(at("retire", name + ".json"), {"answers": a.answers, "by": a.by, "at": now()})
    for path in there:
        try:
            remove(path)
        except PermissionError:  # (Mule takes it out as soon as the file can go: the record waits)
            print(f"{name}: its file is in use; Mule takes the part out as soon as it can be deleted")
    for n in os.listdir(at("parts")) if os.path.isdir(at("parts")) else ():  # notes for deliveries that will not come
        stem = n[:-5] if n.endswith(".json") else None
        if stem == name or stem and stem.startswith(name + ".") and stem[len(name) + 1:].isdigit():
            remove(at("parts", n))
    if not running(status()):
        print(f"{name}: retired. Mule is not looking at the moment; it takes the part out when the live review starts.")
        return 0
    end = time.monotonic() + a.seconds
    while time.monotonic() < end:
        s = status()
        if name in (s.get("retired") or {}) and name not in (s.get("parts") or {}):
            print(f"{name}: left the live view in Mule (its versions stay in versions/{name}/)")
            return 0
        time.sleep(0.25)
    print(f"{name}: retired, but Mule has not confirmed it within {a.seconds:g} s")
    return 0


def messages():
    """[(id, data, taken, closed)] of all messages, oldest first."""
    out = []
    base = at("feedback")
    for fid in sorted(os.listdir(base)) if os.path.isdir(base) else ():
        d = None if fid.startswith(".") else read(os.path.join(base, fid, "feedback.json"))
        if d is None:
            continue
        have = read(os.path.join(base, fid, "answered.json")) or {}
        parts = [p["name"] for p in d.get("parts", ())]
        closed = os.path.exists(os.path.join(base, fid, "done.json")) or bool(have) and (
            bool(set(have) - set(parts)) or all(p in have for p in parts))
        out.append((fid, d, read(os.path.join(base, fid, "taken.json")), closed))
    return out


def take(fid, who):
    """Only one agent gets a message: the file is created, never overwritten."""
    try:
        with open(at("feedback", fid, "taken.json"), "x", encoding="utf-8") as f:
            json.dump({"by": who, "at": now()}, f)
        return True
    except FileExistsError:
        return False


def show(fid, d):
    folder = at("feedback", fid)
    try:
        with open(os.path.join(folder, "message.md"), encoding="utf-8") as f:
            print(f.read())
    except OSError:
        print(json.dumps(d, ensure_ascii=False, indent=1))
    pictures = ([m["image"] for m in d.get("marks", ()) if m.get("image")] + [m["image"] for m in d.get("moments", ())]
                + ([d["view"]] if d.get("view") else []))
    if pictures:
        print("Pictures, look at them:")
        for p in pictures:
            print(" ", os.path.join(folder, p))
    print(f"Exact data: {os.path.join(folder, 'feedback.json')}")


def wait(a):
    end = time.monotonic() + a.seconds
    while True:
        for fid, d, taken, closed in messages():
            if closed or taken or a.part and not set(a.part) & {p["name"] for p in d.get("parts", ())}:
                continue
            if a.no_take or take(fid, a.by):
                show(fid, d)
                if not a.no_take:
                    print(f"\nTaken by {a.by or 'you'}. Answer with: publish ... --answers {fid}   or   done {fid} --text ...")
                return 0
        if time.monotonic() >= end:
            s = status()
            print("Nothing new." + ("" if running(s) else " (Mule is not looking at this folder right now.)"))
            return 0
        time.sleep(min(0.5, max(end - time.monotonic(), 0.01)))


def done(a):
    if not os.path.isdir(at("feedback", a.id)):
        sys.exit(f"no such message: {a.id}")
    write(at("feedback", a.id, "done.json"), {"by": a.by, "at": now(), "text": a.text})
    print(f"{a.id}: closed")
    return 0


def look(a):
    """Your parts as Mule shows them now, from the artist's views of a message (or of moments of it: --at)."""
    base = at("feedback", a.id)
    if not os.path.isdir(base):
        sys.exit(f"no such message: {a.id}")
    if not running(status()):
        print("Mule is not looking at this folder right now: no pictures. Try again once the live review runs.")
        return 1
    token = f"{os.getpid()}-{time.time_ns()}"
    write(os.path.join(base, "look.json"), {"token": token, "at": a.at, "asked": now()})
    end = time.monotonic() + a.seconds
    while time.monotonic() < end:
        d = read(os.path.join(base, "after.json")) or {}
        if d.get("token") == token:
            if d.get("error"):
                print(f"Mule could not make the pictures: {d['error']}")
                return 1
            for name, p in (d.get("parts") or {}).items():
                print(f"{name}: Mule shows v{p.get('shown_version')}" + (f" (v{p['latest']} is there, the artist still "
                      "looks at the older one)" if p.get("held") and p.get("latest") != p.get("shown_version") else ""))
            if not d.get("pictures"):
                print("No picture: the message has no view to look from" + (" at these times" if a.at else ""))
                return 1
            print("Pictures from the artist's views, look at them (rings and strokes where the artist pointed):")
            for p in d["pictures"]:
                print(f"  {os.path.join(base, p['image'])}  – {p['from']}")
            return 0
        time.sleep(0.25)
    print(f"Mule did not answer within {a.seconds:g} s")
    return 1


def show_status(_a):
    s = status()
    print("Mule is looking." if running(s) else "Mule is not looking at this folder right now; the states of "
          "the parts are from its last look. Deliveries are kept and shown as soon as it looks again.")
    for name, p in (s.get("parts") or {}).items():
        print(f"  {name}: v{p.get('version')} {p.get('state')}" + (f", {p['triangles']:,} triangles" if p.get("triangles") else "")
              + (f", {p['instances']:,} instances" if p.get("instances") else "")
              + (f" – ERROR: {p['error']}" if p.get("error") else ""))
    rows = [(f, d, t) for f, d, t, closed in messages() if not closed]
    print(f"{len(rows)} open message(s)")
    for fid, d, taken in rows:
        words = (d.get("text") or d.get("typed") or "").replace("\n", " ")
        print(f"  {fid} [{', '.join(p['name'] for p in d.get('parts', ())) or 'whole scene'}] "
              + (f"taken by {taken.get('by') or '?'}" if taken else "not taken") + f": {words[:100]}")
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    p = sub.add_parser("publish")
    p.add_argument("file")
    p.add_argument("--name")
    p.add_argument("--by", default="")
    p.add_argument("--note", default="")
    p.add_argument("--answers", nargs="*", default=[])
    p.add_argument("--seconds", type=float, default=60)
    p = sub.add_parser("retire")
    p.add_argument("name")
    p.add_argument("--by", default="")
    p.add_argument("--answers", nargs="*", default=[])
    p.add_argument("--seconds", type=float, default=60)
    p = sub.add_parser("wait")
    p.add_argument("--by", default="")
    p.add_argument("--seconds", type=float, default=120)
    p.add_argument("--part", nargs="*", default=[])
    p.add_argument("--no-take", action="store_true")
    p = sub.add_parser("done")
    p.add_argument("id")
    p.add_argument("--by", default="")
    p.add_argument("--text", default="")
    p = sub.add_parser("look")
    p.add_argument("id")
    p.add_argument("--at", nargs="*", type=float, default=[])
    p.add_argument("--seconds", type=float, default=60)
    sub.add_parser("status")
    a = ap.parse_args(argv)
    return {"publish": publish, "retire": retire, "wait": wait, "done": done, "look": look, "status": show_status}[a.do](a)


if __name__ == "__main__":
    sys.exit(main())
