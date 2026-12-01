"""Sketch Brief: hero cameras (own or three standard angles) as pictures without captions and USD cameras,
overviews additionally without captions in views/clean/."""
import json
import os
import tempfile

import numpy as np

from tests import core_build as ka
from tests.harness import H, expected_failure
from tests.test_brief_content import _scene
from sketch_machine import brief
from sketch_machine.core import read, notes


def _export(sc, h):
    folder = tempfile.mkdtemp()
    files = brief.export(sc, h.v, folder, "k")
    md = open(os.path.join(folder, "brief.md"), encoding="utf-8").read()
    data = json.load(open(os.path.join(folder, "brief.json"), encoding="utf-8"))
    return folder, files, md, data


def test_standard_angles_and_clean_views(h: H):
    sc = _scene(h)
    folder, files, md, data = _export(sc, h)
    heroes = [c["image"] for c in data["cameras"]]
    assert heroes == [f"views/{n}.png" for n, _ in brief.DEFAULT_HEROES] and all(c["default"] for c in data["cameras"])
    for f in heroes + [f"views/clean/{n}.png" for n, _, _ in brief.VIEWS]:
        assert f in files and os.path.isfile(os.path.join(folder, f)), f
    assert "views/back.png" in files, "view from behind"
    from PySide6.QtGui import QImage
    front, persp = (QImage(os.path.join(folder, "views", f"{n}.png")) for n in ("front", "persp"))
    assert front.width() / front.height() > persp.width() / persp.height() + 0.3, "flat scene: front cropped"
    assert front.width() / front.height() <= brief.CROP_MAX_ASPECT + 0.05
    assert "## Hero cameras" in md and "Standard angles – the artist set none" in md
    assert "`views/clean/*.png`" in md and "- `views/clean/" not in md, "clean views summarized"
    project = open(os.path.join(folder, "project.md"), encoding="utf-8").read()  # Mule Default (light brief)
    assert "the artist set none; the brief has standard angles" in project and "Propose hero cameras in your first message" in project
    ka.task(sc, {"recipe": "default"})  # Mule Legacy keeps its own wording
    project = open(os.path.join(_export(sc, h)[0], "project.md"), encoding="utf-8").read()
    assert "the artist set none – the brief has standard angles" in project and "Propose hero cameras in the first round" in project


def _hero_shot(h, sc, name, ortho=False):
    """Screenshot on the board of the first note, marked as hero camera (wide picture 2:1)."""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage
    from sketch_machine.note_board import camera_view
    h.v.cam.set_state(np.array([10.0, 1.0, 1.0]), 30.0, h.v.cam.rot.copy())
    h.v.cam.ortho = ortho
    view = camera_view(h.v)
    h.v.cam.ortho = False
    img, buf = QImage(800, 400, QImage.Format_RGB32), QBuffer()
    img.fill(0x808080)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "JPG")
    core = sc.core
    notes.asset_stored(core, "shot.jpg", bytes(buf.data()))
    notes.set_values(core, read.notes(sc)[0].id, board={"items": [
        {"kind": "image", "x": 0, "y": 0, "scale": 1.0, "file": "shot.jpg", "view": view, "hero": True, "hero_name": name},
        {"kind": "image", "x": 0, "y": 500, "scale": 1.0, "file": "shot.jpg", "view": view}]})
    core.step()
    h.v._changed()
    return view


def test_screenshot_as_hero_camera_and_usd_camera(h: H):
    from pxr import Usd, UsdGeom
    from PySide6.QtGui import QImage
    sc = _scene(h)
    view = _hero_shot(h, sc, "Wing from the front")
    assert brief.board_heroes(ka.reopened(sc))[0]["name"] == "Wing from the front", "tick and name saved"
    folder, files, md, data = _export(sc, h)
    cam = data["cameras"][0]
    assert len(data["cameras"]) == 1, "only the marked screenshot – no standard angles"
    assert cam["image"] == "views/hero_wing_from_the_front.png" and not cam["default"] and cam["from"] == "Wing"
    assert abs(cam["aspect"] - 2.0) < 0.01, "aspect ratio of the screenshot"
    pic = QImage(os.path.join(folder, cam["image"]))
    assert abs(pic.width() / pic.height() - 2.0) < 0.02, (pic.width(), pic.height())
    assert "screenshots marked as hero camera" in md and "**Wing from the front** (from the board of „Wing“)" in md
    stage = Usd.Stage.Open(os.path.join(folder, "scene.usd"))
    prim = stage.GetPrimAtPath("/sketch/cameras/hero_wing_from_the_front")
    assert prim.IsValid() and prim.IsA(UsdGeom.Camera)
    gf = UsdGeom.Camera(prim).GetCamera()
    target, dist, rot = np.array(view["target"]), view["dist"], np.array(view["rot"])
    assert np.allclose(np.array(gf.frustum.GetPosition()), target + dist * rot[:, 2], atol=1e-3)
    assert np.allclose(np.array(gf.frustum.ComputeViewDirection()), -rot[:, 2], atol=1e-3)
    assert abs(gf.GetFieldOfView(gf.FOVVertical) - cam["fov_vertical_deg"]) < 0.05
    assert abs(gf.aspectRatio - 2.0) < 0.01


@expected_failure("buttons on the picture on the board wider than a quarter – red since at least v0.99.130, cause unknown (12.11.)")
def test_hero_tick_on_the_board(h: H):
    """Tick at the top right of the screenshot: on = hero camera (name can be typed right away), saved in the note."""
    from PySide6.QtCore import QRectF
    from tests.test_notes import _close, _open_board
    from sketch_machine.note_board import ImageItem
    note, board = _open_board(h)
    try:
        board.add_snapshot()
        h.pump(0.05)
        shot = next(i for i in board.gscene.items() if isinstance(i, ImageItem))
        view = board.view
        assert view._hero_at(view._hero_rects(shot)[0].center()) is None or not shot.hero
        core = h.sc.core
        other = next((n.id for n in read.notes(h.sc) if n.id != note.id), None)
        if other is None:
            other = notes.created(core, "Other", np.zeros(3))
        notes.set_values(core, other, board={"items": [{"kind": "image", "file": "x.jpg", "view": {}, "hero": True,
                                                      "hero_name": "Hero 1"}]})
        core.step()
        view.toggle_hero(shot)
        assert shot.hero and view._hero_edit is not None, "on: name field open"
        assert shot.hero_name == "Hero 2", "default does not repeat a name from another note"
        view._hero_edit[1].setText("Hero 1")  # typed by hand, it already exists in the other note
        view._end_hero_edit()
        assert shot.hero_name == "Hero 1_1", "duplicate name gets a number"
        view.edit_hero_name(shot)
        view._hero_edit[1].setText("Cockpit slanted")
        view._end_hero_edit()
        item = next(i for i in read.note(h.sc, note.id).board["items"] if i.get("kind") == "image")
        assert item["hero"] and item["hero_name"] == "Cockpit slanted"
        shot.setSelected(False)
        view._hover_shot = None
        assert view._hero_at(view._hero_rects(shot)[0].center()) is None, "tick only with mouse or selection"
        shot.setSelected(True)
        assert view._hero_at(view._hero_rects(shot)[1].center()) == ("name", shot)
        view.scale(0.2, 0.2)  # zoomed out: the tick shrinks with the picture
        shown = view.mapFromScene(shot.sceneBoundingRect()).boundingRect().width()
        box = view._hero_rects(shot)[0]
        c, r = view._redo_center(shot)
        assert c.x() + r - box.left() <= 0.25 * shown + 1, "↻ and tick together at most a quarter of the picture width"
        rect = QRectF(view.mapFromScene(shot.sceneBoundingRect()).boundingRect())
        assert rect.contains(box) and rect.contains(c), "pinned to the picture"
        view.edit_hero_name(shot)
        h.pump(0.05)
        assert view._hero_edit[1].width() <= 0.3 * shown + 2, "name field at the same scale"
        view._end_hero_edit()
        view.scale(5, 5)
        view.toggle_hero(shot)
        view._end_hero_edit()
        assert "hero" not in next(i for i in read.note(h.sc, note.id).board["items"] if i.get("kind") == "image")
    finally:
        _close(h, board)


def test_hero_cameras_in_the_brief(h: H):
    """Hero cameras: listed once with their picture, camera data only in scene.usd and brief.json. Until 2026-11-30
    this test covered the look pre-stage of the brief dialog; look pictures first are now the recipe Mule Image, and an
    older scene that still stores the pre-stage exports without it."""
    sc = _scene(h)
    ka.task(sc, {"parts": ["geometry", "look"]})  # as stored before 2026-11-30
    folder, files, md, data = _export(sc, h)
    project = open(os.path.join(folder, "project.md"), encoding="utf-8").read()  # Mule Default (light brief)
    assert "Look pictures first" not in project and "## Look images" not in md
    contract = open(os.path.join(folder, "CONTRACT.md"), encoding="utf-8").read()
    assert "Never take position, size or outline from a picture" in contract
    heroes = md[md.index("## Hero cameras"):]
    heroes = heroes[:heroes.find("\n## ", 1)]
    for name, _ in brief.DEFAULT_HEROES:
        assert heroes.count(f"`views/{name}.png`") == 1, "cameras listed once"
    assert "eye [" not in heroes and "looking at" not in heroes, "camera data in scene.usd and brief.json"
    assert all("eye" in c and "fov_vertical_deg" in c for c in data["cameras"])


def test_duplicate_hero_names_on_loading(h: H):
    """Older scenes (file version 6) with duplicate hero names: numbered on opening (the brief and set_hero_prompt
    need unique names)."""
    from sketch_machine import scenefile
    from sketch_machine.core import file
    from tests.harness import SCENES
    data = scenefile.read(os.path.join(SCENES, "topology.mule"))
    assert data.get("format") == file.OLD_FORMAT and len(data["notes"]) >= 2, "a scene of file version 6 with notes"
    for nd in data["notes"][-2:]:
        nd["board"] = {"items": [{"kind": "image", "file": "x.jpg", "view": {}, "hero": True, "hero_name": "cockpit main"}]}
    path = os.path.join(tempfile.mkdtemp(), "old.mule")
    scenefile.write(path, data)
    again = file.open_scene(path)[0]
    names = [i["hero_name"] for n in read.notes(again) for i in n.board.get("items", []) if i.get("hero")]
    assert names == ["cockpit main", "cockpit main_1"], names


def test_export_cleans_up_the_old_export(h: H):
    """Renewed export into the same folder: old pictures (views/, notes/) gone, gen/ stays; a folder without a brief is
    not touched."""
    sc = _scene(h)
    folder = tempfile.mkdtemp()
    stray = os.path.join(folder, "views", "foreign.png")
    os.makedirs(os.path.dirname(stray))
    open(stray, "wb").write(b"x")
    brief.export(sc, h.v, folder, "k")
    assert os.path.isfile(stray), "without a previous brief nothing is deleted"
    old = os.path.join(folder, "views", "hero_old.png")
    open(old, "wb").write(b"x")
    os.makedirs(os.path.join(folder, "gen"))
    keep = os.path.join(folder, "gen", "hero_1_high_a.png")
    open(keep, "wb").write(b"x")
    brief.export(sc, h.v, folder, "k")
    assert not os.path.exists(old) and not os.path.exists(stray), "outdated files from the old export are gone"
    assert os.path.isfile(keep) and os.path.isfile(os.path.join(folder, "views", "front.png"))


def test_color_id_per_hero_camera(h: H):
    """Color ID: one picture per hero camera, every mesh flat in its own colour (the same in all cameras), copies of the
    symmetry in the colour of the original, legend colour -> part -> notes in brief.json."""
    from PySide6.QtGui import QImage
    from tests.test_brief_content import _box, _obj_file
    from sketch_machine.core import hierarchy
    sc = _scene(h)
    core = sc.core
    h.v.import_mesh(_obj_file(_box([-1, 0, -6], [1, 0.5, -4]), "Fuselage"))
    sym = ka.CoreNull(h, ka.null(h, "Symmetry", kind="symmetry"))
    hierarchy.reparented(core, [next(o.id for o in core.objects.values() if o.kind == "null" and o.name == "Wing")], sym.id)
    ka.done(h)
    h.v.selection = []
    h.v._changed()

    def pixels(folder, data):
        out = {}
        for c in data["cameras"]:
            hero, ids = QImage(os.path.join(folder, c["image"])), QImage(os.path.join(folder, c["id_image"]))
            assert (ids.width(), ids.height()) == (hero.width(), hero.height()), "same size as the hero picture"
            ids = ids.convertToFormat(QImage.Format_RGB888)
            arr = np.frombuffer(ids.constBits(), np.uint8).reshape(ids.height(), ids.bytesPerLine())[:, :ids.width() * 3]
            cols, n = np.unique(arr.reshape(-1, 3), axis=0, return_counts=True)
            out[c["id"]] = {"#%02x%02x%02x" % tuple(k): int(m) for k, m in zip(cols, n)}
        return out

    folder, files, md, data = _export(sc, h)
    legend = {e["part"]: e for e in data["id_colors"]}
    assert set(legend) == {"M1", "M2"} and legend["M1"]["color"] != legend["M2"]["color"]
    assert legend["M1"].get("notes") == ["N1"] and "notes" not in legend["M2"], "note points at the wing"
    assert all(f"views/{c['id']}_ids.png" in files and c["id_parts"] == ["M1", "M2"] for c in data["cameras"])
    seen = pixels(folder, data)
    for counts in seen.values():
        assert set(counts) <= {"#000000", legend["M1"]["color"], legend["M2"]["color"]}, "only legend colours, no AA"
    assert "**Color-ID**" in md and "· Color-ID `views/" in md
    sym.params["on"] = False  # without the copy: clearly less wing in the picture
    h.v._changed()
    folder2, _, _, data2 = _export(sc, h)
    alone = pixels(folder2, data2)
    wing, body = legend["M1"]["color"], legend["M2"]["color"]
    # (the frame includes the copies of generators – lesen.mit_kopien – so the picture zooms out with the copy: the
    # wing is compared against the fuselage, which no generator copies)
    share = lambda px, k: px[k].get(wing, 0) / max(px[k].get(body, 0), 1)
    assert any(share(seen, k) > 1.3 * share(alone, k) for k in seen), "mirrored copy in the colour of the original"


def test_mcp_config_in_the_brief_folder(h: H):
    """The brief folder gets the MCP entries of the repo (.mcp.json, .codex/config.toml) – Sketch Machine always;
    what is already there stays, only these servers are set."""
    import tomllib
    src, folder = tempfile.mkdtemp(), tempfile.mkdtemp()
    with open(os.path.join(src, ".mcp.json"), "w", encoding="utf-8") as fh:
        json.dump({"mcpServers": {"houdini_code": {"type": "http", "url": "http://127.0.0.1:8771/mcp"}}}, fh)
    os.makedirs(os.path.join(src, ".codex"))
    with open(os.path.join(src, ".codex", "config.toml"), "w", encoding="utf-8") as fh:
        fh.write('[mcp_servers.houdini_code]\nurl = "http://127.0.0.1:8771/mcp"\n')
    with open(os.path.join(folder, ".mcp.json"), "w", encoding="utf-8") as fh:  # already there: own entry
        json.dump({"mcpServers": {"own": {"command": "x.exe", "args": ["-v"]},
                                  "sketch_machine": {"type": "http", "url": "http://alt"}}}, fh)
    os.makedirs(os.path.join(folder, ".codex"))
    with open(os.path.join(folder, ".codex", "config.toml"), "w", encoding="utf-8") as fh:
        fh.write('model = "o"\n[mcp_servers.own]\ncommand = "x.exe"\nenv = { A = "1" }\n')
    assert brief.write_tool_config(folder, src) == [".mcp.json", ".codex/config.toml"]
    servers = json.load(open(os.path.join(folder, ".mcp.json"), encoding="utf-8"))["mcpServers"]
    assert set(servers) == {"own", "houdini_code", "sketch_machine"}
    assert servers["sketch_machine"]["url"] == brief.SKETCH_MCP_URL and servers["own"]["args"] == ["-v"]
    toml = tomllib.load(open(os.path.join(folder, ".codex", "config.toml"), "rb"))
    assert toml["model"] == "o" and toml["mcp_servers"]["own"]["env"] == {"A": "1"}
    assert toml["mcp_servers"]["houdini_code"]["url"].endswith(":8771/mcp")
    assert toml["mcp_servers"]["sketch_machine"]["url"] == brief.SKETCH_MCP_URL
    from sketch_machine import mcp_server
    assert brief.SKETCH_MCP_URL == f"http://127.0.0.1:{mcp_server.PORT}/mcp"
    _, files, _, _ = _export(_scene(h), h)
    assert ".mcp.json" in files and ".codex/config.toml" in files, "every export writes them"
