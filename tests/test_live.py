"""Live review (live.py, live_loader.py, live_kit): deliveries appear and are swapped at the same object, messages go out
with part, prim and spot, states follow the answers; broken files, undo, saving."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave

import numpy as np
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from tests.harness import H, line
from tests import core_build as ka
from sketch_machine import live, live_loader, note_board, review
from sketch_machine.core import file, model, read


def _usd(path, boxes, up="Y", meters=1.0, color=None, half=False):
    """USD file with boxes: {prim name: (center, size)} in the file's own space."""
    from pxr import Gf, Usd, UsdGeom
    tmp = path + ".build.usda"
    stage = Usd.Stage.CreateNew(tmp)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z if up == "Z" else UsdGeom.Tokens.y)
    UsdGeom.SetStageMetersPerUnit(stage, meters)
    UsdGeom.Xform.Define(stage, "/part")
    for name, (c, s) in boxes.items():
        m = UsdGeom.Mesh.Define(stage, "/part/" + name)
        c, s = np.array(c, float), np.array(s, float) / 2
        m.CreatePointsAttr([Gf.Vec3f(*(c + s * np.array(k))) for k in
                            [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]])
        m.CreateFaceVertexCountsAttr([4] * 6)
        m.CreateFaceVertexIndicesAttr([0, 3, 2, 1, 4, 5, 6, 7, 0, 1, 5, 4, 2, 3, 7, 6, 1, 2, 6, 5, 0, 4, 7, 3])
        if color:
            m.CreateDisplayColorAttr([Gf.Vec3f(*color)])
    stage.Save()
    del stage
    with open(tmp, "rb") as f:
        data = f.read()
    with open(path + ".tmp", "wb") as f:
        f.write(data[:len(data) // 2] if half else data)
    os.replace(path + ".tmp", path)
    os.remove(tmp)


class _Audio:
    """Instead of a microphone: silence, clip gives a second of it."""

    def __init__(self, path, parent=None):
        self.path, self.ok, self.error, self.frames, self.device_name = path, True, "", 16000, "Test"
        self._wave(path)

    def _wave(self, path):
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\0\0" * 16000)

    def clip(self, a, b, target, now=None):
        self._wave(target)
        self.span = (a, b)
        return 1.0

    def stop(self):
        pass


class _Ears:
    """Instead of Whisper: hears what the test says (seconds relative to the first click)."""
    texts = []

    def __init__(self, s):
        self.s = s

    def put(self, job):
        click = job["_send"]["click"] - job["_send"]["from"]
        self.s._understood(job, {"segments": [{"start": click + a, "end": click + b, "text": t, "words": [
            [w, click + wa, click + wb] for w, wa, wb in (rest[0] if rest else ())]} for a, b, t, *rest in self.texts]})

    def stop(self):
        pass


class _Run:
    def __init__(self, h):
        self.h = h
        self.base = tempfile.mkdtemp()
        self.old = review.reviews_dir, review.AudioWriter, live.whisper_command, h.w.review.cursor
        os.makedirs(os.path.join(self.base, "reviews"))
        review.reviews_dir = lambda: os.path.join(self.base, "reviews")
        review.AudioWriter = _Audio
        live.whisper_command = lambda: None
        h.new_scene()
        self.live = h.w.live
        self.folder = os.path.join(self.base, "live")

    def __enter__(self):
        self.live.start(self.folder)
        self.live.ears = _Ears(self.live)
        _Ears.texts = []
        return self

    def __exit__(self, *exc):
        self.live.end()
        review.reviews_dir, review.AudioWriter, live.whisper_command, self.h.w.review.cursor = self.old
        self.h.new_scene()
        shutil.rmtree(self.base, ignore_errors=True)

    def drop(self, name, boxes, note=None, **kw):
        if note is not None:
            with open(os.path.join(self.folder, "parts", name + ".json"), "w", encoding="utf-8") as f:
                json.dump(note, f)
        _usd(os.path.join(self.folder, "parts", name + ".usda"), boxes, **kw)

    def until(self, condition, what, seconds=40):
        end = time.monotonic() + seconds
        while not condition():
            assert time.monotonic() < end, f"not reached: {what}"
            self.h.pump(0.05)

    def part(self, name):
        return self.live.folder.parts.get(name) or live.Part(name)

    def click(self, point):
        """A real click into the view at a world point (the review's "Mark" tool is on)."""
        pos = self.h.scr(np.array(point, float))
        pos = pos if isinstance(pos, QPoint) else pos.toPoint()
        self.h.w.review.cursor = lambda: self.h.v.mapToGlobal(pos)
        QTest.mouseClick(self.h.v, Qt.LeftButton, Qt.NoModifier, pos)
        self.h.pump(0.05)

    def message(self, fid):
        with open(os.path.join(self.folder, "feedback", fid, "feedback.json"), encoding="utf-8") as f:
            return json.load(f)


A = {"base": ((0, 0.5, 0), (2, 1, 2)), "boom": ((0, 3, 0), (0.5, 1, 0.5))}
B = {"base": ((0, 0.5, 0), (2, 1, 2)), "boom": ((0, 5, 0), (0.5, 1, 0.5))}


def test_parts_appear_and_are_swapped(h: H):
    """A delivery appears as one object; the next version takes its place – same object, no undo step, nothing to save."""
    with _Run(h) as r:
        steps = len(h.sc.core._undo)
        r.drop("crane", A, color=(0.8, 0.2, 0.1))
        r.drop("quay", {"slab": ((0, -0.5, 0), (20, 1, 20))})
        r.until(lambda: r.part("crane").version == 1 and r.part("quay").version == 1, "both parts shown")
        p = r.part("crane")
        o = h.sc.core.objects[p.object]
        assert o.kind == "mesh" and o.name == "crane" and h.sc.core.objects[o.parent].name == "Live"
        assert o.geo.net.triangle_count == 24 and np.allclose(o.geo.net.colors[0], live_loader.for_the_eye((0.8, 0.2, 0.1)), atol=1e-3)
        assert len(h.sc.core._undo) == steps and not h.sc.dirty, "deliveries are no steps of the artist"
        oid, live_state = p.object, r.live.state(p)
        assert live_state == live.NEW and h.v.ws.live_tint.get(oid), "new: flashes"
        r.drop("crane", B)
        r.until(lambda: r.part("crane").version == 2, "second version shown")
        assert r.part("crane").object == oid and abs(h.sc.core.objects[oid].geo.net.bbox[1][1] - 5.5) < 1e-5
        assert [n for n, _ in r.live.versions("crane")] == [1, 2], "both archived"
        assert sum(o.kind == "mesh" for o in h.sc.core.objects.values()) == 2
        os.utime(os.path.join(r.folder, "parts", "crane.usda"))  # touched, same content: no new version
        h.pump(1.5)
        assert r.part("crane").version == 2 and len(r.live.versions("crane")) == 2
        assert r.live.show_version("crane", 1)
        r.until(lambda: r.part("crane").version == 1, "older version shown again")
        assert r.part("crane").latest == 2 and len(r.live.versions("crane")) == 2
        os.remove(os.path.join(r.folder, "parts", "quay.usda"))
        r.until(lambda: r.part("quay").object is None, "part taken out")
        assert sum(o.kind == "mesh" for o in h.sc.core.objects.values()) == 1


def test_click_talk_send(h: H):
    """Click on a part, talk, Enter: the message names part, version, prim and spot in the file's space; the part is purple
    (new), orange, red, and after the answer green (updated). What was said long before the click does not belong to it."""
    with _Run(h) as r:
        boxes = {"base": ((0, 0, 50), (200, 200, 100)), "boom": ((0, 0, 300), (50, 50, 100))}  # centimeters, Z up
        r.drop("crane", boxes, up="Z", meters=0.01)
        r.until(lambda: r.part("crane").version == 1, "part shown")
        p = r.part("crane")
        assert np.allclose(p.net.bbox[1], (1, 3.5, 1), atol=1e-4), p.net.bbox
        h.camera([0, 1.5, 0], 12.0, (0.0, 0.0, 1.0))
        h.pump(2.8)
        assert h.v.ws.live_tint[p.object][:3] == live.COLORS[live.NEW], "the flash is over: new stays purple"
        assert not h.v.ws.live_outline, "outline: only if switched on"
        before = h.v.grabFramebuffer()
        r.click([0, 3, 0.25])
        assert r.live.draft is not None and r.live.draft.parts(r.live) == ["crane"]
        assert r.live.state(p) == live.DRAFT and h.v.ws.live_tint[p.object][:3] == live.COLORS[live.DRAFT]
        assert h.w.live_bar.isVisibleTo(h.w.views)
        h.pump(0.2)
        img = h.v.grabFramebuffer()  # the state is a tint over the whole part (Felix 10.12.)
        orange = lambda c: c.red() > 200 and 110 < c.green() < 170 and c.blue() < 80
        warmer = sum(1 for x in range(0, img.width(), 3) for y in range(0, img.height(), 3)
                     if (img.pixelColor(x, y).red() - img.pixelColor(x, y).blue())
                     > (before.pixelColor(x, y).red() - before.pixelColor(x, y).blue()) + 20)
        assert warmer > 100, warmer  # the whole part: purple -> orange
        r.live.set_colors(outline=True)
        h.pump(0.2)
        img = h.v.grabFramebuffer()
        rows = range(0, img.height() * 4 // 5, 2)  # (below: the mode icon of the view, orange itself)
        ring = sum(orange(img.pixelColor(x, y)) for x in range(0, img.width(), 2) for y in rows)
        assert ring > 40, ring
        r.live.set_colors(outline=False)
        r.drop("crane", {**boxes, "boom": ((0, 0, 500), (50, 50, 100))}, up="Z", meters=0.01, note={"answers": []})
        r.until(lambda: "crane" in r.live.waiting(), "next version loaded")
        h.pump(0.6)
        assert p.version == 1, "not swapped while the artist talks about it"
        _Ears.texts = [(-20, -18, "Etwas ganz anderes."), (-1.5, -0.2, "Also der Ausleger"), (0.1, 2, "der ist mir zu dick.")]
        h.v.setFocus()
        QTest.keyClick(h.v, Qt.Key_Return)
        assert r.live.draft is None and "F001" in r.live.folder.messages
        d = r.message("F001")
        assert d["text"] == "Also der Ausleger der ist mir zu dick.", d["text"]
        assert d["parts"][0]["name"] == "crane" and d["parts"][0]["version"] == 1 and d["parts"][0]["latest"] == 2
        m = d["marks"][0]
        assert m["prim"] == "/part/boom" and np.allclose(m["point_in_file"], (0, -25, 300), atol=4), m
        assert "dick" in m["said"] and os.path.isfile(os.path.join(r.folder, "feedback", "F001", m["image"]))
        text = open(os.path.join(r.folder, "feedback", "F001", "message.md"), encoding="utf-8").read()
        assert "/part/boom" in text and "v2 had already arrived" in text
        r.until(lambda: p.version == 2, "swapped after sending")
        assert r.live.state(p) == live.SENT, "v2 was built without knowing the message"
        with open(os.path.join(r.folder, "feedback", "F001", "taken.json"), "w") as f:
            json.dump({"by": "x"}, f)
        r.until(lambda: r.live.state(p) == live.WORKING, "an agent took it")
        r.drop("crane", {**boxes, "boom": ((0, 0, 300), (20, 20, 100))}, up="Z", meters=0.01, note={"answers": ["F001"], "by": "x"})
        r.until(lambda: p.version == 3, "answer shown")
        assert r.live.state(p) == live.UPDATED and r.live.folder.messages["F001"].closed and p.by == "x"
        assert h.v.ws.live_tint[p.object][3] > 0, "the answer comes in (purple, then green)"
        r.click([0, 3, 0.1])
        assert r.live.approve() == ["crane"] and r.live.state(p) == live.FIXED and r.live.draft is None
        s = json.load(open(os.path.join(r.folder, "status.json"), encoding="utf-8"))
        assert s["parts"]["crane"]["state"] == "fixed" and s["mule"] == "running"
        assert s["parts"]["crane"]["fixed_version"] == 3 and s["parts"]["crane"]["approved_version"] == 3


def test_colors_follow_the_states_and_the_switches(h: H):
    """New stays purple until clicked; a click without recording a mark counts as looked at (no color); approved only
    with its switch (turquoise); "Show colors" off: nothing; when the Live Review ends: nothing."""
    with _Run(h) as r:
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "part shown")
        p = r.part("crane")
        h.camera([0, 1.5, 0], 12.0, (0.0, 0.0, 1.0))
        h.pump(2.8)
        assert h.v.ws.live_tint[p.object][:3] == live.COLORS[live.NEW]
        r.live.set_colors(on=False)
        assert not h.v.ws.live_tint and not h.v.ws.live_outline, "switched off: no colors"
        r.live.set_colors(on=True)
        assert h.v.ws.live_tint[p.object][:3] == live.COLORS[live.NEW]
        r.live.looked_at(p.object)
        assert r.live.state(p) == live.SEEN and p.object not in h.v.ws.live_tint, "clicked once: no color"
        oid = p.object
        assert r.live.approve(["crane"]) == ["crane"]
        h.pump(2.8)
        assert r.live.state(p) == live.FIXED and oid not in h.v.ws.live_tint, "approved: only with its switch"
        r.live.set_colors(approved=True)
        assert h.v.ws.live_tint[oid][:3] == live.COLORS[live.APPROVED]
    assert not h.v.ws.live_tint, "the Live Review is over: no colors"


def test_a_click_on_a_part_counts_as_looked_at(h: H):
    with _Run(h) as r:
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "part shown")
        p = r.part("crane")
        h.camera([0, 1.5, 0], 12.0, (0.0, 0.0, 1.0))
        assert r.live.state(p) == live.NEW
        r.click([0, 3, 0.25])
        assert p.reviewed == 1 and p.object not in h.v.ws.live_tint or r.live.state(p) == live.DRAFT


def test_marks_taken_back_discard_and_whole_scene(h: H):
    """Ctrl+Z takes back the last mark, without marks the message is gone; a click beside everything is about the scene;
    drawn lines go along."""
    with _Run(h) as r:
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "part shown")
        h.camera([0, 1.5, 0], 12.0, (0.0, 0.0, 1.0))
        r.click([0, 3, 0.25])
        r.click([0, 0.5, 1.0])
        assert len(r.live.draft.marks) == 2 and [m["prim"] for m in r.live.draft.marks] == ["/part/boom", "/part/base"]
        h.w.review.undo_mark()
        assert len(r.live.draft.marks) == 1
        h.w.review.undo_mark()
        assert r.live.draft is None and r.live.state(r.part("crane")) == live.SEEN
        r.click([0, 3, 0.25])
        r.live.discard()
        assert r.live.draft is None and not r.live.folder.messages and not h.v.ws.review_pins
        r.click([1.8, 3.6, 0])
        oid = ka.lines(h, [np.array([[2.0, 0, 0], [3.0, 1, 0], [4.0, 0, 0]])]) if hasattr(ka, "lines") else None
        h.w.live_bar.text.setText("hier fehlt ein Schuppen")
        QTest.keyClick(h.w.live_bar.text, Qt.Key_Return)
        d = r.message("F001")
        assert d["parts"] == [] and d["typed"] == "hier fehlt ein Schuppen" and "ray" in d["marks"][0]
        if oid is not None:
            assert d["drawn"] and d["view"] == "view.jpg"


def test_broken_file_undo_save(h: H):
    """A broken delivery is reported and changes nothing; undo of an older step does not bring back an old shape; a saved
    scene opens with the newest shown version and the live review finds its parts again."""
    with _Run(h) as r:
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "part shown")
        p = r.part("crane")
        r.drop("crane", B, half=True)
        r.until(lambda: p.error, "error reported")
        assert p.version == 1 and len(r.live.versions("crane")) == 1
        h.sc.core.write(p.object, visible=False)  # a step of the artist that remembers the shape of v1
        h.sc.core.step()
        r.drop("crane", B)
        r.until(lambda: p.version == 2 and not p.error, "repaired")
        net = h.sc.core.objects[p.object].geo.net
        h.sc.core.undo()
        h.v._changed()
        r.until(lambda: h.sc.core.objects[p.object].geo.net is net, "still the newest shape")
        assert h.sc.core.objects[p.object].visible
        path = os.path.join(r.base, "szene.mule")
        file.save(h.sc, path)
        r.live.approve(["crane"])
        r.live.stop()
        scene, _ = file.open_scene(path)
        assert not scene.warnings, scene.warnings
        o = next(o for o in scene.core.objects.values() if o.settings.get("live") == "crane")
        assert abs(read.mesh_net(o).bbox[1][1] - 5.5) < 1e-5
        h.v.set_scene(scene)
        r.live.start(r.folder)
        p = r.part("crane")
        r.until(lambda: p.net is not None, "shown again")
        assert p.object == o.id and p.version == 2 and r.live.state(p) == live.APPROVED
        assert sum(x.kind == "mesh" for x in scene.core.objects.values()) == 1


def test_agents_script(h: H):
    """live_kit/mule_live.py: publish waits until Mule shows the part, wait takes a message, the answer closes it."""
    with _Run(h) as r:
        src = os.path.join(r.base, "build.usda")
        script = os.path.join(r.folder, "mule_live.py")

        def call(*args):
            p = subprocess.Popen([sys.executable, script, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            r.until(lambda: p.poll() is not None, "script ended", 60)
            return p.returncode, p.stdout.read().decode("utf-8")
        _usd(src, A)
        code, out = call("publish", src, "--name", "crane", "--by", "a")
        assert code == 0 and "v1 is in Mule" in out, out
        _usd(src, A, half=True)
        code, out = call("publish", src, "--name", "crane")
        assert code == 1 and "cannot read" in out, out
        assert "Nothing new" in call("wait", "--seconds", "0")[1]
        r.until(lambda: r.part("crane").object is not None, "part shown")
        h.camera([0, 1.5, 0], 12.0, (0.0, 0.0, 1.0))
        r.click([0, 3, 0.25])
        _Ears.texts = [(0, 1, "Länger bitte – „so“.")]
        r.live.send()
        code, out = call("wait", "--by", "a", "--seconds", "5")
        assert "F001" in out and "Länger bitte – „so“." in out and "mark_1.jpg" in out, out
        assert "Nothing new" in call("wait", "--seconds", "0")[1], "taken only once"
        r.until(lambda: r.live.state(r.part("crane")) == live.WORKING, "taken")
        _usd(src, B)
        code, out = call("publish", src, "--name", "crane", "--answers", "F001")
        assert code == 0 and "v2 is in Mule" in out, out
        assert "0 open message(s)" in call("status")[1]
        assert call("publish", src, "--answers", "F099")[0] != 0


def test_instances_and_material_color(h: H):
    """Loader: a point instancer is spread out at its places (prototypes not shown by themselves), masses become boxes; without
    displayColor the material's color counts."""
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade
    base = tempfile.mkdtemp()
    try:
        path = os.path.join(base, "wald.usda")
        stage = Usd.Stage.CreateNew(path)
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
        UsdGeom.SetStageMetersPerUnit(stage, 1.0)
        mat = UsdShade.Material.Define(stage, "/mat")
        sh = UsdShade.Shader.Define(stage, "/mat/s")
        sh.CreateIdAttr("UsdPreviewSurface")
        sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0.1, 0.6, 0.2))
        mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), "surface")
        inst = UsdGeom.PointInstancer.Define(stage, "/wald")
        UsdGeom.Xform.Define(stage, "/wald/protos/baum")
        m = UsdGeom.Mesh.Define(stage, "/wald/protos/baum/netz")
        m.CreatePointsAttr([(0, 0, 0), (1, 0, 0), (0, 2, 0)])
        m.CreateFaceVertexCountsAttr([3])
        m.CreateFaceVertexIndicesAttr([0, 1, 2])
        UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(mat)
        inst.CreatePrototypesRel().AddTarget("/wald/protos/baum")
        inst.CreatePositionsAttr([(10, 0, 0), (20, 0, 0), (30, 0, 5)])
        inst.CreateProtoIndicesAttr([0, 0, 0])
        UsdGeom.XformCommonAPI(inst).SetTranslate((0, 0, 100))
        stage.Save()
        del stage
        arrays, info = live_loader.read(path)
        assert info["triangles"] == 3 and info["parts"] == [["/wald", 0]], info
        assert np.allclose(arrays["vertices"][3:6], [(20, 0, 100), (21, 0, 100), (20, 2, 100)]), arrays["vertices"]
        assert np.allclose(arrays["colors"], live_loader.for_the_eye((0.1, 0.6, 0.2)))
        from sketch_machine import geometry
        old, geometry.SCATTER_FROM = geometry.SCATTER_FROM, 2  # (heavier than this: shown as scatter, not expanded)
        try:
            arrays, info = live_loader.read(path)
        finally:
            geometry.SCATTER_FROM = old
        assert info["triangles"] == 0 and info["instances"] == 3 and info["scatter"] == ["/wald"], info
        sc = geometry.Scatter(*(arrays["s_" + k] for k in geometry.SCATTER_ARRAYS), parts=info["scatter"])
        assert sc.kinds == 1 and sc.triangle_count == 3 and np.allclose(sc.matrices[1, :, 3], (20, 0, 100))
        assert np.allclose(sc.bbox[0], (10, 0, 100)) and np.allclose(sc.bbox[1], (31, 2, 105)), sc.bbox
        assert np.allclose(sc.colors, live_loader.for_the_eye((0.1, 0.6, 0.2)))  # (the same colors as expanded)
    finally:
        from sketch_machine import geometry
        geometry._STAGES.clear()
        shutil.rmtree(base, ignore_errors=True)


def test_connected_words(h: H):
    seg = lambda a, b, t: {"start": a, "end": b, "text": t}
    segs = [seg(0, 2, "weg"), seg(6, 8, "dieser"), seg(9, 10, "Kran"), seg(11, 13, "ist schief")]
    assert [s["text"] for s in live.connected(segs, 11.5)] == ["dieser", "Kran", "ist schief"]
    assert [s["text"] for s in live.connected(segs, 20)] == [], "a click long after: nothing of it belongs to it"
    assert [s["text"] for s in live.connected([], 1)] == []


def test_answers_about_other_parts_and_copies(h: H):
    """Answering with another part settles a message; a copy of a part is the artist's own; undo brings back no ghosts;
    another folder leaves the parts of the scene alone; ending sends an open message."""
    from sketch_machine.core import file
    meshes = lambda: sorted((o.name, float(o.geo.net.bbox[1][1])) for o in h.sc.core.objects.values() if o.kind == "mesh")
    with _Run(h) as r:
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "crane")
        h.camera([0, 1.5, 0], 12.0, (0.0, 0.0, 1.0))
        r.click([0, 3, 0.25])
        r.live.send()
        r.drop("shed", {"b": ((9, 1, 0), (1, 1, 1))}, note={"answers": ["F001"]})
        r.until(lambda: r.part("shed").version == 1, "shed")
        assert r.live.folder.messages["F001"].closed and r.live.state(r.part("crane")) == live.SEEN
        h.v.set_select_mode(True)
        h.v.selection = [r.part("shed").object]
        assert h.v.duplicate(mode="objects", real=True)
        h.sc.core.step()
        h.pump(0.8)
        assert len(meshes()) == 3, "the copy stays"
        c = h.sc.core
        c.remove(r.part("crane").object)
        c.step()
        h.v._changed()
        r.drop("crane", B)
        r.until(lambda: r.part("crane").version == 2, "v2")
        c.undo()
        h.v._changed()
        h.pump(1.0)
        assert len(meshes()) == 3 and ("crane", 3.5) not in meshes(), meshes()
        r.click([0, 1, 0.25])
        assert r.live.draft is None, "outside the Review tab a click does not mark (the recording goes on)"
        h.v.set_review_tab(True)
        assert h.w.review.marking, "back in the Review tab: marking again"
        r.click([0, 1, 0.25])
        h.w.live_bar.text.setText("keep this")
        path = os.path.join(r.base, "scene.mule")
        file.save(h.sc, path)
        h.w.toggle_review()
        assert r.live.winding and not r.live.recording and r.message("F002")["typed"] == "keep this"
        assert not h.w.review.active and h.w.review_button.text().startswith("⏳"), "winding down: not recording, said so"
        r.drop("crane", A, note={"answers": ["F002"]})
        r.until(lambda: not r.live.active, "every message answered: the live review ends by itself")
        assert r.part("crane").version == 3 and h.w.delivery_toast.isVisibleTo(h.w.views)
        assert "crane v3" in h.w.delivery_toast.label.text() and "F002" in h.w._delivery_label.text()
        sc, _ = file.open_scene(path)
        h.v.set_scene(sc)
        was = meshes()
        r.live.start(os.path.join(r.base, "another"))
        h.pump(5.0)
        assert meshes() == was and len(was) == 3, "parts of another folder stay as they are"


def test_strokes_and_painted_pictures(h: H):
    """While marking, dragging draws a stroke (a mark with its points, picture with the stroke), a right click opens a
    picture of the view that paints like the board; a message is about one part, the strokes vanish with it."""
    from PySide6.QtTest import QTest as T
    with _Run(h) as r:
        r.drop("crane", A)
        r.drop("quay", {"q": ((4, 1, 0), (1, 1, 1))})
        r.until(lambda: r.part("crane").version == 1 and r.part("quay").version == 1, "parts")
        h.camera([1.5, 1.5, 0], 14.0, (0.0, 0.0, 1.0))
        pos = lambda p: (lambda q: q if isinstance(q, QPoint) else q.toPoint())(h.scr(np.array(p, float)))
        a, b = pos([-0.6, 2.0, 1.0]), pos([0.6, 3.0, 1.0])
        h.w.review.cursor = lambda: h.v.mapToGlobal(a)
        T.mousePress(h.v, Qt.LeftButton, Qt.NoModifier, a)
        for k in range(1, 11):
            T.mouseMove(h.v, a + (b - a) * (k / 10))
        T.mouseRelease(h.v, Qt.LeftButton, Qt.NoModifier, b)
        h.pump(0.1)
        d = r.live.draft
        assert d is not None and d.count("stroke") == 1 and d.parts(r.live) == ["crane"], d and d.marks
        m = d.marks[0]
        assert len(m["stroke"]) >= 5 and all(-1.5 < q[0] < 1.5 for q in m["stroke"]), m["stroke"]
        assert any(q.get("stroke") is not None for q in h.v.ws.review_pins)
        r.click([4, 1, 0.5])  # the quay: only pointed at
        assert r.live.draft.parts(r.live) == ["crane"] and r.live.draft.others() == ["quay"]
        board = h.w.review.open_sketch(h.v, 0, QPointF(pos([0, 1.5, 1.0])))
        h.pump(0.3)
        assert board is not None and board.paint_tool == "pen" and board.isVisible()
        port = board.view.viewport()
        c = port.rect().center()
        T.mousePress(port, Qt.LeftButton, Qt.NoModifier, c)
        for k in range(1, 8):
            T.mouseMove(port, c + QPoint(12 * k, 6 * k))
        T.mouseRelease(port, Qt.LeftButton, Qt.NoModifier, c + QPoint(84, 42))
        assert any(isinstance(i, note_board.StrokeItem) for i in board.gscene.items())
        T.keyClick(board.view, Qt.Key_Z, Qt.ControlModifier)  # the board's own undo, not the scene's
        assert not any(isinstance(i, note_board.StrokeItem) for i in board.gscene.items())
        T.mousePress(port, Qt.LeftButton, Qt.NoModifier, c)
        for k in range(1, 8):
            T.mouseMove(port, c + QPoint(12 * k, 6 * k))
        T.mouseRelease(port, Qt.LeftButton, Qt.NoModifier, c + QPoint(84, 42))
        T.keyClick(board.view, Qt.Key_Return)
        h.pump(0.3)
        assert h.w.review.sketch_board is None and r.live.draft.count("sketch") == 1
        assert not h.sc.dirty or not any(o.kind == "note" for o in h.sc.core.objects.values() if o.id not in (0,))
        r.live.send()
        msg = r.message("F001")
        assert [c["name"] for c in msg["parts"]] == ["crane"]
        kinds = [("stroke" if q.get("stroke") else "sketch" if q.get("sketch") else "mark") for q in msg["marks"]]
        assert kinds == ["stroke", "mark", "sketch"], kinds
        # a stroke makes no picture of its own (Felix 05.12.: five strokes, five pictures); the message has one picture
        # with all its strokes, marks and painted pictures keep theirs
        f001 = os.path.join(r.folder, "feedback", "F001")
        assert msg["marks"][0].get("stroke_in_file") and not msg["marks"][0].get("image")
        assert all(os.path.isfile(os.path.join(f001, q["image"])) for q in msg["marks"][1:])
        assert msg.get("strokes_picture") == "strokes.jpg" and os.path.isfile(os.path.join(f001, "strokes.jpg"))
        from PySide6.QtGui import QImage
        img = QImage(os.path.join(f001, "strokes.jpg"))
        mag = sum(1 for y in range(0, img.height(), 2) for x in range(0, img.width(), 2)
                  if (lambda c: c.red() > 170 and c.blue() > 110 and c.green() < 90)(img.pixelColor(x, y)))
        assert mag > 20, "the stroke is in it, in the pen's color"
        assert not os.path.isfile(os.path.join(h.w.review.folder, "marke_1.jpg")), "no picture rendered for the stroke"
        text = open(os.path.join(f001, "message.md"), encoding="utf-8").read()
        assert "only pointed at" in text and "strokes.jpg" in text
        assert not any(q.get("stroke") is not None for q in h.v.ws.review_pins), "the strokes go with the message"
        log = review.read_log(h.w.review.folder)
        assert [e.get("strich") is not None for e in log if e["typ"] == "marke"][:1] == [True]


def test_moments_and_look_from_the_artists_view(h: H):
    """A spoken "hier" becomes a picture from that view with a ring at the cursor (a resting cursor makes none); the
    agent asks with "look" and gets its new version rendered from the views of the message, or from any moment (--at)."""
    with _Run(h) as r:
        h.pump(0.1)
        assert h.w.review_button.text().startswith("● Live"), h.w.review_button.text()
        assert not h.w.review_action.isEnabled(), "a Review Round cannot start (it would end the Live Review)"
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "part shown")
        h.camera([0, 1.5, 0], 12.0, (0.0, 0.0, 1.0))
        h.pump(0.6)
        r.click([0, 3, 0.25])
        pos = h.scr(np.array([0, 0.5, 1.0]))
        pos = pos if isinstance(pos, QPoint) else pos.toPoint()
        h.w.review.cursor = lambda: h.v.mapToGlobal(pos)
        h.pump(2.6)  # the cursor rests on the base: no picture of its own
        _Ears.texts = [(0, 1, "Der Ausleger"), (1.6, 2.4, "und hier unten", [("hier", 2.0, 2.2)])]
        r.live.send()
        d = r.message("F001")
        assert [m["word"] for m in d.get("moments", ())] == ["hier"], d.get("moments")
        base = os.path.join(r.folder, "feedback", "F001")
        assert os.path.isfile(os.path.join(base, d["moments"][0]["image"])) and d["track"] == "track.json"
        assert d["marks"][0]["screen"] and "look F001" in open(os.path.join(base, "message.md"), encoding="utf-8").read()
        assert not any(n.startswith("moment_2") for n in os.listdir(base))
        script = os.path.join(r.folder, "mule_live.py")

        def call(*args):
            p = subprocess.Popen([sys.executable, script, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            r.until(lambda: p.poll() is not None, "script ended", 60)
            return p.returncode, p.stdout.read().decode("utf-8")
        src = os.path.join(r.base, "build.usda")
        _usd(src, B)
        code, out = call("publish", src, "--name", "crane", "--answers", "F001")
        assert code == 0 and "v2 is in Mule" in out, out
        code, out = call("look", "F001")
        assert code == 0 and "Mule shows v2" in out and "after_1.jpg" in out and "mark 1" in out, out
        assert "moment 1" in out, "the moment has the same view: one picture"
        assert not os.path.exists(os.path.join(base, "after_2.jpg"))
        code, out = call("look", "F001", "--at", "0.5", "2.1")
        assert code == 0 and "at 0.5 s" in out and "after_2.jpg" in out, out
        assert call("look", "F099")[0] != 0
        r.click([0, 3, 0.25])  # a message without a spoken "hier": no moments (it broke look on 05.12.)
        _Ears.texts = [(0, 1, "Noch dicker")]
        r.live.send()
        code, out = call("look", "F002")
        assert code == 0 and "after_1.jpg" in out and "mark 2" in out, out


def test_load_new_deliveries_without_a_live_review(h: H):
    """Load New Deliveries (Felix 05.12.): what the agents delivered while no Live Review ran comes in without starting
    one – no recording, nothing sent; it finds the folder by the scene's live parts and stops by itself."""
    with _Run(h) as r:
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "first version shown")
        r.live.end()
        r.drop("crane", B, note={"by": "builder", "answers": []})
        r.drop("shed", {"box": ((4, 0.5, 0), (1, 1, 1))})
        h.pump(0.3)
        assert not r.live.active and os.path.normcase(live.parts_folder(h.w)) == os.path.normcase(r.folder)
        assert h.w.load_new_action.isEnabled()
        h.w.load_new_action.trigger()
        assert r.live.active and r.live.catching and not r.live.recording and not h.w.review.active, "no review"
        assert h.w.review_item.isVisible() and "⟳" in h.w.review_button.text(), "the top bar says it loads"
        assert not h.w.load_new_action.isEnabled()
        r.until(lambda: not r.live.active, "stops by itself once everything new is in")
        p = r.part("crane")
        crane = h.sc.core.objects[p.object]
        assert p.version == 2 and abs(crane.geo.net.bbox[1][1] - 5.5) < 1e-5, "the new version is in"
        assert any(o.name == "shed" for o in h.sc.core.objects.values()), "a new part, too"
        assert "shed" in h.w._delivery_label.text() or "crane" in h.w._delivery_label.text(), "reported like a delivery"
        assert not h.w.review_item.isVisible() and not os.listdir(os.path.join(r.folder, "feedback")), "nothing sent"
        h.w.load_new_action.trigger()  # nothing new: looks, says so, ends
        r.until(lambda: not r.live.active, "nothing new: ends at once", seconds=10)
        # a brief elsewhere (05_built/…_brief, the scene in 04_mule): remembered at the export, found after a restart
        brief = os.path.join(r.base, "05_built", "hafen_brief")
        os.makedirs(brief)
        open(os.path.join(brief, "brief.md"), "w").close()
        scene_file = os.path.join(r.base, "04_mule", "hafen.mule")
        live.remember_brief(scene_file, brief)
        class _W:
            last_brief, location = None, scene_file
            def scene_folder(self): return os.path.dirname(scene_file)
            def scene_base(self): return "hafen"
        found = live.brief_folder(_W())
        assert os.path.normcase(found) == os.path.normcase(os.path.join(r.base, "05_built", "work_hafen", "live"))
        assert os.path.isfile(os.path.join(found, "README.md"))
        r.live.start(r.folder)  # (the _Run ends what it started)


def test_load_new_deliveries_in_a_fresh_scene(h: H):
    """A fresh scene without live parts and without a brief (Felix 05.12.): Load New Deliveries must not quietly take
    the folder last used – that belonged to another scene (the kitchen came into the harbour) – but ask; afterwards
    the scene remembers its folder, and the panel says where it looks."""
    from sketch_machine import live_panel, prefs
    with _Run(h) as r:
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "the other scene's folder works")
        r.live.end()
        h.new_scene()
        old_loc, old_last = h.w.viewport.scene.path, prefs.settings().value("live_folder")
        scene_file = os.path.join(r.base, "04_mule", "fresh.mule")
        asked = []
        old_dialog = live_panel.QFileDialog.getExistingDirectory
        live_panel.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: asked.append(a) or "")
        try:
            h.w.viewport.scene.path = scene_file
            prefs.settings().setValue("live_folder", r.folder)  # last used: the other scene's
            assert live.parts_folder(h.w) is None and live.remembered_live(h.w) is None
            h.w.live_panel.load_new()
            assert asked and not r.live.active, "asks instead of loading the other scene's folder"
            assert "no live folder yet" in h.w.live_panel._where() or "keinen Live-Ordner" in h.w.live_panel._where()
            # chosen once (here: the work folder above it – Mule takes its live/ inside)
            live_panel.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: r.base)
            h.w.live_panel.load_new(ask=True)
            assert r.live.active and r.live.catching, "loads from the chosen folder"
            r.until(lambda: not r.live.active, "stops by itself")
            assert any(o.name == "crane" for o in h.sc.core.objects.values()), "the delivery is in"
            h.new_scene()
            h.w.viewport.scene.path = scene_file
            assert os.path.normcase(live.remembered_live(h.w)) == os.path.normcase(r.folder), "remembered per scene"
            asked.clear()
            live_panel.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: asked.append(a) or "")
            h.w.live_panel.load_new()
            assert not asked and r.live.active, "next time without asking"
            r.until(lambda: not r.live.active, "stops by itself again")
        finally:
            live_panel.QFileDialog.getExistingDirectory = old_dialog
            h.w.viewport.scene.path = old_loc
            prefs.settings().setValue("live_folder", old_last or "")
        r.live.start(r.folder)  # (the _Run ends what it started)


def test_watch_live_folder(h: H):
    """Watch Live Folder (Felix 05.12.): with the scene open to look at and no review running, everything the agents
    deliver comes in by itself – it does not stop when nothing is new, nothing is recorded or sent – until switched
    off; the rail's eye and the menu show it."""
    from sketch_machine import prefs
    with _Run(h) as r:
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "first version shown")
        r.live.end()
        old = prefs.settings().value("live_folder")
        h.w.live_panel.set_watching(True)  # (the scene's live part says where)
        try:
            assert r.live.active and r.live.watching and not r.live.recording and not h.w.review.active
            h.pump(0.3)
            assert h.w.watch_button.isChecked() and h.w.watch_action.isChecked() and h.w.live_panel.watch.isChecked()
            assert "👁" in h.w.review_button.text() and h.w.review_item.isVisible()
            h.pump(1.5)
            assert r.live.active and r.live.watching, "nothing new: keeps watching"
            r.drop("crane", B)
            r.until(lambda: r.part("crane").version == 2, "a new version comes in by itself")
            r.drop("shed", {"box": ((4, 0.5, 0), (1, 1, 1))})
            r.until(lambda: any(o.name == "shed" for o in h.sc.core.objects.values()), "a new part, too")
            assert r.live.watching and not os.listdir(os.path.join(r.folder, "feedback")), "nothing sent"
            h.w.watch_button.click()  # the eye again: off
            h.pump(0.3)
            assert not r.live.active and not r.live.watching and not h.w.watch_action.isChecked()
            r.drop("crane", A)
            h.pump(1.0)
            assert r.part("crane").version == 2, "off: nothing comes in any more"
            h.w.watch_action.trigger()  # the menu switches it on, too
            assert r.live.watching
            r.until(lambda: r.part("crane").version == 3, "on again: what came meanwhile comes in")
            h.w.watch_action.trigger()
            assert not r.live.active
        finally:
            prefs.settings().setValue("live_folder", old or "")
        r.live.start(r.folder)  # (the _Run ends what it started)


def test_a_new_session_does_not_read_every_part_again(h: H):
    """Harbour 05.12.: every Live Review / Load New Deliveries read all 45 parts (1 GB) again and left the arrays of the
    old reading behind (24 GB in the temp folder). A part read in this Mule and still shown is taken as it is."""
    with _Run(h) as r:
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "first version shown")
        p = r.part("crane")
        net, info = p.net, dict(p.info)
        cache = r.live._cache
        before = sorted(os.listdir(cache))
        for _ in range(3):
            r.live.end()
            r.live.start(r.folder, record=False)
            h.pump(1.5)
        p = r.part("crane")
        assert p.net is net and p.info == info and p.rays is not None and p.version == 1, "taken as it is"
        assert sorted(os.listdir(cache)) == before, f"nothing read again: {before} -> {sorted(os.listdir(cache))}"
        assert h.sc.core.objects[p.object].geo.net is net
        r.drop("crane", B)  # a new version still comes in
        r.until(lambda: r.part("crane").version == 2, "second version shown")
        assert abs(h.sc.core.objects[r.part("crane").object].geo.net.bbox[1][1] - 5.5) < 1e-5


def test_watching_comes_back_after_a_live_review(h: H):
    """Felix 07.12.: a Live Review started while watching takes over; when it is over, watching is on again by itself.
    Switched off by hand or another scene opened: it stays off."""
    with _Run(h) as r:
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "first version shown")
        r.live.end()
        r.live.watch(r.folder)
        r.live.start(r.folder, record=False)  # (a load in between is no review: nothing to bring back)
        r.live.end()
        h.pump(0.3)
        assert not r.live.active
        r.live.watch(r.folder)
        r.live.start(r.folder)  # the Live Review takes over
        assert r.live.recording and not r.live.watching
        r.live.end()
        r.until(lambda: r.live.watching, "watching again after the review", seconds=5)
        assert not r.live.recording
        h.w.live_panel.set_watching(False)  # off by hand: stays off
        h.pump(0.3)
        assert not r.live.active
        r.live.start(r.folder)
        r.live.end()
        h.pump(0.3)
        assert not r.live.active, "a review that did not interrupt watching brings nothing back"
        r.live.start(r.folder)  # (the _Run ends what it started)


def test_align_scale_offered_at_the_first_delivery(h: H):
    """Felix 07.12.: when the first deliveries are in, Mule compares their size with the sketch and offers ONCE to scale
    the sketch to it – evenly, around the origin, one undo step; the delivered parts and a note on them stay."""
    from sketch_machine import align_scale, app
    from sketch_machine.core import notes as core_notes
    asked = []
    old_q = app.QMessageBox.question
    app.QMessageBox.question = staticmethod(lambda *a, **k: asked.append(a[2]) or app.QMessageBox.Yes)
    try:
        with _Run(h) as r:
            r.live.end()
            oid = ka.object(h)
            ka.line(h, oid, line([0.0, 0.0, 0.0], [0.2, 0.35, 0.0], 5))
            nid = core_notes.created(h.sc.core, "Boom", np.array([0.3, 0.4, 0.0]),
                                     anchors=[core_notes.anchor([0.1, 0.2, 0.0])])
            ka.done(h)
            before = h.v._extent(h.sc.core.objects[oid])
            r.live.start(r.folder, record=False)
            r.drop("crane", A)
            r.until(lambda: asked, "offered when the first delivery is in")
            assert "times as large" in asked[0] or "-mal so groß" in asked[0], asked
            h.pump(0.2)
            core = h.sc.core
            k = align_scale.factor(core, h.v._extent)
            assert align_scale.LOW <= k <= align_scale.HIGH, f"the sketch now has the delivery's size: {k}"
            after = h.v._extent(core.objects[oid])
            scale = (after[1] - after[0]) / (before[1] - before[0])
            assert abs(scale[0] - scale[1]) < 1e-6 and scale[0] > 5, f"evenly: {scale}"
            assert np.allclose(after[0], before[0] * scale[0]), "around the origin"
            crane = core.objects[r.part("crane").object]
            assert crane.transform is model.ONE or np.allclose(crane.transform.a, np.eye(3)), "the delivery stays"
            note = read.note(h.sc, nid)
            assert np.allclose(note.pos, np.array([0.3, 0.4, 0.0]) * scale[0]), "the note goes along"
            h.v.undo()
            h.pump(0.1)
            assert np.allclose(h.v._extent(h.sc.core.objects[oid])[1], before[1]), "one undo step"
            r.drop("crane", B)
            r.until(lambda: r.part("crane").version == 2, "next version")
            h.pump(0.5)
            assert len(asked) == 1, "offered once per scene"
            assert h.w.align_sketch() and len(asked) == 2, "by hand from the menu or the Live panel"
    finally:
        app.QMessageBox.question = old_q


def test_versions_are_tidied_but_what_can_be_gone_back_to_stays(h: H):
    """Felix 07.12.: versions/ grew with every delivery (3 GB in the harbour). At the end of a session it keeps the
    newest three of each part, what the scene shows, what a saved scene or a backup names and what an open message
    is about – the rest goes. A scene file that cannot be read: nothing goes."""
    tall = lambda y: {"base": ((0, 0.5, 0), (2, 1, 2)), "boom": ((0, y, 0), (0.5, 1, 0.5))}
    with _Run(h) as r:
        for v in range(1, 7):
            r.drop("crane", tall(3 + v))
            r.until(lambda v=v: r.part("crane").version == v, f"version {v}")
        vdir = os.path.join(r.folder, "versions", "crane")
        # a saved scene that still shows version 1 (an older review scene)
        scene_dir = os.path.join(r.base, "04_mule")
        os.makedirs(os.path.join(scene_dir, "backups"))
        from sketch_machine import scenefile
        old_scene = os.path.join(scene_dir, "backups", "old_2026.mule")
        scenefile.write(old_scene, {"format": "mule-core", "version": 4, "objects": [
            {"id": 9, "kind": "mesh", "settings": {"path": os.path.relpath(os.path.join(vdir, "v001.usda"),
                                                                         os.path.dirname(old_scene))}}]})
        h.w.viewport.scene.path = os.path.join(scene_dir, "hafen.mule")
        for v in (2, 4):  # (the agent's words that came with a version: they go with it)
            with open(os.path.join(vdir, f"v00{v}.json"), "w", encoding="utf-8") as f:
                f.write("{}")
        try:
            r.live.end()
            r.live.tidier.join(10)
            left = sorted(n for n in os.listdir(vdir) if n.endswith(".usda"))
            assert left == ["v001.usda", "v004.usda", "v005.usda", "v006.usda"], left
            assert not os.path.isfile(os.path.join(vdir, "v002.json")) and os.path.isfile(os.path.join(vdir, "v004.json"))
            assert len(r.live.tidied) == 2
            # unreadable scene file: nothing is deleted
            with open(os.path.join(scene_dir, "broken.mule"), "wb") as f:
                f.write(b"not a scene")
            for v in range(7, 9):
                r.live.start(r.folder, record=False)
                r.drop("crane", tall(3 + v))
                r.until(lambda v=v: r.part("crane").version == v, f"version {v}")
            r.live.end()
            r.live.tidier.join(10)
            assert r.live.tidied == [] and os.path.isfile(os.path.join(vdir, "v004.usda")), "nothing goes"
        finally:
            h.w.viewport.scene.path = None
        r.live.start(r.folder)  # (the _Run ends what it started)


def test_approve_takes_the_part_into_the_scene(h: H):
    """Approve copies the shown version out of the live folder and makes the part an ordinary mesh outside "Live" – one
    undo step (undo: live again, redo: fixed again); a new delivery is archived, not shown; a copy of it is no fixed part;
    the saved scene opens from the copy; Make Live Again shows the newest version under "Live" (Felix 10.12.)."""
    from sketch_machine import project
    from sketch_machine.core import clipboard
    with _Run(h) as r:
        core = h.sc.core
        r.drop("crane", A)
        r.drop("quay", {"slab": ((0, -0.5, 0), (20, 1, 20))})
        r.until(lambda: r.part("crane").version == 1 and r.part("quay").version == 1, "parts shown")
        p, oid = r.part("crane"), r.part("crane").object
        root = core.objects[oid].parent
        steps = len(core._undo)
        assert r.live.approve(["crane"]) == ["crane"]
        o = core.objects[oid]
        copy = os.path.join(r.base, "approved_parts", "crane", "crane_v001.usda")
        assert os.path.isfile(copy) and os.path.normpath(o.settings["path"]) == os.path.normpath(copy), o.settings
        assert o.settings["live_fixed"] == "crane" and o.settings["live_version"] == 1 and "live" not in o.settings
        assert o.parent != root and r.live.state(p) == live.FIXED and p.object is None
        assert root in core.objects, "Live stays while quay is in it"
        assert len(core._undo) == steps + 1, "one undo step"
        from sketch_machine import refresh
        assert getattr(o.geo.net, "stamp", None) and refresh.changed(core, "") == [], \
            ("the copy is what is shown: Load Latest leaves it", getattr(o.geo.net, "stamp", None))
        core.undo()
        h.v._changed()
        r.until(lambda: p.object == oid, "undo: live again")
        assert core.objects[oid].settings.get("live") == "crane" and core.objects[oid].parent == root
        assert r.live.state(p) != live.FIXED and oid in core.objects
        core.redo()
        h.v._changed()
        r.until(lambda: p.object is None and r.live.state(p) == live.FIXED, "redo: fixed again")
        assert oid in core.objects
        # a new delivery is archived, not shown; the status tells the agent it is held
        r.drop("crane", B)
        r.until(lambda: p.latest == 2, "v2 archived")
        h.pump(1.0)
        assert sum(x.kind == "mesh" for x in core.objects.values()) == 2, "no live object next to the fixed one"
        assert abs(core.objects[oid].geo.net.bbox[1][1] - 3.5) < 1e-5 and "crane" not in r.live.ready
        r.live._save()
        s = json.load(open(os.path.join(r.folder, "status.json"), encoding="utf-8"))["parts"]["crane"]
        assert s["fixed_version"] == 1 and s["held"] and s["state"] == "fixed", s
        assert not r.live.show_version("crane", 2), "no versions of a fixed part"
        # a copy of a fixed part is an ordinary mesh
        assert not {"live_fixed", "live_version", "live_folder", "live"} & set(clipboard._own(o.settings))
        # saved and opened again: from the copy, still fixed
        path = os.path.join(r.base, "szene.mule")
        file.save(h.sc, path)
        r.live.stop()
        scene, _ = file.open_scene(path)
        assert not scene.warnings, scene.warnings
        f = next(x for x in scene.core.objects.values() if x.settings.get("live_fixed") == "crane")
        assert abs(read.mesh_net(f).bbox[1][1] - 3.5) < 1e-5
        h.v.set_scene(scene)
        r.live.start(r.folder)
        r.until(lambda: r.part("quay").net is not None, "session again")
        p = r.part("crane")
        assert r.live.state(p) == live.FIXED and p.object is None and r.live.fixed_object("crane") == f.id
        h.pump(1.0)
        assert sum(x.kind == "mesh" for x in scene.core.objects.values()) == 2
        # Make Live Again: under Live, newest version
        assert r.live.unfix("crane")
        r.until(lambda: p.version == 2, "newest version shown")
        g = scene.core.objects[f.id]
        assert g.settings.get("live") == "crane" and "live_fixed" not in g.settings
        assert scene.core.objects[g.parent].settings.get("live_root") and r.live.state(p) != live.FIXED
        assert abs(g.geo.net.bbox[1][1] - 5.5) < 1e-5
        # in a Mule project the copy goes to 03_assets
        open(os.path.join(r.base, project.MARKER), "w").close()
        assert os.path.normpath(r.live.fixed_home()) == os.path.normpath(
            os.path.join(r.base, "03_assets", "live_approved", os.path.basename(r.base)))


def test_opened_part_keeps_its_instances(h: H):
    """An approved (or live) part with a heavy point instancer opened from the saved scene: its copies come back as
    scatter, as in the live review (farm 11.12.: the vegetation was gone without a warning)."""
    from pxr import Usd, UsdGeom
    from sketch_machine import geometry
    from sketch_machine.core import session
    base = tempfile.mkdtemp()
    old, geometry.SCATTER_FROM = geometry.SCATTER_FROM, 2
    try:
        path = os.path.join(base, "grass.usda")
        stage = Usd.Stage.CreateNew(path)
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
        UsdGeom.SetStageMetersPerUnit(stage, 1.0)
        ground = UsdGeom.Mesh.Define(stage, "/grass/ground")
        ground.CreatePointsAttr([(0, 0, 0), (9, 0, 0), (0, 0, 9)])
        ground.CreateFaceVertexCountsAttr([3])
        ground.CreateFaceVertexIndicesAttr([0, 1, 2])
        inst = UsdGeom.PointInstancer.Define(stage, "/grass/blades")
        m = UsdGeom.Mesh.Define(stage, "/grass/blades/protos/blade")
        m.CreatePointsAttr([(0, 0, 0), (0.1, 0, 0), (0, 1, 0)])
        m.CreateFaceVertexCountsAttr([3])
        m.CreateFaceVertexIndicesAttr([0, 1, 2])
        inst.CreatePrototypesRel().AddTarget("/grass/blades/protos/blade")
        inst.CreatePositionsAttr([(x, 0, 1) for x in range(5)])
        inst.CreateProtoIndicesAttr([0] * 5)
        stage.Save()
        del stage
        net = live_loader.load(path)
        assert net.scatter is not None and net.scatter.instance_count == 5 and net.triangle_count == 1, \
            (net.scatter, net.triangle_count)
        assert net.live_parts[0] == ["/grass/ground"], net.live_parts
        core = model.Scene.from_objects([model.Object(0, kind="scene")], 1)
        oid = core.new_id()
        core.write(oid, kind="mesh", name="grass", geo=model.Geo(net=net),
                   settings={"path": path.replace("\\", "/"), "live_copy": "grass", "live_fixed": "grass"})
        core.step()
        scene_path = os.path.join(base, "s.mule")
        file.save(session.Session(core, base), scene_path)
        s, _data = file.open_scene(scene_path)
        got = s.core.objects[oid].geo.net
        assert not s.warnings and got.scatter is not None and got.scatter.instance_count == 5, \
            (s.warnings, got.scatter, got.triangle_count)
    finally:
        geometry.SCATTER_FROM = old
        geometry._STAGES.clear()
        shutil.rmtree(base, ignore_errors=True)


def test_split_and_merge_components(h: H):
    """Split: the boom becomes a part of its own (new part, the old one without it, both answer the message). Merge: the
    old part with the boom again, then `retire` - the boom leaves the live view in Mule (no undo step), its archive and
    the messages about it stay, it is gone from status.json and stays gone in the next session."""
    with _Run(h) as r:
        core = h.sc.core
        src = os.path.join(r.base, "build.usda")
        script = os.path.join(r.folder, "mule_live.py")

        def call(*args):
            p = subprocess.Popen([sys.executable, script, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            r.until(lambda: p.poll() is not None, "script ended", 60)
            return p.returncode, p.stdout.read().decode("utf-8")
        _usd(src, A)
        assert call("publish", src, "--name", "crane")[0] == 0
        r.until(lambda: r.part("crane").object is not None, "crane shown")
        h.camera([0, 1.5, 0], 12.0, (0.0, 0.0, 1.0))
        r.click([0, 3, 0.25])
        _Ears.texts = [(0, 1, "Make the boom its own component.")]
        r.live.send()
        # split
        _usd(src, {"boom": A["boom"]})
        assert call("publish", src, "--name", "crane_boom", "--answers", "F001")[0] == 0
        _usd(src, {"base": A["base"]})
        assert call("publish", src, "--name", "crane", "--answers", "F001")[0] == 0
        r.until(lambda: r.part("crane").version == 2 and r.part("crane_boom").object is not None, "split shown")
        boom = r.part("crane_boom").object
        assert sum(o.kind == "mesh" for o in core.objects.values()) == 2
        before = os.path.join(r.base, "before_merge.mule")
        file.save(h.sc, before)
        # merge
        r.click([0, 0.5, 1.0])
        _Ears.texts = [(0, 1, "Put them together again.")]
        r.live.send()
        _usd(src, A)
        assert call("publish", src, "--name", "crane", "--answers", "F002")[0] == 0
        steps = len(core._undo)
        assert call("retire", "nothing")[0] != 0, "no such part"
        assert call("retire", "crane_boom", "--answers", "F099")[0] != 0, "no such message"
        code, out = call("retire", "crane_boom", "--answers", "F002")
        assert code == 0 and "crane_boom" in out and "left" in out, out
        r.until(lambda: boom not in core.objects, "retired part leaves the scene")
        assert len(core._undo) == steps, "no undo step"
        assert [o.name for o in core.objects.values() if o.kind == "mesh"] == ["crane"]
        assert r.live.versions("crane_boom"), "the archive stays"
        assert os.path.isfile(os.path.join(r.folder, "feedback", "F001", "feedback.json"))
        r.live._save()
        s = json.load(open(os.path.join(r.folder, "status.json"), encoding="utf-8"))
        assert "crane_boom" not in s["parts"] and "crane" in s["parts"], s["parts"]
        assert "crane_boom" not in call("status")[1] and "0 open message(s)" in call("status")[1]
        # the next session (the scene saved before the merge still holds the boom): it does not come back
        r.live.stop()
        scene, _ = file.open_scene(before)
        assert any(o.settings.get("live") == "crane_boom" for o in scene.core.objects.values())
        h.v.set_scene(scene)
        r.live.start(r.folder)
        r.until(lambda: r.part("crane").net is not None, "session again")
        h.pump(1.0)
        core = scene.core
        assert "crane_boom" not in r.live.folder.parts, sorted(r.live.folder.parts)
        assert not any(o.settings.get("live") == "crane_boom" for o in core.objects.values()), "retired: not adopted"
        # delivered again later: a part again
        _usd(src, {"boom": A["boom"]})
        assert call("publish", src, "--name", "crane_boom")[0] == 0
        r.until(lambda: r.part("crane_boom").object is not None, "back as a part")


def _script(r):
    script = os.path.join(r.folder, "mule_live.py")

    def call(*args):
        p = subprocess.Popen([sys.executable, script, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        r.until(lambda: p.poll() is not None, "script ended", 60)
        return p.returncode, p.stdout.read().decode("utf-8")
    return call


def test_retire_while_mule_is_closed_and_of_an_approved_part(h: H):
    """retire while Mule does not look: the record waits and works at the first look. retire of an approved (fixed) part:
    the artist's mesh stays in the scene; Make Live Again makes it a live part again (not retired any more)."""
    with _Run(h) as r:
        core = h.sc.core
        call = _script(r)
        r.drop("crane", A)
        r.drop("quay", {"slab": ((0, -0.5, 0), (20, 1, 20))})
        r.until(lambda: r.part("crane").version == 1 and r.part("quay").version == 1, "parts shown")
        quay = r.part("quay").object
        r.live.stop()
        code, out = call("retire", "quay")
        assert code == 0 and "not looking" in out, out
        r.live.start(r.folder)
        r.until(lambda: quay not in core.objects, "retired at the first look")
        assert "quay" not in r.live.folder.parts and "quay" in r.live.folder.retired
        # an approved part
        assert r.live.approve(["crane"]) == ["crane"]
        r.until(lambda: r.live.fixed_object("crane") is not None, "fixed")
        oid = r.live.fixed_object("crane")
        code, out = call("retire", "crane")
        assert code == 0, out
        r.until(lambda: "crane" in r.live.folder.retired, "retired")
        assert oid in core.objects and core.objects[oid].settings.get("live_fixed") == "crane", "the artist's mesh stays"
        assert r.live.unfix("crane")
        r.until(lambda: r.part("crane").object == oid and core.objects[oid].settings.get("live") == "crane", "live again")
        h.pump(1.0)
        assert "crane" not in r.live.folder.retired and oid in core.objects, r.live.folder.retired


def test_retire_waits_for_a_file_that_cannot_be_deleted(h: H):
    """A retire record written by hand while the part's file is held open (Windows): the record stays until the file is
    gone - the part does not come back as a new delivery."""
    with _Run(h) as r:
        core = h.sc.core
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "part shown")
        oid = r.part("crane").object
        path = os.path.join(r.folder, "parts", "crane.usda")
        held = open(path, "rb")  # (no sharing for deletion: os.remove fails while it is open)
        try:
            os.makedirs(os.path.join(r.folder, "retire"), exist_ok=True)
            with open(os.path.join(r.folder, "retire", "crane.json"), "w", encoding="utf-8") as f:
                json.dump({"answers": [], "by": "hand"}, f)
            h.pump(1.5)
            assert os.path.isfile(os.path.join(r.folder, "retire", "crane.json")), "the record waits for the file"
        finally:
            held.close()
        r.until(lambda: oid not in core.objects and not os.path.exists(path), "retired once the file could go")
        h.pump(6.0)  # (longer than GONE_S and two looks: nothing comes back)
        assert "crane" not in r.live.folder.parts and not any(
            o.settings.get("live") == "crane" for o in core.objects.values()), sorted(r.live.folder.parts)
