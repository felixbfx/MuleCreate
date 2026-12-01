"""Shadow: the shadow map of meshes, surfaces and lines (lines cast shadows as ribbons).
(Part of the renderer: sketch_machine/renderer.py assembles Renderer from these mixins.)"""
import moderngl
import numpy as np

from .. import counters
from .common import TRANSFORM_LIB


SHADOW_SIZE = 4096  # resolution of the shadow map


SHADOW_BIAS = 0.0015  # bias against self-shadowing (depth 0..1 over the scene)


SHADOW_LINE_PX = 2.0  # lines cast shadows at this width (pixels of the shadow map)


SHADOW_UNIT = 5  # texture unit of the shadow map


# Lines cast shadows as ribbons, laid by the geometry shader from the stroke buffers (render/strokes.py): per segment a
# ribbon across the sun at the stroke width (min. min_w), extended by half the width at both ends (no gaps at kinks) -
# thick strokes cast thick shadows. The ribbon lies half the width behind the line (away from the sun, like the back of
# a tube): this way a thick stroke does not shadow itself.
SHADOW_LINE_VS = """
#version 330
""" + TRANSFORM_LIB + """
in vec3 in_pos;
in float in_lage;
in float in_width;
out vec3 g_pos;
out float g_width;
void main() {
    int row = int(in_lage + 0.5);
    g_pos = row > 0 ? lage_point(row, in_pos) : in_pos;
    g_width = row > 0 ? in_width * lage_size(row) : in_width;
}
"""


SHADOW_LINE_GS = """
#version 330
layout(lines_adjacency) in;
layout(triangle_strip, max_vertices = 4) out;
uniform mat4 svp;
uniform vec3 sun;     // direction to the sun (unit)
uniform float min_w;  // minimum width (a few texels of the map)
uniform vec3 across;  // across the ribbon where the segment points at the sun
in vec3 g_pos[];
in float g_width[];
void main() {
    if (g_width[1] < 0.0) return;  // unused segment of a region
    float ha = max(g_width[1], min_w) * 0.5, hb = max(g_width[2], min_w) * 0.5;
    vec3 a = g_pos[1] - sun * ha, b = g_pos[2] - sun * hb;
    vec3 t = b - a;
    t /= max(length(t), 1e-12);
    a -= t * ha;
    b += t * hb;
    vec3 side = cross(t, sun);
    float ls = length(side);
    side = ls > 1e-9 ? side / max(ls, 1e-12) : across;
    vec3 sa = side * ha, sb = side * hb;
    gl_Position = svp * vec4(a + sa, 1.0); EmitVertex();
    gl_Position = svp * vec4(b + sb, 1.0); EmitVertex();
    gl_Position = svp * vec4(a - sa, 1.0); EmitVertex();
    gl_Position = svp * vec4(b - sb, 1.0); EmitVertex();
    EndPrimitive();
}
"""


SHADOW_LINE_FS = """
#version 330
void main() {
}
"""


class ShadowMixin:
    def _update_shadow(self, strokes, meshes):
        """Re-render the sun's shadow map if sun, strokes, surfaces or meshes have changed:
        depth from the sun's view (orthographic over the whole scene)."""
        light = self.light
        if not light or not light.get("shadow"):
            return
        if self.shadow_hold and self._shadow is not None:
            return  # in a gizmo drag: the shadows from the start of the drag stay, exact again after release
        mesh_key = tuple((m.geo, m.xform.tobytes(), getattr(m, "vis_rev", 0)) for m, _ in meshes)  # identity (update_pick)
        key = (tuple(np.round(light["dir"], 5)), self._stroke_geo_rev, mesh_key, self._surface_geo_rev, self._transform_rev)
        if key == self._shadow_key and self._shadow is not None:
            return
        self._shadow_key = key
        ctx = self.ctx
        # extent of the scene: per object the box of its strokes in the world, the same as long as its entries and its
        # Transform are the same
        je = strokes.je
        boxes, self._shadow_box = self._shadow_box, {}
        per = self.__dict__.setdefault("_shadow_entry_box", {})  # key -> {id(entry): (entry, transform, low, high)}
        parts = []
        for key, (lines, paint) in je.items():
            m = self._transform_matrix(key)
            hit = boxes.get(key)
            if hit is None or hit[0] is not lines or hit[1] is not paint or hit[2] is not m:
                # per entry its box, remembered while entry and transform are the same: an object of which a few
                # strokes are new (the eraser cut them) only looks at these (before: at all its points)
                before, now, lo, hi = per.get(key, {}), {}, [], []
                for s in lines + paint:
                    if not len(s[0]):
                        continue
                    b = before.get(id(s))
                    if b is None or b[0] is not s or b[1] is not m:
                        p = self._world_points(s)
                        b = (s, m, p.min(axis=0), p.max(axis=0))
                    now[id(s)] = b
                    lo.append(b[2])
                    hi.append(b[3])
                per[key] = now
                hit = (lines, paint, m, np.array([np.min(lo, axis=0), np.max(hi, axis=0)]) if lo else None)
            self._shadow_box[key] = hit
            if hit[3] is not None:
                parts.append(hit[3])
        for key in [k for k in per if k not in je]:
            del per[key]
        for m, _ in meshes:
            parts.append(meshes_mod._box_corners(m)[:, :3])
        for s in self._surfaces:
            parts.append(np.array([s["lo"], s["hi"]]))
        if not parts:
            return
        allp = np.vstack(parts)
        lo, hi = allp.min(axis=0), allp.max(axis=0)
        center, radius = (lo + hi) / 2, max(float(np.linalg.norm(hi - lo)) / 2, 1e-3) * 1.05
        d = np.asarray(light["dir"], float)
        d /= np.linalg.norm(d)
        eye = center + d * radius * 2
        up = np.array([0.0, 1.0, 0.0]) if abs(d[1]) < 0.95 else np.array([0.0, 0.0, 1.0])
        f = -d
        r = np.cross(f, up)
        r /= np.linalg.norm(r)
        u = np.cross(r, f)
        view = np.eye(4)
        view[0, :3], view[1, :3], view[2, :3] = r, u, -f
        view[:3, 3] = -view[:3, :3] @ eye
        near, far = radius * 0.5, radius * 3.5
        proj = np.eye(4)
        proj[0, 0] = proj[1, 1] = 1.0 / radius
        proj[2, 2] = -2.0 / (far - near)
        proj[2, 3] = -(far + near) / (far - near)
        self._shadow_vp = proj @ view
        self._shadow_bias = SHADOW_BIAS
        self._shadow_lift = radius * 0.004  # lines: check this far toward the sun
        self._shadow_texel = 2.0 * radius / SHADOW_SIZE  # world size of a texel of the shadow map
        if self._shadow is None:
            tex = ctx.depth_texture((SHADOW_SIZE, SHADOW_SIZE))
            tex.compare_func = ""
            tex.repeat_x = tex.repeat_y = False
            self._shadow = (ctx.framebuffer(depth_attachment=tex), tex, SHADOW_SIZE)
        fbo = self._shadow[0]
        fbo.use()
        ctx.viewport = (0, 0, SHADOW_SIZE, SHADOW_SIZE)
        fbo.clear(depth=1.0)
        ctx.enable_only(moderngl.DEPTH_TEST)
        svp = common_mod._mat_bytes(self._shadow_vp)
        # lines as ribbons at their stroke width (across the sun), at least SHADOW_LINE_PX texels wide - from the stroke
        # buffers of the lines (geometry shader): a write of widths or points casts its shadow without building anything
        job = self._lines.job()
        if job is not None:
            prog = self.shadow_line_prog
            prog["svp"].write(svp)
            prog["sun"].value = tuple(float(x) for x in d)
            prog["min_w"].value = self._shadow_texel * SHADOW_LINE_PX
            prog["across"].value = tuple(float(x) for x in r)
            self._transform_uniforms(prog)
            bufs, f_idx, c_idx, _, _ = job
            bufs.shadow().render(moderngl.LINES_ADJACENCY, vertices=c_idx, first=f_idx)
        # surfaces
        if self._surfaces:
            prog = self.shadow_surf_prog
            prog["vp"].write(svp)
            prog["bias"].value = 0.0
            vao = self._surface_vao(prog)
            vao.render(moderngl.TRIANGLES, vertices=self._surface_corners())
            counters.C["zeichenaufrufe"] += 1
        # Meshes
        prog = self.pick_prog
        for i, (mesh, _) in enumerate(meshes):
            if isinstance(mesh, meshes_mod._MeshBlock):
                self._draw_block(mesh, "pick", self._shadow_vp)
                continue
            if mesh.geo.triangle_count == 0:
                continue
            prog["mvp"].write(common_mod._mat_bytes(self._shadow_vp @ mesh.xform))
            prog["model"].write(common_mod._mat_bytes(mesh.xform))
            prog["mesh_index"].value = float(i + 1)
            self._mesh_buffers(mesh.geo).pick.render(moderngl.TRIANGLES)


# sibling modules used at call time (imported last: they import names from this module)
from . import common as common_mod  # noqa: E402
from . import meshes as meshes_mod  # noqa: E402
