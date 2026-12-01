"""topo_check.py - topology numbers of a subdivision cage (bmesh), headless.

    blender -b --factory-startup -P tools/subd_topology/topo_check.py -- <file.blend|.obj|.usd> [object names...]
        [--out review/topo/<name>]  [--hard 30]

Per object: faces by side count (quad %, triangles, n-gons), vertex valences, and every pole (interior vertex with
valence != 4, boundary vertex with valence != 3) with where it sits:
  - `bend`  : the largest dihedral angle (degrees) of the cage edges at the pole - how much the surface turns there;
  - `hops`  : edge steps to the nearest *hard* edge (dihedral above --hard, default 30 degrees: support-loop corners,
              groove edges, fillet turns) - the visible curvature of a hard-surface cage;
  - `tags`  : the face tags round it (hull, hatch, tower ... from subd_patterns).
A pole is OK when its valence is 3 or 5, bend <= 0.75 x --hard and hops >= 2 (it sits on a calm area, at least
two edges away from the edges that make the highlights; a coarse cage on a round hull turns 10-20 degrees per
edge anyway, which is not 'visible curvature'). A valence-3 vertex where three hard edges meet is a box corner and
is OK too: every subdivided box has one at each corner.. The verdict line is TOPO PASS / TOPO FAIL.
Also usable from Python: check(bm) -> dict.
"""
import json
import math
import os
import sys
from collections import Counter, deque


def _dihedral(e):
    if len(e.link_faces) != 2:
        return 0.0
    a, b = e.link_faces
    d = max(-1.0, min(1.0, a.normal.dot(b.normal)))
    return math.degrees(math.acos(d))


def check(bm, hard=30.0, tag_names=None, max_poles_listed=40):
    import bmesh  # noqa: F401
    bm.verts.ensure_lookup_table(); bm.edges.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    bm.normal_update()
    sides = Counter(len(f.verts) for f in bm.faces)
    nf = len(bm.faces)
    lay = bm.faces.layers.int.get("tag")
    dih = {e.index: _dihedral(e) for e in bm.edges}
    hard_verts = {v.index for e in bm.edges if dih[e.index] > hard for v in e.verts}
    # hop distance from every vertex to the nearest vertex on a hard edge (BFS over edges)
    dist = {i: 0 for i in hard_verts}
    q = deque(hard_verts)
    while q:
        i = q.popleft()
        for e in bm.verts[i].link_edges:
            j = e.other_vert(bm.verts[i]).index
            if j not in dist:
                dist[j] = dist[i] + 1
                q.append(j)
    val = Counter()
    poles = []
    for v in bm.verts:
        n = len(v.link_edges)
        boundary = v.is_boundary
        val[("b" if boundary else "") + str(n)] += 1
        regular = 3 if boundary else 4
        if n == regular or (boundary and n == 2):
            continue
        bend = max((dih[e.index] for e in v.link_edges), default=0.0)
        tags = sorted({(tag_names[f[lay]] if tag_names and lay else str(f[lay]) if lay else "")
                       for f in v.link_faces})
        hops = dist.get(v.index, 99)
        nhard = sum(1 for e in v.link_edges if dih[e.index] > hard)
        corner = (not boundary) and n == 3 and nhard == 3   # box corner: three held edges meet, as on any box
        ok = corner or ((n in (3, 5) if not boundary else n in (2, 4)) and bend <= 0.75 * hard and hops >= 2)
        poles.append({"v": v.index, "valence": n, "boundary": boundary, "bend": round(bend, 1), "hops": hops,
                      "tags": tags, "ok": ok, "box_corner": corner, "co": [round(c, 4) for c in v.co]})
    bad_faces = nf - sides.get(4, 0)
    nonmanifold = sum(1 for e in bm.edges if len(e.link_faces) > 2)
    res = {
        "verts": len(bm.verts), "faces": nf,
        "quad_pct": round(100.0 * sides.get(4, 0) / max(nf, 1), 2),
        "tris": sides.get(3, 0), "ngons": sum(c for k, c in sides.items() if k > 4),
        "nonmanifold_edges": nonmanifold,
        "valence": dict(sorted(val.items(), key=lambda kv: (kv[0].startswith("b"), int(kv[0].lstrip("b"))))),
        "poles": len(poles), "poles_by_valence": dict(Counter(p["valence"] for p in poles)),
        "poles_bad": sum(1 for p in poles if not p["ok"]),
        "hard_angle": hard,
        "pole_list": sorted(poles, key=lambda p: (p["ok"], -p["bend"]))[:max_poles_listed],
    }
    res["pass"] = bad_faces == 0 and nonmanifold == 0 and res["poles_bad"] == 0
    return res


def summary(name, r):
    pv = " ".join(f"v{k}:{c}" for k, c in sorted(r["poles_by_valence"].items()))
    line = (f"TOPO {'PASS' if r['pass'] else 'FAIL'} {name}: {r['faces']} faces, quads {r['quad_pct']}%, tris "
            f"{r['tris']}, ngons {r['ngons']}, poles {r['poles']} ({pv}), poles off-curvature "
            f"{r['poles'] - r['poles_bad']}/{r['poles']}")
    bad = [p for p in r["pole_list"] if not p["ok"]][:5]
    for p in bad:
        line += f"\n  pole v{p['v']} valence {p['valence']} bend {p['bend']} hops {p['hops']} tags {p['tags']}"
    return line


def _main(argv):
    import bpy
    import bmesh
    args = argv[argv.index("--") + 1:] if "--" in argv else []
    out, hard, names, src = None, 30.0, [], None
    it = iter(args)
    for a in it:
        if a == "--out":
            out = next(it)
        elif a == "--hard":
            hard = float(next(it))
        elif src is None:
            src = a
        else:
            names.append(a)
    if src:
        ext = os.path.splitext(src)[1].lower()
        if ext == ".blend":
            bpy.ops.wm.open_mainfile(filepath=src)
        elif ext == ".obj":
            bpy.ops.wm.obj_import(filepath=src)
        elif ext in (".usd", ".usda", ".usdc"):
            bpy.ops.wm.usd_import(filepath=src)
    obs = [o for o in bpy.data.objects if o.type == "MESH" and (not names or o.name in names)]
    allres = {}
    for o in obs:
        bm = bmesh.new(); bm.from_mesh(o.data)  # the cage: modifiers are not applied
        r = check(bm, hard)
        bm.free()
        allres[o.name] = r
        print(summary(o.name, r))
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
        with open(out + ".json", "w", encoding="utf-8") as fh:
            json.dump(allres, fh, indent=1)
        print("TOPO_JSON", out + ".json")


if __name__ == "__main__":
    _main(sys.argv)
