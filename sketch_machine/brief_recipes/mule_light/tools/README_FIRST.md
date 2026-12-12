# Read first: measuring tools

These tools come from Mule's earlier way of working. Their READMEs still refer to its rules, roles and files ("rule 7", "QC", "gate hook", `bauwissen.md` …). **None of that applies here**: what binds you is `CONTRACT.md` in the brief folder; keep your own notes instead. Use the tools as instruments:

| Tool | What it measures | Old mentions mean |
|---|---|---|
| `sketch_overlay/` | the artist's strokes drawn over your build, in the hero cameras and three orthographic views | rules 10/11 → `CONTRACT.md` commitments 2 and 5 |
| `subd_topology/` | coded subdivision cages for hard surfaces, with a `TOPO PASS` check and zebra renders as proof | rule 12 → commitment 4, a method the artist names |
| `units_map.py` | no measurement: colours the brief's colour-ID maps by your division (or marks single parts for a question) – the overview picture of the first message. `python tools/units_map.py --help` |
| `vis_map/` | how many pixels each piece covers in the cameras, i.e. where detail can be read at all | rule 7 → optional; use it if it helps you place detail |

- **Programs:** the READMEs write just `blender` or `hython`. Use the full path of the installed program where it is not on the PATH, and note in `plan.md` which versions you found.
- **Paths** in the READMEs are relative to the work folder, so run the commands from there.
- **Headless:** the tools run as separate background processes (`blender -b …`), not inside a live 3D session you control through MCP.
- `quiet.sh` (wraps chatty commands) needs bash. Skip it if you have none.
- **Scale:** if the build is not at the sketch's scale (the brief or the artist says so), set `brief_scale` in the tool configs to the same factor.
