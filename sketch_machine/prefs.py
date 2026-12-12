"""Preferences: the one directory of every setting (MENUES_EINSTELLUNGEN_VORSCHLAG §3).

One entry per setting: QSettings key, default, type, range, page, text. The preferences window (prefs_window.py)
builds itself from it; code reads `prefs.get("backup_minutes")` and writes `prefs.put(...)`. The keys are the ones Mule
always used, so old values keep applying. Sliders in the bars stay where they are (quick access) and write the same key
through `put`. Defaults and ranges live only here – other modules take theirs from `default()` / `range_of()`.

Every change is announced (`signals.changed(key, value)`): the main window applies it at once, an open preferences
window refreshes the row.
"""
import math

from PySide6.QtCore import QObject, QSettings, Signal

ORG = APP = "SketchMachine"  # (tests may point this at a test organisation – never at the artist's real settings)

# pages of the preferences window (German source, tr() at use)
INTERFACE, VIEWPORT, INPUT, KEYMAP, DRAWING, FILES, BRIEF, SYSTEM = PAGES = (
    "Interface", "Viewport", "Input & Navigation", "Keymap", "Draw", "Files & Backup", "Brief & AI",
    "System")


class Pref:
    """kind: bool | int | float | choice | color ("#rrggbb", "" = theme) | text | path | mic.
    factor: shown multiplied (0.6 -> 60 %); invert: a bool shown the other way round (key "intro_asked" = not offered);
    restart: applies after the next start."""
    __slots__ = ("key", "default", "kind", "page", "label", "tip", "lo", "hi", "choices", "suffix", "decimals",
                 "restart", "factor", "invert")

    def __init__(self, key, default, kind, page, label, tip="", lo=None, hi=None, choices=(), suffix="", decimals=0,
                 restart=False, factor=1.0, invert=False):
        self.key, self.default, self.kind, self.page, self.label, self.tip = key, default, kind, page, label, tip
        self.lo, self.hi, self.choices, self.suffix, self.decimals = lo, hi, tuple(choices), suffix, decimals
        self.restart, self.factor, self.invert = restart, factor, invert


_P = Pref
PREFS = [
    # --- Interface
    _P("language", "en", "choice", INTERFACE, "Language", "Deutsch or English – applies the next time Mule starts",
       choices=(("de", "Deutsch"), ("en", "English")), restart=True),
    _P("startup_animation", True, "bool", INTERFACE, "Startup animation", "Short animation when the program starts (a click or key skips it)"),
    _P("intro_asked", False, "bool", INTERFACE, "Offer the introduction at startup",
       "Asks once at startup whether you want to see the introduction in pictures", invert=True),
    _P("ui_scale", "", "choice", INTERFACE, "UI scale", "Size of text and controls",
       choices=(("", "System"), ("1", "100 %"), ("1.25", "125 %"), ("1.5", "150 %"), ("2", "200 %")), restart=True),
    _P("key_tips", True, "bool", INTERFACE, "Show keys in tooltips", "Off: tooltips without the key in brackets"),
    # --- Viewport
    _P("viewport_backdrop", "paper", "choice", VIEWPORT, "Viewport background",
       "Drawing paper, chalkboard (dark, chalk strokes) or sky (follows the scene's sun). Also the Look button at the "
       "top right",
       choices=(("paper", "Drawing paper"), ("chalk", "Chalkboard"), ("sky", "Sky"))),
    _P("color_view", True, "bool", VIEWPORT, "Color view", "Off: everything in black and white. Also the palette "
    "button at the top"),
    _P("pencil_color", "", "color", VIEWPORT, "Pencil color (paper)", "Color of pencil lines on the drawing paper"),
    _P("chalk_color", "", "color", VIEWPORT, "Chalk color (chalkboard)", "Color of lines on the chalkboard"),
    _P("color_compress", 0.0, "float", VIEWPORT, "Color Compress",
       "Make grey tones readable – on the chalkboard the darkest tone is raised, on paper the lightest is lowered "
       "(display only)", lo=0.0, hi=1.0, factor=100, suffix=" %"),
    _P("point_scale", 1.0, "float", VIEWPORT, "Point size in Edit", "Size of the points in point and edge mode",
       lo=0.25, hi=3.0, factor=100, suffix=" %"),
    _P("surface_res", 1.0, "float", VIEWPORT, "Viewport quality (surface resolution)",
       "Multiplies the resolution of every surface – only the displayed mesh. Also the slider at the top", lo=0.25, hi=4.0,
       decimals=2, suffix=" ×"),
    _P("material_scale", 1.0, "float", VIEWPORT, "Material scale", "Left finer, right coarser (display only). Also right-click on X-Ray", lo=0.1, hi=10.0, decimals=2, suffix=" ×"),
    _P("xray_opacity", 0.6, "float", VIEWPORT, "X-Ray opacity", "Opacity of the front layer (hidden parts 40 % of it). Also right-click on X-Ray", lo=0.0, hi=1.0, factor=100, suffix=" %"),
    _P("wire_opacity", 0.25, "float", VIEWPORT, "Wireframe opacity", "Also right-click on the wireframe button",
       lo=0.0, hi=1.0, factor=100, suffix=" %"),
    _P("focal_mm", 12.0 / math.tan(math.radians(22.5)), "float", VIEWPORT, "Focal length of new viewports",
       "Full-frame focal length (24 mm vertical): small = wide angle. Applies to newly opened viewports; "
       "View → Camera → Lens changes the current one (and sets this)", lo=10.0,
       hi=200.0, decimals=1, suffix=" mm"),
    # --- Input & navigation
    _P("wheel_mode", "zoom", "choice", INPUT, "Mouse wheel", "The other function is then on Shift + wheel. [ and ] and Shift + right mouse button also move the plane",
       choices=(("zoom", "Zoom"), ("plane", "Move plane"))),
    _P("zoom_to_cursor", True, "bool", INPUT, "Zoom to the cursor", "What lies under the cursor stays there and comes "
       "closer. Off: towards the middle of the image"),
    _P("zoom_invert", False, "bool", INPUT, "Invert zoom direction", "Mouse wheel and dragging with the right mouse "
    "button"),
    _P("nav_keys", "both", "choice", INPUT, "Navigate with", "Hold + mouse: orbit, pan, zoom",
       choices=(("both", "Alt or Space"), ("alt", "Alt"), ("space", "Space"))),
    _P("orbit_around", "cursor", "choice", INPUT, "Orbit around",
       choices=(("cursor", "Point under the cursor"), ("selection", "Selection"), ("center", "Image centre"))),
    _P("emulate_3button", False, "bool", INPUT, "3-button emulation (pen without middle button)",
       "While navigating: Shift + left button pans, Ctrl + left button zooms"),
    _P("jump_reach_px", 12.0, "float", INPUT, "Double-click reach",
       "A double-click finds the nearest point, line or paint stroke this close (in pixels) – also on objects that are "
       "not being edited – and switches to its object", lo=4.0, hi=40.0, decimals=0, suffix=" px"),
    _P("pressure_pen", 0.0, "float", INPUT, "Pressure sensitivity pen",
       "Stroke width by pen pressure – 0 = always the same. Also the slider on the left", lo=0.0, hi=1.0, factor=100, suffix=" %"),
    _P("pressure_brush", 0.0, "float", INPUT, "Pressure sensitivity brush", lo=0.0, hi=1.0, factor=100, suffix=" %"),
    _P("pressure_eraser", 0.0, "float", INPUT, "Pressure sensitivity eraser", lo=0.0, hi=1.0, factor=100, suffix=" %"),
    _P("snap_angle", 10.0, "float", INPUT, "Snap with Ctrl: angle", "Rotate and straight lines", lo=0.1, hi=180.0,
       decimals=1, suffix=" °"),
    _P("snap_scale", 10.0, "float", INPUT, "Snap with Ctrl: scale", lo=0.1, hi=100.0, decimals=1, suffix=" %"),
    _P("snap_move", 1.0, "float", INPUT, "Snap with Ctrl: move", "In world units (meters)", lo=0.001,
       hi=1000.0, decimals=3, suffix=" m"),
    # --- Drawing
    _P("pen_max_world", 50.0, "float", DRAWING, "Largest stroke width", "Upper limit for pen, brush and line thickness (world units)", lo=0.01, hi=5000.0, decimals=2, suffix=" m"),
    _P("cleanup_dist", 0.02, "float", DRAWING, "Cleanup snap distance", "Close gaps, weld, fuse: ends closer than this in space are joined. Also in the Cleanup menu", lo=0.001, hi=1.0, decimals=3, suffix=" m"),
    _P("board_pen", 4.0, "float", DRAWING, "Pen width on the note board", "In board units, the same at every zoom",
       lo=0.3, hi=200.0, decimals=1),
    _P("pen_world_mode", True, "bool", DRAWING, "Pen size in world units",
       "On: fixed width in space. Off: width in pixels while drawing. Also right-click in the viewport"),
    _P("pen_px", 4.0, "float", DRAWING, "Pen width at start (pixels)", "Applies when the pen size counts in pixels",
       lo=0.5, hi=200.0, decimals=1, suffix=" px"),
    _P("eraser_px", 24.0, "float", DRAWING, "Eraser at start (pixels)", lo=4.0, hi=400.0, decimals=0, suffix=" px"),
    _P("magnet_on", True, "bool", DRAWING, "Magnet on at start", "Stroke start and end snap to lines"),
    _P("magnet_px", 7.0, "float", DRAWING, "Snap radius of stroke ends", "This close (in pixels) a stroke end snaps to a line end", lo=2.0, hi=40.0, decimals=0, suffix=" px"),
    _P("snap_backdrop", False, "bool", DRAWING, "Magnet also on the backdrop", "Also snap to objects not being edited (position only, no connection). Also right-click on the magnet"),
    _P("extrude_surface", True, "bool", DRAWING, "Extruding creates surfaces", "Off: lines only. Also right-click in the viewport"),
    _P("free_upright", False, "bool", DRAWING, "Free mode: upright plane",
       "The imagined plane through the start point stands upright instead of facing the camera. Also right-click in "
       "the viewport"),
    # --- Files & backup
    _P("backup_on", True, "bool", FILES, "Automatic backups", "Only if something changed since saving or the last backup; folder “backups” next to the scene file (unsaved: "
       "Documents/Mule/backups)"),
    _P("backup_minutes", 10, "int", FILES, "Time between backups", lo=1, hi=240, suffix=" min"),
    _P("backup_keep", 50, "int", FILES, "Backups kept per scene", "The newest stay, older ones are deleted",
       lo=3, hi=1000),
    _P("review_backup_keep", 20, "int", FILES, "Review backups per scene", "Before every sent review Mule backs up the scene in the folder “review_backups” next to the scene file; "
       "older ones are deleted", lo=1, hi=500),
    _P("default_folder", "", "folder", FILES, "Default folder for scenes and brief export",
       "Empty: Documents/Mule. Open, save and export of a new scene start there; backups of unsaved scenes are kept "
       "there too"),
    # --- Brief & AI
    _P("brief_recipe", "", "recipe", BRIEF, "Default recipe for new briefs", "Empty: Mule Default"),
    _P("mcp_on", True, "bool", BRIEF, "AI assistant connection (MCP)", "The AI assistant sees the open scene through the MCP address (Brief → AI Assistant Connection)", restart=True),
    _P("mcp_port", 8770, "int", BRIEF, "Connection port", "http://127.0.0.1:<port>/mcp", lo=1024, hi=65535,
       restart=True),
    _P("brief_copy_prompt", True, "bool", BRIEF, "Copy the prompt to the clipboard after export",
       "After the brief export the sentence for the AI is on the clipboard (also the check box in the brief dialog)"),
    _P("review_mic", "", "mic", BRIEF, "Microphone for reviews", "Empty: system default"),
    _P("whisper_python", "", "path", BRIEF, "Whisper: Python path", "Python with Whisper for the transcript (empty: search automatically)"),
    _P("whisper_ask_off", False, "bool", BRIEF, "Don't offer the Whisper setup any more"),
    _P("recorder_obs", True, "bool", BRIEF, "Start OBS with a recording", "Help → Record Session: log and video run in sync"),
    # --- System
    _P("update_look", True, "bool", SYSTEM, "Look for updates at startup",
       "Asks GitHub at most once a day whether there is a newer Mule and offers it at the top right. Nothing is "
       "installed, nothing about you or your scenes is sent"),
]
BY_KEY = {p.key: p for p in PREFS}


class _Signals(QObject):
    changed = Signal(str, object)


signals = _Signals()


_THROWAWAY = None  # path of a throwaway INI file (self-test, tests): then nothing reaches the real settings


def use_throwaway(path):
    """From now on every setting lives in the INI file at path – never in the artist's real settings (registry on
    Windows). Must be called before the first read; the self-test and the tests do so."""
    global _THROWAWAY
    _THROWAWAY = path


def settings():
    """The ONE way to the settings: every module asks here, nobody builds QSettings itself (a test checks this).
    QSettings(org, app) ignores QSettings.setDefaultFormat under Qt 6 – only this function can redirect it."""
    if _THROWAWAY is not None:
        return QSettings(_THROWAWAY, QSettings.IniFormat)
    return QSettings(ORG, APP)


def default(key):
    return BY_KEY[key].default


def range_of(key):
    p = BY_KEY[key]
    return p.lo, p.hi


def _typed(pref, raw):
    if pref.kind == "bool":
        return raw if isinstance(raw, bool) else str(raw).strip().lower() in ("true", "1", "yes")
    if pref.kind in ("int", "float"):
        value = int(round(float(raw))) if pref.kind == "int" else float(raw)
        if pref.lo is not None:
            value = max(pref.lo, value)
        if pref.hi is not None:
            value = min(pref.hi, value)
        return value
    value = "" if raw is None else str(raw)
    if pref.choices and value not in [c[0] for c in pref.choices]:
        return pref.default
    return value


def get(key):
    """The value of a setting: typed, inside its range; the default if nothing (or nonsense) is stored."""
    pref = BY_KEY[key]
    raw = settings().value(key)
    if raw is None:
        return pref.default
    try:
        return _typed(pref, raw)
    except (TypeError, ValueError):
        return pref.default


def put(key, value):
    """Write a setting (clamped to its range) and announce it -> the value written."""
    pref = BY_KEY[key]
    try:
        value = _typed(pref, value)
    except (TypeError, ValueError):
        value = pref.default
    before = get(key)
    settings().setValue(key, value)
    if not _same(before, value):
        signals.changed.emit(key, value)
    return value


def reset(key):
    """Back to the default: the key is removed."""
    before = get(key)
    settings().remove(key)
    if not _same(before, BY_KEY[key].default):
        signals.changed.emit(key, BY_KEY[key].default)


def reset_page(page):
    for pref in PREFS:
        if pref.page == page:
            reset(pref.key)


def reset_all():
    """All settings of the directory back to the default (keymap presets stay as files, the keymap goes back to
    Mule Default)."""
    for pref in PREFS:
        reset(pref.key)


def is_default(key):
    return _same(get(key), BY_KEY[key].default)


def _same(a, b):
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(float(a) - float(b)) < 1e-12
        except (TypeError, ValueError):
            return False
    return a == b
