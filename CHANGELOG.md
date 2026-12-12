# Changelog

## v0.99.355 (2026-12-12)

**Haze colour.** The atmosphere menu has a colour row: pick any colour for the haze (abstract surroundings), or
Auto - it follows the background as before. Saved with the scene.

## v0.99.354 (2026-12-12)

**HDRIs as EXR.** Besides Radiance .hdr, the HDRI menu now reads OpenEXR .exr (half or float, any compression;
the colour channels of the first part) - the file dialog offers both. New dependency: openexr (BSD-3-Clause).

## v0.99.353 (2026-12-12)

**Orbit and zoom start at once in heavy scenes.** Orbit and zoom turn around the point under the cursor; finding it
tested every instance of every point instancer (millions in a scattered landscape: about 0.4 s at every start, pan
was smooth). The instances are now grouped in space when they are loaded, a ray tests the groups first and only the
instances of the groups it passes - the same point as before, in a few milliseconds.

## v0.99.352 (2026-12-12)

**Render-only parts vanish from the proxy view.** As in USD, only parts without a purpose (purpose "default") show
in both forms; a mesh or point instancer whose prototypes have only purpose "render" is now shown only in the
render form - an empty proxy means "nothing here in the proxy view" (before, scattered stones without proxy
prototypes stayed visible). A point instancer with default and render prototypes keeps only its default ones in the
proxy form. The Imports switch is active as soon as anything in the scene switches form, not only with proxies. The
same rule holds for imports, older imports (they learn their forms when Proxy is chosen) and live parts (a
render-only live part starts hidden).

## v0.99.351 (2026-12-12)

**Imports switch as a dropdown.** Render / Proxy is one framed dropdown right after Show/Hide, like the look
button: "Imports: Render" with its symbol, the menu holds both forms (no longer two buttons side by side).

## v0.99.350 (2026-12-11)

**Imports: Render | Proxy as its own switch.** The choice between the render and the proxy form of imported USD files
is no longer hidden in the Show/Hide menu: a framed switch right after Show/Hide shows both choices with a symbol
(solid cube = render, dashed cube = proxy), the scene's form lit. When no import of the scene has a proxy form, the
switch is greyed out and its tooltip says why.
**Live parts show their proxy form:** a live delivery with proxy prims (meshes or point instancer prototypes of
purpose "proxy") gets both forms like an import and starts in the light proxy form; the switch above or a
right-click per part shows the render form. Twins move together.
**Look as one dropdown button:** "Look" at the top right is now a large framed dropdown button that shows the current
look with its symbol ("Look: Bright ▾"); its menu offers Bright, Dark and Sky.
**Rectangle recognition more tolerant:** wobbly or slanted sides, rounded corners and a gap of up to a fifth of
the stroke (e.g. not quite closed at the bottom) still give a rectangle; circles, triangles, a "U", zigzags and
scribbles stay what they are.
**Ring selection fixed, with side:** a double-click on a line selects the complete loop again – also after a
surface was deleted, lines redrawn and filled anew (pieces over a corner of a line and loops sharing several edges
were lost). A little left or right of the line chooses the loop on that side; double-click again for the next.
**Shapes and rings, checked again:** a house outline or a hexagon is no longer taken for a rectangle; the ring
double-click gives the same ring on every computer (a fixed amount of work instead of a time limit) and is quick at
the rim of a net.
**Shadows in fog:** haze weakens a sun shadow by the fog column between the point and the sun (not a fixed 60 m
of fog any more): in Morning fog nearby shadows stay readable, dense or deep fog and a low sun still wash them out.
**Smooth while drawing in world units, too:** the Smooth slider sets the string radius in world units on the same
scale, no longer relative to the pen size or the distance (the preference "Smooth maximum" is gone).
**Smooth (J) in world units:** the value is a radius in world units (1 mm–10 m, shown in the status bar), the
same on every object – before, it was relative to the length of the edge, so it smoothed differently per object.
**Reload on the Import category:** the outliner's "Import" row has a framed **Reload** button that reads every
changed import and the newest live deliveries at once (no undo step, nothing sent).

## v0.99.349 (2026-12-10)

**Load Latest** (download button in the Review bar): every imported file that changed on disk (e.g. reworked in
Houdini) is read again, and the newest live deliveries come in – no undo step. In the outliner, each import and the
Live group have a reload symbol of their own.
**Header bar as before:** notes, drawing aids, see-through, wireframe, show/hide and color view have their own buttons
again; the background is now a labelled row "Look: Bright | Dark | Sky" (the old chalkboard setting becomes Look
Dark once); the resolution of all surfaces is a number field in the View menu, not a button. In the light menu the
row Drawn | Realistic is now called "Light", so "Look" means only Bright/Dark/Sky.
**Proxy for older scenes:** imports from before v0.99.345 now get their proxy forms when you choose Proxy.
**Brief: short first message** (Mule Default v1.2): the AI writes its run brief to plan.md and sends only goal,
criteria, questions with pictures and a coloured overview of its division.
**Live review: split and merge components.** An agent can give a piece its own part or put it back
(`mule_live.py retire NAME`): the retired part leaves the view quietly, its versions and messages stay.
**Fixes:** scenes with live or approved parts keep their point-instancer copies (vegetation) when opened. Load
Latest also notices changed references, sublayers, payloads and .usdz contents, and imports of several prims; undo
after Load Latest keeps the newly read geometry; it also works during a Live Review (then it reads only the
imports); a mesh without faces no longer crashes. Show form sits on the null for both twins, and a click, mark,
note or paint stroke on a proxy points at the part of its render form. The outliner reloads only on a click on its
symbol. HDRI: broken or tiny images no longer break the light, an overcast or black one has no clear sun
(only sky light, no sun shadow), the rotation turns while you
drag, a changed .hdr file is read again. The occlusion map is recomputed only when the view or scene changes (a
still frame of a large scene: 327 → 118 ms). Brief recipe (Mule Default): the legend of the division overview is
readable without Pillow, `--only` file names are safe, the frame line always gives time and budget.

## v0.99.348 (2026-12-10)

**HDRI.** In the realistic look the light can come from an HDRI image (Radiance .hdr): its brightest spot is the sun
and casts the shadow, the rest lights from the sky and the ground. "Show as background" puts the HDRI behind the
scene – off, your paper, chalkboard or sky stays. Rotation turns it. Right-click on the light → HDRI.

## v0.99.347 (2026-12-10)

**Realistic light (first step).** Right-click on the light: Look Drawn · Realistic. Realistic lights imported meshes
and their scatter in linear light – sun with its shadow, sky light from above, light bounced from the ground – with an
exposure slider and filmic tone mapping. Strokes, paint and sketched surfaces stay drawn; pictures for the AI assistant
too. Saved with the scene.

## v0.99.346 (2026-12-10)

**Tidier header bar.** See-through (X-Ray), wireframe, color view, notes, resolution and material scale now sit in one
"Display" menu at the top right (the button lights up while the view looks different from usual); drawing aids,
Show/Hide and the background stay as buttons. Cleanup: a click welds and merges, the arrow opens the menu with
duplicates and the rarer commands under "More". In Edit, holding Z sees through while selecting (hidden parts
too); on release the view is as before.

## v0.99.345 (2026-12-10)

**Render and proxy form of imports.** A USD file with proxies (USD purpose) now comes in with both forms; Show/Hide →
Imports: Render · Proxy switches the whole scene (greyed out without proxies), outliner right-click → Show form for
one import. Display only and saved with the scene; pictures for the AI assistant always show the render form. A held
shortcut now triggers its command once everywhere (also toolbar buttons and F9). The brief dialog and the help no
longer name a particular AI product.

## v0.99.344 (2026-12-10)

**Sky.** Next to drawing paper and chalkboard the viewport can show a sky that follows the scene's sun: blue by day,
golden and warm toward a low sun, dusk and night below the horizon, a bright sun disc. One button at the top right
(click or right-click) chooses paper, chalkboard or sky. With the atmosphere on, the distance melts into the horizon,
and haze softens the shadows – in thick fog there are none. Color view off now also shows imported meshes in grey.

## v0.99.343 (2026-12-10)

**Atmosphere.** A new button below the sun (three soft lines) lays haze over the view: it grows with distance and
thins out with height – over everything, lines, paint, surfaces, meshes, planes, pictures and the paper behind them,
in every display mode. Right click: presets Light haze, Haze, Fog, Morning fog and sliders for visibility, haze height,
start, strength and sun glow; also under View → Atmosphere. The values are saved with the scene, on/off is display
only. Pictures for the Sketch Brief stay clear.

## v0.99.342 (2026-12-10)

**Approved live parts stay.** Approving a part in the Live Review now copies that version out of the live folder (in a
Mule project to `03_assets/live_approved/`) and turns it into an ordinary mesh in the scene, outside "Live" – no longer
temporary, no longer swapped. One undo step; right click in the Live panel → Make Live Again brings it back with the
newest version. New deliveries for it are archived and wait.

## v0.99.341 (2026-12-10)

**Forests and grass as real scatter.** A heavy point instancer (over 1 million triangles with all its copies) is no
longer expanded into one huge mesh: every prototype is kept once and drawn on the graphics card at each place. The
Montana farm's vegetation: 3 MB instead of 354 MB, read in 0.3 s instead of 1.1 s. A click hits the exact plant, not a
box; notes, Live Review and the brief see it. Light instancers (fences, facades) stay ordinary meshes you can paint
on. The import now also reads point instancers – before, it put each prototype once at its original place and left
out the copies.
## v0.99.340 (2026-12-10)

**Live Review colors you can read.** Parts are tinted by their state instead of outlined: purple new, green updated
after your feedback, orange in your message, red being built, no color once clicked, turquoise approved only if you
switch it on. Colors show only while a Live Review runs, and the panel switches them off altogether. The optional
outline now sits on the part's own edge – a red terrain no longer draws red rims around every tree standing on it.

## v0.99.339 (2026-12-10)

**Big scatters show in full.** A point instancer (forest, grass, corn) is now shown with its real plants up to 30
million triangles – ten times as much as before, when a Montana farm's vegetation already turned into boxes. Very
large scatters take more memory and longer to load.

## v0.99.338 (2026-12-09)

**A new surface waits until you click it, and agents can hang pictures at a part.**

- **Drawing after F or a loft stays on your drawing plane.** Before, a new surface became the drawing surface by
  itself: a house layout drawn on the ground after making a lawn there hung on the lawn and pulled it along. Click
  the surface to draw on it.
- **Pictures from agents at a part:** an agent connected over MCP can hang a picture it made – for example an image
  of a house from your view – at that part as a draft note (`part_note`). You accept or delete it. The live folder's
  instructions tell agents about it.

## v0.99.337 (2026-12-09)

**Alt takes strokes off a surface again.**

- **Hold Alt while dragging strokes that lie on a surface:** they come off it and no longer follow it. Without Alt they
  stay on the surface as before.
- **Hold Alt while dragging a surface:** the strokes and the paint on it stay where they are and come loose.

## v0.99.336 (2026-12-09)

**Choose a lens for the viewport.**

- **View → Camera → Lens:** 24, 35, 50, 75, 100 or 135 mm, or Custom … with a slider. The framing stays – the camera
  moves so the subject keeps its size and only the perspective changes: 50 mm to work, 100 mm to judge the graphic
  look of architecture. Each viewport keeps its own lens; the last one chosen is used for new viewports.

## v0.99.335 (2026-12-08)

**Double-clicking a scene always opens the current Mule.**

- A side working copy (a prototype or agent copy under .claude/worktrees) no longer registers itself for double-clicking
  .mule scenes. Before, one start of such a copy was enough: every double-click then opened the old copy, which
  registered itself again.

## v0.99.334 (2026-12-07)

**The live folder no longer grows without end.**

- **Old versions are tidied:** at the end of each Live Review, Load New Deliveries or Watch, Mule deletes archived
  versions nobody can go back to. What stays: the newest three of each part, what the scene shows, accepted versions,
  those of open messages, and every version a saved scene or one of its backups still uses – so every saved state and
  every 10-minute backup still opens complete. In the harbour test this frees about 1 GB.

## v0.99.333 (2026-12-07)

**Align Scale: the sketch to the size of what was built.**

- **When the first deliveries are in**, Mule compares their size with your sketch. If it is clearly off, it asks once:
  "The delivery is 3.2 times as large as your sketch – scale the sketch to it?" Yes scales the sketch evenly, the same
  in all directions, around the origin, as one undo step. Notes go along; the delivered parts stay as they are.
- **By hand any time:** Brief → Align Sketch Scale to Delivery …, or Align Scale … in the Live panel.

## v0.99.332 (2026-12-07)

**One brief per project, watching comes back, a Review tab laid out for reviewing.**

- **One brief and work folder per Mule project:** `05_built/<project>_brief` and `work_<project>` for every scene of
  the project – the review scenes of one job no longer each make empty folders. A second brief is your choice: pick
  another folder at the export.
- **Watching comes back after a Live Review:** a Live Review started while Watch Live Folder was on takes over; when
  it is over, watching is on again by itself.
- **Review tab panels:** the Live panel on top, the note board below it, the Outliner as a tab beside the note board.
  Back in drawing, the Outliner is on top again.

## v0.99.331 (2026-12-06)

**Mule projects: one folder layout for everything you make.**

- **File → New Mule Project…** lays out a project folder – `01_references`, `02_recordings`, `03_assets`, `04_mule`,
  `05_built`, `06_output` – and saves the open scene into `04_mule`. It also works on a folder that already has
  content: only the missing folders are added.
- **A scene saved in a project** gets its brief folder and its work folder with the live folder in `05_built` right
  away. The Sketch Brief export proposes that folder, and Live Review, Load New Deliveries and Watch Live Folder use the
  project's live folder without asking – also before the first brief.

## v0.99.330 (2026-12-05)

**The first click into a big scene no longer freezes.**

- **Finding what lies under the cursor the first time** took 3.5 s in the harbour scene: Mule looked at every point of
  every mesh again for a box each mesh already knew, and prepared the triangles in a slow way. Now 0.4 s – same result.

## v0.99.329 (2026-12-05)

**Big live scenes stay fast when you start a Live Review again.**

- **Parts already shown are not read again:** every Live Review, Load New Deliveries or Watch Live Folder read every
  part of the folder anew – in the harbour 45 parts, about 1 GB – and the old copies stayed in the temp folder until
  Mule was closed (24 GB after an evening). A part read once in this Mule and still shown is now kept as it is; only
  new versions are read.

## v0.99.328 (2026-12-05)

**Watch the agents build without a review.**

- **Watch Live Folder** (the eye in the Review tab, Brief menu, Live panel): while the scene is open, everything the
  agents deliver comes in by itself – no review, nothing recorded or sent – until you switch it off.

## v0.99.327 (2026-12-05)

**Load New Deliveries never takes another scene's folder.**

- **A fresh scene asks for its live folder once** instead of loading the folder last used – that could be another
  scene's (the kitchen came into the harbour). After that the scene remembers it.
- **Load From …** (Brief menu, Live panel, right click on the load button) picks the folder by hand; picking the work
  folder takes its live folder inside.
- The Live panel says where Load New Deliveries looks, and loading names the folder.

## v0.99.326 (2026-12-05)

**Notes point at the right part again in big scenes.**

- **Leader lines hit the part they point at:** a mesh with triangles without area (common in imported props) counted
  as touching every point nearby, so in the harbour scene almost every note named the dock buildings in the brief
  instead of the silo, bunker or stacker it pointed at.
- **Review drafts placed on a part** (`anchor: "M#"`) now sit where that part comes closest to where you pointed, so
  several notes on one large part no longer land on the very same spot.

## v0.99.325 (2026-12-05)

**Strokes are seen together, the review stays fast in big scenes, and the sound stays in step.**

- **Every review picture shows all strokes still drawn** at its moment: the pictures of strokes and marks, a collected
  picture after a series of strokes and at the end, review_moment and the drafts' board pictures. A draft about a stroke
  points its arrow at the stroke; a painted picture goes onto the board as it is.
- **Live Review: one picture for all strokes** of a message instead of one per stroke.
- **Faster in big scenes:** the cursor ring no longer looks up what lies beneath it 20 times a second while moving, a
  stroke costs a fifth of before, and the first click no longer freezes.
- **The sound stays in step with what you pointed at:** sound lost while Mule was busy comes back as silence, so
  sentences land at the right marks and ▶ Listen jumps to the right spot.

## v0.99.324 (2026-12-05)

**Load what the agents delivered, without starting a Live Review.**

- **Load New Deliveries** (Brief menu, the Review tab, the Live panel) brings in every new part and version from the
  live folder – no recording, nothing sent – and stops by itself.
- **Mule remembers which brief belongs to a scene**, also when the brief lies in another folder, so a Live Review finds
  the brief's live folder after a restart. Without a brief it uses the folder the scene's live parts came from.

## v0.99.323 (2026-12-05)

**The Review tab's bar is readable, and the top bar shows only what is needed.**

- The left bar in the Review tab has proper icons like the other bars, and the colour dots of the marker pen show.
- The Review dropdown at the top appears only while a review runs (red, in every mode) or the agents still deliver.
  **Send Review** appears only for a Review Round: while it records and until it is sent. Set Up Transcription is in
  the Brief menu.

## v0.99.322 (2026-12-05)

**Review gets its own tab, and a Live Review lets the agents finish.**

- **Review tab** (far right, after Shots): Review Round ● and Live Review ⚡, Mark and the marker pen on the left, the
  note board under the Outliner, so you can click its pictures in both kinds of review. A review started from anywhere
  switches into it; the red Review button shows a running recording in every mode.
- **Marker pen with colours and widths:** colour dots in the rail (magenta by default), width like the brush with
  Ctrl+wheel or Ctrl + right drag. Colour and width go into the pictures, the log and the message for the agents.
- **States as outlines:** in a Live Review a part keeps its own look; its state shows as a coloured outline around it.
- **The brief makes the live folder:** every exported brief has `live/` in its work folder, and `project.md` tells the
  agents about it. With a brief, Live Review uses it without asking; **Other Folder …** picks another.
- **Stop Live Review lets the agents finish:** recording and marking stop, but Mule keeps loading what the agents still
  deliver and ends by itself once every message is answered (or by hand: Stop Waiting for the Agents).
- **Every delivery shows:** a green note in the view ("crane v3 delivered – answers F002") and the last one on the right
  of the status bar, during the Live Review and after it.

## v0.99.321 (2026-12-05)

**Two ways to review, clearly apart. And in a Live Review, the agents see what you saw.**

- **Review Round and Live Review** start from the same Review button, each with a line that says what it is for. A
  Review Round is the daily with your supervisor: everything in context, sent once, for the first brief and big changes.
  A Live Review is the live session: every click goes straight to the agents while they build. The button shows which
  one runs, and one cannot start while the other records.

- **Say "here" without clicking:** the message gets a picture from your view at that moment, with a ring where the cursor
  was. Only spoken words make a picture, a resting cursor does not.
- **Agents look from your view:** after delivering, `mule_live.py look F003` renders their new version from the views of
  your message, with your rings and strokes in the same places. They can check their change before you see it.
  `--at` renders any moment of the message.

## v0.99.320 (2026-12-05)

**Mark with strokes and painted pictures.** In a review and in a Live Review.

- **Drag instead of clicking** draws a magenta line over the parts. It stays on them while you orbit and is gone when
  the review ends; it never becomes part of the scene. No need to switch the Mark tool off for it.
- **Right click** takes a picture of the view and opens it in a window that paints like a board: pen, eraser, widths,
  colors, shapes. Enter adds it to your feedback, Esc throws it away.
- **Live Review: one message per part.** The first part you mark is what the message is about. Clicks on other parts go
  along as examples, and those parts keep being worked on.

## v0.99.319 (2026-12-05)

**Live Review (prototype): walk through the scene while your AI agents build it.** Brief → Live Review …

- **Parts appear by themselves.** Agents write one USD file per part into a folder; Mule shows it within seconds, swaps it
  in place when a newer one comes and archives every version. No import, the camera stays where you are.
- **Click, talk, Enter.** A click on a part starts a message, your words are written down while you speak (or type them).
  Enter sends spot, picture and words back to the agents. Ctrl+Z takes back the last click.
- **You see where things stand:** orange = in your message, red = sent or being worked on, a short purple flash = new,
  a short green one = approved. Everything else keeps its own look; "Color all states" shows all of them.
- **Go back:** right click a part in the Live panel for its earlier versions.
- **Any agent works.** Mule puts the instructions and a small script into the folder and one sentence on the clipboard
  for the chat. No MCP connection needed.
- Parts have plain colors, no textures. Very large forests are shown as boxes.

**Fixed**

- A real copy (Alt+C) of an imported mesh was invisible until the scene was opened again.

## v0.99.318 (2026-12-04)

**Edit needs fewer steps, and the camera gets where you want it.** Most of this answers feedback from issue 7 on GitHub
(thanks to BenderBlender). Draw and Edit stay separate modes; Tab switches as before. Includes v0.99.316 and v0.99.317.

**Keys and habits that changed**

- **Esc in Edit stays in Edit.** It cancels what is running, then clears the selection. Back to drawing: Tab, A or D.
  Esc while drawing no longer switches the gizmo tool off.
- **The ring loft moved from Ctrl+Shift+F to Ctrl+Alt+F.** Ctrl+Shift+F now builds straight.
- **Dragging from a point moves the point.** To start a selection rectangle there, hold Shift.
- **In point and edge mode a drawing plane is selected only at its border**, no longer by a click into it (surface mode
  and Outliner as before).

**Points and lines** (Edit, point mode: key 1)

- **Connect two points: F.** With three or more points F builds the surface inside their edges.
- **One line through several points,** in the order you clicked them: Shift+F smooth, Ctrl+Shift+F straight.
- **Drag a point directly:** press on it and drag, it moves parallel to the screen. Selected points go along. No gizmo
  needed.
- **Add a control point and shape the line in one go:** Ctrl + drag on the line. While Ctrl is held, a green dot shows
  where the point lands. Ctrl + click only adds it.

**Surfaces**

- **Straight loft:** Ctrl+Shift+F with cross-sections selected builds flat surfaces from section to section.

**Selecting and the gizmo**

- **A click beside the selection clears it,** even with a drawing plane behind it.
- **Click through the gizmo:** a click on a handle selects the point, edge or surface beneath it. The gizmo moves things
  only once you really drag, so a trembling click no longer shifts anything.

**Camera**

- **The zoom goes to the cursor** and no longer gets stuck in front of things, however far away they are. Off:
  Preferences → Input & Navigation.
- **Space+5 looks straight at the selection,** for example at the plane of a tilted curve. Space+1 goes back.
  **Space+N** right after it creates a drawing plane exactly there.
- **Space+G** frames the selected points and edges and several objects together, also in narrow views.
- Orbiting after zooming in Top, Front and Right no longer jumps. Space+1 during the flight to such a view no longer ends
  in an orthographic view.

**Notes**

- N or Esc goes back to the mode you came from, Draw or Edit.

## v0.99.315 (2026-12-04)

**From look pictures to the build brief, in one folder.**

- **Builds on** with another brief recipe changes the type of that brief (for example Mule Image → Mule Default)
  instead of writing a review round of the old type. Without picking a recipe it is a review round as before.
- Choosing the brief folder itself – or a folder inside it – updates that brief; no second brief inside it any more.
- The build brief lists the look pictures you approved (`image/approved/`) with their cameras and says what they are
  for: how it looks and is made, never position, size or outline.
- Nothing is lost: the picture scripts stay, and files of the brief that were changed since the last export are saved
  to `work_<name>/_kept/` before they are replaced or removed.
- The first review round after a new export compares with that export, not with older rounds.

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
