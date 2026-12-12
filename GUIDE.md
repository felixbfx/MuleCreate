<img src="sketch_machine/assets/mule_icon.png" alt="Mule Create logo" width="72" align="right">

# Mule Create – Tester Guide (Alpha 2)

Mule Create is a program for sketching in 3D space with lines. You draw on planes that you set up in space, add
notes and reference pictures, and export a **Sketch Brief**: a folder with pictures and text from which an AI
(e.g. Claude Code or Codex) rebuilds the object in Houdini or Blender.

This is an early public alpha. There will be bugs – please report them (see below).

## Install and start

**Windows (recommended):** **[download `Mule_Windows.zip`](https://github.com/felixbfx/MuleCreate/releases/latest/download/Mule_Windows.zip)** (always the newest version; all versions:
[releases](https://github.com/felixbfx/MuleCreate/releases)), unzip it into a folder of its own and start `Mule\Mule.exe`.
No Python and no installation needed.

**Windows warning on first start:** the program is not signed yet, so Windows SmartScreen shows
“Windows protected your PC”. Click **“More info”**, then **“Run anyway”**. (On a German Windows:
„Weitere Informationen“ → „Trotzdem ausführen“.) If your company does not allow this, cancel and ask your IT.

**Linux / from source:** unzip `Mule_Source.zip`, then
- Linux: `./start.sh` (on first start it sets up its own Python 3.14 inside the folder with
  [uv](https://docs.astral.sh/uv/); this needs internet once),
- Windows: `start.bat` (the first start sets everything up itself, needs Python 3.14 and internet once), or by hand `py -3.14 -m venv .venv`, `.venv\Scripts\pip install -r requirements.txt`,
  `.venv\Scripts\python -m sketch_machine`.

Linux has hardly been tested so far.

Mule needs a graphics card with OpenGL 3.3. Traces outside its folder: settings in the registry
(`HKCU\Software\SketchMachine`), log, recordings and your own keyboard presets in `%APPDATA%\Mule` (on Linux in
the home folder).

**Language:** menu Edit → Preferences… → Interface → Language, then restart.

**Coming from Alpha 1?** Your scenes open directly; Mule converts them once while opening (a large scene takes
noticeably longer the first time). Save then asks for a new name and suggests `<name>_kern.mule` – the old file is
never overwritten. Alpha 1 cannot open scenes saved by Alpha 2, so keep the old files as long as you might go back.
More under "Known limits".

**Example scene:** [Example_Alpaca_Monowheel.zip](https://github.com/felixbfx/MuleCreate/releases/download/v0.99.255/Example_Alpaca_Monowheel.zip) – a finished project to look at: the sketch and
the model an AI built from it (USD, with and without cargo). Unzip, keep the folder together, open
`Alpaca_Monowheel.mule`. Free to use under CC BY 4.0 (credit: "Alpaca Monowheel by Felix Barthel (Mule Create)").

## The main workflows

The manual inside the program (**F1**) explains everything in more detail; every function and shortcut is in
`AI_HANDBOOK.md` – written for AI assistants: give it to your AI and ask your question.

**Drawing.** Draw on the active plane with the left mouse button. Camera: Alt (or Space) + left / middle / right
mouse button; the **mouse wheel zooms** to the cursor (moving the active plane with the wheel is an option under Preferences →
Input & Navigation; otherwise `[` `]` or Shift + wheel move it). Holding still at the end of a stroke makes a
straight line or a recognised shape (circle, rectangle …). **X / Y / Z** picks the side, ground or front plane, **Space + N**
creates a new plane from the camera view, **Q** draws freely without a plane. In **Edit** mode move, rotate and
scale (**T / R / E**). Undo: Ctrl + Z.

**Objects.** Every object is a unit of its own with one position. Lines connect only inside their object; the
objects you are not editing are the **backdrop**: you see them, you can draw on their surfaces, but nothing of
yours connects to them. A line drawn on a backdrop surface belongs to the object you are editing (the surface is
tinted red while you draw) and does not follow that surface. Paint is different: it always belongs to the surface
under the brush and moves with it. **Double-click** another object to edit it (also while drawing). Moving,
rotating and scaling a whole object or group only changes its position – scaling makes line widths, surfaces and
paint grow along. Ctrl + D on whole objects in the Outliner makes an **instance** (same geometry, own position);
Alt + C makes it independent. Right-click on the axis button: axis to the centre, to the bottom centre or to the
selection.

**Menus, settings and keys.** The menu bar is File · Edit · Object · View · Brief · Window · Help.
**Edit → Preferences…** (Ctrl + ,) has eight pages with a search over all of them; changes apply at once. Every
shortcut can be changed under Preferences → Keymap; your own presets are saved as small files and can be exported and
imported. Help → Keyboard Shortcuts … opens the same page.

**Notes and reference pictures.** In Notes mode attach notes to parts of the drawing. Every note has a note board:
drag in pictures and videos, write by hand or with the keyboard, draw arrows onto picture details, take
screenshots of the scene. Ticking “hero camera” on a screenshot turns it into a camera the AI will later look
through.

**Sketch Brief.** Brief → Export Sketch Brief: first the task in one sentence, then choose a folder. Mule puts
pictures, notes and a short contract for the AI there (`START_HERE.md` leads to it): the brief says what is built,
the AI proposes how and what this round should reach, and you confirm. This light brief is **Mule Default**. Open
that folder with your AI assistant (Claude Code, Codex, Gemini or another agent) and let it work from there. In the
first round the AI asks about whatever the notes leave open; the dialog shows how many such open points there are
(fold-out list). The earlier package with rules, roles and hooks is still there as "Mule Legacy" under Brief
recipe.

**Look pictures first, then 3D.** Export with the brief recipe **Mule Image** and work on the pictures; your picks go
into `image/approved/`. Then export again: under **Builds on** choose that brief, under **Brief recipe** choose Mule
Default. The brief changes its type in the same folder, your pictures stay and the new brief names the approved ones.
Start a new chat there. Without another recipe, **Builds on** is feedback for the running chat.

**Two ways to review.** Both start from the **Review** tab (far right, after Shots: ● and ⚡ in the left rail, the note
board under the Outliner) or the Brief menu. While one runs, a red button at the top shows it in every mode; **Send
Review** appears only for a Review Round.
The **marker pen** has colour dots in the rail and its width like the brush (Ctrl+wheel or Ctrl + right drag).
- **Review Round – the daily with your supervisor.** Walk through everything, talk it through, send it once. Your AI
  assistant turns it into notes, then the build goes on its own. For the first brief and for big changes that belong
  together.
- **Live Review – the live session.** Agents build, you watch. Every click and sentence goes to them at once, like a
  screenshot in the chat. For small corrections while it is built.

**Review Round.** Walk through the scene and talk your feedback, like in a review session.
- **Brief → Start Review Round** (or the Review button) starts the recording (Stop review or Send Review ends it). Mule
  records the microphone and remembers camera, cursor and selection (no video).
- During the review the **Mark** tool is on (button next to “Review”): every click in the view sets a marker at
  exactly that spot, a click on a picture on a board remembers that picture (“the tank should look like this”) –
  the AI then puts it on the note of that part. **Drag** to draw a stroke over a part instead, **right click** to paint
  on a picture of the view (like on a board; Enter adds it, Esc throws it away). Navigate with Alt or Space as
  always; **Ctrl + Z** removes the last marker. Button off: keep working normally, the recording goes on. Saying
  “here” or “there” while the cursor rests also counts as pointing.
- **Send Review** (button next to “Review”) stops the recording, writes the transcript and puts a sentence on the
  clipboard. Tell your AI assistant in the chat “the review is ready”: it creates draft notes in the open scene
  (dashed).
  Every draft shows your original sentence, **▶ Listen** plays the moment, **✓ Accept** turns it into a normal
  note. Nothing is saved until you save.
- The transcript needs Whisper (see below). Without Whisper the review is recorded but not transcribed.

**Live Review** (prototype). **Review → Live Review …**, choose a folder (suggestion: `<scene>_live` beside the scene,
keep using the same one for the project). A sentence for your agent is on the clipboard: paste it into its chat. The
agent delivers each part as a USD file into that folder; it appears in Mule within seconds. Click, drag or right click
on a part and talk, **Enter** sends it straight to the agent, one message per part. The Live panel lists the parts with
version and state, outlined in the colour of their state. If the scene has a brief, Mule uses the `live/` folder in its
work folder by itself (every brief export makes it). **Stop Live Review** stops listening; while messages are still
open Mule keeps loading what the agents deliver and ends by itself when all are answered. Every delivery pops up in
green in the view and stays on the right of the status bar. Starting it again on the same folder brings everything back.
**Load New Deliveries** (Brief menu or the Review tab) brings in what arrived meanwhile without starting a Live Review.
A scene without a live folder yet asks for it once and then remembers it; **Load From …** (or right click on the button)
picks another one. **Watch Live Folder** (the eye in the Review tab) keeps doing this while the scene is open, until
you switch it off – to watch the agents build without a review.

**AI connection (MCP).** While Mule is running it offers an MCP server on this computer:
`http://127.0.0.1:8770/mcp` (local only, no login). Through it the AI sees the open scene, can render pictures
from the hero cameras, take dictated notes, export the brief and work through reviews. **Brief → AI Assistant
Connection …** shows the address (with a copy button) and whether the server is on; switch it off or change the
port under Preferences → Brief & AI.

- **Claude Code:** create a file `.mcp.json` in your project folder:
  ```json
  {"mcpServers": {"sketch_machine": {"type": "http", "url": "http://127.0.0.1:8770/mcp"}}}
  ```
  or run once `claude mcp add --transport http sketch_machine http://127.0.0.1:8770/mcp`.
- **Codex:** in `~/.codex/config.toml` (or `.codex/config.toml` in the project):
  ```toml
  [mcp_servers.sketch_machine]
  url = "http://127.0.0.1:8770/mcp"
  ```
- Mule has to be open before the AI session starts. A second Mule does not start a second server.

## Whisper (optional, for review transcripts)

Speech recognition is not part of the package: it is large and runs in a Python of its own. Mule sets it up
itself: on your first review Mule asks (**Set Up …** / Later / Don't ask again), or at any time via the menu of the
Review button → **“Set Up Transcription …”**.

- This needs, once, a **Python 3.10–3.13** from [python.org](https://www.python.org/downloads/). In the installer
  tick **“Add python.exe to PATH”** at the bottom. If Mule finds no Python, the dialog explains this.
- Mule does the rest: its own environment in `%APPDATA%\Mule\whisper_venv`, faster-whisper (with an NVIDIA
  graphics card also the CUDA libraries) and the speech model `large-v3-turbo`. About **2–4 GB** of downloads in
  total, a few minutes depending on your internet.
- With an NVIDIA graphics card transcribing is fast, otherwise the processor does the work (much slower, but it
  runs in the background).

For advanced users: your own Python with faster-whisper works too. Mule finds it in `~/mcp/whisper_venv` or via
the environment variable `SM_WHISPER_PYTHON`.

## Updates

At most once a day, when it starts, Mule asks GitHub whether there is a newer version. If there is, a button appears at
the right end of the menu bar; it shows what is new and opens the download page. Mule installs nothing itself: unzip the
new package into a new folder and start it there – your scenes and preferences stay, the old folder can be deleted.

The request says nothing about you or your scenes (GitHub sees your internet address, as with any web page). Switch it
off under Edit → Preferences… → System → **Look for updates at startup**; Help → **Check for Updates …** asks by hand.

## A Mule project

**File → New Mule Project…** lays out a project folder: `01_references`, `02_recordings`, `03_assets`, `04_mule` (your
scenes), `05_built` (brief and work folder of each scene), `06_output`. Then it saves the open scene into `04_mule`.
From then on the Sketch Brief goes to `05_built/<project>_brief` and the Live Review uses
`05_built/work_<project>/live` without asking – one brief and work folder for all scenes of the project. It also works on a folder that already has content: only the missing folders are added.

## Where Mule keeps its files

Mule has no installer and writes nothing into its own program folder. Help → **Where Mule keeps its files …** shows
all of it on your machine, with sizes, and opens the data folder.

| What | Where (Windows) | Notes |
|---|---|---|
| The program | the folder you unzipped | delete it to remove Mule |
| Your data | `%APPDATA%\Mule` (`C:\Users\<you>\AppData\Roaming\Mule`) | kept across updates |
| – `recipes\` | | brief recipes you made or imported |
| – `keymaps\` | | your own keyboard presets (only the keys you changed) |
| – `Reviews\` | | spoken feedback |
| – `Aufnahmen\` | | click logs of the recorder, only when you switch it on |
| – `whisper_venv\` | | speech recognition, only when you set it up (2–4 GB) |
| – `bible\`, `mule.log` | | your copy of the workflow bible, log of the last start |
| Preferences | registry `HKEY_CURRENT_USER\Software\SketchMachine` | window, colours, language, pen pressure |
| Backups | `backups\` next to each saved scene; unsaved scenes in `Documents\Mule\backups` | |
| Briefs | where you export them, with `work_<name>` next to each | |

On macOS the data folder is `~/Library/Application Support/Mule`, on Linux `~/.local/share/Mule`; the settings are a
file there (the overview names it).

**Removing Mule completely:** delete the program folder and the data folder, and the settings with **Delete settings
…** in that overview. Your scenes, backups and briefs stay where you put them.

## Known limits

- **Scene files changed with Alpha 2.** `.mule` files are now binary. Scenes from Alpha 1 (and older) open
  directly and are converted once; saving writes a new file (suggested name `<name>_kern.mule`) and never
  overwrites the old one. Alpha 1 cannot open the new files. Automatic backups of old scenes are never cleaned up.
  Copy important scenes first: the format can still change between alpha versions.
- Only Windows is tested in the package. Linux runs from source and is hardly tested; macOS not at all.
- The program is not signed (SmartScreen warning, see above).
- Whisper is not in the package (see above). For the AI side you need your own AI assistant (Claude Code, Codex,
  Gemini or another agent) and its account.
- The interface and the manual (F1) exist in English and German (Edit → Preferences… → Interface → Language).
- Internally, package, settings, scene format and MCP server are still called “Sketch Machine”.
- **Speed with large scenes.** Measured on the developer's largest test scene (about 9,000 lines, 944 surfaces,
  one Windows machine that was busy with other work at the time): moving objects and groups, dragging points and
  edges, drawing a stroke and Ctrl + Z each take roughly 20–90 ms per step; switching between point, edge and
  surface mode about 130–150 ms; opening the saved scene 12–16 s. Rounding many corners at once (Ctrl + B) is still
  slow (about 120–250 ms per mouse movement). Opening an Alpha 1 scene the first time takes longer because it is
  converted. Other machines and other scenes were not measured.
- Videos on the note board play without sound.
- The MCP server has no password: it only listens on this computer (127.0.0.1), but any program running on this
  computer could read the open scene and write notes while Mule is open.

## Reporting problems

There is no built-in “Report a problem” function yet. Please open an issue on GitHub (see `CONTRIBUTING.md`) with:

1. what you did, what you expected and what happened,
2. the version (in the release name, e.g. “Mule Create Alpha 2 (v0.99.…)”; also under Help → About Mule),
3. the file `mule.log` from `%APPDATA%\Mule` (Windows: `Win + R`, type `%APPDATA%\Mule`),
4. if possible the scene (the `.mule` file; if it has videos, also the `videos/` folder next to it) and a screenshot.

Ideas, things that annoy you, and what worked well or badly with the AI are just as welcome as bug reports.

## License

Mule Create – Copyright (C) 2026 Felix Barthel. Free software under the GNU General Public License v3.0
(`LICENSE`). Third-party software in the package with its licenses: `THIRD_PARTY_NOTICES.md` and the folder
`licenses/` next to `Mule.exe`. The name “Mule Create” and the Mule logo are not covered by the license.
