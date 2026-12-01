"""make_diagrams.py - the topology diagrams of RESEARCH.md, drawn from the library's own (u, v) layout.

    python tools/subd_topology/diagrams/make_diagrams.py        (any Python with numpy; no Blender)

Poles are coloured by valence: valence 3 blue, valence 5 red. Cross-section diagrams (support loops, groove,
fillet, floater) are hand-drawn SVGs in this folder and are not touched.
"""
import math
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import numpy as np  # noqa: E402
import subd_patterns as sp  # noqa: E402


def svg(qm, path, title, window, size=(420, 300), periodic=True):
    """Draw the faces of qm whose vertices fall in window = (u0, u1, v0, v1)."""
    u0, u1, v0, v1 = window
    W, H = size
    pad = 14

    def xy(vid):
        u, v = qm.uv[vid]
        if periodic:
            u = ((u - u0 + 0.5) % 1.0) - 0.5 + u0 if u < u0 - 0.25 or u > u1 + 0.25 else u
        x = pad + (u - u0) / (u1 - u0) * (W - 2 * pad)
        y = H - pad - 18 - (v - v0) / (v1 - v0) * (H - 2 * pad - 36)
        return x, y

    def inside(vid):
        u, v = qm.uv[vid]
        return u0 - 1e-6 <= u <= u1 + 1e-6 and v0 - 1e-6 <= v <= v1 + 1e-6

    val = Counter()
    edges = set()
    for f in qm.faces:
        for i in range(len(f)):
            a, b = f[i], f[(i + 1) % len(f)]
            edges.add((min(a, b), max(a, b)))
    for a, b in edges:
        val[a] += 1; val[b] += 1
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
           f'font-family="sans-serif" font-size="12">',
           f'<rect width="{W}" height="{H}" fill="#fafafa"/>',
           f'<text x="{pad}" y="16" fill="#222" font-weight="bold">{title}</text>']
    for f, t in zip(qm.faces, qm.ftag):
        if not all(inside(i) for i in f):
            continue
        pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in (xy(i) for i in f))
        fill = "#ffffff" if t == "hull" else "#fff3e0"
        out.append(f'<polygon points="{pts}" fill="{fill}" stroke="#555" stroke-width="0.8"/>')
    for vid, n in val.items():
        if not inside(vid) or n == 4:
            continue
        # skip the window's own border (not interior there)
        u, v = qm.uv[vid]
        if abs(u - u0) < 1e-6 or abs(u - u1) < 1e-6 or abs(v - v0) < 1e-6 or abs(v - v1) < 1e-6:
            continue
        x, y = xy(vid)
        col = "#1565c0" if n == 3 else "#c62828" if n == 5 else "#6a1b9a"
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.6" fill="{col}"/>')
    out.append(f'<circle cx="{W - 150}" cy="{H - 12}" r="3.6" fill="#1565c0"/>'
               f'<text x="{W - 143}" y="{H - 8}" fill="#333">valence 3</text>'
               f'<circle cx="{W - 75}" cy="{H - 12}" r="3.6" fill="#c62828"/>'
               f'<text x="{W - 68}" y="{H - 8}" fill="#333">valence 5</text>')
    out.append("</svg>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out))
    print("wrote", os.path.basename(path))


def main():
    cyl = sp.Hull([sp.circle_section((x, 0, 0), 1.2, 96) for x in np.linspace(0, 3.0, 4)])
    nu = 48
    rows = list(np.linspace(0, 1, 20))
    cell_u, cell_v = 1 / nu, 1 / 19
    # circle in grid: 4 x 4 block -> 16 segments
    qm = sp.grid(nu, rows)
    sp.round_boss(qm, cyl, (10, 14, 8, 12), radius=0.2, height=0.12, fillet=0.03, support=0.012)
    svg(qm, os.path.join(HERE, "circle_in_grid.svg"), "circle in grid: 4x4 cells -> 16 segments (boss, top view)",
        (7 * cell_u, 17 * cell_u, 5 * cell_v, 15 * cell_v))
    # hatch
    qm = sp.grid(nu, rows)
    sp.hatch(qm, cyl, (9, 15, 6, 14), half_w=0.3, half_h=0.48, corner_r=0.09, gap=0.008, depth=0.02, support=0.01)
    svg(qm, os.path.join(HERE, "hatch_topology.svg"), "hatch: rings in a 6x8 block, groove + support loops",
        (7 * cell_u, 17 * cell_u, 4 * cell_v, 16 * cell_v))
    # tower footprint
    qm = sp.grid(nu, rows)
    sp.tower(qm, cyl, (7, 17, 3, 16), half_w=0.32, half_h=0.6, corner_r=0.28, height=1.0, fillet=0.16, support=0.03)
    svg(qm, os.path.join(HERE, "tower_topology.svg"), "T-junction: footprint, fillet rings, wall, gridded top",
        (5 * cell_u, 19 * cell_u, 1 * cell_v, 18 * cell_v))
    # density steps on a flat strip (u is periodic, we show one stretch)
    for kind, nf, nc, name in (("T3", 48, 24, "density_3to1"), ("T2", 40, 24, "density_2to1")):
        qm = sp.grid(nf, list(np.linspace(0, 0.3, 4)))
        fine = qm.grid[-1]
        sp.grid(nc, list(np.linspace(0.6, 0.9, 4)), qm=qm)
        sp.density_band(qm, fine, qm.grid[0], sp.plan_for(nf, nc, kind))
        span = 3 * (TILES_F := sp.TILES[kind][0] + 1) / nf
        label = "3-to-1 tiles + spacer column" if kind == "T3" else "2-to-1 (as 4-to-2) tiles + spacer column"
        svg(qm, os.path.join(HERE, name + ".svg"), label, (0.0, span, 0.0, 0.9), size=(420, 300))


if __name__ == "__main__":
    main()
