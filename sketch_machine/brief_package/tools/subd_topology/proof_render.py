"""proof_render.py - proof pictures of a subdivision cage, Blender headless.

    blender -b <file.blend> -P tools/subd_topology/proof_render.py -- <object> <out_dir> [--view x,y,z] [--levels 3]

Two tiles per view:
  <name>_wire.jpg   the subdivided surface in a clay matcap (Workbench) with the cage edges drawn over it - shows
                    edge flow, poles, support loops;
  <name>_zebra.jpg  the subdivided surface with reflection stripes (Eevee): stripes must run smooth and unbroken
                    over every area meant to be smooth. A kink, pinch or wobble in a stripe = a surface fault,
                    usually a pole on curvature, uneven spacing or a missing support loop.
Also usable from Python: render(obj, out_dir, name, view=(1,-1,.6), focus=None, levels=3, label="").
"""
import math
import os
import sys

import bpy
from mathutils import Vector

TILE = (640, 480)


def _scene():
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = TILE
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = "JPEG"
    sc.render.image_settings.quality = 85
    sc.view_settings.view_transform = "Standard"
    return sc


def _zebra_material():
    mat = bpy.data.materials.get("subd_zebra")
    if mat:
        return mat
    mat = bpy.data.materials.new("subd_zebra")
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    mul = nt.nodes.new("ShaderNodeMath"); mul.operation = "MULTIPLY"; mul.inputs[1].default_value = 12.0
    fr = nt.nodes.new("ShaderNodeMath"); fr.operation = "FRACT"
    gt = nt.nodes.new("ShaderNodeMath"); gt.operation = "GREATER_THAN"; gt.inputs[1].default_value = 0.5
    mix = nt.nodes.new("ShaderNodeMapRange")
    mix.inputs["To Min"].default_value = 0.06; mix.inputs["To Max"].default_value = 0.95
    nt.links.new(tc.outputs["Reflection"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], mul.inputs[0])
    nt.links.new(mul.outputs[0], fr.inputs[0])
    nt.links.new(fr.outputs[0], gt.inputs[0])
    nt.links.new(gt.outputs[0], mix.inputs["Value"])
    nt.links.new(mix.outputs["Result"], em.inputs["Color"])
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    return mat


def _camera(points, view, lens=50.0):
    """Perspective camera looking along -view, pulled back until every point fits the frame."""
    cam = bpy.data.objects.get("proof_cam")
    if cam is None:
        cam = bpy.data.objects.new("proof_cam", bpy.data.cameras.new("proof_cam"))
        bpy.context.scene.collection.objects.link(cam)
    cam.data.lens = lens
    cam.data.sensor_fit = "HORIZONTAL"
    d = Vector(view).normalized()
    rot = (-d).to_track_quat("-Z", "Z" if abs(d.z) < 0.95 else "Y")
    right = rot @ Vector((1, 0, 0)); upv = rot @ Vector((0, 1, 0))
    lo = Vector([min(p[k] for p in points) for k in range(3)]); hi = Vector([max(p[k] for p in points) for k in range(3)])
    center = (lo + hi) / 2
    th = math.tan(cam.data.angle_x / 2); tv = th * TILE[1] / TILE[0]
    dist = 0.0
    for p in points:
        q = p - center
        z = q.dot(d)
        dist = max(dist, z + abs(q.dot(right)) / th * 1.1, z + abs(q.dot(upv)) / tv * 1.1)
    cam.location = center + d * dist
    cam.rotation_euler = rot.to_euler()
    radius = (hi - lo).length
    cam.data.clip_start = radius * 0.005
    cam.data.clip_end = radius * 50 + dist
    bpy.context.scene.camera = cam
    return cam


def render(obj, out_dir, name, view=(1, -1, 0.6), focus=None, levels=3, label="", lens=50.0):
    """Render <name>_wire.jpg and <name>_zebra.jpg for the cage object obj. focus: vertex indices to frame."""
    sc = _scene()
    os.makedirs(out_dir, exist_ok=True)
    others = [o for o in sc.objects if o.type in ("MESH", "FONT") and o is not obj]
    hidden = {o.name: o.hide_render for o in others}
    for o in others:
        o.hide_render = True
    # surface (subdivided) and wire (cage edges) share the cage mesh
    surf = bpy.data.objects.new(name + "_surf", obj.data)
    surf.matrix_world = obj.matrix_world
    sc.collection.objects.link(surf)
    m = surf.modifiers.new("sub", "SUBSURF"); m.levels = m.render_levels = levels; m.quality = 3
    for p in obj.data.polygons:
        p.use_smooth = True
    wire = bpy.data.objects.new(name + "_wire", obj.data)
    wire.matrix_world = obj.matrix_world
    sc.collection.objects.link(wire)
    lens_e = sorted((obj.data.vertices[e.vertices[0]].co - obj.data.vertices[e.vertices[1]].co).length
                    for e in obj.data.edges)
    w = wire.modifiers.new("wire", "WIREFRAME")
    w.thickness = max(lens_e[len(lens_e) // 4] * 0.045, 1e-4)
    w.use_even_offset = True; w.offset = 1.0; w.use_replace = True
    mw = obj.matrix_world
    ids = focus if focus is not None else range(len(obj.data.vertices))
    _camera([mw @ obj.data.vertices[i].co for i in ids], view, lens)
    obj_hide = obj.hide_render
    obj.hide_render = True
    # label
    txt = None
    if label:
        cu = bpy.data.curves.new(name + "_label", "FONT"); cu.body = label
        txt = bpy.data.objects.new(name + "_label", cu)
        sc.collection.objects.link(txt)
        cam = sc.camera
        txt.parent = cam
        dz = 1.0
        h = 2 * dz * math.tan(cam.data.angle_y / 2)
        wdt = h * TILE[0] / TILE[1]
        txt.location = (-wdt / 2 + 0.03 * h, -h / 2 + 0.035 * h, -dz)
        cu.size = 0.038 * h
        txt.color = (0.97, 0.97, 0.97, 1)
    # tile 1: matcap + wire (Workbench)
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "MATCAP"
    try:
        sh.studio_light = "basic_1.exr"
    except TypeError:
        pass
    sh.color_type = "OBJECT"
    sh.show_cavity = False
    surf.color = (0.82, 0.82, 0.80, 1)
    wire.color = (0.95, 0.38, 0.05, 1)
    sc.world = sc.world or bpy.data.worlds.new("World")
    sc.world.color = (0.18, 0.18, 0.19)
    sc.render.filepath = os.path.join(out_dir, name + "_wire.jpg")
    bpy.ops.render.render(write_still=True)
    # tile 2: zebra (Eevee)
    wire.hide_render = True
    if txt:
        txt.hide_render = True
    surf.data.materials.clear()
    surf.data.materials.append(_zebra_material())
    sc.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in {e.identifier for e in
                                                                        bpy.types.RenderSettings.bl_rna.properties[
                                                                            "engine"].enum_items} else "BLENDER_EEVEE"
    sc.eevee.taa_render_samples = 16
    sc.render.filepath = os.path.join(out_dir, name + "_zebra.jpg")
    bpy.ops.render.render(write_still=True)
    surf.data.materials.clear()
    # clean up
    for o in (surf, wire, txt):
        if o:
            bpy.data.objects.remove(o)
    obj.hide_render = obj_hide
    for o in others:
        if o.name in hidden:
            o.hide_render = hidden[o.name]
    return [os.path.join(out_dir, name + "_wire.jpg"), os.path.join(out_dir, name + "_zebra.jpg")]


def sheet(rows, out_path, tile=(480, 360)):
    """Compose tiles (list of rows, each a list of image paths) into one JPEG."""
    import numpy as np
    W, H = tile
    nrow, ncol = len(rows), max(len(r) for r in rows)
    canvas = np.ones((nrow * H, ncol * W, 4), np.float32) * 0.12
    canvas[..., 3] = 1
    for r, row in enumerate(rows):
        for c, path in enumerate(row):
            img = bpy.data.images.load(path)
            img.scale(W, H)
            px = np.empty(W * H * 4, np.float32)
            img.pixels.foreach_get(px)
            px = px.reshape(H, W, 4)
            y0 = (nrow - 1 - r) * H   # images are stored bottom-up
            canvas[y0:y0 + H, c * W:(c + 1) * W] = px
            bpy.data.images.remove(img)
    out = bpy.data.images.new("proof_sheet", ncol * W, nrow * H, alpha=False)
    out.pixels.foreach_set(canvas.ravel())
    out.filepath_raw = out_path
    out.file_format = "JPEG"
    sc = bpy.context.scene
    sc.render.image_settings.file_format = "JPEG"; sc.render.image_settings.quality = 82
    out.save_render(out_path, scene=sc)
    bpy.data.images.remove(out)
    return out_path


if __name__ == "__main__" and "--" in sys.argv:
    a = sys.argv[sys.argv.index("--") + 1:]
    ob = bpy.data.objects[a[0]]
    view, lev = (1, -1, 0.6), 3
    if "--view" in a:
        view = tuple(float(x) for x in a[a.index("--view") + 1].split(","))
    if "--levels" in a:
        lev = int(a[a.index("--levels") + 1])
    print("PROOF", render(ob, a[1], ob.name, view=view, levels=lev, label=ob.name))
