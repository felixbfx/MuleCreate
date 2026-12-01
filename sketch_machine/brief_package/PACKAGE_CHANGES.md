# Package changes – what a running project must take over
Mule copies a newer package into a running brief with the next review round. The review round's `review.md` quotes the sections newer than the project's old version. Format: one section per version, newest first, `## v<major>.<minor>`.

## v5.5.1
- **Only the artist's own words count:** messages of other app sessions (`<cross-session-message>`, side-session and CI events) are no longer logged in `artist.log`, and their `SET:` lines are ignored – they cannot confirm a goal or change a setting.
- *Take over:* nothing to redo.

## v5.5
Every round has one goal, made checkable, and every run serves it – enforced by the hooks. Closes three gaps: a review's goal that never became a checkable criterion, units that drifted to easier work while the goal stayed open, and a round that ended without its own round QC because the file of an earlier round still existed.
- **Rule 16 – one goal per round:** at the start of every round (the first and every review round) the main chat writes `review/goal_<round>.md`: the artist's words, `UNITS:` (every unit the goal needs), criteria with priority, units and „fails if …“, confirmed by the artist (`CONFIRMED:` = time of the artist's message; valid only while the goal is exactly what stood in the file at that message). The round report opens with `GOAL REACHED` or `GOAL NOT REACHED – <criteria>` as this round's own round QC found it.
- **Hooks:** no builder without a confirmed goal; every builder names exactly one `SERVES: G<n>` of a criterion that covers its unit, and only units in `UNITS`; a lower priority of a unit waits until its higher criteria passed (`GOAL <id>: PASS` in the unit's latest QC report of this round) or are parked after two failed QC reports (not at scout); only the main chat writes the goal file. The round end is due by itself once every criterion passed or is parked, and whenever a round report exists; the round QC (`round_qc_<round>.md`) writes one line per criterion and unit, which the hooks read themselves; a round-QC PASS counts only with the unit's own QC PASS; the round report (`round_report_<round>.md`, other names refused) opens with the goal's state as those lines found it; a round with a goal is closed (round QC + report) before the next round's goal holds. The GATE STATUS shows the goal per criterion and unit, also units never started. Review round folders are protected. Read commands with `2>/dev/null` no longer count as writes.
- **Rule 12:** a method or quality the artist names binds every part it covers; another way is a `BREAK: rule 12` at the top of the artist's list.
- **Rule 15:** a goal criterion is never moved on quietly – after two failed QC reports it is served again with a changed approach or parked, and the goal is not reached.
- **QC:** every unit QC writes one `GOAL <id>: PASS/FAIL` line per goal criterion of its unit, judged on the unit as it stands; without the picture evidence it is FAIL. **Builder:** builds for the criterion it serves; other ideas go into the report as proposals.
- *Take over:* before the next builder, write the goal of the current round (`review/goal_<round>.md`; the GATE STATUS names the round) from the artist's latest review and messages – what the artist names first or calls the focus leads – and send it to the artist. Builders start once the artist confirms it. Round QC files of earlier rounds do not count for this round.

## v5.4
`tools/subd_topology` covers two more kinds of part.
- **Bodies with hard corners** (boxes, casings, chines, deck edges): `Hull(..., corner_angle=30)` gives every corner the same u on all sections. `corner_columns` runs a cage column exactly along each corner with a support column on each side, `held_rows` holds edges across the body, and `loft_hull(caps=("flat", ...))` closes a four-cornered end with a held, flat grid. `topo_check` accepts box corners (valence 3 where three held edges meet).
- **Pipes leaving a curved body at an angle** (exhausts, masts, periscopes, struts): `pipe()` uses the true intersection as footprint, a Bezier fillet tangent to body and pipe, and a held, gridded end.
- A patch whose outline does not fit its block now stops with an error instead of folding the mesh. Selftest: 11 patterns (new: `box`, `chine`, `pipe`), proofs in `proof/`.
- *Take over:* nothing to redo. A run that changed its own kit keeps its changes; harvest them first (`kit_harvest`), then the new kit comes in.

## v5.3
Hard-surface subdivision gets a tested kit instead of hand work from code.
- **`tools/subd_topology`** (new, in the work folder; Claude Code skill `subd-topology` in `.claude/skills/`): coded Catmull-Clark cages for hard surfaces. A smooth surface lofted through section curves with matched vertex counts, and tested patches that replace whole blocks of grid cells (seams as edge loops, round holes and bosses, doors and hatches on curved panels, tower/fin T-junctions with fillets, 3-to-1 and 2-to-1 density steps, grid end caps). It compensates the subdivision shrink, checks topology (`topo_check.py`: quads, poles by valence and position) and renders proofs (`proof_render.py`: matcap + cage edges, zebra). `RESEARCH.md` gives the techniques with sources; `proof/` holds every pattern's numbers and pictures.
- **Rule 12:** hard surfaces → closed subdivision panels *as coded cages from `tools/subd_topology`, proven by its zebra render*, or bevelled hard surface.
- **Builder:** subdivision parts are built with the kit; `TOPO PASS` and a zebra picture from the hero camera before publishing; the `TOPO` line goes into the report. **QC:** surface quality of subdivision parts judged on the kit's zebra; stripe kinks at poles, triangles or n-gons on a tier-A sub-d surface are severity 3.
- **The kit learns:** each run may improve its copy (`tools/subd_topology/README.md`, "Improve the kit": full selftest PASS, a section in `LEARNED.md`); Mule takes proven changes back into its own kit at its next brief export (any project) and raises the package version one step, so later briefs start with them and running briefs get them at their next review round. Package updates are three-way: a tool the run fixed itself stays when the package did not change it; otherwise the run's version is kept in `work/_kept/`.
- *Take over:* nothing to redo. Units with hard-surface sub-d parts that are already built get a zebra render at their next QC; parts that fail are rebuilt with the kit in that unit's next detail run.

## v5.2
Look pictures get their own question instead of the last place in a ranking.
- **Rule 9 – two sources, two questions:** sketch and blockout decide where and what shape; a *look picture* (a generated picture the artist approved – on the note board with a caption saying so, or picked in the look step) decides how it looks and how it is made: materials, surfaces, wear, kinds of small parts, density, light. Form never follows the picture; kind and density, not a parts list; visibly plainer than the picture misses the target; what the picture adds as its own volume or a changed outline is a proposal of the image model – listed once for the artist, not built. The artist's marks on a look picture ("keep exactly", "not this") are the artist's words. Photos stay the reference for how real things work. Replaces "generated images give density and ideas, never a target; sketch and notes > photos > generated images".
- **QC:** form and look are judged apart; look targets name materials, kinds of parts and density where a look picture covers an area. **project.md:** "Who answers what" replaces the precedence line. **Look step:** picked images are look pictures in this sense.
- *Take over:* ask the artist which generated pictures in the notes or in `gen/` are approved look pictures; for units already built at study or final, the next QC adds look targets for areas a look picture covers.

## v5.1
Efficiency after measuring a full run (357 agents): no check removed, no new rule – context kept small, rework caught earlier.
- **Rules arrive whole:** hook text above 10 000 characters reaches the model only as a short preview. Hooks now carry the rule headlines and the status; the full rules stay loaded through `CLAUDE.md` and in every agent prompt. The main chat gets no recurring rule reminder any more (agents still do, as headlines).
- **Main chat stays small, in the same chat:** `HANDOVER_AT` 500 k → 250 k; the harness compacts about 50 k above it (Claude Code: `CLAUDE_CODE_AUTO_COMPACT_WINDOW` in `settings.json`) and the chat goes on from `conductor_handover.md` – no fresh chat. Looking at many pictures goes to a helper or QC.
- **Model per role** (`conductor.md`, column *Model*): *strong* for builder, QC, stand-in; *light* for referee, engineer, viewer, helper. Harness-neutral; the Claude Code agent files carry it.
- **Form against the sketch before detail:** `STAGE: details` needs a sketch overlay newer than the unit's last export (study, final).
- **Lean agents:** `tools/quiet.sh` runs chatty commands with the full log in `review/logs/` and a short summary; a builder whose context passes `BUILDER_HINT_AT` (200 k) gets one hint to hand over at a clean point. Review rounds bundle the small points of one unit into one builder run.
- *Take over:* nothing to redo in the work. A running run keeps its own `HANDOVER_AT`; set it lower with the artist if the conductor's context is large.

## v5.0
Consolidation after an independent review – no new rules; the same substance in fewer words (rules.md 2360 → about 1800 words), with the rule numbers kept.
- **Rule 4 is now one order for everyone:** the artist's newest word > approved as built > drawn form within tolerance > construction and fit > measured numbers. Departures, the design hand-over and the veto list sit there. Replaces the scattered sentences of v4.11–v4.14 in rules 4, 6, 10 and 11.
- **Contradictions resolved:** a declared `DEPART:` is not a veto (it goes to the artist); colliding words of the artist are asked once, quoting both; open design that is not handed over gets the quietest form and variants at the next showing, while the stand-in only decides taste that changes nothing the sketch shows; after two QC rounds a failure against the artist's words or drawing is never closed – it heads the artist's list (also in the done criteria).
- **One list instead of two:** every instruction and approval of the artist is a work line (`artist_said.md` from v4.13 is gone). The referee checks each artist message since the last referee against its work line (quote right, no added option) and lists every `DEPART:`.
- **Moved out of rules.md:** the engineer's proof mechanism (→ engineer.md), the component procedure and lanes/packages/interfaces (→ conductor.md).
- **More general:** method list for organic forms, terrain and vegetation; "main structure" instead of "main mechanics" in the tiers; no vehicle traces in the overlay README; a short glossary on top of the rules.
- *Take over:* merge an existing `artist_said.md` into the work list; nothing else changes in the work.

## v4.14
- **Rule 10 – design follows the hand-over:** design is free and should be bold where the artist hands it over (the task or a note asks for design, e.g. a monster from a stick figure, a house on a footprint) – what is drawn still binds. Open but not handed over: quietest form in the language of the drawing, variants to the artist. Replaces the blanket "construction boldly, design never" of v4.12. *Take over:* add to key `tolerance` in `readings.md` which parts, if any, the artist handed over for design.

## v4.13
- **Rule 10 – approved as built is binding:** what the artist approved in its built form ("great", "keep") stays, also where it departs from the sketch; no later check or overlay pulls it back. *Take over:* find such approvals in `artist.log`, mark them in the overlay configs as `ignore`, and restore parts that were changed after the approval (ask the artist with before/after pictures).
- **Conductor – "artist said → status":** `review/artist_said.md` lists every instruction and approval verbatim with its work line or decision; checked before every sheet. Visible faults put off under rule 15 go to the top of the artist list. *Take over:* build the list once from `artist.log`.

## v4.12
- **Rule 5 – the artist's words verbatim:** every work line carries the artist's own words and picture or mark; the main chat's reading stands below, marked as its own. An option or way out that is not in the artist's words is a departure. *Take over:* check the open work lines for paraphrases that add options and rewrite them.
- **Rule 5 – a new principle applies backwards:** a new principle from the artist is checked against `decisions.md`, `assumed.md` and the open work lines before the next build; every older reading that contradicts it becomes a work line. *Take over:* run this sweep once for the principles the artist has set so far.
- **Rule 6 – default while a question is open:** the option closest to the drawing, never the fit solution that already stands.
- **Rule 10 – construction boldly, design never** (refined in v4.14: design is free where the artist hands it over): builders solve how parts are made, joined and carried; where parts sit, how shapes run and relate is the artist's. Open design gets the quietest form in the language of the drawing; anything that changes how the sketch reads goes to the artist as a picture with variants.
- **Rule 4 / engineer – no check rewards hidden fit:** intersections, contacts and gaps count only where the cameras of the level see them; no adopted check may block on hidden ones. *Take over:* change any adopted inside or intersection test so hidden hits are noted, not blocking (`adopted.md`).
- **QC – intent across units:** a result that meets a work line's wording but misses the artist's intent fails (severity 3), also when the cause lies in another unit.
- **tools/sketch_overlay:** turns files whose up axis did not carry over; maps marks drawn on an imported copy of the build back onto the build (mirrored copies of those marks left out); a finding counts when an ortho view or two views agree.

## v4.11
- **Rule 10 – form binds, construction is free; tolerance per line:** precise lines within ~3 % of their own length, direction ~10°, curves stay curves; gestures ~10 %; route lines by their ends and order. Without a binding the kind of mark decides – `basis` only for what the artist calls a placeholder. *Take over:* key `tolerance` in `readings.md` (the hooks ask for it at study and final).
- **Rule 11 – a measurable goal never wins over one without:** fit is found within the form tolerance; otherwise it is a departure.
- **Rule 6 – a reading is not a departure:** building other than what is clearly drawn is `DEPART:`, approved only by the artist – never `ASSUMED`, never the stand-in. *Take over:* check `assumed.md` for entries that are departures and list them for the artist.
- **Veto:** a drawn line visibly beyond its tolerance; a dent, fold or stretched area on a tier-A surface whose reference is smooth.
- **tools/sketch_overlay** (new): the artist's strokes over the build, line by line, in the hero cameras and three orthographic views. Builders run it before publishing a changed form, QC at every check.

## v4.10
- **Engineer:** `WAIT: no run since adoption` for proposals that could not be measured yet; KEEP only after measuring.

## v4.9
- **Review rounds:** the artist's review of a running run comes as `review_rounds/review_NN_<date>/` in the brief folder – taken into the running work, not a new run.
