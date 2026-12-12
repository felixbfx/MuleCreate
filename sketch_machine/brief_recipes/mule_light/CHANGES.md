# Changes – Mule Default (light brief)

## v1.2 (2026-12-10)
- **Commitment 1 in `CONTRACT.md` changed: short first message.** The run brief goes to `plan.md` in the work folder; the first message holds only what the artist decides – goal in 3–5 bullets, one line per criterion, questions with a proposed answer and a marked picture, readings that change the form, a coloured overview of the division, the frame in one line with time and budget always named (`FIRST_MESSAGE.md` shows the shape). The confirmation freezes `plan.md` as `plan_confirmed_RR.md` (RR = 00 for the first round, otherwise the review round number). Commitment 7 and "When the artist is away" now name `plan.md`.
- **A run that started under an earlier version** keeps its confirmed goal, criteria and run brief – nothing is confirmed again because of this update. Copy the current run brief into `plan.md` in the work folder (keep the old file) and from now on keep it there; send the next round's first message in the new short shape and freeze `plan.md` at its confirmation.
- **The first message comes within minutes** (commitment 1, `START_HERE.md`, `FIRST_MESSAGE.md`, `LESSONS.md`): it is a proposal, and the artist's answer is its check. Before it, read only what it needs (the contract, `FIRST_MESSAGE.md`, `project.md`, `brief.md`, `LESSONS.md`, the pictures `project.md` names for it), make its pictures, write `plan.md` and the message yourself and send it; the library, the other tools, further pictures, helpers and checks of the plan come after the answer. `project.md` now says "Pictures to open before your first message".
- `tools/units_map.py` in the work folder: colours the brief's colour-ID maps by the division (or marks single parts for a question), with a legend; parts in no piece show mid grey. `python tools/units_map.py --help` shows the usage.

## v1.1 (2026-12-05)
- The work folder has a `live/` folder for a Live Review in Mule (`live/README.md`, `live/mule_live.py`): when the artist starts one, the parts are delivered there and the feedback comes from there. `project.md` says so.

## v1.0 (2026-11-29)
- First version. The brief says what is built, not how: `CONTRACT.md` with seven commitments, `LESSONS.md` (short) and the library `lessons/`, `START_HERE.md`, one-line entry files for Claude Code (`CLAUDE.md`), Codex and other agents (`AGENTS.md`) and Gemini (`GEMINI.md`), the measuring tools in the work folder (`tools/README_FIRST.md` first). No hooks, roles or levels.
