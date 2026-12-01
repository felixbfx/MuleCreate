# Proof - topology numbers per pattern
Made by `selftest.py`. Pass = all quads, no non-manifold edge, every pole valence 3 or 5, sitting at least two edges away from the hard edges (dihedral > 30 degrees) on a calm area (cage bend at the pole <= 22.5 degrees). The zebra tiles are judged by eye: stripes run smooth over every area meant to be smooth.

| pattern | faces | quads | tris | n-gons | poles (valence:count) | poles off curvature | result |
|---|---|---|---|---|---|---|---|
| loft | 1632 | 100.0 % | 0 | 0 | 3:8 | 8/8 | PASS |
| seam | 800 | 100.0 % | 0 | 0 |  | 0/0 | PASS |
| hole_boss | 1216 | 100.0 % | 0 | 0 | 3:8 5:8 | 16/16 | PASS |
| hatch | 1164 | 100.0 % | 0 | 0 | 3:4 5:4 | 8/8 | PASS |
| tower | 2608 | 100.0 % | 0 | 0 | 3:4 5:4 | 8/8 | PASS |
| step_3to1 | 612 | 100.0 % | 0 | 0 | 3:24 5:24 | 48/48 | PASS |
| step_2to1 | 480 | 100.0 % | 0 | 0 | 3:16 5:16 | 32/32 | PASS |
| box | 1662 | 100.0 % | 0 | 0 | 3:8 | 8/8 | PASS |
| chine | 5766 | 100.0 % | 0 | 0 | 3:4 5:4 | 8/8 | PASS |
| pipe | 1248 | 100.0 % | 0 | 0 | 3:4 5:4 | 8/8 | PASS |
| demo | 1940 | 100.0 % | 0 | 0 | 3:12 5:4 | 16/16 | PASS |

Pictures: `<pattern>_wire.jpg` (matcap + cage edges), `<pattern>_zebra.jpg` (reflection stripes), all together in `PROOF_SHEET.jpg` (one row per pattern, in the order of the table).
