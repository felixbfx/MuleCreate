"""Imported meshes: per-mesh buffers, the mesh block (many meshes in one buffer), wireframe.
(Part of the renderer: sketch_machine/renderer.py assembles Renderer from these mixins.)"""
import time

import moderngl
import numpy as np

from .. import theme
from .. import counters
from .common import FOG_LIB, LOOK_LIB, PLACED_LIB, SHADOW_LIB
from .occlusion import OCCL_ACC_MESH_FS, OCCL_MESH_FS, PICK_FS


WIRE_DEPTH_BIAS = 2e-4  # wireframe on opaque meshes: depth offset toward the camera (fraction of the depth range)


MESH_VS = """
#version 330
uniform mat4 mvp;
uniform mat4 model;
in vec3 in_pos;
in vec3 in_color;
out vec3 v_world;
out vec3 v_color;
""" + PLACED_LIB + """
void main() {
    vec4 p = placed(in_pos);
    v_world = (model * p).xyz;
    v_color = in_color;
    gl_Position = mvp * p;
}
"""


MESH_FS = """
#version 330
uniform vec3 eye;
uniform vec4 tint;
uniform float alpha;
uniform float lift;  // shadow test point this far away from the surface (world units)
uniform float light_on;
uniform vec3 sun_dir;
uniform vec3 sun_col;
uniform vec3 sky_col;
uniform float away_dark;
uniform float shadow_dark;
uniform float mono;  // 1: colour view off - the mesh colour as its brightness only
in vec3 v_world;
in vec3 v_color;
out vec4 f_color;
""" + SHADOW_LIB + FOG_LIB + LOOK_LIB + """
void main() {
    // Surface normal from screen derivatives: no normals needed, flat shaded
    vec3 n = normalize(cross(dFdx(v_world), dFdy(v_world)));
    vec3 l = normalize(eye - v_world);
    if (dot(n, l) < 0.0) n = -n;  // the side that is seen
    vec3 base = mono > 0.5 ? vec3(dot(v_color, vec3(0.2126, 0.7152, 0.0722))) : v_color;
    vec3 c;
    if (light_on > 0.5 && look_real > 0.5) {
        // realistic look (look.py): linear sun + sky hemisphere + ground bounce, exposure, ACES
        float nl = dot(n, sun_dir);
        float sh = in_shadow(v_world + (nl >= 0.0 ? n : -n) * lift + sun_dir * lift);
        c = look_shade(base, n, max(nl, 0.0) * (1.0 - sh));
    } else if (light_on > 0.5) {
        // Light mode: sun, far side and shadow as with the surfaces
        float nl = dot(n, sun_dir);
        float k = band(smoothstep(-0.25, 0.9, nl));
        float sh = band(in_shadow(v_world + (nl >= 0.0 ? n : -n) * lift + sun_dir * lift));
        float lit = min(mix(1.0 - away_dark, 1.0, k), 1.0 - shadow_dark * sh);
        c = base * sun_and_sky(n, lit, sky_col) * mix(sky_col, sun_col, k * (1.0 - sh));
    } else {
        float d = band(dot(n, l));
        c = base * (0.72 + 0.28 * d);  // imported meshes: mid grey, flat shaded (pencil stays readable)
    }
    f_color = vec4(fogged(mix(c, tint.rgb, tint.a), v_world), alpha);
}
"""


WIRE_VS = """
#version 330
uniform mat4 mvp;
uniform mat4 model;
uniform float bias;  // share of the depth: edges lie slightly in front of their surface
in vec3 in_pos;
out vec3 v_world;
""" + PLACED_LIB + """
void main() {
    vec4 p = placed(in_pos);
    v_world = (model * p).xyz;
    gl_Position = mvp * p;
    gl_Position.z -= bias * gl_Position.w;
}
"""


WIRE_FS = """
#version 330
uniform vec4 color;  // wireframe of the meshes: edge colour with the opacity of the slider
in vec3 v_world;
out vec4 f_color;
""" + FOG_LIB + """
void main() {
    f_color = vec4(fogged(color.rgb, v_world), color.a);
}
"""


# --- Mesh block: all imported meshes in one buffer (points relative to their mesh), per point the number of its part ---
# Per part BLOCK_TEXELS texels in the block table: 0 tint (rgba) · 1 (id, drawn, -, -) · 2 (picking number, triangle
# start high, low, -) · 3, 4, 5 the rows of its placement (3x4 of the 4x4 matrix, local -> world). Highlighting,
# hiding and moving change only the table, never the buffer: a pure placement change costs the same for any triangle count.
BLOCK_UNIT = 11  # texture unit of the block table
BLOCK_TEXELS = 6


BLOCK_TAB = """
uniform sampler2D block_tab;
vec4 tab(int s, int j) { int k = s * %d + j; return texelFetch(block_tab, ivec2(k %% 1024, k / 1024), 0); }
""" % BLOCK_TEXELS


BLOCK_VS = """
#version 330
uniform mat4 mvp;
uniform int vis_col;  // 1: drawn (image, coverage, shadow) - 2: in this picking
in vec3 in_pos;
in vec3 in_color;
in float in_slot;
out vec3 v_world;
out vec3 v_color;
flat out int v_slot;
""" + BLOCK_TAB + """
void main() {
    v_slot = int(in_slot + 0.5);
    vec4 p = vec4(in_pos, 1.0);
    v_world = vec3(dot(tab(v_slot, 3), p), dot(tab(v_slot, 4), p), dot(tab(v_slot, 5), p));  // placement of the part
    v_color = in_color;
    bool shown = vis_col == 2 ? tab(v_slot, 2).x > 0.5 : tab(v_slot, 1).y > 0.5;
    gl_Position = shown ? mvp * vec4(v_world, 1.0) : vec4(2.0, 2.0, 2.0, 1.0);  // hidden: outside, discarded
}
"""


BLOCK_MESH_FS = MESH_FS.replace("uniform vec4 tint;\n", BLOCK_TAB + "flat in int v_slot;\n") \
    .replace("void main() {\n", "void main() {\n    vec4 tint = tab(v_slot, 0);\n", 1)


BLOCK_PICK_FS = PICK_FS.replace("uniform float mesh_index;\n", BLOCK_TAB + "flat in int v_slot;\n") \
    .replace("    f_out = vec4(v_world, mesh_index);\n    f_prim = float(gl_PrimitiveID);\n",
             "    vec4 t = tab(v_slot, 2);\n    f_out = vec4(v_world, t.x);\n"
             "    f_prim = float(gl_PrimitiveID - (int(t.y) * 65536 + int(t.z)));  // triangle in the own mesh\n")


BLOCK_OCCL_FS = OCCL_MESH_FS.replace("uniform float mesh_id;\n", BLOCK_TAB + "flat in int v_slot;\n") \
    .replace("void main() {\n", "void main() {\n    float mesh_id = tab(v_slot, 1).x;\n", 1)


BLOCK_OCCL_ACC_FS = OCCL_ACC_MESH_FS.replace("uniform vec4 owner;\n", BLOCK_TAB + "flat in int v_slot;\n") \
    .replace("void main() {\n", "void main() {\n    vec4 owner = vec4(tab(v_slot, 1).x, -1.0, -1.0, -1.0);\n", 1)


assert "tab(v_slot, 0)" in BLOCK_MESH_FS and "t.x" in BLOCK_PICK_FS and "tab(v_slot, 1).x" in BLOCK_OCCL_FS \
    and "vec4 owner = vec4(tab" in BLOCK_OCCL_ACC_FS


BLOCK_MIN = 64  # from this many imported meshes a block is drawn instead of one per mesh


BLOCK_REBUILD = 64  # this many meshes outside the block (new geometry) -> rebuild as soon as nothing is being dragged


def _mesh_data(ctx, geo):
    data = common_mod._SHARED_MESH_DATA.get(id(geo))
    if data is None or data[3] is not geo:
        data = common_mod._SHARED_MESH_DATA[id(geo)] = (ctx.buffer(geo.vertices.tobytes()), ctx.buffer(geo.colors.tobytes()),
                                             ctx.buffer(geo.faces.tobytes()), geo)
    return data


def _release_mesh_data(alive):
    for key in [k for k in common_mod._SHARED_MESH_DATA if k not in alive]:
        for res in common_mod._SHARED_MESH_DATA.pop(key)[:3]:
            res.release()


def drawn(geo):
    """Does an imported mesh show anything: solid triangles or a scatter."""
    return bool(geo.triangle_count) or getattr(geo, "scatter", None) is not None


class _MeshBuffers:
    def __init__(self, ctx, geo, shade_prog, pick_prog, occl_prog, occl_acc_prog):
        self.shade = self.pick = self.occl = self.occl_acc = None
        self._ctx, self._vbo, self._wire, self._edge_buf = ctx, None, None, None
        progs = {"shade": shade_prog, "pick": pick_prog, "occl": occl_prog, "occl_acc": occl_acc_prog}
        self.scatter = _ScatterBuffers(ctx, geo.scatter, progs) if getattr(geo, "scatter", None) is not None else None
        if not geo.triangle_count:  # (only scatter: no buffers of size 0)
            return
        # moderngl checks context membership: bind the shared GL buffers here only as foreign buffers
        vbo, cbo, ibo = (b if b.ctx is ctx else ctx.external_buffer(b.glo, b.size) for b in _mesh_data(ctx, geo)[:3])
        attrs = [(vbo, "3f", "in_pos"), (cbo, "3f", "in_color")]
        self.shade = ctx.vertex_array(shade_prog, attrs, index_buffer=ibo, index_element_size=4)
        self.pick = ctx.vertex_array(pick_prog, [(vbo, "3f", "in_pos")], index_buffer=ibo, index_element_size=4)
        self.occl = ctx.vertex_array(occl_prog, [(vbo, "3f", "in_pos")], index_buffer=ibo, index_element_size=4)
        self.occl_acc = ctx.vertex_array(occl_acc_prog, [(vbo, "3f", "in_pos")], index_buffer=ibo, index_element_size=4)
        self._vbo = vbo

    def wire(self, prog, geo):
        """Edges for the wireframe - created only on first switch-on."""
        if self._wire is None and self._vbo is not None and len(geo.edges):
            self._edge_buf = self._ctx.buffer(geo.edges.tobytes())
            self._wire = self._ctx.vertex_array(prog, [(self._vbo, "3f", "in_pos")], index_buffer=self._edge_buf,
                                                index_element_size=4)
        return self._wire

    def release(self):
        for res in (self.shade, self.pick, self.occl, self.occl_acc, self._wire, self._edge_buf, self.scatter):
            if res is not None:
                res.release()


class _ScatterBuffers:
    """The copies of a scatter on the graphics card: the prototypes once (points, colors, triangles, edges), per
    prototype a buffer with the placements of its instances (3 rows each) - drawn with one instanced call per
    prototype and pass. The vertex arrays per pass are made at their first use (the wireframe only when it is on)."""

    def __init__(self, ctx, sc, progs):
        self.sc, self.ctx, self.progs = sc, ctx, dict(progs)
        self._pos = ctx.buffer(sc.vertices.tobytes())
        self._col = ctx.buffer(sc.colors.tobytes())
        self._tri = ctx.buffer(sc.faces.tobytes())
        self._edge = ctx.buffer(sc.edges.tobytes()) if len(sc.edges) else None
        self._inst = {}
        for k, (first, n) in enumerate(sc.proto_instances):
            if n and sc.proto_faces[k, 1]:
                self._inst[k] = ctx.buffer(np.ascontiguousarray(sc.matrices[first:first + n]).tobytes())
        self._vaos = {}

    def _vao(self, name, k, prog):
        key = (name, k)
        vao = self._vaos.get(key)
        if vao is None:
            attrs = [(self._pos, "3f", "in_pos")]
            if "in_color" in prog:
                attrs.append((self._col, "3f", "in_color"))
            attrs.append((self._inst[k], "4f 4f 4f/i", "i_r0", "i_r1", "i_r2"))
            vao = self._vaos[key] = self.ctx.vertex_array(prog, attrs, index_buffer=self._edge if name == "wire" else self._tri,
                                                          index_element_size=4)
        return vao

    def render(self, name, prog):
        """All instances with prog (its other uniforms set by the caller: mvp and model of the object)."""
        if name == "wire" and self._edge is None:
            return
        prog["instanced"].value = 1.0
        try:
            for k, buf in self._inst.items():
                first, n = (self.sc.proto_edges if name == "wire" else self.sc.proto_faces)[k]
                if not n:
                    continue
                per = 2 if name == "wire" else 3
                self._vao(name, k, prog).render(moderngl.LINES if name == "wire" else moderngl.TRIANGLES,
                                                vertices=int(n) * per, first=int(first) * per,
                                                instances=int(self.sc.proto_instances[k, 1]))
                counters.C["zeichenaufrufe"] += 1
        finally:
            prog["instanced"].value = 0.0

    def release(self):
        for res in list(self._vaos.values()) + list(self._inst.values()) + [self._pos, self._col, self._tri, self._edge]:
            if res is not None:
                res.release()
        self._vaos, self._inst = {}, {}


def _box_corners(m):
    """The 8 corners (homogeneous, (8, 4)) of the bounding box of a mesh entry in the world: the box of its geometry
    (geo.bbox, relative to it) times its matrix (xform). The same rule for a single mesh, a copy and the block."""
    lo, hi = m.geo.bbox
    c = np.array([[x, y, z, 1.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    return c @ np.asarray(m.xform, float).T


class _MeshBlock:
    """All (at build time) imported meshes in one buffer: points relative to their mesh, per point the number (slot)
    of its mesh; where each mesh stands is its matrix in the block table (rows 3-5 of its slot). An entry
    (block, None) in the renderer's mesh lists stands for all parts in it. A slot belongs to a mesh (display id) with
    its triangles (geo): moving it changes only its matrix in the table - the buffer is built once per set of
    geometries, never for a placement."""

    def __init__(self, ctx, meshes, progs):
        self.meshes = list(meshes)  # per slot the display entry whose matrix is in the table
        self.slot = {m.id: k for k, m in enumerate(self.meshes)}
        self.geos = [m.geo for m in self.meshes]
        nv = np.array([len(m.geo.vertices) for m in self.meshes], np.int64)
        nt = np.array([m.geo.triangle_count for m in self.meshes], np.int64)
        voff, toff = np.concatenate([[0], np.cumsum(nv)]), np.concatenate([[0], np.cumsum(nt)])
        pos = np.empty((voff[-1], 3), "f4")
        col = np.empty((voff[-1], 3), "f4")
        idx = np.empty((toff[-1], 3), "u4")
        for k, m in enumerate(self.meshes):
            pos[voff[k]:voff[k + 1]] = m.geo.vertices
            col[voff[k]:voff[k + 1]] = m.geo.colors
            idx[toff[k]:toff[k + 1]] = m.geo.faces + np.uint32(voff[k])
        slot = np.repeat(np.arange(len(self.meshes), dtype="f4"), nv)
        # per slot the 8 corners of its box relative to it (homogeneous): the block's box in the world follows its matrices
        self._corners = np.array([[[x, y, z, 1.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
                                  for lo, hi in (m.geo.bbox for m in self.meshes)], float).reshape(-1, 8, 4)
        self.triangle_count = int(toff[-1])
        self.geo = self  # (the mesh lists ask geo.triangle_count and geo.bbox)
        self.xform = np.eye(4)
        self.vis_rev = 0  # counts changes of what is drawn and where it stands (shadow map)
        self._bufs = [ctx.buffer(pos.tobytes()), ctx.buffer(col.tobytes()), ctx.buffer(slot.tobytes()),
                      ctx.buffer(idx.tobytes())]
        self.vaos = {}
        for name, prog in progs.items():
            attrs = [(self._bufs[0], "3f", "in_pos")]
            if "in_color" in prog:
                attrs.append((self._bufs[1], "3f", "in_color"))
            attrs.append((self._bufs[2], "1f", "in_slot"))
            self.vaos[name] = ctx.vertex_array(prog, attrs, index_buffer=self._bufs[3], index_element_size=4)
        n = len(self.meshes)
        self.table = np.zeros((max(-(-n * BLOCK_TEXELS // 1024), 1) * 1024, 4), "f4")
        rows = self.rows()
        rows[:, 1, 0] = [float(m.id) for m in self.meshes]
        rows[:, 2, 1], rows[:, 2, 2] = toff[:-1] // 65536, toff[:-1] % 65536
        self._xforms = np.array([np.asarray(m.xform, float) for m in self.meshes]).reshape(n, 4, 4)
        rows[:, 3:6] = self._xforms[:, :3, :]
        self._bbox = None
        self.tex = ctx.texture((1024, len(self.table) // 1024), 4, dtype="f4")
        self.tex.filter = (moderngl.NEAREST, moderngl.NEAREST)
        self._sent = None

    def rows(self):
        return self.table[:len(self.meshes) * BLOCK_TEXELS].reshape(len(self.meshes), BLOCK_TEXELS, 4)

    @property
    def bbox(self):
        """(smallest, largest corner) in the world of all parts where they stand now (shadow extent, view test)."""
        if self._bbox is None:
            w = np.einsum("nij,nkj->nki", self._xforms, self._corners)[..., :3].reshape(-1, 3)
            self._bbox = (w.min(axis=0), w.max(axis=0))
        return self._bbox

    def current(self, m):
        """Slot of m if its triangles sit in the block (the same mesh with the same geometry), otherwise None. Where
        it stands now is brought into the table on the way: a moved mesh stays in the block."""
        k = self.slot.get(m.id)
        if k is None or self.geos[k] is not m.geo:
            return None
        if self.meshes[k] is not m:
            if self.meshes[k].xform is not m.xform and not np.array_equal(self._xforms[k], m.xform):
                self._xforms[k] = m.xform
                self.rows()[k, 3:6] = self._xforms[k, :3, :]
                self._bbox = None
                self.vis_rev += 1
            self.meshes[k] = m
        return k

    def bind(self, prog, vis_col):
        if self._sent is None or not np.array_equal(self._sent, self.table):
            self.tex.write(self.table.tobytes())
            self._sent = self.table.copy()
        self.tex.use(location=BLOCK_UNIT)
        prog["block_tab"].value = BLOCK_UNIT
        prog["vis_col"].value = vis_col

    def release(self):
        for res in list(self.vaos.values()) + self._bufs + [self.tex]:
            res.release()
        self.vaos, self._bufs = {}, []


class MeshesMixin:
    # --- Resources ---
    def _mesh_buffers(self, geo):
        buf = self._meshes.get(id(geo))
        if buf is None:
            buf = self._meshes[id(geo)] = _MeshBuffers(self.ctx, geo, self.mesh_prog, self.pick_prog, self.occl_mesh_prog,
                                                          self.occl_acc_mesh_prog)
            buf.geo = geo  # keeps the id stable as long as the buffer lives
        return buf

    def _render_mesh(self, name, prog, geo):
        """The solid triangles and the scatter of an imported mesh in one pass (name: shade, pick, occl, occl_acc) -
        the uniforms of the entry (mvp, model …) are set by the caller."""
        bufs = self._mesh_buffers(geo)
        vao = getattr(bufs, name)
        if vao is not None:
            vao.render(moderngl.TRIANGLES)
        if bufs.scatter is not None:
            bufs.scatter.render(name, prog)

    def release_unused(self, geos):
        alive = {id(g) for g in geos}
        for key in [k for k in self._meshes if k not in alive]:
            self._meshes.pop(key).release()
        _release_mesh_data(alive)

    def _blockify(self, meshes, build=True):
        """Mesh list [(mesh, tint)] -> the same list with one entry (block, None) instead of the imported meshes
        whose triangles sit in the block (tint, visibility and placement into its table - a moved mesh stays in
        it). Meshes with new geometry stay individual until there are BLOCK_REBUILD of them (then rebuild, except
        build=False: gizmo drag)."""
        memo = self._block_memo
        if memo is not None and memo[0] is meshes and memo[2] is self._block:
            return memo[1]
        # (a mesh with scatter stays on its own: the block holds solid triangles, the copies are drawn instanced)
        eligible = [(m, t) for m, t in meshes if m.original and not m.missing and m.geo.triangle_count
                    and getattr(m.geo, "scatter", None) is None]
        block = self._block
        if len(eligible) < BLOCK_MIN:
            if block is not None:
                block.release()
                self._block = None
            self._block_memo = (meshes, meshes, None)
            return meshes
        if build:
            outside = sum(1 for m, _ in eligible if block is None or block.current(m) is None)
            stale = block is not None and len(block.meshes) - (len(eligible) - outside) > max(len(block.meshes) // 2, BLOCK_REBUILD)
            if block is None or outside >= BLOCK_REBUILD or stale:
                if block is not None:
                    block.release()
                t0 = time.perf_counter()
                block = self._block = _MeshBlock(self.ctx, [m for m, _ in eligible], self.block_progs)
                counters.C["block_neu"] += 1
                self.block_seconds = time.perf_counter() - t0
        if block is None:
            self._block_memo = (meshes, meshes, None)
            return meshes
        rows = block.rows()
        shown_before = rows[:, 1, 1].copy()
        rows[:, 1, 1] = 0.0
        out = [(block, None)]
        for m, t in meshes:
            k = block.current(m) if m.original else None
            if k is None:
                out.append((m, t))
            else:
                rows[k, 0] = t
                rows[k, 1, 1] = 1.0
        if not np.array_equal(shown_before, rows[:, 1, 1]):
            block.vis_rev += 1
        self._block_memo = (meshes, out, block)
        return out

    def _in_view(self, vp, meshes, size=None):
        """Only the meshes whose bounding box touches the field of view and is at least CULL_PX large on screen
        (large USD hierarchies: thousands of meshes, per frame several passes with one draw call per mesh). The corners in world coordinates stay remembered as long as
        the same list comes (rotating, zooming: the viewport lists are not rebuilt)."""
        if len(meshes) < 64:
            return meshes
        memo = getattr(self, "_cull_memo", None)
        if memo is None or memo[0] is not meshes:
            corners = np.array([_box_corners(m) for m, _ in meshes]).reshape(len(meshes), 8, 4)
            memo = self._cull_memo = (meshes, corners)
        clip = memo[1] @ np.asarray(vp, float).T  # (N, 8, 4)
        w = clip[..., 3]
        out = np.zeros(len(meshes), bool)
        for axis in range(3):
            out |= np.all(clip[..., axis] > w, axis=1) | np.all(clip[..., axis] < -w, axis=1)
        if size is not None:  # tiny: entirely in front of the camera and smaller than CULL_PX (extent of the bounding box)
            front = np.all(w > 1e-9, axis=1)
            with np.errstate(divide="ignore", invalid="ignore"):
                ndc = clip[..., :2] / np.where(front[:, None], w, 1.0)[..., None]
            ext = (ndc.max(axis=1) - ndc.min(axis=1)) * (np.array(size, float) / 2)
            out |= front & (ext.max(axis=1) < common_mod.CULL_PX)
        out &= np.array([not isinstance(m, _MeshBlock) for m, _ in meshes])  # the block: the GPU discards by itself
        if not out.any():
            return meshes
        return [e for e, o in zip(meshes, out) if not o]

    def _draw_meshes(self, vp, light_eye, meshes, alpha):
        prog = self.mesh_prog
        self._light_uniforms(prog, surface=True)  # light mode: sun and shadow like with the surfaces
        prog["eye"].value = tuple(float(x) for x in light_eye)
        prog["alpha"].value = alpha
        if "mono" in prog:
            prog["mono"].value = 0.0 if theme.COLOR_VIEW else 1.0
        if "lift" in prog:
            # check point a few texels of the shadow map away from the mesh: otherwise it shadows itself
            prog["lift"].value = max(getattr(self, "_shadow_lift", 0.02), 3.0 * getattr(self, "_shadow_texel", 0.0))
        for mesh, tint in meshes:
            if isinstance(mesh, _MeshBlock):
                self._draw_block(mesh, "shade", vp, light_eye=light_eye, alpha=alpha)
                continue
            if not drawn(mesh.geo):
                continue
            prog["mvp"].write(common_mod._mat_bytes(vp @ mesh.xform))
            prog["model"].write(common_mod._mat_bytes(mesh.xform))
            prog["tint"].value = tint
            self._render_mesh("shade", prog, mesh.geo)

    @staticmethod
    def _unblock(meshes):
        """Mesh list with the drawn parts of the block individually (wireframe)."""
        out = []
        for m, t in meshes:
            if isinstance(m, _MeshBlock):
                rows = m.rows()
                out += [(mm, tuple(rows[k, 0])) for k, mm in enumerate(m.meshes) if rows[k, 1, 1] > 0.5]
            else:
                out.append((m, t))
        return out

    def _draw_block(self, block, name, vp, vis_col=1, light_eye=None, alpha=1.0):
        """Draw the block in one pass (program like the one per mesh, per-part values from the table)."""
        prog = self.block_progs[name]
        prog["mvp"].write(common_mod._mat_bytes(vp))
        if name == "shade":
            self._light_uniforms(prog, surface=True)
            prog["eye"].value = tuple(float(x) for x in light_eye)
            prog["alpha"].value = alpha
            if "mono" in prog:
                prog["mono"].value = 0.0 if theme.COLOR_VIEW else 1.0
            if "lift" in prog:
                prog["lift"].value = max(getattr(self, "_shadow_lift", 0.02), 3.0 * getattr(self, "_shadow_texel", 0.0))
        elif name == "occl":
            eye, back, ortho = self._view
            prog["eye"].value = tuple(float(x) for x in eye)
            prog["view_back"].value = tuple(float(x) for x in back)
            prog["ortho"].value = 1.0 if ortho else 0.0
            prog["radius"].value = occlusion_mod.MESH_OCCL_RADIUS
        elif name == "occl_acc":
            self._occl_uniforms(prog)
            prog["acc_value"].value = 20.0
        block.bind(prog, vis_col)
        block.vaos[name].render(moderngl.TRIANGLES)
        counters.C["zeichenaufrufe"] += 1

    def _draw_wires(self, vp, meshes, alpha, bias=0.0):
        """Wireframe: edges of the meshes in the stroke color (selected ones tinted like when shading); bias: shifted
        toward the camera (depth) so edges on their own surface do not flicker."""
        prog = self.wire_prog
        prog["bias"].value = float(bias)
        self._fog_uniforms(prog)
        ink = theme.rgb(theme.STROKE_COLOR)
        for mesh, tint in self._unblock(meshes):
            if not drawn(mesh.geo):
                continue
            prog["mvp"].write(common_mod._mat_bytes(vp @ mesh.xform))
            if "model" in prog:
                prog["model"].write(common_mod._mat_bytes(mesh.xform))
            t = float(tint[3])
            prog["color"].value = (*(a + (b - a) * t for a, b in zip(ink, tint[:3])), float(alpha))
            bufs = self._mesh_buffers(mesh.geo)
            wire = bufs.wire(prog, mesh.geo)
            if wire is not None:
                wire.render(moderngl.LINES)
            if bufs.scatter is not None:
                bufs.scatter.render("wire", prog)


# sibling modules used at call time (imported last: they import names from this module)
from . import common as common_mod  # noqa: E402
from . import occlusion as occlusion_mod  # noqa: E402
