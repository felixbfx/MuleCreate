"""Symmetry: instances (display only) – the original cut at the mirror plane, plus the mirror image. Built on the core
(tests/core_build.py), read from the core."""
import numpy as np

import os

from tests import core_build as ka
from tests.harness import H, OUT, line
from sketch_machine import generators
from sketch_machine.core import read
from sketch_machine.core.model import Transform


def _sym_with_line(h, a, b, **data):
    """-> (id of the line object, symmetry above it)"""
    oid = ka.object(h)
    ka.line(h, oid, line(a, b, 31), **data)
    ka.done(h)
    h.edit_mode("edge")
    h.v.set_selection([oid])
    sym = ka.CoreNull(h, h.v.create_null("symmetry"))
    return oid, sym


def _lines_near(entries, x_lo, x_hi):
    return [e for e in entries if len(e[0]) >= 2 and x_lo - 1e-9 <= e[0][:, 0].min() and e[0][:, 0].max() <= x_hi + 1e-9]


def test_line_cut_and_mirrored(h: H):
    st, sym = _sym_with_line(h, [-1, 0, 0.5], [2, 0, 0.5])
    assert sym.params["side"] == 1, "kept side: where the line mostly lies"
    entries = [e for e in h.v._stroke_draw_list() if len(e[0]) > 1]
    right = _lines_near(entries, 0, 2)
    left = _lines_near(entries, -2, 0)
    assert len(right) == 1 and len(left) == 1, f"original (cut) + mirror image: {len(entries)} entries"
    assert abs(right[0][0][:, 0].min()) < 1e-9, "cut exactly on the plane"
    assert np.allclose(np.sort(left[0][0][:, 0]), np.sort(-right[0][0][:, 0])), "mirror image"
    pts = ka.world(h, st)[0]
    assert len(pts) == 31 and pts[0, 0] == -1, "the real line stays unchanged"


def test_side_and_plane(h: H):
    st, sym = _sym_with_line(h, [0.5, 0, 0], [2, 0, 1])
    sym.params["side"] = -1  # keep the other side: the line lies entirely over there -> nothing to see
    assert not [e for e in h.v._stroke_draw_list() if len(e[0]) > 1]
    sym.params.update(side=1, plane="xy")  # mirror along z: line z 0..1 stays whole, mirror image at z <= 0
    entries = [e for e in h.v._stroke_draw_list() if len(e[0]) > 1]
    assert len(entries) == 2 and min(e[0][:, 2].min() for e in entries) < -0.9


def _fill_square(h, x0, x1):
    """-> (id of the line object, id of its fill surface)"""
    oid = ka.object(h)
    P = [np.array(p, float) for p in ([x0, 0, 0], [x1, 0, 0], [x1, 0, 1], [x0, 0, 1])]
    fid = ka.fill_surface(h, oid, [ka.line(h, oid, line(p, q, 9)) for p, q in zip(P, P[1:] + P[:1])])
    ka.done(h)
    return oid, fid


def _area(verts, tris):
    v = np.asarray(verts)[np.asarray(tris)]
    return float(np.linalg.norm(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]), axis=1).sum() / 2)


def test_surface_cut_with_winding_order(h: H):
    st, f = _fill_square(h, -0.5, 1.5)
    h.edit_mode("face")
    h.v.set_selection([st, f])
    sym = ka.CoreNull(h, h.v.create_null("symmetry"))
    assert h.sc.core.objects[st].parent == sym.id
    transform = h.sc.core.objects[st].transform
    entries = [dict(e, verts=transform.world(e["verts"])) for e in h.v._surface_draw_list()]
    orig = [e for e in entries if e["id"] == f]
    copy = [e for e in entries if e["id"] != f]
    assert len(orig) == 1 and len(copy) == 1
    assert orig[0]["verts"][:, 0].min() > -1e-9 and copy[0]["verts"][:, 0].max() < 1e-9
    assert abs(_area(orig[0]["verts"], orig[0]["tris"]) - 1.5) < 1e-6, "cut: surface 1.5 x 1"
    n0 = np.cross(*(orig[0]["verts"][orig[0]["tris"][0]][1:] - orig[0]["verts"][orig[0]["tris"][0]][0]))
    n1 = np.cross(*(copy[0]["verts"][copy[0]["tris"][0]][1:] - copy[0]["verts"][copy[0]["tris"][0]][0]))
    assert np.sign(n0[1]) == np.sign(n1[1]), "mirrored: winding order reversed, normal points the same way"


def test_line_belongs_to_the_copy_of_its_surface(h: H):
    st, f = _fill_square(h, 0, 1)  # (its outline belongs to the surface)
    h.edit_mode("face")
    h.v.set_selection([st, f])
    sym = ka.CoreNull(h, h.v.create_null("symmetry"))
    surf_ids = {e["id"] for e in h.v._surface_draw_list()}
    lines = [e for e in h.v._stroke_draw_list() if len(e) > 4 and e[4]]
    copy_lines = [e for e in lines if e[0][:, 0].min() < -0.5]  # entirely over there (the edge on the plane is both)
    assert copy_lines and all(set(e[4]) <= surf_ids and f not in e[4] for e in copy_lines), \
        "mirrored lines belong to the mirrored surface"


def test_nested_and_hidden(h: H):
    st, sym = _sym_with_line(h, [0.5, 0, 0], [1, 0, 0])
    sym2 = ka.CoreNull(h, ka.null(h, "Symmetrie 2", kind="symmetry", origin=(0, 0, -1.0), plane="xy", side=1))
    ka.done(h)
    h.v.set_parent([sym.id], sym2.id)
    entries = [e for e in h.v._stroke_draw_list() if len(e[0]) > 1]
    assert len(entries) == 4, f"symmetry in symmetry: 2 x 2 copies, {len(entries)}"
    assert any(e[0][:, 2].max() < -1.9 for e in entries), "outer mirror acts on the result of the inner one"
    h.v.set_hidden(sym2.id, True)
    assert not [e for e in h.v._stroke_draw_list() if len(e[0]) > 1]


def test_clip_mesh_net_stays_together(h: H):
    g = np.linspace(-1, 1, 7)
    X, Z = np.meshgrid(g, g)
    verts = np.column_stack([X.ravel(), np.zeros(X.size), Z.ravel()]) + [0.13, 0, 0]
    tris = []
    for i in range(6):
        for j in range(6):
            a = i * 7 + j
            tris += [(a, a + 1, a + 8), (a, a + 8, a + 7)]
    v, t = generators.clip_mesh(verts, np.array(tris), np.array([1.0, 0, 0]), np.zeros(3))
    assert abs(_area(v, t) - 2 * 1.13) < 1e-9
    assert v[:, 0].min() > -1e-12
    edges = {}
    for tri in t:
        for k in range(3):
            e = tuple(sorted((tri[k], tri[(k + 1) % 3])))
            edges[e] = edges.get(e, 0) + 1
    border = [e for e, n in edges.items() if n == 1]
    on_plane = [e for e in border if abs(v[e[0], 0]) < 1e-9 and abs(v[e[1], 0]) < 1e-9]
    assert len(on_plane) >= 6, "cut border made of shared points (no cracks)"


def test_image_shows_mirror_image(h: H):
    st, f = _fill_square(h, 0.2, 1.2)
    h.edit_mode("face")
    h.v.set_selection([st, f])
    h.v.create_null("symmetry")
    h.v.set_selection([])
    h.draw_mode()
    h.v.activate_preset(1)  # drawing plane elsewhere: both halves at rest
    h.camera([0, 0, 0.5], 4, (0, 1, 0.001))
    img = h.grab()
    img.save(os.path.join(OUT, "symmetrie_bild.png"))
    lx, rx = h.scr([-0.7, 0, 0.5]), h.scr([0.7, 0, 0.5])
    mid = h.scr([0.0, 0, 0.5])
    bg = h.pixel(img, h.scr([0, 0, 2.5]))
    left, right, gap = h.pixel(img, lx), h.pixel(img, rx), h.pixel(img, mid)
    assert max(abs(a - b) for a, b in zip(left, right)) <= 12, f"both halves drawn the same: {left} vs {right}"
    assert max(abs(a - b) for a, b in zip(left, bg)) > 12, f"mirrored surface is visible: {left} vs {bg}"


def test_drawing_in_new_symmetry_snaps_to_the_plane(h: H):
    sc = h.sc
    sym = ka.CoreNull(h, h.v.create_null("symmetry"))  # without a selection: empty stroke object below it, drawing goes there
    assert sc.core.objects[sc.active_object].parent == sym.id
    h.draw_mode()
    h.camera([0.5, 0, 0.5], 4, (0, 1, 0.001))
    h.v.ws.magnet = True
    h.stroke_world([[1.0, 0, 0.8], [0.5, 0, 0.6], [0.03, 0, 0.5]])
    pts = ka.world(h, sc.active_object)[-1]
    assert abs(pts[-1, 0]) < 1e-9, f"end lies exactly on the mirror plane: {pts[-1]}"
    h.stroke_world([[1.0, 0, 0.2], [0.4, 0, 0.2]])
    assert abs(ka.world(h, sc.active_object)[-1][-1, 0] - 0.4) < 0.05, "far away: no snapping"


def test_setting_with_undo(h: H):
    st, sym = _sym_with_line(h, [0.5, 0, 0], [1, 0, 0])
    h.v.set_null_param(sym.id, "plane", "xy")
    plane = lambda: read.null_parameter(h.sc.core.objects[sym.id])["plane"]
    assert plane() == "xy"
    h.v.undo()
    assert plane() == "zy"


def test_click_on_copy_selects_generator(h: H):
    st, f = _fill_square(h, 0.2, 1.2)
    h.edit_mode("face")
    h.v.set_selection([st, f])
    sym = ka.CoreNull(h, h.v.create_null("symmetry"))
    h.camera([0, 0, 0.5], 4, (0, 1, 0.001))
    h.click(h.scr([-0.7, 0, 0.5]))  # center of the mirrored surface
    assert h.v.selection == [sym.id], f"copy clicked: generator selected ({h.v.selection})"
    h.click(h.scr([0.7, 0, 0.5]))
    assert h.v.selection == [f], "original clicked: the surface itself"
    h.edit_mode("edge")
    h.click(h.scr([-1.2, 0, 0.5]))  # mirrored border line
    assert h.v.selection == [sym.id], f"line copy clicked: generator ({h.v.selection})"


def test_light_xray_painting_with_instances(h: H):
    from tests.harness import QT_ERRORS
    st, f = _fill_square(h, 0.2, 1.2)
    h.edit_mode("face")
    h.v.set_selection([st, f])
    h.v.create_null("symmetry")
    h.draw_mode()
    h.sc.active_surface = f
    h.camera([0, 0, 0.5], 4, (0.3, 1, 0.3))
    h.v.set_paint_mode(True)
    h.stroke_world([[0.4, 0, 0.3], [1.0, 0, 0.7]])
    h.v.set_paint_mode(False)
    paints = [e for e in h.v._stroke_draw_list() if e[5] is not None]  # (painting: with its normals and depth)
    assert len(paints) == 2 and min(e[0][:, 0].min() for e in paints) < -0.3, "painting is mirrored too"
    n_before = len(QT_ERRORS)
    h.v.set_light(True)
    h.grab()
    h.v.set_light(False)
    h.v.set_xray(True)
    h.grab()
    h.v.set_xray(False)
    h.w._set_dark(True, persist=False)
    h.grab()
    h.w._set_dark(False, persist=False)
    assert len(QT_ERRORS) == n_before, QT_ERRORS[-1:]


def test_generator_takes_over_position_and_rotation_of_the_null(h: H):
    core = h.sc.core
    st = ka.object(h)
    ka.line(h, st, line([1.0, 0, 0], [1.5, 0.5, 0], 11))
    ka.done(h)
    h.edit_mode("edge")
    h.v.set_selection([st])
    null = ka.CoreNull(h, h.v.create_null("null"))
    c, s = np.cos(0.6), np.sin(0.6)
    core.write(null.id, transform=Transform(np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]]), [0.3, 0.2, -0.4]))
    core.step()
    h.v.set_selection([null.id])
    sym = ka.CoreNull(h, h.v.create_null("symmetry"))  # selected null: symmetry takes over its transform
    assert np.allclose(sym.origin, null.origin) and np.allclose(sym.axes, null.axes)
    h.v.set_selection([st])  # line in the null: array takes over its transform
    arr = ka.CoreNull(h, h.v.create_null("array"))
    assert np.allclose(arr.origin, sym.origin) and np.allclose(arr.axes, sym.axes)
    lone = ka.object(h)
    ka.line(h, lone, line([2.0, 0, 0], [2.5, 0, 0], 5))
    ka.done(h)
    h.v.set_selection([lone])
    sym2 = ka.CoreNull(h, h.v.create_null("symmetry"))  # without a null: world origin as before
    assert np.allclose(sym2.origin, 0) and np.allclose(sym2.axes, np.eye(3))


def test_thick_lines_cast_wide_shadows(h: H):
    """Lines cast shadows as ribbons at their stroke width - laid by the geometry shader from the stroke buffers: a thick
    line covers a wider strip of the shadow map than a thin one (a thin one at least the minimum width), and a write
    of widths alone changes the shadow."""
    from sketch_machine.core import hierarchy
    h.new_scene()
    oid = ka.object(h)
    ka.line(h, oid, line([-1.0, 0.5, 0], [1.0, 0.5, 0], 9))
    ka.line(h, oid, line([-1.0, 0.0, 0.5], [1.0, 0.0, 0.5], 9))  # (extent of the map: not only the line itself)
    ka.done(h)
    h.v.ws.light_on = True
    h.v._changed()

    def covered():
        h.v.update()
        h.grab()
        r = h.v.renderer
        assert r._shadow is not None, "light on: shadow map"
        depth = np.frombuffer(r._shadow[1].read(), "f4")
        return int((depth < 1.0).sum())

    def widths(w):
        o = h.sc.core.objects[oid]
        hierarchy.widths_scaled(h.sc.core, [(oid, ln.id, np.ones(len(ln.width), bool)) for ln in o.geo.lines],
                                w / float(o.geo.lines[0].width[0]), 1e9)
        ka.done(h)

    widths(1e-4)
    thin = covered()
    widths(0.2)
    thick = covered()
    h.v.ws.light_on = False
    assert thin > 0, "a thin line casts a shadow (minimum width)"
    assert thick > 4 * thin, f"a thick line casts a wide shadow ({thin} -> {thick} texels)"


def test_generator_off_shows_original_uncut(h: H):
    st, sym = _sym_with_line(h, [-1, 0, 0.5], [2, 0, 0.5])
    h.v.set_null_param(sym.id, "on", False)  # off: nothing cut, nothing mirrored
    entries = [e for e in h.v._stroke_draw_list() if len(e[0]) > 1]
    assert len(entries) == 1 and np.isclose(entries[0][0][:, 0].min(), -1), "only the original, uncut"
    assert not h.v._active_syms(), "off: no snapping to the mirror plane"
    h.v.set_null_param(sym.id, "on", True)
    assert len([e for e in h.v._stroke_draw_list() if len(e[0]) > 1]) == 2, "on again: original + mirror image"


def test_clean_image_tints_brush_line_including_mirror_image(h: H):
    """Brief focus (clean_image select+lines): the brush line of a selected object is tinted – its mirror image
    too, not only the original."""
    from sketch_machine.vp.common import SELECTED_STROKE_COLOR, _rgba
    st, sym = _sym_with_line(h, [-1, 0, 0.5], [2, 0, 0.5], style="brush", color=(0.9, 0.1, 0.1))
    lid = h.sc.core.objects[st].geo.lines[0].id
    v = h.v
    v.ws.selection = [st]
    v._clean_frame, v._extra_tint = True, {("line", st, lid): SELECTED_STROKE_COLOR}
    try:
        entries = [e for e in v._stroke_draw_list() if len(e[0]) > 1]
    finally:
        v._clean_frame, v._extra_tint = False, {}
    assert len(entries) == 2 and all(tuple(e[2]) == tuple(_rgba(SELECTED_STROKE_COLOR)) for e in entries), \
        [e[2] for e in entries]
    plain = [e for e in v._stroke_draw_list() if len(e[0]) > 1]  # in the normal image: copy neutral, brush color stays
    assert any(tuple(e[2]) != tuple(_rgba(SELECTED_STROKE_COLOR)) for e in plain)
