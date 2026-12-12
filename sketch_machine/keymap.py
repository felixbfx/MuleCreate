"""Keymap: the one directory of every key in Mule (MENUES_EINSTELLUNGEN_VORSCHLAG §4).

Every action that triggers or switches something has an entry here: id, name, context, default key. Viewport, menus,
outliner, note board, Shots, tooltips, status line and the manual read from it - nowhere else is a key written down.

Contexts (where a key acts):
    app       the whole main window (menu shortcuts: only with Ctrl/Alt or F keys, so typing never triggers one)
    viewport  every mode of the 3D view (draw, edit, notes, shots)
    sketch    drawing and edit
    draw · edit · notes · shots   one mode
    board     the note board (its keys win inside the board, like a window of its own)
    outliner  the outliner (letters go on to the viewport)

A key may be used twice when the places where it acts do not overlap (X in draw = side plane, X in edit = extrude).
An action with `cond` acts only in a situation (R over a shot note) and may share its key with an unconditional one.

Fixed (shown, not changeable): what modifiers mean, keys inside a running tool, Esc/Enter, the mouse (Input &
Navigation in the preferences).

Key strings: "Ctrl+Shift+Z", "Alt+A", "Space+G" (Space held as a prefix), "Del", "F2", "[", "Left". Modifier order
Ctrl, Alt, Shift.
"""
import json
import os
import re

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QKeySequence

from .i18n import tr

MODES = ("draw", "edit", "notes", "shots")
CONTEXTS = {  # context -> where it acts
    "app": frozenset(MODES + ("outliner",)),
    "viewport": frozenset(MODES),
    "sketch": frozenset(("draw", "edit")),
    "draw": frozenset(("draw",)),
    "edit": frozenset(("edit",)),
    "notes": frozenset(("notes",)),
    "shots": frozenset(("shots",)),
    "board": frozenset(("board",)),
    "outliner": frozenset(("outliner",)),
}
CONTEXT_NAMES = {  # group headings of the keymap page (German source, tr() at use)
    "app": "File and window", "viewport": "View and camera", "sketch": "Draw and Edit", "draw": "Draw",
    "edit": "Edit", "notes": "Notes", "shots": "Shots", "board": "Note board", "outliner": "Outliner",
    "fixed": "Fixed (not changeable)",
}
MODIFIERS = ("Ctrl", "Alt", "Shift")


class Action:
    __slots__ = ("id", "name", "ctx", "keys", "kind", "modes", "cond", "fixed")

    def __init__(self, aid, name, ctx, keys, kind="press", also=(), cond=None, fixed=False, modes=None):
        self.id, self.name, self.ctx, self.kind, self.cond, self.fixed = aid, name, ctx, kind, cond, fixed
        self.keys = tuple(normalize(k) for k in ((keys,) if isinstance(keys, str) else keys)) if not fixed else \
            ((keys,) if isinstance(keys, str) else tuple(keys))
        self.modes = frozenset(modes) if modes is not None else CONTEXTS.get(ctx, frozenset()) | frozenset(also)


def normalize(key):
    """"shift+ctrl+z" -> "Ctrl+Shift+Z"; "" stays "" (no key)."""
    key = (key or "").strip()
    if not key:
        return ""
    if key == "+":
        return "+"
    parts = key.replace("++", "+Plus").split("+")
    space = any(p.lower() == "space" for p in parts[:-1])
    mods = {p.capitalize() if p.lower() != "ctrl" else "Ctrl" for p in parts[:-1] if p.lower() in ("ctrl", "alt", "shift")}
    base = parts[-1]
    base = "+" if base == "Plus" else (base.upper() if len(base) == 1 else base[:1].upper() + base[1:])
    return "+".join((["Space"] if space else []) + [m for m in MODIFIERS if m in mods] + [base])


def _a(*args, **kw):
    return Action(*args, **kw)


# --- the directory (Mule Default) ---------------------------------------------------------------------------------
ACTIONS = [
    # app: menu shortcuts of the main window
    _a("file.new", "New", "app", "Ctrl+N"),
    _a("file.open", "Open …", "app", "Ctrl+O"),
    _a("file.save", "Save", "app", "Ctrl+S"),
    _a("file.save_as", "Save As …", "app", "Ctrl+Shift+S"),
    _a("file.import", "Import Geometry …", "app", "Ctrl+I"),
    _a("file.export_usd", "Export Scene as USD …", "app", "Ctrl+Shift+E"),
    _a("file.quit", "Quit", "app", "Ctrl+Q"),
    _a("brief.export", "Export Sketch Brief …", "app", "Ctrl+E"),
    _a("edit.copy", "Copy", "app", "Ctrl+C"),
    _a("edit.paste", "Paste", "app", "Ctrl+V"),
    _a("edit.duplicate", "Duplicate", "app", "Ctrl+D"),
    _a("edit.duplicate_repeat", "Repeat Duplicate", "app", "Ctrl+Shift+D"),
    _a("object.instance", "Create Instance", "app", "Ctrl+Alt+D"),
    _a("object.real_copy", "Real Copy", "app", "Ctrl+Alt+Shift+D"),
    _a("object.to_new_object", "Selection to New Object", "app", "Ctrl+G"),
    _a("surface.bevel", "Round Corners", "app", "Ctrl+B"),
    _a("surface.loft_ring", "Loft Ring", "app", "Ctrl+Alt+F"),
    _a("surface.loft_straight", "Straight loft · straight line through points", "app", "Ctrl+Shift+F"),
    _a("app.preferences", "Preferences …", "app", "Ctrl+,"),
    _a("help.manual", "Manual", "app", "F1"),
    # viewport: every mode
    _a("edit.undo", "Undo", "app", "Ctrl+Z"),  # (MainWindow.history; viewport and boards take the key first)
    _a("edit.redo", "Redo", "app", ("Ctrl+Shift+Z", "Ctrl+Y")),
    _a("edit.delete_points", "Delete Points (straight bridge)", "sketch", ("Ctrl+Del", "Ctrl+Backspace")),
    _a("view.focus", "Frame Selection", "viewport", "Space+G"),
    _a("view.home", "Home", "viewport", "Space+H"),
    _a("view.new_plane", "New plane from the view", "viewport", "Space+N"),
    _a("view.new_stroke", "New Stroke", "viewport", "Space+B"),
    _a("view.space", "Orientation: world → local → camera", "viewport", "Space+M"),
    _a("view.maximize", "Maximize viewport", "viewport", "Space+F"),
    _a("view.perspective", "Perspective", "viewport", "Space+1"),
    _a("view.top", "Top view", "viewport", "Space+2"),
    _a("view.front", "Front view", "viewport", "Space+3"),
    _a("view.right", "Right view", "viewport", "Space+4"),
    _a("view.selection", "Look straight at the selection", "viewport", "Space+5"),
    _a("tool.pen", "Pen ↔ brush", "viewport", "A"),
    _a("tool.eraser", "Eraser", "viewport", "D"),
    _a("mode.edit", "Edit on/off", "viewport", ("Tab", "Shift+Tab"), modes=("draw", "edit", "notes")),
    _a("mode.notes", "Notes on/off", "viewport", "N", modes=("draw", "edit", "notes")),
    _a("hold.penetrate", "Through everything (hold): straight line through the mesh, eraser", "viewport", "P", kind="hold"),
    # drawing and edit
    _a("plane.last", "Last own plane", "sketch", "4", also=("notes",)),
    _a("plane.forward", "Plane forward", "sketch", "]", also=("notes",)),
    _a("plane.back", "Plane back", "sketch", "[", also=("notes",)),
    _a("edit.translate", "Move", "sketch", "T"),
    _a("edit.rotate", "Rotate", "sketch", "R"),
    _a("edit.scale", "Scale", "sketch", "E"),
    _a("edit.axis_mode", "Axis Mode", "sketch", "Alt+A"),
    _a("edit.delete", "Delete (dissolve, shape stays)", "sketch", ("Del", "Backspace")),
    _a("edit.remove", "Remove (smooth again)", "sketch", ("Shift+Del", "Shift+Backspace")),
    _a("select.linked", "Select linked (in the object)", "sketch", "L"),
    _a("select.linked_all", "Select linked (across objects)", "sketch", "Shift+L"),
    _a("select.loop", "Loop by Net Flow", "sketch", "Ctrl+L"),
    _a("surface.patch", "Curve surface", "sketch", "Alt+F"),
    _a("surface.split_loft", "Split Loft", "sketch", "Alt+D"),
    _a("value.hardness", "Hardness (tool on/off)", "sketch", "K"),
    _a("value.hard", "Hard", "sketch", "Shift+K"),
    _a("value.soft", "Soft", "sketch", "Alt+K"),
    _a("value.smooth", "Smooth (tool on/off)", "sketch", "J"),
    _a("draw.multi", "Multi: on several surfaces", "sketch", "B"),
    _a("hide.hide", "Hide", "sketch", "H"),
    _a("hide.isolate", "Isolate", "sketch", "Shift+H"),
    _a("hide.unhide", "Unhide All", "sketch", "Alt+H"),
    _a("object.null", "Group with Null", "sketch", "Alt+G"),
    _a("object.ungroup", "Ungroup", "sketch", "Shift+G"),
    _a("object.convert", "Convert to geometry", "sketch", "Alt+C"),
    _a("hold.vsnap", "Snap to points (hold)", "sketch", "V", kind="hold"),
    # drawing
    _a("draw.paint_mode", "Paint mode on/off", "draw", "S"),
    _a("draw.plane_side", "Side plane", "draw", "X", also=("notes",)),
    _a("draw.plane_ground", "Ground plane", "draw", "Y", also=("notes",)),
    _a("draw.plane_front", "Front plane", "draw", "Z", also=("notes",)),
    _a("draw.colorize", "Color the active surface", "draw", "F"),
    _a("draw.colorize_reset", "Reset the coloring", "draw", "Shift+F"),
    _a("draw.free", "Free mode on/off", "draw", "Q"),
    # edit
    _a("comp.point", "Select points", "edit", "1"),
    _a("comp.edge", "Select edges", "edit", "2"),
    _a("comp.face", "Select surfaces", "edit", "3"),
    _a("surface.fill", "Fill · connect two points", "edit", "F"),
    _a("surface.loft", "Loft · smooth line through points", "edit", "Shift+F"),
    _a("surface.extrude", "Extrude", "edit", "X"),
    _a("hold.slide", "Slide points (hold)", "edit", "S", kind="hold"),
    _a("hold.seethrough", "See-through while held (select hidden parts too)", "edit", "Z", kind="hold"),
    # notes (also over a shot note in Shots)
    _a("notes.delete", "Delete note", "notes", ("Del", "Backspace"), also=("shots",), cond="note"),
    _a("notes.rotate", "Rotate note", "notes", "R", also=("shots",), cond="note"),
    _a("notes.rename", "Rename note", "notes", "F2", also=("shots",), cond="note"),
    # shots
    _a("shots.translate", "Move flipbook layer", "shots", "T"),
    _a("shots.rotate", "Rotate flipbook layer", "shots", "R"),
    _a("shots.scale", "Scale flipbook layer", "shots", "E"),
    _a("shots.leave", "Back to drawing", "shots", ("Tab", "Shift+Tab")),
    _a("shots.prev_frame", "Previous frame", "shots", "Left"),
    _a("shots.next_frame", "Next frame", "shots", "Right"),
    _a("shots.first_frame", "First frame", "shots", "Shift+Left"),
    _a("shots.last_frame", "Last frame", "shots", "Shift+Right"),
    _a("shots.next_key", "Next drawing", "shots", "Up"),
    _a("shots.prev_key", "Previous drawing", "shots", "Down"),
    _a("shots.play", "Play", "shots", "Alt+A"),
    _a("shots.onion", "Onion skin on/off", "shots", "O"),
    # note board
    _a("board.pen", "Board: pen", "board", "A"),
    _a("board.eraser", "Board: eraser", "board", "D"),
    _a("board.backdrop", "Board: backdrop around the selection", "board", "B"),
    _a("board.auto_backdrops", "Board: auto backdrops", "board", "Shift+B"),
    _a("board.copy", "Board: copy", "board", "Ctrl+C"),
    _a("board.cut", "Board: cut", "board", "Ctrl+X"),
    _a("board.paste", "Board: paste", "board", "Ctrl+V"),
    _a("board.undo", "Board: undo", "board", "Ctrl+Z"),
    _a("board.redo", "Board: redo", "board", ("Ctrl+Y", "Ctrl+Shift+Z")),
    _a("board.delete", "Board: delete", "board", ("Del", "Backspace")),
    _a("board.play", "Board: play video", "board", "Space"),
    _a("board.fit", "Board: show all", "board", "F"),
    # outliner
    _a("outliner.delete", "Outliner: delete", "outliner", ("Del", "Backspace")),
    # fixed: shown, not changeable
    _a("fixed.navigate", "Camera: orbit · pan · zoom", "fixed", "Alt/Space + LMB · MMB · RMB", fixed=True),
    _a("fixed.ctrl", "Snap · deselect", "fixed", "Ctrl", fixed=True),
    _a("fixed.shift", "Add · fine (with Ctrl)", "fixed", "Shift", fixed=True),
    _a("fixed.alt", "Move the selection only (while dragging)", "fixed", "Alt", fixed=True),
    _a("fixed.extrude", "While extruding: axis", "fixed", "X · Y · Z · N", fixed=True),
    _a("fixed.bevel", "While rounding: round ↔ chamfer", "fixed", "F", fixed=True),
    _a("fixed.value", "Hardness/smooth: type a value", "fixed", "0 … 9", fixed=True),
    _a("fixed.escape", "Cancel · back", "fixed", "Esc", fixed=True),
    _a("fixed.enter", "Confirm", "fixed", "Enter", fixed=True),
]
BY_ID = {a.id: a for a in ACTIONS}

# the active bindings: action id -> tuple of keys (only deviations from Mule Default are stored in a preset)
_bound = {}


def keys(aid):
    """The keys of an action as they are bound now (first = the one shown)."""
    if aid in _bound:
        return _bound[aid]
    return BY_ID[aid].keys


def key(aid):
    """The first key of an action ("" = unbound)."""
    k = keys(aid)
    return k[0] if k else ""


_DE = {"Ctrl": "Strg", "Del": "Entf", "Space": "Space", "Backspace": "Rücktaste"}
_SYMBOL = {"Left": "←", "Right": "→", "Up": "↑", "Down": "↓"}


def display(k):
    """A key string for the UI language: Strg+Entf in German, arrows as arrows."""
    from . import i18n
    parts = k.split("+") if k != "+" else ["+"]
    out = []
    for p in parts:
        p = _SYMBOL.get(p, p)
        if i18n.LANG != "en":
            p = _DE.get(p, p)
        out.append(p)
    return "+".join(out)


def label(aid):
    """The key of an action for texts ("–" when unbound)."""
    k = key(aid)
    return display(k) if k else "–"


def name(aid):
    return tr(BY_ID[aid].name)


# --- matching key events ------------------------------------------------------------------------------------------
class _Signals(QObject):
    changed = Signal()


signals = _Signals()  # the bindings changed (preset loaded, key rebound): menus, tooltips, manual follow
_index = None  # mode -> {combo: [action ids, conditional ones first]}


def _rebuild():
    global _index
    _index = {}
    for a in ACTIONS:
        if a.fixed:
            continue
        for k in keys(a.id):
            if not k:
                continue
            for mode in a.modes:
                _index.setdefault(mode, {}).setdefault(k, []).append(a.id)
    for table in _index.values():
        for combo, ids in table.items():
            ids.sort(key=lambda i: BY_ID[i].cond is None)


def _changed():
    global _index
    _index = None
    refresh_texts()
    signals.changed.emit()


def _key_name(qt_key):
    return QKeySequence(qt_key).toString(QKeySequence.PortableText)


def combo(e, space=False):
    """The key string of a key event: "Ctrl+Shift+Z", with space held "Space+G". Symbol keys ([ ] , . + …) ignore
    Shift and AltGr (= Ctrl+Alt on Windows): on a German keyboard [ is AltGr+8."""
    k = e.key()
    mods = e.modifiers()
    if k == Qt.Key_Backtab:
        k, mods = Qt.Key_Tab, mods | Qt.ShiftModifier
    base = _key_name(k)
    if not base:
        return ""
    ctrl, alt, shift = bool(mods & Qt.ControlModifier), bool(mods & Qt.AltModifier), bool(mods & Qt.ShiftModifier)
    if len(base) == 1 and not base.isalnum():
        shift = False
        if ctrl and alt:
            ctrl = alt = False
    parts = (["Space"] if space else []) + [m for m, on in (("Ctrl", ctrl), ("Alt", alt), ("Shift", shift)) if on]
    return "+".join(parts + [base])


def matches(e, mode, space=False):
    """Action ids bound to this key event in this mode (conditional ones first)."""
    if _index is None:
        _rebuild()
    return list(_index.get(mode, {}).get(combo(e, space), ()))


def match(e, mode, space=False):
    found = matches(e, mode, space)
    return found[0] if found else None


def released(e):
    """Hold actions whose key was released (whatever the mode: a held key ends wherever it is let go)."""
    name = _key_name(e.key())
    return [a.id for a in ACTIONS if a.kind == "hold" and any(k.split("+")[-1] == name for k in keys(a.id))]


def qt_keys_with(modifier, modes=MODES):
    """Qt keys of the viewport's own actions bound with this modifier in these modes (the viewport takes its Alt+letter
    away from the menu bar: Viewport.event). Window commands (context app) are not among them: their key belongs to
    their menu shortcut, also while the viewport has the focus."""
    out = set()
    for a in ACTIONS:
        if a.fixed or a.ctx == "app" or not (a.modes & set(modes)):
            continue
        for k in keys(a.id):
            parts = k.split("+")
            if modifier in parts[:-1] and "Space" not in parts:
                seq = QKeySequence(parts[-1])
                if seq.count():
                    out.add(seq[0].key())
    return out


def qt_sequences(aid):
    return [QKeySequence(k) for k in keys(aid) if k]


# --- conflicts ------------------------------------------------------------------------------------------------------
def _may_clash(a, b):
    """Can a and b clash on one key? Where both act – except that a conditional action (R over a shot note) may share
    its key with an unconditional one of the viewport: the viewport's handlers try it first. Not with a window command
    (context app): its menu shortcut comes first everywhere and would silence the conditional one (F2 rename)."""
    if a.id == b.id or a.fixed or b.fixed or not (a.modes & b.modes):
        return False
    return (a.cond is None) == (b.cond is None) or "app" in (a.ctx, b.ctx)


def conflicts_of(aid, key_string):
    """Actions that would clash with binding key_string to aid: the same key where both may clash (_may_clash)."""
    a = BY_ID[aid]
    key_string = normalize(key_string)
    return [b.id for b in ACTIONS if _may_clash(a, b) and key_string in keys(b.id)]


def conflicts(bound=None):
    """All clashes of a set of bindings (default: the active one): [(action id, action id, key)]."""
    get = (lambda i: bound.get(i, BY_ID[i].keys)) if bound is not None else keys
    seen, out = set(), []
    for a in ACTIONS:
        if a.fixed:
            continue
        for k in get(a.id):
            for b in ACTIONS:
                if not _may_clash(a, b):
                    continue
                if k in get(b.id):
                    pair = tuple(sorted((a.id, b.id)))
                    if pair not in seen:
                        seen.add(pair)
                        out.append((pair[0], pair[1], k))
    return out


def allowed(aid, key_string):
    """Safety rule: in the app context only keys with Ctrl/Alt or F keys - typing a note never triggers a command."""
    k = normalize(key_string)
    if not k:
        return True
    parts = k.split("+")
    if BY_ID[aid].ctx == "app":
        return any(m in parts for m in ("Ctrl", "Alt")) or (parts[-1][:1] == "F" and parts[-1][1:].isdigit())
    if len(parts) > 1 and parts[0] == "Space" and BY_ID[aid].ctx not in ("viewport", "sketch", "draw", "edit", "notes", "shots"):
        return False  # Space held as a prefix exists only in the viewport
    return True


class Keyed(str):
    """A text with its keys filled in that remembers its template (bind_text fills it in anew after a change)."""
    template = ""


def fmt(text):
    """Texts with key placeholders: "{key:edit.extrude}" -> the key as bound now (status line, notices, menus)."""
    out = Keyed(re.sub(r"\{key:([a-z_.]+)\}", lambda m: label(m.group(1)), text))
    out.template = getattr(text, "template", "") or text
    return out


def tip(text):
    """A tooltip: like fmt; with Preferences → "Show keys in tooltips" off, a key in brackets is left out."""
    from . import prefs
    template = getattr(text, "template", "") or text
    if "key_tips" in prefs.BY_KEY and not prefs.get("key_tips"):
        template = re.sub(r"\s*\(\{key:[a-z_.]+\}\)", "", template)
    out = fmt(template)
    out.template = getattr(text, "template", "") or text
    return out


_texts = []  # (Qt object, setter name, template, tooltip?) - filled in anew when the keymap changes


def bind_text(obj, setter, text, tooltip=None):
    """Set a text with keys that stays up to date: bind_text(action, "setToolTip", keymap.fmt(tr("Move ({key:…})")))."""
    template = getattr(text, "template", "") or str(text)
    tooltip = setter == "setToolTip" if tooltip is None else tooltip
    _texts.append((obj, setter, template, tooltip))
    getattr(obj, setter)(tip(template) if tooltip else fmt(template))
    return obj


def refresh_texts():
    """Fill in every bound text anew (keymap changed, "Show keys in tooltips" switched); dead objects drop out."""
    alive = []
    for entry in _texts:
        obj, setter, template, tooltip = entry
        try:
            getattr(obj, setter)(tip(template) if tooltip else fmt(template))
        except RuntimeError:  # the Qt object is gone
            continue
        alive.append(entry)
    _texts[:] = alive


# --- presets ----------------------------------------------------------------------------------------------------------
# Mule Default is this file: read-only, always there. Own presets are JSON files with only the deviations, in
# user_dir()/keymaps: {"format": 1, "name": "Felix Tablet", "bindings": {"surface.extrude": "E", "edit.scale": ["S"]}}.
# An action Mule gets later simply has its default key. The active preset: QSettings "keymap_preset".
DEFAULT_PRESET = "Mule Default"
PRESET_FORMAT = 1
_active = DEFAULT_PRESET


def presets_dir(create=True):
    from . import paths
    folder = os.environ.get("MULE_KEYMAPS") or os.path.join(paths.user_dir(create=create), "keymaps")
    if create:
        os.makedirs(folder, exist_ok=True)
    return folder


def _safe(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "preset"


def preset_path(name):
    return os.path.join(presets_dir(), _safe(name) + ".json")


def _scan():
    """The own preset files -> ([(name to choose, file)], [sentence per file passed over or listed differently]).
    A file that cannot be read is passed over (Mule never fails on a preset written by hand); a file whose inner name
    would not lead back to it (preset_path) is listed under its file name."""
    found, report = [], []
    folder = presets_dir(create=False)
    if not os.path.isdir(folder):
        return found, report
    for f in sorted(os.listdir(folder), key=str.lower):
        if not f.lower().endswith(".json"):
            continue
        path = os.path.join(folder, f)
        try:
            name = _read(path)[0]
        except ValueError as exc:
            report.append(str(exc))
            continue
        stem = os.path.splitext(f)[0]
        if _safe(name) != stem:
            report.append(tr("Keymap preset {0} calls itself “{1}”; it is listed as “{2}”.").format(f, name, stem))
            name = stem
        if name != DEFAULT_PRESET:
            found.append((name, path))
    return found, report


def preset_names():
    """Mule Default first, then the own presets (by file name)."""
    return [DEFAULT_PRESET] + [n for n, _path in _scan()[0]]


def preset_report():
    """Sentences about preset files that were passed over (unreadable) or are listed under their file name."""
    return _scan()[1]


class PresetError(ValueError):
    """A file that is not a readable keymap preset (the message is a sentence for the artist)."""


def _read(path):
    """(name, {action id: keys}, unknown ids) of a preset file. Whatever is wrong with the file – missing, not JSON,
    a value of the wrong type – is a PresetError naming the file: one rule, so nothing a hand-written preset holds
    can stop Mule."""
    try:
        return _parse(path)
    except PresetError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PresetError(tr("Keymap preset {0} cannot be read ({1}).").format(
            os.path.basename(path), f"{type(exc).__name__}: {exc}")) from exc


def _parse(path):
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict) or not isinstance(data.get("bindings"), dict):
        raise ValueError("no \"bindings\"")
    form = data.get("format", 1)
    if not isinstance(form, int) or isinstance(form, bool):
        raise ValueError(f"\"format\" is {form!r}")
    if form > PRESET_FORMAT:
        raise ValueError(f"preset of a newer Mule (format {form})")
    name = data.get("name")
    if name is not None and not isinstance(name, str):
        raise ValueError(f"\"name\" is {name!r}")
    bound, unknown = {}, []
    for aid, value in data["bindings"].items():
        if aid not in BY_ID or BY_ID[aid].fixed:
            unknown.append(aid)
            continue
        value = [] if value is None else [value] if isinstance(value, str) else value
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValueError(f"{aid}: {data['bindings'][aid]!r} is not a key")
        bound[aid] = tuple(k for k in (normalize(v) for v in value) if k)
    return (name or "").strip() or os.path.splitext(os.path.basename(path))[0], bound, unknown


def _write(path, name, bound):
    data = {"format": PRESET_FORMAT, "name": name,
            "bindings": {aid: (list(k) if len(k) != 1 else k[0]) for aid, k in sorted(bound.items())
                         if tuple(k) != BY_ID[aid].keys}}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def active_preset():
    return _active


def is_default_active():
    return _active == DEFAULT_PRESET


def deviations():
    """The bindings that differ from Mule Default (action id -> keys)."""
    return {aid: k for aid, k in _bound.items() if tuple(k) != BY_ID[aid].keys}


_problem = [None]  # why the preset asked for last could not be used (None: it was)


def last_problem():
    """Why the preset asked for last could not be used and Mule Default applies instead (None: it was used)."""
    return _problem[0]


def use_preset(name, remember=True):
    """Make a preset active (Mule Default or an own one). A missing or broken file -> Mule Default, with the reason in
    last_problem(); returns the name active now."""
    global _active
    _bound.clear()
    _problem[0] = None
    if name != DEFAULT_PRESET:
        try:
            _name, bound, _unknown = _read(preset_path(name))
            _bound.update(bound)
        except ValueError as exc:
            _problem[0] = tr("Keymap preset “{0}”: {1} Mule Default applies.").format(name, exc)
            name = DEFAULT_PRESET
    _active = name
    if remember:
        from . import prefs
        prefs.settings().setValue("keymap_preset", name)
    _changed()
    return name


def load_at_start():
    """The preset that was active last time (QSettings keymap_preset); never fails (last_problem says why not)."""
    from . import prefs
    return use_preset(str(prefs.settings().value("keymap_preset", DEFAULT_PRESET) or DEFAULT_PRESET), remember=False)


def save_preset(name, bound=None):
    """Save the active bindings (or bound) as preset name and make it active. Mule Default cannot be overwritten."""
    name = name.strip()
    if not name or name == DEFAULT_PRESET:
        raise ValueError("Mule Default is read-only")
    _write(preset_path(name), name, dict(deviations() if bound is None else bound))
    return use_preset(name)


def delete_preset(name):
    if name == DEFAULT_PRESET:
        raise ValueError("Mule Default is read-only")
    try:
        os.remove(preset_path(name))
    except FileNotFoundError:
        pass
    if _active == name:
        use_preset(DEFAULT_PRESET)


def rename_preset(old, new):
    if DEFAULT_PRESET in (old, new) or not new.strip():
        raise ValueError("Mule Default is read-only")
    _name, bound, _u = _read(preset_path(old))
    _write(preset_path(new.strip()), new.strip(), bound)
    if _safe(old) != _safe(new.strip()):
        os.remove(preset_path(old))
    if _active == old:
        use_preset(new.strip())


def export_preset(name, path):
    """The preset file to pass on (Mule Default: an empty preset = all defaults)."""
    bound = {} if name == DEFAULT_PRESET else _read(preset_path(name))[1]
    _write(path, name, bound)


def import_preset(path, name=None, overwrite=False):
    """Read a preset file into the own presets -> (name, unknown action ids skipped, conflicts). Never overwrites an
    existing preset unless overwrite=True (FileExistsError)."""
    file_name, bound, unknown = _read(path)
    name = (name or file_name).strip()
    if name == DEFAULT_PRESET:
        name = name + " (import)"
    if os.path.exists(preset_path(name)) and not overwrite:
        raise FileExistsError(name)
    _write(preset_path(name), name, bound)
    full = {a.id: bound.get(a.id, a.keys) for a in ACTIONS if not a.fixed}
    return name, unknown, conflicts(full)


def set_keys(aid, new_keys):
    """Bind an action in the active own preset (saved at once). Mule Default is read-only: save under a name first."""
    if is_default_active():
        raise ValueError("Mule Default is read-only")
    _bound[aid] = tuple(k for k in (normalize(k) for k in new_keys) if k)
    _write(preset_path(_active), _active, deviations())
    _changed()


def reset_keys(aid):
    """Back to the Mule Default key (in the active own preset)."""
    if is_default_active():
        return
    _bound.pop(aid, None)
    _write(preset_path(_active), _active, deviations())
    _changed()
