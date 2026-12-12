"""Outlines around whole meshes (live review: the state of a part as a colored outline, the part keeps its own colors).
(Part of the renderer: sketch_machine/renderer.py assembles Renderer from these mixins.)

Drawn from the coverage map of the frame (occlusion.py: per pixel the id of the frontmost mesh): a pixel OF the part
near a pixel of something else gets the color – so the outline follows what is visible of the part, on its own inner
edge, and only where it stands in front of what is next to it (a tree on a red terrain gets no red rim, on it or around
it)."""
import moderngl
import numpy as np

OUTLINE_MAX = 32  # parts with an outline at the same time (more: the strongest)
OUTLINE_PX = 2.5  # width of the outline (logical pixels)

OUTLINE_PASS_VS = """
#version 330
in vec2 in_pos;
void main() { gl_Position = vec4(in_pos, 0.0, 1.0); }
"""

OUTLINE_PASS_FS = """
#version 330
uniform sampler2D occl_map;  // .r: distance to the camera, .a: id of the frontmost mesh or surface (-1: nothing)
uniform int count;
uniform vec4 ids[%MAX%];     // .x: mesh id
uniform vec4 cols[%MAX%];    // color and strength
uniform float radius;        // pixels
out vec4 f_color;
void main() {
    ivec2 c = ivec2(gl_FragCoord.xy);
    ivec2 size = textureSize(occl_map, 0);
    vec4 own = texelFetch(occl_map, c, 0);  // (distance to the camera, -, -, id)
    float here = own.a;
    int k = -1;  // the outline lies on the inner edge of the part: only its own pixels, never the neighbors' (Felix 10.12.)
    for (int i = 0; i < count; i++)
        if (here >= 0.0 && abs(here - ids[i].x) < 0.5) { k = i; break; }
    if (k < 0) discard;
    int r = int(ceil(radius));
    float best = 0.0;
    for (int i = -r; i <= r; i++)
        for (int j = -r; j <= r; j++) {
            float d = length(vec2(i, j));
            if (d > radius + 0.5) continue;
            vec4 o = texelFetch(occl_map, clamp(c + ivec2(i, j), ivec2(0), size - 1), 0);
            // an edge: something else behind it (or nothing) - what stands in FRONT of the part gets no rim on it
            if (abs(o.a - here) < 0.5 || o.r < own.r) continue;
            best = max(best, clamp(radius + 0.5 - d, 0.0, 1.0));
        }
    best *= cols[k].a;
    if (best <= 0.002) discard;
    f_color = vec4(cols[k].rgb, best);
}
""".replace("%MAX%", str(OUTLINE_MAX))


class PartOutlineMixin:
    outlines = {}  # {mesh id: (r, g, b, strength)} of this frame (the view sets it, like pictures)

    def _draw_part_outlines(self, min_px):
        """Outlines of the parts in self.outlines around what is visible of them (needs the coverage map)."""
        if not self.outlines or not self._occl_on:
            return
        prog = self.__dict__.get("_outline_pass")
        if prog is None:
            prog = self._outline_pass = self.ctx.program(vertex_shader=OUTLINE_PASS_VS, fragment_shader=OUTLINE_PASS_FS)
            quad = self.ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], "f4").tobytes())
            self._outline_vao = self.ctx.vertex_array(prog, [(quad, "2f", "in_pos")])
        items = sorted(self.outlines.items(), key=lambda kv: -kv[1][3])[:OUTLINE_MAX]
        ids = np.zeros((OUTLINE_MAX, 4), "f4")
        cols = np.zeros((OUTLINE_MAX, 4), "f4")
        for k, (oid, rgba) in enumerate(items):
            ids[k, 0] = float(oid)
            cols[k] = rgba
        prog["ids"].write(ids.tobytes())
        prog["cols"].write(cols.tobytes())
        prog["count"].value = len(items)
        prog["radius"].value = float(OUTLINE_PX * max(min_px, 1.0))
        self._occl[1].use(location=6)
        prog["occl_map"].value = 6
        ctx = self.ctx
        ctx.enable_only(moderngl.BLEND)
        ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        self._outline_vao.render(moderngl.TRIANGLE_STRIP)
