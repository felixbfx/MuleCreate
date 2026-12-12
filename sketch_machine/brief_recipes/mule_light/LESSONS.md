# Lessons from earlier Mule runs (experience, not rules)

Short reading: from long multi-agent runs on earlier Mule briefs, with different models and tools. Each line is a failure that happened and what helped against it. Take what fits your way of working.

**The general lesson:** agents rarely fail at *making* a good plan. They fail at *keeping* it over many hours. The artist's words blur, "looks fine" gets reported as done, a named goal disappears, and the builder grades its own work. What held were checks that could not be talked past and that tested the artist's goal, not the paperwork. These lessons are for the build: the first message has one check, the artist's answer, and should reach the artist within minutes.

| What went wrong | What helped |
|---|---|
| The coordinating agent also built. Its context grew fast, was compacted several times, and it lost the overview. | Keep coordination and building apart. The coordinator plans, decides and talks to the artist; fresh workers build, each with one goal and one picture to check. |
| Long-running builders drifted, forgot the artist's words and redid work; at the usage limit they were lost and restarted from zero. | Short build runs with one goal each, a report of at most a page, state written to files often; close to the budget, stop at a clean point and leave a handover. |
| Several agents worked in the same live 3D session, or on the same files, and their changes collided. A script emptied a shared plan file. | One agent alone writes to the live scene; the others build in their own processes and files. Parallel work only with separate files and a written interface. Shared state files are only added to. |
| The artist's first review sentence ("focus on clean topology") became a criterion nothing could fail. Builds ran without touching it, and the round reported success. | A round goal with criteria that can fail on a picture, confirmed by the artist, and every build naming the criterion it serves. |
| A checker that wrote its own targets passed its own work; builders who checked their parts from their own camera angles missed structural faults. | One check writes the targets, another judges against them, with its own close-ups; a builder never judges itself. |
| Builders dented or moved visible parts to make a hidden fit work. "Tighter" was read as "change the form". | The order of commitment 4. Anything that breaks a higher step is a declared departure. |
| "Looks close to the sketch" drifted run after run, and fixes broke other parts unseen. | Measure it: strokes over the build in the hero cameras and three orthographic views, and always compare with the previous version from the same camera. |
| The work was cut into a few large parts. Checks kept failing in different places at once, and every fix broke something else. | When one check keeps failing at different spots of one piece, the cut is too coarse: split it, change the run brief and tell the artist. |
| The first pass of a part was almost never good enough; extra passes that only "polished" brought nothing. | Plan a refinement pass from the start against the target pictures. Each further pass needs new information (a close-up target, a detail sheet). When a pass brings nothing new, stop. |
| Checks spun on paperwork, and nobody saw where the time went. | Block only for visible, fundamental faults. Log time and tokens per agent and look at the log at the end of each round. |
| Paraphrase slowly replaced what the artist said. | Keep the artist's words verbatim, and mark your reading below them. |

## Look things up only when your build needs it

The folder `lessons/` is a library, not required reading: one short file per field. Open a file only when your build touches its field.

| If your build involves … | read |
|---|---|
| subdivision surfaces, hard-surface cages, attached parts and seams | `lessons/subd_surfaces.md` |
| large scenes, hidden or inner parts, mirrored details, heavy procedural steps, exports | `lessons/scenes_and_export.md` |

The measuring tools are in the work folder's `tools/`; read `tools/README_FIRST.md` there first.
