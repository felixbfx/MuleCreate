# Changelog

## Mule Create Alpha 2.3 – v0.99.314 (2026-12-04)

**Please update: this closes a security gap.** While Mule or the Houdini MCP server was running, a malicious web page
open in your browser could have sent commands to it. Through the Houdini server (only if you installed it) that could
even have run programs on your computer. Both servers now turn away requests that come from web pages. If you use the
Houdini server, replace its files as well (folder `houdini_mcp` in the source package) and restart Houdini.

**New: Mule tells you about updates.** At most once a day, when it starts, Mule asks GitHub for a newer version and
offers it at the right end of the menu bar. It installs nothing by itself and sends nothing about you or your scenes.
Off: Preferences → System. By hand: Help → Check for Updates …

**Fixed in Edit**

- Deleting points: corners of a filled rectangle can be deleted one after the other (it failed with an error); no
  second line on top of an existing one; the right-click menu's "Delete Selection" also works with selected points and
  parts of edges.
- F and Alt+F fill a triangle of straight lines.
- Esc cancels a drag with the gizmo instead of leaving Edit; Del in the middle of a drag does nothing.
- Holding V also snaps and joins when you move single points.
- A click in the Outliner selects the whole object, also while one of its edges or points is selected. A selected edge
  of another object no longer stays selected unnoticed.
- Round Corners works where four or more lines meet and several edges in a row are selected (it failed with an error).
- Extruding connected lines no longer fails when one side wall is impossible.
- A tube loft can still be split after one of its lengthwise lines was deleted.
- After extruding, changing the width of the copy no longer shows on the original.
- New Scene and Open no longer leave the gizmo at a place of the previous scene.
- Notes: Shift+click on the end of an octopus arm removes it, as the status line says.
- Ctrl+L no longer counts a piece twice; About Mule shows the version in the Windows package.

Already in Alpha 2.1 and 2.2, missing here so far: changes of the selection can be undone; a double-click finds lines and
points of the backdrop within 12 pixels; painting, erasing, moving meshes and changing line widths are faster.

## Mule Create Alpha 2 – v0.99.309 (2026-12-01)

Alpha 2 rebuilds how Mule keeps a scene. It covers everything since Alpha 1.8 (v0.99.289), including the versions
v0.99.290–305 that were not released on their own. **Scene files change**: read "Your scenes" before updating.

**Your scenes**

- **Scenes from Alpha 1 and earlier open directly.** Mule reads them the way the old program did and converts them
  once while opening; a large scene takes noticeably longer the first time. The converted scene is unsaved: Save
  asks for a name and suggests `<name>_kern.mule`.
- **The old file is never overwritten** – not by Save, not by Save as…, not over MCP. Mule also refuses to overwrite
  a file it cannot read (perhaps a damaged scene). Automatic backups of old scenes are never cleaned up.
- **Alpha 1 cannot open scenes saved by Alpha 2.** `.mule` files are now binary; `.mulea` holds the same scene as
  text. Keep your old files (and Alpha 1, which stays available under Releases) as long as you may go back. Copy
  important scenes before updating.
- When converting, lines that were connected across objects are separated, and a surface whose border lay in
  another object keeps its last shape as a frozen surface (the status line says how many). Curve surfaces that carry
  lines on them no longer depend on how the object is rotated; in old scenes such a surface can therefore look
  slightly different than in Alpha 1 (in the scenes we checked by up to about 2 %).

**Objects**

- **Every object is one unit with one position.** Its points are stored once relative to it; its surfaces and paint
  belong to it. Moving, rotating and scaling a whole object or group only sets its position and recomputes nothing.
  **Scaling sits on the position**, as in Blender: line widths, surfaces and paint grow along.
- **Objects are islands.** Lines connect only inside their object. Everything you are not editing is the
  **backdrop**: you see it and can draw on its surfaces, but nothing connects to it. A line drawn on a backdrop
  surface belongs to the object you are editing and does not follow that surface; the surface is tinted red while
  you draw. The magnet snaps only to edited objects; right-click on the magnet button → "Also backdrop" snaps to
  backdrop positions without connecting. The eraser leaves backdrop lines alone.
- **Double-click jumps to another object**, now also while drawing – without a stroke and without an undo step.
  Shift+click on a backdrop line takes its object in as well.
- **Paint follows the surface under the brush**, whichever object you are editing, also on the backdrop. A stroke
  over several surfaces is split at their borders. Every object lists its paint as an Outliner row "Paint" with its
  own eye and "Delete paint". Colouring surfaces (F) also works on the backdrop.
- **Instances:** Ctrl+D on whole objects in the Outliner, or Object → Create Instance (Ctrl+Alt+D), shows the same
  lines, surfaces and paint again at a position of its own. Double-click on an instance jumps to its source;
  Alt+C makes it independent; Object → Real Copy (Ctrl+Alt+Shift+D) copies for real right away.
- **Place the axis:** right-click on the axis button (or Object → Axis): to the centre, to the bottom centre, to the
  selection.
- **Undo remembers references instead of copying the scene.** No limit of 150 steps any more, and long sessions no
  longer grow by a copy of the scene per step. A drag is one step; the selection is not a step. If Mule loses the
  focus in the middle of a drag (Alt+Tab, a dialog), the drag is kept as if released. Undo and Redo also work from
  note boards and panels and are in the Edit menu.
- **The frame of an object includes its symmetry and array copies** – for the brief's measurements and views, for
  Focus and for placing the camera.

**Speed**

Measured on our largest test scene (about 9,000 lines, 944 surfaces) on one Windows machine that was busy with other
work at the time, per mouse movement until the picture is drawn: dragging a group about 35 ms, an edge about 50 ms,
a point about 40 ms; drawing a stroke about 15 ms per movement and 30 ms on release; Ctrl+Z about 65–85 ms;
switching point/edge/surface mode about 130–150 ms; an automatic backup interrupts for about 15–40 ms (it is packed
and written in the background); saving about 0.2 s; opening the saved scene 12–16 s, with the surfaces computed on
several processor cores. Rounding many corners at once (Ctrl+B) is still slow: about 120–250 ms per movement.
Other machines and scenes were not measured.

**Menus, settings, keys**

- **New menu bar:** File · Edit · Object · View · Brief · Window · Help. "Objects" is now "Object"; Review and the
  microphone moved into Brief; Window opens each panel; Help has Keyboard Shortcuts and Record Session; File has
  Open Backup Folder and Quit (Ctrl+Q).
- **Preferences in one window** (Edit → Preferences…, Ctrl+,): eight pages, a search over all of them, reset per page,
  changes apply at once. New: UI scale, keys in tooltips, focal length of new viewports, zoom direction, navigate
  with Alt, Space or both, orbit around the cursor, the selection or the picture centre, 3-button emulation, pen
  and eraser size at start, magnet at start and its snap radius, backups kept per scene, default folder, default
  brief recipe, AI connection on/off and port. Six switches that were forgotten on restart are now saved.
- **Every shortcut can be changed** (Preferences → Keymap): search by name or by pressing a key, clashes are shown
  (swap, remove there, cancel). Mule Default stays read-only; your own presets store only the keys you changed and
  can be renamed, exported and imported. Menus, tooltips, the status line and the manual always show the key that
  is set.
- **The mouse wheel zooms.** Moving the active plane with the wheel is an option; otherwise `[` `]` or Shift+wheel
  move it.
- The interface says **"AI assistant"** instead of "Claude": Mule works with any agent. **Brief → AI Assistant
  Connection …** shows the MCP address with a copy button.
- The generator switch in the Outliner says "On" in English (was "An").

**Sketch Brief**

- **Mule Default is now a light brief** (v0.99.305). A build brief says what is built, not how: `START_HERE.md`, a
  short `CONTRACT.md` with seven commitments, one page of lessons from earlier runs plus a small library to look
  things up, the measuring tools, and one-line `CLAUDE.md`, `AGENTS.md` and `GEMINI.md`, so Claude Code, Codex,
  Gemini and other agents find the contract on their own. No hooks, roles or levels. The earlier package stays
  choosable as **Mule Legacy**; briefs made with it keep it, and their review rounds go on with it.
- **Brief dialog tidied up:** "Discuss only" and the look pre-stage are gone (for look pictures before building
  there is the recipe Mule Image). Each recipe shows one line on what it is (details in the tooltip); the open
  points and the autoprompt text fold away. Settings saved with older scenes for the removed options are ignored.
- **Mule Legacy package v5.2 – v5.5.1** (v0.99.290–302): rule 9 "two sources, two questions"; a subdivision
  topology kit for hard surfaces (hard corners, tubes at an angle) that learns at every export, with a three-way
  package update; every round has a confirmed goal and every run serves it (enforced by hooks); messages from other
  sessions no longer count as the artist's words; smaller fixes to the lock check and the kit harvest.
- **Review:** clicks on board pictures become notes with an arrow, each picture once, condensed into one statement
  with one text and few arrows (v0.99.294, v0.99.298). A review draft can be redone after undo. Saving, export and
  backups take over what is open on the large note board.
- MCP: reading tools answer at once; writing tools wait until a drag ends and give up with a clear message after a
  while.

**Fixes**

- USD export: a mirrored copy lying entirely behind the cut plane no longer aborts the export (v0.99.291).
- The Outliner no longer leaks memory over long sessions (v0.99.303/304).
- A damaged scene file gives one clear sentence instead of a raw error.

## Mule Create Alpha 1.8 – v0.99.289 (2026-11-25)

- **Loft (Shift+F) uses only the selected pieces.** When you select single pieces of lines and loft them, the
  surface now runs between exactly those pieces. Before, it always connected the whole lines.
- **Copy between scenes and between two Mule windows.** Ctrl+C on objects or groups, Ctrl+V with the mouse over the
  Outliner – in another scene of the same window or in a second running Mule. A line object takes its surfaces
  along, a group everything below it. Names stay as they are when they are free in the target scene. Large groups
  take a few seconds.
- **Note boards: images copy across scenes and windows.** Text, strokes and backdrops already did; images arrived
  as "missing in this scene", now their data travels along.
- **Reference objects for comparing sizes:** File → Insert reference object puts a person (1.80 m), a car (4.5 m)
  or a two-storey house into the scene, in real size. They ship with Mule.

## Mule Create Alpha 1.7 – v0.99.285 (2026-11-17)

- **Start: the logo shows right away.** The head draws itself while Mule is still loading and waits with
  "Loading …" until Mule is ready; then the head shakes, "Mule" is written, the tongue licks and the window opens.
  Before, the first start of the Windows package showed nothing for a long time, so it looked as if Mule did not
  start. `mule.log` notes how long loading took.

## Mule Create Alpha 1.6 – v0.99.281 (2026-11-17)

- **Mule opens in English on first start.** Before, a fresh install started in German, and the language menu was
  hard to find for people who do not read German. German stays one click away: View → Sprache / Language. A
  language chosen earlier is kept.

## Mule Create Alpha 1.5 – v0.99.279 (2026-11-17)

- **Introduction: new picture "Drawing on surfaces"** (now 19 pictures, right after own planes): click a surface to
  draw on it; a line across it becomes a control line and shapes the surface; paint (S) only colours it. The first
  start question counts the pictures instead of naming a fixed number.

## Mule Create Alpha 1.4 – v0.99.275 (2026-11-17)

- **Brief recipes hardened** after an independent review: recipe targets can no longer point outside the brief and
  work folders by a backslash, `./` or a trailing dot, nor onto Mule's own files through the config file; a recipe
  that is half edited or in another encoding is shown as unusable instead of blocking the brief dialog; exporting
  another recipe into the same brief folder removes the previous way of working instead of mixing both; a review round
  for a brief whose recipe is gone uses neutral texts; the dialog announces a newer recipe version (and another
  author) before a review round brings it; the import overview reads settings with a BOM, names what it cannot read
  and shows `env`, `apiKeyHelper` and similar keys; replacing an installed recipe is all or nothing; version headings
  like `## v1.1 (date)` are understood; a config file without a final line break is no longer glued together.
- **Second review of the hardening:** the clean-up on a recipe switch trusted the lock file's list, which lies in the
  brief folder and can be edited – it now removes only in the brief folder, never during a run, and never Mule's
  content, keep files, the run marker or links (8.3 short names and other spellings included). Every target is
  checked before anything is removed or written; a recipe folder that is a link is not replaced; `## 3 things` in a
  changes file is no longer read as a version.
- **How Mule Default works:** [docs/mule_default_recipe.md](https://github.com/felixbfx/MuleCreate/blob/main/docs/mule_default_recipe.md) explains Mule's own recipe – the idea, the three
  layers (text, hooks, measuring tools), the rules by theme, levels, roles, a round step by step, the files, what the
  hooks enforce, where each mechanism came from and what to learn from it. "Copy as my own recipe" puts it into the
  copy as `ABOUT_MULE_DEFAULT.md`, and the copy gets a start guide of its own.

## Mule Create Alpha 1.3 – v0.99.271 (2026-11-16)

- **Where Mule keeps its files:** new in the Help menu – program folder, data folder with every entry and its size,
  settings, backups, and how to remove Mule completely (with **Delete settings …**). The guide and the README say
  the same.
- **Example scene:** `Example_Alpaca_Monowheel.zip` on the release page – sketch and finished model (USD, with and
  without cargo) in one scene, free to use under CC BY 4.0; linked from the README, the guide and the introduction.
- **Leaner build runs (Mule Default v5.1):** measured on a full run, no check removed. The main chat hands over and
  compacts at about 250 k tokens and goes on in the same chat; hook texts stay short enough to arrive whole (the full
  rules load through `CLAUDE.md`); each role names a *strong* or *light* model, harness-neutral; the detail stage
  starts only after the form was held against the sketch; `tools/quiet.sh` keeps long logs out of the agents' context,
  and builders get a hint to hand over when their context grows large.
- **Brief recipes:** the whole way of working of a build brief – rules, roles, agents, hooks, tools, the process
  part of `project.md` and the sentences for the chat – is now a swappable recipe. Choose it under **Brief recipe**
  in the brief dialog; **…** makes a new recipe or a copy of the chosen one to work on with a Claude session, imports
  a recipe as .zip or folder (Mule shows its hook commands, permissions and network calls first), shows its contents
  and opens the recipe folder. Mule's own method is the recipe **Mule Default**, unchanged.
  Every build brief names its recipe in `.mule_recipe.json`; review rounds keep the brief's recipe. `brief.md` holds
  content only: the reading aid, the look procedure and similar texts come from the recipe, and every build brief
  says that its way of working wins over them – never over the artist's words in the notes. Format:
  `docs/recipes.md`.
- README: picture at the top, direct links to the download, the introduction and the AI handbook.
- Known limits now say that the local MCP server has no password (it only listens on this computer).
- Contributing: questions and ideas welcome in GitHub Discussions.
- This changelog is now in English.
- The public repository is English only: German guides stay private, tests, developer tools, the brief package and
  remaining program texts outside the German UI are English (the German UI itself stays as a language option).
- Test scenes and their parts have English names (teacup, watering_can, horse_head …); the pictures are renewed.
- Tests: English file names, `LEVEL = "core"` and `tests/run.py --core`, results `FAIL` / `EXPECTED` / `FIXED`.

## Mule Create Alpha 1.2 – v0.99.255 (2026-11-16)

- **Introduction inside the program:** a slide show with the 18 pictures (Help → Introduction in Pictures); at the
  top of the manual (F1) as the first button, next to the way to the AI handbook; on the first start Mule asks once.
- Fixed: closing Mule could end with an error code (the new manual buttons held the window in a reference cycle).
- Developer tools: the public update stops before changing anything if Mule is running from the public folder.

## Mule Create Alpha 1.1 – v0.99.252 (2026-11-16)

- **`start.bat`** sets up its own Python environment on the first start under Windows (before: "pythonw.exe not
  found" in a fresh copy) and installs missing packages later.
- **Introduction in pictures:** `docs/INTRODUCTION.md` (click through on GitHub) and `docs/introduction.html` (slide
  show) – 18 pictures from the real program, linked at the very top of the AI handbook. New section "Start here":
  pen and brush, Draw and Paint mode, Free mode.

## Mule Create Alpha 1 – v0.99.249 (2026-11-16) – first public version

Open source under GPL-3.0. New since the internal test version v0.99.229:

- **`AI_HANDBOOK.md`:** the complete reference for AI assistants – every function, shortcut and workflow, the brief
  and all MCP tools, with a German → English UI glossary. Give it to your own AI and ask. A test keeps it in step with
  the program.
- **English README** and English code comments.
- **Review:** the **Mark** tool next to the Review button replaces F8/F9; a click on a picture on a board remembers
  that reference picture for the part's note; **Send Review** puts a sentence for the chat on the clipboard (in
  English when Mule runs in English); "Claude is working …" ends when Claude is done; Claude's arrows on the board
  follow text and picture.
- **Builds on** in the brief dialog is now a review round in the running chat.
- **Way-of-working package v5.0** in the build brief: sketch first (the drawn shape binds, tolerance per line), sketch
  overlay, the artist's words as a list, design left to the artist where not handed over.
- Fixed: **Ctrl+L** (loop along the net) did nothing from the keyboard; the **eraser** pressure slider had no effect
  (pressure now scales the eraser circle); the right-click menu showed Space+B for Maximize instead of Space+F; the
  outliner Info column is translated ("missing", "tris"); curve surfaces lost their border line on saving; a mixed
  edge selection was not fully highlighted.
- If port 8770 is taken (a second Mule), the status line says that the AI connection is off.
- Build brief hooks use the programs found on this computer (Git Bash outside its default folder; bash and
  PowerShell 7 `pwsh` on Linux/macOS, untested there); the brief dialog names what is missing.
- Removed: the old AI brief check through the Anthropic API (switched off since v0.99.78) and the `anthropic` package;
  clarifying happens in the chat and over MCP.
- The workflow bible in the public repository holds technique and tool entries; each user's AI extends its own copy.
- Guides: report problems as GitHub issues; scenes are `.mule` files.

## v0.99.229 (2026-11-14) – internal test version

- **Set up transcription:** Mule sets up Whisper for review transcripts itself (Review menu, or the question at the
  first review); needs a Python 3.10–3.13 from python.org once, about 2–4 GB of downloads.
- Official name **Mule Create** in the window title, manual, guides and release.
- Guides in German (`ANLEITUNG.md`) and English (`GUIDE.md`), this changelog, source package.
- Third-party licenses complete, including Mesa/LLVM (`opengl32sw.dll`).

**What Mule Create can do in this version**

- **Sketching in space:** lines on planes, drawing surfaces and imported meshes (OBJ, USD), Free mode without a plane,
  straight lines and shapes by holding still, smooth drawing, painting.
- **Surfaces from lines:** curve nets with shared points, loft, extrude, fill surfaces, symmetry and array.
- **Edit mode:** move, rotate, scale with the gizmo, snapping, point onto point, world / local / camera space.
- **Notes and note boards:** notes on parts of the drawing; boards with pictures, videos, handwriting, arrows and
  captions; screenshots as hero cameras.
- **Sketch Brief:** export as a folder with pictures, notes, a clarification list and working rules for the AI.
- **AI connection over MCP** (local, port 8770) for Claude Code, Codex and other MCP clients: read the scene, render
  views, dictate notes, insert pictures, export the brief.
- **Review mode:** talk your feedback while walking through the scene, mark places, local transcript with Whisper;
  the AI turns it into draft notes you listen to and accept.
- **Export:** the scene as USD for Houdini, Blender and Maya; curves as USD or JSON.
- **Shots and timing** (prototype): cameras, timeline, flipbook layers.
- Interface and manual (F1) in German and English.

**Known open points**

- No built-in "Report a problem" yet; Python for Whisper has to be installed by the user.
- Linux from source only and hardly tested; macOS untested; the program is not signed.
- The scene format can still change until the beta.
