"""OpenGL rendering (moderngl): shaded meshes, planes with depth, GPU picking.

The viewport draws strokes and gizmos afterwards via QPainter as an overlay on top.
Picking: meshes are rendered into an invisible buffer that stores per pixel the
world position and the mesh number. Reading one pixel costs the same regardless
of the triangle count.

The topic modules live in sketch_machine/render/ (common, strokes, surfaces, meshes, occlusion,
shadow); Renderer is assembled here from their mixins, and every module-level name is re-exported.
"""
import math
import os

import moderngl
import numpy as np

from . import light as light_mod, sky as sky_mod, theme
from . import counters, lru
from .render.common import (  # noqa: F401
    _CALM_OPS, _mat_bytes, _SHARED_MESH_DATA, BLEND_OVER, CALM_FULL, CALM_NONE, CULL_PX, FLAT_FS, FLAT_VS, GL_DEPTH_BUFFER_BIT, GL_MULTISAMPLE, GL_POINT_SPRITE, INFINITE_FS, NOISE,
    OCCL_LIB, OCCL_VIEW, ortho_matrix, OUTLINE_VS, PAPER_FS, PAPER_LIB, SKY_FS, PAPER_VS, PICTURE_FS, PICTURE_UNIT,
    HDRI_FS, HDRI_UNIT,
    PLANE_DEPTH_BIAS, projection_matrix, SHADOW_LIB, SHAPE_COLOR, SHAPE_FLOATS, SHAPE_FMT, SHAPE_POS_LAGE, SURF_COLS,
    SURF_DATA, SURF_ROWS, SURF_UNIT, TRANSFORM_COLS, TRANSFORM_LIB, TRANSFORM_UNIT, view_matrix, WIDTH_FLOATS, WIDTH_FMT)
from .render.surfaces import (  # noqa: F401
    _calm_normals, _corner_normals, _CORNER_TOPO, _NORMALS_CACHE, _POOL, _pool, _rigid_rotation, _smooth_normals,
    calm_for_bands, CALM_TIME, MATERIAL_FS, MATERIAL_LIB, PARALLEL_MIN, SURFACE_VS)
from .render.occlusion import (  # noqa: F401
    MESH_OCCL_RADIUS, OCCL_ACC_MESH_FS, OCCL_ACC_SURF_FS, OCCL_ACC_UNIT, OCCL_MESH_FS, OCCL_MIN_COVER, OCCL_SURF_FS,
    OCCL_TOL, OCCL_UNIT, PICK_FS, PICK_VS, POINT_VIS_FS, POINT_VIS_VS, SURFACE_OCCL_RADIUS, XRAY_BEHIND)
from .render.shadow import (  # noqa: F401
    SHADOW_BIAS, SHADOW_LINE_FS, SHADOW_LINE_GS, SHADOW_LINE_PX, SHADOW_LINE_VS, SHADOW_SIZE, SHADOW_UNIT)
from .render.strokes import (  # noqa: F401
    _air, _Buffers, _fit, _owner4, _Range, _same_layout, _same_shape, _segment_indices, _stroke_arrays, _stroke_same,
    _Track, CAP_FS, CAP_VS, LIGHT_EDGE_GAIN, PENCIL_GRAIN, RIBBON_FS, RIBBON_GS, RIBBON_VS, STROKE_BIAS, stroke_data,
    width_data)
from .render.meshes import (  # noqa: F401
    _box_corners, _mesh_data, _MeshBlock, _MeshBuffers, _release_mesh_data, BLOCK_MESH_FS, BLOCK_MIN,
    BLOCK_OCCL_ACC_FS, BLOCK_OCCL_FS, BLOCK_PICK_FS, BLOCK_REBUILD, BLOCK_TAB, BLOCK_UNIT, BLOCK_VS, MESH_FS,
    MESH_VS, WIRE_DEPTH_BIAS, WIRE_FS, WIRE_VS)
from .render.meshes import MeshesMixin
from .render.occlusion import OcclusionMixin
from .render.part_outline import PartOutlineMixin
from .render.shadow import ShadowMixin
from .render.strokes import StrokesMixin
from .render.surfaces import SurfacesMixin


def _same_frame(a, b):
    """Two keys of _scene_frame_key: the same objects (identity) and the same values."""
    return b is not None and len(a[0]) == len(b[0]) and all(x is y for x, y in zip(a[0], b[0])) and a[1] == b[1]


class Renderer(StrokesMixin, SurfacesMixin, MeshesMixin, OcclusionMixin, ShadowMixin, PartOutlineMixin):
    MSAA_SAMPLES = 8

    def __init__(self, ctx, gl):
        """gl: QOpenGLFunctions of the Qt context, for states moderngl does not manage
        (glDepthMask, GL_MULTISAMPLE)."""
        self.ctx = ctx
        self._gl = gl
        self._depth_mask = gl.glDepthMask
        self._msaa_fbo, self._msaa_size = None, None
        # the image of the scene without the running stroke, kept while drawing (render: keep / live_only): a copy of
        # the multisample target (color and depth) right before the running stroke, and what it was made of
        self._scene_fbo, self._scene_size, self._scene_key = None, None, None
        self._flip_solid_ids = set()  # flipbook planes whose painting writes its depth this frame (_draw_live)
        self.mesh_prog = ctx.program(vertex_shader=MESH_VS, fragment_shader=MESH_FS)
        self.pick_prog = ctx.program(vertex_shader=PICK_VS, fragment_shader=PICK_FS)
        self.wire_prog = ctx.program(vertex_shader=WIRE_VS, fragment_shader=WIRE_FS)
        self.flat_prog = ctx.program(vertex_shader=FLAT_VS, fragment_shader=FLAT_FS)
        self.outline_prog = ctx.program(vertex_shader=OUTLINE_VS, fragment_shader=FLAT_FS)
        self.inf_prog = ctx.program(vertex_shader=FLAT_VS, fragment_shader=INFINITE_FS)
        self._infinite = []  # infinite planes of this frame (base grid, active plane), see viewport
        self.ribbon_prog = ctx.program(vertex_shader=RIBBON_VS, geometry_shader=RIBBON_GS, fragment_shader=RIBBON_FS)
        self.material_prog = ctx.program(vertex_shader=SURFACE_VS, fragment_shader=MATERIAL_FS)
        self.occl_surf_prog = ctx.program(vertex_shader=SURFACE_VS, fragment_shader=OCCL_SURF_FS)
        self.occl_acc_surf_prog = ctx.program(vertex_shader=SURFACE_VS, fragment_shader=OCCL_ACC_SURF_FS)
        self.shadow_surf_prog = ctx.program(vertex_shader=SURFACE_VS, fragment_shader=SHADOW_LINE_FS)
        self._surface_vaos = {}  # program -> vao on the surface buffer
        self._surfaces = []  # surfaces of this frame (dicts, see render)
        self.material_scale = 1.0  # global material scale (viewport)
        # hold the shadow map fixed (viewport: while a gizmo drag runs). Re-rendering it costs per frame with the
        # scene (all strokes, all surfaces); during a drag the frame rate counts, the shadows follow on release.
        self.shadow_hold = False
        self.occl_mesh_prog = ctx.program(vertex_shader=PICK_VS, fragment_shader=OCCL_MESH_FS)
        self.occl_acc_mesh_prog = ctx.program(vertex_shader=PICK_VS, fragment_shader=OCCL_ACC_MESH_FS)
        self.block_progs = {name: ctx.program(vertex_shader=BLOCK_VS, fragment_shader=fs) for name, fs in (
            ("shade", BLOCK_MESH_FS), ("pick", BLOCK_PICK_FS), ("occl", BLOCK_OCCL_FS), ("occl_acc", BLOCK_OCCL_ACC_FS))}
        self._block = None  # _MeshBlock of the imported meshes (or None)
        self._block_memo = None  # (input list, list with block entry) - same list when rotating
        self._occl = None  # (fbo, coverage texture, size, depth buffer)
        self._occl_on = False
        self._occl_key = None  # what the coverage map was made of (_occl_frame_key): only on change anew
        self._xray_front = 1.0  # opacity of the frontmost layer (X-Ray < 1)
        self._xray_behind = 0.0  # opacity of hidden things (0 = invisible)
        self._xray_on = False
        self._aid_pass = 1.0  # drawing aids: 0 below the surfaces, 1 above them
        self.pictures = []  # projected images of this frame (pictures.draw_list)
        self.outlines = {}  # {mesh id: rgba} outlined parts of this frame (live review: their state)
        self._picture_textures = {}
        self.picture_prog = ctx.program(vertex_shader=FLAT_VS, fragment_shader=PICTURE_FS.replace("%OCCL%", OCCL_LIB))
        self._occl_dense_on = True  # check the opacity of the frontmost layer (off while it is being created)
        self.shadow_line_prog = ctx.program(vertex_shader=SHADOW_LINE_VS, geometry_shader=SHADOW_LINE_GS,
                                           fragment_shader=SHADOW_LINE_FS)
        self.light = None  # light mode: dict(dir, col, sky, away, shadow) or None
        self._shadow = None  # (fbo, depth texture, size)
        self._shadow_key = None
        self._shadow_vp = np.eye(4)
        self._shadow_bias = 0.002
        self._stroke_rev = 0  # counts every re-upload of the strokes
        self._transform_rows, self._transform_seen = {}, {}  # key of an object -> row of the transform table; row -> matrix written last
        self._transform_data, self._transform_tex = None, None
        self._transform_rev = 0  # counts every rewrite of the transform table
        self._surf_src, self._surf_src_transform = None, 0  # surface list of the last frame and the transform table it was placed with
        self._surf_in, self._surface_blocks = [], []  # entries as passed last time, their vertex blocks
        self._block_cache, self._normal_cache = {}, {}  # by the arrays of a shape: its block, its normals
        self._surface_geo_rev = 0  # rises when the shape of a surface was written (shadow map)
        # ... and only those where position or width of a stroke changed: the shadow map depends on that. A
        # pure color change (hover, selection) casts no different shadow and does not re-render it.
        self._stroke_geo_rev = 0
        self.paper_prog = ctx.program(vertex_shader=PAPER_VS, fragment_shader=PAPER_FS)
        self._paper_vao = ctx.vertex_array(self.paper_prog, [])
        self.sky_prog = ctx.program(vertex_shader=PAPER_VS, fragment_shader=SKY_FS)
        self._sky_vao = ctx.vertex_array(self.sky_prog, [])
        self.hdri_prog = ctx.program(vertex_shader=PAPER_VS, fragment_shader=HDRI_FS)
        self._hdri_vao = ctx.vertex_array(self.hdri_prog, [])
        self._hdri_tex = None  # ((path, mtime), texture) of the HDRI background - released when no HDRI is shown
        self.cap_prog = ctx.program(vertex_shader=CAP_VS, fragment_shader=CAP_FS)
        self._surface_buf = None  # (vbo, vao, capacity)
        self._slot_buf = None  # (vbo, capacity, regions per surface): number of the surface per corner
        self._surface_end = self._surface_dead = 0  # surface buffer: used up to here (corners), of it in dead regions
        self._surf_tex = None  # surface table (SURF_DATA)
        self._surf_table = None  # (surface list, scale, values, ...) of the last uploaded table
        self._lines, self._paint = _Track(self), _Track(self)  # strokes of the scene: lines, painting - a region per object
        self._stroke_list = None  # the stroke list uploaded last (display_lists.Strokes)
        self._shadow_box = {}  # key of an object -> (its entries, transform, box in the world) for the extent of the shadow map
        self._surface_ranges = []  # (first vertex, count) per drawing surface of this frame
        self._line_buf = None  # (vbo, vao, capacity) for outlines of the drawing surfaces
        self._live = (None, (0, 0))  # live strokes (running stroke): (_Buffers, (segment indices, ends)), small
        # flipbook drawings (Timing) of all frames: own buffer, rebuilt only when drawings change; per frame
        # only the ranges of the current drawings are drawn (a frame change uploads nothing)
        self._flip_buf = None  # _Buffers
        self._flip_key = None
        self._flip_ranges = {}  # (plane, frame) -> (first segment index, segment indices, first end, ends)
        self._flip_jobs = []  # [(range, opacity)] of this frame
        self._meshes = {}  # id(Geometry) -> _MeshBuffers
        self._flat_buf, self._flat_vao, self._flat_cap = None, None, 0
        self._pick_fbo, self._pick_size, self._pick_key = None, None, None
        self._pick_meshes = []

    def _flat_vertices(self, data):
        data = np.ascontiguousarray(data, dtype="f4")
        if data.nbytes > self._flat_cap:
            if self._flat_buf is not None:
                self._flat_vao.release()
                self._flat_buf.release()
            self._flat_cap = max(data.nbytes, 2 * self._flat_cap, 4096)
            self._flat_buf = self.ctx.buffer(reserve=self._flat_cap, dynamic=True)
            self._flat_vao = self.ctx.vertex_array(self.flat_prog, [(self._flat_buf, "3f", "in_pos")])
            self._inf_vao = self.ctx.vertex_array(self.inf_prog, [(self._flat_buf, "3f", "in_pos")])
        self._flat_buf.write(data.tobytes())

    # --- Visible image ---
    def render(self, fbo, cam, proj, focal, light_eye, meshes, planes, strokes, opacity, min_px=1.0, surfaces=(),
               view_tan=0.414, infinite=(), xray=None, wire=None, live=(), flip=None, keep=False, live_only=False):
        """meshes: [(mesh entry of the display lists (geo, xform, id, missing, original), tint_rgba)],
        planes: [(plane (origin, axis_u, axis_v, size_u, size_v, id), fill_rgba, line_rgba, highlighted)]
        (sorted back to front), strokes: [(points, widths, rgba, side, surface ids)], opacity: opacity
        of the meshes, xray: None or opacity of the front layer in X-Ray (hidden: XRAY_BEHIND of it; meshes
        show each of their layers), wire: None or opacity of the wireframe (edges of the meshes added, only in
        X-Ray - then all; opaque meshes without X-Ray stay without edges).
        proj: projection matrix, focal: pixel scale of the strokes (see RIBBON_GS), light_eye: light source of the
        mesh shading.

        surfaces: surfaces with material (dicts, see _upload_surfaces).
        live: strokes like strokes that change with every mouse movement (the running stroke) - own small
        buffer so that strokes need not be reprocessed each time while drawing.
        flip: flipbook drawings (Timing) as (entries like painting strokes, fingerprint, {group: (first entry,
        count)}, [(group, opacity)]) - own buffer, only the named groups are drawn.

        keep: while drawing - keep the image of the scene without the running stroke (color and depth of the multisample
        target right before it). live_only: only the running stroke has changed since the last image (the caller
        knows: update_live) - if the kept image is of the same scene (same lists, camera, size, display), it is
        copied back and only the running stroke is drawn onto it: the same pixels as a whole image, the cost
        independent of the scene. Otherwise the whole image as always.

        What is in front is decided by the coverage map (surfaces + meshes, _update_occlusion) - not by the order
        in which things were drawn. Order in the image: meshes -> drawing aids behind -> surfaces opaque with material
        (only the frontmost layer) -> drawing aids in front (hide nothing) -> painting -> strokes on top (on
        their surface always, behind it not)."""
        ctx = self.ctx
        w, h = fbo.size
        vp = proj @ view_matrix(cam)
        key = self._scene_frame_key((w, h), vp, focal, min_px, strokes, surfaces, meshes, opacity, xray, wire, flip,
                                    light_eye, planes, infinite)
        if live_only and key is not None and _same_frame(key, self._scene_key):
            return self._render_live_only(fbo, vp, focal, min_px, live)
        self._scene_key = None  # a whole image: what was kept is of another frame
        target = self._msaa_target((w, h))  # Qt provides no MSAA -> own multisample buffer
        target.use()
        ctx.viewport = (0, 0, w, h)
        ctx.scissor = None
        self._gl.glEnable(GL_MULTISAMPLE)  # Qt's painter turns it off, moderngl does not turn it back on
        self._depth_mask(True)
        target.clear(*theme.rgb(theme.PAPER), 1.0, depth=1.0)
        self._view = (cam.eye, cam.back, getattr(cam, "ortho", False))
        self._frame_vp, self._frame_size = vp, (w, h)  # for points_visible after the frame
        self._draw_paper((w, h), cam, view_tan)

        self._upload_transforms()
        self._upload_surfaces(surfaces)
        self._upload_strokes(strokes)  # (before the shadow map: it draws the lines from their buffers)
        meshes = self._blockify(meshes, build=not self.shadow_hold)  # imported meshes: one block instead of one per mesh
        self._update_shadow(strokes, meshes)  # light mode: shadow map (only on changes)
        meshes = self._in_view(vp, meshes, (w, h))  # everything after this sees only this camera: do not draw meshes outside
        self._xray_front = 1.0 if xray is None else float(xray)
        self._xray_behind = 0.0 if xray is None else float(xray) * XRAY_BEHIND
        self._xray_on = xray is not None
        mesh_alpha = opacity * self._xray_front
        # semi-transparent meshes (slider) cover only in X-Ray - otherwise one sees through them
        occluding = mesh_alpha >= 0.999 or xray is not None
        self._update_occlusion(vp, (w, h), meshes if occluding else (), focal, self._surfaces)
        self._frame_meshes = meshes  # for id_map after the frame
        target.use()
        ctx.viewport = (0, 0, w, h)
        self._upload_live(live)
        self._upload_flip(flip)
        self._infinite = list(infinite or ())

        # 1. Meshes - among themselves via depth buffer, semi-transparent only with their frontmost layer; X-Ray: every
        # layer see-through on top of each other (denser where more layers lie). Wireframe is added only in X-Ray
        # (overlay like in Blender, all edges); opaque meshes without X-Ray stay without edges
        wires = meshes and wire is not None and wire > 0.001
        if meshes and mesh_alpha <= 0.001 and wires:  # meshes fully see-through (slider): only the edges
            ctx.enable_only(moderngl.BLEND)
            ctx.blend_func = BLEND_OVER
            self._draw_wires(vp, meshes, wire)
        elif meshes and mesh_alpha > 0.001:
            ctx.enable_only(moderngl.DEPTH_TEST)
            self._depth_mask(True)
            if xray is not None and mesh_alpha < 0.999:
                ctx.enable_only(moderngl.BLEND)
                ctx.blend_func = BLEND_OVER
                # per layer so much that a closed body (front + back) looks like the front layer
                # with the opacity of the slider
                self._draw_meshes(vp, light_eye, meshes, alpha=1.0 - math.sqrt(max(1.0 - mesh_alpha, 0.0)))
            elif mesh_alpha >= 0.999:
                self._draw_meshes(vp, light_eye, meshes, alpha=1.0)
            else:
                target.color_mask = (False, False, False, False)
                target.use()  # moderngl applies the mask only on activation
                self._draw_meshes(vp, light_eye, meshes, alpha=1.0)
                target.color_mask = (True, True, True, True)
                target.use()
                ctx.enable_only(moderngl.DEPTH_TEST | moderngl.BLEND)
                ctx.blend_func = BLEND_OVER
                ctx.depth_func = "<="
                self._draw_meshes(vp, light_eye, meshes, alpha=mesh_alpha)
                ctx.depth_func = "<"
            if wires and xray is not None:
                xray_wire = xray is not None and mesh_alpha < 0.999  # X-Ray: no depth buffer, all edges
                ctx.enable_only(moderngl.BLEND if xray_wire else moderngl.BLEND | moderngl.DEPTH_TEST)
                ctx.blend_func = BLEND_OVER
                self._depth_mask(False)
                ctx.depth_func = "<="
                self._draw_wires(vp, meshes, wire, bias=0.0 if xray_wire else WIRE_DEPTH_BIAS)
                ctx.depth_func = "<"
                self._depth_mask(True)
            self._gl.glClear(GL_DEPTH_BUFFER_BIT)  # what lies in front of/behind the meshes is decided from here on by the coverage map
        # 2. Drawing aids lying on or behind a surface: below - it covers them
        ctx.enable_only(moderngl.BLEND)
        ctx.blend_func = BLEND_OVER
        self._aid_pass = 0.0
        self._glaze_planes = [(np.asarray(pl.origin, float), np.asarray(pl.axis_u, float) * pl.size_u / 2,
                               np.asarray(pl.axis_v, float) * pl.size_v / 2, tuple(float(x) for x in fill),
                               (self._plane_under(em),), (0.0 if int(em) else 1.0,))
                              for pl, fill, _line, em in planes if len(fill) > 3 and fill[3] > 0.01]
        self._draw_planes(vp, planes)
        self._draw_pictures(vp)
        # 3. Surfaces opaque with their material (only the frontmost layer; X-Ray: hidden things softly)
        self._draw_materials(vp)
        # 4. Drawing aids in front - hide nothing; outlines of the surfaces
        self._aid_pass = 1.0
        self._draw_planes(vp, planes)
        self._draw_pictures(vp)
        self._draw_lines(vp, [(o, s["line"], s["emphasis"], s["id"], s.get("transform"))
                              for s in self._surfaces for o in s["outlines"]])
        # 4b. Outlines around whole parts (live review: their state) - around what is visible of them
        self._draw_part_outlines(min_px)
        # 5. Painting: in painting order (depth = order, the newest lies on top), then the strokes on top
        # (depth only among themselves: round ends not blended twice)
        ctx.enable_only(moderngl.DEPTH_TEST | moderngl.BLEND)
        ctx.blend_func = BLEND_OVER
        self._depth_mask(True)
        if self._paint.job() is not None:
            self._gl.glClear(GL_DEPTH_BUFFER_BIT)
            self._draw_strokes(vp, (w, h), focal, min_px, part="paint")
            self._gl.glClear(GL_DEPTH_BUFFER_BIT)
        if self._flip_jobs:  # flipbook: per plane the current drawing (onion skin faint in front)
            for (f_idx, n_idx, f_cap, n_cap), fade in self._flip_jobs:
                self._gl.glClear(GL_DEPTH_BUFFER_BIT)
                self._draw_strokes(vp, (w, h), focal, min_px, fade=fade,
                                   only=[(self._flip_buf, f_idx, n_idx, f_cap, n_cap)])
            self._gl.glClear(GL_DEPTH_BUFFER_BIT)
        # Flipbook painting lies on planes, and planes are not in the coverage map: without its depth the strokes after it
        # would lie on top of it wherever they are in space (a drawn house showed through the figure painted on a
        # card in front of it). So the opaque drawings (not the onion skin) write their real depth before the strokes,
        # and the strokes test against it: behind the painting gone, in front of it (or in its plane: their depth lead,
        # STROKE_BIAS) on top.
        solid = [(self._flip_buf, *rng) for rng, fade in self._flip_jobs if fade >= 0.999] if self._flip_jobs else []
        if solid:
            target.color_mask = (False, False, False, False)
            target.use()  # moderngl applies the mask only on activation
            self._draw_strokes(vp, (w, h), focal, min_px, only=solid, paint_real=True)
            target.color_mask = (True, True, True, True)
            target.use()
        # the running stroke on a flipbook plane (a band toward the camera with the depth of its centre line) would
        # sink halfway into the painting of its own slanted plane: it comes on top afterwards, as before
        self._flip_solid_ids = {float(g[0]) for g in self._flip_ranges} if solid else set()
        self._draw_strokes(vp, (w, h), focal, min_px, live=False)
        if keep and key is not None:  # the scene without the running stroke: kept for the next images while drawing
            ctx.copy_framebuffer(self._scene_target((w, h)), target)
            self._scene_key = key
            target.use()
        self._draw_live(vp, (w, h), focal, min_px, live)
        ctx.enable_only(moderngl.NOTHING)
        ctx.copy_framebuffer(fbo, target)  # resolve multisample
        fbo.use()

    def _draw_live(self, vp, size, focal, min_px, live):
        """The running stroke on top of the strokes of the scene (state as after them: depth test, blending, the depth of
        the strokes). On a flipbook plane it would sink halfway into the painting of its own slanted plane: there it
        comes on top afterwards (without the depth of the scene)."""
        ids = self._flip_solid_ids
        if ids and any(ids.intersection(float(i) for i in s[4]) for s in live if len(s) > 4):
            self._gl.glClear(GL_DEPTH_BUFFER_BIT)
        self._draw_strokes(vp, size, focal, min_px, live="only")

    def _render_live_only(self, fbo, vp, focal, min_px, live):
        """Only the running stroke changed: the kept image of the scene back into the multisample target, the running
        stroke onto it, resolved into fbo - the same steps as at the end of a whole image (render)."""
        ctx = self.ctx
        w, h = fbo.size
        target = self._msaa_target((w, h))
        ctx.copy_framebuffer(target, self._scene_fbo)
        target.use()
        ctx.viewport = (0, 0, w, h)
        ctx.scissor = None
        self._gl.glEnable(GL_MULTISAMPLE)
        self._upload_live(live)
        ctx.enable_only(moderngl.DEPTH_TEST | moderngl.BLEND)
        ctx.blend_func = BLEND_OVER
        self._depth_mask(True)
        self._draw_live(vp, (w, h), focal, min_px, live)
        ctx.enable_only(moderngl.NOTHING)
        ctx.copy_framebuffer(fbo, target)  # resolve multisample
        fbo.use()
        counters.C["bild_nur_strich"] += 1

    def _scene_frame_key(self, size, vp, focal, min_px, strokes, surfaces, meshes, opacity, xray, wire, flip, light_eye,
                         planes=(), infinite=()):
        """What the kept image of the scene was made of -> (objects compared by identity, values compared by value):
        the lists, the transform table and the images of the planes by identity (the viewport keeps them while only the
        running stroke changes; the key holds them, so an id cannot be reassigned), camera, size and display by value.
        None when something cannot be compared (then always a whole image)."""
        try:
            light = repr(sorted((k, np.asarray(v).tolist()) for k, v in self.light.items())) if self.light else None
            flip_key = None if not flip else (flip[1], tuple((g, float(a)) for g, a in flip[3]))
            pics = tuple((a, m.astype("f8").tobytes() if hasattr(m, "astype") else repr(m),
                          np.asarray(c, float).tobytes(), o) for a, _d, m, c, o in (self.pictures or ()))
            pl = tuple((getattr(p, "id", None), *(np.asarray(getattr(p, k), float).tobytes() for k in ("origin", "axis_u", "axis_v")),
                        float(p.size_u), float(p.size_v), tuple(map(float, fill)), tuple(map(float, line)), int(em))
                       for p, fill, line, em in planes)
            vals = (size, vp.astype("f8").tobytes(), float(focal), float(min_px), float(opacity), xray, wire, flip_key,
                    light, np.asarray(light_eye, float).tobytes(), float(self.material_scale), pics, pl, repr(infinite),
                    repr(self.fog), repr(self.hdri_back), self._hdri_stamp(), theme.sky, repr(self.sky_sun) if theme.sky else None, theme.COLOR_VIEW)
        except Exception:  # noqa: BLE001 - something that cannot be compared: always a whole image
            return None
        refs = (strokes, surfaces, meshes, self.transforms, *(d for _a, d, _m, _c, _o in (self.pictures or ())))
        return refs, vals

    def drop_scene_image(self):
        """No more drawing in sight (edit, notes): the kept image of the scene gives back its graphics memory (a second
        multisample target)."""
        self._scene_key = None
        if self._scene_fbo is not None:
            for att in self._scene_fbo.color_attachments:
                att.release()
            self._scene_fbo.depth_attachment.release()
            self._scene_fbo.release()
            self._scene_fbo, self._scene_size = None, None

    def _scene_target(self, size):
        """Multisample buffer (color and depth like the target) for the kept image of the scene."""
        if self._scene_size != size:
            if self._scene_fbo is not None:
                for att in self._scene_fbo.color_attachments:
                    att.release()
                self._scene_fbo.depth_attachment.release()
                self._scene_fbo.release()
            samples = min(self.MSAA_SAMPLES, self.ctx.max_samples)
            self._scene_fbo = self.ctx.framebuffer(
                [self.ctx.renderbuffer(size, 4, samples=samples)],
                self.ctx.depth_renderbuffer(size, samples=samples))
            self._scene_size = size
        return self._scene_fbo

    def _draw_paper(self, size, cam, view_tan):
        """Drawing paper as background: blotches, fibers, grain on a sphere around the camera
        (rotates with the view like a sky), plus slightly darker corners."""
        ctx = self.ctx
        ctx.enable_only(moderngl.NOTHING)
        if self.hdri_back and self._draw_hdri(size, cam, view_tan):
            return
        self._release_hdri()
        if theme.sky:
            return self._draw_sky(size, cam, view_tan)
        prog = self.paper_prog
        prog["paper"].value = theme.rgb(theme.PAPER)
        prog["size"].value = (float(size[0]), float(size[1]))
        prog["stain"].value = theme.PAPER_STAIN
        prog["grain"].value = theme.PAPER_GRAIN
        prog["vignette"].value = theme.PAPER_VIGNETTE
        prog["cam_right"].value = tuple(float(x) for x in cam.right)
        prog["cam_up"].value = tuple(float(x) for x in cam.up)
        prog["cam_back"].value = tuple(float(x) for x in cam.back)
        prog["view_tan"].value = float(view_tan)
        self._fog_uniforms(prog)
        self._paper_vao.render(moderngl.TRIANGLES, vertices=3)

    sky_sun = None  # (azimuth, elevation) of the scene's sun for the sky mode - set by the viewport

    hdri_back = None  # (path, rotation, scale, exposure) - the HDRI as background (realistic look) - set by the viewport

    def _hdri_stamp(self):
        """(path, mtime) of the HDRI background - a changed file is another background; None: none or missing."""
        if not self.hdri_back:
            return None
        try:
            return self.hdri_back[0], os.path.getmtime(self.hdri_back[0])
        except OSError:
            return None

    def _release_hdri(self):
        if self._hdri_tex is not None:
            self._hdri_tex[1].release()
            self._hdri_tex = None

    def _draw_hdri(self, size, cam, view_tan):
        """The scene's HDRI as background (look.py, hdri.py): equirect around the camera, exposure and ACES like the
        lit meshes. False if it cannot be read (then the background without it)."""
        from . import hdri as hdri_mod
        path, rotation, scale, exposure = self.hdri_back
        stamp = self._hdri_stamp()
        if stamp is None:
            return False
        if self._hdri_tex is None or self._hdri_tex[0] != stamp:
            got = hdri_mod.load(path, rotation)
            if got is None:
                return False
            img = got[1]
            self._release_hdri()
            tex = self.ctx.texture((img.shape[1], img.shape[0]), 3, img.tobytes(), dtype="f2")
            tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
            tex.repeat_x, tex.repeat_y = True, False
            self._hdri_tex = (stamp, tex)
        prog = self.hdri_prog
        self._hdri_tex[1].use(location=HDRI_UNIT)
        prog["hdri"].value = HDRI_UNIT
        prog["hdri_rot"].value = math.radians(rotation)
        prog["hdri_gain"].value = float(scale * exposure)
        prog["size"].value = (float(size[0]), float(size[1]))
        prog["cam_right"].value = tuple(float(x) for x in cam.right)
        prog["cam_up"].value = tuple(float(x) for x in cam.up)
        prog["cam_back"].value = tuple(float(x) for x in cam.back)
        prog["view_tan"].value = float(view_tan)
        self._fog_uniforms(prog)
        self._hdri_vao.render(moderngl.TRIANGLES, vertices=3)
        return True

    def _draw_sky(self, size, cam, view_tan):
        """Sky mode: the sky of the scene's sun as background (sky.py, SKY_FS)."""
        prog = self.sky_prog
        c = sky_mod.colors(self.sky_sun or light_mod.SUN_DEFAULT)
        for name in ("zenith", "horizon", "toward", "ground", "sun", "glow", "disc"):
            prog["sky_" + name].value = tuple(float(x) for x in c[name])
        prog["size"].value = (float(size[0]), float(size[1]))
        prog["grain"].value = theme.PAPER_GRAIN
        prog["cam_right"].value = tuple(float(x) for x in cam.right)
        prog["cam_up"].value = tuple(float(x) for x in cam.up)
        prog["cam_back"].value = tuple(float(x) for x in cam.back)
        prog["view_tan"].value = float(view_tan)
        self._fog_uniforms(prog)
        self._sky_vao.render(moderngl.TRIANGLES, vertices=3)

    # --- transform table -------------------------------------------------------------------------------------------
    transforms = None  # {key of an object: 3x4 matrix local -> world (float32)} for this frame - set by the viewport

    def _transform_row(self, key):
        """Row of an object in the transform table (0: no object - the points are world points). A key keeps its row."""
        if key is None:
            return 0
        row = self._transform_rows.get(key)
        if row is None:
            row = self._transform_rows[key] = len(self._transform_rows) + 1
        return row

    def _transform_matrix(self, key):
        """3x4 local -> world of the object with this key, None: world points."""
        return None if key is None or not self.transforms else self.transforms.get(key)

    def _upload_transforms(self):
        """Write the transform table for this frame: only when the transform of an object is another array than last time (a
        matrix is never changed in place). A gizmo drag of whole objects uploads exactly this - no vertex."""
        transforms = self.transforms or {}
        if len(self._transform_rows) > 4 * len(transforms) + 256:  # rows of objects long gone: start anew, everything re-uploads
            self._transform_rows, self._transform_seen, self._transform_data = {}, {}, None
            self._stroke_list = self._flip_key = self._surf_table = self._surf_src = None
            self._lines.empty()
            self._paint.empty()
            self._surf_in, self._surface_blocks, self._surfaces = [], [], []
        changed = self._transform_tex is None
        for key, m in transforms.items():
            row = self._transform_row(key)
            if self._transform_seen.get(row) is m:
                continue
            data = self._transform_data
            if data is None or row >= len(data):
                grown = np.zeros((max(64, 1 << int(np.ceil(np.log2(row + 1)))), TRANSFORM_COLS, 4), "f4")
                grown[:, 0, 0] = grown[:, 1, 1] = grown[:, 2, 2] = grown[:, 3, 0] = 1.0  # unknown rows: no movement
                grown[:, 4, 0] = grown[:, 5, 1] = grown[:, 6, 2] = 1.0
                if data is not None:
                    grown[:len(data)] = data
                data = self._transform_data = grown
            a = np.asarray(m, float)[:, :3]
            data[row, 0:3] = m
            data[row, 3, 0] = float(np.cbrt(abs(np.linalg.det(a))))
            data[row, 4:7, :3] = np.linalg.inv(a).T
            self._transform_seen[row] = m
            changed = True
        if not changed:
            return
        data = self._transform_data
        if data is None:
            data = self._transform_data = np.zeros((64, TRANSFORM_COLS, 4), "f4")
            data[:, 0, 0] = data[:, 1, 1] = data[:, 2, 2] = data[:, 3, 0] = data[:, 4, 0] = data[:, 5, 1] = data[:, 6, 2] = 1.0
        size = (TRANSFORM_COLS, len(data))
        if self._transform_tex is None or self._transform_tex.size != size:
            if self._transform_tex is not None:
                self._transform_tex.release()
            self._transform_tex = self.ctx.texture(size, 4, dtype="f4")
            self._transform_tex.filter = (moderngl.NEAREST, moderngl.NEAREST)
        self._transform_tex.write(data.tobytes())
        self._transform_rev += 1
        counters.C["lage_tabelle"] += 1

    def _transform_uniforms(self, prog):
        if "lage_data" in prog:
            self._transform_tex.use(location=TRANSFORM_UNIT)
            prog["lage_data"].value = TRANSFORM_UNIT

    def _world_points(self, entry):
        """World points of a stroke entry (shadow map, extent of the scene): its own, or - relative to an object -
        put there by its transform; remembered per (points, transform)."""
        m = self._transform_matrix(entry[6]) if len(entry) > 6 else None
        pts = entry[0]
        if m is None:
            return np.asarray(pts, float)
        cache = self.__dict__.setdefault("_world_cache", {})
        hit = cache.get(id(pts))
        if hit is None or hit[0] is not pts or hit[1] is not m:
            lru.trim(cache, 65536)
            hit = cache[id(pts)] = (pts, m, np.asarray(pts, float) @ np.asarray(m[:, :3], float).T + np.asarray(m[:, 3], float))
        return hit[2]

    VERIFY_STROKES = False  # tests: after every upload check the regions against the full processing

    @staticmethod
    def _plane_under(highlighted):
        """Glaze of a plane over a surface it lies on. Every visible plane glazes (artist 12.11.: an
        uninvolved plane was invisible over the geometry and was overlooked). The difference lies IN FRONT of a
        surface: drawing plane (2) and selected plane (1) cover there with their full fill, an uninvolved one (0)
        also there only with the glaze (soft / plane_s)."""
        return theme.ACTIVE_GLAZE

    def _plane_glaze_uniforms(self, prog):
        """Visible helper planes (render: planes) for plane_glaze in the stroke shader: center, half edges, fill color."""
        if "plane_n" not in prog:
            return
        planes = getattr(self, "_glaze_planes", [])[:16]
        prog["plane_n"].value = len(planes)
        if not planes:
            return
        pad = lambda rows, k: np.asarray(list(rows) + [rows[-1]] * (16 - len(rows)), "f4").reshape(16, k)
        for name, k, idx in (("plane_o", 3, 0), ("plane_u", 3, 1), ("plane_v", 3, 2), ("plane_c", 4, 3),
                             ("plane_k", 1, 4), ("plane_s", 1, 5)):
            if name in prog:
                prog[name].write(pad([p[idx] for p in planes], k).tobytes())

    fog = None  # atmosphere.uniforms(...) for this frame or None (no haze) - set by the viewport

    def _fog_uniforms(self, prog):
        """The haze to a program that draws visible colour (FOG_LIB) - only what it uses; fog_a.x = 0: none."""
        if "fog_a" not in prog:
            return
        f = self.fog
        prog["fog_a"].value = tuple(f["a"]) if f else (0.0, 0.0, 0.0, 0.0)
        if not f:
            return
        eye, back, ortho = self._view
        for name, value in (("fog_b", tuple(f["b"])), ("fog_glow", tuple(f["glow"])), ("fog_sun", tuple(f["sun"])),
                            ("fog_eye", tuple(float(x) for x in eye)), ("fog_back", tuple(float(x) for x in back)),
                            ("fog_ortho", 1.0 if ortho else 0.0)):
            if name in prog:
                prog[name].value = value

    def _light_uniforms(self, prog, surface=False):
        """Pass light mode and view direction to a program (lines, stroke ends or surfaces) - only what
        the program also uses."""
        self._fog_uniforms(prog)

        def put(name, value):
            if name in prog:
                prog[name].value = value
        eye, back, ortho = self._view
        put("eye", tuple(float(x) for x in eye))
        put("view_back", tuple(float(x) for x in back))
        put("ortho", 1.0 if ortho else 0.0)
        light = self.light
        put("light_on", 1.0 if light else 0.0)
        put("sun_dir", tuple(float(x) for x in (light["dir"] if light else (0.0, 1.0, 0.0))))
        put("sun_col", tuple(float(x) for x in (light["col"] if light else (1.0, 1.0, 1.0))))
        put("sky_col", tuple(float(x) for x in (light["sky"] if light else (1.0, 1.0, 1.0))))
        if surface:
            put("away_dark", float(light["away"]) if light else 0.0)
        shadow = bool(light and light.get("shadow") and self._shadow is not None)
        put("shadow_on", 1.0 if shadow else 0.0)
        put("shadow_dark", float(light["shadow"]) if shadow else 0.0)
        if "shadow_vp" in prog:
            prog["shadow_vp"].write(_mat_bytes(self._shadow_vp))
        put("shadow_bias", self._shadow_bias)
        put("dome", float(light.get("dome", 0.0)) if light else 0.0)
        put("bands", float(light.get("bands", 0)) if light else 0.0)
        put("edge_gain", LIGHT_EDGE_GAIN)
        put("shadow_lift", getattr(self, "_shadow_lift", 0.02))
        if "shadow_haze" in prog:  # (the haze column above each point towards the sun - atmosphere.shadow_haze)
            from . import atmosphere
            sun_y = float(light["dir"][1]) if light else 1.0
            put("shadow_haze", atmosphere.shadow_haze(self.fog["a"], sun_y) if self.fog else (0.0, 0.0, 0.0))
        real = light.get("real") if light else None  # realistic look (look.py)
        put("look_real", 1.0 if real else 0.0)
        if real:
            put("look_exposure", float(real["exposure"]))
            for k in ("sun", "zen", "hor", "ground"):
                put("look_" + k, tuple(float(x) for x in real[k]))
        if shadow and "shadow_map" in prog:
            self._shadow[1].use(location=SHADOW_UNIT)
            prog["shadow_map"].value = SHADOW_UNIT

    def _msaa_target(self, size):
        if self._msaa_size != size:
            if self._msaa_fbo is not None:
                for att in self._msaa_fbo.color_attachments:
                    att.release()
                self._msaa_fbo.depth_attachment.release()
                self._msaa_fbo.release()
            samples = min(self.MSAA_SAMPLES, self.ctx.max_samples)
            self._msaa_fbo = self.ctx.framebuffer(
                [self.ctx.renderbuffer(size, 4, samples=samples)],
                self.ctx.depth_renderbuffer(size, samples=samples))
            self._msaa_size = size
        return self._msaa_fbo

    def _infinite_quad(self):
        """Per infinite plane a large quad around the point under the camera."""
        if not self._infinite:
            return None
        eye, _, ortho = self._view
        quads = []
        for layer in self._infinite:
            o, u, v, reach = layer["origin"], layer["u"], layer["v"], layer["reach"]
            n = np.cross(u, v)
            n /= max(np.linalg.norm(n), 1e-12)
            center = o if ortho else eye - n * float((eye - o) @ n)
            du, dv = u * reach, v * reach
            c = [center - du - dv, center + du - dv, center + du + dv, center - du + dv]
            quads.append(np.array([c[0], c[1], c[2], c[0], c[2], c[3]]))
        return np.vstack(quads)

    def _draw_infinite(self, vp, alpha_scale=1.0):
        if not self._infinite:
            return
        prog = self.inf_prog
        prog["vp"].write(_mat_bytes(vp))
        prog["bias"].value = 0.0
        eye, back, ortho = self._view
        prog["eye"].value = tuple(float(x) for x in eye)
        prog["view_back"].value = tuple(float(x) for x in back)
        prog["ortho"].value = 1.0 if ortho else 0.0
        self._occl_uniforms(prog)
        for k, layer in enumerate(self._infinite):
            self._occl_owner(prog, owner=layer.get("id", -1))
            a = layer["strength"] * alpha_scale
            core, tile = layer["core"], layer["tile"]
            prog["origin"].value = tuple(float(x) for x in layer["origin"])
            prog["axis_u"].value = tuple(float(x) for x in layer["u"])
            prog["axis_v"].value = tuple(float(x) for x in layer["v"])
            prog["has_core"].value = 1.0 if core is not None else 0.0
            prog["half_size"].value = core if core is not None else (0.0, 0.0)
            prog["tile_size"].value = tile
            prog["tile_offset"].value = core if core is not None else (0.0, 0.0)
            prog["grid_step"].value = (tile[0] / 10, tile[1] / 10)
            prog["fill"].value = (*layer["fill"][:3], theme.INFINITE_FILL_ALPHA * a)
            prog["line"].value = tuple(float(x) for x in layer["line"][:3])
            prog["grid_alpha"].value = theme.INFINITE_GRID_ALPHA * a
            prog["tile_alpha"].value = theme.INFINITE_TILE_ALPHA * a
            prog["reach"].value = float(layer["reach"])
            self._inf_vao.render(moderngl.TRIANGLES, vertices=6, first=self._inf_first + 6 * k)

    def _picture_texture(self, asset, data):
        tex = self._picture_textures.get(asset)
        if tex is None:
            from PySide6.QtCore import Qt
            from PySide6.QtGui import QImage
            from .pictures import MAX_TEXTURE
            image = QImage.fromData(data)
            if image.isNull():
                return None
            if max(image.width(), image.height()) > MAX_TEXTURE:
                image = image.scaled(MAX_TEXTURE, MAX_TEXTURE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            image = image.convertToFormat(QImage.Format_RGBA8888).flipped(Qt.Vertical)
            tex = self.ctx.texture((image.width(), image.height()), 4,
                                   bytes(image.constBits())[:image.width() * image.height() * 4])
            tex.build_mipmaps()
            tex.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
            tex.repeat_x = tex.repeat_y = False
            self._picture_textures[asset] = tex
        return tex

    def _draw_pictures(self, vp):
        """Projected images on helper planes and helper surfaces (pictures.py)."""
        if not self.pictures:
            return
        prog = self.picture_prog
        prog["vp"].write(_mat_bytes(vp))
        prog["bias"].value = 0.0
        self._occl_uniforms(prog)
        for asset, data, matrix, verts, owner in self.pictures:
            tex = self._picture_texture(asset, data)
            if tex is None:
                continue
            tex.use(location=PICTURE_UNIT)
            prog["picture"].value = PICTURE_UNIT
            prog["picture_m"].write(_mat_bytes(matrix))
            self._occl_owner(prog, owner=owner, under=0.0)
            buf = self.ctx.buffer(np.asarray(verts, "f4").tobytes())
            vao = self.ctx.simple_vertex_array(prog, buf, "in_pos")
            vao.render(moderngl.TRIANGLES)
            vao.release()
            buf.release()

    def _draw_planes(self, vp, planes, alpha_scale=1.0):
        if not planes and not self._infinite:
            return
        chunks = []
        for plane, *_ in planes:
            o, u, v = plane.origin, plane.axis_u, plane.axis_v
            hu, hv = u * plane.size_u / 2, v * plane.size_v / 2
            c = [o - hu - hv, o + hu - hv, o + hu + hv, o - hu + hv]
            fill = [c[0], c[1], c[2], c[0], c[2], c[3]]
            grid = []
            for i in range(1, 10):
                s = -1 + 2 * i / 10
                grid += [o + hu * s - hv, o + hu * s + hv, o + hv * s - hu, o + hv * s + hu]
            border = [c[0], c[1], c[1], c[2], c[2], c[3], c[3], c[0]]
            chunks.append(np.array(fill + grid + border))
        inf = self._infinite_quad()
        self._inf_first = sum(len(c) for c in chunks)
        self._flat_vertices(np.vstack(chunks + ([inf] if inf is not None else [])))

        prog = self.flat_prog
        prog["vp"].write(_mat_bytes(vp))
        prog["bias"].value = 0.0
        eye, back, ortho = self._view
        prog["eye"].value = tuple(float(x) for x in eye)
        prog["view_back"].value = tuple(float(x) for x in back)
        prog["ortho"].value = 1.0 if ortho else 0.0
        prog["milk"].value = theme.TRACING_VIEW_MILK
        self._occl_uniforms(prog)
        n_fill, n_grid, n_border = 6, 36, 8
        stride = n_fill + n_grid + n_border
        for k, (plane, fill, line, highlighted) in enumerate(planes):
            first = k * stride
            self._occl_owner(prog, owner=plane.id, under=self._plane_under(highlighted))
            prog["soft"].value = 0.0 if int(highlighted) else 1.0
            prog["color"].value = (*fill[:3], fill[3] * alpha_scale)
            prog["grain"].value = 1.0  # fibers only in the paper surface
            self._flat_vao.render(moderngl.TRIANGLES, vertices=n_fill, first=first)
            prog["grain"].value = 0.0
            grid_a, border_a, width = theme.PLANE_EMPHASIS[int(highlighted)]
            prog["under"].value = 0.0  # grid not over a surface
            prog["color"].value = (*line[:3], grid_a * alpha_scale)  # grid: hinted, active clearly
            self._flat_vao.render(moderngl.LINES, vertices=n_grid, first=first + n_fill)
            prog["under"].value = -1.0  # border stays
            prog["color"].value = (*line[:3], border_a * alpha_scale)
            self.ctx.line_width = width
            self._flat_vao.render(moderngl.LINES, vertices=n_border, first=first + n_fill + n_grid)
        self.ctx.line_width = 1.0
        self._draw_infinite(vp, alpha_scale)
