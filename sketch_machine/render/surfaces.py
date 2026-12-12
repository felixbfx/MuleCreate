"""Surfaces: the surface table, surface blocks and their normals (smooth, corner, calm), materials.
(Part of the renderer: sketch_machine/renderer.py assembles Renderer from these mixins.)"""
import moderngl
import numpy as np

from .. import theme
from .. import counters, lru
from ..components import SHARP_FROM_DEG as CREASE_FROM_DEG, SHARP_FULL_DEG as CREASE_FULL_DEG
from .common import FOG_LIB, NOISE, OCCL_LIB, OCCL_VIEW, PAPER_LIB, SHADOW_LIB, SURF_DATA, TRANSFORM_LIB


SURFACE_VS = """
#version 330
uniform mat4 vp;
uniform float bias;  // < 0: minimally backwards (depth pass)
uniform int occluders_only;  // 1 (coverage map): helper surfaces cover nothing - their corners drop out of the image
""" + SURF_DATA + TRANSFORM_LIB + """
in vec3 in_pos;     // relative to the object of the surface (its Lage: surface table, column 5)
in vec3 in_normal;  // smoothed normal (milkier under a flat view)
in vec3 in_calm;    // strongly smoothed normal: only for light with light steps (small waves without step edges)
in float in_slot;   // number of the surface in the surface table
out vec3 v_world;
out vec3 v_normal;
out vec3 v_calm;
flat out int v_slot;
void main() {
    int slot = int(in_slot + 0.5);
    v_slot = slot;
    vec3 p = in_pos;
    v_normal = in_normal;
    v_calm = in_calm;
    if (occluders_only == 1 && surf(slot, 6).z < 0.5) {
        v_world = p;
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
        return;
    }
    int row = int(surf(slot, 5).w + 0.5);
    if (row > 0) {  // net relative to the object: its Lage puts it into the world (a stretched surface is the stretched image)
        p = lage_point(row, in_pos);
        v_normal = lage_normal(row, in_normal);
        v_calm = lage_normal(row, in_calm);
    }
    v_world = p;
    vec4 c = vp * vec4(p, 1.0);
    gl_Position = vec4(c.xy, c.z - bias * c.w, c.w);
}
"""


MATERIAL_LIB = """
// Materials of the surfaces (display only): seamless and procedural, projected triplanar. p in texture units,
// fw = size of one pixel in them (details below one pixel are faded out, otherwise it flickers). All bright/whitish.
float fbm2(vec2 p) {
    return vnoise(p) * 0.5 + vnoise(p * 2.03 + 7.1) * 0.25 + vnoise(p * 4.01 + 3.7) * 0.125 + vnoise(p * 8.07 + 1.3) * 0.0625;
}
float fbm3(vec3 p) {
    return vnoise3(p) * 0.5 + vnoise3(p * 2.03 + 7.1) * 0.25 + vnoise3(p * 4.01 + 3.7) * 0.125 + vnoise3(p * 8.07 + 1.3) * 0.0625;
}
float fade_px(float feature, float fw) { return 1.0 - smoothstep(0.35, 1.0, fw / max(feature, 1e-6)); }
// Paper (grainy watercolour paper): soft bumps, lit from top left, fine tooth
vec3 m_papier(vec2 p, float fw) {
    float s = 22.0;
    float e = 0.35 / s;
    float h0 = fbm2(p * s), hx = fbm2((p + vec2(e, 0.0)) * s), hy = fbm2((p + vec2(0.0, e)) * s);
    float relief = ((h0 - hx) + (h0 - hy)) * 2.2 * fade_px(1.0 / s, fw);
    float tooth = (vnoise(p * 140.0) - 0.5) * fade_px(1.0 / 140.0, fw);
    float t = (0.968 + relief * 0.05 + tooth * 0.015 + (vnoise(p * 1.1) - 0.5) * 0.01) * 0.91;  // slightly darker than white (artist: 70 % back from 0.7)
    return vec3(t, t * 0.997, t * 0.99);
}
// Cloth (linen): warp and weft threads in plain weave, single threads thicker or thinner (slubs)
vec3 m_stoff(vec2 p, float fw) {
    float f = 45.0;
    vec2 q = p * f;
    float k = fade_px(1.0 / f, fw);
    vec2 cell = floor(q), fr = fract(q);
    float thick_u = 0.75 + 0.5 * vnoise(vec2(cell.x * 2.3, p.y * 2.5));   // thread uneven over its length
    float thick_v = 0.75 + 0.5 * vnoise(vec2(p.x * 2.5, cell.y * 1.9 + 50.0));
    float warp = 1.0 - pow(abs(fr.x - 0.5) * 2.0, 2.0 / thick_u);          // thread centre bright, joint dark
    float weft = 1.0 - pow(abs(fr.y - 0.5) * 2.0, 2.0 / thick_v);
    float over = mod(cell.x + cell.y, 2.0);                                  // warp and weft lie on top alternately
    float thread = mix(warp * (0.85 + 0.15 * weft), weft * (0.85 + 0.15 * warp), over);
    float slub = (vnoise(vec2(cell.x * 0.7, p.y * 0.8)) + vnoise(vec2(p.x * 0.8, cell.y * 0.7 + 9.0))) * 0.5 - 0.5;
    float t = 0.968 - (1.0 - thread) * 0.06 * k + slub * 0.03 * k + (fbm2(p * 1.5) - 0.5) * 0.015;
    return vec3(t, t, t * 0.994);
}
// Finnish cardboard: bright, slightly brownish, short curly fibres, cloudy, occasional dark inclusions
vec3 m_pappe(vec2 p, float fw) {
    // Fibres: noise whose direction itself wanders slowly (no visible hatching)
    float ang = fbm2(p * 6.0) * 6.2832;
    vec2 d = vec2(cos(ang), sin(ang));
    vec2 r = vec2(dot(p, d), dot(p, vec2(-d.y, d.x)));
    float fib = (vnoise(r * vec2(150.0, 22.0)) - 0.5) * fade_px(1.0 / 150.0, fw);
    float fine = (vnoise(p * 220.0) - 0.5) * fade_px(1.0 / 220.0, fw);
    float cloud = fbm2(p * 2.5) - 0.5;
    vec2 cell = floor(p * 30.0);
    vec2 jitter = vec2(hash12(cell + 3.1), hash12(cell + 7.7)) - 0.5;
    float speck = step(0.993, hash12(cell)) * (1.0 - smoothstep(0.05, 0.16, length(fract(p * 30.0) - 0.5 - jitter * 0.6)));
    speck *= fade_px(1.0 / 30.0, fw);
    float light_fib = smoothstep(0.7, 0.9, vnoise(r.yx * vec2(120.0, 16.0) + 3.0)) * fade_px(1.0 / 120.0, fw);
    float t = 1.0 + fib * 0.13 + fine * 0.05 + light_fib * 0.035 + cloud * 0.05 - speck * 0.3;
    return vec3(0.94, 0.905, 0.85) * t;
}
// Wood: bright, fine dense grain lengthwise (slightly wavy), darker narrow lines, pores
vec3 m_holz(vec2 p, float fw) {
    float warp = fbm2(p * vec2(0.35, 0.08)) * 2.5 + fbm2(p * vec2(1.5, 0.3)) * 0.35;
    float x = p.x * 16.0 + warp * 4.0;
    float line = 1.0 - smoothstep(0.0, 0.09, abs(fract(x) - 0.5) * 2.0 - 0.0);   // narrow line per annual ring
    line *= 0.5 + 0.5 * vnoise(vec2(floor(x) * 3.1, p.y * 1.5));                // sometimes clearer, sometimes barely
    float pores = (vnoise(p * vec2(160.0, 7.0)) - 0.5) * fade_px(1.0 / 160.0, fw);
    float band = fbm2(vec2(x * 0.15, p.y * 0.1)) - 0.5;                           // wide bright/dark zones
    float t = 1.0 - line * 0.07 * fade_px(1.0 / 16.0, fw) + pores * 0.04 + band * 0.04;
    return vec3(0.955, 0.915, 0.855) * t;
}
// Spray paint, painterly: frayed paint islands and speckles with hard edges, in few tone steps (stylised,
// hardly any gradients), plus rough grain. The edges are restless like painted via a distorted grid
vec3 m_spruehfarbe(vec2 p, float fw) {
    vec2 warp = vec2(fbm2(p * 3.1), fbm2(p * 3.1 + 17.3)) - 0.5;
    vec2 q = p + warp * 0.2;
    float edge = clamp(fw * 6.0, 0.004, 0.08);                    // edge width: hard, but without stair steps
    float islands = smoothstep(0.5 - edge, 0.5 + edge, fbm2(q * 1.8));              // large rich/thin islands
    float patches = smoothstep(0.56 - edge, 0.56 + edge, fbm2(q * 6.5 + 5.0));      // medium patches
    float k1 = fade_px(1.0 / 48.0, fw), k2 = fade_px(1.0 / 110.0, fw);
    float speck = smoothstep(0.71 - edge, 0.71 + edge, vnoise(q * 48.0 + 2.0)) * k1;   // speckles
    float fine = smoothstep(0.78 - edge, 0.78 + edge, vnoise(q * 110.0 + 9.0)) * k2;   // fine speckles
    float tone = islands * 0.3 + patches * 0.3 + speck * 0.25 + fine * 0.15;
    tone = floor(tone * 4.0 + 0.5) / 4.0;                         // four tone steps: stylised instead of gradient
    float rough = (vnoise(q * vec2(150.0, 38.0)) + vnoise(q * vec2(38.0, 150.0) + 4.0) - 1.0) * k2;
    float t = 0.95 - tone * 0.17 + rough * 0.025;
    return vec3(t * 0.995, t, t * 1.005);
}

// Size of the structures per material (paper = 1): the others coarser so that all live in the same order of magnitude
const float MAT_SCALE[5] = float[5](1.0, 0.45, 0.4, 0.5, 0.35);
// Brightness per material: on average all have the same luminance as the paper (measured, artist)
const float MAT_GAIN[5] = float[5](1.0, 0.9325, 0.9664, 0.957, 0.976);  // spray paint re-measured after the tone steps
// Blotches per material: only paper, cardboard and spray paint (not cloth, not wood)
const float MAT_STAIN[5] = float[5](1.0, 0.0, 1.0, 0.0, 1.0);
vec3 material2(int m, vec2 p, float fw) {
    int i = clamp(m, 0, 4);
    float k = MAT_SCALE[i];
    p *= k;
    fw *= k;
    vec3 c;
    if (m == 1) c = m_stoff(p, fw);
    else if (m == 2) c = m_pappe(p, fw);
    else if (m == 3) c = m_holz(p, fw);
    else if (m == 4) c = m_spruehfarbe(p, fw);
    else c = m_papier(p, fw);
    return c * MAT_GAIN[i];
}
// Tone steps (artist): the structure of the materials looks stepped like the light steps, not a fine gradient -
// the brightness jumps in steps of TONE_STEP
const float TONE_STEP = 0.022;
vec3 tone_steps(vec3 c) {
    float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
    float q = (floor(l / TONE_STEP) + 0.5) * TONE_STEP;
    return c * (q / max(l, 1e-4));
}
vec3 material_triplanar(int m, vec3 q, vec3 n, float fw) {
    vec3 w = pow(abs(n), vec3(6.0));
    w /= max(w.x + w.y + w.z, 1e-6);
    vec3 c = vec3(0.0);
    if (w.x > 0.01) c += material2(m, q.zy, fw) * w.x;
    if (w.y > 0.01) c += material2(m, q.xz + 13.7, fw) * w.y;
    if (w.z > 0.01) c += material2(m, q.xy + 29.3, fw) * w.z;
    return c / max(w.x * float(w.x > 0.01) + w.y * float(w.y > 0.01) + w.z * float(w.z > 0.01), 1e-6);
}
// Blotches over all materials (like water/coffee stains): large-area, with a darker rim. 3D noise in the
// texture space of the surface: every surface its own piece (offset), no seams
vec3 stains(vec3 q, float strength) {
    if (strength <= 0.0) return vec3(1.0);
    float s = fbm3(q * 0.3);
    float body = smoothstep(0.5225, 0.6075, s);  // area share ~19 % (30 % less than the previous 28 %)
    float rim = smoothstep(0.5025, 0.5275, s) * (1.0 - smoothstep(0.5325, 0.5825, s));  // rim somewhat darker (dry edge)
    float mottled = fbm3(q * 1.3 + 31.0);
    float k = (body * (0.5 + 0.5 * mottled) * 0.12 + rim * 0.09) * strength;
    return mix(vec3(1.0), vec3(0.80, 0.70, 0.55), k);
}
"""


MATERIAL_FS = """
#version 330
// per surface, from the surface table (load_surface, first thing in main):
int material;
vec3 tint;          // tint (white = material as it is)
vec3 anchor;        // reference point of the surface: if it is moved, the texture moves along
vec3 offset;        // random offset per surface (texture units)
float tex_scale;    // world units per texture unit (global, somewhat with the surface size)
vec4 state;         // state: colour + strength (active, selected, surface mode)
float grid_step;    // grid of the active drawing surface (world units, 0 = none)
float grid_alpha;
vec3 grid_color;
float opacity;      // opacity of the surface (slider in the outliner)
vec4 owner;
float lift;         // shadow test point this far away from the surface (world units)
flat in int v_slot;
uniform float lift_min;     // ... at least this far (a few texels of the shadow map)
uniform float stain;        // strength of the blotches
uniform float layer;        // 0: hidden (X-Ray), 1: front-most layer
uniform float front_alpha;  // opacity of the front-most layer (1, X-Ray: slider)
uniform float mono;
uniform float light_on;
uniform vec3 sun_dir;
uniform vec3 sun_col;
uniform vec3 sky_col;
uniform float away_dark;
uniform float shadow_dark;
uniform float calm;         // share of the strongly smoothed normal in the light (with light steps, otherwise 0)
in vec3 v_world;
in vec3 v_normal;
in vec3 v_calm;
out vec4 f_color;
""" + SURF_DATA + NOISE + PAPER_LIB + MATERIAL_LIB + SHADOW_LIB + OCCL_VIEW + OCCL_LIB + FOG_LIB + """
void load_surface() {
    vec4 a = surf(v_slot, 0), b = surf(v_slot, 1), c = surf(v_slot, 2), d = surf(v_slot, 4), e = surf(v_slot, 5);
    tint = a.rgb; material = int(a.a + 0.5);
    anchor = b.xyz; tex_scale = b.w;
    offset = c.xyz; grid_step = c.w;
    state = surf(v_slot, 3);
    grid_color = d.rgb; grid_alpha = d.a;
    lift = max(e.x, lift_min); opacity = e.y;
    owner = vec4(e.z, -1.0, -1.0, -1.0);
}
void main() {
    load_surface();
    // Derivatives before every discard (afterwards they are undefined in the neighbouring pixels); if the normal degenerates at the edge
    // (length 0), the smoothed one applies
    vec3 vn = length(v_normal) > 1e-9 ? normalize(v_normal) : vec3(0.0, 1.0, 0.0);
    vec3 cr = cross(dFdx(v_world), dFdy(v_world));
    vec3 n_geo = length(cr) > 1e-20 ? normalize(cr) : vn;
    vec3 q = (v_world - anchor) / tex_scale + offset;
    float fw = min(length(fwidth(q)), 1e3);
    vec3 g = v_world / max(grid_step, 1e-9);
    vec3 gw = max(fwidth(g), vec3(1e-6));
    float vis = cover_edge(v_world, owner);  // behind: gone (X-Ray: soft); at the outline in front: depth test
    bool front = vis >= 1.0;
    if (front != (layer > 0.5) || vis <= 0.0) discard;
    vec3 view = ortho > 0.5 ? view_back : normalize(eye - v_world);
    vec3 c = tone_steps(material_triplanar(material, q, n_geo, fw) * stains(q, stain * MAT_STAIN[clamp(material, 0, 4)]))
             * tint;
    vec3 nrm = vn;
    if (dot(nrm, view) < 0.0) nrm = -nrm;  // the side that is seen
    float facing = abs(dot(nrm, view));
    if (light_on > 0.5) {
        // with light steps: shade the large forms, not every small wave of the net surface (otherwise camouflage pattern)
        vec3 cn = length(v_calm) > 1e-9 ? normalize(v_calm) : nrm;
        if (dot(cn, nrm) < 0.0) cn = -cn;
        vec3 ln = normalize(mix(nrm, cn, calm));
        float nl = dot(ln, sun_dir);
        float k = band(smoothstep(-0.25, 0.9, nl));
        float sh = band(in_shadow(v_world + (nl >= 0.0 ? ln : -ln) * lift + sun_dir * lift));
        float lit = min(mix(1.0 - away_dark, 1.0, k), 1.0 - shadow_dark * sh);
        c *= sun_and_sky(ln, lit, sky_col) * mix(sky_col, sun_col, k * (1.0 - sh));
    } else {
        c *= 0.9 + 0.1 * facing;  // subtle: surfaces seen at a slant somewhat darker (form stays readable)
    }
    if (grid_step > 0.0 && grid_alpha > 0.0) {  // active drawing surface: grid
        vec3 dist = abs(fract(g - 0.5) - 0.5) / gw;
        vec3 w = pow(abs(n_geo), vec3(4.0));
        w /= max(w.x + w.y + w.z, 1e-6);
        float lx = 1.0 - min(min(dist.y, dist.z), 1.0);
        float ly = 1.0 - min(min(dist.x, dist.z), 1.0);
        float lz = 1.0 - min(min(dist.x, dist.y), 1.0);
        c = mix(c, grid_color, (w.x * lx + w.y * ly + w.z * lz) * grid_alpha);
    }
    c = mix(c, state.rgb, state.a);
    vec3 lw = vec3(0.2126, 0.7152, 0.0722);
    c = mix(c, vec3(dot(c, lw)), mono);
    f_color = vec4(fogged(c, v_world), (front ? front_alpha : vis) * opacity);
}
"""


_NORMALS_CACHE = {}  # id(vertices) -> (vertices, normals): drawing surfaces come cached


def _smooth_normals(verts, tris):
    """Smoothed normals per point (mean of the adjacent triangles) - curved drawing surfaces
    become evenly milkier under a flat view instead of faceted."""
    hit = _NORMALS_CACHE.get(id(verts))
    if hit is not None and hit[0] is verts:
        return hit[1]
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    face = np.cross(b - a, c - a)
    normals = np.zeros_like(verts, dtype=float)
    for k in range(3):
        np.add.at(normals, tris[:, k], face)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    lru.trim(_NORMALS_CACHE, 8192)
    _NORMALS_CACHE[id(verts)] = (verts, normals)
    return normals


def _rigid_rotation(old, new, tol=1e-5):
    """Rotation R if new = s·R·old + t for ALL points (rigid motion, uniform scaling, no mirroring),
    otherwise None. Fast (one matrix fit, one check over all points) - cheaper than recomputing normals."""
    old, new = np.asarray(old, float), np.asarray(new, float)
    if old.shape != new.shape or len(old) < 3:
        return None
    co, cn = old.mean(axis=0), new.mean(axis=0)
    a, b = old - co, new - cn
    size = float(np.sqrt((a * a).sum(axis=1).max()))
    if size < 1e-12:
        return None
    u, sv, vt = np.linalg.svd(b.T @ a)
    if sv[1] <= 1e-9 * max(sv[0], 1e-30):
        return None  # points on a line: rotation about the line undetermined - recompute
    d = np.ones(3)
    d[2] = 1.0 if np.linalg.det(u @ vt) > 0 else -1.0  # Kabsch: never mirror (flat shapes: normal unambiguous)
    rot = (u * d) @ vt
    s = float((sv * d).sum() / max((a * a).sum(), 1e-30))
    if s <= 0:
        return None
    err = np.abs(b - s * (a @ rot.T)).max()  # mirrored shapes fall through here (winding) and are recomputed
    return rot if err <= tol * size * max(s, 1.0) else None


PARALLEL_MIN = 4  # from this many new shapes the thread pool pays off


_POOL = []


def _pool():
    """Shared thread pool for independent numpy computations per shape (created once)."""
    if not _POOL:
        import os
        from concurrent.futures import ThreadPoolExecutor
        _POOL.append(ThreadPoolExecutor(max_workers=max(2, min(16, (os.cpu_count() or 4)))))
    return _POOL[0]


def _corner_normals(verts, tris):
    """Normals per triangle corner (T, 3, 3) and how strongly the corner lies on a fold (T, 3): only the
    triangles at the point that face a similar direction are averaged - fully up to 15° kink, not at all from 45°, in between
    proportionally (like hardness). A hard fold thus gets its own light on each side (one averaged normal per point
    smeared it over a cell width); a smooth surface stays smooth."""
    key = ("corner", id(verts))
    hit = _NORMALS_CACHE.get(key)
    if hit is not None and hit[0] is verts:
        return hit[1]
    if len(tris) == 0:  # e.g. a copy that lies wholly behind its cut plane
        return np.zeros((0, 3, 3)), np.zeros((0, 3))
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    face = np.cross(b - a, c - a)  # length = double the area (weight)
    unit = face / np.maximum(np.linalg.norm(face, axis=1, keepdims=True), 1e-18)
    # neighborhood (which triangles at which corner) depends only on the meshing: when deforming in a drag it stays,
    # only the positions change - remembered like the smoothing matrix (_CALM_OPS)
    tkey = (len(verts), hash(np.ascontiguousarray(tris).tobytes()))
    topo = _CORNER_TOPO.get(tkey)
    if topo is None:
        flat = tris.reshape(-1)
        order = np.argsort(flat, kind="stable")
        counts = np.bincount(flat, minlength=len(verts))
        starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
        deg = int(counts.max()) if len(counts) else 0
        # per point the triangles on it (padded with -1)
        pad = -np.ones((len(verts), max(deg, 1)), int)
        rank = np.arange(len(flat)) - np.repeat(starts, counts)
        pad[flat[order], rank] = order // 3
        nb = pad[tris]  # (T, 3, D)
        valid = nb >= 0
        lru.trim(_CORNER_TOPO, 256)
        topo = _CORNER_TOPO[tkey] = (valid, np.where(valid, nb, 0))
    valid, nbc = topo
    cos = np.einsum("tkdi,ti->tkd", unit[nbc], unit)
    ang = np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))
    w = np.clip((CREASE_FULL_DEG - ang) / (CREASE_FULL_DEG - CREASE_FROM_DEG), 0.0, 1.0) * valid
    area = np.linalg.norm(face, axis=1)[nbc] * valid
    normals = np.einsum("tkd,tkdi->tki", w, face[nbc])
    normals /= np.maximum(np.linalg.norm(normals, axis=2, keepdims=True), 1e-18)
    split = 1.0 - (w * area).sum(axis=2) / np.maximum(area.sum(axis=2), 1e-18)
    out = (normals, split)
    lru.trim(_NORMALS_CACHE, 8192)
    _NORMALS_CACHE[key] = (verts, out)
    return out


_CORNER_TOPO = {}  # meshing -> (valid, neighbor triangles per corner) for _corner_normals


CALM_TIME = 400.0  # smoothing of the light normals: diffusion time (in neighbor steps) - small waves go, shapes stay


def calm_for_bands(bands):
    """Fraction of the smoothed light normals: the fewer light steps, the stronger (flowing light: none)."""
    if bands < 1.5:
        return 0.0
    return float(min(max((common_mod.CALM_NONE - bands) / (common_mod.CALM_NONE - common_mod.CALM_FULL), 0.0), 1.0))


def _calm_normals(verts, tris):
    """Strongly smoothed normals per point: implicit diffusion (I + t L) x = n over the neighborhood of the points. For
    light with light steps - small waves of the net surfaces should not get step edges (blotches), large shapes
    should. Without scipy: the simply smoothed normals."""
    key = ("calm", id(verts))
    hit = _NORMALS_CACHE.get(key)
    if hit is not None and hit[0] is verts:
        return hit[1]
    normals = _smooth_normals(verts, tris)
    import scipy.sparse as sparse
    from scipy.sparse.linalg import splu
    n = len(verts)
    tkey = (n, hash(np.ascontiguousarray(tris).tobytes()))
    lu = common_mod._CALM_OPS.get(tkey)
    if lu is None:
        edges = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
        edges = np.concatenate([edges, edges[:, ::-1]])
        a = sparse.csr_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])), shape=(n, n))
        a.data[:] = 1.0  # double edges count once
        deg = np.asarray(a.sum(axis=1)).ravel()
        lap = sparse.diags(deg) - a
        m = (sparse.identity(n) + CALM_TIME * sparse.diags(1.0 / np.maximum(deg, 1.0)) @ lap).tocsc()
        lru.trim(common_mod._CALM_OPS, 128)  # (before 64 slots and everything gone on overflow; discard only the older half)
        lu = common_mod._CALM_OPS[tkey] = splu(m)
    out = lu.solve(np.ascontiguousarray(normals, dtype=float))
    out /= np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)
    _NORMALS_CACHE[key] = (verts, out)
    return out


class SurfacesMixin:
    def _surface_corners(self):
        """Corners in the surface buffer to draw: up to the end of the last region (corners, air, dead regions)."""
        return self._surface_end if self._surfaces else 0

    def _surface_vao(self, prog):
        """Vertex array of a program on the shared surface buffer (position, normal)."""
        vbo, slots = self._surface_buf[0], self._slot_buf[0]
        cached = self._surface_vaos.get(id(prog))
        if cached is None or cached[0] is not vbo or cached[2] is not slots:
            slot = [(slots, "1f", "in_slot")]
            if "in_calm" in prog:
                vao = self.ctx.vertex_array(prog, [(vbo, "3f 3f 3f", "in_pos", "in_normal", "in_calm")] + slot)
            elif "in_normal" in prog:
                vao = self.ctx.vertex_array(prog, [(vbo, "3f 3f 12x", "in_pos", "in_normal")] + slot)
            else:
                vao = self.ctx.vertex_array(prog, [(vbo, "3f 24x", "in_pos")] + slot)
            cached = self._surface_vaos[id(prog)] = (vbo, vao, slots)
        if "surf_data" in prog:
            self._surf_tex.use(location=common_mod.SURF_UNIT)
            prog["surf_data"].value = common_mod.SURF_UNIT
            prog["surf_rows"].value = common_mod.SURF_ROWS
        self._transform_uniforms(prog)
        if "occluders_only" in prog:
            prog["occluders_only"].value = 0
        return cached[1]

    def _surface_rows(self, surfaces):
        """Values of the surface table (N, SURF_COLS, 4) - see SURF_DATA."""
        rows = np.zeros((len(surfaces), common_mod.SURF_COLS, 4), "f4")
        for k, s in enumerate(surfaces):
            size = max(s["size"], 1e-6)
            # grain: 90 % global, 10 % by surface size (large surfaces somewhat coarser)
            scale = self.material_scale * (size / theme.MATERIAL_SIZE_REF) ** theme.MATERIAL_SIZE_WEIGHT
            seed = float(s["seed"])
            opacity = float(s.get("opacity", 1.0))
            r = rows[k]
            r[0, :3], r[0, 3] = s["tint"], int(s["material"])
            r[1, :3], r[1, 3] = s["anchor"], scale
            r[2, :3], r[2, 3] = (seed * 7.31 % 97.0, seed * 3.17 % 89.0, seed * 5.53 % 83.0), s["grid_step"]
            r[3] = s["state"]
            r[4, :3], r[4, 3] = s["grid_color"], s["grid_alpha"]
            # (shadow check point: in the shader at least a few texels of the shadow map away from the surface, lift_min)
            r[5] = (size * 0.004, opacity, float(s["id"]), float(self._transform_row(s.get("transform"))))
            r[6, :3] = (max(s["size"] * occlusion_mod.SURFACE_OCCL_RADIUS / min(s.get("resolution", 1.0), 1.0), 1e-6),
                        float(-np.log(1.0 - min(max(opacity, 0.0), 0.9999))),
                        1.0 if s["count"] and s.get("occlude", True) else 0.0)
        return rows

    def _upload_surface_table(self, source, moved=None):
        """Surface table and surface numbers per corner for this frame. source: the list the viewport passed -
        the same list as in the last frame (camera move) means the same values. moved: the same list, only these
        surfaces stand elsewhere (new transform of their object) - only their rows are computed anew."""
        surfaces = self._surfaces
        counts = [(s["first"], s["room"]) for s in surfaces]  # (the regions: number of the surface per corner)
        if self._slot_buf is None or self._slot_buf[2] != counts:
            data = np.zeros(self._surface_end, "f4")
            for k, (first, room) in enumerate(counts):
                data[first:first + room] = k
            if self._slot_buf is None or data.nbytes > self._slot_buf[1]:
                if self._slot_buf is not None:
                    for _vbo, vao, _slots in self._surface_vaos.values():  # hang on the old buffer
                        vao.release()
                    self._surface_vaos.clear()
                    self._slot_buf[0].release()
                cap = max(data.nbytes * 2, 1 << 14)
                self._slot_buf = (self.ctx.buffer(reserve=cap, dynamic=True), cap, counts)
            else:
                self._slot_buf = (self._slot_buf[0], self._slot_buf[1], counts)
            if data.nbytes:
                self._slot_buf[0].write(data)
        # (anchor and size of a surface stand in the world: with a new transform of an object its rows are written anew)
        extra = (theme.MATERIAL_SIZE_REF, theme.MATERIAL_SIZE_WEIGHT, common_mod.SURF_ROWS, self._transform_rev)
        last = self._surf_table
        same = last is not None and last[0] is source and last[1] == self.material_scale and last[3] == extra
        if same and not self.VERIFY_STROKES:
            return
        if moved is not None and last is not None and len(last[2]) == len(surfaces) and last[1] == self.material_scale \
                and last[3][:3] == extra[:3]:
            rows = last[2]
            if moved:
                rows[moved] = self._surface_rows([surfaces[k] for k in moved])
        else:
            rows = self._surface_rows(surfaces)
        if same:  # test check mode: the same list must yield the same values
            assert rows.shape == last[2].shape and np.array_equal(rows, last[2]), \
                "surface table: same list as in the last frame, but different values"
            return
        n = len(surfaces)
        blocks = (n + common_mod.SURF_ROWS - 1) // common_mod.SURF_ROWS
        height = common_mod.SURF_ROWS if blocks > 1 else max(64, 1 << int(np.ceil(np.log2(max(n, 1)))))
        size = (common_mod.SURF_COLS * blocks, height)
        if self._surf_tex is None or self._surf_tex.size != size:
            if self._surf_tex is not None:
                self._surf_tex.release()
            self._surf_tex = self.ctx.texture(size, 4, dtype="f4")
            self._surf_tex.filter = (moderngl.NEAREST, moderngl.NEAREST)
        grid = np.zeros((height, common_mod.SURF_COLS * blocks, 4), "f4")
        for b in range(blocks):
            part = rows[b * common_mod.SURF_ROWS:(b + 1) * common_mod.SURF_ROWS]
            grid[:len(part), b * common_mod.SURF_COLS:(b + 1) * common_mod.SURF_COLS] = part
        self._surf_tex.write(grid.tobytes())
        self._surf_table = (source, self.material_scale, rows, extra)

    def _upload_surfaces(self, surfaces):
        """Upload the surfaces of this frame. surfaces: [dict(verts, tris, id, material, tint, seed, state, grid_step,
        grid_alpha, grid_color, outlines, line, emphasis[, lage])]. lage: key of the object the net stands relative
        to (transform table); without it verts are world points.
        The same list as in the last frame: nothing. Another list: every entry that is the same dict as the one at
        its place last time is kept as it is (the viewport keeps the entry of a surface nothing has touched) - only
        the others are processed, and only their part of the buffer and their rows of the table are written."""
        if not surfaces:
            self._surfaces, self._surf_in, self._surface_blocks, self._surf_src = [], [], [], None
            return
        # the strongly smoothed normals (calm) only count in light with light steps: computed only then; when they
        # are needed for the first time, every surface is visited again (its block gets them)
        quiet = bool(self.light) and calm_for_bands(float(self.light.get("bands", 0))) > 0
        if quiet and not getattr(self, "_calm", False):
            self._surf_in, self._surf_src = [], None
        self._calm = quiet
        if surfaces is self._surf_src and self._surface_buf is not None and not self.VERIFY_STROKES:
            # the same list as in the last frame (camera move, gizmo drag of whole objects): no shape has changed. With
            # a new transform of an object only the rows of its surfaces are written anew (anchor and size in the world).
            moved = self._move_surfaces() if self._surf_src_transform != self._transform_rev else []
            self._surf_src_transform = self._transform_rev
            self._upload_surface_table(surfaces, moved)
            return
        changed = self._upload_surface_blocks(surfaces)
        if self.VERIFY_STROKES:
            self._check_surfaces()
        self._upload_surface_table(surfaces, changed)
        self._surf_src, self._surf_src_transform = surfaces, self._transform_rev

    def _check_surfaces(self):
        """Test check mode: every surface stands in its region of the buffer, the rest of the room is air (zeros);
        the regions do not overlap."""
        spans = sorted((e["first"], e["first"] + e["room"]) for e in self._surfaces)
        assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:])) and (not spans or spans[-1][1] <= self._surface_end)
        for e, c in zip(self._surfaces, self._surface_blocks):
            assert len(c) <= e["room"], "surface bigger than its room"
            gpu = np.frombuffer(self._surface_buf[0].read(size=e["room"] * 36, offset=e["first"] * 36), "f4")
            gpu = gpu.reshape(-1, 9)
            assert np.array_equal(gpu[:len(c)], c) and not gpu[len(c):].any(), f"surface {e.get('id')} in the buffer differs"

    @staticmethod
    def _world_box(lo, hi, m):
        """Box (lo, hi) of a net relative to its object in the world (m: 3x4 of its transform, None: it is the world)."""
        if m is None:
            return lo, hi
        box = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        box = box @ m[:, :3].T + m[:, 3]
        return box.min(axis=0), box.max(axis=0)

    def _move_surfaces(self):
        """Objects have a new transform, the surfaces are those of the last frame: place the boxes of their surfaces anew.
        -> indices of the surfaces concerned."""
        moved = []
        for k, s in enumerate(self._surfaces):
            m = self._transform_matrix(s.get("transform"))
            if m is s["m"]:
                continue
            lo, hi = self._world_box(s["lo0"], s["hi0"], m)
            s.update(m=m, lo=lo, hi=hi, anchor=(lo + hi) / 2, size=float(np.linalg.norm(hi - lo)))
            moved.append(k)
        return moved

    def _upload_surface_blocks(self, surfaces):
        """Vertex data of the surfaces -> indices of the entries that are new at their place, or None (another layout:
        everything was written). Per entry its block (position, normal, calm normal per corner) is remembered; an
        entry that is the same dict as last time keeps it. A new entry with the same arrays (only its coloring is
        another) finds its block again by them (_block_cache)."""
        old_in, old, old_blocks = self._surf_in, self._surfaces, self._surface_blocks
        same_n = len(old_in) == len(surfaces) and len(old) == len(surfaces) and self._surface_buf is not None
        todo = [k for k, s in enumerate(surfaces) if not (same_n and old_in[k] is s)]
        blocks, normals = self._block_cache, self._normal_cache
        if todo:
            counters.C["flaechen_neu"] += len(todo)  # (entries looked at anew - tests: a write costs what it touched)
            self._prefetch_normals([surfaces[k] for k in todo], normals, blocks)
        # nothing but the entries at todo is new, and no object stands elsewhere: only they are visited
        only = same_n and self._surf_src_transform == self._transform_rev
        space = [(e["first"], e["room"]) for e in old] if same_n else None  # (regions of last time: out may be old)
        out, chunks, changed = (old, list(old_blocks), []) if only else ([], [], [])
        new = set(todo)
        for k, s in (((k, surfaces[k]) for k in todo) if only else enumerate(surfaces)):
            m = self._transform_matrix(s.get("transform"))  # (net relative to its object: its box in the world)
            if k not in new:
                e, block = old[k], old_blocks[k]
                if m is not e["m"]:
                    lo, hi = self._world_box(e["lo0"], e["hi0"], m)
                    e.update(m=m, lo=lo, hi=hi, anchor=(lo + hi) / 2, size=float(np.linalg.norm(hi - lo)))
                    changed.append(k)
            else:
                verts, tris = s["verts"], s["tris"]
                bk = (id(verts), id(tris))
                hit = blocks.get(bk)
                if hit is None or hit[0] is not verts or hit[1] is not tris or (self._calm and not hit[5]):
                    flat = tris.reshape(-1)
                    basis = s.get("basis")  # copy of a generator (only offset): normals of the original, rotated along
                    if basis is not None:
                        ov, ot, m3, flip = basis
                        corner, calm = self._corner_data(ov, ot, normals)
                        corner, calm = corner @ m3.T, (calm @ m3.T if calm is not None else None)
                        if flip:  # mirrored: winding reversed (the corners of each triangle in new order)
                            corner = corner.reshape(-1, 3, 3)[:, [0, 2, 1]].reshape(-1, 3)
                            if calm is not None:
                                calm = calm.reshape(-1, 3, 3)[:, [0, 2, 1]].reshape(-1, 3)
                    else:
                        corner, calm = self._corner_data(verts, tris, normals, sid=s.get("id"))
                    block = np.empty((len(flat), 9), "f4")
                    block[:, :3], block[:, 3:6], block[:, 6:] = verts[flat], corner, corner if calm is None else calm
                    lo0, hi0 = (verts.min(axis=0), verts.max(axis=0)) if len(verts) else (np.zeros(3), np.zeros(3))
                    hit = (verts, tris, block, lo0, hi0, calm is not None)
                block = hit[2]
                lo, hi = self._world_box(hit[3], hit[4], m)
                e = dict(s, count=tris.size, lo=lo, hi=hi, anchor=(lo + hi) / 2,
                         size=float(np.linalg.norm(hi - lo)), lo0=hit[3], hi0=hit[4], m=m, block=hit)
                changed.append(k)
            if only:
                out[k], chunks[k] = e, block
            else:
                out.append(e)
                chunks.append(block)
        self._surf_in, self._surfaces, self._surface_blocks = list(surfaces), out, chunks
        if not todo:
            return changed
        # (found again by their arrays: the blocks of the surfaces of this frame, nothing older)
        self._block_cache = {(id(e["block"][0]), id(e["block"][1])): e["block"] for e in out}
        if len(normals) > 4 * len(out) + 1024:
            lru.trim(normals, 2 * len(out) + 512)
        # Every surface has a region with air in the buffer (like the strokes, _Spur): a changed surface whose corners
        # fit into its room is written into its place, the rest of its room as degenerate triangles (zeros) - a drag
        # whose nets get a few rows more or less writes only these surfaces, not the whole buffer.
        # A surface that outgrows its room gets a new region at the end (its old one is dead: zeros); everything is laid
        # anew only when the buffer is full or more than half of it is dead.
        if same_n:
            end, tot = self._surface_end, self._surface_dead
            for k in todo:
                first, room = space[k]
                if len(chunks[k]) > room:
                    self._surface_buf[0].write(np.zeros((room, 9), "f4"), offset=first * 36)
                    tot += room
                    first, room = end, strokes_mod._air(len(chunks[k]), 3)
                    end += room
                out[k]["first"], out[k]["room"] = first, room
            if end * 36 <= self._surface_buf[2] and 2 * tot <= end:
                self._surface_end, self._surface_dead = end, tot
                up = [k for k in todo if old_blocks[k] is not chunks[k] or space[k] != (out[k]["first"], out[k]["room"])]
                for k in up:
                    e, c = out[k], chunks[k]
                    if len(c) < e["room"]:
                        c = np.concatenate([c, np.zeros((e["room"] - len(c), c.shape[1]), "f4")])
                    self._surface_buf[0].write(c, offset=e["first"] * 36)
                if up:
                    counters.C["flaechen_upload"] += len(up)
                    self._surface_geo_rev += 1
                return changed
        counters.C["flaechen_upload"] += len(surfaces)
        self._surface_geo_rev += 1
        first, chunk_parts = 0, []
        for e, c in zip(out, chunks):
            e["first"], e["room"] = first, strokes_mod._air(len(c), 3)
            first += e["room"]
            chunk_parts += [c, np.zeros((e["room"] - len(c), 9), "f4")]
        self._surface_end, self._surface_dead = first, 0
        data = np.concatenate(chunk_parts)
        if self._surface_buf is None or data.nbytes > self._surface_buf[2]:
            if self._surface_buf is not None:
                self._surface_buf[1].release()
                self._surface_buf[0].release()
            cap = max(data.nbytes * 2, 1 << 16)
            vbo = self.ctx.buffer(reserve=cap, dynamic=True)
            vao = self.ctx.vertex_array(self.material_prog, [(vbo, "3f 3f 3f", "in_pos", "in_normal", "in_calm")])
            self._surface_buf = (vbo, vao, cap)
        self._surface_buf[0].write(data)
        return None

    def _prefetch_normals(self, surfaces, previous, blocks):
        """Normals of all shapes that would have to be recomputed shortly, in advance and in parallel (independent per shape, numpy releases
        the Python lock on large computations) - e.g. after extruding many surfaces: hundreds of new shapes.
        Result lands in previous; _corner_data finds it there. Rotated copies (rigid) stay when rotating along."""
        jobs = []
        quiet = getattr(self, "_calm", False)
        by_sid = self.__dict__.get("_normal_by_sid", {})
        for s in surfaces:
            verts, tris = s["verts"], s["tris"]
            if s.get("basis") is not None:
                continue
            bk = (id(verts), id(tris))
            hit = blocks.get(bk)
            if hit is not None and hit[0] is verts and hit[1] is tris and (hit[5] or not quiet):
                continue
            hit = previous.get(bk)
            if hit is not None and hit[0] is verts and hit[1] is tris and (hit[3] is not None or not quiet):
                continue
            old = by_sid.get(s.get("id"))
            if old is not None and old[1].shape == tris.shape and _rigid_rotation(old[0], verts) is not None:
                continue
            jobs.append((verts, tris))
        if len(jobs) < PARALLEL_MIN:
            return
        def work(job):
            verts, tris = job
            flat = tris.reshape(-1)
            corner, split = _corner_normals(verts, tris)
            corner, split = corner.reshape(-1, 3), split.reshape(-1, 1)
            calm = _calm_normals(verts, tris)[flat] * (1 - split) + corner * split if quiet else None
            return (verts, tris, corner, calm)
        for hit in _pool().map(work, jobs):
            previous[(id(hit[0]), id(hit[1]))] = hit

    def _corner_data(self, verts, tris, previous, sid=None):
        """(corner normals, smoothed normals) per triangle corner (N*3, 3) of a shape - taken over from previous
        (last upload) if the same arrays, otherwise computed. Light normals per corner (folds stay
        hard); the strongly smoothed ones (light steps) yield to the corner normal at a fold, otherwise the
        smoothing would blur the fold. The smoothed normals are None unless light with light steps is on (self._ruhig):
        only that light reads them."""
        k = (id(verts), id(tris))
        hit = previous.get(k)
        quiet = getattr(self, "_calm", False)
        if hit is not None and hit[3] is None and quiet:
            hit = None  # remembered without the calm normals that light steps need
        if hit is None or hit[0] is not verts or hit[1] is not tris:
            by_sid = self.__dict__.setdefault("_normal_by_sid", {})
            old = by_sid.get(sid) if sid is not None else None
            rot = _rigid_rotation(old[0], verts) if old is not None and (
                old[1] is tris or old[1].shape == tris.shape and np.array_equal(old[1], tris)) else None
            if rot is not None and (old[3] is not None or not quiet):
                # same shape, only rotated/shifted/uniformly scaled: rotate normals along
                hit = (verts, tris, old[2] @ rot.T, old[3] @ rot.T if old[3] is not None else None)
            else:
                flat = tris.reshape(-1)
                corner, split = _corner_normals(verts, tris)
                corner, split = corner.reshape(-1, 3), split.reshape(-1, 1)
                calm = _calm_normals(verts, tris)[flat] * (1 - split) + corner * split if quiet else None
                hit = (verts, tris, corner, calm)
        if sid is not None:
            self.__dict__.setdefault("_normal_by_sid", {})[sid] = hit
        previous[k] = hit
        return hit[2], hit[3]

    def _draw_materials(self, vp):
        """Surfaces opaque with their material. What is in front is told by the coverage map; X-Ray: first the hidden things softly,
        above them the frontmost layer with the opacity of the slider."""
        if not self._surfaces:
            return
        prog = self.material_prog
        prog["vp"].write(common_mod._mat_bytes(vp))
        prog["bias"].value = 0.0
        prog["stain"].value = float(theme.STAIN_STRENGTH)
        prog["mono"].value = 0.0 if theme.COLOR_VIEW else 1.0
        prog["front_alpha"].value = self._xray_front
        self._light_uniforms(prog, surface=True)
        bands = float(self.light.get("bands", 0)) if self.light else 0.0
        prog["calm"].value = calm_for_bands(bands)
        self._occl_uniforms(prog)
        prog["lift_min"].value = 3.0 * getattr(self, "_shadow_texel", 0.0)
        vao = self._surface_vao(prog)
        total = self._surface_corners()
        # first hidden things (shine through see-through surfaces or in X-Ray), above them the frontmost layer - the one with
        # depth test: where two surfaces both count as front at the outline, it decides per sample (smooth edges)
        for layer in (0.0, 1.0):
            prog["layer"].value = layer
            if layer > 0.5:
                self.ctx.enable_only(moderngl.DEPTH_TEST | moderngl.BLEND)
                self._depth_mask(True)
                self._gl.glClear(common_mod.GL_DEPTH_BUFFER_BIT)
            vao.render(moderngl.TRIANGLES, vertices=total)  # all surfaces at once (surface table)
            counters.C["zeichenaufrufe"] += 1
        self._gl.glClear(common_mod.GL_DEPTH_BUFFER_BIT)  # the strokes afterwards bring their own depth
        self.ctx.enable_only(moderngl.BLEND)


# sibling modules used at call time (imported last: they import names from this module)
from . import common as common_mod  # noqa: E402
from . import occlusion as occlusion_mod  # noqa: E402
from . import strokes as strokes_mod  # noqa: E402
