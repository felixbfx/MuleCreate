"""Convert scenes of an older Mule (file versions 1-6) in a batch into the core format - without a window.

The same route as opening in the program (core/file.open_scene: the frozen reader sketch_machine/legacy_1_6, then
core/from_legacy.py), afterwards saving in the core format. The source stays untouched. For every file there is a count
(objects, lines, surfaces) and what was not carried over.

    python tools/scene_convert.py OLD.mule [OLD2.sketch.json ...]     -> OLD_kern.mule next to it
    python tools/scene_convert.py --nach NEW.mule OLD.mule            -> exactly this target name (one file)
    python tools/scene_convert.py --endung .mulea OLD.mule            -> target as text version

Needs only the Python environment of Mule.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sketch_machine import assoc  # noqa: E402
from sketch_machine.core import file, model  # noqa: E402


def target(src, extension):
    return assoc.strip_ext(src) + "_kern" + (extension or assoc.EXT)


def main(argv):
    after = argv[argv.index("--nach") + 1] if "--nach" in argv else None
    extension = argv[argv.index("--endung") + 1] if "--endung" in argv else None
    files = [a for a in argv if a not in {after, extension, "--nach", "--endung"}]
    if not files or (after and len(files) != 1):
        print(__doc__)
        return 2
    bad = 0
    for src in files:
        src = os.path.abspath(src)
        dst = os.path.abspath(after) if after else target(src, extension)
        print(f"{src}\n-> {dst}", flush=True)
        try:
            session, data = file.open_scene(src)
            if model.is_core(data):
                print("   already in core format - skipped")
                continue
            file.save(session, dst)
        except Exception as exc:
            bad += 1
            print(f"   FAILED: {exc}", flush=True)
            continue
        objects = list(session.core.objects.values())
        print("   version {0}: {1} line objects, {2} lines, {3} surfaces, {4} paint strokes{5}".format(
            data.get("version", 1), sum(o.kind == "lines" for o in objects), sum(len(o.geo.lines) for o in objects),
            sum(len(o.surfaces) for o in objects), sum(len(o.paint) for o in objects),
            "".join(f"; not carried over: {k} {v}" for k, v in (session.report.get("missing") or {}).items())))
        for w in session.warnings:
            print("   Warning:", w)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
