# Hard-surface subdivision topology – what the library is built on
Short version of the mainstream techniques, and how `subd_patterns.py` applies them. Diagrams in `diagrams/`; the topology diagrams are drawn from the library's own output (`diagrams/make_diagrams.py`), so they show what the code really builds. Sources at the end. Claims marked *(derived)* come from counting or from our own tests, not from a source.

![cross-sections](diagrams/sections.svg)

## 1 Holding an edge: support loops or creases
A Catmull-Clark cage alone rounds every corner over a whole cell (panel 1a above). Two ways to keep an edge tight:
- **Support (holding) loops** – an extra edge loop close to the edge on each side (1b). The closer the loop, the tighter the round. It works in every renderer and every export format because it is plain geometry [S2, S8].
- **Creases** – a sharpness value on the edge (Blender: Shift-E / "Use Creases"; OpenSubdiv: semi-sharp creases 0–10, 10 = sharp) [S1, S3, S4, S5]. No extra loops, cheaper, but the look lives in the crease data: an exporter or renderer that drops it loses the edge *(derived)*. OpenSubdiv notes values above 5 are rarely needed [S4].

**Rule in this library:** support loops by default (they survive USD/FBX/OBJ hand-overs into Houdini and other renderers). Creases only where the whole pipeline is known to keep them.

## 2 Density transitions (3-to-1, 2-to-1)
Edge loops cannot just stop in a quad mesh; to go from a fine to a coarse area, loops are joined in small fixed patterns [S9].

| 3-to-1 | 2-to-1 (built as 4-to-2) |
|---|---|
| ![3-to-1](diagrams/density_3to1.svg) | ![2-to-1](diagrams/density_2to1.svg) |

- **3-to-1:** three fine edges become one coarse edge in one cell row: two valence-3 vertices inside the tile, valence 5 at its coarse corners.
- **2-to-1 needs two tiles' worth (4-to-2):** a quad patch always has an even number of boundary edges (4F = 2E_inner + E_boundary), and 2 + 1 + 1 + 1 is odd *(derived)*. Its valence-3 vertices would sit on a straight line; the library puts the tile in a three-row band so both are interior and can be pulled off the line.
- **The spacer column** *(derived, confirmed by `topo_check`)*: two tiles side by side share a coarse corner that then gets valence 6 (the sum of 4 − valence over one period of a strip between two regular grids must be 0; two valence-3 vertices need −2 back). One plain column between tiles splits that into two valence-5 vertices. `plan_for()` always interleaves a spacer. So a full ring goes 48 → 24 with 3-to-1 tiles (4:2 per tile + spacer) and 40 → 24 with 2-to-1 tiles (5:3).
- An odd-to-even loop count change eventually needs a 2-to-1 [S9]; OpenSubdiv also describes the E+N pole pair turning 3 loops into 5 [S4].

## 3 Poles
A pole is a vertex with other than 4 edges (3 = N-pole, 5 = E-pole); edge loops stop or split there [S6, S7]. Catmull-Clark is exact and smooth everywhere except at these *extraordinary vertices*, where the limit surface is shaped by the valence, not by the cage, and often fails to keep the expected curvature: highlights wobble or pinch [S3, S10, S11]. Hence the practice:
- only valence 3 and 5; never 6 or more on a visible surface [S4];
- poles on **calm, nearly flat areas**, at least two edges away from support loops, fillets and other places where the surface turns fast;
- few poles, placed on purpose (each pattern says where its poles go).

`topo_check.py` measures exactly this: valence, the cage's bend at the pole, and the edge steps to the nearest hard edge (dihedral > 30°).

## 4 Circle in a grid
A round opening goes into a square block of k × k cells. The block's boundary has 4k edges, so the circle needs **4k segments** (k = 2 → 8, 3 → 12, 4 → 16) *(derived from counting)*; about 6 spans already give a good round after subdivision, 4 for background parts [S4]. The block corners become valence-5 poles on the flat surround; a filled disc (boss top, recess bottom, end cap) gets an inner k × k grid with four valence-3 poles on its flat face.

| circle in grid (boss) | hatch on a curved panel | tower footprint (T-junction) |
|---|---|---|
| ![circle](diagrams/circle_in_grid.svg) | ![hatch](diagrams/hatch_topology.svg) | ![tower](diagrams/tower_topology.svg) |

## 5 Cutouts and bosses on curved panels
The hard part is not the topology but keeping it clean on a curved surface. The library designs every pattern in the surface's own (u, v) parameter space – where the hull is a flat, even grid – and maps it back with the smooth surface S(u, v); heights (grooves, walls) go along the surface normal or a fixed direction. Curvature can then not bend the pattern *(our method)*. A door is a **panel line**: rings that are offsets of the rounded door outline – support, groove edge, groove bottom, groove edge, support – then rings that turn the outline back into a square, and a grid on the door face (panel 2 above).

## 6 T-junctions and fillets
A tower or fin meets the hull through a **fillet** whose rings are offsets of the footprint, rising from the hull to the wall. Two things we learned in testing (zebra renders) *(derived)*:
- **No support loop at the fillet's foot.** A fillet must run out tangentially into the hull; a holding loop there makes a visible crease. Support loops belong only at edges meant to read sharp (the tower's top edge).
- **Turn the rings' direction** from the hull normal (foot) to the wall direction (top). On a curved hull the two differ (24° on the test cylinder), and a fillet that rises along the normal alone twists round the footprint.
No stable written source covers this in detail; segment matching between the two parts is the practitioner rule [S8].

## 7 Floating detail
Small parts (bolts, vents, plates, greebles) that would wreck the hull's flow are **floaters**: their own meshes, hovering a fraction of a millimetre above the surface, no cut in the hull (panel 4). The seam is hidden by transferring the hull's normals onto the floater's border (Blender Data Transfer, custom normals) [S13]; reported to give faceted shading in some versions, so check on a picture [S14]. Small hard parts that need no sub-d are **bevel + weighted normals** (Weighted Normal modifier, face strength from the Bevel modifier) [S12].

## 8 Booleans → quads
A boolean result is triangles and n-gons. For hard surfaces it is a *design aid*, not a final mesh: rebuild the area as a coded patch (this library) or by hand. Automatic remeshers (QuadriFlow, Voxel) do not give topology that follows design edges; they are for organic blends only [S15].

## 9 Subdivision shrink and how the library compensates *(derived)*
A cage whose vertices lie on the designed surface gives a limit surface that lies *inside* it, and coarse areas shrink more than fine ones. Measured on a 1.2 m test cylinder: a 48 → 24 density band dented the surface by up to 22 mm, the hatch's surround by 21 mm. `fit_limit()` (on by default in `to_bmesh`) moves the vertices of smooth areas along their normal until their Catmull-Clark **limit points** (n² v + 4 Σ edge neighbours + Σ face-opposite vertices) / (n (n + 5)) land on the designed surface – the interpolation idea of Halstead, Kass and DeRose [S16]. After it, the largest deviation from the cylinder is 3.5 mm at the 2-to-1 band and 1.3 mm at the 3-to-1 band (the remaining error sits at the extraordinary points, section 3). Grooves, walls and support corners keep their place: their softening is intended.

Further traps found while testing:
- Resample section curves *smoothly*. Linear interpolation along a polygon puts the targets on its facets, and the facets alias against the cage columns. The zebra showed ripples until the sections were Catmull-Rom smoothed.
- A loft spline with *natural* ends flattens the end sections. The library uses parabolic run-out. Noses and tails are lofted as part of the body (`ellipse_end_sections`), and only a small, nearly flat ring is capped. A separate dome would only be tangent-continuous, and the stripes kink at the joint.
- Relax the transition rings (Laplacian, in the patch's metric plane) where a square block turns round, and do the same in caps. Radial lines that kink ripple the highlights.

## 10 Hard corners along the body (boxes, chines, deck edges) *(our method)*
A box-like or chined body is still one lofted surface, but with **corners**. The practitioner rule is the same as for any held edge: a loop runs exactly along the corner, with support loops close beside it [S2]. In code:
- every section is split at its corners (the outline turns by more than ~30°). The spans between corners are resampled evenly and smoothed separately, never across a corner;
- each corner gets the same u on every section, so one cage column runs exactly along it, with a support column a few millimetres to each side (`corner_columns`);
- a flat end is a Coons grid on the end ring. The support columns of the side faces run on across it as its own support lines, and a held row next to the end holds the end edge from the hull side (`held_rows`, `flat_cap`).

Every box corner of a subdivided cage is a valence-3 vertex where three held edges meet. That is the geometry, not a fault, and `topo_check` accepts it. Openings go between corners, at least two columns away from a corner column. See panels 5 and 6 of the cross-section diagram at the top.

## 11 A pipe leaving a curved body at an angle *(our method)*
Exhausts, masts, periscopes and struts meet the body along the true **intersection curve**, which is an oval on a cylinder when the pipe leans. `pipe()` finds it numerically: for each of the 4k pipe vertices it intersects that pipe line with the surface, then projects back. The fillet is one quadratic Bezier per ring, from a foot on the surface over the intersection point to the pipe wall. It is tangent to the surface at the foot and to the pipe at the top, so the highlights run on from hull to pipe. The foot ring is a surface ring, and relaxed morph rings turn the square block into the oval. Poles: 5 at the block corners on the calm hull, 3 on the flat end cap.

## Known limits (honest list)
- **2-to-1 band:** up to about 6° of normal wobble right at its valence-3 poles (3-to-1: under 2°). Visible as small S-bends in the zebra on a wide highlight. Use 3-to-1 where both work; keep bands on surfaces seen at an angle.
- **Tower junction:** a gentle undulation of the hull's broad highlight within about one cell of the fillet foot (±2 mm on a 1.2 m hull). Fine at study level. At final, give the block more margin cells and check the zebra from the hero camera.
- The patterns are built for surfaces of the hull type: one S(u, v) per part, smooth or with corners along its length. A part with several independent surfaces is built as several hulls joined by patches (`pipe`, `tower`), or by hand.
- Corners need the same count on every section, and a flat end needs exactly four of them with equal opposite sides. A corner that appears or fades along the body (a chine running out at the bow) is not covered yet.
- `pipe` covers round pipes. Oval or square struts and pipes that leave the surface at less than about 10° are not covered yet.
- Still open from the first list: panel lines that end or cross, planning the grid so several features fit, and building sections straight from the brief's lines. They wait for the submarine pilot.

## Sources
- S1 Blender Manual – Subdivision Surface modifier (crease, quality): https://docs.blender.org/manual/en/latest/modeling/modifiers/generate/subdivision_surface.html
- S2 Polycount – Frank Polygon's sketchbook (support loops, segment matching, even spacing, few poles near support loops): https://polycount.com/discussion/221392/sketchbook-frank-polygon *(search snippet only)*
- S3 OpenSubdiv – Subdivision Surfaces (semi-sharp creases 0–10; extraordinary vertices show artefacts): https://raw.githubusercontent.com/PixarAnimationStudios/OpenSubdiv/release/documentation/subdivision_surfaces.rst
- S4 OpenSubdiv – Modeling Tips (creases vs loops, sharpness > 5 rarely needed, valence-5 E+N transitions, cap cylinders with quads, ~6 spans per circle, avoid high valence): https://raw.githubusercontent.com/PixarAnimationStudios/OpenSubdiv/release/documentation/mod_notes.rst
- S5 DeRose, Kass, Truong: *Subdivision Surfaces in Character Animation*, SIGGRAPH 1998, doi:10.1145/280814.280826 (semi-sharp creases) *(not opened)*
- S6 Blender Manual – Mesh Structure (poles, loops stop at poles): https://docs.blender.org/manual/en/latest/modeling/meshes/structure.html
- S7 Morphic 3D glossary – Pole (N-pole 3, E-pole 5): https://morphic.com/3d-glossary/pole
- S8 Same as S2 (practitioner rule for junctions: match segments)
- S9 CG Cookie forum – edge loop reduction (5-3, 4-2, 3-1; odd to even needs 2-1): https://blog.cgcookie.com/forums/topic/optimal-edge-loop-reduction/ *(search snippet only)*
- S10 Karčiauskas, Peters, Reif: *Shape characterization of subdivision surfaces – case studies*, CAGD 2004: https://www.cise.ufl.edu/research/SurfLab/papers/03part2.pdf *(abstract only)*
- S11 Stam: *Exact Evaluation of Catmull-Clark Subdivision Surfaces at Arbitrary Parameter Values*, SIGGRAPH 1998: https://www.dgp.toronto.edu/public_user/stam/reality/Research/pdf/cc.pdf
- S12 Blender Manual – Weighted Normal modifier: https://docs.blender.org/manual/en/latest/modeling/modifiers/normals/weighted_normal.html
- S13 Blender Manual – Data Transfer modifier: https://docs.blender.org/manual/en/latest/modeling/modifiers/modify/data_transfer.html
- S14 Blender issue 96249 – faceted shading after normal transfer: https://projects.blender.org/blender/blender/issues/96249
- S15 Blender Manual – Retopology (automatic remeshers vs manual retopology): https://docs.blender.org/manual/en/latest/modeling/meshes/retopology.html
- S16 Halstead, Kass, DeRose: *Efficient, Fair Interpolation using Catmull-Clark Surfaces*, SIGGRAPH 1993 (limit-point interpolation) *(cited from memory, not opened)*

The Blender manual pages were checked against the copy bundled with Blender's MCP server; docs.blender.org refused automated fetching.
