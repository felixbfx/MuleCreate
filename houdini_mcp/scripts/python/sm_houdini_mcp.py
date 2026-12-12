"""Slim MCP server for Houdini: Claude/Astra work through Python (hou) and VEX instead of hundreds of single tools.
Runs in Houdini on http://127.0.0.1:PORT/mcp (local only, Streamable HTTP, answers as JSON) – same pattern as
sketch_machine/mcp_server.py. Every call runs in the main thread (hdefereval; in hython: serve()).

Start: automatically via the Houdini package (uiready.py), by hand: import sm_houdini_mcp; sm_houdini_mcp.start()
– without the UI, in hython: sm_houdini_mcp.serve()
Hooking up (.mcp.json): {"mcpServers": {"houdini_code": {"type": "http", "url": "http://127.0.0.1:8771/mcp"}}}"""
import base64
import contextlib
import io
import json
import os
import queue
import tempfile
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import hou

PORT = int(os.environ.get("SM_HOUDINI_MCP_PORT", "8771"))
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")  # newest first
TEXT_MAX = 4000      # longer answers go completely into a file, only the beginning in the chat
IMAGE_MAX = 1280
# below the client's time limit (Claude Code: 60 s), otherwise Houdini later writes into a closed connection
TIMEOUT = float(os.environ.get("SM_HOUDINI_MCP_TIMEOUT", "50"))
OUT_DIR = os.path.join(tempfile.gettempdir(), "houdini_code_mcp")

INSTRUCTIONS = """\
Houdini, driven by code. Work in Python (hou) and VEX – no node-by-node tool calls.
- run_python is the main tool: build, wire, set parameters, read rigs and networks, query geometry, all in one call.
  Several steps go in one call. Longer code goes into a module file in the project folder (import + importlib.reload).
- Geometry logic goes in VEX (attribwrangle) or a Python SOP – not in long chains of small nodes. Use native nodes
  where one node clearly does the job (file, merge, null, subdivide, polyextrude, boolean, sweep, copytopoints …).
- Keep networks readable for the artist, not as one lump of code: one wrangle / Python SOP per purpose, named by what
  it does (e.g. cable_path, bolt_pattern), a short comment header in the code, a network box per group of parts,
  an OUT null at the end. A dozen well-named nodes beat a hundred anonymous ones – and beat one 800-line wrangle.
- Layout: new nodes that nobody placed are arranged by the server after the call, without moving what was there. Check
  a network you built with the network tool (picture + overlaps) and arrange it yourself where it can read better.
- Before using a node you are not sure about, look it up with node_type (parameter names, menu tokens, inputs).
- Hard-surface polygon modelling belongs in Blender unless the artist says otherwise; Houdini is for procedural parts
  (cables, hoses, patterns, arrays, scattering), rigs, assembly and export.
- Look before changing: inspect (networks, rigs, HDAs) and geo (geometry) give compact summaries. Never move nodes
  the artist placed; never delete or overwrite the artist's nodes without asking.
- Check results with geo / problems and a screenshot, not by reading long dumps. Return small results: set `result`
  in run_python to what you need (counts, names, short dicts), never whole point lists.
- Every call is one undo step in Houdini."""

_S = {"type": "string"}
TOOLS = [
    {"name": "run_python",
     "description": "Run Python inside Houdini (hou, plus helpers inspect(path), geo(path), problems(path) returning "
                    "the same text as the tools). Variables persist between calls. Assign `result` to return a value "
                    "(JSON-serialisable, keep it small); print output is returned too. Long output is cut and saved "
                    "to a file whose path is named.",
     "inputSchema": {"type": "object", "properties": {"code": _S}, "required": ["code"],
                     "additionalProperties": False}},
    {"name": "inspect",
     "description": "A compact view of a node and its network: type, flags, inputs, parameters that differ from "
                    "default (incl. expressions and channel references), VEX/Python code of wrangles and Python SOPs, "
                    "spare/HDA parameters, children (to depth). Use it to understand rigs, subnets and HDAs.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "node path, e.g. /obj or /obj/glider/rig"},
         "depth": {"type": "integer", "description": "levels of children to list (default 1)"},
         "code": {"type": "boolean", "description": "include full wrangle/Python code (default: first 12 lines)"}},
         "required": ["path"], "additionalProperties": False}},
    {"name": "geo",
     "description": "Summary of a SOP node's geometry (cooks it): points, prims by type, bounding box, attributes "
                    "with class/type/size and value range, groups with counts, open/non-manifold edges if polygonal, "
                    "cook errors and warnings.",
     "inputSchema": {"type": "object", "properties": {"path": _S}, "required": ["path"], "additionalProperties": False}},
    {"name": "vex",
     "description": "Set the VEX code of an attribute wrangle (path exists) or create one (path = new node path inside "
                    "a SOP network; input = node to wire in, run_over = points/prims/vertices/detail/numbers). Cooks "
                    "and returns compile errors or the geometry summary.",
     "inputSchema": {"type": "object", "properties": {
         "path": _S, "code": _S, "input": _S,
         "run_over": {"type": "string", "enum": ["points", "prims", "vertices", "detail", "numbers"]},
         "display": {"type": "boolean", "description": "set display/render flag on it (default: only when created)"}},
         "required": ["path", "code"], "additionalProperties": False}},
    {"name": "network",
     "description": "Picture of a network as the artist sees it in the network editor (nodes with names, types, flags, "
                    "wires, network boxes, sticky notes; errors red) plus what is wrong with the layout: overlapping "
                    "nodes, wires that run upwards. Works without the UI.",
     "inputSchema": {"type": "object", "properties": {"path": _S}, "required": ["path"], "additionalProperties": False}},
    {"name": "node_type",
     "description": "Look up a node type before using it: inputs, outputs, parameters with label, default and menu tokens. "
                    "name = type name (copytopoints) or the path of a node; an unknown name returns similar ones. "
                    "search: only parameters whose name or label contains this.",
     "inputSchema": {"type": "object", "properties": {
         "name": _S, "search": _S,
         "category": {"type": "string", "description": "Sop (default), Object, Lop, Dop, Vop, Driver, Cop, Chop, Top …"}},
         "required": ["name"], "additionalProperties": False}},
    {"name": "wait",
     "description": "After a call that took longer than the time limit and kept running in Houdini: wait for it and get "
                    "its answer (call again while it is still running).",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "problems",
     "description": "All nodes with errors or warnings below a path (default /), with their messages.",
     "inputSchema": {"type": "object", "properties": {"path": _S}, "additionalProperties": False}},
    {"name": "screenshot",
     "description": "Picture of the Scene Viewer (needs the Houdini UI) at the current frame, as the artist sees it, "
                    "or through a camera node (the artist's view is restored afterwards). frame: optional frame.",
     "inputSchema": {"type": "object", "properties": {
         "camera": _S, "frame": {"type": "number"},
         "width": {"type": "integer"}, "height": {"type": "integer"}},
         "additionalProperties": False}},
    {"name": "save",
     "description": "Save the hip file (optionally under a new path). Returns the path.",
     "inputSchema": {"type": "object", "properties": {"path": _S}, "additionalProperties": False}},
]


# --- Hilfen ------------------------------------------------------------------------------------------------------

def _node(path):
    n = hou.node(path)
    if n is None:
        raise ValueError(f"no node at {path}")
    return n


def _cut(text, name):
    """Keep it short: up to TEXT_MAX characters, otherwise the beginning + a file with everything."""
    if len(text) <= TEXT_MAX:
        return text
    os.makedirs(OUT_DIR, exist_ok=True)
    f = os.path.join(OUT_DIR, f"{name}.txt")
    with open(f, "w", encoding="utf-8") as fh:
        fh.write(text)
    return text[:TEXT_MAX] + f"\n… cut at {TEXT_MAX} of {len(text)} characters – full text: {f}"


def _val(v):
    if isinstance(v, float):
        return round(v, 5)
    if isinstance(v, (tuple, list)):
        return [_val(x) for x in v]
    return v


def _parm_lines(node):
    out = []
    for p in node.parms():
        t = p.parmTemplate()
        if t.type() in (hou.parmTemplateType.Folder, hou.parmTemplateType.FolderSet, hou.parmTemplateType.Label,
                        hou.parmTemplateType.Separator, hou.parmTemplateType.Button):
            continue
        if p.name() in ("snippet", "python"):
            continue
        try:
            expr = p.expression()
            out.append(f"{p.name()} = `{expr}` → {_val(p.eval())}")
            continue
        except hou.OperationFailed:
            pass
        ref = p.getReferencedParm()
        if ref.path() != p.path():
            out.append(f"{p.name()} → ch({ref.path()})")
        elif not p.isAtDefault():
            try:
                v = p.evalAsString() if t.type() == hou.parmTemplateType.String else _val(p.eval())
            except hou.Error:
                v = p.unexpandedString()
            out.append(f"{p.name()} = {v}")
    return out


def _code_of(node):
    for name in ("snippet", "python", "code"):
        p = node.parm(name)
        if p is not None and p.parmTemplate().type() == hou.parmTemplateType.String and p.unexpandedString().strip():
            return name, p.unexpandedString()
    return None, None


def _flags(node):
    f = []
    for name, test in (("display", "isDisplayFlagSet"), ("render", "isRenderFlagSet"), ("bypass", "isBypassed"),
                       ("template", "isTemplateFlagSet")):
        fn = getattr(node, test, None)
        if fn is not None:
            with contextlib.suppress(hou.Error):
                if fn():
                    f.append(name)
    return f


def inspect(path="/obj", depth=1, code=False):
    node = _node(path)
    lines = []

    def head(n, ind):
        bits = [f"{ind}{n.path() if ind == '' else n.name()}  [{n.type().nameWithCategory()}]"]
        fl = _flags(n)
        if fl:
            bits.append("{" + ",".join(fl) + "}")
        ins = [i.name() if i else "-" for i in n.inputs()]
        if any(i != "-" for i in ins):
            bits.append("← " + ", ".join(ins))
        if n.comment():
            bits.append(f"# {n.comment()}")
        with contextlib.suppress(hou.Error):
            if n.errors():
                bits.append("ERROR: " + "; ".join(n.errors())[:200])
        return "  ".join(bits)

    def body(n, ind, full):
        for pl in _parm_lines(n)[:40 if full else 12]:
            lines.append(f"{ind}  · {pl}")
        name, src = _code_of(n)
        if src:
            src_lines = src.splitlines()
            show = src_lines if (code or full and len(src_lines) <= 12) else src_lines[:12]
            lines.append(f"{ind}  {name} ({len(src_lines)} lines):")
            lines.extend(f"{ind}  | {l}" for l in show)
            if len(show) < len(src_lines):
                lines.append(f"{ind}  | … {len(src_lines) - len(show)} more (code=true)")

    def walk(n, d, ind):
        kids = n.children()
        if not kids:
            return
        if d <= 0:
            lines.append(f"{ind}  ({len(kids)} children)")
            return
        for k in kids:
            lines.append(head(k, ind + "  "))
            if d == 1 or not k.children():
                body(k, ind + "  ", False)
            walk(k, d - 1, ind + "  ")

    lines.append(head(node, ""))
    defn = node.type().definition()
    if defn is not None and not os.path.basename(defn.libraryFilePath()).startswith("OPlib"):  # own HDAs only
        lines.append(f"  HDA {defn.nodeTypeName()} from {defn.libraryFilePath()}")
    body(node, "", True)
    with contextlib.suppress(hou.Error):
        sp = [p.name() for p in node.spareParms()]
        if sp:
            lines.append("  spare parms: " + ", ".join(sp))
    walk(node, max(0, int(depth)), "")
    return "\n".join(lines)


def geo(path):
    node = _node(path)
    if not isinstance(node, hou.SopNode):
        raise ValueError(f"{path} is not a SOP node")
    node.cook(force=False)
    g = node.geometry()
    lines = [f"{path}: {len(g.points())} points, {len(g.prims())} prims, {g.intrinsicValue('vertexcount')} vertices"]
    kinds = {}
    for p in g.iterPrims():
        kinds[p.type().name()] = kinds.get(p.type().name(), 0) + 1
    if kinds:
        lines.append("prims: " + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items())))
    bb = g.boundingBox()
    lines.append(f"bbox: min {_val(tuple(bb.minvec()))} max {_val(tuple(bb.maxvec()))} size {_val(tuple(bb.sizevec()))}")
    for cls, attrs in (("point", g.pointAttribs()), ("prim", g.primAttribs()), ("vertex", g.vertexAttribs()),
                       ("detail", g.globalAttribs())):
        for a in attrs:
            desc = f"{cls} {a.name()} {a.dataType().name().lower()}[{a.size()}]"
            if cls == "detail":
                with contextlib.suppress(Exception):
                    v = g.attribValue(a)
                    desc += f" = {str(_val(v))[:80]}"
            elif a.dataType() in (hou.attribData.Float, hou.attribData.Int) and a.size() == 1:
                with contextlib.suppress(Exception):
                    kind = "Float" if a.dataType() == hou.attribData.Float else "Int"
                    vals = getattr(g, f"{cls}{kind}AttribValues")(a.name())
                    if vals:
                        desc += f" {_val(min(vals))}…{_val(max(vals))}"
            lines.append("attr " + desc)
    for cls, groups in (("point", g.pointGroups()), ("prim", g.primGroups()), ("edge", g.edgeGroups())):
        for gr in groups:
            n = len(gr.points()) if cls == "point" else len(gr.prims()) if cls == "prim" else len(gr.edges())
            lines.append(f"group {cls} {gr.name()}: {n}")
    if kinds.get("Poly") and len(g.prims()) < 500000:
        edges = {}
        for p in g.iterPrims():
            pts = [v.point().number() for v in p.vertices()]
            for a, b in zip(pts, pts[1:] + pts[:1]):
                k = (a, b) if a < b else (b, a)
                edges[k] = edges.get(k, 0) + 1
        open_e = sum(1 for c in edges.values() if c == 1)
        nonman = sum(1 for c in edges.values() if c > 2)
        lines.append(f"edges: {len(edges)}, open {open_e}, non-manifold {nonman}")
    for kind, msgs in (("error", node.errors()), ("warning", node.warnings())):
        for m in msgs:
            lines.append(f"{kind}: {m}")
    return "\n".join(lines)


def problems(path="/"):
    out = []
    for n in _node(path).allSubChildren():
        with contextlib.suppress(hou.Error):
            for kind, msgs in (("ERROR", n.errors()), ("warning", n.warnings())):
                for m in msgs:
                    out.append(f"{kind} {n.path()}: {m.strip()[:300]}")
    return "\n".join(out) or f"no errors or warnings below {path}"


# --- Layout -----------------------------------------------------------------------------------------------------

def _box(item):
    """(x0, y0, x1, y1) of a network item. A node's name stands to the right of it and needs its room."""
    p, s = item.position(), item.size()
    name = 0.13 * len(item.name()) if isinstance(item, hou.Node) else 0.0
    return p[0], p[1], p[0] + s[0] + name, p[1] + s[1]


def _hit(a, b, gap=0.0):
    return a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap


def _newest():
    """(scene file, highest session id): nodes with a higher one are newer."""
    return hou.hipFile.path(), max((n.sessionId() for n in hou.root().allSubChildren(recurse_in_locked_nodes=False)),
                                   default=0)


def _place_new(before):
    """Arrange the nodes made since _newest() that still lie at the origin, as nobody placed them: among themselves like
    the L key, then as a block below what feeds them, otherwise beside the network. Nothing that was there moves.
    -> how many. Placing is cosmetic: it never makes a call fail."""
    if hou.hipFile.path() != before[0]:
        return 0  # (another scene was opened: its nodes are the artist's)
    fresh = {}
    for n in hou.root().allSubChildren(recurse_in_locked_nodes=False):
        if n.sessionId() > before[1] and tuple(n.position()) == (0.0, 0.0) and n.parent().path() != "/":
            fresh.setdefault(n.parent().path(), []).append(n)
    done = 0
    for path, nodes in fresh.items():
        with contextlib.suppress(hou.Error):
            parent = hou.node(path)
            ids = {n.sessionId() for n in nodes}
            others = [i for i in parent.allItems() if not (isinstance(i, hou.Node) and i.sessionId() in ids)
                      and not isinstance(i, hou.SubnetIndirectInput)]
            if len(nodes) == 1 and not others:
                continue
            if len(nodes) > 1:
                parent.layoutChildren(items=nodes)
            done += len(nodes)
            if not others:
                continue
            boxes, old = [_box(n) for n in nodes], [_box(i) for i in others]
            x0, y1 = min(b[0] for b in boxes), max(b[3] for b in boxes)
            feeds = [(n, s) for n in nodes for s in n.inputs() if s is not None and s.sessionId() not in ids]
            if feeds:
                n, s = feeds[0]
                dx = s.position()[0] - n.position()[0]
                dy = min(s.position()[1] for _n, s in feeds) - 1.0 - y1
            else:
                dx, dy = max(b[2] for b in old) + 1.5 - x0, max(b[3] for b in old) - y1
            for _try in range(200):  # (to the right until nothing lies in the way)
                moved = [(b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy) for b in boxes]
                if not any(_hit(m, o, 0.2) for m in moved for o in old):
                    break
                dx += 1.0
            for n in nodes:
                n.move((dx, dy))
    return done


def layout_problems(path):
    """Overlapping nodes and wires that run upwards in a network, as text."""
    nodes = _node(path).children()
    boxes = [(n, n.position(), n.size()) for n in nodes]
    over, up = [], []
    for i, (a, p, s) in enumerate(boxes):
        for b, q, t in boxes[i + 1:]:
            if _hit((p[0], p[1], p[0] + s[0], p[1] + s[1]), (q[0], q[1], q[0] + t[0], q[1] + t[1])):
                over.append(f"{a.name()} / {b.name()}")
        up += [f"{src.name()} → {a.name()}" for src in a.inputs() if src is not None and src.parent() == a.parent()
               and src.position()[1] <= p[1]]
    show = lambda what, xs: [f"{what}: {len(xs)} (" + ", ".join(xs[:12]) + (" …" if len(xs) > 12 else "") + ")"] if xs else []
    lines = show("overlapping nodes", over) + show("wires running upwards", up)
    return f"{path}: {len(nodes)} nodes; " + ("; ".join(lines) or "no overlaps, all wires run downwards")


def _qt_app():
    """hython: drawing text needs an application. A full QApplication: with a plain QGuiApplication the OpenGL ROP
    crashes Houdini."""
    from PySide6.QtWidgets import QApplication
    if QApplication.instance() is None:
        _qt_app.app = QApplication(["hython"])


def network_image(path, out):
    """Draw a network to a PNG file - from positions, wires and colors, so it also works without the UI."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
    net = _node(path)
    items = [i for i in net.allItems() if not isinstance(i, hou.SubnetIndirectInput)]
    if not items:
        raise ValueError(f"{path} is empty")
    _qt_app()
    boxes = [_box(i) for i in items]
    x0, y0 = min(b[0] for b in boxes) - 0.5, min(b[1] for b in boxes) - 0.5
    x1, y1 = max(b[2] for b in boxes) + 1.0, max(b[3] for b in boxes) + 0.5
    k = min(60.0, (IMAGE_MAX * 1.5) / max(x1 - x0, y1 - y0))
    img = QImage(max(320, int((x1 - x0) * k)), max(120, int((y1 - y0) * k)), QImage.Format_RGB888)
    img.fill(QColor(58, 58, 58))
    at = lambda x, y: QPointF((x - x0) * k, (y1 - y) * k)
    color = lambda c: QColor.fromRgbF(*(min(1.0, max(0.0, v)) for v in c.rgb()))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    font = QFont("Arial")
    font.setPixelSize(max(8, int(0.26 * k)))
    p.setFont(font)
    for i in items:  # boxes and notes lie behind
        if isinstance(i, (hou.NetworkBox, hou.StickyNote)):
            pos, s = i.position(), i.size()
            rect = QRectF(at(pos[0], pos[1] + s[1]), at(pos[0] + s[0], pos[1]))
            c = color(i.color())
            c.setAlpha(70 if isinstance(i, hou.NetworkBox) else 200)
            p.fillRect(rect, c)
            p.setPen(QColor(230, 230, 230) if isinstance(i, hou.NetworkBox) else QColor(20, 20, 20))
            p.drawText(rect.adjusted(4, 2, -4, -2), Qt.TextWordWrap,
                       i.comment() if isinstance(i, hou.NetworkBox) else i.text())
    nodes = [i for i in items if isinstance(i, hou.Node)]
    p.setPen(QPen(QColor(190, 190, 190), max(1.0, 0.03 * k)))
    for n in nodes:
        for c in n.inputConnections():
            src = c.inputItem()
            if src is None or src.parent() != net or isinstance(src, hou.SubnetIndirectInput):
                continue
            a, b = src.position() + hou.Vector2(src.size()[0] / 2, 0), n.position() + hou.Vector2(
                n.size()[0] * (c.inputIndex() + 1) / (len(n.inputs()) + 1), n.size()[1])
            way = QPainterPath(at(*a))
            bend = max(0.3, abs(a[1] - b[1]) / 2)
            way.cubicTo(at(a[0], a[1] - bend), at(b[0], b[1] + bend), at(*b))
            p.drawPath(way)
    for n in nodes:
        pos, s = n.position(), n.size()
        rect = QRectF(at(pos[0], pos[1] + s[1]), at(pos[0] + s[0], pos[1]))
        bad = False
        with contextlib.suppress(hou.Error):
            bad = bool(n.errors())
        p.setPen(QPen(QColor(255, 60, 60) if bad else QColor(20, 20, 20), 3 if bad else 1))
        p.setBrush(color(n.color()))
        p.drawRoundedRect(rect, 4, 4)
        if "display" in _flags(n):
            p.fillRect(QRectF(rect.right() - 0.12 * k, rect.top(), 0.12 * k, rect.height()), QColor(60, 140, 255))
        p.setPen(QColor(255, 120, 120) if bad else QColor(235, 235, 235))
        p.drawText(QPointF(rect.right() + 4, rect.center().y() + 0.09 * k), n.name())
    p.end()
    img.save(out)
    return img


def node_type(name, search=None, category="Sop"):
    """Inputs, outputs and parameters of a node type (or of the type of a node, by its path) as text."""
    if name.startswith("/"):
        t = _node(name).type()
    else:
        cats = {k.lower(): v for k, v in hou.nodeTypeCategories().items()}
        cat = cats.get(category.lower())
        if cat is None:
            raise ValueError(f"no category {category} – there are: " + ", ".join(sorted(hou.nodeTypeCategories())))
        # (without a version: the one createNode takes)
        t = (hou.preferredNodeType(f"{cat.name()}/{name}") if "::" not in name else None) or hou.nodeType(cat, name)
        if t is None:
            import difflib
            types = {k: v.description() for k, v in cat.nodeTypes().items()}
            low = name.lower().replace("_", "").replace(" ", "")
            like = [k for k, d in types.items() if low in k.lower() or low in d.lower().replace(" ", "")]
            like += [k for k in difflib.get_close_matches(name, types, 12, 0.6) if k not in like]
            return f"no {cat.name()} node type {name}" + (" – similar: " + ", ".join(
                f"{k} ({types[k]})" for k in like[:20]) if like else "")
    lines = [f"{t.nameWithCategory()} – {t.description()}; inputs {t.minNumInputs()}–{t.maxNumInputs()}, "
             f"outputs {t.maxNumOutputs()}"]

    def walk(templates, folder):
        for p in templates:
            if isinstance(p, hou.FolderParmTemplate):
                walk(p.parmTemplates(), f"{folder} / {p.label()}".strip(" /"))
                continue
            if p.type() in (hou.parmTemplateType.Label, hou.parmTemplateType.Separator, hou.parmTemplateType.FolderSet):
                continue
            if search and search.lower() not in p.name().lower() and search.lower() not in p.label().lower():
                continue
            size = p.numComponents()
            text = f"{p.name()}{'[%d]' % size if size > 1 else ''} {p.type().name().lower()} “{p.label()}”"
            with contextlib.suppress(AttributeError):
                d = p.defaultValue()
                text += f" = {_val(d[0] if isinstance(d, tuple) and len(d) == 1 else d)}"
            with contextlib.suppress(AttributeError):
                items = p.menuItems()
                if items:
                    text += " | " + ", ".join(f"{a} ({b})" if a != b else a for a, b in zip(items, p.menuLabels()))
            lines.append(text + (f"   [{folder}]" if folder else ""))
    walk(t.parmTemplateGroup().parmTemplates(), "")
    return "\n".join(lines)


# --- Tools (run in the main thread) ----------------------------------------------------------------------------

class Tools:
    def __init__(self):
        self.ns = {"hou": hou, "inspect": inspect, "geo": geo, "problems": problems, "node_type": node_type,
                   "layout_problems": layout_problems}

    def run_python(self, code):
        self.ns.pop("result", None)
        before = _newest()
        buf = io.StringIO()
        err = None
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf), hou.undos.group("MCP run_python"):
            try:
                exec(compile(code, "<mcp>", "exec"), self.ns)
            except Exception as exc:
                err = traceback.format_exc(limit=6)
                if "Invalid menu item" in err or "Invalid node type name" in err or \
                        isinstance(exc, AttributeError) and "'NoneType'" in err:
                    err += "Hint: node_type(name or node path) lists type names, parameter names and menu tokens."
            with contextlib.suppress(Exception):
                _place_new(before)
        parts = []
        if buf.getvalue().strip():
            parts.append("output:\n" + buf.getvalue().rstrip())
        if "result" in self.ns:
            try:
                parts.append("result: " + json.dumps(self.ns["result"], ensure_ascii=False, default=str))
            except Exception:
                parts.append("result: " + repr(self.ns["result"]))
        if err:
            parts.append("ERROR:\n" + err.rstrip())
        text = _cut("\n".join(parts) or "ok (no output)", "run_python")
        return [{"type": "text", "text": text}], bool(err)

    def inspect(self, path, depth=1, code=False):
        return [{"type": "text", "text": _cut(inspect(path, depth, code), "inspect")}], False

    def geo(self, path):
        return [{"type": "text", "text": _cut(geo(path), "geo")}], False

    def network(self, path):
        os.makedirs(OUT_DIR, exist_ok=True)
        out = os.path.join(OUT_DIR, "network.png").replace("\\", "/")
        network_image(path, out)
        with open(out, "rb") as f:
            data = base64.standard_b64encode(f.read()).decode("ascii")
        return [{"type": "image", "mimeType": "image/png", "data": data},
                {"type": "text", "text": layout_problems(path)}], False

    def node_type(self, name, search=None, category="Sop"):
        return [{"type": "text", "text": _cut(node_type(name, search, category), "node_type")}], False

    def wait(self):
        raise RuntimeError("nothing is running")  # (answered in Server.handle, not in the main thread)

    def problems(self, path="/"):
        return [{"type": "text", "text": _cut(problems(path), "problems")}], False

    def vex(self, path, code, input=None, run_over=None, display=None):
        node = hou.node(path)
        created = node is None
        before = _newest()
        with hou.undos.group("MCP vex"):
            if created:
                parent_path, name = path.rstrip("/").rsplit("/", 1)
                parent = _node(parent_path or "/")
                node = parent.createNode("attribwrangle", name)
                if input:
                    node.setInput(0, _node(input))
                _place_new(before)
            if node.parm("snippet") is None:
                raise ValueError(f"{path} has no VEX snippet (not a wrangle)")
            node.parm("snippet").set(code)
            if run_over:
                node.parm("class").set({"detail": 0, "prims": 1, "points": 2, "vertices": 3, "numbers": 4}[run_over])
            if display or (display is None and created):
                node.setDisplayFlag(True)
                node.setRenderFlag(True)
        try:
            node.cook(force=True)
        except hou.OperationFailed:
            pass
        if node.errors():
            return [{"type": "text", "text": "VEX errors:\n" + "\n".join(node.errors())}], True
        return [{"type": "text", "text": ("created " if created else "updated ") + _cut(geo(node.path()), "vex")}], False

    def screenshot(self, camera=None, frame=None, width=None, height=None):
        if not hou.isUIAvailable():
            raise RuntimeError("screenshot needs the Houdini UI (not hython)")
        viewers = [t for t in hou.ui.paneTabs() if t.type() == hou.paneTabType.SceneViewer]
        if not viewers:
            raise RuntimeError("no Scene Viewer open")
        sv = next((t for t in viewers if t.isCurrentTab()), viewers[0])
        vp = sv.curViewport()
        old_cam, old_view = vp.camera(), vp.defaultCamera().stash()
        # the flipbook silently renders nothing if the Scene Viewer is behind another tab
        front = None if sv.isCurrentTab() else next((t for t in sv.pane().tabs() if t.isCurrentTab()), None)
        os.makedirs(OUT_DIR, exist_ok=True)
        out = os.path.join(OUT_DIR, "screenshot.png").replace("\\", "/")
        if os.path.exists(out):
            os.remove(out)  # otherwise a silent failure would return the old image
        f = hou.frame() if frame is None else float(frame)
        try:
            if front is not None:
                sv.setIsCurrentTab()
            if camera:
                vp.setCamera(_node(camera))
            s = sv.flipbookSettings().stash()
            s.frameRange((f, f))
            s.output(out)
            s.outputToMPlay(False)
            if width and height:
                s.useResolution(True)
                s.resolution((int(width), int(height)))
            sv.flipbook(vp, s)
        finally:
            if camera:
                if old_cam is not None:
                    vp.setCamera(old_cam)
                else:
                    vp.useDefaultCamera()
                    vp.setDefaultCamera(old_view)
            if front is not None:
                front.setIsCurrentTab()
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
        from PySide6.QtGui import QImage
        img = QImage(out)
        if img.isNull():
            raise RuntimeError(f"flipbook wrote no image ({out})")
        if max(img.width(), img.height()) > IMAGE_MAX:
            img = img.scaled(IMAGE_MAX, IMAGE_MAX, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        return [{"type": "image", "mimeType": "image/png",
                 "data": base64.standard_b64encode(bytes(data)).decode("ascii")},
                {"type": "text", "text": f"frame {f}, saved {out}"}], False

    def save(self, path=None):
        if path:
            hou.hipFile.save(path.replace("\\", "/"))
        else:
            hou.hipFile.save()
        return [{"type": "text", "text": hou.hipFile.path()}], False


# --- Main thread --------------------------------------------------------------------------------------------------

_jobs = queue.Queue()  # hython: what serve() runs in the main thread
_late = []  # calls that went over the time limit: [(result box, finished)] - their answer is fetched with the tool wait


def _in_main(fn):
    """Run fn in the main thread, with a time limit (UI: hdefereval; hython: the loop of serve()). Drawing from
    another thread crashes Houdini."""
    if hou.isUIAvailable():
        import hdefereval
        later = hdefereval.executeDeferred
    else:
        later = _jobs.put
    box, done = {}, threading.Event()

    def job():
        try:
            box["result"] = fn()
        except Exception as exc:
            box["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            done.set()

    later(job)
    return _answer(box, done)


def _answer(box, done):
    if not done.wait(TIMEOUT):
        if not any(d is done for _b, d in _late):
            _late.append((box, done))
        raise TimeoutError(f"Houdini did not answer within {TIMEOUT:.0f} s (still cooking, or a dialog is open) – "
                           "the call keeps running in Houdini; do not repeat it, get its answer with the tool wait")
    _late[:] = [x for x in _late if x[1] is not done]
    if "error" in box:
        raise RuntimeError(box["error"])
    return box["result"]


def _wait_late():
    """Answer of the oldest call that went over the time limit."""
    if not _late:
        return [{"type": "text", "text": "nothing is running and no answer is waiting"}], False
    return _answer(*_late[0])


# --- MCP over HTTP ------------------------------------------------------------------------------------------------

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


def _local(url):
    """Does this address (with scheme) name this computer? Also names below localhost (apps: tauri.localhost)."""
    try:
        name = (urlsplit(url).hostname or "").rstrip(".")
    except ValueError:
        return False
    return name in LOCAL_HOSTS or name.endswith(".localhost")


def refused(headers):
    """(status, reason) if a web page could be behind the request, otherwise None. Binding to 127.0.0.1 alone does not
    keep the browser out: every page that is open may send requests to this computer.
    - Origin: browsers always state the page a POST comes from; AI clients send none (or their own app scheme).
    - Host: a page whose own address was pointed at 127.0.0.1 (DNS rebinding) still carries its own name here.
    - Content-Type: JSON is never sent across pages without asking first (preflight), and that is never answered.
    Programs on this computer are not kept out - they act with the user's rights anyway."""
    origin = headers.get("Origin")
    if origin is not None:
        scheme = origin.partition("://")[0].lower() if "://" in origin else ""
        if not scheme or scheme.endswith("-extension") or (scheme in ("http", "https") and not _local(origin)):
            return 403, "requests from web pages are not accepted"
    host = headers.get("Host")
    if host and not _local("http://" + host):
        return 403, "only 127.0.0.1 and localhost are accepted as address"
    if headers.get("Content-Type", "").partition(";")[0].strip().lower() != "application/json":
        return 415, "Content-Type must be application/json"
    return None


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, payload=None):
        body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            if payload is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:  # client gave up (time limit) – no traceback in Houdini's shell
            pass

    def do_GET(self):  # no server push (SSE): request/response only
        self._send(405)

    def do_DELETE(self):
        self._send(405)

    def do_POST(self):
        if self.path.rstrip("/") != "/mcp":
            return self._send(404)
        no = refused(self.headers)
        if no:
            self.rfile.read(max(0, min(int(self.headers.get("Content-Length") or 0), 65536)))  # otherwise Windows may drop the answer
            return self._send(no[0], {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": no[1]}})
        try:
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"null")
        except json.JSONDecodeError:
            return self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        msgs = msg if isinstance(msg, list) else [msg]
        replies = [r for r in (self.server.mcp.handle(m) for m in msgs) if r is not None]
        if not replies:
            return self._send(202)
        self._send(200, replies if isinstance(msg, list) else replies[0])


class Server:
    def __init__(self, port=PORT):
        self.tools = Tools()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
        self.httpd.daemon_threads = True
        self.httpd.mcp = self
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def handle(self, m):
        """One JSON-RPC message; None for notifications (without id)."""
        if not isinstance(m, dict) or "method" not in m:
            return None
        rid, method, params = m.get("id"), m["method"], m.get("params") or {}
        if rid is None:
            return None
        try:
            if method == "initialize":
                asked = params.get("protocolVersion")
                result = {"protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
                          "capabilities": {"tools": {"listChanged": False}},
                          "serverInfo": {"name": "houdini_code", "version": "1"},
                          "instructions": INSTRUCTIONS}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                name, args = params.get("name"), params.get("arguments") or {}
                fn = getattr(self.tools, name, None) if any(t["name"] == name for t in TOOLS) else None
                if fn is None:
                    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"unknown tool {name}"}}
                try:
                    content, is_err = _wait_late() if name == "wait" else _in_main(lambda: fn(**args))
                    result = {"content": content, "isError": is_err}
                except Exception as exc:
                    result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
            else:
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"unknown method {method}"}}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": str(exc)}}
        return {"jsonrpc": "2.0", "id": rid, "result": result}


_server = None


def start(port=PORT):
    """Start the server (once per Houdini session); None if the port is taken."""
    global _server
    if _server is not None:
        return _server
    try:
        _server = Server(port).start()
        print(f"[houdini_code] MCP server on http://127.0.0.1:{_server.port}/mcp")
    except OSError as exc:
        print(f"[houdini_code] port {port} busy, not started ({exc})")
    return _server


def serve(port=PORT):
    """Without the UI (hython): start the server and work through the calls here in the main thread, until stop()."""
    _qt_app()
    start(port)
    while _server is not None:
        with contextlib.suppress(queue.Empty):
            _jobs.get(timeout=0.1)()


def stop():
    global _server
    if _server is not None:
        _server.stop()
        _server = None
