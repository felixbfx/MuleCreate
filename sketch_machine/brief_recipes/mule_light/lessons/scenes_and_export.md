# Lessons: large scenes, hidden parts and export (experience, not rules)

Read this only when your build touches these points.

| What went wrong | What helped |
|---|---|
| In a large scene the hero cameras were far away, and detail was built where nobody could read it. | Measure visibility per part in the cameras that matter (`tools/vis_map`), and put detail only where it can be seen. |
| Hidden helper geometry and inner parts collided or poked through where no hero camera looked. | A section camera and an underside camera, plus a check that inner parts stay inside their shell. |
| Inner parts were placed one by one and missed each other: ladders above the floor, struts through walkways. | One shared section and height plan for every inner space, with a few measured clearances. |
| Mirrored details that are not symmetric (lettering, numbers, one-sided parts) came out reversed on one side. | Look at both sides close up wherever something was mirrored. |
| Heavy procedural solves ran again on every load, and the scene became slow to open and to render. | Bake them to a static cache, with a switch to recompute. |
| A delivered file still pointed at placeholders or missing files on another machine. | Open the delivered file once in a fresh process and count missing references before you report it as delivered. |
