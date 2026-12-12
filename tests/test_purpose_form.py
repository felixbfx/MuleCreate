"""Render or proxy form per import (USD purpose): the choice belongs to the null above the twins - a right click on a
mesh writes it there, a key stored on a mesh counts for nothing - so the render and the proxy twin are never both shown
and never both gone. Switching the form always closes its undo step (otherwise writers waiting for a free core - Load
Latest, the MCP - would wait forever). Proxy meshes are no parts of the brief or the MCP part list."""
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMenu

from tests.harness import H
from tests.test_proxy import _farm, _parts, _shown
from sketch_machine.core import hierarchy, read


def _twins_ok(h):
    """Per twin pair (render/proxy side by side under one null): exactly one shown -> list of offending pairs."""
    core = h.sc.core
    shown = {o.id for o in h.v._visible_meshes()}
    pairs = {}
    for o in core.objects.values():
        p = o.settings.get("purpose") if o.kind == "mesh" else None
        if p in ("render", "proxy"):
            pairs.setdefault(o.parent, []).append(o)  # (twins sit side by side under the same null)
    bad = []
    for key, ms in pairs.items():
        n = sum(m.id in shown for m in ms)
        if len(ms) > 1 and n != 1:
            bad.append((sorted(m.name for m in ms), n))
    return bad


def test_key_stored_on_a_mesh_is_ignored(h: H):
    """An older scene may hold the choice on a mesh (right click on a mesh before the fix): it must not hide one twin
    while the other follows the scene - both would be gone."""
    folder = tempfile.mkdtemp()
    h.new_scene()
    top = h.v.import_mesh(_farm(folder))
    parts = _parts(h, top)
    core = h.sc.core
    hierarchy.settings_set(core, parts["render"].id, **{read.PURPOSE_KEY: "proxy"})
    core.step()
    h.v._changed()
    assert _shown(h) == ["ground", "render", "trees"], _shown(h)
    assert read.purpose_view(core, core.objects[parts["render"].id]) == "render"
    hierarchy.settings_set(core, parts["proxy"].id, **{read.PURPOSE_KEY: "proxy"})
    core.step()
    assert _shown(h) == ["ground", "render", "trees"], _shown(h)


def _menu_pick(h, item, path):
    """Right click on an outliner row, then trigger the menu entry path (submenu texts, last: the action)."""
    tree = h.w.outliner
    seen = []

    def look():
        menu = next((w for w in QApplication.topLevelWidgets() if isinstance(w, QMenu) and w.isVisible()), None)
        if menu is None:
            return QTimer.singleShot(20, look)
        m, act = menu, None
        for text in path:
            act = next((a for a in m.actions() if a.text().split("\t")[0] == text), None)
            if act is None:
                seen.append(("missing", text, [a.text() for a in m.actions()]))
                return menu.close()
            m = act.menu() or m
        seen.append(("ok", text))
        menu.close()
        act.trigger()
    QTimer.singleShot(20, look)
    tree._context_menu(tree.visualItemRect(item).center())
    h.pump(0.05)
    return seen


def test_right_click_on_a_mesh_sets_the_form_of_its_null(h: H):
    from sketch_machine.i18n import tr
    folder = tempfile.mkdtemp()
    h.new_scene()
    top = h.v.import_mesh(_farm(folder))
    h.pump(0.05)
    core = h.sc.core
    parts = _parts(h, top)
    proxy = parts["proxy"]
    tree = h.w.outliner
    tree.rebuild()
    item = tree._rows[proxy.id]
    seen = _menu_pick(h, item, [tr("Show form"), tr("Proxy form")])
    assert seen and seen[-1][0] == "ok", seen
    assert read.PURPOSE_KEY not in core.objects[proxy.id].settings, "not on the mesh"
    house = core.objects[proxy.id].parent
    assert core.objects[house].settings.get(read.PURPOSE_KEY) == "proxy", core.objects[house].settings
    assert "proxy" in _shown(h) and "render" not in _shown(h), _shown(h)
    assert not _twins_ok(h), _twins_ok(h)
    # the menu of the twin shows the choice of the null
    seen = []
    tree.rebuild()

    def look():
        menu = next((w for w in QApplication.topLevelWidgets() if isinstance(w, QMenu) and w.isVisible()), None)
        if menu is None:
            return QTimer.singleShot(20, look)
        sub = next(a.menu() for a in menu.actions() if a.text() == tr("Show form"))
        seen.append({a.text(): a.isChecked() for a in sub.actions()})
        menu.close()
    QTimer.singleShot(20, look)
    tree._context_menu(tree.visualItemRect(tree._rows[parts["render"].id]).center())
    assert seen and seen[0][tr("Proxy form")], seen
    h.w.history(redo=False)
    assert _shown(h) == ["ground", "render", "trees"], _shown(h)


def test_set_purpose_view_on_a_mesh_writes_the_null(h: H):
    folder = tempfile.mkdtemp()
    h.new_scene()
    top = h.v.import_mesh(_farm(folder))
    core = h.sc.core
    parts = _parts(h, top)
    h.v.set_purpose_view("proxy", parts["render"].id)
    assert read.PURPOSE_KEY not in core.objects[parts["render"].id].settings
    assert core.objects[parts["render"].id].parent is not None
    assert core.objects[core.objects[parts["render"].id].parent].settings.get(read.PURPOSE_KEY) == "proxy"
    assert not _twins_ok(h), _twins_ok(h)
    assert not core.open


def _make_older(core):
    """As an import of v0.99.344: no purpose settings, no proxy twins, no marker at the import root."""
    for o in list(core.objects.values()):
        if o.kind == "mesh" and o.settings.get("purpose") == "proxy":
            core.remove(o.id)
        elif o.kind in ("mesh", "null"):
            core.write(o.id, settings={k: v for k, v in o.settings.items() if k not in ("purpose", "proxies_known")})
    core.step()


def test_choose_purpose_closes_its_step_also_without_a_switch(h: H):
    """The scene already says proxy (saved like that), an older import gets its proxy forms - the scene's choice does
    not change: the step must close all the same, and a writer waiting for a free core runs."""
    from sketch_machine import refresh
    folder = tempfile.mkdtemp()
    h.new_scene()
    h.v.import_mesh(_farm(folder))
    core = h.sc.core
    _make_older(core)
    hierarchy.settings_set(core, 0, **{read.PURPOSE_KEY: "proxy"})
    core.step()
    assert refresh.unknown_purposes(core, h.sc.basis), "the test needs an older import"
    undo = len(core._undo)
    h.w.choose_purpose("proxy")
    assert not core.open, "step left open"
    assert read.has_proxies(core) and len(core._undo) == undo + 1, (len(core._undo), undo)
    ran = []
    core.when_idle(lambda: ran.append(1))
    h.pump(0.05)
    assert ran == [1], "a waiting writer never ran"
    assert "proxy" in _shown(h), _shown(h)


def test_choose_purpose_twice_with_the_same_form(h: H):
    folder = tempfile.mkdtemp()
    h.new_scene()
    h.v.import_mesh(_farm(folder))
    core = h.sc.core
    h.w.choose_purpose("proxy")
    undo = len(core._undo)
    h.w.choose_purpose("proxy")
    assert not core.open and len(core._undo) == undo, "no empty step"
    ran = []
    core.when_idle(lambda: ran.append(1))
    h.pump(0.05)
    assert ran == [1]


def test_proxy_meshes_are_no_parts_of_the_brief(h: H):
    from sketch_machine import brief
    folder = tempfile.mkdtemp()
    h.new_scene()
    h.v.import_mesh(_farm(folder))
    h.v.set_purpose_view("proxy")  # (the viewport form does not matter: the brief takes the render form)
    vis, maps = brief.index(h.sc)
    names = sorted(m.name for m in vis["meshes"])
    assert names == ["ground", "render", "trees"], names
    assert len(maps["mid"]) == 3, maps["mid"]



def _proxy_scene(h):
    folder = tempfile.mkdtemp()
    h.new_scene()
    top = h.v.import_mesh(_farm(folder))
    h.v.set_purpose_view("proxy")  # (Felix looks at the proxy form and points at it)
    parts = _parts(h, top)
    core = h.sc.core
    house = core.objects[parts["proxy"].id].parent
    return core, parts, house


def test_a_pick_on_a_proxy_names_the_part_of_its_render_form(h: H):
    """Live review / MCP: a mark on a proxy mesh names the part it stands in for - the render twin (instancer: same
    prim) or, for a proxy-only mesh, its null - with the same id as in the brief."""
    from sketch_machine import brief, mcp_server
    core, parts, house = _proxy_scene(h)
    _, maps = brief.index(h.sc)
    label = mcp_server.Tools(h.w)._label
    twin = label(maps, {"obj": parts["trees proxy"].id})
    assert twin.split()[0] == maps["mid"][parts["trees"].id], (twin, maps["mid"])
    alone = label(maps, {"obj": parts["proxy"].id})
    assert alone.split()[0] == maps["hid"][house], (alone, maps["hid"])
    assert label(maps, {"obj": parts["render"].id}).split()[0] == maps["mid"][parts["render"].id]


def test_a_note_on_a_proxy_points_at_its_render_form(h: H):
    """Brief: a note pinned on the proxy (fixed point, or an arm of the octopus) targets the render twin / the null."""
    import numpy as np
    from sketch_machine import brief
    from sketch_machine.core import notes as core_notes
    core, parts, house = _proxy_scene(h)
    # a fixed point on the tree proxy (a triangle inside the render box of the tree, away from its faces) and an arm on
    # the house proxy (proxy only: its null is meant)
    point = np.array([0.0, 1.0, 6.0]) @ read.mesh_matrix(core.objects[parts["trees proxy"].id])[:3, :3].T
    point = point + read.mesh_matrix(core.objects[parts["trees proxy"].id])[:3, 3]
    core_notes.created(core, "roof", point + np.array([0.5, 0.5, 0.0]), "m",
                       anchors=[core_notes.anchor(point),
                                core_notes.anchor(point, members=[core_notes.arm(parts["proxy"].id)])])
    core.step()
    data = brief.analyse(h.sc)
    maps = data["_maps"]
    note = next(n for n in data["notes"] if n["title"] == "roof")
    target = note["anchors"][0].get("target")
    assert target and target["id"] == maps["mid"][parts["trees"].id], (target, maps["mid"])
    arms = note["anchors"][1].get("members")
    assert arms and arms[0]["id"] == maps["hid"][house], (arms, maps["hid"])


def test_a_selected_proxy_is_the_focus_of_its_render_form(h: H):
    from sketch_machine import brief
    core, parts, house = _proxy_scene(h)
    data = brief.analyse(h.sc, focus=[parts["trees proxy"].id, parts["trees"].id])
    tid = data["_maps"]["mid"][parts["trees"].id]
    assert data.get("focus") and [e["id"] for e in data["focus"]["selected"]] == [tid], data.get("focus")


def test_paint_on_a_proxy_stays_in_the_brief_on_its_render_form(h: H):
    """Paint strokes on a proxy mesh (painted in the proxy view) stay in the brief and lie on the part the proxy stands
    for - the render twin, or the null of a proxy-only mesh; a hidden import takes them along."""
    from tests import core_build as ka
    from tests.harness import line
    from sketch_machine import brief
    core, parts, house = _proxy_scene(h)
    st = ka.object(h)
    ka.paint_stroke(h, st, line([-0.5, 1.0, 6.0], [0.5, 1.0, 6.0], 5), plane=parts["trees proxy"].id)
    ka.paint_stroke(h, st, line([-0.5, 1.0, 0.0], [0.5, 1.0, 0.0], 5), plane=parts["proxy"].id)
    ka.done(h)
    data = brief.analyse(h.sc)
    maps = data["_maps"]
    on = sorted(l.get("on") or "-" for l in data["lines"] if l.get("paint"))
    want = sorted([maps["mid"][parts["trees"].id], maps["hid"][house]])
    assert on == want, (on, want)
    core.write(house, visible=False)
    ka.done(h)
    data = brief.analyse(h.sc)
    on = [l.get("on") for l in data["lines"] if l.get("paint")]
    assert on == [data["_maps"]["mid"][parts["trees"].id]], on  # (ids anew: the house is gone)
