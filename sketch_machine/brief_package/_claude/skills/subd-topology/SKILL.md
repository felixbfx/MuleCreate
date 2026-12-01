---
name: subd-topology
description: Clean Catmull-Clark subdivision cages for hard-surface parts (hulls, fuselages, casings, tanks, housings) with openings, seams and junctions - lofted hulls with matched section counts, seams as edge loops, round holes/bosses (circle in grid), doors/hatches on curved panels, tower/fin T-junctions with fillets, 3-to-1 and 2-to-1 density steps, a topology check (quads, poles by valence and position) and zebra proof renders. Use for every part a builder makes as closed subdivision panels (rule 12) and when QC judges sub-d surface quality.
---
# Subdivision topology for hard surfaces

The tool lives in the work folder: `{{work_dir}}/tools/subd_topology/`. In the brief's own words it is `tools/subd_topology`.

1. Read `{{work_dir}}/tools/subd_topology/README.md`: the method in five steps, the pattern table and the minimal example.
2. Look at `proof/PROOF_SHEET.jpg` there once: what clean output looks like (matcap + cage edges, zebra).
3. Build the part as a **coded cage**:
   - sections → `loft_hull`, then one patch per opening or junction from `subd_patterns.py`;
   - copy the nearest `build_*` example in `selftest.py`;
   - don't hand-cut the subdivided surface, don't boolean it, don't remesh it.
4. Prove each part before you publish it:
   - `topo_check` must print `TOPO PASS` (all quads; poles valence 3/5 only, off visible curvature);
   - put its zebra render from the hero camera on your sheet.
   - A stripe that kinks or wobbles on an area meant to be smooth is a fault. Fix it in the cage, not in the picture.
5. Where no pattern fits, first try to improve the kit (README, "Improve the kit": new pattern + `build_*` example + full selftest PASS + a section in `LEARNED.md`). Where that is out of reach, say so with `BREAK: rule 12 - <why>` and use the fallback the README names.
   - Organic blends: remesh.
   - Small hard parts: bevel + weighted normals, as floaters.

The background (support loops vs creases, density steps, pole rules, circle in grid, cutouts, fillets, floaters, booleans) is in `RESEARCH.md`, with sources. Read it once if a pattern's choice is unclear.
