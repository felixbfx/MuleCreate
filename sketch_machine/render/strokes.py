"""Strokes: lines and paint strokes on the graphics card (points, widths apart, segments, ends), their partial upload,
and drawing - the ribbons are laid by the geometry shader.
(Part of the renderer: sketch_machine/renderer.py assembles Renderer from these mixins.)"""
import moderngl
import numpy as np

from .. import theme
from .. import counters
from .common import FOG_LIB, NOISE, OCCL_LIB, OCCL_VIEW, SHADOW_LIB, TRANSFORM_LIB


PENCIL_GRAIN = 1.0  # strength of the pencil texture (0 = smooth strokes)


LIGHT_EDGE_GAIN = 0.25  # light edge of the lines: this much lighter than the line (subtle, no hard white fringe)


STROKE_BIAS = 3e-5  # depth lead of the strokes (they lie visibly on surfaces)


# Ribbons are laid by the graphics card (GPU widths, 01.12.): per point its shape (place, colour, surfaces, normal, order,
# row in the transform table, style) and - apart, in its own buffer - its width; per segment four indices (the segment
# with its neighbours: lines with adjacency). The vertex shader puts each point into the world once, the geometry shader
# lays the ribbon across the segment, at both ends with the direction of the neighbours (so two segments meet in the
# same two corners). A write of widths uploads only the width buffer.
RIBBON_VS = """
#version 330
""" + TRANSFORM_LIB + """
in vec3 in_pos;
in vec4 in_color;
in vec4 in_owner;         // drawing surfaces the stroke belongs to (-1 = none)
in vec3 in_normal;        // paint stroke: surface normal (otherwise 0)
in float in_layer;        // paint stroke: order 0..1 (newer = higher = on top)
in float in_lage;         // row of the stroke's object in the Lage table (0: the points are world points)
in float in_style;        // 1: pencil, 2: brush
in float in_width;        // (width buffer) stroke width, < 0: unused point (dead regions of a _Track)
in float in_arc;          // (width buffer) arc length in stroke widths (texture sticks to the stroke)
out vec3 g_pos;
out vec3 g_normal;
out vec4 g_color;
out vec4 g_owner;
out float g_width;
out float g_arc;
out float g_layer;
out float g_style;
void main() {
    vec3 pos = in_pos, normal = in_normal;
    float width = in_width;
    int row = int(in_lage + 0.5);
    if (row > 0) {  // points relative to the object: its Lage puts them into the world
        pos = lage_point(row, in_pos);
        normal = lage_normal(row, in_normal);
        width = in_width * lage_size(row);
    }
    g_pos = pos;
    g_normal = normal;
    g_color = in_color;
    g_owner = in_owner;
    g_width = width;
    g_arc = in_arc;
    g_layer = in_layer;
    g_style = in_style;
}
"""


RIBBON_GS = """
#version 330
layout(lines_adjacency) in;
layout(triangle_strip, max_vertices = 4) out;
uniform mat4 vp;
uniform vec2 half_vp;   // half framebuffer size in pixels
uniform float focal;    // 1 / tan(fov/2), orthographic 1 / half image height (w is then 1)
uniform float min_px;   // minimum width so that distant strokes do not vanish
uniform float bias;     // pull slightly towards the camera so that strokes on surfaces do not flicker
uniform vec3 eye;        // light mode: view direction per point (perspective) ...
uniform vec3 view_back;  // ... or orthographic
uniform float ortho;
uniform vec3 sun_dir;    // direction to the sun
uniform float paint_real; // paint stroke: 0 = depth by paint order, 1 = its real depth (depth pass before the strokes)
in vec3 g_pos[];
in vec3 g_normal[];
in vec4 g_color[];
in vec4 g_owner[];
in float g_width[];
in float g_arc[];
in float g_layer[];
in float g_style[];
out vec4 v_color;
out float v_w;
out float v_side;
out float v_arc;
out float v_px;
out float v_brush;
out float v_light;       // > 0: side +1 faces the sun, < 0: side -1; magnitude: how clearly
out vec3 v_wpos;
out vec3 v_tan;           // stroke direction in space (tube for the occlusion, 0: paint stroke)
out float v_rad;          // half stroke width in world units (0: flat)
flat out vec4 v_owner;
// One corner of the ribbon: point k of the segment (1 or 2) on side -1 or +1; prev/next: its neighbours on the stroke
// (at an end the point itself) - they give the direction of the stroke there.
void corner(int k, vec3 prev, vec3 next, float side) {
    vec3 pos = g_pos[k], normal = g_normal[k];
    float width = g_width[k], layer = g_layer[k];
    v_wpos = pos;
    v_owner = g_owner[k];
    float brush = step(1.5, g_style[k]);  // brush: style 2
    if (length(normal) > 0.5) {
        // Paint stroke: flat in the surface (width across the stroke in the surface plane), becomes narrower under a flat view
        // like paint on paper; depth = paint order (the newest is on top, hiding is handled by the
        // coverage map)
        vec3 T = next - prev;
        T = length(T) > 1e-9 ? normalize(T) : vec3(1.0, 0.0, 0.0);
        vec3 B = cross(normalize(normal), T);
        B = length(B) > 1e-6 ? normalize(B) : vec3(0.0, 1.0, 0.0);
        vec4 cf = vp * vec4(pos + B * side * width * 0.5, 1.0);
        float wf = max(cf.w, 1e-5);
        gl_Position = vec4(cf.xy, paint_real > 0.5 ? cf.z : (0.9 - 1.8 * layer) * cf.w, cf.w);
        v_color = g_color[k];
        v_w = cf.w;
        v_side = side;
        v_arc = g_arc[k];
        v_px = max(width * focal * half_vp.y / wf, min_px);
        v_brush = brush;
        v_light = 0.0;  // no painted light edge (lies on the surface); shadow applies
        v_tan = vec3(0.0);
        v_rad = 0.0;
        EmitVertex();
        return;
    }
    vec4 c = vp * vec4(pos, 1.0);
    vec4 a = vp * vec4(prev, 1.0);
    vec4 b = vp * vec4(next, 1.0);
    float w = max(c.w, 1e-5);
    vec2 sc = c.xy / w * half_vp;
    vec2 d = b.xy / max(b.w, 1e-5) * half_vp - a.xy / max(a.w, 1e-5) * half_vp;
    if (length(d) < 1e-6) d = vec2(1.0, 0.0);
    vec2 n = normalize(vec2(-d.y, d.x));
    // World width -> pixels (perspective makes distant strokes thinner), with minimum width
    float px = max(width * focal * half_vp.y / w, min_px);
    vec2 s = sc + n * px * 0.5 * side;
    gl_Position = vec4(s / half_vp * w, c.z - bias * w, w);
    v_color = g_color[k];
    v_w = c.w;
    v_side = side;
    v_arc = g_arc[k];
    v_px = px;
    v_brush = brush;
    // Cross direction of the stroke in space (perpendicular to stroke and view), sign like the screen side
    vec3 T = next - prev;
    T = length(T) > 1e-9 ? normalize(T) : vec3(1.0, 0.0, 0.0);
    v_tan = T;
    v_rad = width * 0.5;
    vec3 V = ortho > 0.5 ? view_back : normalize(eye - pos);
    vec3 B = cross(V, T);
    float bl = length(B);
    v_light = 0.0;
    if (bl > 1e-5) {
        B /= bl;
        vec4 cb = vp * vec4(pos + B * max(width, 1e-4), 1.0);
        vec2 sb = cb.xy / max(cb.w, 1e-5) * half_vp - sc;
        if (dot(sb, n) < 0.0) B = -B;
        v_light = dot(B, sun_dir);
    }
    EmitVertex();
}
void main() {
    if (g_width[1] < 0.0) return;  // unused segment of a region (_Track): nothing
    corner(1, g_pos[0], g_pos[2], -1.0);
    corner(1, g_pos[0], g_pos[2], 1.0);
    corner(2, g_pos[1], g_pos[3], -1.0);
    corner(2, g_pos[1], g_pos[3], 1.0);
    EndPrimitive();
}
"""


RIBBON_FS = """
#version 330
uniform float grain;
uniform float fade;  // < 1: hidden strokes (behind hidden drawing surfaces) weakened
uniform float paint_real;  // 1: depth pass of the painting (see RIBBON_VS) - only what is opaque covers
in vec4 v_color;
in float v_w;
in float v_side;
in float v_arc;
in float v_px;
in float v_brush;
in float v_light;
in vec3 v_wpos;
in vec3 v_tan;
in float v_rad;
uniform float light_on;
uniform vec3 sun_dir;
uniform vec3 sun_col;
uniform vec3 sky_col;
uniform float shadow_dark;
flat in vec4 v_owner;
out vec4 f_color;
""" + NOISE + SHADOW_LIB + OCCL_VIEW + OCCL_LIB + FOG_LIB + """
// Helper planes tint what lies behind them: planes cover nothing and are drawn before the strokes - without this
// strokes and painting behind them would show through untinted (harbour test 09.11.). Per plane: does it lie between eye and p
// (inside its rectangle), the colour is mixed with its fill colour (opacity like the plane itself).
uniform int plane_n;
uniform vec3 plane_o[16];
uniform vec3 plane_u[16];  // half edge in u (world)
uniform vec3 plane_v[16];  // half edge in v (world)
uniform vec4 plane_c[16];  // fill colour + opacity
uniform float plane_k[16];  // glaze of the plane on a surface, 0: none
uniform float plane_s[16];  // 1: uninvolved plane - also in front of a surface only the glaze
vec3 plane_glaze(vec3 p, vec3 rgb) {
    vec3 e = ortho > 0.5 ? p + view_back * 1.0e6 : eye;
    vec3 d = p - e;
    for (int i = 0; i < plane_n; i++) {
        vec3 nrm = cross(plane_u[i], plane_v[i]);
        float den = dot(nrm, d);
        if (abs(den) < 1e-12) continue;
        vec3 q;       // where the view ray hits the plane
        bool behind;  // the plane lies behind the point here
        if (ortho > 0.5) {
            // Eye at infinity: distance along the view direction in world units. (Computed via the distant substitute eye
            // every plane nearer than 100 units in front of the stroke counted as "not in front" - in orthographic
            // views planes practically never tinted the strokes behind them.)
            float s = dot(nrm, plane_o[i] - p) / dot(nrm, view_back);
            q = p + view_back * s;
            behind = s <= 1e-3;
        } else {
            float t = dot(nrm, plane_o[i] - e) / den;
            if (t <= 0.0) continue;  // plane lies behind the eye
            q = e + d * t;
            behind = t >= 1.0 - 1e-4;
        }
        // ... then it only counts where it is nevertheless drawn over the surface: if a plane dips into a surface,
        // it still glazes the surface a bit (tolerance of the coverage map). Painting and strokes on this
        // surface lie IN FRONT of the plane there and would stay untinted - they ate into the edge of the plane as blotches
        // (artist 12.11.).
        // (asked like the plane itself: as a foreign drawing aid with an id that no surface carries - with "no id"
        // the wide tolerance for unknown things would apply, and painting would be tinted even above a deeply buried plane)
        if (behind && (plane_k[i] <= 0.0 || !on_layer(q) || cover(q, vec4(1.0e9, -1.0, -1.0, -1.0)) < 0.5)) continue;
        vec3 x = q - plane_o[i];
        float a = dot(x, plane_u[i]) / max(dot(plane_u[i], plane_u[i]), 1e-12);
        float b = dot(x, plane_v[i]) / max(dot(plane_v[i], plane_v[i]), 1e-12);
        if (abs(a) <= 1.0 && abs(b) <= 1.0) {
            // as opaque as the plane is itself drawn at this spot (FLAT_FS): if it lies on a
            // surface, only its glaze; in front fully - unless it does not glaze (neither drawing plane nor selected), then
            // it yields to the surface. Otherwise painting behind the plane would be tinted differently from the surface it
            // lies on (blotchy, "eaten" edge), and an uninvolved plane would tint only the strokes around.
            float alpha = plane_c[i].a;
            if (behind || on_layer(q)) alpha = plane_k[i];
            else if (plane_k[i] <= 0.0) alpha *= 1.0 - front_opacity();
            else if (plane_s[i] > 0.5) alpha = mix(alpha, plane_k[i], front_opacity());
            rgb = mix(rgb, plane_c[i].rgb, alpha);
        }
    }
    return rgb;
}

uniform float edge_gain;  // light edge: line colour brighter by this much (tinted in sun colour)
vec3 light_edge(vec3 rgb) {
    // Light mode: painted light edge - a narrow, slightly broken bright rim on the side facing the sun;
    // the stroke itself stays flat as drawn
    if (light_on < 0.5) return rgb;
    float sh = band(in_shadow(v_wpos + sun_dir * shadow_lift));  // a bit towards the sun: lines on surfaces are not shadowed by themselves
    if (sh > 0.5) return rgb * (1.0 - shadow_dark * sh) * mix(vec3(1.0), sky_col, sh);  // in shadow: no edge
    float strength = smoothstep(0.12, 0.45, abs(v_light));
    float toward = v_side * sign(v_light);
    float thr = 0.3 + 0.18 * (hash12(floor(vec2(v_arc * 2.5, 9.0))) - 0.5);
    return toward > thr ? min(rgb * (1.0 + edge_gain * strength * sun_col), vec3(1.0)) : rgb;
}
void main() {
    if (v_w <= 0.0) discard;  // behind the camera
    // Occlusion at the surface of an imagined tube instead of at the centre line: a thick stroke through a surface
    // is cut round (as an ellipse), not at a straight edge across the band (harbour test 09.11.)
    vec3 p = v_wpos;
    if (v_rad > 0.0 && length(v_tan) > 0.5) {
        vec3 V = ortho > 0.5 ? view_back : normalize(eye - v_wpos);
        vec3 np = V - dot(V, v_tan) * v_tan;
        float nl = length(np);
        if (nl > 1e-5) {
            np /= nl;
            float s = clamp(v_side, -1.0, 1.0);
            p = v_wpos + v_rad * (sqrt(max(1.0 - s * s, 0.0)) * np + s * cross(v_tan, np));
        }
    }
    float vis = cover(p, v_owner);  // behind surfaces/meshes: gone (X-Ray: soft)
    if (vis <= 0.0) discard;
    float k = vis >= 1.0 ? fade : vis * fade;
    if (paint_real > 0.5 && k < 0.999) discard;
    if (v_brush > 0.5) {
        // Oil brush: bristle stripes along the stroke, fraying edges, colour sometimes rich, sometimes drier
        float across = v_side * 0.5 + 0.5;
        float bristle = vnoise(vec2(across * 7.0, v_arc * 0.06));          // bristle grooves along the stroke
        float fine = hash12(floor(vec2(across * 26.0, v_arc * 0.5)));       // single bristles
        float fray = smoothstep(0.45, 1.0, abs(v_side) + 0.45 * (vnoise(vec2(v_arc * 0.9, 5.0)) - 0.5));
        float dry = smoothstep(0.45, 0.85, vnoise(vec2(v_arc * 0.16, across * 2.5 + 11.0)));  // dry brush
        float gaps = fray * 0.9 + dry * 0.55 * fine;
        gaps *= smoothstep(1.2, 3.5, v_px);  // do not perforate very thin strokes
        if (gaps > 0.4 + 0.3 * fine) discard;
        float ridge = 0.72 + 0.45 * bristle + 0.12 * (fine - 0.5);       // colour darker in the grooves, lighter on the ridges
        vec3 oil = clamp(v_color.rgb * ridge + 0.06 * (bristle - 0.5), 0.0, 1.0);
        // Opacity > 1 = colour of the surface (selection, hover): always at full brightness - neither light and
        // shadow nor the tint of a helper plane in front may darken it (otherwise the selected is not recognisable)
        f_color = vec4(v_color.a > 1.5 ? oil : plane_glaze(v_wpos, light_edge(oil)), min(v_color.a, 1.0) * k);
        f_color.rgb = fogged(f_color.rgb, v_wpos);
        return;
    }
    // Pencil: graphite only sticks to the "teeth" of the paper. Grain in stroke coordinates
    // (along: arc length, across: side), more patchy towards the edges. Gaps instead of transparency:
    // so crossings become denser and darker, and drawing the strokes a second time changes nothing.
    float edge = abs(v_side);
    // Graphite stripes along the stroke direction: elongated cells (long along, narrow across)
    float streak = hash12(floor(vec2(v_arc * 1.4, (v_side + 1.0) * 2.5)));
    float tooth = hash12(floor(vec2(v_arc * 5.0, (v_side + 1.0) * 3.0)) + 31.0);
    float pressure = vnoise(vec2(v_arc * 0.35, 3.0));  // pressure varies along the stroke
    float holes = (mix(0.07, 0.38, smoothstep(0.3, 1.0, edge)) + 0.06 * (0.5 - pressure)) * grain;
    holes *= smoothstep(1.2, 3.5, v_px);  // do not perforate very thin strokes
    if (streak * 0.55 + tooth * 0.45 < holes) discard;
    float shade = 0.94 + 0.12 * (1.0 - pressure) + 0.1 * (streak - 0.5);
    vec3 graphite = min(v_color.rgb * shade, vec3(1.0));
    f_color = vec4(v_color.a > 1.5 ? graphite : plane_glaze(v_wpos, light_edge(graphite)), min(v_color.a, 1.0) * k);
    f_color.rgb = fogged(f_color.rgb, v_wpos);
}
"""


CAP_VS = """
#version 330
""" + TRANSFORM_LIB + """
uniform mat4 vp;
uniform vec2 half_vp;
uniform float focal;
uniform float min_px;
uniform float bias;
in vec3 in_pos;
in float in_width;
in vec4 in_color;
out vec4 v_color;
out float v_w;
out float v_seed;
out float v_px;
out vec3 v_wpos;
in vec4 in_owner;
flat out vec4 v_owner;
in float in_style;     // 2: brush
flat out float v_brush;
in vec3 in_normal;     // paint stroke: surface normal (otherwise 0)
in float in_layer;
in float in_lage;      // see RIBBON_VS
flat out float v_flat;
flat out mat2 v_inv;   // paint stroke: screen pixel -> coordinates of the flat disc
flat out float v_size;
flat out vec3 v_depth;  // paint stroke in the depth pass: depth at the centre, its change along the two disc axes
uniform float paint_real;  // see RIBBON_VS
void main() {
    float layer = in_layer;
    vec3 pos = in_pos, normal = in_normal;
    float width = in_width;
    int row = int(in_lage + 0.5);
    if (row > 0) {
        pos = lage_point(row, in_pos);
        normal = lage_normal(row, in_normal);
        width = in_width * lage_size(row);
    }
    v_wpos = pos;
    v_owner = in_owner;
    v_depth = vec3(0.0);
    v_brush = step(1.5, in_style);
    vec4 c = vp * vec4(pos, 1.0);
    float w = max(c.w, 1e-5);
    v_flat = 0.0;
    v_inv = mat2(1.0);
    gl_PointSize = max(width * focal * half_vp.y / w, min_px);
    gl_Position = vec4(c.xy, c.z - bias * c.w, c.w);
    if (in_width < 0.0) {  // unused end in the region of an object (_Spur): outside the image, clipped
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
        gl_PointSize = 1.0;
        return;
    }
    if (length(normal) > 0.5) {
        // Paint stroke: round end flat in the surface - in the image an ellipse (point sprite covers it)
        vec3 N = normalize(normal);
        vec3 U = normalize(cross(N, abs(N.y) < 0.9 ? vec3(0.0, 1.0, 0.0) : vec3(1.0, 0.0, 0.0)));
        vec3 W = cross(N, U);
        float r = width * 0.5;
        vec2 s0 = c.xy / w * half_vp;
        vec4 cu = vp * vec4(pos + U * r, 1.0);
        vec4 cw = vp * vec4(pos + W * r, 1.0);
        vec2 a = cu.xy / max(cu.w, 1e-5) * half_vp - s0;
        vec2 b = cw.xy / max(cw.w, 1e-5) * half_vp - s0;
        mat2 m = mat2(a, b);
        v_flat = abs(determinant(m)) > 1e-6 ? 1.0 : 0.0;
        v_inv = v_flat > 0.5 ? inverse(m) : mat2(1.0);
        gl_PointSize = 2.0 * sqrt(dot(a, a) + dot(b, b)) + 2.0;
        gl_Position = vec4(c.xy, paint_real > 0.5 ? c.z : (0.9 - 1.8 * layer) * c.w, c.w);
        // the point sprite has ONE depth, the flat disc lies in its surface: depth per pixel (CAP_FS), on a plane
        // it runs straight across the image
        float z0 = c.z / w;
        v_depth = vec3(z0, cu.z / max(cu.w, 1e-5) - z0, cw.z / max(cw.w, 1e-5) - z0);
    }
    v_size = gl_PointSize;
    v_color = in_color;
    v_w = c.w;
    v_seed = fract(dot(pos, vec3(12.9898, 78.233, 37.719)));
    v_px = gl_PointSize;
}
"""


CAP_FS = """
#version 330
uniform float grain;
uniform float fade;  // < 1: hidden strokes (behind hidden drawing surfaces) weakened
in vec4 v_color;
in float v_w;
in float v_seed;
in float v_px;
in vec3 v_wpos;
flat in vec4 v_owner;
flat in float v_brush;
flat in float v_flat;
flat in mat2 v_inv;
flat in float v_size;
flat in vec3 v_depth;
uniform float paint_real;  // 1: depth pass of the painting (see RIBBON_VS)
out vec4 f_color;
uniform float light_on;
uniform vec3 sun_dir;
uniform vec3 sky_col;
uniform float shadow_dark;
""" + NOISE + SHADOW_LIB + OCCL_VIEW + OCCL_LIB + FOG_LIB + """
// Helper planes tint what lies behind them: planes cover nothing and are drawn before the strokes - without this
// strokes and painting behind them would show through untinted (harbour test 09.11.). Per plane: does it lie between eye and p
// (inside its rectangle), the colour is mixed with its fill colour (opacity like the plane itself).
uniform int plane_n;
uniform vec3 plane_o[16];
uniform vec3 plane_u[16];  // half edge in u (world)
uniform vec3 plane_v[16];  // half edge in v (world)
uniform vec4 plane_c[16];  // fill colour + opacity
uniform float plane_k[16];  // glaze of the plane on a surface, 0: none
uniform float plane_s[16];  // 1: uninvolved plane - also in front of a surface only the glaze
vec3 plane_glaze(vec3 p, vec3 rgb) {
    vec3 e = ortho > 0.5 ? p + view_back * 1.0e6 : eye;
    vec3 d = p - e;
    for (int i = 0; i < plane_n; i++) {
        vec3 nrm = cross(plane_u[i], plane_v[i]);
        float den = dot(nrm, d);
        if (abs(den) < 1e-12) continue;
        vec3 q;       // where the view ray hits the plane
        bool behind;  // the plane lies behind the point here
        if (ortho > 0.5) {
            // Eye at infinity: distance along the view direction in world units. (Computed via the distant substitute eye
            // every plane nearer than 100 units in front of the stroke counted as "not in front" - in orthographic
            // views planes practically never tinted the strokes behind them.)
            float s = dot(nrm, plane_o[i] - p) / dot(nrm, view_back);
            q = p + view_back * s;
            behind = s <= 1e-3;
        } else {
            float t = dot(nrm, plane_o[i] - e) / den;
            if (t <= 0.0) continue;  // plane lies behind the eye
            q = e + d * t;
            behind = t >= 1.0 - 1e-4;
        }
        // ... then it only counts where it is nevertheless drawn over the surface: if a plane dips into a surface,
        // it still glazes the surface a bit (tolerance of the coverage map). Painting and strokes on this
        // surface lie IN FRONT of the plane there and would stay untinted - they ate into the edge of the plane as blotches
        // (artist 12.11.).
        // (asked like the plane itself: as a foreign drawing aid with an id that no surface carries - with "no id"
        // the wide tolerance for unknown things would apply, and painting would be tinted even above a deeply buried plane)
        if (behind && (plane_k[i] <= 0.0 || !on_layer(q) || cover(q, vec4(1.0e9, -1.0, -1.0, -1.0)) < 0.5)) continue;
        vec3 x = q - plane_o[i];
        float a = dot(x, plane_u[i]) / max(dot(plane_u[i], plane_u[i]), 1e-12);
        float b = dot(x, plane_v[i]) / max(dot(plane_v[i], plane_v[i]), 1e-12);
        if (abs(a) <= 1.0 && abs(b) <= 1.0) {
            // as opaque as the plane is itself drawn at this spot (FLAT_FS): if it lies on a
            // surface, only its glaze; in front fully - unless it does not glaze (neither drawing plane nor selected), then
            // it yields to the surface. Otherwise painting behind the plane would be tinted differently from the surface it
            // lies on (blotchy, "eaten" edge), and an uninvolved plane would tint only the strokes around.
            float alpha = plane_c[i].a;
            if (behind || on_layer(q)) alpha = plane_k[i];
            else if (plane_k[i] <= 0.0) alpha *= 1.0 - front_opacity();
            else if (plane_s[i] > 0.5) alpha = mix(alpha, plane_k[i], front_opacity());
            rgb = mix(rgb, plane_c[i].rgb, alpha);
        }
    }
    return rgb;
}

vec3 cap_light(vec3 rgb) {
    // Light mode: shadow exactly like the band at the last line point (v_wpos is this point) - the cap has
    // the same brightness as the line piece next to it, no matter how it faces the camera
    if (light_on < 0.5) return rgb;
    float sh = band(in_shadow(v_wpos + sun_dir * shadow_lift));
    if (sh > 0.5) return rgb * (1.0 - shadow_dark * sh) * mix(vec3(1.0), sky_col, sh);
    return rgb;
}
void main() {
    gl_FragDepth = gl_FragCoord.z;
    float vis = cover(v_wpos, v_owner);
    if (vis <= 0.0) discard;
    if (paint_real > 0.5 && (vis < 0.999 || fade < 0.999)) discard;  // depth pass: only what is opaque covers
    // round stroke ends: circle in the point sprite (paint stroke: flat disc in the surface), edge grained like the stroke
    vec2 q = gl_PointCoord * 2.0 - 1.0;
    if (v_flat > 0.5) {
        vec2 px = (gl_PointCoord - 0.5) * v_size;
        q = v_inv * vec2(px.x, -px.y);  // point sprite counts y downwards
        if (paint_real > 0.5)  // depth pass: depth of the flat disc at this pixel instead of the one of its centre
            gl_FragDepth = clamp((v_depth.x + dot(v_depth.yz, q)) * 0.5 + 0.5, 0.0, 1.0);
    }
    float r = length(q);
    if (r > 1.0 || v_w <= 0.0) discard;
    if (v_brush > 0.5) {
        // Brush end: round as with the pen, but with fraying edge and bristle structure like the stroke
        float ang = atan(q.y, q.x);
        float fray = vnoise(vec2(ang * 2.2 + v_seed * 40.0, 3.0));
        if (r > 0.72 + 0.2 * fray * smoothstep(1.2, 3.5, v_px)) discard;  // as wide as the fraying stroke
        float bristle = vnoise(q * 3.5 + v_seed * 17.0);
        vec3 rgb = clamp(v_color.rgb * (0.78 + 0.4 * bristle), 0.0, 1.0);
        f_color = vec4(v_color.a > 1.5 ? rgb : plane_glaze(v_wpos, cap_light(rgb)),
                       min(v_color.a, 1.0) * (vis >= 1.0 ? fade : vis * fade));
        f_color.rgb = fogged(f_color.rgb, v_wpos);
        return;
    }
    float fine = hash12(floor(vec2(q.x * 2.5, (q.y + 1.0) * 3.0)) + v_seed * 97.0);  // grain as fine as in the stroke
    float holes = mix(0.07, 0.38, smoothstep(0.3, 1.0, r)) * grain * smoothstep(1.2, 3.5, v_px);
    if (fine < holes) discard;
    f_color = vec4(v_color.a > 1.5 ? v_color.rgb : plane_glaze(v_wpos, cap_light(v_color.rgb)),
                   min(v_color.a, 1.0) * (vis >= 1.0 ? fade : vis * fade));
    f_color.rgb = fogged(f_color.rgb, v_wpos);
}
"""


def _stroke_arrays(curves, row_of=None):
    """All strokes with at least two points strung together: (points, widths, rgba per point,
    point count per stroke). One pass in numpy instead of a loop per stroke (large selections).
    row_of: key of an object (7th field of an entry) -> its row in the transform table; without it everything is row 0."""
    curves = [c for c in curves if len(c[0]) >= 2]
    if not curves:
        return None
    counts = np.array([len(c[0]) for c in curves])
    pts = np.concatenate([np.asarray(c[0], dtype="f4") for c in curves])
    widths = np.concatenate([_fit(np.asarray(c[1], dtype="f4"), len(c[0])) for c in curves])
    colors = np.repeat(np.asarray([c[2] for c in curves], dtype="f4"), counts, axis=0)
    styles = np.repeat(np.asarray([c[3] if len(c) > 3 else 1.0 for c in curves], dtype="f4"), counts)
    owners = np.repeat(np.asarray([_owner4(c[4] if len(c) > 4 else ()) for c in curves], dtype="f4"), counts, axis=0)
    # painting strokes: (normals per point, order 0..1); otherwise normal 0
    normals = np.concatenate([np.asarray(c[5][0], dtype="f4") if len(c) > 5 and c[5] is not None
                              else np.zeros((len(c[0]), 3), "f4") for c in curves])
    layers = np.repeat(np.asarray([c[5][1] if len(c) > 5 and c[5] is not None else 0.0 for c in curves], dtype="f4"),
                       counts)
    rows = np.repeat(np.asarray([row_of(c[6]) if row_of is not None and len(c) > 6 else 0.0 for c in curves],
                                dtype="f4"), counts)
    return pts, widths, colors, counts, styles, owners, normals, layers, rows


def _fit(values, n):
    """Safety net: widths matching the point count (otherwise drawing aborts - colorful boxes in the viewport)."""
    if len(values) == n:
        return values
    if not len(values):
        return np.full(n, 0.02, "f4")
    return np.interp(np.linspace(0, 1, n), np.linspace(0, 1, len(values)), values).astype("f4")


def _owner4(ids):
    """Up to four surface ids, padded with -1 (membership of a stroke for the coverage map)."""
    ids = [float(i) for i in ids][:4]
    return ids + [-1.0] * (4 - len(ids))


def _same_layout(a, b):
    """Two stroke entries that take the same place in the buffers: same point count, both painting or both not."""
    return len(a[0]) == len(b[0]) and len(a[1]) == len(b[1]) and \
        (len(a) > 5 and a[5] is not None) == (len(b) > 5 and b[5] is not None)


def _stroke_same(a, b):
    """Two stroke entries with the same content? Arrays by identity (they are never changed in place; the
    remembered entry holds them, so an id cannot have been reassigned), the rest by value."""
    if a is b:
        return True
    if a[0] is not b[0] or a[1] is not b[1] or len(a) != len(b) or tuple(a[2]) != tuple(b[2]):
        return False
    if len(a) > 3 and a[3] != b[3]:
        return False
    if len(a) > 4 and list(a[4]) != list(b[4]):
        return False
    if len(a) > 6 and a[6] != b[6]:  # another object: another row of the transform table
        return False
    if len(a) > 5:
        if a[5] is None or b[5] is None:
            return a[5] is b[5]
        return a[5][0] is b[5][0] and a[5][1] == b[5][1]
    return True


def stroke_data(curves, row_of=None):
    """The strokes for the graphics card -> (shape (N, SHAPE_FLOATS), widths (N, 2), arc lengths (N,) float64, segment
    indices (4 per segment), end indices (2 per stroke)) or None - indices relative to the first point.
    An entry: (points, widths, rgba[, style, surface ids, (normals, order) or None, key of its object]). With a key
    the points, widths and normals stand relative to that object (transform table, row_of), otherwise in the world.
    The arc lengths (in world units of the object, from the start of each stroke) stay with the caller: a write of widths
    gives the texture coordinate along the stroke anew from them (width_data) without touching the points."""
    arrays = _stroke_arrays(curves, row_of)
    if arrays is None:
        return None
    pts, widths, colors, counts, styles, owners, normals, layers, rows = arrays
    last = np.cumsum(counts) - 1
    first = last - counts + 1
    # arc length per stroke: coordinate of the pencil grain along the stroke
    # sum in double precision: the sum runs over ALL strokes - in single precision the grain of a
    # stroke depended on how many precede it in the buffer (and the partial upload of single strokes would deviate)
    seg = np.linalg.norm(np.diff(pts.astype("f8"), axis=0), axis=1)
    seg[last[:-1]] = 0.0  # no jump from the end of one stroke to the next
    arcl = np.concatenate([[0.0], np.cumsum(seg)])
    arcl -= np.repeat(arcl[first], counts)
    shape = np.ascontiguousarray(np.hstack([pts, colors, owners, normals, layers[:, None], rows[:, None], styles[:, None]]),
                                 dtype="f4")
    ends = np.stack([first, last], axis=1).reshape(-1).astype("i4")
    return shape, width_data(widths, arcl, counts), arcl, _segment_indices(counts), ends


def width_data(widths, arcl, counts):
    """Width buffer of strokes: per point (width, arc length in stroke widths - the grain scales with the mean width of its
    stroke). widths float32 per point, arcl from stroke_data, counts: points per stroke."""
    first = np.cumsum(counts) - counts
    arc = arcl / np.maximum(np.repeat(np.add.reduceat(widths, first) / counts, counts), 1e-6)
    return np.ascontiguousarray(np.stack([widths, arc], axis=1), dtype="f4")


def _segment_indices(counts):
    """Indices of the segments of strokes with these point counts (each >= 2): per segment (point before, point, next
    point, point after) - at the ends of a stroke the point itself; they depend on nothing but the counts."""
    counts = np.asarray(counts, np.int64)
    n = int(counts.sum())
    last = np.cumsum(counts) - 1
    is_first, is_last = np.zeros(n, bool), np.zeros(n, bool)
    is_first[last - counts + 1], is_last[last] = True, True
    i = np.flatnonzero(~is_last)
    prev = np.where(is_first[i], i, i - 1)
    nxt = np.where(is_last[i + 1], i + 1, i + 2)
    return np.stack([prev, i, i + 1, nxt], axis=1).reshape(-1).astype("i4")


def _same_shape(a, b):
    """Two entries of the same layout that differ at most in color and widths: same points, normals (by identity), same
    style, same surfaces, same object, same order of the painting."""
    if a[0] is not b[0] or len(a) != len(b):
        return False
    if len(a) > 3 and a[3] != b[3] or len(a) > 4 and list(a[4]) != list(b[4]) or len(a) > 6 and a[6] != b[6]:
        return False
    if len(a) > 5:
        if a[5] is None or b[5] is None:
            return a[5] is b[5]
        return a[5][0] is b[5][0] and a[5][1] == b[5][1]
    return True


def _air(n, k=1):
    """Room of a region for n units, with air to grow (a line more, a point more): an object that changes keeps its
    place. k: the room is a multiple of k (indices: whole segments)."""
    if not n:
        return 0
    m = n + n // 4 + 8
    return -(-m // k) * k


def _spans(ranges, gap=256):
    """[(a, e)] in ascending order -> joined where the gap is small (one write instead of many)."""
    out = []
    for a, e in ranges:
        if out and a - out[-1][1] <= gap:
            out[-1][1] = e
        else:
            out.append([a, e])
    return out


class _Buffers:
    """Strokes on the graphics card: per point its shape (SHAPE_FMT) and, in a buffer of its own, its width (WIDTH_FMT);
    the segments (4 indices each, lines with adjacency: the geometry shader lays the ribbon) and the ends (2 per stroke,
    drawn as round points) as index buffers into the same points. Room for n_pts points, n_seg segment indices and n_end
    end indices."""

    def __init__(self, renderer, n_pts, n_seg, n_end):
        ctx = renderer.ctx
        self.r = renderer
        self.n_pts, self.n_seg, self.n_end = n_pts, n_seg, n_end
        self.pts = ctx.buffer(reserve=max(n_pts, 1) * common_mod.SHAPE_FLOATS * 4, dynamic=True)
        self.wid = ctx.buffer(reserve=max(n_pts, 1) * common_mod.WIDTH_FLOATS * 4, dynamic=True)
        self.seg = ctx.buffer(reserve=max(n_seg, 1) * 4, dynamic=True)
        self.end = ctx.buffer(reserve=max(n_end, 1) * 4, dynamic=True)
        self.ribbon = ctx.vertex_array(renderer.ribbon_prog, [(self.pts, *common_mod.SHAPE_FMT),
                                                              (self.wid, *common_mod.WIDTH_FMT)],
                                       index_buffer=self.seg, index_element_size=4)
        self.caps = ctx.vertex_array(renderer.cap_prog, [(self.pts, *common_mod.SHAPE_FMT), (self.wid, "1f 4x", "in_width")],
                                     index_buffer=self.end, index_element_size=4)
        self._shadow = None

    def shadow(self):
        """The segments for the shadow map (lines cast shadows, render/shadow.py): place, row, width."""
        if self._shadow is None:
            self._shadow = self.r.ctx.vertex_array(self.r.shadow_line_prog, [
                (self.pts, common_mod.SHAPE_POS_LAGE, "in_pos", "in_lage"), (self.wid, "1f 4x", "in_width")],
                index_buffer=self.seg, index_element_size=4)
        return self._shadow

    def write(self, shape, wid, seg, ends):
        """Fill from the start (live strokes, flipbook)."""
        self.pts.write(shape)
        self.wid.write(wid)
        self.seg.write(seg)
        self.end.write(ends)

    def release(self):
        for res in (self.ribbon, self.caps, self._shadow, self.pts, self.wid, self.seg, self.end):
            if res is not None:
                res.release()


class _LiveTail:
    """What went up of the live strokes (_upload_live), so that a growing stroke sends only its new points: the
    entries without their points, the point counts, the points, the arc lengths over all strokes from the start
    (float64, before each stroke's own start is subtracted - as in stroke_data) and the widths per point."""

    def __init__(self, live, data, bufs):
        self.meta = [_live_meta(e) for e in live]
        self.counts = [len(e[0]) for e in live]
        n = len(data[0])
        self.pts = np.array(data[0][:, :3])
        pts = self.pts.astype("f8")
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
        last = np.cumsum(self.counts) - 1
        seg[last[:-1]] = 0.0
        self.arcg = np.concatenate([[0.0], np.cumsum(seg)])
        self.bufs = bufs
        assert len(self.arcg) == n

    def grow(self, live, bufs):
        """The same entries, only the last one longer: new points up -> (segment indices, ends) or None."""
        if bufs is not self.bufs or len(live) != len(self.counts) or any(m is None for m in self.meta):
            return None
        if [_live_meta(e) for e in live] != self.meta:
            return None
        counts = [len(e[0]) for e in live]
        if counts[:-1] != self.counts[:-1] or counts[-1] < self.counts[-1]:
            return None
        n_old, n = len(self.pts), sum(counts)
        if n > bufs.n_pts or 4 * (n - len(counts)) > bufs.n_seg:
            return None
        k = self.counts[-1]  # points the last stroke had
        last = np.asarray(live[-1][0], "f4").reshape(-1, 3)
        if not np.array_equal(last[:k], self.pts[n_old - k:]) or (len(live) > 1 and not np.array_equal(
                np.concatenate([np.asarray(e[0], "f4").reshape(-1, 3) for e in live[:-1]]), self.pts[:n_old - k])):
            return None
        new = last[k:]
        if len(new):
            # shape of the new points (per point, independent of its neighbours): as stroke_data, with the point
            # before them so that the entry has two points
            e = live[-1]
            shape = stroke_data([(last[k - 1:], np.zeros(len(new) + 1, "f4"), *e[2:])])[0][1:]
            bufs.pts.write(shape, offset=n_old * common_mod.SHAPE_FLOATS * 4)
            seg = np.linalg.norm(np.diff(last[k - 1:].astype("f8"), axis=0), axis=1)
            # (cumsum adds one after the other: from the last sum on it gives exactly what the sum over all gives)
            self.arcg = np.concatenate([self.arcg, np.cumsum(np.concatenate([self.arcg[-1:], seg]))[1:]])
            self.pts = np.concatenate([self.pts, new])
            self.counts = counts
            segs = _segment_indices(np.asarray(counts))
            first = 4 * (n_old - len(counts) - 1)  # from the old last segment of the stroke on (its successor changed)
            bufs.seg.write(segs[first:], offset=first * 4)
        else:
            segs = _segment_indices(np.asarray(counts))
        cnt = np.asarray(counts, np.int64)
        lastp = np.cumsum(cnt) - 1
        firstp = lastp - cnt + 1
        arcl = self.arcg - np.repeat(self.arcg[firstp], cnt)
        widths = np.concatenate([_fit(np.asarray(e[1], dtype="f4"), len(e[0])) for e in live])
        bufs.wid.write(width_data(widths, arcl, cnt))
        ends = np.stack([firstp, lastp], axis=1).reshape(-1).astype("i4")
        bufs.end.write(ends)
        return len(segs), len(ends)


def _live_meta(e):
    """An entry of the live strokes without its points and widths - None if it carries more (normals, an object):
    then it is always processed anew."""
    if len(e) > 5:
        return None
    return (tuple(float(x) for x in e[2]), float(e[3]) if len(e) > 3 else 1.0, tuple(e[4]) if len(e) > 4 else ())


class _Range:
    """The region of one object in a _Track: its entries as uploaded, where each entry begins (points, relative to the
    region), its processed data (shape, widths, arc lengths, segment and end indices relative to the region) and its
    place (first unit and room) in the buffers: points (shape and width buffer alike), segment indices, end indices."""
    __slots__ = ("ents", "at", "shape", "wid", "arcl", "seg", "ends", "v0", "vn", "i0", "inn", "e0", "en")


class _Track:
    """Strokes on the graphics card, a fixed region per object (PLAN_2, target picture: display): points, segments and
    ends, each with air. An object with other entries writes only its region: the same layout (the same point counts -
    every mouse movement of a drag) only the entries that are others, and of these only what is other - the width buffer
    for a write of widths, the colour for a change of mode, both buffers when the points moved; another layout mostly
    fits into the air, otherwise the object gets a new region at the end (the old one is dead). Point 0 of the buffers is
    dead (width -1): unused segment and end indices name it, the shaders draw nothing for it. One draw call draws the
    whole track. Only when the buffers are too small or more than half is dead, everything is laid anew into new
    buffers - from the arrays of the regions, nothing is processed again."""

    def __init__(self, renderer):
        self.r = renderer
        self.ranges = {}  # key of the object -> _Range
        self.bufs = None  # _Buffers
        self.v_end = self.i_end = self.e_end = 0  # used up to here
        self.tot = 0  # point room in dead regions

    def empty(self):
        if self.bufs is not None:
            self.bufs.release()
        self.__init__(self.r)

    def set(self, key, ents):
        """The entries of an object -> (entries processed, did points or widths change?)."""
        b = self.ranges.get(key)
        if b is not None and b.ents is ents:
            return 0, False
        if b is not None and len(b.ents) == len(ents):
            # same layout (the same point counts): per entry what is other - in one pass
            full, widths, colors, n, geo = [], [], [], 0, False
            for k, (x, y) in enumerate(zip(b.ents, ents)):
                if x is y:
                    continue
                if not _same_layout(x, y):
                    break
                if _same_shape(x, y):
                    w, c = x[1] is not y[1], tuple(x[2]) != tuple(y[2])
                    if not (w or c):
                        continue
                    if len(y[0]) >= 2:
                        if w:
                            widths.append(k)
                        if c:
                            colors.append(k)
                else:
                    w = x[1] is not y[1]
                    if len(y[0]) >= 2:
                        full.append(k)
                n += 1
                geo = geo or w or x[0] is not y[0]
            else:
                b.ents = ents
                if full or widths or colors:
                    self._patch(b, full, widths, colors)
                return n, geo
        if b is None and not ents:
            return 0, False
        if b is not None and b.ents and ents:
            done = self._splice(key, b, ents)
            if done is not None:
                return done, True
        self._new(key, b, ents)
        return len(ents), True

    def _splice(self, key, b, ents):
        """Another layout, but the entries at the start and at the end are the same objects as before (the eraser cut
        a few painting strokes of an object, a stroke came or went): only the entries in between are processed - the
        regions arrays before them stay, those after them move along (indices shifted). On the graphics card only from
        the first other entry on. -> number of entries processed, or None (nothing the same: _new)."""
        old = b.ents
        n_old, n_new = len(old), len(ents)
        p, top = 0, min(n_old, n_new)
        while p < top and old[p] is ents[p]:
            p += 1
        q = 0
        while q < top - p and old[n_old - 1 - q] is ents[n_new - 1 - q]:
            q += 1
        if p + q == 0:
            return None
        counts = np.diff(b.at)
        valid = np.concatenate([[0], np.cumsum(counts > 0)])  # entries with >= 2 points before each entry
        A, B = int(b.at[p]), int(b.at[n_old - q])  # points of the old middle
        sa, sb = 4 * (A - int(valid[p])), 4 * (B - int(valid[n_old - q]))  # its segment indices
        ea, eb = 2 * int(valid[p]), 2 * int(valid[n_old - q])  # its ends
        mid = ents[p:n_new - q]
        data = stroke_data(mid, self.r._transform_row) if mid else None
        if data is None:
            data = (np.zeros((0, common_mod.SHAPE_FLOATS), "f4"), np.zeros((0, common_mod.WIDTH_FLOATS), "f4"),
                    np.zeros(0), np.zeros(0, "i4"), np.zeros(0, "i4"))
        m = len(data[0])
        nb = _Range()
        nb.ents = ents
        n = np.array([len(e[0]) if len(e[0]) >= 2 else 0 for e in mid], np.int64)
        nb.at = np.concatenate([b.at[:p + 1], A + np.cumsum(n), b.at[n_old - q + 1:] - B + A + m])
        nb.shape = np.concatenate([b.shape[:A], data[0], b.shape[B:]])
        nb.wid = np.concatenate([b.wid[:A], data[1], b.wid[B:]])
        nb.arcl = np.concatenate([b.arcl[:A], data[2], b.arcl[B:]])
        nb.seg = np.concatenate([b.seg[:sa], data[3] + A, b.seg[sb:] - B + A + m]).astype("i4")
        nb.ends = np.concatenate([b.ends[:ea], data[4] + A, b.ends[eb:] - B + A + m]).astype("i4")
        if len(nb.shape) <= b.vn and len(nb.seg) <= b.inn and len(nb.ends) <= b.en:  # fits into its region
            nb.v0, nb.vn, nb.i0, nb.inn, nb.e0, nb.en = b.v0, b.vn, b.i0, b.inn, b.e0, b.en
            self.ranges[key] = nb
            seg, ends = self._indices(nb)
            if len(nb.shape) > A:
                self.bufs.pts.write(nb.shape[A:], offset=(nb.v0 + A) * common_mod.SHAPE_FLOATS * 4)
                self.bufs.wid.write(nb.wid[A:], offset=(nb.v0 + A) * common_mod.WIDTH_FLOATS * 4)
            if nb.inn > sa:
                self.bufs.seg.write(seg[sa:], offset=(nb.i0 + sa) * 4)
            if nb.en > ea:
                self.bufs.end.write(ends[ea:], offset=(nb.e0 + ea) * 4)
            counters.C["strich_teil_neu"] += len(mid)
            return len(mid)
        self._place(key, b, nb)  # (grew beyond its air: a new region)
        return len(mid)

    def gone(self, key):
        b = self.ranges.pop(key, None)
        if b is not None:
            self._kill(b)

    def _patch(self, b, full, widths, colors):
        """Same layout: write only what changed into the place of the entries - those with other points (or style,
        surfaces, normals, order: full) anew in both buffers; those with only other widths (a width drag) only their
        widths; those with another color (a change of mode recolors the lines) only their color."""
        ents = b.ents
        span = lambda k: (int(b.at[k]), int(b.at[k + 1]))
        shape_w, wid_w = [], []  # ranges (relative to the region) to write into the shape / width buffer
        if full:
            shape, wid, arcl, _, _ = stroke_data([ents[k] for k in full], self.r._transform_row)
            at = 0
            for k in full:
                a, e = span(k)
                b.shape[a:e], b.wid[a:e], b.arcl[a:e] = shape[at:at + e - a], wid[at:at + e - a], arcl[at:at + e - a]
                at += e - a
                shape_w.append((a, e))
            wid_w += shape_w
        if widths:
            counters.C["strich_breite"] += len(widths)
            spans = [span(k) for k in widths]
            new = width_data(np.concatenate([_fit(np.asarray(ents[k][1], dtype="f4"), e - a) for k, (a, e) in zip(widths, spans)]),
                             np.concatenate([b.arcl[a:e] for a, e in spans]), np.array([e - a for a, e in spans]))
            if spans[-1][1] - spans[0][0] == len(new):  # (contiguous: all entries of the region - a width drag of all)
                b.wid[spans[0][0]:spans[-1][1]] = new
            else:
                at = 0
                for a, e in spans:
                    b.wid[a:e] = new[at:at + e - a]
                    at += e - a
            wid_w += spans
        for k in colors:
            a, e = span(k)
            b.shape[a:e, common_mod.SHAPE_COLOR] = np.asarray(ents[k][2], "f4")
            shape_w.append((a, e))
        for a, e in _spans(sorted(shape_w)):
            self.bufs.pts.write(b.shape[a:e], offset=(b.v0 + a) * common_mod.SHAPE_FLOATS * 4)
        for a, e in _spans(sorted(wid_w)):
            self.bufs.wid.write(b.wid[a:e], offset=(b.v0 + a) * common_mod.WIDTH_FLOATS * 4)

    def _new(self, key, b, ents):
        """Another layout: process all entries of the object; into its region if they fit, otherwise a new one."""
        data = stroke_data(ents, self.r._transform_row) if ents else None
        nb = _Range()
        nb.ents = ents
        n = np.array([len(e[0]) if len(e[0]) >= 2 else 0 for e in ents], np.int64)
        nb.at = np.concatenate([[0], np.cumsum(n)])
        if data is None:
            data = (np.zeros((0, common_mod.SHAPE_FLOATS), "f4"), np.zeros((0, common_mod.WIDTH_FLOATS), "f4"),
                    np.zeros(0), np.zeros(0, "i4"), np.zeros(0, "i4"))
        nb.shape, nb.wid, nb.arcl, nb.seg, nb.ends = data
        if b is not None and len(nb.shape) <= b.vn and len(nb.seg) <= b.inn and len(nb.ends) <= b.en:
            nb.v0, nb.vn, nb.i0, nb.inn, nb.e0, nb.en = b.v0, b.vn, b.i0, b.inn, b.e0, b.en
            self.ranges[key] = nb
            self._write(nb)
            return
        self._place(key, b, nb)

    def _place(self, key, b, nb):
        """The processed region nb of the object key (replacing b, or new) at a new place: at the end of the buffers, or
        everything anew."""
        if b is not None:
            self._kill(b)
        nb.vn, nb.inn, nb.en = _air(len(nb.shape)), _air(len(nb.seg), 4), _air(len(nb.ends))
        self.ranges[key] = nb
        bufs = self.bufs
        if bufs is None or self.v_end + nb.vn > bufs.n_pts or self.i_end + nb.inn > bufs.n_seg \
                or self.e_end + nb.en > bufs.n_end or (self.tot > 65536 and 2 * self.tot > self.v_end):
            self._new_place()
            return
        nb.v0, nb.i0, nb.e0 = self.v_end, self.i_end, self.e_end
        self.v_end, self.i_end, self.e_end = self.v_end + nb.vn, self.i_end + nb.inn, self.e_end + nb.en
        self._write(nb)

    @staticmethod
    def _indices(b):
        """Segment and end indices of a region at its place: absolute, the rest names the dead point 0."""
        seg = np.zeros(b.inn, "i4")
        seg[:len(b.seg)] = b.seg + b.v0
        ends = np.zeros(b.en, "i4")
        ends[:len(b.ends)] = b.ends + b.v0
        return seg, ends

    def _write(self, b):
        seg, ends = self._indices(b)
        if len(b.shape):
            self.bufs.pts.write(b.shape, offset=b.v0 * common_mod.SHAPE_FLOATS * 4)
            self.bufs.wid.write(b.wid, offset=b.v0 * common_mod.WIDTH_FLOATS * 4)
        if b.inn:
            self.bufs.seg.write(seg, offset=b.i0 * 4)
        if b.en:
            self.bufs.end.write(ends, offset=b.e0 * 4)

    def _kill(self, b):
        """The region of an object that has another one now (or is gone): its segments and ends name the dead point."""
        self.tot += b.vn
        if self.bufs is None:
            return
        if b.inn:
            self.bufs.seg.write(np.zeros(b.inn, "i4"), offset=b.i0 * 4)
        if b.en:
            self.bufs.end.write(np.zeros(b.en, "i4"), offset=b.e0 * 4)

    def _new_place(self):
        """All regions one after the other into new buffers (twice the room used): growing, or too much dead."""
        if self.bufs is not None:
            self.bufs.release()
        bs = list(self.ranges.values())
        v0, i0, e0 = 1, 0, 0  # (point 0: the dead one)
        for b in bs:
            b.v0, b.i0, b.e0 = v0, i0, e0
            v0, i0, e0 = v0 + b.vn, i0 + b.inn, e0 + b.en
        self.v_end, self.i_end, self.e_end, self.tot = v0, i0, e0, 0
        self.bufs = _Buffers(self.r, max(2 * v0, 4096), max(2 * i0, 8192), max(2 * e0, 1024))
        shape = np.zeros((v0, common_mod.SHAPE_FLOATS), "f4")
        wid = np.zeros((v0, common_mod.WIDTH_FLOATS), "f4")
        wid[0, 0] = -1.0  # the dead point
        seg = np.zeros(i0, "i4")
        ends = np.zeros(e0, "i4")
        for b in bs:
            shape[b.v0:b.v0 + len(b.shape)], wid[b.v0:b.v0 + len(b.wid)] = b.shape, b.wid
            seg[b.i0:b.i0 + b.inn], ends[b.e0:b.e0 + b.en] = self._indices(b)
        self.bufs.write(shape, wid, seg, ends)
        counters.C["strich_neu_gelegt"] += 1

    def job(self):
        """(buffers, first segment index, segment indices, first end, ends) for _draw_strokes - the whole track, or
        None."""
        return (self.bufs, 0, self.i_end, 0, self.e_end) if self.bufs is not None and self.i_end else None

    def check(self):
        """Test check mode: every region holds what the full processing of its entries gives, the graphics card
        holds the regions."""
        same = lambda x, y: x.shape == y.shape and np.allclose(x, y, rtol=1e-5, atol=1e-5)  # arc length: rounding
        read = lambda buf, n, at, k, dtype: np.frombuffer(buf.read(size=n * k * 4, offset=at * k * 4), dtype)
        for key, b in self.ranges.items():
            data = stroke_data(b.ents, self.r._transform_row) if b.ents else None
            if data is None:
                assert not len(b.shape) and not len(b.ends), f"strokes of {key}: region holds data of no stroke"
                continue
            shape, wid, arcl, seg, ends = data
            assert np.array_equal(shape, b.shape), f"strokes of {key}: partial upload differs (shape)"
            assert same(wid, b.wid) and same(arcl, b.arcl), f"strokes of {key}: partial upload differs (widths)"
            assert np.array_equal(seg, b.seg) and np.array_equal(ends, b.ends), f"segments/ends of {key} differ"
            n = len(b.shape)
            gpu = read(self.bufs.pts, n, b.v0, common_mod.SHAPE_FLOATS, "f4").reshape(b.shape.shape)
            assert np.array_equal(gpu, b.shape), f"GPU shape buffer of the strokes of {key} differs"
            gpu = read(self.bufs.wid, n, b.v0, common_mod.WIDTH_FLOATS, "f4").reshape(b.wid.shape)
            assert np.array_equal(gpu, b.wid), f"GPU width buffer of the strokes of {key} differs"
            want_seg, want_ends = self._indices(b)
            assert np.array_equal(read(self.bufs.seg, b.inn, b.i0, 1, "i4"), want_seg), f"GPU segments of {key} differ"
            assert np.array_equal(read(self.bufs.end, b.en, b.e0, 1, "i4"), want_ends), f"GPU ends of {key} differ"
        if self.bufs is not None:
            assert read(self.bufs.wid, 1, 0, common_mod.WIDTH_FLOATS, "f4")[0] == -1.0, "the dead point is alive"


class StrokesMixin:
    def _draw_lines(self, vp, lines):
        """Thin lines (outlines of the drawing surfaces): [(polyline (N,3), rgba, highlighted, surface id, key of the
        object the polyline stands relative to or None)]."""
        lines = [l for l in lines if len(l[0]) >= 2]
        if not lines:
            return
        counts = [2 * (len(pts) - 1) for pts, *_ in lines]
        key = tuple((id(l[0]), len(l[0])) for l in lines)
        if key != getattr(self, "_line_key", None) or self._line_buf is None:  # upload only on changes
            segs = [np.stack([pts[:-1], pts[1:]], axis=1).reshape(-1, 3) for pts, *_ in lines]
            data = np.ascontiguousarray(np.vstack(segs), dtype="f4")
            if self._line_buf is None or data.nbytes > self._line_buf[2]:
                if self._line_buf is not None:
                    self._line_buf[1].release()
                    self._line_buf[0].release()
                cap = max(data.nbytes * 2, 1 << 15)
                vbo = self.ctx.buffer(reserve=cap, dynamic=True)
                vao = self.ctx.vertex_array(self.outline_prog, [(vbo, "3f", "in_pos")])
                self._line_buf = (vbo, vao, cap)
            self._line_buf[0].write(data.tobytes())
            self._line_key = key
            self._line_keep = [l[0] for l in lines]  # keeps the ids valid
        vbo, vao = self._line_buf[:2]
        prog = self.outline_prog
        prog["vp"].write(common_mod._mat_bytes(vp))
        prog["bias"].value = 0.0
        prog["grain"].value = 0.0
        self._occl_uniforms(prog, under=-1.0)
        self._transform_uniforms(prog)
        first = 0
        for (pts, rgba, highlighted, sid, key), n in zip(lines, counts):
            self._occl_owner(prog, owner=sid)
            prog["lage_row"].value = self._transform_row(key)
            _, border_a, width = theme.PLANE_EMPHASIS[int(highlighted)]
            prog["color"].value = (*rgba[:3], border_a)
            self.ctx.line_width = width
            vao.render(moderngl.LINES, vertices=n, first=first)
            first += n
        self.ctx.line_width = 1.0

    def _upload_strokes(self, strokes):
        """The strokes of the scene into their regions (_Spur): lines and painting per object. strokes: the stroke list
        of the display (display_lists.Striche) - it says which objects have other entries than in the list uploaded
        last (other_since); only these are looked at. If it does not know that list (the first one, after a reset of
        the transform table), every object is looked at by the identity of its entries."""
        if strokes is self._stroke_list:
            return  # same list as in the last frame (camera, a drag of whole objects): nothing to do
        keys = strokes.other_since(self._stroke_list)
        je = strokes.je
        if keys is None:  # (in the order of the list: the regions lie in the order of the objects)
            keys = list(je) + [k for k in {**self._lines.ranges, **self._paint.ranges} if k not in je]
        elif len(keys) > 1:  # new regions are laid in the order of the objects (the order strokes overlap in)
            keys = sorted(keys, key=strokes.position)
        n, geo = 0, False
        for k in keys:
            if k not in je:
                self._lines.gone(k)
                self._paint.gone(k)
                geo = True
                continue
            lines, paint = je[k]
            a, ga = self._lines.set(k, lines)
            b, gb = self._paint.set(k, paint)
            n, geo = n + a + b, geo or ga or gb
        self._stroke_list = strokes
        if n or geo:
            self._stroke_rev += 1
            self._stroke_geo_rev += geo
            counters.C["strich_upload"] += n
        if self.VERIFY_STROKES:
            self._lines.check()
            self._paint.check()

    def _fill_stroke_buffers(self, data, bufs):
        """Write stroke data (stroke_data) from the start into (growing) buffers -> buffers."""
        shape, wid, _arcl, seg, ends = data
        if bufs is None or len(shape) > bufs.n_pts or len(seg) > bufs.n_seg or len(ends) > bufs.n_end:
            if bufs is not None:
                bufs.release()
            bufs = _Buffers(self, max(2 * len(shape), 4096), max(2 * len(seg), 8192), max(2 * len(ends), 1024))
        bufs.write(shape, wid, seg, ends)
        return bufs

    def _upload_live(self, live):
        """Live strokes (running stroke, previews) into their own small buffer. While a stroke grows (every mouse
        movement of drawing: the last entry has more points, all before it are the same) only the new points go up
        (_LiveTail) - their shape and the segments from the old end on; the widths of all points (2 floats each: the
        pen pressure is spread anew over the whole stroke, the grain follows the mean width) and the ends anew.
        Anything else (another stroke, a shape that moves, copies under generators): everything anew."""
        bufs, _ = self._live
        live = [s for s in live if len(s[0]) >= 2]
        if not live:
            self._live, self._live_tail = (bufs, (0, 0)), None
            return
        tail = getattr(self, "_live_tail", None)
        grown = tail.grow(live, bufs) if tail is not None and bufs is not None else None
        if grown is not None:
            self._live = (bufs, grown)
            counters.C["strich_live_anhang"] += 1
        else:
            data = stroke_data(live, self._transform_row)
            bufs = self._fill_stroke_buffers(data, bufs)
            self._live = (bufs, (len(data[3]), len(data[4])))
            self._live_tail = _LiveTail(live, data, bufs)
        if self.VERIFY_STROKES:  # tests: the buffers hold what processing everything gives
            shape, wid, _arcl, seg, ends = stroke_data(live, self._transform_row)
            read = lambda buf, n, dtype: np.frombuffer(buf.read(size=n * 4), dtype)
            assert np.array_equal(read(bufs.pts, shape.size, "f4").reshape(shape.shape), shape), "live shape differs"
            assert np.array_equal(read(bufs.wid, wid.size, "f4").reshape(wid.shape), wid), "live widths differ"
            assert np.array_equal(read(bufs.seg, len(seg), "i4"), seg), "live segments differ"
            assert np.array_equal(read(bufs.end, len(ends), "i4"), ends), "live ends differ"
            assert self._live[1] == (len(seg), len(ends))

    def _upload_flip(self, flip):
        """Flipbook buffer: reprocessed only when the fingerprint of the drawings changes (it holds the arrays
        via the entries - ids stay valid). Per frame only the ranges of the named groups."""
        if not flip:
            self._flip_jobs = []
            return
        entries, key, groups, jobs = flip
        if key != self._flip_key or self._flip_buf is None:
            data = stroke_data(entries, self._transform_row)
            if data is None:
                self._flip_jobs, self._flip_key = [], key
                return
            self._flip_buf = self._fill_stroke_buffers(data, self._flip_buf)
            # per entry (all with >= 2 points): 4 (n-1) segment indices and 2 ends
            n_idx = np.array([4 * (len(e[0]) - 1) for e in entries], np.int64)
            start = np.concatenate([[0], np.cumsum(n_idx)])
            self._flip_ranges = {g: (int(start[i0]), int(start[i0 + n] - start[i0]), 2 * i0, 2 * n)
                                 for g, (i0, n) in groups.items()}
            self._flip_key, self._flip_keep = key, entries
        self._flip_jobs = [(self._flip_ranges[g], fade) for g, fade in jobs if g in self._flip_ranges]

    def _draw_strokes(self, vp, size, focal, min_px, fade=1.0, part="lines", only=None, paint_real=False, live=True):
        """Strokes as camera ribbons (laid by the geometry shader) plus round ends (point sprites). Where the ribbon
        already lies, the end point loses the depth test - so nothing is blended twice.
        part: "paint" = only the painting strokes, "lines" = the rest. only: exactly these ranges
        [(buffers, first segment index, segment indices, first end, ends)] (flipbook). paint_real: depth pass of the
        painting (real depth instead of paint order; see render). live: with the running stroke
        (part "lines"), False: without, "only": just it."""
        if only is not None:
            jobs = [j for j in only if j[0] is not None and j[2]]
        else:
            job = (self._paint if part == "paint" else self._lines).job()
            jobs = [job] if job is not None else []
            if live == "only":
                jobs = []
            if part == "lines" and live and self._live[1][0]:  # the running stroke: on top, from its own buffer
                jobs.append((self._live[0], 0, self._live[1][0], 0, self._live[1][1]))
        if not jobs:
            return
        self._light_uniforms(self.ribbon_prog)
        self._light_uniforms(self.cap_prog)  # ends: same shadow as the adjoining line piece
        for prog in (self.ribbon_prog, self.cap_prog):
            self._occl_uniforms(prog)
            prog["vp"].write(common_mod._mat_bytes(vp))
            prog["half_vp"].value = (size[0] / 2, size[1] / 2)
            prog["focal"].value = focal
            prog["min_px"].value = min_px
            prog["bias"].value = STROKE_BIAS
            prog["grain"].value = PENCIL_GRAIN * theme.STROKE_GRAIN
            prog["fade"].value = fade
            prog["paint_real"].value = 1.0 if paint_real else 0.0
            self._plane_glaze_uniforms(prog)
            self._transform_uniforms(prog)
        for bufs, f_idx, c_idx, f_cap, c_cap in jobs:
            bufs.ribbon.render(moderngl.LINES_ADJACENCY, vertices=c_idx, first=f_idx)
            self.ctx.enable(moderngl.PROGRAM_POINT_SIZE)
            # Qt gives a compatibility context: there point sprites (gl_PointCoord) need this switch, otherwise
            # the shader discards everything and the strokes end square
            self._gl.glEnable(common_mod.GL_POINT_SPRITE)
            bufs.caps.render(moderngl.POINTS, vertices=c_cap, first=f_cap)
            self.ctx.disable(moderngl.PROGRAM_POINT_SIZE)


# sibling modules used at call time (imported last: they import names from this module)
from . import common as common_mod  # noqa: E402
