"""selftest.py - build every pattern, check its topology, render its proof (Blender headless).

    blender -b --factory-startup -P tools/subd_topology/selftest.py -- [--out <dir>] [--no-render] [only ...]

Writes into <dir> (default: proof/ next to this file): <pattern>_wire.jpg, <pattern>_zebra.jpg, <pattern>.json,
PROOF.md (numbers per pattern) and PROOF_SHEET.jpg. Prints one TOPO line per pattern and SELFTEST PASS / FAIL.
The build_* functions are also the worked examples of the library: copy one and change its numbers.
"""
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import subd_patterns as sp  # noqa: E402
import topo_check  # noqa: E402


# ---------------------------------------------------------------- shapes
def sub_hull():
    """Submarine-like body, 10 m long, 2.4 m wide: elliptic tail and nose lofted with the body (circle sections
    along x), so the whole hull is one smooth surface. Returns (hull, (tail cap length, nose cap length))."""
    R = 1.2
    tail, cap0 = sp.ellipse_end_sections(3.0, 0.0, R, 0.32 * R, n=7)
    nose, cap1 = sp.ellipse_end_sections(8.0, 10.0, R, 0.32 * R, n=6)
    body = [sp.circle_section((x, 0, 0), R, 96) for x in (3.0, 5.5, 8.0)]
    return sp.Hull(tail[::-1] + body + nose), (cap0, cap1)


def cylinder(length=3.0, radius=1.2):
    return sp.Hull([sp.circle_section((x, 0, 0), radius, 96) for x in np.linspace(0, length, 4)])


def even_rows(hull, nu, v0=0.0, v1=1.0):
    """Rows so that cells come out about square."""
    su, sv = hull.metric(0.0, (v0 + v1) / 2)
    cell = su / nu
    n = max(2, int(round((v1 - v0) * sv / cell)))
    return list(np.linspace(v0, v1, n + 1))


def block_at(qm, hull, u, v, nx, ny):
    """Block of nx x ny cells centred near (u, v) on the base grid."""
    nu = len(qm.grid[0])
    i0 = int(round(u * nu - nx / 2))
    j = sp.rows_index(qm, v)
    j0 = j - ny // 2
    return (i0, i0 + nx, j0, j0 + ny)


# ---------------------------------------------------------------- patterns
def build_loft():
    hull, caps = sub_hull()
    qm = sp.loft_hull(hull, nu=32, nv=0, caps=caps, v_rows=even_rows(hull, 32))
    return hull, qm, {"view": (0.3, -1, 0.45), "note": "lofted hull, 32 vertices on every section, grid caps",
                      "extra": [("nose", (1, -0.6, 0.5), ("cap",), 9.0)]}


def build_seam():
    hull = cylinder(3.0)
    base = even_rows(hull, 40)
    sv = hull.metric(0, 0.5)[1]
    seam = lambda u: 0.5 + 0.07 * math.cos(2 * math.pi * u)       # a slanted ring seam
    rows, depth = sp.seam_rows(base, seam, width=0.012, support=0.018, sv_metric=sv, depth=0.014)
    qm = sp.grid(40, rows)
    sp.apply_row_heights(qm, depth)
    return hull, qm, {"view": (0.35, -1, 0.5), "note": "panel seam as an edge loop following a slanted curve"}


def build_hole_boss():
    hull = cylinder(3.0)
    nu = 48
    qm = sp.grid(nu, even_rows(hull, nu))
    sp.round_hole(qm, hull, block_at(qm, hull, 0.25, 0.3, 4, 4), radius=0.2, depth=0.16, support=0.014, fill="grid")
    sp.round_boss(qm, hull, block_at(qm, hull, 0.25, 0.7, 4, 4), radius=0.2, height=0.12, fillet=0.03, support=0.012)
    return hull, qm, {"view": (0.0, -1, 0.0), "focus_tags": ("hole", "boss"),
                      "note": "16-segment hole (recess) and boss in 4x4-cell blocks"}


def build_hatch():
    hull = cylinder(3.0)
    nu = 48
    qm = sp.grid(nu, even_rows(hull, nu))
    sp.hatch(qm, hull, block_at(qm, hull, 0.25, 0.5, 6, 8), half_w=0.3, half_h=0.48, corner_r=0.09,
             gap=0.008, depth=0.02, support=0.01)
    return hull, qm, {"view": (0.25, -1, 0.15), "focus_tags": ("hatch",),
                      "note": "door cut into a curved panel, groove held by support loops"}


def build_tower():
    hull = cylinder(6.0)
    nu = 48
    qm = sp.grid(nu, even_rows(hull, nu))
    sp.tower(qm, hull, block_at(qm, hull, 0.0, 0.5, 10, 18), half_w=0.32, half_h=0.95, corner_r=0.28,
             height=1.0, fillet=0.16, support=0.03)
    return hull, qm, {"view": (0.7, -1, 0.7), "focus_tags": ("tower",),
                      "note": "tower on a hull: filleted T-junction"}


def _density(kind, n_fine, n_coarse):
    hull = cylinder(3.0)
    rows_f = even_rows(hull, n_fine, 0.0, 0.42)
    rows_c = list(np.linspace(0.58, 1.0, max(2, int(round(0.42 * 3.0 / (2 * math.pi * 1.2 / n_coarse)))) + 1))
    qm = sp.grid(n_fine, rows_f)
    fine_top = qm.grid[-1]
    sp.grid(n_coarse, rows_c, qm=qm)
    coarse_bottom = qm.grid[0]
    poles = sp.density_band(qm, fine_top, coarse_bottom, sp.plan_for(n_fine, n_coarse, kind))
    qm.grid = None
    return hull, qm, {"view": (0.0, -1, 0.25), "focus_tags": ("step",),
                      "note": f"density step {kind}: {n_fine} -> {n_coarse} round"}


def build_step_3to1():
    return _density("T3", 48, 24)


def build_step_2to1():
    return _density("T2", 40, 24)


def build_demo():
    """Submarine-like hull section: loft + one door + one seam (+ grid caps)."""
    hull, caps = sub_hull()
    nu = 32
    base = even_rows(hull, nu)
    sv = hull.metric(0, 0.68)[1]
    seam = lambda u: 0.68 + 0.012 * math.cos(2 * math.pi * u)
    rows, depth = sp.seam_rows(base, seam, width=0.012, support=0.02, sv_metric=sv, depth=0.016)
    qm = sp.loft_hull(hull, nu, 0, caps=caps, v_rows=rows)
    sp.apply_row_heights(qm, depth)
    sp.hatch(qm, hull, block_at(qm, hull, 0.25, 0.42, 4, 6), half_w=0.32, half_h=0.5, corner_r=0.1,
             gap=0.009, depth=0.022, support=0.012)
    return hull, qm, {"view": (0.25, -1, 0.3), "note": "demo: lofted hull + door + seam",
                      "extra": [("close", (0.35, -1, 0.35), ("hatch",), 0.0)]}


def box_section(x, w, h, crown, n=24):
    """Rectangle w x h (crowned top: an arc rising by `crown`) at x - a closed polyline with four corners."""
    pts = []
    for t in np.linspace(0, 1, n, endpoint=False):                      # bottom, -y -> +y
        pts.append((x, -w / 2 + w * t, -h / 2))
    for t in np.linspace(0, 1, n // 2, endpoint=False):                 # right side, up
        pts.append((x, w / 2, -h / 2 + h * t))
    for t in np.linspace(0, 1, n, endpoint=False):                      # crowned top, +y -> -y
        y = w / 2 - w * t
        pts.append((x, y, h / 2 + crown * (1 - (2 * y / w) ** 2)))
    for t in np.linspace(0, 1, n // 2, endpoint=False):                 # left side, down
        pts.append((x, -w / 2, h / 2 - h * t))
    return np.array(pts)


def build_box():
    """Tapered casing with a crowned top, hard corners along its length, flat held ends."""
    secs = [box_section(x, w, h, c) for x, w, h, c in ((0.0, 0.9, 0.5, 0.05), (0.8, 0.82, 0.47, 0.045),
                                                      (1.6, 0.7, 0.42, 0.04))]
    hull = sp.Hull(secs, corner_angle=30)
    u_cols, hard = sp.corner_columns(hull, cell=0.06, support=0.008)
    sv = hull.metric(0.1, 0.5)[1]
    rows, hard_rows = sp.held_rows(list(np.linspace(0, 1, 28)), [0.0, 1.0], 0.008, sv)
    qm = sp.loft_hull(hull, 0, 0, caps=("flat", "flat"), v_rows=rows, u_cols=u_cols, hard_cols=hard,
                      hard_rows=hard_rows)
    return hull, qm, {"view": (-0.5, -1, 0.7), "note": "casing: corners held along the length, flat held ends",
                      "extra": [("end", (1, -0.7, 0.5), ("cap",), 1.0)]}


def chine_section(x, s=1.0, n=40):
    """Boat-like section: crowned deck, deck-edge corners, topsides, chine corners, a rounded bottom."""
    B, D, T = 1.0 * s, 0.45 * s, 0.18 * s
    pts = []
    for t in np.linspace(0, 1, n, endpoint=False):                      # deck, +y -> -y
        y = B / 2 - B * t
        pts.append((x, y, D + 0.05 * s * (1 - (2 * y / B) ** 2)))
    for t in np.linspace(0, 1, n // 2, endpoint=False):                 # port topside, down, slight flare
        pts.append((x, -B / 2 + 0.06 * s * t, D - D * t))
    for t in np.linspace(0, 1, n, endpoint=False):                      # bottom, chine -> keel -> chine
        a = math.pi * t
        y = -(B / 2 - 0.06 * s) * math.cos(a)
        pts.append((x, y, -T * (1 - (y / (B / 2 - 0.06 * s)) ** 2)))    # leaves the chine at ~40 degrees
    for t in np.linspace(0, 1, n // 2, endpoint=False):                 # starboard topside, up
        pts.append((x, B / 2 - 0.06 * s + 0.06 * s * t, D * t))
    return np.array(pts)


def build_chine():
    """Chined hull piece (four corners: deck edges and chines) with a hatch on the flat topside between them."""
    secs = [chine_section(x, s) for x, s in ((0.0, 0.92), (1.2, 1.0), (2.4, 0.96))]
    hull = sp.Hull(secs, corner_angle=30)
    u_cols, hard = sp.corner_columns(hull, cell=0.036, support=0.007)
    rows = list(np.linspace(0, 1, 67))
    qm = sp.loft_hull(hull, 0, 0, v_rows=rows, u_cols=u_cols, hard_cols=hard)
    # hatch block on the port topside: the columns strictly between its two support columns
    span = 1                                   # spans run deck, port topside, bottom, starboard topside
    c0 = hard[3 * span + 1]; c1 = hard[3 * span + 2]
    mid = (c0 + c1) // 2
    assert c1 - c0 >= 10, "topside too narrow for the hatch block plus two clear columns each side"
    sp.hatch(qm, hull, (mid - 3, mid + 3, sp.rows_index(qm, 0.5) - 5, sp.rows_index(qm, 0.5) + 5),
             half_w=0.06, half_h=0.13, corner_r=0.025, gap=0.004, depth=0.01, support=0.005)
    return hull, qm, {"view": (0.35, -1, 0.35), "note": "chined hull: corners as held columns, hatch between them",
                      "extra": [("hatch", (0.25, -1, 0.2), ("hatch",), -9.0)]}


def build_pipe():
    """Raked pipe leaving a round hull: true oval footprint, Bezier fillet, held end with a gridded cap."""
    hull = cylinder(3.0)
    nu = 48
    qm = sp.grid(nu, even_rows(hull, nu))
    rake = math.radians(30)
    sp.pipe(qm, hull, block_at(qm, hull, 0.0, 0.5, 6, 6), (math.sin(rake), 0, math.cos(rake)), radius=0.16,
            length=0.7, fillet=0.05, support=0.01)
    return hull, qm, {"view": (0.2, -1, 0.55), "focus_tags": ("pipe",),
                      "note": "pipe at 30 degrees on a hull: oval footprint, filleted root"}


PATTERNS = [("loft", build_loft), ("seam", build_seam), ("hole_boss", build_hole_boss), ("hatch", build_hatch),
            ("tower", build_tower), ("step_3to1", build_step_3to1), ("step_2to1", build_step_2to1),
            ("box", build_box), ("chine", build_chine), ("pipe", build_pipe), ("demo", build_demo)]


def main(argv):
    import bpy
    args = argv[argv.index("--") + 1:] if "--" in argv else []
    out = os.path.join(HERE, "proof")
    render = True
    only = []
    it = iter(args)
    for a in it:
        if a == "--out":
            out = next(it)
        elif a == "--no-render":
            render = False
        else:
            only.append(a)
    os.makedirs(out, exist_ok=True)
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    results, tiles = {}, []
    for name, fn in PATTERNS:
        if only and name not in only:
            continue
        hull, qm, meta = fn()
        bm = sp.to_bmesh(qm, hull)
        tags = qm.tag_names
        r = topo_check.check(bm, tag_names=tags)
        r["note"] = meta["note"]
        results[name] = r
        print(topo_check.summary(name, r))
        ob = sp.to_object(bm, name)
        focus = None
        if meta.get("focus_tags"):
            lay = bm.faces.layers.int.get("tag")
            want = {tags.index(t) for t in meta["focus_tags"] if t in tags}
            bm.faces.ensure_lookup_table()
            focus = sorted({v.index for f in bm.faces if f[lay] in want for v in f.verts})
        bm.free()
        with open(os.path.join(out, name + ".json"), "w", encoding="utf-8") as fh:
            json.dump(r, fh, indent=1)
        if render:
            import proof_render
            label = (f"{name}  quads {r['quad_pct']}%  poles {r['poles']} "
                     f"({' '.join(f'v{k}:{c}' for k, c in sorted(r['poles_by_valence'].items()))})  "
                     f"off-curvature {r['poles'] - r['poles_bad']}/{r['poles']}")
            tiles.append(proof_render.render(ob, out, name, view=meta["view"], focus=focus, label=label))
            for suffix, view, ftags, xmin in meta.get("extra", ()):
                # close-up: faces with these tags (plus everything beyond x >= xmin, e.g. the nose)
                me = ob.data
                want = {tags.index(t) for t in ftags if t in tags}
                lay = me.attributes.get("tag")
                fv = sorted({v for p in me.polygons if lay.data[p.index].value in want for v in p.vertices
                             if me.vertices[v].co.x >= xmin})
                if suffix == "close":   # widen to the seam band next to the door
                    want |= {tags.index("seam")} if "seam" in tags else set()
                    fv = sorted({v for p in me.polygons if lay.data[p.index].value in want for v in p.vertices
                                 if abs(me.vertices[v].co.y) > 0.6 and me.vertices[v].co.y < 0})
                tiles.append(proof_render.render(ob, out, f"{name}_{suffix}", view=view, focus=fv,
                                                 label=f"{name} close-up ({suffix})"))
            ob.hide_render = True
    if render and tiles and not only:
        import proof_render
        proof_render.sheet(tiles, os.path.join(out, "PROOF_SHEET.jpg"))
    _write_md(out, results)
    ok = all(r["pass"] for r in results.values())
    print("SELFTEST", "PASS" if ok else "FAIL", f"({sum(r['pass'] for r in results.values())}/{len(results)})")


def _write_md(out, results):
    lines = ["# Proof - topology numbers per pattern",
             "Made by `selftest.py`. Pass = all quads, no non-manifold edge, every pole valence 3 or 5, sitting at "
             "least two edges away from the hard edges (dihedral > 30 degrees) on a calm area (cage bend at the pole <= 22.5 degrees). "
             "The zebra tiles are judged by eye: stripes run smooth over every area meant to be smooth.", "",
             "| pattern | faces | quads | tris | n-gons | poles (valence:count) | poles off curvature | result |",
             "|---|---|---|---|---|---|---|---|"]
    for n, r in results.items():
        pv = " ".join(f"{k}:{c}" for k, c in sorted(r["poles_by_valence"].items()))
        lines.append(f"| {n} | {r['faces']} | {r['quad_pct']} % | {r['tris']} | {r['ngons']} | {pv} | "
                     f"{r['poles'] - r['poles_bad']}/{r['poles']} | {'PASS' if r['pass'] else 'FAIL'} |")
    lines += ["", "Pictures: `<pattern>_wire.jpg` (matcap + cage edges), `<pattern>_zebra.jpg` (reflection stripes), "
              "all together in `PROOF_SHEET.jpg` (one row per pattern, in the order of the table)."]
    with open(os.path.join(out, "PROOF.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(sys.argv)
