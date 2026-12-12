"""Shared pieces of the OpenGL rendering: GL constants, texture units, the transform table, paper and noise
shader libraries, background shaders (paper, infinite plane, pictures, flat planes) and the matrices.
(Part of the renderer: sketch_machine/renderer.py assembles Renderer from these mixins.)"""
import math

import moderngl
import numpy as np


# Scatter (geometry.Scatter): the prototype is drawn once per instance - per instance the three rows of its placement
# (object point = A·p + b) come as attributes; instanced = 0 (every other draw) leaves the point as it is
PLACED_LIB = """
uniform float instanced;
in vec4 i_r0;
in vec4 i_r1;
in vec4 i_r2;
vec4 placed(vec3 p) {
    vec4 q = vec4(p, 1.0);
    return instanced > 0.5 ? vec4(dot(i_r0, q), dot(i_r1, q), dot(i_r2, q), 1.0) : q;
}
"""


PICTURE_UNIT = 13  # texture unit of the projected images
HDRI_UNIT = 14  # texture unit of the HDRI background


SURF_UNIT = 12  # texture unit of the surface table (SURF_DATA)


SURF_COLS = 7  # texels per surface in the table


TRANSFORM_UNIT = 10  # texture unit of the transform table (TRANSFORM_LIB)


TRANSFORM_COLS = 8  # texels per object in the transform table


SURF_ROWS = 4096  # this many surfaces stacked, then the next column group (tests: small, checks the wrap)


# Surface table: all surfaces live in ONE buffer and are drawn with ONE call per pass. What differs per
# surface (material, coloring, state ...) is in a data texture, one row per surface;
# each corner carries the number of its surface (in_slot). Before: one call per surface and pass, each preceded by a
# dozen uniforms (harbor 11.11.: 944 surfaces, 3,868 calls per frame).
#   0: tint.rgb, material     1: anchor.xyz, tex_scale     2: offset.xyz, grid_step     3: state
#   4: grid_color.rgb, grid_alpha     5: lift, opacity, id, row in the transform table     6: coverage radius, opacity value, covers?
SURF_DATA = """
uniform sampler2D surf_data;
uniform int surf_rows;
vec4 surf(int slot, int col) {
    return texelFetch(surf_data, ivec2(col + %d * (slot / surf_rows), slot %% surf_rows), 0);
}
""" % SURF_COLS


# Transform table (PLAN_2, step D): strokes and surfaces live on the GPU in coordinates RELATIVE TO THEIR OBJECT; where the
# object stands (its transform: rotation, size, place) is one row of a data texture. Each stroke vertex (in_lage) and each
# surface (surface table, column 5) names its row. Moving, rotating or scaling an object rewrites this one row - no
# vertex is uploaded. Row 0 is "no object": the points are world points (previews, copies of generators).
#   0-2: rows of the 3x4 matrix local -> world     3: size (cube root of |det|: factor of the stroke widths)
#   4-6: rows of the normal matrix (inverse transpose)
TRANSFORM_LIB = """
uniform sampler2D lage_data;
vec3 lage_point(int row, vec3 p) {
    vec4 a = texelFetch(lage_data, ivec2(0, row), 0);
    vec4 b = texelFetch(lage_data, ivec2(1, row), 0);
    vec4 c = texelFetch(lage_data, ivec2(2, row), 0);
    return vec3(dot(a.xyz, p) + a.w, dot(b.xyz, p) + b.w, dot(c.xyz, p) + c.w);
}
vec3 lage_normal(int row, vec3 n) {  // direction of a normal in the world, its length stays
    float len = length(n);
    if (len < 1e-9) return n;
    vec3 m = vec3(dot(texelFetch(lage_data, ivec2(4, row), 0).xyz, n), dot(texelFetch(lage_data, ivec2(5, row), 0).xyz, n),
                  dot(texelFetch(lage_data, ivec2(6, row), 0).xyz, n));
    float l = length(m);
    return l > 1e-12 ? m * (len / l) : n;
}
float lage_size(int row) {
    return texelFetch(lage_data, ivec2(3, row), 0).x;
}
"""


PLANE_DEPTH_BIAS = 2e-5  # plane depth minimally to the back: strokes on the plane stay clearly in front


GL_MULTISAMPLE = 0x809D


# blend color normally but add up alpha: otherwise the image alpha drops below 1 and Qt
# mixes the window with the light background (semi-transparent surfaces would get lighter instead of see-through)
GL_DEPTH_BUFFER_BIT = 0x100


GL_POINT_SPRITE = 0x8861


BLEND_OVER = (moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA, moderngl.ONE, moderngl.ONE)


NOISE = """
// Noise for paper and pencil structure (hash without a texture, stable on all drivers)
float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
float vnoise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash12(i), hash12(i + vec2(1.0, 0.0)), f.x),
               mix(hash12(i + vec2(0.0, 1.0)), hash12(i + vec2(1.0, 1.0)), f.x), f.y);
}
"""


PAPER_LIB = """
// 3D noise (for the view sphere of the background)
float hash13(vec3 p3) {
    p3 = fract(p3 * 0.1031);
    p3 += dot(p3, p3.zyx + 31.32);
    return fract((p3.x + p3.y) * p3.z);
}
float vnoise3(vec3 p) {
    vec3 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = mix(mix(hash13(i), hash13(i + vec3(1, 0, 0)), f.x), mix(hash13(i + vec3(0, 1, 0)), hash13(i + vec3(1, 1, 0)), f.x), f.y);
    float b = mix(mix(hash13(i + vec3(0, 0, 1)), hash13(i + vec3(1, 0, 1)), f.x), mix(hash13(i + vec3(0, 1, 1)), hash13(i + vec3(1, 1, 1)), f.x), f.y);
    return mix(a, b, f.z);
}
// Paper on a surface, p in world units. fw = world size of one pixel: details that would be smaller
// than a pixel are faded out (otherwise it flickers when zooming out)
float paper2(vec2 p, float fw) {
    float blotch = vnoise(p * 0.7) - 0.5;
    float fibers = (vnoise(p * vec2(26.0, 5.0)) + vnoise(p * vec2(5.0, 26.0) + 41.0)) * 0.5 - 0.5;
    float tooth = vnoise(p * 70.0) - 0.5;
    fibers *= 1.0 - smoothstep(0.02, 0.08, fw);
    tooth *= 1.0 - smoothstep(0.008, 0.03, fw);
    return blotch * 0.04 + fibers * 0.6 + tooth * 0.7;  // Blotches only subliminal now
}
// triplanar: projected from three directions, blended by the surface normal
float paper_triplanar(vec3 p, vec3 n, float fw) {
    vec3 w = pow(abs(n), vec3(4.0));
    w /= max(w.x + w.y + w.z, 1e-6);
    return paper2(p.yz, fw) * w.x + paper2(p.zx + 13.0, fw) * w.y + paper2(p.xy + 29.0, fw) * w.z;
}
"""


SHADOW_LIB = """
uniform float bands;  // light steps: 0 = continuous, otherwise this many brightness steps (cel shading)
float band(float x) {
    if (bands < 1.5) return x;
    return floor(clamp(x, 0.0, 1.0) * (bands - 1.0) + 0.5) / (bands - 1.0);
}
uniform float shadow_on;
uniform mat4 shadow_vp;
uniform sampler2D shadow_map;
uniform float shadow_bias;
uniform float shadow_lift;  // world distance towards the sun by which lines are checked
uniform vec3 shadow_haze;   // atmosphere.shadow_haze: optical depth to the sun at the base, falloff, base height (x = 0: none)
float haze_soft(vec3 world) {
    // how much of the sunlight the haze column above this point (towards the sun) has scattered:
    // 0 clear ... 1 only diffuse light (no shadow) - a thin low layer keeps near shadows, deep thick fog removes them
    if (shadow_haze.x <= 0.0) return 0.0;
    float tau = shadow_haze.x * exp(clamp(-shadow_haze.y * (world.y - shadow_haze.z), -60.0, 60.0));
    return 1.0 - exp(-tau);
}
float in_shadow(vec3 world) {
    // Sun shadow map: is something between this point and the sun? (3x3 averaged: soft edges; in haze softer and
    // weaker, in thick fog gone)
    if (shadow_on < 0.5) return 0.0;
    vec4 sp = shadow_vp * vec4(world, 1.0);
    vec3 q = sp.xyz / sp.w * 0.5 + 0.5;
    if (q.x <= 0.0 || q.x >= 1.0 || q.y <= 0.0 || q.y >= 1.0 || q.z >= 1.0) return 0.0;
    float soft = haze_soft(world);
    vec2 texel = 1.0 / vec2(textureSize(shadow_map, 0)) * (1.0 + %(spread)s * soft);
    float hit = 0.0;
    for (int i = -1; i <= 1; i++)
        for (int j = -1; j <= 1; j++)
            hit += q.z - shadow_bias > texture(shadow_map, q.xy + vec2(i, j) * texel).r ? 1.0 : 0.0;
    return hit / 9.0 * (1.0 - soft);
}
uniform float dome;  // share of the sky light (dome light): shapes stay readable in shadow too
vec3 sun_and_sky(vec3 n, float sun_part, vec3 sky) {
    // sun_part: sunlight including shadow; plus light from the whole sky - full at the top, less towards the bottom, slightly blue
    float up = band(0.5 + 0.5 * n.y);
    return mix(vec3(sun_part), up * mix(vec3(1.0), sky, 0.5), dome);
}
""" % {"spread": "5.0"}  # (blur at full haze in texel spacings)


LOOK_LIB = """
uniform float look_real;      // 1: realistic look (look.py) - only where the light is on
uniform float look_exposure;  // 2^EV
uniform vec3 look_sun;        // linear irradiance of the sun
uniform vec3 look_zen;        // sky light from straight above
uniform vec3 look_hor;        // sky light from the horizon
uniform vec3 look_ground;     // light bounced from the ground (undersides)
vec3 look_aces(vec3 x) {
    return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0);
}
vec3 look_srgb(vec3 c) {
    return mix(12.92 * c, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c));
}
vec3 look_shade(vec3 albedo, vec3 n, float sun_part) {
    // albedo linear; sun_part: n.l with the shadow; the sky as a hemisphere (zenith -> horizon), below it the ground
    float up = clamp(n.y, -1.0, 1.0);
    vec3 sky = mix(look_hor, look_zen, max(up, 0.0));
    vec3 e = look_sun * sun_part + mix(look_ground, sky, smoothstep(-0.6, 0.6, up));
    return look_srgb(look_aces(albedo * e * look_exposure));
}
"""


OCCL_VIEW = """
uniform vec3 eye;
uniform vec3 view_back;
uniform float ortho;
"""


OCCL_LIB = """
uniform sampler2D occl_map;  // per pixel: distance of the front-most covering layer, |cos| view/normal, radius, surface id
uniform float occl_on;
uniform float xray_behind;   // hidden: 0 = invisible, X-Ray: soft (opacity)
uniform vec3 occl_tol;       // tolerance in radii: own surface, unknown, other surface
uniform sampler2D occl_acc;  // opacity of the front-most layer per pixel (summed up as -log(1 - a))
uniform float occl_min;      // from this opacity on it covers (0: do not check opacity)
bool occl_dense_at(ivec2 q) {
    return occl_min <= 0.0 || 1.0 - exp(-texelFetch(occl_acc, q, 0).r) >= occl_min;
}
bool occl_dense() { return occl_dense_at(ivec2(gl_FragCoord.xy)); }
// front-most covering layer in the 3x3 neighbourhood (at the outline of a surface the pixel centre often lies just beside it - without
// the neighbourhood hidden things would show through there as dots); returns the map there and writes its position to q
vec4 occl_front(out ivec2 q) {
    ivec2 c = ivec2(gl_FragCoord.xy);
    ivec2 size = textureSize(occl_map, 0);
    vec4 best = texelFetch(occl_map, c, 0);
    q = c;
    for (int i = -1; i <= 1; i++)
        for (int j = -1; j <= 1; j++) {
            ivec2 t = clamp(c + ivec2(i, j), ivec2(0), size - 1);
            vec4 m = texelFetch(occl_map, t, 0);
            if (m.b > 0.0 && (best.b <= 0.0 || m.r < best.r) && occl_dense_at(t)) {
                best = m;
                q = t;
            }
        }
    return best;
}
float view_dist(vec3 p) { return ortho > 0.5 ? dot(eye - p, view_back) : length(p - eye); }
// 1.0: in front or on the front-most surface; otherwise xray_behind. owners: surface ids p belongs to (-1 = none),
// other: tolerance towards other surfaces (radii)
float cover_t(vec3 p, vec4 owners, float other) {
    if (occl_on < 0.5) return 1.0;
    ivec2 q;
    vec4 m = occl_front(q);
    if (m.b <= 0.0 || !occl_dense_at(q)) return 1.0;  // nothing covers here (or only thinly)
    float d = view_dist(p);
    float diff = d - m.r;
    float eps = 2e-5 * abs(d);
    if (diff <= eps) return 1.0;
    bool own = m.a >= 0.0 && any(equal(owners, vec4(m.a)));
    bool known = m.a >= 0.0 && max(max(owners.x, owners.y), max(owners.z, owners.w)) >= 0.0;
    float tol = own ? occl_tol.x : (known ? other : occl_tol.y);
    // measure perpendicular to the surface (view angle does not matter), along the view at most a few radii
    if (diff * m.g <= tol * m.b + eps && diff <= (own ? 4.0 : 2.0) * m.b) return 1.0;
    // behind: as far as the front-most layer lets through (covering surface: nothing; X-Ray: soft)
    return max(xray_behind, exp(-texelFetch(occl_acc, q, 0).r));
}
float cover(vec3 p, vec4 owners) { return cover_t(p, owners, occl_tol.z); }
// Opacity pass: does p belong to the front-most layer exactly at its pixel? Not in the 3x3 neighbourhood like cover() - at
// every depth edge (a nearer part in the neighbouring pixel) the rear side would otherwise drop out, have no opacity there,
// and what lies behind would show through as speckles (dense meshes: edges everywhere)
bool front_here(vec3 p, vec4 owners) {
    if (occl_on < 0.5) return true;
    vec4 m = texelFetch(occl_map, ivec2(gl_FragCoord.xy), 0);
    if (m.b <= 0.0) return true;
    float d = view_dist(p);
    float diff = d - m.r;
    float eps = 2e-5 * abs(d);
    if (diff <= eps) return true;
    bool own = m.a >= 0.0 && any(equal(owners, vec4(m.a)));
    bool known = m.a >= 0.0 && max(max(owners.x, owners.y), max(owners.z, owners.w)) >= 0.0;
    float tol = own ? occl_tol.x : (known ? occl_tol.z : occl_tol.y);
    return diff * m.g <= tol * m.b + eps && diff <= (own ? 4.0 : 2.0) * m.b;
}
// Surfaces among each other: visible if it is in front at any pixel of the 3x3 neighbourhood - at the outline of a surface in front
// of it the depth test per sample decides (anti-aliasing) instead of paper showing through there
float cover_at(vec3 p, vec4 owners, ivec2 q) {
    vec4 m = texelFetch(occl_map, q, 0);
    if (m.b <= 0.0 || !occl_dense_at(q)) return 1.0;
    float d = view_dist(p);
    float diff = d - m.r;
    float eps = 2e-5 * abs(d);
    if (diff <= eps) return 1.0;
    bool own = m.a >= 0.0 && any(equal(owners, vec4(m.a)));
    bool known = m.a >= 0.0 && max(max(owners.x, owners.y), max(owners.z, owners.w)) >= 0.0;
    float tol = own ? occl_tol.x : (known ? occl_tol.z : occl_tol.y);
    if (diff * m.g <= tol * m.b + eps && diff <= (own ? 4.0 : 2.0) * m.b) return 1.0;
    return max(xray_behind, exp(-texelFetch(occl_acc, q, 0).r));
}
float cover_edge(vec3 p, vec4 owners) {
    if (occl_on < 0.5) return 1.0;
    ivec2 c = ivec2(gl_FragCoord.xy);
    ivec2 size = textureSize(occl_map, 0);
    float v = 0.0;
    for (int i = -1; i <= 1; i++)
        for (int j = -1; j <= 1; j++)
            v = max(v, cover_at(p, owners, clamp(c + ivec2(i, j), ivec2(0), size - 1)));
    return v;
}
// Drawing aids: does p lie on or behind the front-most surface? Then it is drawn in front of the surface
// and covered by it (soft at the edges, invisible inside)
uniform float aid_pass;  // 0: pass under the surfaces, 1: above them (in front of or without a surface, glaze of the active plane)
// Opacity of the front-most layer here (0 = no surface): inactive drawing aids in front fade out by that much
float front_opacity() {
    if (occl_on < 0.5) return 0.0;
    if (texelFetch(occl_map, ivec2(gl_FragCoord.xy), 0).b <= 0.0) return 0.0;
    return 1.0 - exp(-texelFetch(occl_acc, ivec2(gl_FragCoord.xy), 0).r);
}
bool on_layer(vec3 p) {
    if (occl_on < 0.5) return false;
    vec4 m = texelFetch(occl_map, ivec2(gl_FragCoord.xy), 0);
    return m.b > 0.0 && view_dist(p) > m.r - occl_tol.x * m.b;
}
"""


# Atmosphere (atmosphere.py): exponential height fog per pixel, over every visible colour. Uniforms set by
# Renderer._fog_uniforms; fog_a.x <= 0: off. Names all start with fog_ (no clash with eye, sun_col … of the programs).
FOG_LIB = """
uniform vec4 fog_a;       // density (1/m), falloff (1/m), base height, start distance
uniform vec4 fog_b;       // haze colour, highest opacity
uniform vec4 fog_glow;    // sun glow colour (times its strength), exponent
uniform vec3 fog_sun;     // direction to the sun
uniform vec3 fog_eye;     // camera position
uniform vec3 fog_back;    // the camera looks along -fog_back
uniform float fog_ortho;  // 1: orthographic view
float fog_shape(float x) {  // (1 - exp(-x)) / x, steady at 0
    return abs(x) < 1e-4 ? 1.0 - 0.5 * x : (1.0 - exp(-x)) / x;
}
vec3 fog_tint(vec3 dir) {
    return fog_b.rgb + fog_glow.rgb * pow(max(dot(dir, fog_sun), 0.0), fog_glow.w);
}
float fog_amount(vec3 p, out vec3 dir) {
    // orthographic: the eye is a point in the camera's plane straight in front of p (haze by depth from there, as a
    // perspective camera at the same place would see it; the view volume itself reaches far in front of the camera)
    vec3 e = fog_ortho > 0.5 ? p + fog_back * max(dot(fog_eye - p, fog_back), 0.0) : fog_eye;
    vec3 d = p - e;
    float len = length(d);
    dir = d / max(len, 1e-6);
    float far = len - fog_a.w;
    if (fog_a.x <= 0.0 || far <= 0.0) return 0.0;
    float sy = e.y + d.y * (fog_a.w / max(len, 1e-6));  // the ray starts at the start distance
    float tau = fog_a.x * exp(clamp(-fog_a.y * (sy - fog_a.z), -60.0, 60.0)) * far
              * fog_shape(clamp(fog_a.y * (p.y - sy), -60.0, 60.0));
    return min(1.0 - exp(-max(tau, 0.0)), fog_b.a);
}
vec3 fogged(vec3 rgb, vec3 p) {
    vec3 dir;
    float k = fog_amount(p, dir);
    return k > 0.0 ? mix(rgb, fog_tint(dir), k) : rgb;
}
vec3 fog_sky(vec3 rgb, vec3 dir) {  // a ray into the distance: the paper behind everything
    if (fog_a.x <= 0.0) return rgb;
    // upward: the haze left above the camera; downward the ray meets the (endless) layer: full - softly over a few
    // degrees around the horizon, otherwise a camera above a low morning fog sees a hard line across the paper
    float up = max(dir.y, 0.0) + 1e-3;
    float sy = fog_eye.y + up * fog_a.w;
    float tau = fog_a.x * exp(clamp(-fog_a.y * (sy - fog_a.z), -60.0, 60.0)) / max(fog_a.y * up, 1e-6);
    float k = mix(min(1.0 - exp(-tau), fog_b.a), fog_b.a, smoothstep(0.03, -0.08, dir.y));
    return mix(rgb, fog_tint(dir), k);
}
"""


PICTURE_FS = """
#version 330
uniform mat4 picture_m;
uniform sampler2D picture;
uniform vec3 eye;
uniform vec3 view_back;
uniform float ortho;
uniform vec4 owner;
uniform float under;
in vec3 v_world;
out vec4 f_color;
""" + "%OCCL%" + FOG_LIB + """
void main() {
    vec4 c = picture_m * vec4(v_world, 1.0);
    if (c.w <= 0.0) discard;
    vec2 uv = c.xy / c.w * 0.5 + 0.5;
    vec4 tex = texture(picture, uv);
    if (any(lessThan(uv, vec2(0.0))) || any(greaterThan(uv, vec2(1.0)))) discard;
    float vis = cover(v_world, owner);
    if (vis <= 0.0) discard;
    f_color = vec4(fogged(tex.rgb, v_world), tex.a * vis);
}
"""


FLAT_VS = """
#version 330
uniform mat4 vp;
uniform float bias;  // > 0: minimally backwards (depth pass of the planes)
in vec3 in_pos;
out vec3 v_world;
void main() {
    v_world = in_pos;
    vec4 c = vp * vec4(in_pos, 1.0);
    gl_Position = vec4(c.xy, c.z + bias * c.w, c.w);
}
"""


# thin lines relative to an object (outlines of surfaces): its row of the transform table as a uniform
OUTLINE_VS = FLAT_VS.replace("uniform mat4 vp;", TRANSFORM_LIB + "uniform mat4 vp;\nuniform int lage_row;").replace(
    "v_world = in_pos;\n    vec4 c = vp * vec4(in_pos, 1.0);",
    "v_world = lage_row > 0 ? lage_point(lage_row, in_pos) : in_pos;\n    vec4 c = vp * vec4(v_world, 1.0);")


assert "lage_point(lage_row" in OUTLINE_VS


FLAT_FS = """
#version 330
uniform vec4 color;
uniform float grain;  // tracing paper: paper structure in the fill (fixed on the plane)
uniform vec3 eye;
uniform vec3 view_back;
uniform float ortho;
uniform float milk;   // milkier under a flat view (like real tracing paper)
uniform vec4 owner;   // plane/drawing surface (for the coverage map)
uniform float under;  // on a surface: this opacity (glaze of the plane, 0 = gone), < 0 = unchanged
uniform float soft;   // 1: uninvolved plane (neither drawing plane nor selected) - also IN FRONT of a surface only the glaze
in vec3 v_world;
out vec4 f_color;
""" + NOISE + PAPER_LIB + OCCL_LIB + FOG_LIB + """
void main() {
    // Derivatives before every discard (afterwards they are undefined in the neighbouring pixels: black pixels at the surface edge)
    vec3 cr = cross(dFdx(v_world), dFdy(v_world));
    vec3 n = length(cr) > 1e-20 ? normalize(cr) : vec3(0.0, 1.0, 0.0);
    float fw_w = length(fwidth(v_world));
    float vis = cover(v_world, owner);  // drawing aids behind a surface: gone (X-Ray: soft)
    if (vis <= 0.0) discard;
    float tex = 0.0;
    float a = color.a;
    if (grain > 0.0) {
        tex = paper_triplanar(v_world, n, fw_w);
        vec3 view = ortho > 0.5 ? view_back : normalize(eye - v_world);
        a = min(a * (1.0 + milk * (1.0 - abs(dot(n, view)))), 1.0);
    }
    bool low = on_layer(v_world);
    if (aid_pass < 0.5) {
        if (!low) discard;  // under the surfaces: only what lies on/behind them
    } else if (low) {
        if (under <= 0.0) discard;  // above a surface only the glaze of the plane
        a = under;
    } else if (under <= 0.0) {
        a *= 1.0 - front_opacity();  // without glaze in front of a surface: does not cover it
    } else if (soft > 0.5) {
        a = mix(a, under, front_opacity());  // uninvolved in front of a surface: only the glaze, in front of the paper full
    }
    if (a <= 0.0) discard;
    f_color = vec4(fogged(color.rgb * (1.0 + grain * 0.06 * tex), v_world), a * vis);
}
"""


INFINITE_FS = """
#version 330
uniform vec3 origin;
uniform vec3 axis_u;
uniform vec3 axis_v;
uniform vec2 half_size;   // core (the visible rectangle): the normal plane draws there
uniform float has_core;   // 0: base grid without core (everywhere)
uniform vec2 tile_size;   // tile size
uniform vec2 tile_offset; // tile borders: edges of the core (plane) or through the origin (base grid)
uniform vec2 grid_step;
uniform vec4 fill;        // milk: colour + opacity
uniform vec3 line;
uniform float grid_alpha;
uniform float tile_alpha; // tiles in the size of the plane (rectangle repeats)
uniform vec3 eye;
uniform vec3 view_back;
uniform float ortho;
uniform float reach;      // fade out up to this distance
uniform vec4 owner;
in vec3 v_world;
out vec4 f_color;
""" + OCCL_LIB + FOG_LIB + """
void main() {
    vec3 d = v_world - origin;
    float s = dot(d, axis_u), t = dot(d, axis_v);
    vec2 g = vec2(s, t) / grid_step;
    vec2 fw = max(fwidth(g), vec2(1e-6));  // derivatives before every discard
    vec2 k = (vec2(s, t) + tile_offset) / tile_size;
    vec2 kw = max(fwidth(k), vec2(1e-6));
    float vis = cover(v_world, owner);
    if (vis <= 0.0 || on_layer(v_world) != (aid_pass < 0.5)) discard;
    vis *= 1.0 - front_opacity();  // in front of a surface: does not cover it
    if (has_core > 0.5 && abs(s) < half_size.x && abs(t) < half_size.y) discard;
    vec2 f = abs(fract(g - 0.5) - 0.5) / fw;
    float lines = (1.0 - min(min(f.x, f.y), 1.0)) * (1.0 - smoothstep(0.12, 0.45, max(fw.x, fw.y)));
    vec2 kf = abs(fract(k - 0.5) - 0.5) / kw;
    float tiles = (1.0 - min(min(kf.x, kf.y), 1.0)) * (1.0 - smoothstep(0.12, 0.45, max(kw.x, kw.y)));
    vec3 n = normalize(cross(axis_u, axis_v));
    vec3 view = ortho > 0.5 ? view_back : normalize(eye - v_world);
    float dist = ortho > 0.5 ? length(vec2(s, t)) : length(v_world - eye);
    float fade = (1.0 - smoothstep(reach * 0.12, reach, dist)) * smoothstep(0.02, 0.3, abs(dot(n, view)));
    float ink = max(grid_alpha * lines, tile_alpha * tiles);
    float a = (fill.a + ink) * fade * vis;
    if (a < 0.002) discard;
    f_color = vec4(fogged(mix(fill.rgb, line, min(1.0, ink / max(a / max(fade, 1e-6), 1e-6))), v_world), a);
}
"""


PAPER_VS = """
#version 330
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);  // one triangle over the whole screen
    gl_Position = vec4(p * 2.0 - 1.0, 0.999, 1.0);
}
"""


PAPER_FS = """
#version 330
uniform vec3 paper;
uniform vec2 size;
uniform float stain;
uniform float grain;
uniform float vignette;
uniform vec3 cam_right;   // camera basis: the paper lies on a sphere around the camera
uniform vec3 cam_up;
uniform vec3 cam_back;
uniform float view_tan;   // tan(half the opening angle), also orthographic (then it only turns along)
out vec4 f_color;
""" + NOISE + PAPER_LIB + FOG_LIB + """
void main() {
    vec2 ndc = gl_FragCoord.xy / size * 2.0 - 1.0;
    vec3 dir = normalize(-cam_back + ndc.x * view_tan * (size.x / size.y) * cam_right + ndc.y * view_tan * cam_up);
    // Structure on the view sphere: 3D noise on the direction, without seams and poles
    float blotch = vnoise3(dir * 3.0) * 0.6 + vnoise3(dir * 7.0 + 5.0) * 0.4 - 0.5;   // large, soft blotches
    float fibers = (vnoise3(dir * vec3(380.0, 70.0, 380.0)) + vnoise3(dir * vec3(70.0, 380.0, 70.0) + 9.0)) * 0.5 - 0.5;
    float tooth = vnoise3(dir * 1300.0) - 0.5;                                        // grain
    vec2 uv = gl_FragCoord.xy / size - 0.5;
    float shade = 1.0 + stain * 2.0 * blotch + grain * (0.9 * tooth + 0.6 * fibers);
    shade *= 1.0 - vignette * dot(uv, uv) * 1.6;
    f_color = vec4(fog_sky(paper, dir) * shade, 1.0);  // (the paper keeps its grain under the haze)
}
"""



# Sky mode (theme.sky, sky.py): instead of the paper the sky of the scene's sun - gradient zenith -> horizon, warmer on
# the sun's side, glow and disc around the sun, below the horizon a muted ground haze; a whisper of paper grain stays
SKY_FS = """
#version 330
uniform vec2 size;
uniform vec3 cam_right;
uniform vec3 cam_up;
uniform vec3 cam_back;
uniform float view_tan;
uniform float grain;
uniform vec3 sky_zenith;
uniform vec3 sky_horizon;
uniform vec3 sky_toward;
uniform vec3 sky_ground;
uniform vec3 sky_sun;
uniform vec3 sky_glow;
uniform vec3 sky_disc;
out vec4 f_color;
""" + NOISE + PAPER_LIB + FOG_LIB + """
void main() {
    vec2 ndc = gl_FragCoord.xy / size * 2.0 - 1.0;
    vec3 dir = normalize(-cam_back + ndc.x * view_tan * (size.x / size.y) * cam_right + ndc.y * view_tan * cam_up);
    float c = dot(dir, sky_sun);
    vec2 fd = dir.xz, fs = sky_sun.xz;
    float flat_c = dot(fd, fs) / max(length(fd) * length(fs), 1e-6);
    vec3 hor = mix(sky_horizon, sky_toward, pow(max(flat_c, 0.0), 2.0));
    vec3 rgb = dir.y >= 0.0 ? mix(hor, sky_zenith, pow(max(dir.y, 0.0), 0.55))
                            : mix(hor, sky_ground, smoothstep(0.0, 0.25, -dir.y));
    float g = pow(max(c, 0.0), 6.0) * 0.6 + pow(max(c, 0.0), 64.0) * 0.6;
    rgb = min(rgb + sky_glow * g, vec3(1.0));
    float disc = smoothstep(0.99975, 0.99988, c) * step(-0.01, dir.y);  // (soft edge: no stair steps)
    rgb = mix(rgb, sky_disc, disc);
    float tooth = vnoise3(dir * 1300.0) - 0.5;
    rgb *= 1.0 + grain * 0.35 * tooth;
    f_color = vec4(fog_sky(rgb, dir), 1.0);
}
"""

HDRI_FS = """
#version 330
uniform vec2 size;
uniform vec3 cam_right;
uniform vec3 cam_up;
uniform vec3 cam_back;
uniform float view_tan;
uniform sampler2D hdri;
uniform float hdri_rot;    // radians about +Y (hdri.directions)
uniform float hdri_gain;   // normalization (hdri.load scale) x exposure
out vec4 f_color;
""" + FOG_LIB + """
vec3 aces(vec3 x) { return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0); }
void main() {
    vec2 ndc = gl_FragCoord.xy / size * 2.0 - 1.0;
    vec3 dir = normalize(-cam_back + ndc.x * view_tan * (size.x / size.y) * cam_right + ndc.y * view_tan * cam_up);
    float phi = atan(dir.x, -dir.z) - hdri_rot;
    vec2 uv = vec2(fract((phi + 3.14159265) / 6.28318531), acos(clamp(dir.y, -1.0, 1.0)) / 3.14159265);
    vec3 c = aces(texture(hdri, uv).rgb * hdri_gain);
    c = mix(12.92 * c, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c));
    f_color = vec4(fog_sky(c, dir), 1.0);
}
"""

CALM_FULL, CALM_NONE = 5.0, 30.0  # light steps: up to 5 steps fully smoothed, from 30 not at all (in between proportionally)


_CALM_OPS = {}  # meshing -> factorized smoothing matrix (when deforming only the positions change, not the meshing)


# Strokes on the graphics card (render/strokes.py): per point its shape ...
SHAPE_FMT = ("3f 4f 4f 3f 1f 1f 1f", "in_pos", "in_color", "in_owner", "in_normal", "in_layer", "in_lage", "in_style")


SHAPE_FLOATS = 17


SHAPE_COLOR = slice(3, 7)  # where in_color stands in a point


SHAPE_POS_LAGE = "3f 48x 1f 4x"  # only place and row of the transform table (shadow map)


# ... and its width, in a buffer of its own: a write of widths uploads only this (with the arc length in stroke widths,
# the coordinate of the grain along the stroke - it scales with the width)
WIDTH_FMT = ("1f 1f", "in_width", "in_arc")


WIDTH_FLOATS = 2


def _mat_bytes(m):
    return np.asarray(m, dtype="f4").T.tobytes()  # GLSL expects column-major


CULL_PX = 1.0  # meshes whose bounding box on screen is smaller are not drawn (overview shots of large scenes)


def view_matrix(cam):
    m = np.eye(4)
    m[0, :3], m[1, :3], m[2, :3] = cam.right, cam.up, cam.back
    m[:3, 3] = -m[:3, :3] @ cam.eye
    return m


def projection_matrix(fov, aspect, near, far):
    f = 1.0 / math.tan(fov / 2)
    return np.array([
        [f / aspect, 0, 0, 0],
        [0, f, 0, 0],
        [0, 0, (far + near) / (near - far), 2 * far * near / (near - far)],
        [0, 0, -1, 0],
    ])


def ortho_matrix(half_height, aspect, depth):
    """Orthographic, visible from -depth to +depth around the camera (also "behind" it)."""
    return np.array([
        [1 / (half_height * aspect), 0, 0, 0],
        [0, 1 / half_height, 0, 0],
        [0, 0, -1 / depth, 0],
        [0, 0, 0, 1],
    ])


# vertex/index data of the meshes are shared by all viewports (the GL contexts share their buffers,
# see AA_ShareOpenGLContexts); only the vertex arrays belong to each context itself.
_SHARED_MESH_DATA = {}  # id(Geometry) -> (vbo, cbo, ibo, geo)
