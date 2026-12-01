"""Shadow: the shadow map of meshes, surfaces and lines (lines cast shadows as ribbons).
(Part of the renderer: sketch_machine/renderer.py assembles Renderer from these mixins.)"""
import moderngl
import numpy as np

from .. import counters


SHADOW_SIZE = 4096  # resolution of the shadow map


SHADOW_BIAS = 0.0015  # bias against self-shadowing (depth 0..1 over the scene)


SHADOW_LINE_PX = 2.0  # lines cast shadows at this width (pixels of the shadow map)


SHADOW_UNIT = 5  # texture unit of the shadow map


SHADOW_LINE_VS = """
#version 330
uniform mat4 svp;
in vec3 in_pos;
void main() {
    gl_Position = svp * vec4(in_pos, 1.0);
}
"""


SHADOW_LINE_FS = """
#version 330
void main() {
}
"""


def shadow_ribbons(lines, sun, min_w, r):
    """Triangles of the lines for the shadow map: per segment a ribbon across the sun at the stroke width (min. min_w),
    extended by half the width at both ends (no gaps at kinks) - thick strokes cast thick shadows.
    The ribbon lies half the width behind the line (away from the sun, like the back of a tube): this way
    a thick stroke does not shadow itself. lines: [(points, widths)] - per point or one number."""
    # all lines in one go (before, one by one per line: harbor scene 12.11., 9,000 strokes, ~0.5 s per change with light)
    sun = np.asarray(sun, float)
    lines = [(np.asarray(pts, float), w) for pts, w in lines if len(pts) >= 2]
    if not lines:
        return np.zeros((0, 3), "f4")
    counts = np.array([len(pts) for pts, _ in lines])
    pts = np.concatenate([pts for pts, _ in lines])
    hw = np.concatenate([np.broadcast_to(np.asarray(w, float), (len(p),)) for p, w in lines])
    hw = np.maximum(hw, min_w) * 0.5
    pts = pts - sun * hw[:, None]
    seg = np.ones(len(pts) - 1, bool)
    seg[np.cumsum(counts)[:-1] - 1] = False  # no segment between two lines
    i = np.flatnonzero(seg)
    a, b, ha, hb = pts[i], pts[i + 1], hw[i, None], hw[i + 1, None]
    t = b - a
    lt = np.linalg.norm(t, axis=1, keepdims=True)
    t = t / np.maximum(lt, 1e-12)
    a, b = a - t * ha, b + t * hb
    side = np.cross(t, sun)
    ln = np.linalg.norm(side, axis=1, keepdims=True)
    side = np.where(ln > 1e-9, side / np.maximum(ln, 1e-12), r)
    sa, sb = side * ha, side * hb
    q = [a - sa, a + sa, b + sb, b - sb]
    return np.stack([q[0], q[1], q[2], q[0], q[2], q[3]], axis=1).reshape(-1, 3).astype("f4")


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
        parts = []
        for key, (lines, paint) in je.items():
            m = self._transform_matrix(key)
            hit = boxes.get(key)
            if hit is None or hit[0] is not lines or hit[1] is not paint or hit[2] is not m:
                pts = [self._world_points(s) for s in lines + paint if len(s[0])]
                hit = (lines, paint, m, np.array([np.min([p.min(axis=0) for p in pts], axis=0),
                                                  np.max([p.max(axis=0) for p in pts], axis=0)]) if pts else None)
            self._shadow_box[key] = hit
            if hit[3] is not None:
                parts.append(hit[3])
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
        # lines as ribbons at their stroke width (across the sun), at least SHADOW_LINE_PX texels wide
        # (the map is drawn from the sun: its ribbons are built in the world, once per change - not during a drag)
        size = lambda s: 1.0 if len(s) <= 6 or self._transform_matrix(s[6]) is None else \
            float(self._transform_data[self._transform_row(s[6]), 3, 0])
        # per object (the key its entries stand relative to): its ribbons of last time apply as long as its entries
        # carry the same arrays and its transform, the sun and the width of a texel are the same - a write into one object
        # builds the ribbons of this object, an object moved those of this object
        how = (tuple(d), self._shadow_texel * SHADOW_LINE_PX, tuple(r))
        remembered, self._shadow_groups = getattr(self, "_shadow_groups", {}), {}
        chunk_parts = []
        for key, (lines, _paint) in je.items():
            m = self._transform_matrix(key)
            hit = remembered.get(key)
            if not (hit is not None and hit[0] == how and hit[1] is m and hit[2] is lines):
                counters.C["schatten_objekte"] += 1
                ents = [e for e in lines if len(e[0]) >= 2]
                g = size(ents[0]) if ents else 1.0
                hit = (how, m, lines, shadow_ribbons(
                    [(self._world_points(e), e[1] if g == 1.0 else np.asarray(e[1], float) * g) for e in ents], d, how[1], r))
            self._shadow_groups[key] = hit
            if len(hit[3]):
                chunk_parts.append(hit[3])
        if chunk_parts:
            data = np.concatenate(chunk_parts) if len(chunk_parts) > 1 else chunk_parts[0]
            if self._shadow_lines is None or data.nbytes > self._shadow_lines[0].size:
                if self._shadow_lines is not None:
                    self._shadow_lines[1].release()
                    self._shadow_lines[0].release()
                vbo = ctx.buffer(reserve=max(data.nbytes * 2, 1 << 14), dynamic=True)
                self._shadow_lines = (vbo, ctx.vertex_array(self.shadow_line_prog, [(vbo, "3f", "in_pos")]))
            self._shadow_lines[0].write(data)
            self.shadow_line_prog["svp"].write(svp)
            self._shadow_lines[1].render(moderngl.TRIANGLES, vertices=len(data))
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
