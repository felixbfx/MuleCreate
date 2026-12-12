"""Reading the core for readers outside the display (wave 4a): Sketch Brief, USD and curve export, MCP.

Everything here is derived from the parts of an object and hangs on them (model.derived): world points and widths
of a line or paint stroke, the hardness along a line, its point attributes, the net of a surface (relative to the
object – the same the display draws – and in the world), the grid of a curve surface or loft in the world, the
groups above an object. No second view: no objects and no inventory here, only functions on the parts of the
core. Whoever wants to write, writes through Scene.write.

The functions live in topic modules; this package re-exports all of them, so callers keep writing read.X:
  lines      Lines and paint strokes: world points and widths, style, hardness, point attributes, local points.
  surfaces   Surfaces: shape, grid, net (relative to the object and in the world), outlines, resolution.
  hierarchy  Groups and nulls: ancestors, children, descendants, hidden state, copies (symmetry, array, instance).
  scene      Scene-wide settings: Sketch Brief task, sun and light steps, image area, shots.
  display    What the draw lists read per line object (vp/display_lists.py): border lines, outlines, hidden ids.
  lookup     Find a part by its id: owner, name, kind, shown state.
  planes     Drawing planes and flipbook planes with their drawings and images.
  meshes     Imported meshes: net, frame, matrix, normals, path.
  notes      Notes: records for arms, anchors, notes and boards; project note, positions, videos.
"""
from .lines import (  # noqa: F401
    attribute, color, corners, find_part, hardness_along, image, is_paint, line_objects, local, node_rows, order,
    part_hidden, parts, plane, points, style, virtual_plane, widths)
from .surfaces import (  # noqa: F401
    _holder, BUILD_FINE, BUILD_QUALITY, fill_outline, grid_surface, grid_world, hard_rows, has_shape, KIND_NAME,
    net, net_world, outline, resolution, ring, rows, to, without_shape)
from .hierarchy import (  # noqa: F401
    _copy_parts, _same_parts, ancestors, children, copies, descendants, is_hidden, null_color, null_kind,
    null_parameter, with_copies)
from .scene import (  # noqa: F401
    _replaced, brief, image_area, light_steps, shots, sun)
from .display import (  # noqa: F401
    associated, border_lines, hidden_ids, matrix34, outlines)
from .lookup import (  # noqa: F401
    find, kind, line, name, owner, shown)
from .planes import (  # noqa: F401
    _drawings, drawing_images, drawing_plane, flipbook_planes, note_planes, painted_images, Plane, planes)
from .meshes import (  # noqa: F401
    has_proxies, mesh_frame, mesh_matrix, mesh_missing, mesh_net, mesh_normals, mesh_path, form_part,
    proxy_twin, purpose_hidden, purpose_twin, purpose_holder, purpose_view, PURPOSE_KEY)
from .notes import (  # noqa: F401
    _anchor_sources, _board, _note, _read, _Record, all_notes, Anchor, Arm, board_image, is_shot_note, Note, note,
    note_ids, note_location, note_size, notes, part_points, PROJECT_NOTE, project_note, SHOT_NOTE, videos)
