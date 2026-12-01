"""Scenes of an older Mule: opening reads every file version 1–6 into the core (one entry: core/file.open_scene ->
core/from_legacy.py -> frozen reader sketch_machine/legacy_1_6), saving writes the core format and
never overwrites an old file, the backups of old versions stay. One real file per version under
tests/scenes_alt (version 1: sketches/scene.sketch.json; 2–4 written by the respective program state – c1a6f1f,
e2fc062, d3db7a3 –; 5: net_fill_cross from v0.99.304; 6: loft_v002 of a prototype, plus fassung_6_bilder: the same with
two PNG images on the project board, bytes in the binary container as in the harbour scene; kern_3, kern_4: core format
versions 3 and 4 – kern_2: version 2 of a prototype, rejected with a message)."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

LEVEL = "core"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLD = os.path.join(ROOT, "tests", "scenes_alt")

# file -> (line objects, lines, surfaces) – versions 4 and 5 as main (v0.99.304) opens them; main does not open 1–3
# (KeyError 'id': lines without an id), there as the file contains them
EXPECTED = {
    "fassung_1.sketch.json": (2, 13, 0),
    "fassung_2.sketch.json": (2, 13, 0),
    "fassung_3.sketch.json": (2, 13, 0),
    "fassung_4.sketch.json": (3, 17, 1),  # (up to version 4 a surface owned its edge lines: line object included)
    "fassung_5.sketch.json": (1, 6, 1),
    "fassung_6.mule": (1, 6, 1),
    "fassung_6_bilder.mule": (1, 6, 1),  # (fassung_6 with two images on the project board – review G4, N1)
    "kern_3.mule": (1, 6, 1),
    "kern_4.mule": (1, 6, 1),
}


def _equal(a, b):
    """Two trees of the file with the same content? (list and tuple equal, fields by value)"""
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        a, b = np.asarray(a), np.asarray(b)
        return a.shape == b.shape and bool(np.array_equal(a, b))
    if hasattr(a, "items") and hasattr(b, "items"):
        return set(a.keys()) == set(b.keys()) and all(_equal(a[k], b[k]) for k in a)
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)):
        return len(a) == len(b) and all(_equal(x, y) for x, y in zip(a, b))
    return a == b


def _number(core):
    o = list(core.objects.values())
    return sum(x.kind == "lines" for x in o), sum(len(x.geo.lines) for x in o), sum(len(x.surfaces) for x in o)


def test_each_version_opens_saves_and_opens_again(h=None):
    from sketch_machine.core import file, read, model
    folder = tempfile.mkdtemp(prefix="mule_alt_")
    try:
        for name, expected in EXPECTED.items():
            copy = os.path.join(folder, name)
            shutil.copyfile(os.path.join(OLD, name), copy)
            before = open(copy, "rb").read()
            session, data = file.open_scene(copy)
            assert _number(session.core) == expected, f"{name}: {_number(session.core)} instead of {expected}"
            assert not getattr(session, "report", {}).get("missing"), f"{name}: not transferred {session.report['missing']}"
            assert not read.without_shape(session.core), f"{name}: surface without shape"
            target = os.path.join(folder, name.split(".")[0] + "_kern.mule")
            file.save(session, target)
            assert file.is_core_file(target) and open(copy, "rb").read() == before, f"{name}: source changed"
            again, _ = file.open_scene(target)
            assert _equal(model.as_tree(session.core.snapshot()), model.as_tree(again.core.snapshot())), f"{name}: different after reopening"
            # the same file read twice: the same core (the frozen reader counts from the start on every read)
            if not model.is_core(data):
                second, _ = file.open_scene(copy)
                assert _equal(model.as_tree(session.core.snapshot()), model.as_tree(second.core.snapshot())), f"{name}: second read differs"
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return f"{len(EXPECTED)} files (version 1–6, core 3 and 4): counted, saved, reopened"


def test_board_images_a_old_version_stay_bytes(h=None):
    """Review G4, N1: the converter read the tree of the old model without raw – every board image of an old scene
    then stood as Base64 text in settings["assets"] (harbour: 40 of 40), the board, the brief export and the
    image tools aborted with a TypeError, and saving wrote the text into the core file. Now: opening delivers
    the same bytes as in the file, the scene passes check (named images there and bytes), and after saving and
    opening (binary and as text) they are still the same bytes."""
    from sketch_machine import scenefile
    from sketch_machine.core import file, read, model
    source = os.path.join(OLD, "fassung_6_bilder.mule")
    expected = scenefile.read(source)["assets"]
    assert len(expected) == 2 and all(isinstance(v, bytes) for v in expected.values())
    folder = tempfile.mkdtemp(prefix="mule_alt_")
    try:
        session, _ = file.open_scene(source)
        assert session.core.check(strict=True)
        for name, data in expected.items():
            image = read.board_image(session, name)
            assert isinstance(image, bytes) and image == data, f"{name}: {type(image).__name__}, not the bytes of the file"
            assert isinstance(session.core.objects[0].settings["assets"][name], bytes), f"{name}: no bytes in the core"
        assert model.named_images((o.kind, o.settings) for o in session.core.objects.values()) == set(expected)
        target = os.path.join(folder, "bilder_kern.mule")
        file.save(session, target)
        again, _ = file.open_scene(target)
        as_text = os.path.join(folder, "bilder_kern.mulea")
        scenefile.write_text(as_text, file.tree(file.save_copy(session), folder))
        text, _ = file.open_scene(as_text)
        text = text.core
        for core in (again.core, text):
            assert core.check(strict=True)
            assert {k: bytes(v) for k, v in core.objects[0].settings["assets"].items()} == expected, "other images after saving/opening"
            assert all(isinstance(v, bytes) for v in core.objects[0].settings["assets"].values())
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return "2 board images: bytes after opening, after saving/opening binary and as text"


def test_old_file_is_never_overwritten(h=None):
    from sketch_machine.core import file
    folder = tempfile.mkdtemp(prefix="mule_alt_")
    try:
        source = os.path.join(folder, "alt.mule")  # (version 5 with the extension that main wrote)
        shutil.copyfile(os.path.join(OLD, "fassung_5.sketch.json"), source)
        before = open(source, "rb").read()
        session, _ = file.open_scene(source)
        try:
            file.save(session, source)
        except file.OldVersion:
            pass
        else:
            raise AssertionError("a scene of an older Mule was overwritten")
        assert open(source, "rb").read() == before, "the old file changed"
        assert not [f for f in os.listdir(folder) if f != "alt.mule"], "a file was left behind on rejection"
        new = os.path.join(folder, "alt_kern.mule")
        file.save(session, new)
        file.save(session, new)  # (a file in the core format is overwritten as always)
        assert file.is_core_file(new) and not file.is_core_file(source)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return "saving onto the old file rejected, it is byte for byte the same; <Name>_kern.mule written"


def test_backups_alter_versions_become_not_cleaned(h=None):
    from sketch_machine import backup
    from sketch_machine.core import file
    folder = tempfile.mkdtemp(prefix="mule_alt_")
    try:
        scene = os.path.join(folder, "boot.mule")
        bk = os.path.join(folder, backup.FOLDER)
        os.makedirs(bk)
        old_items = [os.path.join(bk, f"boot_2026-11-0{k}_10-00-00{ext}") for k, ext in ((1, ".mule"), (2, ".mule"), (3, ".sketch.json"))]
        for f in old_items:
            shutil.copyfile(os.path.join(OLD, "fassung_5.sketch.json"), f)
        session, _ = file.open_scene(os.path.join(OLD, "kern_3.mule"))
        for k in range(4):
            backup.write(session, scene, now=1_800_000_000 + 60 * k, keep=2)
        existing = backup.backups(scene)
        core = [f for f in existing if file.is_core_file(f)]
        assert len(core) == 2, f"{len(core)} backups in the core format instead of 2"
        assert all(os.path.isfile(f) for f in old_items), "a backup of an old version was deleted"
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return "4 backups with keep=2: 2 in the core format stay, all 3 old ones stay"


def test_core_versions(h=None):
    """Core version 3 is the oldest that is read; version 2 (prototypes only) and a newer one are rejected with a
    sentence for the artist."""
    from sketch_machine import scenefile
    from sketch_machine.core import file, model
    tree = scenefile.read(os.path.join(OLD, "kern_3.mule"))
    assert tree["format"] == "mule-kern" and tree["version"] == 3 and model.FIRST == 3 < model.VERSION
    assert scenefile.read(os.path.join(OLD, "kern_4.mule"))["version"] == model.VERSION == 4
    assert set(model.UPGRADE) == set(range(model.FIRST, model.VERSION)), "one upgrade function per increase"
    for version, words in ((model.VERSION + 1, ("newer", "neueren")), (2, ("prototype", "Prototyp")),
                           (1, ("prototype", "Prototyp"))):
        try:
            model.from_tree(dict(tree, version=version))
        except model.Unreadable as exc:
            assert any(w in str(exc) for w in words), str(exc)
        else:
            raise AssertionError(f"core version {version} was read")
    try:
        file.open_scene(os.path.join(OLD, "kern_2.mule"))
    except model.Unreadable as exc:
        assert ("prototype" in str(exc) or "Prototyp" in str(exc)) and "2" in str(exc), str(exc)
    else:
        raise AssertionError("a file of core version 2 was opened")
    return "core 3 and 4 read; version 2, 1 and a newer one rejected with a message"


def _german(tree):
    """A tree of version 4 written back in the keys and values of version 3 (inverse of file_tree._version_4; "origin"
    was "ursprung" in the settings of an object, "herkunft" in the data of a line - either goes back to "origin")."""
    from sketch_machine.core import file_tree as ft
    keys = {v: k for k, v in ft._KEYS_4.items()}
    kinds = {v: k for k, v in ft._KINDS_4.items()}
    materials = {v: k for k, v in ft._MATERIALS_4.items()}

    def back(v, free=False):
        if isinstance(v, dict):
            return {(k if free else keys.get(k, k)): (x if k in ft._FREE_4 else back(x)) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [back(x) for x in v]
        return v
    out = back({k: v for k, v in tree.items() if k not in ("format", "version")})
    for d in out["objekte"]:
        d["art"] = kinds.get(d["art"], d["art"])
        for f in d["flaechen"]:
            f["art"] = kinds.get(f["art"], f["art"])
            if f["einst"].get("material") in materials:
                f["einst"]["material"] = materials[f["einst"]["material"]]
    return dict(out, format="mule-kern", version=3)


def test_core_version_3_after_4(h=None):
    """Version 3 -> 4 (file_tree._version_4): keys, kinds and materials English. The real file of version 3 upgrades
    to a tree without a single key of the table, opens like before (same counts, check), and a rich scene (helper
    surface, a line on a surface, materials, hidden, paint) written in version 3 comes back exactly."""
    from sketch_machine import scenefile
    from sketch_machine.core import file, file_tree as ft, model, rebuild, hierarchy
    from sketch_machine.core.model import with_line
    raw = scenefile.read(os.path.join(OLD, "kern_3.mule"))
    up = model.upgraded(raw)
    found = set()

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                found.add(k)
                if k not in ft._FREE_4:
                    walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
    walk(up)
    assert not found & set(ft._KEYS_4), f"German keys after the upgrade: {sorted(found & set(ft._KEYS_4))}"
    assert {d["kind"] for d in up["objects"]} <= {"lines", "null", "plane", "mesh", "note", "scene", "brief"}
    assert up["format"] == model.FORMAT and up["version"] == 4
    session, _ = file.open_scene(os.path.join(OLD, "kern_3.mule"))
    core = session.core
    assert core.check(strict=True)
    o = next(x for x in core.objects.values() if x.surfaces)
    fl = o.surfaces[0]
    rebuild.helper_surface_set(core, [fl.id], True)
    lid = core.new_id()
    core.write(o.id, geo=with_line(core.objects[o.id].geo, lid, np.linspace([0, 0, 0], [0.1, 0, 0], 3),
                                   data={"surface": fl.id, "hidden": True, "color": (1.0, 0.0, 0.0)}))
    hierarchy.settings_set(core, fl.id, material="wood", tint=(0.2, 0.4, 0.6), opacity=0.5)
    core.step()
    tree = model.as_tree(core.snapshot())
    old = _german(tree)
    assert "objekte" in old and "objects" not in old
    new = model.from_tree(old)
    new.check(strict=True)
    assert _equal(tree, model.as_tree(new.snapshot())), "version 3 of the same scene reads differently"
    f2 = new.objects[o.id].surface(fl.id)
    assert model.helper_surface(f2) and f2.settings["material"] == "wood"
    assert new.objects[o.id].geo.line(lid).data == {"surface": fl.id, "hidden": True, "color": (1.0, 0.0, 0.0)}
    return f"kern_3 upgraded ({len(found)} keys, none German); a rich scene in version 3 reads back exactly"


def test_frozen_reader_unchanged(h=None):
    from sketch_machine import legacy_1_6
    folder = os.path.dirname(legacy_1_6.__file__)
    own = {"__init__.py", "i18n.py", "read.py"}
    existing = {f for f in os.listdir(folder) if f.endswith(".py")}
    assert existing == set(legacy_1_6.FROZEN) | own, f"other files: {sorted(existing ^ (set(legacy_1_6.FROZEN) | own))}"
    for f, blob in legacy_1_6.FROZEN.items():
        text = open(os.path.join(folder, f), "rb").read().replace(b"\r\n", b"\n")
        assert hashlib.sha1(b"blob %d\0" % len(text) + text).hexdigest() == blob, \
            f"legacy_1_6/{f} differs from the state {legacy_1_6.SNAPSHOT} – frozen code is never changed"
    return f"{len(legacy_1_6.FROZEN)} files equal to the state {legacy_1_6.SNAPSHOT}"


def test_a_old_model_gives_it_only_in_frozen_reader(h=None):
    """The old scene model is deleted from the program (report 10): its files no longer exist, and whoever opens a
    file of version 4 loads scene classes of the old model (Scene, StrokeObject, Curve) only from the
    frozen reader."""
    gone = [f for f in ("scene.py", "scene_surfaces.py", "edges.py", "extruding.py", "netedit.py", "inseln.py")
           if os.path.exists(os.path.join(ROOT, "sketch_machine", f))]
    assert not gone, f"files of the old model in the program: {gone}"
    code = ("import sys; from sketch_machine.core import file; file.open_scene(sys.argv[1]); "
            "from sketch_machine.legacy_1_6 import scene as old; "
            "print(sorted(n for n, m in list(sys.modules.items()) if n.startswith('sketch_machine') "
            "and not n.startswith('sketch_machine.legacy_1_6') "
            "and any(getattr(m, k, None) is getattr(old, k) for k in ('Scene', 'StrokeObject', 'Curve'))))")
    r = subprocess.run([sys.executable, "-c", code, os.path.join(OLD, "fassung_4.sketch.json")], cwd=ROOT,
                       capture_output=True, text=True, env=dict(os.environ, PYTHONUTF8="1"), timeout=300)
    assert r.returncode == 0, r.stderr[-1500:]
    assert r.stdout.strip() == "[]", f"opening loads scene classes outside the frozen reader: {r.stdout.strip()}"
    return "no file of the old model; opening a version 4 file loads its classes only from legacy_1_6"


def test_broken_files_report_itself_readable(h=None):
    """Review G4, N5: a file that cannot be opened reports a sentence for the artist (model.Unreadable)
    instead of a raw Python exception – no matter where reading fails; none opens halfway. The own messages (a
    newer Mule) stay, a disk error stays an OSError."""
    from sketch_machine import scenefile
    from sketch_machine.i18n import tr
    from sketch_machine.core import file, model
    folder = tempfile.mkdtemp(prefix="mule_kaputt_")
    cases = {"leer.mule": b"", "text.mule": b"hallo", "liste.mule": b"[1, 2]", "zeichen.mule": b'"abc"',
              "ohne_objekte.mule": b'{"format": "mule-kern", "version": 3}',
              "objekte_kaputt.mule": b'{"format": "mule-kern", "version": 3, "objekte": [1]}',
              "without_objects.mule": b'{"format": "mule-core", "version": 4}',
              "objects_broken.mule": b'{"format": "mule-core", "version": 4, "objects": [1]}',
              "alt_kaputt.mule": b'{"format": "sketch-machine-scene", "version": 6, "strokes": 5}',
              "binaer_kurz.mule": scenefile.MAGIC + (500).to_bytes(8, "little") + b'{"format"'}
    try:
        for name, content in cases.items():
            p = os.path.join(folder, name)
            open(p, "wb").write(content)
            try:
                file.open_scene(p)
            except model.Unreadable as exc:
                record = tr("„{0}“ cannot be opened: the file is damaged or not a Mule scene.").format(name)
                assert str(exc).startswith(record), (name, str(exc))
            else:
                raise AssertionError(f"{name} opens")
        p = os.path.join(folder, "neu.mule")
        open(p, "wb").write(b'{"format": "mule-kern", "version": 99, "objekte": []}')
        try:
            file.open_scene(p)
        except model.Unreadable as exc:
            assert "99" in str(exc) and "Mule" in str(exc) and "Error" not in str(exc), str(exc)
        try:
            file.open_scene(os.path.join(folder, "gibt_es_nicht.mule"))
        except model.Unreadable:
            raise AssertionError("a missing file is not a content error")
        except OSError:
            pass
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return f"{len(cases)} broken files rejected with a sentence"


def test_save_guard_differs_old_and_foreign(h=None):
    """Review G4, N5: saving onto an existing file that is not in the core format: a scene of an older
    Mule (OldVersion) and a file that is not a readable Mule scene (NoScene) are rejected – with the
    correct message – and stay byte for byte; an empty file carries nothing and is overwritten."""
    from sketch_machine.i18n import tr
    from sketch_machine.core import file
    source = open(os.path.join(ROOT, "sketch_machine", "legacy_1_6", "scene.py"), encoding="utf-8").read()
    assert f'FILE_FORMAT = "{file.OLD_FORMAT}"' in source, "the format of the old files is named differently"
    for f in sorted(os.listdir(OLD)):
        expected = "mule-core" if f == "kern_4.mule" else "mule-kern" if f.startswith("kern") else file.OLD_FORMAT
        assert file._format(os.path.join(OLD, f)) == expected, f
    folder = tempfile.mkdtemp(prefix="mule_schutz_")
    session = file.empty()
    old = open(os.path.join(OLD, "fassung_6.mule"), "rb").read()
    try:
        for name, content, error, record in (
                ("alt.mule", old, file.OldVersion, "{0} ist eine Szene eines älteren Mule. Sie wird nicht "
                                                     "überschrieben – bitte unter einem anderen Namen sichern."),
                ("bild.mule", b"\x89PNG\r\n\x1a\n" + b"\0" * 40, file.NoScene, None),
                ("kaputt.mule", b'{"format": "mule-k', file.NoScene, None),
                ("leer.mule", b"", None, None)):
            p = os.path.join(folder, name)
            open(p, "wb").write(content)
            try:
                file.save(session, p)
            except OSError as exc:
                assert type(exc) is error, (name, type(exc).__name__)
                expected = tr(record or "{0} ist keine lesbare Mule-Szene (beschädigt oder ein anderes Format). Sie "
                              "wird nicht überschrieben – bitte unter einem anderen Namen sichern.").format(name)
                assert str(exc) == expected, (name, str(exc))
                assert open(p, "rb").read() == content, f"{name} changed"
            else:
                assert error is None, f"{name} was overwritten"
                assert file.is_core_file(p)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return "old, foreign, broken rejected (own messages), empty overwritten"
