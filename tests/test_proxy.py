"""Render and proxy form of imports (USD purpose): an import from a file with proxy meshes brings both forms, the
viewport shows one - the scene's choice in the Imports switch of the header bar, per import overridden in the outliner; saved with the
scene, display only: pictures for the agents always show the render form. Files without proxies come as always."""
import os
import tempfile

from tests.harness import H
from sketch_machine import geometry
from sketch_machine.core import read

BOX = ([(-1, 0, -1), (1, 0, -1), (1, 0, 1), (-1, 0, 1), (-1, 2, -1), (1, 2, -1), (1, 2, 1), (-1, 2, 1)],
       [4] * 6, [0, 1, 2, 3, 4, 7, 6, 5, 0, 4, 5, 1, 1, 5, 6, 2, 2, 6, 7, 3, 3, 7, 4, 0])  # 12 triangles
TRI = ([(-1, 0, 0), (1, 0, 0), (0, 2, 0)], [3], [0, 1, 2])  # 1 triangle


def _mesh(stage, path, shape, purpose=None):
    from pxr import UsdGeom
    m = UsdGeom.Mesh.Define(stage, path)
    m.CreatePointsAttr(shape[0])
    m.CreateFaceVertexCountsAttr(shape[1])
    m.CreateFaceVertexIndicesAttr(shape[2])
    if purpose:
        m.CreatePurposeAttr(purpose)
    return m


def _farm(folder, proxies=True):
    """A house (render: box, proxy: triangle) and trees from a point instancer whose prototype has both forms."""
    from pxr import Gf, Usd, UsdGeom
    path = os.path.join(folder, "farm.usda" if proxies else "plain.usda")
    stage = Usd.Stage.CreateNew(path)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.Xform.Define(stage, "/farm")
    UsdGeom.Xform.Define(stage, "/farm/house")
    _mesh(stage, "/farm/ground", TRI)  # purpose "default": in both forms
    _mesh(stage, "/farm/house/render", BOX, "render" if proxies else None)
    if proxies:
        _mesh(stage, "/farm/house/proxy", TRI, "proxy")
    inst = UsdGeom.PointInstancer.Define(stage, "/farm/trees")
    _mesh(stage, "/farm/trees/protos/tree/render", BOX, "render" if proxies else None)
    if proxies:
        _mesh(stage, "/farm/trees/protos/tree/proxy", TRI, "proxy")
    inst.CreatePrototypesRel().AddTarget("/farm/trees/protos/tree")
    inst.CreatePositionsAttr([Gf.Vec3f(x, 0, 6) for x in (-4.0, 0.0, 4.0)])
    inst.CreateProtoIndicesAttr([0, 0, 0])
    stage.GetRootLayer().Save()
    return path


def _parts(h, top):
    core = h.sc.core
    return {core.objects[i].name: core.objects[i] for i in core.below(top) if core.objects[i].kind == "mesh"}


def _shown(h):
    return sorted(o.name for o in h.v._visible_meshes())


def test_import_brings_both_forms_view_shows_one(h: H):
    folder = tempfile.mkdtemp()
    h.new_scene()
    top = h.v.import_mesh(_farm(folder))
    parts = _parts(h, top)
    assert set(parts) == {"ground", "render", "proxy", "trees", "trees proxy"}, set(parts)
    assert "purpose" not in parts["ground"].settings
    assert parts["render"].settings["purpose"] == "render" and parts["proxy"].settings["purpose"] == "proxy"
    assert parts["trees"].geo.net.triangle_count == 36 and parts["trees proxy"].geo.net.triangle_count == 3, \
        (parts["trees"].geo.net.triangle_count, parts["trees proxy"].geo.net.triangle_count)
    assert read.has_proxies(h.sc.core)
    assert _shown(h) == ["ground", "render", "trees"], _shown(h)  # (as always: the render form)
    h.v.set_purpose_view("proxy")
    assert _shown(h) == ["ground", "proxy", "trees proxy"], _shown(h)
    h.w.history(redo=False)  # one undo step
    assert _shown(h) == ["ground", "render", "trees"], _shown(h)
    h.w.history(redo=True)
    assert _shown(h) == ["ground", "proxy", "trees proxy"], _shown(h)


def test_per_import_override_and_saved_with_scene(h: H):
    folder = tempfile.mkdtemp()
    h.new_scene()
    top = h.v.import_mesh(_farm(folder))
    h.v.set_purpose_view("proxy", top)  # only this import (outliner right-click)
    assert _shown(h) == ["ground", "proxy", "trees proxy"], _shown(h)
    assert read.purpose_view(h.sc.core) == "render"  # the scene stays
    path = os.path.join(folder, "scene.mule")
    h.save(path)
    h.load(path)
    parts = {o.name: o for o in h.sc.core.objects.values() if o.kind == "mesh"}
    assert parts["trees proxy"].geo.net.triangle_count == 3  # (opening loads the proxy form again)
    assert _shown(h) == ["ground", "proxy", "trees proxy"], _shown(h)


def test_switch_greyed_without_proxies_says_why(h: H):
    folder = tempfile.mkdtemp()
    h.new_scene()
    h.v.import_mesh(_farm(folder, proxies=False))
    assert not read.has_proxies(h.sc.core)
    assert all("purpose" not in o.settings for o in h.sc.core.objects.values() if o.kind == "mesh")
    h.w._sync_purpose()
    assert not h.w.purpose_buttons["proxy"].isEnabled() and not h.w.purpose_actions["proxy"].isEnabled()
    assert h.w.purpose_switch.toolTip().startswith("Nichts umzuschalten"), h.w.purpose_switch.toolTip()
    assert h.w.purpose_buttons["proxy"].toolTip() == h.w.purpose_switch.toolTip(), "the greyed button says why"
    h.new_scene()
    h.v.import_mesh(_farm(folder))
    h.w._sync_purpose()
    assert h.w.purpose_buttons["proxy"].isEnabled() and h.w.purpose_buttons["render"].isChecked()
    assert h.w.purpose_switch.toolTip().startswith("Importe und Live-Teile:"), h.w.purpose_switch.toolTip()
    h.w.purpose_buttons["proxy"].trigger()  # (the switch in the header bar)
    assert read.purpose_view(h.sc.core) == "proxy"
    h.w._sync_purpose()
    assert h.w.purpose_actions["proxy"].isChecked()


def test_pictures_for_agents_show_render_form(h: H):
    folder = tempfile.mkdtemp()
    h.new_scene()
    farm = _farm(folder)
    h.v.import_mesh(farm)
    h.v.set_purpose_view("proxy")
    seen = []
    grab = h.v.grabFramebuffer

    def spy():
        seen.append(_shown(h))
        return grab()
    h.v.grabFramebuffer = spy
    try:
        h.v.clean_image()
    finally:
        del h.v.grabFramebuffer
    assert seen == [["ground", "render", "trees"]], seen
    assert _shown(h) == ["ground", "proxy", "trees proxy"]  # (the view itself stays on proxy)
    g = geometry.load_usd(farm)  # the whole file without a prim: render form
    assert g.triangle_count == 1 + 12 + 36, g.triangle_count


def test_older_import_gets_its_proxy_forms(h: H):
    """A scene imported before Mule knew proxies (no purpose settings, no twins): choosing Proxy first adds the proxy
    forms - one undo step with the switch."""
    folder = tempfile.mkdtemp()
    h.new_scene()
    top = h.v.import_mesh(_farm(folder))
    core = h.sc.core
    for o in list(core.objects.values()):  # make it look like an import of v0.99.344
        if o.kind == "mesh" and o.settings.get("purpose") == "proxy":
            core.remove(o.id)
        elif o.kind == "mesh":
            core.write(o.id, settings={k: v for k, v in o.settings.items() if k != "purpose"})
    core.step()
    assert not read.has_proxies(core), sorted(o.name for o in core.objects.values())
    h.w._sync_purpose()
    assert h.w.purpose_buttons["proxy"].isEnabled(), "an older import may still have proxies"
    h.w.purpose_buttons["proxy"].trigger()
    assert read.has_proxies(core)
    assert _shown(h) == ["ground", "proxy", "trees proxy"], _shown(h)
    h.w.history(redo=False)
    assert not read.has_proxies(core) and _shown(h) == ["ground", "render", "trees"], _shown(h)
    _ = top


# --- render-only means "nothing in the proxy view" (12.12.: the scattered stones of the Montana farm stayed visible)

def _stones(folder, twins=True, mixed=False):
    """Ground (default), stones from a point instancer whose prototype has only a render mesh (mixed: a second
    prototype without purpose), and - twins - a house with render and proxy form; else a rock of purpose "render"."""
    from pxr import Gf, Usd, UsdGeom
    path = os.path.join(folder, f"stones_{twins}_{mixed}.usda")
    stage = Usd.Stage.CreateNew(path)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.Xform.Define(stage, "/farm")
    _mesh(stage, "/farm/ground", TRI)
    if twins:
        UsdGeom.Xform.Define(stage, "/farm/house")
        _mesh(stage, "/farm/house/render", BOX, "render")
        _mesh(stage, "/farm/house/proxy", TRI, "proxy")
    else:
        _mesh(stage, "/farm/rock", BOX, "render")
    inst = UsdGeom.PointInstancer.Define(stage, "/farm/stones")
    _mesh(stage, "/farm/stones/protos/stone/render", BOX, "render")
    inst.CreatePrototypesRel().AddTarget("/farm/stones/protos/stone")
    if mixed:
        _mesh(stage, "/farm/stones/protos/pebble/mesh", TRI)
        inst.CreatePrototypesRel().AddTarget("/farm/stones/protos/pebble")
    inst.CreatePositionsAttr([Gf.Vec3f(x, 0, 6) for x in (-4.0, 0.0, 4.0, 8.0)])
    inst.CreateProtoIndicesAttr([0, 0, 0, 1] if mixed else [0, 0, 0, 0])
    stage.GetRootLayer().Save()
    return path


def test_render_only_instancer_vanishes_from_the_proxy_view(h: H):
    folder = tempfile.mkdtemp()
    h.new_scene()
    top = h.v.import_mesh(_stones(folder))
    parts = _parts(h, top)
    assert parts["stones"].settings.get("purpose") == "render", parts["stones"].settings
    assert _shown(h) == ["ground", "render", "stones"], _shown(h)
    h.v.set_purpose_view("proxy")
    assert _shown(h) == ["ground", "proxy"], ("render-only stones must vanish from the proxy view", _shown(h))
    h.v.set_purpose_view("render")
    assert _shown(h) == ["ground", "render", "stones"], _shown(h)


def test_mixed_instancer_keeps_its_default_prototypes_in_the_proxy_view(h: H):
    folder = tempfile.mkdtemp()
    h.new_scene()
    top = h.v.import_mesh(_stones(folder, mixed=True))
    parts = _parts(h, top)
    assert parts["stones"].geo.net.triangle_count == 3 * 12 + 1, parts["stones"].geo.net.triangle_count
    assert parts["stones proxy"].geo.net.triangle_count == 1, "proxy form: only the pebble without purpose"
    h.v.set_purpose_view("proxy")
    assert _shown(h) == ["ground", "proxy", "stones proxy"], _shown(h)


def test_file_without_proxies_but_explicit_render_switches(h: H):
    folder = tempfile.mkdtemp()
    h.new_scene()
    top = h.v.import_mesh(_stones(folder, twins=False))
    parts = _parts(h, top)
    assert parts["rock"].settings.get("purpose") == "render" and "purpose" not in parts["ground"].settings
    assert read.has_proxies(h.sc.core)
    h.w._sync_purpose()
    assert h.w.purpose_buttons["proxy"].isEnabled(), "something switches form: the Imports switch is on"
    assert h.w.purpose_switch.toolTip().startswith("Importe und Live-Teile"), h.w.purpose_switch.toolTip()
    assert _shown(h) == ["ground", "rock", "stones"], _shown(h)
    h.w.purpose_buttons["proxy"].trigger()
    assert _shown(h) == ["ground"], ("default stays, explicit render goes", _shown(h))


def test_older_import_of_render_only_stones_learns_its_form(h: H):
    """Imported when render-only stones still counted for both forms (no purpose setting): choosing Proxy gives them
    their purpose "render" first (refresh.add_proxy_forms) - then they vanish from the proxy view."""
    folder = tempfile.mkdtemp()
    h.new_scene()
    top = h.v.import_mesh(_stones(folder, twins=False))
    core = h.sc.core
    for o in list(core.objects.values()):
        if o.kind == "mesh":
            core.write(o.id, settings={k: v for k, v in o.settings.items() if k != "purpose"})
    core.step()
    assert not read.has_proxies(core)
    h.w._sync_purpose()
    assert h.w.purpose_buttons["proxy"].isEnabled(), "an older import may still switch form"
    h.w.purpose_buttons["proxy"].trigger()
    assert _parts(h, top)["stones"].settings.get("purpose") == "render" and _shown(h) == ["ground"], _shown(h)
