"""Integrity check of the scene (Scene.check): every reference names something that exists, ids are unique, and
derived data matches its sources. Mixed into model.Scene (CheckMixin)."""
import numpy as np

from .blocks import frozen, result


class CheckMixin:
    def check(self, strict=False):
        """Consistency of the whole scene (tests; after every step when CHECK is on):
          - ids of objects, lines, surfaces, paint strokes and the "id" entries in the settings (cameras, poses, shot
            notes) are unique in the scene – and EVERY id that occurs or is named (_ids) lies below the next free one:
            what is named and deleted is never given out again;
          - every reference between objects (_refs) points to something of the right kind: parent to a null (it exists,
            no cycle); the source of an instance to an object, path and up of an array to a line, the plane under a line
            or paint stroke (data["plane"]) to a drawing plane or a mesh, the surface under it (data["surface"]) to a
            surface, the flipbook plane to a drawing plane, the origin of a copied border line to a line of its object,
            anchors and arms of notes to a line or paint stroke or to an object or surface. What may be deleted without
            the reference falling (the source of an instance, path and up of an array, origin, note anchor: they then
            show nothing) may be missing;
          - every picture in settings["assets"] of the scene is bytes, and every name a board or drawing plane names
            (named_images) is a name (audit G4, N1: the converter stored the pictures as Base64 text). That a named
            picture is MISSING is a state of the scene, not an error: brief and board report it ("picture(s) missing",
            test_brief_content);
          - per line object its block (Geo.check) and the references between its parts: a binding (Line.on_surface,
            Stroke.on_surface) names a surface of THIS object, a bound line has a location (uv) per position, a bound
            paint stroke one per point, no paint stroke is bound to a frozen surface; border and net of a surface name
            lines of the object – unless the surface holds its shape (data["shape"], frozen) or has none; numbers in
            border (members, sources, lengthwise lines) point into border.
        strict: like Geo.check (no pieces of length zero, connections are nodes). -> True (otherwise AssertionError
        with the reason)."""
        kind = {}  # id -> ("object", kind) | ("line", object id) | ("surface", object id) | ("stroke", ..) | ("settings", ..)
        for o in self.objects.values():
            own = [(o.id, ("object", o.kind))]
            if o.kind == "lines":
                own += [(ln.id, ("line", o.id)) for ln in o.geo.lines] + [(f.id, ("surface", o.id)) for f in o.surfaces] + \
                          [(st.id, ("stroke", o.id)) for st in o.paint]
            own += [(k, ("settings", o.id)) for k in _settings_ids(o.settings)]
            for k, what in own:
                assert k not in kind, f"Id {k} twice (object {o.id})"
                kind[k] = what
            for k in _ids(o):
                assert k < self._next, f"Object {o.id}: id {k} not below the next free one ({self._next})"
        valid = {"null": lambda w: w == ("object", "null"), "object": lambda w: w[0] == "object",
                "line": lambda w: w[0] == "line", "plane": lambda w: w == ("object", "plane"),
                "part": lambda w: w[0] in ("line", "stroke"), "object_surface": lambda w: w[0] in ("object", "surface"),
                "plane_mesh": lambda w: w in (("object", "plane"), ("object", "mesh")), "surface": lambda w: w[0] == "surface"}
        scene = self.objects.get(0)
        images = (scene.settings.get("assets") if scene is not None else None) or {}
        for name, data in images.items():
            assert isinstance(data, (bytes, bytearray, memoryview)), f"Image {name}: {type(data).__name__} instead of bytes"
        for name in named_images((o.kind, o.settings) for o in self.objects.values()):
            assert isinstance(name, str), f"an image is named with {type(name).__name__} instead of a name"
        for o in self.objects.values():
            for what, k, expected, may_missing in _refs(o):
                w = kind.get(k)
                assert w is not None or may_missing, f"Object {o.id}: {what} {k} does not exist"
                assert w is None or valid[expected](w), f"Object {o.id}: {what} {k} is {w}, expected {expected}"
            circle, e = {o.id}, o.parent
            while e is not None and e in self.objects:
                assert e not in circle, f"Object {o.id}: parents form a cycle"
                circle.add(e)
                e = self.objects[e].parent
            if o.kind != "lines":
                continue
            geo = o.geo
            geo.check(strict)
            fl_ids = {f.id: f for f in o.surfaces}
            for ln in geo.lines:
                origin = ln.data.get("origin")
                if origin is not None and origin[0] in self.objects:
                    w = kind.get(origin[1])
                    assert w is None or w == ("line", origin[0]), f"Object {o.id}, line {ln.id}: origin {origin} is {w}"
                if ln.on_surface is None:
                    continue
                assert ln.on_surface[0] in fl_ids, f"Object {o.id}, line {ln.id}: bound to surface {ln.on_surface[0]}, which it does not have"
                assert len(ln.on_surface[1]) == len(ln.idx), \
                    f"Object {o.id}, line {ln.id}: binding to {ln.on_surface[0]} without a location per position"
            for st in o.paint:
                if st.on_surface is None:
                    assert st.points is not None, f"Object {o.id}, paint stroke {st.id}: neither bound nor points"
                    continue
                assert st.on_surface[0] in fl_ids, f"Object {o.id}, paint stroke {st.id}: bound to surface {st.on_surface[0]}, which it does not have"
                assert not frozen(fl_ids[st.on_surface[0]]), f"Object {o.id}, paint stroke {st.id}: bound to a frozen surface"
                assert len(st.on_surface[1]) == len(st.width), f"Object {o.id}, paint stroke {st.id}: location and widths of different length"
            for f in o.surfaces:
                d = f.data
                missing = [i for i in _surfaces_names(f) if geo.line(i) is None]
                assert not missing or d.get("shape") is not None or frozen(f) or result(f, geo) is None, \
                    f"Object {o.id}, surface {f.id}: names missing lines {missing[:5]} and holds no shape"
                numbers = [i for i, _flipped in d.get("members", ()) if i is not None] + \
                          [q for q in d.get("sources", ()) if q is not None] + [ri for ri, _col in d.get("rails", ())]
                assert all(0 <= i < len(f.border) for i in numbers), f"Object {o.id}, surface {f.id}: number outside of border"
        return True


def named_images(pairs):
    """Names of the pictures (settings["assets"] of the scene, object 0) that something names: pictures on the boards
    of all notes (ordinary, project and shot notes) and the picture of a drawing plane. pairs: (kind, settings) per
    object – from the core or from the tree of the file."""
    boards, out = [], set()
    for kind, e in pairs:
        if kind == "note":
            boards.append(e.get("board"))
        elif kind == "plane" and e.get("picture"):
            out.add(e["picture"].get("asset"))
        elif kind == "scene":
            tm = e.get("timing") or {}
            boards += [(e.get("global_note") or {}).get("board"), (tm.get("global_note") or {}).get("board")]
            boards += [nd.get("board") for nd in tm.get("notes") or ()]
    out.update(it.get("file") for b in boards if b for it in b.get("items") or ()
               if hasattr(it, "get") and it.get("kind") == "image")
    out.discard(None)
    return out


def _settings_ids(settings):
    """"id" entries in settings (cameras, poses, shot notes in object 0): ids of their own."""
    stack = [settings]
    while stack:
        v = stack.pop()
        if hasattr(v, "items"):
            for k, x in v.items():
                if k == "id" and isinstance(x, (int, np.integer)) and not isinstance(x, bool):
                    yield int(x)
                else:
                    stack.append(x)
        elif isinstance(v, (tuple, list)):
            stack.extend(v)


def _surfaces_names(f):
    """ids a surface names in its border and net."""
    yield from (i for e in f.border for i in (e if isinstance(e, tuple) else (e,)))
    net = f.data.get("net")
    if net:
        yield from (int(i) for k in ("u", "v") for ids, _at in net[k] for i in (ids if isinstance(ids, (tuple, list)) else (ids,)))


def _note_entries(o):
    """The note entries of an object: the note itself – in object 0 the project note and the shot notes."""
    e = o.settings
    if o.kind == "note":
        yield e
    elif o.kind == "scene":
        tm = e.get("timing") or {}
        yield from (d for d in [e.get("global_note"), tm.get("global_note"), *(tm.get("notes") or ())] if d)


def _refs(o):
    """Every reference of an object to something outside itself -> (what, id, kind of the target, may be missing).
    The one list for check and _ids."""
    if o.parent is not None:
        yield "Eltern", int(o.parent), "null", False
    if o.kind == "null":
        p = o.settings.get("params") or {}
        for key, expected in (("source", "object"), ("path", "line"), ("up", "line")):
            if p.get(key) is not None:
                yield f"params.{key}", int(p[key]), expected, True
    if o.kind == "lines":
        if o.settings.get("flipbook") is not None:
            yield "Flipbook-Ebene", int(o.settings["flipbook"]), "plane", False
        for t in (*o.geo.lines, *o.paint):
            if t.data.get("plane") is not None:
                yield f"Ebene unter {t.id}", int(t.data["plane"]), "plane_mesh", False
            if t.data.get("surface") is not None:
                yield f"Surface under {t.id}", int(t.data["surface"]), "surface", False
            origin = t.data.get("origin")
            if origin is not None:
                yield f"Origin of {t.id}", int(origin[1]), "line", True
    for nd in _note_entries(o):  # (0 in an anchor: deleted – delete.DELETED)
        for a in nd.get("anchors") or ():
            if a.get("curve"):
                yield "Notiz-Anker", int(a["curve"]), "part", True
            for m in a.get("members") or ():
                if m.get("curve"):
                    yield "Note arm (line)", int(m["curve"]), "part", True
                if m.get("obj"):
                    yield "Notiz-Arm (Objekt)", int(m["obj"]), "object_surface", True


def _ids(o):
    """All ids that occur on an object: its own, those of its lines, surfaces and paint strokes, every "id" entry in
    its settings – and every id it NAMES (border and net lines of its surfaces, the surface under a line or paint
    stroke, every reference outward: _refs): what is named may be deleted and still must never be given out again."""
    yield o.id
    for ln in o.geo.lines:
        yield ln.id
        if ln.on_surface is not None:
            yield ln.on_surface[0]
    for s in o.paint:
        yield s.id
        if s.on_surface is not None:
            yield s.on_surface[0]
    for f in o.surfaces:
        yield f.id
        yield from _surfaces_names(f)
    yield from _settings_ids(o.settings)
    for t in (*o.geo.lines, *o.paint):
        origin = t.data.get("origin")
        if origin is not None:
            yield int(origin[0])
    yield from (k for _what, k, _target, _missing in _refs(o))
