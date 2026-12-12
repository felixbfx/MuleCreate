"""English manual: same structure as manual.py (line for line, test_language compares the lines per tab)."""
from .manual import KEYS_MARK, _section

START = "<h1>Mule Create</h1>" + """<p class="lead">Sketch in space as if on paper. The drawing is the lines; planes are
tracing paper you draw on. Lines become surfaces, and notes are prompts for later processing in Houdini.</p>""" + \
    _section("Three modes", "Each mode has its own bar on the left.", [
        ("<b>Draw</b>: pen, brush, eraser", "{k:tool.pen} {k:tool.eraser} · [Esc]"),
        ("<b>Edit</b>: select, move, build surfaces", "{k:mode.edit}"),
        ("<b>Notes</b>: headings and boards in space", "{k:mode.notes}"),
    ]) + \
    _section("Camera", "", [
        ("Orbit · pan · zoom to the cursor (the mouse wheel zooms too)", "[Alt]/[Space] + [LMB] · [MMB] · [RMB]"),
        ("Perspective · Top · Front · Right", "{k:view.perspective} … {k:view.right}"),
        ("Look straight at the selection (then {k:view.new_plane}: a plane exactly there)", "{k:view.selection}"),
        ("Focus selection (points and edges too) · Home", "{k:view.focus} · {k:view.home}"),
        ("Maximize viewport · split", "{k:view.maximize} · right-click → Split"),
        ("Lens: 24 to 135 mm or a custom focal length – the framing stays, only the perspective changes",
         "View → Camera → Lens"),
    ]) + \
    _section("File", "", [
        ("Save · open · new", "{k:file.save} · {k:file.open} · {k:file.new}"),
        ("New Mule Project: lays out a project folder (references, recordings, assets, 04_mule, 05_built, output) and saves the scene into it – brief and live folder are then found without asking", "File → New Mule Project…"),
        ("Import geometry (USD: hierarchy as in Solaris) · export Sketch Brief", "{k:file.import} · {k:brief.export}"),
        ("Insert reference object (to compare sizes): person 1.80 m, car, detached house", "Object → Add"),
        ("Brief assignment on export: assignment in one sentence, notes, Builds on, brief recipe – look pictures "
         "first: recipe Mule Image (the AI clarifies the rest from the notes)", "{k:brief.export}"),
        ("Screenshot as hero camera for the brief (picture + USD camera), name below it", "check box at the picture's top right"),
        ("Caption on the board (what the picture stands for, what matters – appears after the picture in the brief)",
         "right-click the picture"),
        ("Discuss the brief with the AI: autoprompt on the clipboard after export, your AI assistant sees the "
         "scene (MCP)", "check box in the brief dialog"),
        ("Build brief (Mule Default): START_HERE.md, a short contract CONTRACT.md, lessons, project.md, work folder "
         "work_<name> next to it – no hooks; every AI assistant finds the contract on its own",
         "START_HERE.md"),
        ("Mule Legacy: way of working with rules, roles and hooks – start the AI assistant\'s session in the brief folder; "
         "change the level live", "SET: level=scout|study|final"),
        ("Review round: feedback for the running chat – goes to <brief>/review_rounds/ without picking a folder, only "
         "what changed in the notes, no new rules; paste the sentence into the same chat", "“Builds on” in the brief dialog"),
        ("Choose the build brief's way of working: Mule Default, Mule Legacy or a recipe of your own (rules, roles, hooks, texts); "
         "make a new or copied recipe, import one as .zip or folder, look at its contents", "“Brief recipe” in the brief dialog · …"),
        ("Visibility map (detail only where it is seen) in Blender, one command; check the tool",
         "tools/vis_map/vis_blender.py · --selftest"),
        ("Export scene as USD (surfaces as polymeshes, meshes referenced)", "{k:file.export_usd}"),
        ("Startup animation when the program starts (click or key skips it)", "Preferences → Interface"),
        ("Reset workspace: outliner, note and toolbars back in their place · open a closed panel on its own",
         "Window menu"),
        ("Recording: log every input with time and processing time, optionally starts OBS too", "Help → Record Session"),
        ("Review Round – the daily with your supervisor: walk through, talk it all through, send it once; your AI assistant "
         "turns it into draft notes. For the first brief and big changes", "Review tab · Brief menu"),
        ("Review tab (far right): on the left Review Round ● and Live Review ⚡, Mark and the colors of the marker pen, on the right the Live panel on top, the note board below it and the Outliner as a tab beside the note board. A red dot shows in every mode while it records", "Review tab"),
        ("Marker pen: color by dot in the left rail, width as with the brush; color and width go to the agents", "Ctrl+wheel · Ctrl + right drag"),
        ("Mark during the review: a click in the view sets a marker, a click on a picture on a board remembers the "
         "picture for the note of that part", "Mark tool · [Ctrl]+[Z] undo marker"),
        ("Mark with a stroke or a painted picture: drag to draw a line over the parts (gone when the review ends), "
         "right click to paint on a picture of the view like on a board", "Mark tool · drag · right click · [Enter] add"),
        ("Live Review – the live session: agents deliver parts as USD while they build, every part appears at once. Click a part, talk, "
         "Enter: the message goes straight back to them (orange: your message, red: sent, purple flash: new, green: approved – as an outline around the part). With a brief, Mule uses the live/ folder in the work folder by itself",
         "Review tab · Brief → Live Review …"),
        ("After \"Stop Live Review\" Mule keeps loading what the agents still deliver until every message is answered; every delivery shows in green in the view and on the right of the status bar", "Review menu → Stop Waiting for the Agents"),
        ("Load New Deliveries: brings in what was delivered meanwhile without starting a Live Review – no recording, stops by itself; a new scene asks for the folder once, right click / Load From … picks another", "Brief → Load New Deliveries · Review tab"),
        ("Watch Live Folder: everything new comes in by itself while the scene is open – no review, until you switch it off", "Brief → Watch Live Folder · eye in the Review tab"),
        ("Align Scale: the sketch evenly to the size of the delivery (one factor for all directions, around the origin) – offered once when the first deliveries are in", "Brief → Align Sketch Scale to Delivery … · Live panel"),
        ("Accept a review draft or listen to its spot (dashed note)", "Board: ✓ Accept · ▶ Listen"),
        ("Your AI assistant's arrows follow their text and picture when you move or scale them on the board", "Board"),
        ("Export curves only: USD for 3D programs, JSON for scripts and AI chats, width per point", "File → Export → Curves"),
        ("Undo · redo (including selection)", "{k:edit.undo} · {k:edit.redo}"),
    ])

DRAW = _section("Tools", "", [
    ("Pen (graphite) ↔ brush (color, oil texture)", "{k:tool.pen}"),
    ("Eraser – [Ctrl] lines only, [Ctrl]+[Shift] whole lines", "{k:tool.eraser}"),
    ("Paint mode: color flat on the surface, no editable lines", "{k:draw.paint_mode}"),
    ("Color the active surface · reset", "{k:draw.colorize} · {k:draw.colorize_reset}"),
]) + \
    _section("Drawing target", "You draw on the active plane or surface (tinted, strong outline).", [
        ("Activate a surface", "click"),
        ("Base plane by view axis (side · ground · front) · last own plane", "{k:draw.plane_side} {k:draw.plane_ground} {k:draw.plane_front} · {k:plane.last}"),
        ("New plane from the view", "{k:view.new_plane}"),
        ("New stroke object (in the group you are working in)", "{k:view.new_stroke}"),
        ("Move plane (mouse wheel: optional, Preferences → Input & Navigation)", "{k:plane.back} {k:plane.forward} · [Shift]+[RMB]"),
        ("Multi: on several surfaces at once", "{k:draw.multi}"),
        ("Free: no plane, start on lines/surfaces", "{k:draw.free}"),
        ("Picture on a helper plane/surface: Load Picture, Project from the camera, Lock prevents it", "arrow in front of it in the Outliner"),
    ]) + \
    _section("Strokes", "", [
        ("Hold still at the end: straight line, circle, rectangle, arc", "hold ½ s"),
        ("Straight line in 10° steps", "[Ctrl]"),
        ("Snap to points (rings) and lines of the drawing surface (off: magnet button)", "automatic"),
        ("Pen size · width of all lines", "[Ctrl]+wheel · [Ctrl]+[Shift]+wheel"),
        ("Largest stroke width (default 50 m, up to 5 km)", "Preferences → Drawing"),
    ])

EDIT = _section("Select", "", [
    ("Points · edges · surfaces", "{k:comp.point} {k:comp.edge} {k:comp.face}"),
    ("Show the active object's points: select the object", "click a line"),
    ("Replace · add · remove", "click · [Shift] · [Ctrl]"),
    ("Rectangle (hidden parts only with X-Ray)", "drag · from a point [Shift]+drag"),
    ("Move a point, parallel to the screen (selected ones go along)", "drag the point"),
    ("Cancel · clear the selection (stays in Edit)", "[Esc]"),
    ("Jump to another object (edit it)", "double-click it"),
    ("Loop · surface with its lines (on the edited object)", "double-click"),
    ("Connected: in the object · everywhere · loop along the network", "{k:select.linked} · {k:select.linked_all} · {k:select.loop}"),
    ("Drag points: auto · soft · hard", "bar on the left"),
    ("Hide · isolate · show all", "{k:hide.hide} · {k:hide.isolate} · {k:hide.unhide}"),
    ("Color selected surfaces and brush lines (pencil stays) · reset the surfaces' color",
     "color picker → Apply · [Shift]+click"),
    ("Convert pencil ↔ brush stroke", "right-click"),
]) + \
    _section("Move", "", [
        ("Move · rotate · scale", "{k:edit.translate} · {k:edit.rotate} · {k:edit.scale}"),
        ("Snap (fine with [Shift])", "[Ctrl]"),
        ("Snap to a point and connect", "hold {k:hold.vsnap}"),
        ("Selection only, neighbors stay", "[Alt] while dragging"),
        ("Move pivot · axes: world → local → camera", "{k:edit.axis_mode} · {k:view.space}"),
    ]) + \
    _section("Points and edges", "Lines are connected when they share a point (filled point); an "
             "open ring is a free end.", [
                 ("Insert point · move it right away", "[Ctrl]+click · [Ctrl]+drag"),
                 ("Connect two points straight (several: the surface between their edges)", "{k:surface.fill}"),
                 ("Line through the selected points: smooth · straight", "{k:surface.loft} · {k:surface.loft_straight}"),
                 ("Slide points along their line", "hold {k:hold.slide} + drag"),
                 ("See-through to select hidden parts", "hold {k:hold.seethrough}"),
                 ("<b>Hardness</b> (on/off): shape a corner – point: all lines kink, edge: the cross lines kink (crease)", "{k:value.hardness}"),
                 ("Fully hard · fully soft", "{k:value.hard} · {k:value.soft}"),
                 ("<b>Smooth</b> (on/off): click, drag – radius in world units (1 mm–10 m), the same on every object", "{k:value.smooth}"),
                 ("Dissolve (shape stays) · remove (smooth again) · delete (straight bridge)",
                  "{k:edit.delete} · {k:edit.remove} · {k:edit.delete_points}"),
                 ("Round corners ([F]: round ↔ chamfer)", "{k:surface.bevel}"),
                 ("Width of the selected lines", "[Ctrl]+wheel"),
             ]) + \
    _section("Organize", "", [
        ("Copy · paste · duplicate · repeat", "{k:edit.copy} · {k:edit.paste} · {k:edit.duplicate} · {k:edit.duplicate_repeat}"),
        ("Copy into another scene or a second Mule window: paste over the Outliner (board elements with their images)",
         "{k:edit.copy} · {k:edit.paste}"),
        ("Selection to new object – surfaces whose lines all move go along", "{k:object.to_new_object}"),
        ("Merge several line objects (their surfaces then sit under the one)", "select objects, {k:object.to_new_object}"),
        ("Clean up: weld + merge · arrow: duplicates, More", "Cleanup at the top"),
    ]) + \
    _section("Groups", "As in Cinema 4D: a null collects objects in the Outliner and moves them along.", [
        ("Null from the selection", "{k:object.null}"),
        ("Ungroup (objects stay)", "{k:object.ungroup}"),
        ("Reparent: drag onto a null · back: onto a category", "Outliner"),
        ("Lines + selected surface/objects into a new group (at the lines' location)", "{k:object.to_new_object}"),
        ("Color of a null (applies below it down to the next colored null)", "right-click → Color"),
        ("Expand/collapse everything below", "[Shift]+click on the arrow"),
        ("Search · drag the name column wider", "field above the Outliner · header"),
        ("Binding level for the brief (null: everything below)", "“Brief” column in the Outliner"),
        ("Move only the null", "{k:edit.axis_mode}"),
    ]) + \
    _section("Symmetry and array", "Generators: you edit the original, mirror image and copies follow live "
             "(display only).", [
        ("Symmetry · array from the selection (without one: a new stroke inside; takes the selected null's position)", "Object menu"),
        ("On/off · mirror plane · kept side · mode, count, random", "Outliner, under the generator"),
        ("Stroke ends snap to the mirror plane", "magnet on"),
        ("Clicking a copy selects its generator", "Edit"),
        ("Path · up line (along line): select a line, take it", "Outliner"),
        ("Convert: real lines and surfaces (cut, welded)", "{k:object.convert}"),
    ])

SURFACES = _section("Build surfaces", "Surfaces come from lines and follow them; the lines on a surface "
                    "shape it.", [
                        ("Surface from selected lines", "{k:surface.fill}"),
                        ("Loft: smooth · straight · ring · force curve surface", "{k:surface.loft} · {k:surface.loft_straight} · {k:surface.loft_ring} · {k:surface.patch}"),
                        ("Split loft", "{k:surface.split_loft}"),
                        ("Line from border to border: network line, the surface passes exactly and smoothly through it", "automatic"),
                        ("Extrude (axis: [X] [Y] [Z] [N]) – a line at every point kinked 5°+, separate walls from 15°", "{k:surface.extrude}"),
                        ("Extrude a surface: it moves up", "surface mode, {k:surface.extrude}"),
                        ("Move a surface: all its lines and its paint move with it", "select the surface, gizmo"),
                    ]) + \
    _section("Appearance", "Surfaces occlude like real surfaces; their material is display only.", [
        ("Material", "dropdown in the Outliner"),
        ("Helper surface (frozen, only the gizmo moves it) · transparency · resolution", "arrow in front of the surface"),
        ("Material scale", "right-click on See-through"),
        ("Light: drawn or realistic (meshes), exposure", "right-click the light"),
        ("HDRI as light, optionally as background, rotate", "right-click the light → HDRI"),
        ("Color · reset", "Draw: {k:draw.colorize} · {k:draw.colorize_reset}"),
    ])

NOTES = _section("Notes", "Short headings in space – prompts for later. Always upright.", [
    ("New note: on a line or in empty space", "double-click"),
    ("Rename · rotate · delete", "{k:notes.rename} · {k:notes.rotate} · {k:notes.delete}"),
    ("Move ([Shift]: vertical)", "drag"),
    ("Another leader line: drag from the ring at the bottom left", "drag"),
    ("Size, rotate with camera, detach", "right-click"),
    ("Octopus: click an anchor point with an octopus (magenta with ring, on the selected note) – its arms appear (again: off)", "click"),
    ("Octopus: drag from the clicked anchor point onto parts of the same kind", "[Shift] + drag"),
    ("Octopus: add/remove a part in the viewport (note or anchor point selected)", "[Shift] + click"),
    ("Octopus: add the whole group (null) of the clicked part", "[Ctrl] + [Shift] + click"),
    ("Octopus: attach selected objects/lines to the anchor · remove arm · clear", "right-click · {k:notes.delete} on the ring"),
    ("Selected note: connected parts glow magenta · only those of one anchor ([Esc]: all)", "click an anchor point"),
    ("Parts hidden by surfaces are missing (Notes mode: faint, X-Ray: everything)", "–"),
]) + \
    _section("Note board", "Text and pictures for the note (Local) or the scene (Global), panel below the Outliner.", [
        ("Open large", "⤢"),
        ("Pin: the board stays visible in every mode (reference while drawing, painting, Edit)", "📌 · Window menu"),
        ("Insert view as a picture (at the note or on the board) · fly back", "camera · double-click the picture"),
        ("Paint: pen · eraser · off (color: dots at the top of the board)", "{k:board.pen} · {k:board.eraser} · [Esc] / ✎"),
        ("Brush width on the board (the same at every zoom; Ctrl+wheel on a picture/text when not painting: scale it)", "[Ctrl] + wheel / right-drag"),
        ("Width of the strokes on the board (selected, else all)", "[Ctrl] + [Shift] + wheel / right-drag"),
        ("Arrow from a label to a picture: the connection lights up briefly after you pause (selected stroke: permanently)", "pen"),
        ("Backdrop: frame with a title around the selection – move it by its tab (content moves along), a section in the brief", "{k:board.backdrop} · ▭"),
        ("Auto backdrops: frames around everything close together", "{k:board.auto_backdrops} · right-click ▭"),
        ("Straight line / circle / rectangle / arc: hold still at the stroke end", "hold"),
        ("Erase whole strokes", "[Ctrl]+[Shift] + eraser"),
        ("Paste picture/text (also a picture from the browser) · drag files in", "{k:board.paste} · drag & drop"),
        ("Selected items from board to board: copy · cut · paste (global ↔ local)",
         "{k:board.copy} · {k:board.cut} · {k:board.paste}"),
        ("Drag a video in (arrows and captions as with pictures): button/[Space] plays, drag the timeline · right-click: still", "drag & drop"),
        ("Scale picture/text (pictures always lie below the strokes)", "drag a corner · [Ctrl]+wheel"),
        ("Retake screenshots (missing ones, otherwise all; same camera and format, display as currently set)", "↻ (top of the board)"),
        ("Retake one screenshot (Shift: from the current view)", "↻ at the picture's top right"),
        ("Undo · redo (shared with the 3D view)", "{k:board.undo} · {k:board.redo}"),
        ("Zoom · pan", "wheel / [Alt]+[RMB] · [MMB]"),
    ])

TIMING = _section("Shots (prototype)", "Show what happens when, without animating: a drawing holds until the next one, cameras jump from position to position. Shot notes work like notes – with their own Shots panel (Local/Global).", [
    ("Create a flipbook layer (only in Shots; only paintable here)", "{k:view.new_plane}"),
    ("Move · rotate · scale a flipbook layer with all its drawings (gizmo; no mouse wheel) · gizmo off", "{k:shots.translate} {k:shots.rotate} {k:shots.scale} · [Esc]"),
    ("Frame · first/last · next/previous drawing", "{k:shots.prev_frame} {k:shots.next_frame} · {k:shots.first_frame} {k:shots.last_frame} · {k:shots.next_key} {k:shots.prev_key}"),
    ("Painting/erasing at a frame: in its drawing – if there is none, the one shown is copied (keep painting)", "pen / brush / eraser"),
    ("Empty drawing · delete drawing", "timeline"),
    ("Move a drawing (change timing) · delete it", "drag the diamond · right-click"),
    ("Onion skin (previous drawing 30 %, next one hinted) · play (every frame)", "{k:shots.onion} · {k:shots.play}"),
    ("Create a shot note (on a drawing: attached to it) · click it: its board in the Shots panel", "double-click · click"),
    ("Move a shot note · leader to more layers · delete", "drag · drag the ring · {k:notes.delete}"),
    ("Global shot note (for all shots)", "Shots panel → Global"),
    ("New camera from the view (its picture goes on the board)", "🎥 on the board / at the note"),
    ("Pick a camera · look through · leave", "click the symbol · double-click (symbol, picture) / 👁 · [Esc]"),
    ("Every position is a picture on the board, its settings below it: colour, name, frame, focal length", "bar under the picture"),
    ("Inside the camera: change position (no move) · new position from here (move, new picture)", "⟲ · ➜"),
    ("Focal length of the position (keeps the framing; [Alt]: plain zoom) · delete a position", "slider · delete the picture"),
    ("Frame of the position · symbol size · retake the picture", "right-click “from F…” · right-click the picture · ↻"),
    ("Export: cameras stepped or linear (brief and USD dialog), the brief gets a Shots part with pictures and boards", "{k:brief.export} · {k:file.export_usd}"),
])

VIEW = _section("Top right", "", [
    ("Show/hide notes", "notes button top right"),
    ("Drawing aids (off: raw result, without planes and helper surfaces)", "drawing aids icon"),
    ("See-through (X-Ray) – meshes with all layers; right-click: opacity", "button top right"),
    ("Add wireframe in see-through – all edges, opacity below it", "button top right"),
    ("Hide lines, color lines, paint, surfaces separately", "show/hide icon"),
    ("Imports with proxies: show the render or the proxy form (per import: right-click in the outliner)", "switch “Imports: Render | Proxy” at the top right"),
    ("Color view ↔ black and white · Color Compress", "button top right · Preferences → Viewport"),
    ("Look of the view: bright, dark or sky", "Look at the top right"),
    ("Resolution of all surfaces (viewport quality, as a number)", "View → Resolution of all surfaces"),
    ("Load Latest: changed imports and new live deliveries", "download button in Review · reload symbol in the outliner"),
    ("Pencil color (bright) and chalk color (dark)", "Preferences → Viewport"),
    ("Bottom of the viewport: active tool and switches", "–"),
    ("Interface language (Deutsch/English, applies after a restart)", "Preferences → Interface"),
    ("Preferences: interface, viewport, input, keymap, drawing, files, brief & AI, system – with search",
     "{k:app.preferences}"),
    ("Where Mule keeps data, preferences and backups – with sizes; removing Mule completely", "Help → Where Mule keeps its files …"),
]) + \
    _section("Light", "One sun, display only – lines, surfaces and imported meshes cast and receive shadows.", [
        ("Light on/off", "button below the axis gizmo"),
        ("Place the sun: sky disc at the bottom right", "button below it"),
        ("Light steps (3 … smooth; the fewer steps, the more small ripples are smoothed)", "right-click the light icon"),
        ("Atmosphere: haze by distance and height over everything in the view", "button below the sun button"),
        ("Atmosphere presets and sliders: visibility, haze height, start, strength, sun glow",
         "right-click the atmosphere icon"),
    ])

KEYS = KEYS_MARK  # made from the keymap (manual.keys_html), with the keys as bound now

TABS = (("Start", START), ("Draw", DRAW), ("Edit", EDIT), ("Surfaces", SURFACES), ("Notes", NOTES),
        ("Shots", TIMING), ("View", VIEW), ("Keys", KEYS))
