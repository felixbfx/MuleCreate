"""Occlusion and picking: the coverage map (what hides what), X-Ray, GPU picking and point visibility.
(Part of the renderer: sketch_machine/renderer.py assembles Renderer from these mixins.)"""
import moderngl
import numpy as np

from .. import counters
from .common import OCCL_LIB, OCCL_VIEW, PLACED_LIB, SURF_DATA


# Coverage map: per pixel the frontmost covering layer (surfaces, meshes). Drawing aids and
# strokes compare their distance to the camera against it (world units, the same at every zoom level). Tolerance perpendicular
# to the surface in surfel radii: (own surface - e.g. drawn on it or outline line, membership unknown -
# planes, free mode, foreign surface)
OCCL_TOL = (0.5, 0.3, 0.02)


OCCL_MIN_COVER = 0.0  # without minimum opacity: what lies behind shines through according to the opacity of the layer


OCCL_ACC_UNIT = 7  # texture unit of the opacity of the frontmost layer


MESH_OCCL_RADIUS = 1e-6  # meshes in the coverage map: "radius" in world units - practically none, the pixels count


SURFACE_OCCL_RADIUS = 0.02  # surfaces in the coverage map: "radius" as a fraction of their diagonal (tolerance on them)


OCCL_UNIT = 6  # texture unit of the coverage map


XRAY_BEHIND = 0.4  # X-Ray: what is hidden at this fraction of the opacity of the front layer


PICK_VS = """
#version 330
uniform mat4 mvp;
uniform mat4 model;
in vec3 in_pos;
out vec3 v_world;
""" + PLACED_LIB + """
void main() {
    vec4 p = placed(in_pos);
    v_world = (model * p).xyz;
    gl_Position = mvp * p;
}
"""


# visibility of individual points (point symbols in edit): one pixel of a row per point, there the same occlusion rule
# as for strokes (coverage map, 3x3 neighborhood) - only this row is read
POINT_VIS_VS = """
#version 330
uniform float count;
uniform mat4 vp;
uniform vec2 size;
in vec3 in_pos;
flat out ivec2 v_xy;
flat out int v_front;
out vec3 v_p;
void main() {
    vec4 c = vp * vec4(in_pos, 1.0);
    v_front = c.w > 0.0 ? 1 : 0;
    vec2 ndc = c.xy / max(abs(c.w), 1e-12);
    v_xy = ivec2(floor((ndc * 0.5 + 0.5) * size));
    v_p = in_pos;
    gl_PointSize = 1.0;
    gl_Position = vec4((float(gl_VertexID) + 0.5) / count * 2.0 - 1.0, 0.0, 0.0, 1.0);  // pixel k of the row
}
"""


POINT_VIS_FS = """
#version 330
""" + OCCL_VIEW + OCCL_LIB + """
flat in ivec2 v_xy;
flat in int v_front;
in vec3 v_p;
out float f_vis;
void main() {
    if (occl_on < 0.5 || v_front == 0) { f_vis = 1.0; return; }
    ivec2 size = textureSize(occl_map, 0);
    float v = 0.0;
    for (int i = -1; i <= 1; i++)
        for (int j = -1; j <= 1; j++)
            v = max(v, cover_at(v_p, vec4(-1.0), clamp(v_xy + ivec2(i, j), ivec2(0), size - 1)));
    f_vis = v;
}
"""


PICK_FS = """
#version 330
uniform float mesh_index;
in vec3 v_world;
layout(location = 0) out vec4 f_out;
layout(location = 1) out float f_prim;  // number of the triangle hit (exact intersection only with this one)
void main() {
    f_out = vec4(v_world, mesh_index);
    f_prim = float(gl_PrimitiveID);
}
"""


OCCL_ACC_MESH_FS = """
#version 330
""" + OCCL_VIEW + OCCL_LIB + """
uniform vec4 owner;
uniform float acc_value;  // -log(1 - opacity): meshes full (20), surfaces according to their slider
in vec3 v_world;
out float f_acc;
void main() {
    if (!front_here(v_world, owner)) discard;
    f_acc = acc_value;
}
"""


OCCL_MESH_FS = """
#version 330
""" + OCCL_VIEW + """
uniform float radius;
uniform float mesh_id;
const float OCCL_MIN_PX = 3.0;  // tolerance at least this many pixels
in vec3 v_world;
out vec4 f_cover;
void main() {
    vec3 n = normalize(cross(dFdx(v_world), dFdy(v_world)));
    vec3 view = ortho > 0.5 ? view_back : normalize(eye - v_world);
    float d = ortho > 0.5 ? dot(eye - v_world, view_back) : length(v_world - eye);
    // Tolerance at least a few pixels (in world units here): otherwise a small or distant surface covers itself
    // in the 3x3 neighbourhood and vanishes when zooming out
    float px = length(fwidth(v_world));
    f_cover = vec4(d, abs(dot(n, view)), max(radius, OCCL_MIN_PX * px), mesh_id);
}
"""


# the same passes for surfaces: radius, id and opacity per surface from the surface table
OCCL_SURF_FS = OCCL_MESH_FS.replace("uniform float radius;\nuniform float mesh_id;\n", SURF_DATA + "flat in int v_slot;\n") \
    .replace("void main() {\n", "void main() {\n    float radius = surf(v_slot, 6).x;\n    float mesh_id = surf(v_slot, 5).z;\n")


OCCL_ACC_SURF_FS = OCCL_ACC_MESH_FS.replace("uniform vec4 owner;\nuniform float acc_value;", SURF_DATA + "flat in int v_slot;") \
    .replace("void main() {\n", "void main() {\n    vec4 owner = vec4(surf(v_slot, 5).z, -1.0, -1.0, -1.0);\n"
             "    float acc_value = surf(v_slot, 6).y;\n")


assert "v_slot" in OCCL_SURF_FS and "acc_value = surf" in OCCL_ACC_SURF_FS


class OcclusionMixin:
    def _occl_uniforms(self, prog, owner=None, under=None):
        """Coverage map to a program: owner = surface id (drawing aids), under = opacity on a surface. (Also the haze: every
        program that draws visible colour comes through here or _light_uniforms.)"""
        self._fog_uniforms(prog)
        if "occl_on" not in prog:
            return
        prog["occl_on"].value = 1.0 if self._occl_on else 0.0
        if "xray_behind" in prog:  # not in the opacity pass (front_here)
            prog["xray_behind"].value = self._xray_behind
        prog["occl_tol"].value = OCCL_TOL
        if "aid_pass" in prog:
            prog["aid_pass"].value = self._aid_pass
        if "occl_min" in prog:
            prog["occl_min"].value = OCCL_MIN_COVER if self._occl_dense_on else 0.0
        eye, back, ortho = self._view
        for name, value in (("eye", tuple(float(x) for x in eye)), ("view_back", tuple(float(x) for x in back)),
                            ("ortho", 1.0 if ortho else 0.0)):
            if name in prog:
                prog[name].value = value
        if self._occl_on:
            self._occl[1].use(location=OCCL_UNIT)
            prog["occl_map"].value = OCCL_UNIT
            if "occl_acc" in prog:
                # while the opacity is being created, its texture is the target - then bind a different one (not read)
                (self._occl[4] if self._occl_dense_on else self._occl[1]).use(location=OCCL_ACC_UNIT)
                prog["occl_acc"].value = OCCL_ACC_UNIT
        self._occl_owner(prog, owner, under)

    @staticmethod
    def _occl_owner(prog, owner=None, under=None):
        """Per drawing aid: its id and the opacity on a surface (the rest stays set by the pass)."""
        if owner is not None and "owner" in prog:
            prog["owner"].value = (float(owner), -1.0, -1.0, -1.0)
        if under is not None and "under" in prog:
            prog["under"].value = float(under)

    def _update_occlusion(self, vp, size, meshes=(), focal=1.0, surfaces=()):
        """Coverage map: per pixel the frontmost covering layer - surfaces and meshes - with distance to the camera
        (world units), |cos| between view and normal, radius (tolerance) and surface id. Surfaces, drawing aids
        and strokes compare themselves against it (cover() in OCCL_LIB): what belongs to the frontmost surface or lies in front of it
        is drawn, everything clearly behind it is not (X-Ray: softly) - independent of order and zoom level.
        Made anew only when something it depends on has changed (_occl_frame_key): a repaint with still camera and the
        same scene (hover, outliner, overlay) keeps the map of the last frame."""
        meshes = [(m, t) for m, t in meshes if meshes_mod.drawn(m.geo)]
        surfaces = [s for s in surfaces if s["count"] and s.get("occlude", True)]  # helper surfaces hide nothing
        if not meshes and not surfaces:
            self._occl_on, self._occl_key = False, None
            return
        key = self._occl_frame_key(vp, size, meshes, surfaces)
        old = self._occl_key
        if old is not None and self._occl is not None and self._occl[2] == size and len(old[0]) == len(key[0]) \
                and all(a is b for a, b in zip(old[0], key[0])) and old[1] == key[1]:
            self._occl_on, self._occl_dense_on = True, True
            return
        self._occl_key = None  # (until the map is complete)
        self._occl_on = False
        counters.C["verdeckung_neu"] += 1
        ctx = self.ctx
        if self._occl is None or self._occl[2] != size:
            if self._occl is not None:
                for res in self._occl[:2] + self._occl[3:]:
                    res.release()
            tex = ctx.texture(size, 4, dtype="f4")
            tex.filter = (moderngl.NEAREST, moderngl.NEAREST)
            depth = ctx.depth_renderbuffer(size)
            acc = ctx.texture(size, 1, dtype="f4")
            acc.filter = (moderngl.NEAREST, moderngl.NEAREST)
            self._occl = (ctx.framebuffer(color_attachments=[tex], depth_attachment=depth), tex, size, depth, acc,
                          ctx.framebuffer(color_attachments=[acc]))
        fbo = self._occl[0]
        fbo.use()
        ctx.viewport = (0, 0, size[0], size[1])
        fbo.clear(1e30, 1.0, 0.0, -1.0, depth=1.0)
        ctx.enable_only(moderngl.DEPTH_TEST)
        self._depth_mask(True)
        ctx.depth_func = "<"
        eye, back, ortho = self._view
        view = (tuple(float(x) for x in eye), tuple(float(x) for x in back), 1.0 if ortho else 0.0)
        if meshes:
            prog = self.occl_mesh_prog
            prog["eye"].value, prog["view_back"].value, prog["ortho"].value = view
            for mesh, _ in meshes:
                if isinstance(mesh, meshes_mod._MeshBlock):
                    self._draw_block(mesh, "occl", vp)
                    continue
                prog["mvp"].write(common_mod._mat_bytes(vp @ mesh.xform))
                prog["model"].write(common_mod._mat_bytes(mesh.xform))
                # tolerance only in pixels (OCCL_MIN_PX in the shader), not by mesh size: otherwise with a
                # large mesh (a whole airplane) a small sketch behind it would shine through far
                prog["radius"].value = MESH_OCCL_RADIUS
                prog["mesh_id"].value = float(mesh.id)
                self._render_mesh("occl", prog, mesh.geo)
        if surfaces:  # surfaces cover like meshes (lines on them belong to them: tolerance via their id)
            prog = self.occl_surf_prog
            prog["vp"].write(common_mod._mat_bytes(vp))
            prog["bias"].value = 0.0
            prog["eye"].value, prog["view_back"].value, prog["ortho"].value = view
            vao = self._surface_vao(prog)
            prog["occluders_only"].value = 1  # (helper surfaces drop out in the shader; radius and id from the table)
            vao.render(moderngl.TRIANGLES, vertices=self._surface_corners())
            counters.C["zeichenaufrufe"] += 1
        self._occl_on = True
        # opacity of the frontmost layer per pixel: many thin surfels on top of each other cover together
        acc_fbo = self._occl[5]
        acc_fbo.use()
        acc_fbo.clear(0.0, 0.0, 0.0, 0.0)
        ctx.enable_only(moderngl.BLEND)
        ctx.blend_func = moderngl.ONE, moderngl.ONE
        self._occl_dense_on = False
        if meshes:
            prog = self.occl_acc_mesh_prog
            self._occl_uniforms(prog)  # once per pass, per mesh only its id (hundreds with USD hierarchies)
            prog["acc_value"].value = 20.0
            for mesh, _ in meshes:
                if isinstance(mesh, meshes_mod._MeshBlock):
                    self._draw_block(mesh, "occl_acc", vp)
                    continue
                self._occl_owner(prog, owner=mesh.id)
                prog["mvp"].write(common_mod._mat_bytes(vp @ mesh.xform))
                prog["model"].write(common_mod._mat_bytes(mesh.xform))
                self._render_mesh("occl_acc", prog, mesh.geo)
        if surfaces:
            prog = self.occl_acc_surf_prog
            prog["vp"].write(common_mod._mat_bytes(vp))
            prog["bias"].value = 0.0
            vao = self._surface_vao(prog)
            self._occl_uniforms(prog)
            prog["occluders_only"].value = 1
            vao.render(moderngl.TRIANGLES, vertices=self._surface_corners())
            counters.C["zeichenaufrufe"] += 1
        self._occl_dense_on = True
        self._occl_key = key

    def _occl_frame_key(self, vp, size, meshes, surfaces):
        """What the coverage map is made of -> (objects compared by identity, values compared by value). Meshes: the
        geometry (with its scatter) by identity, matrix and id by value - the block by identity with its vis_rev
        (visibility and placement of its parts). Surfaces: their buffer, slot numbers and table by identity (each is
        a new object when written), shape and transform table by their revisions. The tint of a mesh, light, haze and
        X-Ray do not go into the map (X-Ray only through the mesh list: the renderer passes the meshes only when they
        cover)."""
        eye, back, ortho = self._view
        refs, vals = [], [size, np.asarray(vp, "f8").tobytes(), np.asarray(eye, "f8").tobytes(),
                          np.asarray(back, "f8").tobytes(), bool(ortho)]
        for m, _t in meshes:
            if isinstance(m, meshes_mod._MeshBlock):
                refs.append(m)
                vals.append(m.vis_rev)
            else:
                refs.append(m.geo)
                vals.append((np.asarray(m.xform, "f8").tobytes(), float(m.id)))
        if surfaces:
            refs += [self._surface_buf, self._slot_buf, self._surf_table, self._transform_tex]
            vals += [self._surface_geo_rev, self._transform_rev, self._surface_end]
        return refs, tuple(vals)

    # --- Picking ---
    def update_pick(self, size, cam, proj, meshes):
        """Re-render the position buffer if camera, size or meshes have changed."""
        # the geometries themselves (comparison by identity), not their id: a freed id can get a new shape
        key = (size, cam.eye.tobytes(), cam.rot.tobytes(), np.asarray(proj).tobytes(),
               tuple((m.geo, m.xform.tobytes()) for m in meshes))
        if key == self._pick_key:
            return
        ctx = self.ctx
        if self._pick_size != size:
            if self._pick_fbo is not None:
                for att in self._pick_fbo.color_attachments:
                    att.release()
                self._pick_fbo.depth_attachment.release()
                self._pick_fbo.release()
            color = ctx.texture(size, 4, dtype="f4")
            prim = ctx.texture(size, 1, dtype="f4")  # triangle number per pixel
            self._pick_fbo = ctx.framebuffer([color, prim], ctx.depth_renderbuffer(size))
            self._pick_size = size
        self._pick_fbo.use()
        ctx.viewport = (0, 0, *size)
        ctx.scissor = None
        self._pick_fbo.clear(0, 0, 0, 0, depth=1.0)
        ctx.enable_only(moderngl.DEPTH_TEST)
        vp = proj @ common_mod.view_matrix(cam)
        prog = self.pick_prog
        block, in_block = self._block, set()
        if block is not None and len(meshes) >= meshes_mod.BLOCK_MIN:  # meshes in the block: one pass, number from the table
            rows = block.rows()
            rows[:, 2, 0] = 0.0
            for i, mesh in enumerate(meshes):
                k = block.current(mesh) if mesh.original else None
                if k is not None:
                    rows[k, 2, 0] = float(i + 1)
                    in_block.add(i)
            if in_block:
                self._draw_block(block, "pick", vp, vis_col=2)
        for i, mesh in enumerate(meshes):
            if i in in_block or not meshes_mod.drawn(mesh.geo):
                continue
            prog["mvp"].write(common_mod._mat_bytes(vp @ mesh.xform))
            prog["model"].write(common_mod._mat_bytes(mesh.xform))
            prog["mesh_index"].value = float(i + 1)
            self._render_mesh("pick", prog, mesh.geo)
        ctx.enable_only(moderngl.NOTHING)
        self._pick_meshes = list(meshes)
        self._pick_key = key

    def read_pick(self, x, y, w=1, h=1):
        """Rectangle from (x, y) bottom left in physical pixels -> (array (h, w, 4), x0, y0).
        Per pixel xyz of the surface and mesh number (0 = nothing hit). Clipped at the border."""
        if self._pick_fbo is None:
            return np.zeros((1, 1, 4), dtype="f4"), x, y
        pw, ph = self._pick_size
        x0, y0 = max(0, min(pw - 1, x)), max(0, min(ph - 1, y))
        w, h = max(1, min(w, pw - x0)), max(1, min(h, ph - y0))
        data = self._pick_fbo.read(viewport=(x0, y0, w, h), components=4, dtype="f4")
        return np.frombuffer(data, dtype="f4").reshape(h, w, 4), x0, y0

    def points_visible(self, points):
        """(N,) bool: which points in the last frame are not hidden by a surface (coverage map, like with the
        strokes). Call right after render() (same context); binds its own target - afterwards bind the image again.
        Without a coverage map: all visible."""
        pts = np.ascontiguousarray(points, dtype="f4").reshape(-1, 3)
        n = len(pts)
        if not n or not getattr(self, "_occl_on", False):
            return np.ones(n, bool)
        ctx = self.ctx
        if getattr(self, "_vis", None) is None:
            self._vis = [ctx.program(vertex_shader=POINT_VIS_VS, fragment_shader=POINT_VIS_FS), None, None, None, 0]
        g = self._vis
        if n > g[4]:
            for res in g[1:4]:
                if res is not None:
                    res.release()
            cap = max(n, 512) * 2
            g[1] = ctx.buffer(reserve=cap * 12, dynamic=True)
            g[2] = ctx.vertex_array(g[0], [(g[1], "3f", "in_pos")])
            g[3] = ctx.framebuffer([ctx.texture((cap, 1), 1, dtype="f4")])
            g[4] = cap
        g[1].write(pts)
        g[3].use()
        ctx.viewport = (0, 0, n, 1)
        ctx.enable_only(moderngl.PROGRAM_POINT_SIZE)
        prog = g[0]
        prog["count"].value = float(n)
        prog["vp"].write(common_mod._mat_bytes(self._frame_vp))
        prog["size"].value = tuple(float(x) for x in self._frame_size)
        self._occl_uniforms(prog)
        g[2].render(moderngl.POINTS, vertices=n)
        ctx.enable_only(moderngl.NOTHING)
        vals = np.frombuffer(g[3].read(viewport=(0, 0, n, 1), components=1, dtype="f4"), dtype="f4")
        return vals > 0.5

    def id_map(self):
        """(h, w) float: per pixel of the last frame the id of the frontmost mesh or surface (copies under
        generators: their display id), -1 = nothing - color ID of the brief. All meshes cover, also semi-transparent ones;
        helper surfaces do not. Row 0 = bottom. Call right after render() (same context); rebuilds the coverage map
        - afterwards bind the image again."""
        w, h = self._frame_size
        self._update_occlusion(self._frame_vp, (w, h), getattr(self, "_frame_meshes", ()), 1.0, self._surfaces)
        if not self._occl_on:
            return np.full((h, w), -1.0, dtype="f4")
        return np.frombuffer(self._occl[1].read(), dtype="f4").reshape(h, w, 4)[..., 3].copy()

    def pick_mesh(self, index):
        return self._pick_meshes[index - 1] if 0 < index <= len(self._pick_meshes) else None


# sibling modules used at call time (imported last: they import names from this module)
from . import common as common_mod  # noqa: E402
from . import meshes as meshes_mod  # noqa: E402
