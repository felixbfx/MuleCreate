"""Live review, reading side: a process of its own that turns a delivered USD file into arrays for Mule (live.py).

Why a process: a delivery may be half written or broken (a crash of the USD library must not take Mule with it), reading
millions of triangles would make the view stutter, and USD keeps the files it has open locked on Windows – here only a
copy in the archive is ever held open, never the file an agent wants to overwrite.

Run as `python -m sketch_machine.live_loader` (packaged: Mule.exe --live-loader). One JSON object per line on stdin:
  {"do": "take", "src": delivered file, "versions": archive folder of the component, "out": folder for the arrays,
   "known": sha1 of the newest version or null}
  {"do": "load", "src": a file in the archive, "out": …}                (an older version, or a restart)
One JSON object per line on stdout: {"ok": true, "version": n, "file": …, "sha1": …, "triangles": n, "parts": [[prim
path, first triangle]], "notes": [what was left out], "up": "Y"/"Z", "meters": m} or {"ok": false, "why": "busy" |
"same" | "broken", "error": text}.

Arrays in "out" (.npy): vertices, faces, colors, edges (geometry.Geometry) and v0, e1, e2, lo, hi (selection.Triangles:
what a view ray needs, so the first click on a new part does not stall); with heavy point instancers also s_… (the
arrays of geometry.Scatter) and in the answer "scatter": [instancer paths], "instances": n. A file in which something
switches form (USD purpose "render" or "proxy" on meshes or point instancer prototypes) is read in both forms - the
proxy form may be empty (render meshes only vanish from the proxy view): the proxy form's arrays in "out"/proxy/,
in the answer "proxy": {"triangles", "parts", "notes", "scatter", "instances"} (live.py shows it as the proxy twin)."""
import hashlib
import json
import os
import re
import shutil
import sys

import numpy as np

ARGUMENT = "--live-loader"
DARKEST, BRIGHTEST = 0.3, 0.95  # black and white of a part on the screen
VERSION = re.compile(r"^v(\d{3,})\.usd[acz]?$", re.I)
ARRAYS = ("vertices", "faces", "colors", "edges", "v0", "e1", "e2", "lo", "hi")
SCATTER = ("s_vertices", "s_faces", "s_colors", "s_edges", "s_proto_vertices", "s_proto_faces", "s_proto_edges",
           "s_proto_part", "s_matrices", "s_proto")  # (geometry.SCATTER_ARRAYS; only if the file has scatter)
PROXY_DIR = "proxy"  # the proxy form of a file with proxies (USD purpose): its arrays in "out"/proxy/


class Busy(Exception):
    """The file is still being written."""


def versions(folder):
    """[(number, file)] of the archived versions of a component, oldest first."""
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return sorted((int(m.group(1)), os.path.join(folder, n)) for n in names for m in [VERSION.match(n)] if m)


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def load(path, purpose=None):
    """An archived part as a geometry block (opening a scene without the live review) - the same as live.arrays_to_net
    builds it from the loader's answer (to_geometry). purpose "proxy": its proxy form (the twin of a part with proxies)."""
    proxy = purpose == "proxy"  # (the proxy twin: only its form - the heavy render form is read for the render twin)
    forms, stamp = _read(path, rays=False, proxy=proxy, render=not proxy)
    a, info = forms.get("proxy") or forms["render"]
    geo = to_geometry(a, info)
    geo.stamp = stamp  # (what Load Latest compares for an approved part's copy)
    return geo


def to_geometry(arrays, info):
    """The arrays of a part (read: vertices … and with heavy point instancers s_…) and its information as the geometry
    block Mule shows: the scatter, and the prims of the part with their first triangle (live_parts)."""
    from . import geometry
    scatter = geometry.Scatter(*(arrays["s_" + k] for k in geometry.SCATTER_ARRAYS), parts=info["scatter"]) \
        if info.get("scatter") else None
    geo = geometry.Geometry(arrays["vertices"], arrays["faces"], arrays["colors"], arrays["edges"], scatter=scatter)
    geo.live_parts = ([p for p, _ in info["parts"]], np.array([k for _, k in info["parts"]], np.int64))
    return geo


def take(src, folder, known=None):
    """Copy a delivered file into the archive as the next version -> (number, file, sha1, stamp), or (None, None, sha1,
    stamp) if it is what the newest version already holds. A file that refers to others is flattened: every version stands alone."""
    os.makedirs(folder, exist_ok=True)
    ext = os.path.splitext(src)[1].lower()
    tmp = os.path.join(folder, "incoming" + ext)
    before = os.stat(src)
    try:
        shutil.copyfile(src, tmp)
    except PermissionError as exc:
        raise Busy(str(exc)) from exc
    after = os.stat(src)
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or os.path.getsize(tmp) != after.st_size:
        raise Busy("still being written")
    digest, stamp = sha1(tmp), [before.st_mtime_ns, before.st_size]
    if digest == known:
        os.remove(tmp)
        return None, None, digest, stamp
    old = versions(folder)
    number = old[-1][0] + 1 if old else 1
    target = os.path.join(folder, f"v{number:03d}{ext}")
    if ext != ".usdz" and _refers_to_others(tmp):
        target = os.path.join(folder, f"v{number:03d}.usdc")
        _flatten(src, target)
        os.remove(tmp)
    else:
        os.replace(tmp, target)
    return number, target, digest, stamp


def _refers_to_others(path):
    from pxr import Sdf
    layer = Sdf.Layer.OpenAsAnonymous(path)  # (anonymous: nothing of the file stays open)
    if layer is None:
        raise ValueError("the USD file could not be opened")
    return bool(layer.GetCompositionAssetDependencies())


def _flatten(src, target):
    from . import geometry
    stage = geometry.open_fresh(src)  # (layers it refers to may have changed since this process last read them)
    stage.Flatten().Export(target)


def read(path, rays=True):
    """(dict of arrays, information) of a USD file: all shown meshes in one block, in Mule's world (Y up, meters);
    heavy point instancers as scatter (arrays "s_…", geometry.Scatter) – what is shown is decided in geometry.instancer,
    the same as for an import. A file with proxies (USD purpose) also has its proxy form: information["proxy"] =
    (arrays, information) of it, else None."""
    forms, _stamp = _read(path, rays)
    out, info = forms["render"]
    return out, {**info, "proxy": forms.get("proxy")}


def _read(path, rays, proxy=True, render=True):
    """-> ({"render": (arrays, information)[, "proxy": (arrays, information)]}, stamp of what was read:
    geometry.open_stage). The proxy form only if something in the file switches form (geometry.proxy_items - possibly
    empty: render meshes only) and proxy is asked for; the
    render form if render is asked for - or if there is no proxy form to give instead."""
    from pxr import UsdGeom
    from . import geometry
    stage, frame, stamp = geometry.open_stage(path)
    forms = {}
    if render:
        forms["render"] = _form(*geometry.read_shown(stage, frame, geometry.shown_prims(stage), _mesh), rays)
    items = geometry.proxy_items(stage) if proxy else None
    if items is not None:  # (also empty: render meshes only - the proxy form shows nothing, geometry.forms_of)
        forms["proxy"] = _form(*geometry.read_shown_each(stage, frame, items, _mesh), rays, empty=True)
    if not forms:
        forms["render"] = _form(*geometry.read_shown(stage, frame, geometry.shown_prims(stage), _mesh), rays)
    for _out, info in forms.values():
        info.update(meters=float(frame[1]), up="Z" if UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.z else "Y")
    return forms, stamp


def _form(blocks, scattered, notes, rays, empty=False):
    """(arrays, information) of one form of a file from what geometry.read_shown gave. empty: a form without anything
    to show is allowed (the proxy form of render-only meshes)."""
    from . import geometry
    scatter = geometry.Scatter.join(scattered)
    if not blocks and scatter is None and not empty:
        raise ValueError("no visible meshes in the file")
    parts, first = [], 0
    for name, b in blocks:
        parts.append([name, first])
        first += len(b[1])
    if blocks:
        offset = np.cumsum([0] + [len(b[0]) for _n, b in blocks[:-1]])
        v = np.vstack([b[0] for _n, b in blocks]).astype(np.float32)
        f = np.vstack([b[1] + o for (_n, b), o in zip(blocks, offset)]).astype(np.int32)
        c = np.vstack([np.broadcast_to(b[2], np.shape(b[0])) for _n, b in blocks]).astype(np.float32)
        e = np.vstack([np.reshape(b[3], (-1, 2)) + o for (_n, b), o in zip(blocks, offset)]).astype(np.int32)
    else:
        v, f, c, e = np.zeros((0, 3), np.float32), np.zeros((0, 3), np.int32), np.zeros((0, 3), np.float32), \
            np.zeros((0, 2), np.int32)
    if not np.isfinite(v).all() or (scatter is not None and not np.isfinite(scatter.matrices).all()):
        raise ValueError("points that are not numbers (NaN or infinite)")
    out = {"vertices": v, "faces": f, "colors": c, "edges": e}
    if len(f) and (f.min() < 0 or f.max() >= len(v)):
        raise ValueError("faces that refer to points that do not exist")
    if rays:
        out.update(_for_rays(v, f) if len(f) else {k: np.zeros((0, 3), np.float32 if k in ("v0", "e1", "e2") else
                                                                np.float64) for k in ("v0", "e1", "e2", "lo", "hi")})
    if scatter is not None:
        out.update({"s_" + k: a for k, a in scatter.arrays().items()})
    info = {"triangles": len(f), "parts": parts, "notes": notes,
            "scatter": scatter.parts if scatter is not None else [],
            "instances": scatter.instance_count if scatter is not None else 0}
    return out, info


def for_the_eye(colors):
    """Colors of a USD file (linear light, often the dark mean of a texture, black where there is none) -> as Mule shows
    them: in screen values, dark ones brighter, so that the shading of the form stays readable. Hue and saturation stay."""
    c = np.clip(np.asarray(colors, np.float32), 0.0, 1.0)
    screen = np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)
    top = screen.max(axis=-1, keepdims=True)  # (+ 0.02: what is nearly black becomes gray)
    return ((screen + 0.02) / (top + 0.02) * (DARKEST + (BRIGHTEST - DARKEST) * top)).astype(np.float32)


def _mesh(prim, frame):
    """As geometry._mesh_arrays; without displayColor the plain color of its material (UsdPreviewSurface), if it has one."""
    from pxr import UsdGeom
    from . import geometry
    arrays = geometry._mesh_arrays(prim, frame)
    if arrays is None:
        return None
    primvar = UsdGeom.PrimvarsAPI(prim).FindPrimvarWithInheritance("displayColor")
    own = UsdGeom.PrimvarsAPI(prim).GetPrimvar("displayColor")
    if own and own.HasValue():
        return (*arrays[:2], for_the_eye(arrays[2]), arrays[3])
    color = None
    if primvar and primvar.HasValue():
        values = primvar.Get()
        color = np.asarray(values[0], np.float32) if values is not None and len(values) else None
    if color is None:
        color = _material_color(prim)
    if color is None:
        return arrays
    v, t, _c, e = arrays
    return v, t, np.broadcast_to(for_the_eye(color), v.shape), e


def _material_color(prim):
    """Plain diffuseColor of the material bound to the prim (or to its first face set) – None: textured or none."""
    from pxr import UsdGeom, UsdShade
    for p in [prim] + [s.GetPrim() for s in UsdGeom.Subset.GetAllGeomSubsets(UsdGeom.Imageable(prim))][:1]:
        material, _rel = UsdShade.MaterialBindingAPI(p).ComputeBoundMaterial()
        if not material:
            continue
        shader = material.ComputeSurfaceSource()[0]
        inp = shader.GetInput("diffuseColor") if shader else None
        if inp and not inp.HasConnectedSource() and inp.Get() is not None:
            return np.asarray(inp.Get(), np.float32)
    return None


def _for_rays(v, f):
    from .core import selection
    tri = selection.Triangles(v, f)
    return {k: np.asarray(getattr(tri, k), np.float32 if k in ("v0", "e1", "e2") else np.float64)
            for k in ("v0", "e1", "e2", "lo", "hi")}


def answer(job):
    stamp = None
    try:
        if job["do"] == "take":
            number, path, digest, stamp = take(job["src"], job["versions"], job.get("known"))
            if number is None:
                return {"ok": False, "why": "same", "sha1": digest, "stamp": stamp}
        else:
            path, digest = job["src"], job.get("sha1")
            hit = VERSION.match(os.path.basename(path))
            number = int(hit.group(1)) if hit else 0
        try:
            arrays, info = read(path)
        except Exception:
            if job["do"] == "take":  # what cannot be read is no version
                _drop(path)
            raise
        proxy = info.pop("proxy")
        _save(job["out"], arrays)
        if proxy is not None:  # (the proxy form: the same arrays one folder deeper)
            _save(os.path.join(job["out"], PROXY_DIR), proxy[0])
            info["proxy"] = {k: proxy[1][k] for k in ("triangles", "parts", "notes", "scatter", "instances")}
        elif os.path.isdir(os.path.join(job["out"], PROXY_DIR)):
            shutil.rmtree(os.path.join(job["out"], PROXY_DIR), ignore_errors=True)
        return {"ok": True, "version": number, "file": path, "sha1": digest, "stamp": stamp, **info}
    except Busy as exc:
        return {"ok": False, "why": "busy", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - whatever is wrong with the file is said, the process goes on
        text = [x.strip() for x in str(exc).splitlines() if sum(c.isalpha() for c in x) > 7]
        return {"ok": False, "why": "broken", "stamp": stamp, "error": (text[-1] if text else type(exc).__name__)[:300]}


def _save(folder, arrays):
    os.makedirs(folder, exist_ok=True)
    for k in ARRAYS + SCATTER:
        name = os.path.join(folder, k + ".npy")
        if k in arrays:
            np.save(name, np.ascontiguousarray(arrays[k]))
        elif os.path.exists(name):  # (scatter of an earlier version)
            os.remove(name)


def _drop(path):
    from . import geometry
    geometry._STAGES.pop(os.path.abspath(path), None)
    import gc
    gc.collect()  # (USD lets go of the file)
    try:
        os.remove(path)
    except OSError:
        os.replace(path, path + ".unreadable")


def serve():
    from . import geometry
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)  # (whatever a library prints does not land between the answers)
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        reply = answer(json.loads(line))
        geometry._STAGES.clear()
        out.write(json.dumps(reply) + "\n")
        out.flush()


if __name__ == "__main__":
    serve()
