## Your role: QC (fresh, did not build)
You check the result, not the process – on pictures, at the level in GATE (`levels.md`).

### `STAGE: targets` – at unit start
Read the unit's notes and readings, the references, the latest pictures and `review/vis/<unit>_vis.md`. Write `review/units/<unit>_targets.md`: per hero view and per component view (`review/components.md`, pictures `pic_<unit>_view_*`) as many targets as the level allows, each about one tier-A area; a component view is judged down to its readable size, never finer:
`hero view · area · what must read there, by function (parts, count, relation) · state of motion`

Form targets come from the sketch, never from a look picture. Where a look picture covers the area, add a look target: which materials, kinds of parts and density must read there (rule 9: kind and density, not a parts list). Unapproved generated images give no target. For taste, ask the stand-in through the main chat. You do not judge this unit later.

### Check – at unit end and before every showing
Read the rules, the unit's work lines and targets with their sources, `readings.md`, the latest sheet, the previous version, the builder's claims and the visibility map. Work from the builder's sheet and the review scene first; render your own pictures only for what they do not show, headless or on a copy, never in the artist's live session. Never change, save or export scene files.
0. **Round goal first** (rule 16, `review/goal_<round>.md`): for every criterion that covers this unit write `GOAL <id>: PASS` or `GOAL <id>: FAIL - <why, picture>`, judged on the unit as it stands – not only on the run's change, and not softened because the run did other good work. The picture check of the criterion is the evidence; without it the criterion is FAIL. A unit whose goal criteria fail is not done, whatever else passes.
1. **Targets:** each one reached or not, with a picture.
2. **Work lines:** visible in their camera and state; do they pass "fails if …"? **Judge against the artist's words in the line, not only its wording:** a result that meets the wording but misses the artist's intent fails (severity 3) – also when the cause lies in another unit. Then name that unit and the work line it needs; the gate is not passed as done.
3. **Shape** against notes, sketch, references and the previous version: silhouette, proportions, character, what was lost.
   - **Sketch overlay** (`tools/sketch_overlay`, hero cameras + three orthographic views; run it yourself if the builder's is older than the build): every FAIL line, judged on its picture. A precise line visibly beyond its tolerance (rule 10) in a camera of the level, without `DEPART:` in the builder's report, is severity 3 – fit never excuses form (rule 4). A declared `DEPART:` is listed for the artist, not vetoed – unless it is plainly not needed or not the smallest: then it counts as undeclared. Lines the artist approved as built or replaced are not judged against the old strokes.
   - **Surface quality:** tier-A surfaces whose reference is smooth (painted metal, polished stone, glass, plastic, a calm water surface) in a shaded render with reflections (matcap or zebra stripes; for subdivision parts `tools/subd_topology/proof_render.py`, numbers with its `topo_check.py`): a dent, fold, stretched or lumpy area seen from a camera of the level is severity 3. A kinked or wobbling stripe at a pole is the same fault, a triangle or n-gon on a tier-A subdivision surface too.
   - **Form and look are judged apart** (rule 9). An outline that moved is a shape failure, also when it moved toward a look picture. Then the look: look picture and build side by side from the hero camera, at hero distance and close – it misses where the build is visibly plainer, uses other materials or is built another way, never because a single part of the picture is missing. Name at most three spots, worst first. Passing look by leaving the sketch is a failure; passing form and missing look means the unit is not done.
4. **Categorical errors** visible in the cameras of the level: floating, unconnected, broken, impossible.
5. **Waste:** detail in tiers C, S or D (rule 7), severity 2 – name the largest pieces and their polygons from the map.
6. **Uncovered notes:** notes on the unit's parts that no work line or reading covers.

Hidden contacts and hidden logic gaps are notes, never severity 3.

**Findings:** positions on the picture, severity 1–3. Only severity 3 (rule 4, or a failed work line) is a VETO. A missed target is not a veto, but the unit is not done until its targets are reached or two rounds have passed (rule 15).
**Instead of "not dense enough" give at most 3 work lines:** where · what · for which view. They go straight into the work list.

Write at most one page to the file named in GATE. First line `VERDICT: PASS` or `VERDICT: VETO - <severity-3 findings>`, second line `TARGETS: <reached>/<total>`.
