"""State shared by all viewports: scene, selection, tool settings, clipboard.

Each viewport has only its own camera and its own mouse/keyboard state; everything else
lives here, so a change in one viewport applies immediately in all the others.
"""
from PySide6.QtCore import QObject, Signal

from . import prefs

# defaults and ranges of settings come from the directory prefs.py (Preferences window)
PEN_PX_DEFAULT = prefs.default("pen_px")  # pen width in pixels when drawing (pixel mode)
PEN_WORLD_DEFAULT = 0.03  # pen width in world units (alternative mode)
PEN_MAX_WORLD = prefs.default("pen_max_world")  # largest stroke width in world units
PEN_MAX_WORLD_LIMIT = prefs.range_of("pen_max_world")[1]  # upper limit of this setting: 5 km
ERASER_PX_DEFAULT = prefs.default("eraser_px")  # diameter of the eraser in pixels
SNAP_ANGLE_DEFAULT = prefs.default("snap_angle")  # snapping with Ctrl: degrees (rotate, straight lines)
SNAP_SCALE_DEFAULT = prefs.default("snap_scale")  # percent
SNAP_MOVE_DEFAULT = prefs.default("snap_move")  # world units
CLEANUP_DIST_DEFAULT = prefs.default("cleanup_dist")  # cleanup snap distance (world units = meters): 2 cm
CLEANUP_DIST_RANGE = prefs.range_of("cleanup_dist")  # slider in the cleanup menu, logarithmic

# Attributes a viewport does not hold itself but looks up here
SHARED = ("scene", "selection", "edge_selection", "select_mode", "planes_visible", "xray",
          "multi_mode", "surface_opacity", "xray_opacity", "pen_px", "pen_world", "pen_world_mode", "smooth",
          "pen_max_world", "eraser_px",
          "component", "point_selection", "seg_selection", "free_draw", "notes_mode", "notes_visible", "timing_mode")


class Workspace(QObject):
    status_changed = Signal(str)
    scene_changed = Signal()  # structure, names, selection or activation have changed
    toggles_changed = Signal()  # modes and toggles (selection, planes, X-ray, multi)
    timing_changed = Signal()  # timing data (notes, cameras, poses, drawings) - panel and timeline
    frame_changed = Signal(int)  # current frame

    def __init__(self):
        super().__init__()
        from .core import selection, file
        # the session (core/session.py): the core scene, its folder and the handling
        self.scene = file.empty()
        # Quality of the display (slider in the app, × 0.25 ... 4 on the resolution of each surface; net by curvature): only
        # for what is shown and hit - brief and export build with fixed quality (read.BUILD_QUALITY)
        self.display_res, self.auto_res = 1.0, True
        self.nets = selection.DisplayNets(self.display_res, self.auto_res)  # the nets that are seen and hit
        self.selection = []  # ids of planes, stroke objects, surfaces and meshes
        self.edge_selection = []  # selected lines and pieces: ("line", object id, line id), ("seg", object id, line id, a, b)
        self.component = "edge"  # Selection mode: "point" (1), "edge" (2), "face" (3) - as in Houdini
        self.point_selection = []  # selected points ("pt", stroke_id, line_id, node) - components.py
        self.seg_selection = []  # selected sub-edges ("seg", stroke_id, line_id, a, b)
        self.pending_paste = None  # (lines, state of the core) of a pasted copy that still lies on the original
        self.select_mode = False  # S: pure selecting (edges, objects, rectangle)
        self.planes_visible = True
        self.draw_tool = "pen"  # draw mode: "pen", "brush" (A) or "eraser" (D)
        self.last_draw_tool = "pen"  # tool before the eraser (A returns to it)
        self.paint_color = (0.24, 0.23, 0.22)  # color of brush and surface tinting (RGB 0..1)
        self.recent_colors = []  # recently used colors (newest first), remembered globally
        self.board_color = None  # pen color in the note board (RGB 0..1; None = ink, follows the interface)
        self.swatch_mode = "gray"  # swatches in the bar: "gray" (grays) or "color" (recent colors)
        self.notice = None  # (text, time): short notice for the status line  # drawing aids off: still fade lines behind drawing surfaces
        self.xray = False
        self.free_upright = prefs.get("free_upright")  # free mode: upright plane instead of facing the camera
        self.extrude_surface = prefs.get("extrude_surface")  # extruding also creates surfaces (like a loft); off: lines
        self.multi_mode = False  # default: only the active surface; B / icon = multi (click collects surfaces)
        self.light_on = False  # light mode (sun): display only
        self.fog_on = False  # atmosphere (haze/fog, atmosphere.py): display only, its values belong to the scene
        self.live_outline = {}  # live review: {mesh id: (r, g, b, strength)} – the state of a part as its outline (live.py)
        self.live_tint = {}  # live review: {mesh id: (r, g, b, strength)} – the state of a part as a tint over it
        self.sun_edit = False  # edit sun: sky disc at the bottom right of the viewport

        self.cleanup_dist = CLEANUP_DIST_DEFAULT  # cleanup menu: snap distance (world units) for close gaps, weld, fuse
        self.cleanup_global = False  # cleanup menu: off = selection only, on = everything
        self.magnet = prefs.get("magnet_on")  # magnet (toolbar): stroke start/end snap to lines; off = draw freely
        self.snap_backdrop = False  # Magnet also snaps to the backdrop (only the position, no connection); off: default
        # Pressure sensitivity (graphics tablet) per tool, 0..1: 0 = pressure ignored; 1 = lightest touch 10 %,
        # firmest 200 % - pen/brush: stroke width, eraser: eraser strength
        self.pressure = {"pen": 0.0, "brush": 0.0, "eraser": 0.0}
        self.last_line_tool = "pen"  # A: pen or brush (whichever was used last)
        self.notes_mode = False  # N: third base state - create, connect, edit notes
        self.notes_from_edit = False  # ... entered from edit mode: N and Esc lead back there
        self.review_tab = False  # the Review tab (right of Shots): notes underneath, with the note board; marking there
        self.notes_visible = True  # show notes (icon at the top right)
        # Timing (fourth base state, timing.py): paint flipbook planes, set up timing cameras, timeline
        self.timing_mode = False
        self.playing = False  # timeline is playing (expensive extras like note occlusion rest then)
        self.play_requested = False  # Alt+A in the viewport: the timeline starts/stops playback
        self.timing_cam = None  # id of the selected timing camera (panel, camera row of the timeline)
        self.flip_cache = None  # (scene, frame, {plane id: frames}, {plane id: current drawing}) - frame filter
        self.active_note = None  # id of the most recently clicked note
        self.active_anchor = None  # (note id, index): clicked anchor point - only its parts light up
        self.free_draw = False  # Q: free mode - pen attaches to lines/surfaces, draws in the view plane
        self.surface_opacity = 1.0  # opacity of imported meshes (slider)
        # Show/hide (display only, top right): pencil lines, color lines (brush), painting
        self.layers_visible = {"lines": True, "brush": True, "paint": True, "surfaces": True}
        self.knot_mode = "auto"  # drag points: auto (as the line kinks at the point) | soft (always soft) | hard
        self.paint_mode = False  # paint mode (S): pen/brush paint dead strokes lying flat
        self.xray_opacity = prefs.get("xray_opacity")  # X-ray: opacity of the front layer (occluded 40 % of it)
        self.wireframe = False  # wireframe: in X-ray additionally show edges of imported meshes (overlay as in Blender)
        self.wire_opacity = prefs.get("wire_opacity")  # ... opacity of the edges, right-click on the icon
        self.material_scale = 1.0  # global material scale of the surfaces (right-click on the X-ray icon)
        self.point_scale = 1.0  # point size in edit (point/edge mode), slider in the View menu
        self.pen_px = prefs.get("pen_px")
        self.pen_world = PEN_WORLD_DEFAULT
        self.pen_world_mode = prefs.get("pen_world_mode")  # True: fixed world unit (default), False: pixels
        self.smooth = 0.0  # smooth slider 0..1 -> string radius in world units (core/shapes.smooth_radius)
        self.pen_max_world = PEN_MAX_WORLD
        self.eraser_px = prefs.get("eraser_px")
        # Snapping with Ctrl (right-click -> Snap steps ..., saved in the settings)
        self.snap_angle = SNAP_ANGLE_DEFAULT  # degrees: rotate and straight lines
        self.snap_scale = SNAP_SCALE_DEFAULT  # percent
        self.snap_move = SNAP_MOVE_DEFAULT  # world units
        self.gizmo_tool = None  # translate | rotate | scale | None
        self.gizmo_space = "world"  # world | local
        self.clipboard = None  # clipboard in core format (core/clipboard.py) - None: empty
        self.axis_mode = False  # Alt + A: gizmo moves only the pivot
        self.value_tool = None  # edit tool on: "hardness" (K) or "smooth" (J) - dragging sets the value
        # Pivot of the current selection: (selection key, point, axes or None, own axis?).
        # On first use the middle of the bounding box, then moves along; new selection or undo: anew
        self.selection_pivot = None
        self.target_cache = (None, None)
        self.points_cache = None  # (scene, points, snap key) - line ends, corners, inserted points (snapping while drawing)
        self.viewports = []
        self.current = None  # most recently used viewport (toolbar, outliner, menu act there)
