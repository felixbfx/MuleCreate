"""Strokes: ribbon and cap geometry of lines and paint strokes, their buffers and partial upload, and drawing.
(Part of the renderer: sketch_machine/renderer.py assembles Renderer from these mixins.)"""
import moderngl
import numpy as np

from .. import theme
from .. import counters
from .common import NOISE, OCCL_LIB, OCCL_VIEW, SHADOW_LIB, TRANSFORM_LIB


PENCIL_GRAIN = 1.0  # strength of the pencil texture (0 = smooth strokes)


LIGHT_EDGE_GAIN = 0.25  # light edge of the lines: this much lighter than the line (subtle, no hard white fringe)


STROKE_BIAS = 3e-5  # depth lead of the strokes (they lie visibly on surfaces)


RIBBON_VS = """
#version 330
""" + TRANSFORM_LIB + """
uniform mat4 vp;
uniform vec2 half_vp;   // half framebuffer size in pixels
uniform float focal;    // 1 / tan(fov/2), orthographic 1 / half image height (w is then 1)
uniform float min_px;   // minimum width so that distant strokes do not vanish
uniform float bias;     // pull slightly towards the camera so that strokes on surfaces do not flicker
in vec3 in_pos;
in vec3 in_prev;
in vec3 in_next;
in float in_width;
in float in_side;
in float in_arc;   // arc length in stroke widths (texture sticks to the stroke)
in vec4 in_color;
uniform vec3 eye;        // light mode: view direction per point (perspective) ...
uniform vec3 view_back;  // ... or orthographic
uniform float ortho;
uniform vec3 sun_dir;    // direction to the sun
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
in vec4 in_owner;         // drawing surfaces the stroke belongs to (-1 = none)
flat out vec4 v_owner;
in vec3 in_normal;        // paint stroke: surface normal (otherwise 0)
in float in_layer;        // paint stroke: order 0..1 (newer = higher = on top)
in float in_lage;         // row of the stroke's object in the Lage table (0: the points are world points)
uniform float paint_real; // paint stroke: 0 = depth by paint order, 1 = its real depth (depth pass before the strokes)
void main() {
    float layer = in_layer;
    vec3 pos = in_pos, prev = in_prev, next = in_next, normal = in_normal;
    float width = in_width;
    int row = int(in_lage + 0.5);
    if (row > 0) {  // points relative to the object: its Lage puts them into the world
        pos = lage_point(row, in_pos);
        prev = lage_point(row, in_prev);
        next = lage_point(row, in_next);
        normal = lage_normal(row, in_normal);
        width = in_width * lage_size(row);
    }
    v_wpos = pos;
    v_owner = in_owner;
    float brush = step(1.5, abs(in_side));  // brush: side +-2
    if (length(normal) > 0.5) {
        // Paint stroke: flat in the surface (width across the stroke in the surface plane), becomes narrower under a flat view
        // like paint on paper; depth = paint order (the newest is on top, hiding is handled by the
        // coverage map)
        float fside = in_side / (1.0 + brush);
        vec3 T = next - prev;
        T = length(T) > 1e-9 ? normalize(T) : vec3(1.0, 0.0, 0.0);
        vec3 B = cross(normalize(normal), T);
        B = length(B) > 1e-6 ? normalize(B) : vec3(0.0, 1.0, 0.0);
        vec4 cf = vp * vec4(pos + B * fside * width * 0.5, 1.0);
        float wf = max(cf.w, 1e-5);
        gl_Position = vec4(cf.xy, paint_real > 0.5 ? cf.z : (0.9 - 1.8 * layer) * cf.w, cf.w);
        v_color = in_color;
        v_w = cf.w;
        v_side = fside;
        v_arc = in_arc;
        v_px = max(width * focal * half_vp.y / wf, min_px);
        v_brush = brush;
        v_light = 0.0;  // no painted light edge (lies on the surface); shadow applies
        v_tan = vec3(0.0);
        v_rad = 0.0;
        return;
    }
    float side = in_side / (1.0 + brush);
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
    v_color = in_color;
    v_w = c.w;
    v_side = side;
    v_arc = in_arc;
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
""" + NOISE + SHADOW_LIB + OCCL_VIEW + OCCL_LIB + """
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
""" + NOISE + SHADOW_LIB + OCCL_VIEW + OCCL_LIB + """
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
        return;
    }
    float fine = hash12(floor(vec2(q.x * 2.5, (q.y + 1.0) * 3.0)) + v_seed * 97.0);  // grain as fine as in the stroke
    float holes = mix(0.07, 0.38, smoothstep(0.3, 1.0, r)) * grain * smoothstep(1.2, 3.5, v_px);
    if (fine < holes) discard;
    f_color = vec4(v_color.a > 1.5 ? v_color.rgb : plane_glaze(v_wpos, cap_light(v_color.rgb)),
                   min(v_color.a, 1.0) * (vis >= 1.0 ? fade : vis * fade));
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


def stroke_buffers(curves, row_of=None):
    """(vertex data, indices, ends) of the strokes - ribbons and ends from ONE processing of the entries.
    An entry: (points, widths, rgba[, style, surface ids, (normals, order) or None, key of its object]). With a key
    the points, widths and normals stand relative to that object (transform table, row_of), otherwise in the world."""
    arrays = _stroke_arrays(curves, row_of)
    if arrays is None:
        return None, None, None
    return (*ribbon_vertices(curves, arrays), cap_vertices(curves, arrays))


def ribbon_vertices(curves, arrays=None, row_of=None):
    """[(points (N,3), widths (N,), rgba)] -> (vertex data, indices) for camera ribbons.
    Two vertices per point (left/right), two triangles per segment."""
    arrays = _stroke_arrays(curves, row_of) if arrays is None else arrays
    if arrays is None:
        return None, None
    pts, widths, colors, counts, styles, owners, normals, layers, rows = arrays
    last = np.cumsum(counts) - 1
    first = last - counts + 1
    # arc length per stroke in stroke widths: coordinate of the pencil grain along the stroke
    # sum in double precision: the sum runs over ALL strokes - in single precision the grain of a
    # stroke depended on how many precede it in the buffer (and the partial upload of single strokes would deviate)
    seg = np.linalg.norm(np.diff(pts.astype("f8"), axis=0), axis=1)
    seg[last[:-1]] = 0.0  # no jump from the end of one stroke to the next
    arc = np.concatenate([[0.0], np.cumsum(seg)])
    arc -= np.repeat(arc[first], counts)
    arc /= np.maximum(np.repeat(np.add.reduceat(widths, first) / counts, counts), 1e-6)
    prev = np.roll(pts, 1, axis=0)
    prev[first] = pts[first]
    nxt = np.roll(pts, -1, axis=0)
    nxt[last] = pts[last]
    n = len(pts)
    per_point = np.hstack([pts, prev, nxt, widths[:, None]])
    side = (np.tile(np.array([-1.0, 1.0], dtype="f4"), n) * np.repeat(styles, 2))[:, None]  # brush: ±2
    verts = np.hstack([np.repeat(per_point, 2, axis=0), side, np.repeat(arc[:, None], 2, axis=0),
                       np.repeat(colors, 2, axis=0), np.repeat(owners, 2, axis=0), np.repeat(normals, 2, axis=0),
                       np.repeat(layers[:, None], 2, axis=0), np.repeat(rows[:, None], 2, axis=0)])
    return np.ascontiguousarray(verts, dtype="f4"), _ribbon_indices(counts)


def _ribbon_indices(counts):
    """Triangle indices of the ribbons of strokes with these point counts (each >= 2): two triangles per segment,
    two vertices per point - they depend on nothing but the counts."""
    counts = np.asarray(counts, np.int64)
    seg = np.ones(int(counts.sum()), bool)
    seg[np.cumsum(counts) - 1] = False  # no segment from the end of one stroke to the start of the next
    base = 2 * np.flatnonzero(seg)
    return np.stack([base, base + 1, base + 2, base + 1, base + 3, base + 2], axis=1).reshape(-1).astype("i4")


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


def _only_color(a, b):
    """Two entries that differ at most in color (a mode change recolors the lines): same
    points, widths, normals (by identity), same style, same surfaces, same object."""
    if a[0] is not b[0] or a[1] is not b[1] or len(a) != len(b):
        return False
    if len(a) > 3 and a[3] != b[3] or len(a) > 4 and list(a[4]) != list(b[4]) or len(a) > 6 and a[6] != b[6]:
        return False
    if len(a) > 5:
        if a[5] is None or b[5] is None:
            return a[5] is b[5]
        return a[5][0] is b[5][0] and a[5][1] == b[5][1]
    return True


def cap_vertices(curves, arrays=None, row_of=None):
    """End points of all strokes as (position, width, rgba) for the round ends."""
    arrays = _stroke_arrays(curves, row_of) if arrays is None else arrays
    if arrays is None:
        return None
    pts, widths, colors, counts, styles, owners, normals, layers, rows = arrays
    last = np.cumsum(counts) - 1
    ends = np.stack([last - counts + 1, last], axis=1).reshape(-1)
    return np.ascontiguousarray(np.hstack([pts[ends], widths[ends, None], colors[ends], owners[ends],
                                           styles[ends, None], normals[ends], layers[ends, None], rows[ends, None]]),
                                dtype="f4")


def _air(n, k=1):
    """Room of a region for n units, with air to grow (a line more, a point more): an object that changes keeps its
    place. k: the room is a multiple of k (indices: whole triangles)."""
    if not n:
        return 0
    m = n + n // 4 + 8
    return -(-m // k) * k


class _Range:
    """The region of one object in a _Spur: its entries as uploaded, where each entry begins (vertices, ends, relative
    to the region), its processed data and its place (first unit and room) in the three buffers."""
    __slots__ = ("ents", "at", "cap_at", "verts", "idx", "caps", "v0", "vn", "i0", "inn", "c0", "cn")


class _Track:
    """Strokes on the graphics card, a fixed region per object (PLAN_2, target picture: display): vertices of the ribbons,
    their triangles (indices) and the round ends, each with air. An object with other entries writes only its region:
    the same layout (the same point counts - every mouse movement of a drag) only the entries that are others; another
    layout mostly fits into the air, otherwise the object gets a new region at the end (the old one is dead). Unused
    indices are degenerate triangles (all three on the first vertex of the region), unused ends dead points (width -1).
    One draw call draws the whole track. Only when the buffers are too small or more than half is dead, everything is
    laid anew into new buffers - from the arrays of the regions, nothing is processed again."""

    def __init__(self, renderer):
        self.r = renderer
        self.ranges = {}  # key of the object -> _Bereich
        self.ribbon = self.capbuf = None  # (vbo, ibo, vao), (vbo, vao) - as _draw_strokes takes them
        self.v_end = self.i_end = self.c_end = 0  # used up to here
        self.v_cap = self.i_cap = self.c_cap = 0  # room of the buffers
        self.tot = 0  # vertex room in dead regions

    def empty(self):
        for res in (self.ribbon or ()) + (self.capbuf or ()):
            res.release()
        self.__init__(self.r)

    def set(self, key, ents):
        """The entries of an object -> (entries processed, did points or widths change?)."""
        b = self.ranges.get(key)
        if b is not None and b.ents is ents:
            return 0, False
        if b is not None and len(b.ents) == len(ents) and all(x is y or _same_layout(x, y) for x, y in zip(b.ents, ents)):
            changed = [k for k, (x, y) in enumerate(zip(b.ents, ents)) if x is not y and not _stroke_same(x, y)]
            geo = any(b.ents[k][0] is not ents[k][0] or b.ents[k][1] is not ents[k][1] for k in changed)
            old, b.ents = b.ents, ents
            if changed:
                self._patch(b, changed, old)
            return len(changed), geo
        if b is None and not ents:
            return 0, False
        self._new(key, b, ents)
        return len(ents), True

    def gone(self, key):
        b = self.ranges.pop(key, None)
        if b is not None:
            self._kill(b)

    def _patch(self, b, changed, old):
        """Same layout: process only the entries changed and write them into their place. An entry whose only change
        is its color (a change of mode recolors the lines) gets only its color written - its ribbon stays as it is."""
        todo = [k for k in changed if len(b.ents[k][0]) >= 2]
        if not todo:
            return
        color = {k for k in todo if _only_color(old[k], b.ents[k])}
        full = [k for k in todo if k not in color]
        if full:
            new_v, _, new_c = stroke_buffers([b.ents[k] for k in full], self.r._transform_row)
            v_at = c_at = 0
            for k in full:
                a, e, ca = int(b.at[k]), int(b.at[k + 1]), int(b.cap_at[k])
                b.verts[a:e] = new_v[v_at:v_at + (e - a)]
                b.caps[ca:ca + 2] = new_c[c_at:c_at + 2]
                v_at, c_at = v_at + e - a, c_at + 2
        for k in color:
            c = np.asarray(b.ents[k][2], "f4")
            a, e, ca = int(b.at[k]), int(b.at[k + 1]), int(b.cap_at[k])
            b.verts[a:e, common_mod.RIBBON_COLOR] = c
            b.caps[ca:ca + 2, common_mod.CAP_COLOR] = c
        spans = []
        for k in todo:  # (in the order of the region)
            a, e, ca = int(b.at[k]), int(b.at[k + 1]), int(b.cap_at[k])
            if spans and a - spans[-1][1] <= 256:  # small gap: along with it instead of another write
                spans[-1][1], spans[-1][3] = e, ca + 2
            else:
                spans.append([a, e, ca, ca + 2])
        for a, e, ca, ce in spans:
            self.ribbon[0].write(b.verts[a:e], offset=(b.v0 + a) * common_mod.RIBBON_FLOATS * 4)
            self.capbuf[0].write(b.caps[ca:ce], offset=(b.c0 + ca) * common_mod.CAP_FLOATS * 4)

    def _new(self, key, b, ents):
        """Another layout: process all entries of the object; into its region if they fit, otherwise a new one."""
        verts, idx, caps = stroke_buffers(ents, self.r._transform_row) if ents else (None, None, None)
        nb = _Range()
        nb.ents = ents
        n = np.array([len(e[0]) if len(e[0]) >= 2 else 0 for e in ents], np.int64)
        nb.at = np.concatenate([[0], np.cumsum(2 * n)])
        nb.cap_at = np.concatenate([[0], np.cumsum(2 * (n > 0))])
        nb.verts = verts if verts is not None else np.zeros((0, common_mod.RIBBON_FLOATS), "f4")
        nb.idx = idx if idx is not None else np.zeros(0, "i4")
        nb.caps = caps if caps is not None else np.zeros((0, common_mod.CAP_FLOATS), "f4")
        if b is not None and len(nb.verts) <= b.vn and len(nb.idx) <= b.inn and len(nb.caps) <= b.cn:
            nb.v0, nb.vn, nb.i0, nb.inn, nb.c0, nb.cn = b.v0, b.vn, b.i0, b.inn, b.c0, b.cn
            self.ranges[key] = nb
            self._write(nb)
            return
        if b is not None:
            self._kill(b)
        nb.vn, nb.inn, nb.cn = _air(len(nb.verts)), _air(len(nb.idx), 3), _air(len(nb.caps))
        self.ranges[key] = nb
        if self.ribbon is None or self.v_end + nb.vn > self.v_cap or self.i_end + nb.inn > self.i_cap \
                or self.c_end + nb.cn > self.c_cap or (self.tot > 65536 and 2 * self.tot > self.v_end):
            self._new_place()
            return
        nb.v0, nb.i0, nb.c0 = self.v_end, self.i_end, self.c_end
        self.v_end, self.i_end, self.c_end = self.v_end + nb.vn, self.i_end + nb.inn, self.c_end + nb.cn
        self._write(nb)

    def _data(self, b):
        """The three blocks of a region at its place: vertices, indices (absolute, the rest degenerate), ends (the rest dead)."""
        idx = np.full(b.inn, b.v0, "i4")
        idx[:len(b.idx)] = b.idx + b.v0
        caps = np.tile(common_mod._DEAD_END, (b.cn, 1))
        caps[:len(b.caps)] = b.caps
        return idx, caps

    def _write(self, b):
        idx, caps = self._data(b)
        if len(b.verts):
            self.ribbon[0].write(b.verts, offset=b.v0 * common_mod.RIBBON_FLOATS * 4)
        if b.inn:
            self.ribbon[1].write(idx, offset=b.i0 * 4)
        if b.cn:
            self.capbuf[0].write(caps, offset=b.c0 * common_mod.CAP_FLOATS * 4)

    def _kill(self, b):
        """The region of an object that has another one now (or is gone): its triangles degenerate, its ends dead."""
        self.tot += b.vn
        if self.ribbon is None:
            return
        if b.inn:
            self.ribbon[1].write(np.full(b.inn, b.v0, "i4"), offset=b.i0 * 4)
        if b.cn:
            self.capbuf[0].write(np.tile(common_mod._DEAD_END, (b.cn, 1)), offset=b.c0 * common_mod.CAP_FLOATS * 4)

    def _new_place(self):
        """All regions one after the other into new buffers (twice the room used): growing, or too much dead."""
        ctx, r = self.r.ctx, self.r
        for res in (self.ribbon or ()) + (self.capbuf or ()):
            res.release()
        bs = list(self.ranges.values())
        v0 = i0 = c0 = 0
        for b in bs:
            b.v0, b.i0, b.c0 = v0, i0, c0
            v0, i0, c0 = v0 + b.vn, i0 + b.inn, c0 + b.cn
        self.v_end, self.i_end, self.c_end, self.tot = v0, i0, c0, 0
        self.v_cap, self.i_cap, self.c_cap = max(2 * v0, 4096), max(2 * i0, 8192), max(2 * c0, 1024)
        vbo = ctx.buffer(reserve=self.v_cap * common_mod.RIBBON_FLOATS * 4, dynamic=True)
        ibo = ctx.buffer(reserve=self.i_cap * 4, dynamic=True)
        cbo = ctx.buffer(reserve=self.c_cap * common_mod.CAP_FLOATS * 4, dynamic=True)
        self.ribbon = (vbo, ibo, ctx.vertex_array(r.ribbon_prog, [(vbo, *common_mod.RIBBON_FMT)], index_buffer=ibo,
                                                  index_element_size=4))
        self.capbuf = (cbo, ctx.vertex_array(r.cap_prog, [(cbo, *common_mod.CAP_FMT)]))
        if not bs:
            return
        verts = np.zeros((v0, common_mod.RIBBON_FLOATS), "f4")
        idx = np.empty(i0, "i4")
        caps = np.empty((c0, common_mod.CAP_FLOATS), "f4")
        for b in bs:
            verts[b.v0:b.v0 + len(b.verts)] = b.verts
            idx[b.i0:b.i0 + b.inn], caps[b.c0:b.c0 + b.cn] = self._data(b)
        vbo.write(verts)
        ibo.write(idx)
        cbo.write(caps)
        counters.C["strich_neu_gelegt"] += 1

    def job(self):
        """(ribbon, ends, first index, indices, first end, ends) for _draw_strokes - the whole track, or None."""
        return (self.ribbon, self.capbuf, 0, self.i_end, 0, self.c_end) if self.ribbon is not None and self.i_end else None

    def check(self):
        """Test check mode: every region holds what the full processing of its entries gives, the graphics card
        holds the regions."""
        same = lambda x, y: x.shape == y.shape and np.allclose(x, y, rtol=1e-5, atol=1e-5)  # arc length: rounding
        for key, b in self.ranges.items():
            verts, idx, caps = stroke_buffers(b.ents, self.r._transform_row) if b.ents else (None, None, None)
            if verts is None:
                assert not len(b.verts) and not len(b.caps), f"strokes of {key}: region holds data of no stroke"
                continue
            assert same(verts, b.verts), f"strokes of {key}: partial upload differs"
            assert same(caps, b.caps) and np.array_equal(idx, b.idx), f"stroke ends/indices of {key} differ"
            gpu = np.frombuffer(self.ribbon[0].read(size=b.verts.nbytes, offset=b.v0 * common_mod.RIBBON_FLOATS * 4), "f4")
            assert np.array_equal(gpu.reshape(b.verts.shape), b.verts), f"GPU buffer of the strokes of {key} differs"
            want_idx, want_caps = self._data(b)
            gpu = np.frombuffer(self.ribbon[1].read(size=want_idx.nbytes, offset=b.i0 * 4), "i4")
            assert np.array_equal(gpu, want_idx), f"GPU indices of the strokes of {key} differ"
            gpu = np.frombuffer(self.capbuf[0].read(size=want_caps.nbytes, offset=b.c0 * common_mod.CAP_FLOATS * 4), "f4")
            assert np.array_equal(gpu.reshape(want_caps.shape), want_caps), f"GPU ends of the strokes of {key} differ"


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

    def _fill_stroke_buffers(self, verts, idx, caps, ribbon, capbuf, from_vertex=0, from_cap=0):
        """Write ribbon and end-point data into (growing) GPU buffers -> (ribbon, caps). from_vertex / from_cap: the
        buffers hold the same data up to there (if they need not grow, only the rest is written)."""
        ctx = self.ctx
        if ribbon is None or verts.nbytes > ribbon[3] or idx.nbytes > ribbon[4]:
            from_vertex = 0
            if ribbon is not None:
                for res in ribbon[:3]:
                    res.release()
            vcap, icap = max(verts.nbytes * 2, 1 << 16), max(idx.nbytes * 2, 1 << 15)
            vbo = ctx.buffer(reserve=vcap, dynamic=True)
            ibo = ctx.buffer(reserve=icap, dynamic=True)
            vao = ctx.vertex_array(self.ribbon_prog, [(vbo, *common_mod.RIBBON_FMT)], index_buffer=ibo, index_element_size=4)
            ribbon = (vbo, ibo, vao, vcap, icap)
        ribbon[0].write(verts[from_vertex:], offset=from_vertex * verts.shape[1] * 4)
        ribbon[1].write(idx)
        if capbuf is None or caps.nbytes > capbuf[2]:
            from_cap = 0
            if capbuf is not None:
                capbuf[1].release()
                capbuf[0].release()
            cap = max(caps.nbytes * 2, 1 << 14)
            vbo = ctx.buffer(reserve=cap, dynamic=True)
            vao = ctx.vertex_array(self.cap_prog, [(vbo, *common_mod.CAP_FMT)])
            capbuf = (vbo, vao, cap)
        capbuf[0].write(caps[from_cap:], offset=from_cap * caps.shape[1] * 4)
        return ribbon, capbuf

    def _upload_live(self, live):
        """Live strokes (running stroke, previews) into their own small buffer - new every frame, they are short."""
        ribbon, capbuf, _ = self._live
        live = [s for s in live if len(s[0])]
        verts, idx = ribbon_vertices(live, row_of=self._transform_row) if live else (None, None)
        if verts is None:
            self._live = (ribbon, capbuf, (0, 0))
            return
        caps = cap_vertices(live, row_of=self._transform_row)
        ribbon, capbuf = self._fill_stroke_buffers(verts, idx, caps, ribbon, capbuf)
        self._live = (ribbon, capbuf, (len(idx), len(caps)))

    def _upload_flip(self, flip):
        """Flipbook buffer: reprocessed only when the fingerprint of the drawings changes (it holds the arrays
        via the entries - ids stay valid). Per frame only the ranges of the named groups."""
        if not flip:
            self._flip_jobs = []
            return
        entries, key, groups, jobs = flip
        if key != self._flip_key or self._flip_buf[0] is None:
            verts, idx = ribbon_vertices(entries, row_of=self._transform_row)
            if verts is None:
                self._flip_jobs, self._flip_key = [], key
                return
            caps = cap_vertices(entries, row_of=self._transform_row)
            self._flip_buf = self._fill_stroke_buffers(verts, idx, caps, *self._flip_buf)
            # per entry (all with >= 2 points): 6 (n-1) indices and 2 ends
            n_idx = np.array([6 * (len(e[0]) - 1) for e in entries], np.int64)
            start = np.concatenate([[0], np.cumsum(n_idx)])
            self._flip_ranges = {g: (int(start[i0]), int(start[i0 + n] - start[i0]), 2 * i0, 2 * n)
                                 for g, (i0, n) in groups.items()}
            self._flip_key, self._flip_keep = key, entries
        self._flip_jobs = [(self._flip_ranges[g], fade) for g, fade in jobs if g in self._flip_ranges]

    def _draw_strokes(self, vp, size, focal, min_px, fade=1.0, part="lines", only=None, paint_real=False, live=True):
        """Strokes as camera ribbons plus round ends (point sprites). Where the ribbon already lies,
        the end point loses the depth test - so nothing is blended twice.
        part: "paint" = only the painting strokes (at the front of the buffer), "lines" = the rest. only: exactly these ranges
        [(ribbon, caps, first index, indices, first end, ends)] (flipbook). paint_real: depth pass of the painting
        (real depth instead of paint order; see render). live: with the running stroke
        (part "lines"), False: without, "only": just it."""
        if only is not None:
            jobs = [j for j in only if j[0] is not None and j[3]]
        else:
            job = (self._paint if part == "paint" else self._lines).job()
            jobs = [job] if job is not None else []
            if live == "only":
                jobs = []
            if part == "lines" and live and self._live[2][0]:  # the running stroke: on top, from its own buffer
                jobs.append((self._live[0], self._live[1], 0, self._live[2][0], 0, self._live[2][1]))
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
        for ribbon, capbuf, f_idx, c_idx, f_cap, c_cap in jobs:
            ribbon[2].render(moderngl.TRIANGLES, vertices=c_idx, first=f_idx)
            self.ctx.enable(moderngl.PROGRAM_POINT_SIZE)
            # Qt gives a compatibility context: there point sprites (gl_PointCoord) need this switch, otherwise
            # the shader discards everything and the strokes end square
            self._gl.glEnable(common_mod.GL_POINT_SPRITE)
            capbuf[1].render(moderngl.POINTS, vertices=c_cap, first=f_cap)
            self.ctx.disable(moderngl.PROGRAM_POINT_SIZE)


# sibling modules used at call time (imported last: they import names from this module)
from . import common as common_mod  # noqa: E402
