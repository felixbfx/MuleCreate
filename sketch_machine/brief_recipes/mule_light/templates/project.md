# Project document – {{project_name}}
This is a Sketch Brief from Mule, a 3D sketching tool. **It is a prompt, not a finished spec.** What is sketched may be a thing, a creature, a place or a whole scene; "the object" means any of them. What is fixed between you and the artist is in `CONTRACT.md`. The notes and the scene are in `brief.md`{{#has_context}}; `context.md` holds the notes of later rounds (intent only, nothing in it is built in this round){{/has_context}}.
{{^live}}Work folder: `{{work_dir}}`. Everything the run writes goes there. Its `tools/` folder holds the measuring tools (`tools/README_FIRST.md` first). Its `live/` folder is for a Live Review in Mule: when the artist starts one, deliver the parts there and take the feedback from there (`live/README.md` first).{{/live}}{{#live}}Live from Mule (no export folder): `CONTRACT.md`, the work folder and its tools come with an export.{{/live}}

## Task (set by the artist on export)
{{#task_sentence}}
**In one sentence:** {{task_sentence}}
{{/task_sentence}}
{{^task_sentence}}
The artist set no task sentence on export. Work out the goal from the notes and propose it in your first message.
{{/task_sentence}}
{{#task_notes_quoted}}

**Artist's notes for this task** (they win over a note in the scene; point out any conflict):
{{task_notes_quoted}}
{{/task_notes_quoted}}

## Already settled with the artist
- If `brief.md` has a section "Clarified with the artist before export", it holds the artist's answers from a reading before export. They are the artist's words and apply now. Where one says "as proposed" and the proposal is not in this folder, propose the detail again in your first message.
- `clarified_history.md`, if there is one, only holds answers that were later replaced. Read it only to understand why something changed.
- **Your first message** still proposes the goal and the criteria of this round, your run brief goes to `plan.md` (commitment 1).

## How to read the brief
{{#cameras_set}}
- **Hero cameras:** {{#cameras}}{{name}} `{{image}}`{{^_last}}, {{/_last}}{{/cameras}}. The cameras are in `scene.usd` under `/sketch/cameras` and in `brief.json`. The `_ids.png` twins of the pictures are colour-ID maps of the parts; `tools/units_map.py` colours them by your division for the overview picture.
{{/cameras_set}}
{{#cameras_default}}
- **Hero cameras:** the artist set none; the brief has standard angles ({{#cameras}}`{{image}}`{{^_last}}, {{/_last}}{{/cameras}}). Propose hero cameras in your first message.
{{/cameras_default}}
- **Main states of motion:** from the rig and the notes; propose them in your first message (they set the state the criteria are judged in).
{{#approved_count}}
- **Approved look pictures:** {{approved_count}} in `image/approved/`, picked by the artist in the picture step before; `brief.md` lists them with their cameras. They are look targets (commitment 3): how it looks and is made, never position, size or outline. The other files in `image/` and `gen/` belong to that finished step: not approved, and no instructions for this one.
{{/approved_count}}
- **Look pictures and references** sit on the note boards with the artist's captions. Which of them are approved look targets (commitment 3) the notes and captions say; where they don't, ask.
- **Software:** {{#artist_tools_noted}}the project note in `brief.md` or the task notes say what the artist wants it built with. {{/artist_tools_noted}}where nothing names it, ask in your first message which programs are at hand and what each is for.
- **Delivered:** formats, where, which files are never overwritten – in `plan.md`; ask in your first message only what is open.
{{#round_map}}
{{#_first}}

**Parts the artist named or bound for this export:**

| Artist's word | Ids | How closely it binds |
|---|---|---|
{{/_first}}
| {{word}} | {{ids}}{{#group}} and everything in it{{/group}} | {{#binding}}{{binding}}{{/binding}}{{^binding}}by kind of mark (commitment 2){{/binding}} |
{{/round_map}}
{{#round_map}}
{{#_last}}

Binding words: fixed = keep exactly · authoritative = the form follows within the tolerance of commitment 2, construction is free · basis = only silhouette, covered area and placement hold · guide = character only.
{{#focus}}
- **Focus:** the artist selected these parts for this round ({{count}} ids in all, see "Focus – what to build" in `brief.md`); build only these, the rest is context.
{{/focus}}
{{/_last}}
{{/round_map}}

## Pictures to open before your first message
- the hero pictures `views/hero_*.png`{{#hero_count}} ({{hero_count}}){{/hero_count}} and the note anchors `views/note_N#_k.png`;
{{#boards}}
- the whole-board pictures `notes/board_*.png` ({{boards}}) and their section pictures `notes/board_*_<k>.png` ({{board_sections}}){{#has_context}}; the boards of `context.md` when you get to those parts{{/has_context}}.
{{/boards}}
{{#approved_count}}
- the approved look pictures `image/approved/` ({{approved_count}}), each next to the hero picture of its camera;
{{/approved_count}}
- Note in `plan.md` how many pictures you opened.
- **Captions:** a caption ("…") is the artist's word on what a picture stands for. It does not replace opening the picture.{{#uncaptioned}} {{uncaptioned}} reference picture(s) have no caption: propose one for each in your first message (what it stands for, what matters in it, the part ids).{{/uncaptioned}}
{{#videos}}
- **Videos** ({{videos}}): look at the overview sheets `videos/*_overview.jpg` and note in `plan.md` in one line per video what it shows. Ask in your first message which videos need a closer look before you cut frames.
{{/videos}}
- **With the Mule tools** (MCP server `sketch_machine`): store confirmed captions with `set_image_captions` and the confirmed first-round answers with `write_clarified`.
