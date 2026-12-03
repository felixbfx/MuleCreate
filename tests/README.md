# Tests

## Two levels

| Level | What | Duration | When | Command |
|---|---|---|---|---|
| 1 Core | data model and calculation without a window | seconds | after every change | `python tests/run.py --core` |
| 2 Operation | the real program in a real window, real mouse events | minutes | the affected area while working, everything before every commit to the shared core | `python tests/run.py [name part …]` |

Without arguments, both levels run, the fast ones first.

A test file belongs to level 1 if it carries the line `LEVEL = "core"`. Its tests get `h = None` and no window is
opened. Everything else is level 2.

Measurements on the large harbour scene (not in Git) are in `bench/` (`real_mouse.py`, `edit_measure.py`,
`transform_measure.py`, `core_compare.py`, `core_steps.py`).

## Results

`OK`, `FAIL`, `EXPECTED` (known problem, marked with `@expected_failure("reason")`), `FIXED`
(the known problem works again – remove the marker). A full run is green if it has no `FAIL`.

The tests never show a window (`tests/harness.py`: every window is marked "do not show" before it would appear), take no
focus and do not move the mouse pointer. The graphics card draws as usual; `H.pump` draws the pictures the viewports asked
for. `SM_VISIBLE=1` shows the windows – popup menus then appear on your screen.

Level 2 runs in real windows: if you work on the machine meanwhile, you occasionally get false alarms (focus). Recheck
them individually.

## Check modes

In every test the harness switches on check modes (`SM_FAST=1` turns them off for measurements):

| Check mode | checks |
|---|---|
| `model.CHECK` | after every undo step and every Undo/Redo the whole core scene: every id unique and below the next free one, every reference of the right kind (`Scene.check`, strict) |
| `Renderer.VERIFY_STROKES` | partial upload of the strokes and the remembered surface table against the full preparation |
| `DisplayListMixin.VERIFY_LISTS` | remembered stroke entries per line object against freshly assembled ones |

A check mode only catches what a test plays through. Every change to reconciliation, undo or display is therefore also
reviewed by a second, independent agent (this is how two gaps in the report book were found on 12 Nov. that all tests
had let through).

## Rules for new tests

- What can be checked without a window goes into level 1.
- Build the starting scene on the core: `tests/core_build.py` (line objects, lines, fill and curve surfaces, nulls,
  notes) for window tests, the core functions directly (`core/model.py`, e.g. `tests/test_core.quad`) for level 1,
  or load a file with `core/file.open_scene`. Read through the core (`core/read/`, `core_build.Ref`), not through
  fields a test happens to know. There is no old scene model any more (`scene.py` was deleted).
- Comparisons with the old program: what it did is recorded once in `tests/assets/*_alt.json` (with the starting
  scenes in core format, `tests/assets/*.mule`), recorded before the old model was deleted. Files of the old formats
  (versions 1–6) are opened only through the frozen reader `sketch_machine/legacy_1_6` (`core/file.open_scene`); it is
  never changed (`test_old_versions` checks it byte for byte). One real file per old version is in
  `tests/scenes_alt/`.
- Never check speed by the clock, but by the work counters (`sketch_machine/counters.py`, example
  `tests/test_messlatte.py`): times depend on the machine, counters do not.
- Never compare nets by point count or `np.allclose` without a shape check (the subdivision depends on curvature).
- Compare images only with a fixed texture offset (`surface.seed = 1.0`).

## Benchmark ("Messlatte")

`tests/test_messlatte.py` keeps in `BEKANNT` which counters still grow with the size of the scene. If a new one grows,
the test fails; if a known one stops growing, it fails too (remove the entry). The list is the work list of the
rebuild.
