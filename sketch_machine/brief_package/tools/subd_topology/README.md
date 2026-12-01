# tools/subd_topology – clean subdivision cages for hard surfaces (rule 12)
For **hard-surface parts built as closed subdivision panels**: hulls, fuselages, casings, tanks, housings, and their openings, seams and junctions. Instead of modelling by hand from code and hoping, the builder **codes the cage from tested patterns**: a smooth surface lofted through section curves, a quad grid on it, and patches for every opening. Each patch matches its block of grid cells vertex for vertex, so the result is all quads, the poles sit where the pattern puts them, and a zebra render proves it.

Not for: organic forms (sculpt + retopology / remesh), small hard parts without sub-d (bevel + weighted normals), frames and rods (curves + remesh). Read `RESEARCH.md` once for the why. `proof/PROOF_SHEET.jpg` shows every pattern.

## The method in five steps
1. **Sections.** Describe the part as closed section curves along its length: from the sketch lines, the blockout, or the brief's USD. Use the same number of points on every section and the same start (vertex 0 on top). Loft noses and tails as part of the body with `ellipse_end_sections`; don't add them as separate domes. **Sections with hard corners** (a box, a chine, a deck edge): `Hull(sections, corner_angle=30)`. Every section needs the same number of corners; each corner then sits at the same u on every section.
2. **Grid.** `loft_hull(hull, nu, 0, caps, v_rows)`: `nu` vertices round each section (a multiple of 4 when the ends get grid caps). Use rows from `even_rows`-style spacing so cells come out about square. Plan density once for the whole part: detail blocks need whole cells. With corners: `u_cols, hard = corner_columns(hull, cell, support)`, then `loft_hull(hull, 0, 0, caps, rows, u_cols=u_cols, hard_cols=hard, hard_rows=...)`. A column runs along every corner, with a support column on each side. Hard edges across the body (a flat end, a kink in the length profile) come from `held_rows`. Keep openings at least two columns away from a corner column.
3. **Patches,** one per opening or junction, each in a block of cells with at least one cell of margin round the outline:
   | need | function | block |
   |---|---|---|
   | seam / panel line round the body | `seam_rows` + `grid` + `apply_row_heights` | – (rows) |
   | round hole, recess | `round_hole(..., fill="open"/"grid")` | k × k cells → 4k segments |
   | round boss, stud, pipe foot | `round_boss` | k × k cells |
   | door, hatch, access panel | `hatch` | about (door + 2 cells) each way |
   | tower, fin, sail, pylon (T-junction) | `tower` | footprint + fillet + 1–2 cells |
   | pipe, mast, exhaust, strut at any angle | `pipe(..., direction, radius, length)` | k × k cells → 4k segments; oval footprint + fillet must fit |
   | flat end of a cornered body | `loft_hull(caps=("flat", ...))` + `held_rows([0, 1])` | – (needs four corners, equal opposite sides) |
   | fine area → coarse area | `density_band(..., plan_for(nf, nc, "T3"/"T2"))` | three cell rows between two grids |
   | other outline or profile | `ring_patch(outline, profile)` | as above |
4. **To Blender:** `bm = to_bmesh(qm, hull)` (compensates the subdivision shrink by default), then `to_object(bm, name, levels=2)`. Small hard parts go on as floaters (bevel + weighted normals) and don't cut into the cage.
5. **Prove it:** `topo_check.check(bm)` must say PASS. Then `proof_render.render(obj, out_dir, name, view, focus)`, and look at the zebra: stripes must run smooth and unbroken over every area meant to be smooth.

## Minimal example (a hull with a door and a seam: the `build_demo` of `selftest.py`)
```python
import sys; sys.path.insert(0, "tools/subd_topology")
import math, subd_patterns as sp, topo_check, selftest as ex
hull, caps = ex.sub_hull()                                # sections -> smooth surface (see sub_hull)
rows, depth = sp.seam_rows(ex.even_rows(hull, 32), lambda u: 0.68 + 0.012 * math.cos(2 * math.pi * u),
                           width=0.012, support=0.02, sv_metric=hull.metric(0, 0.68)[1], depth=0.016)
qm = sp.loft_hull(hull, 32, 0, caps=caps, v_rows=rows)
sp.apply_row_heights(qm, depth)
sp.hatch(qm, hull, ex.block_at(qm, hull, 0.25, 0.42, 4, 6), half_w=0.32, half_h=0.5, corner_r=0.1,
         gap=0.009, depth=0.022, support=0.012)
bm = sp.to_bmesh(qm, hull)
print(topo_check.summary("hull", topo_check.check(bm, tag_names=qm.tag_names)))
ob = sp.to_object(bm, "hull", levels=2)
```
The `build_*` functions in `selftest.py` are worked examples for every pattern: copy one and change its numbers.

## Run (Blender 4.2 or newer, headless; use `tools/quiet.sh`)
```
blender -b --factory-startup -P tools/subd_topology/selftest.py -- --out review/topo/selftest   # all patterns, ~30 s
blender -b <scene.blend> -P tools/subd_topology/topo_check.py -- --out review/topo/<unit> [objects]
blender -b <scene.blend> -P tools/subd_topology/proof_render.py -- <object> review/topo --view 1,-1,0.5
```
`topo_check` prints `TOPO PASS/FAIL <object>: faces, quads %, tris, n-gons, poles (valence:count), poles off-curvature n/m` and the worst poles (valence, bend, hops to the nearest hard edge, face tags). A pole counts as off curvature when it has valence 3 or 5, the cage turns at most 22.5° there, and it sits at least two edges from any hard edge (dihedral > 30°). A valence-3 vertex where three hard edges meet is a box corner and counts as fine. A patch whose outline doesn't fit its block stops with an error that tells you to use a bigger block.

## Rules of thumb (the why is in RESEARCH.md)
- **Support loops, not creases**: they survive every export.
- **Poles valence 3 or 5 only**, on calm areas, two edges or more away from support loops and fillets.
- **Circle segments = 4 × cells per side** of its block; 8 is the minimum, 12–16 for visible holes.
- **No support loop at a fillet's foot**: fillets run out tangentially.
- **Density changes in bands with a spacer column**: prefer 3-to-1; 2-to-1 is there for odd/even changes.
- **Judge the zebra in the hero camera**, not only the numbers (rule 11). A stripe that kinks, pinches or wobbles marks a surface fault.
- Write what you learn into `review/bauwissen.md`, and name the pattern and its numbers.

## Improve the kit (in this run)
This folder is the run's own copy. When a part needs something the kit lacks or does badly – a new opening shape, a junction, a better fillet, a fix at a wobbling pole – improve the kit here instead of working around it in one part:
1. Change or add the pattern in `subd_patterns.py`; keep existing functions and their arguments working (other parts and later briefs use them).
2. Add or adapt a `build_*` example in `selftest.py` that shows the case (put it in `PATTERNS`).
3. Run the **full** selftest: `blender -b --factory-startup -P tools/subd_topology/selftest.py -- --out review/topo/selftest`. It must print `SELFTEST PASS` for every pattern, old ones included. Never loosen `topo_check`'s limits to make a part pass.
4. Add a section to `LEARNED.md` (part and gap, change, proof) and name the pattern in `review/bauwissen.md`.

Mule takes these changes into its own kit at its next brief export – a review round of this project or a brief for any other project – but only with a passing full selftest written after the last change. Every later brief starts with them; running briefs get them with their next review round. An unproven change stays in this run, also when a newer package arrives.
