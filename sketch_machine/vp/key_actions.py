"""What the viewport's keys do: one handler per keymap action (keymap.py says which key; this file says what happens).

Viewport.keyPressEvent asks the keymap which actions the key is bound to in the current mode and calls their handler
here. A handler returns False when it does not apply right now (the next bound action, or the default, gets the key);
anything else counts as handled. Fixed keys (Space, Ctrl, Alt, Esc/Enter, the keys of a running tool) stay in the
viewport itself.
"""
import numpy as np

from PySide6.QtCore import Qt

from .. import keymap
from ..i18n import tr


def _idle(vp):
    return vp._mode is None


def _once(e):
    return not e.isAutoRepeat()


def _changed(fn):
    """Handler after which the views redraw (planes, gizmo tool, selection …)."""
    def run(vp, e):
        result = fn(vp, e)
        if result is not False:
            vp._changed()
        return result
    run.__name__ = fn.__name__
    return run


# --- Space held as a prefix (camera, new plane …) -------------------------------------------------------------------
def _space(fn):
    def run(vp, e):
        fn(vp)
        vp._changed()
    return run


SPACE = {
    "view.focus": _space(lambda vp: vp.focus_selection()),
    "view.home": _space(lambda vp: vp.home()),
    "view.new_plane": _space(lambda vp: vp.new_plane()),
    "view.new_stroke": _space(lambda vp: vp.new_stroke()),  # new stroke object (in the current group)
    "view.space": _space(lambda vp: vp._toggle_space()),
    "view.maximize": _space(lambda vp: vp.area and vp.area.toggle_maximize(vp)),
    "view.perspective": _space(lambda vp: vp.perspective_view()),
    "view.top": _space(lambda vp: vp.axis_view(np.array([0, 1.0, 0]))),
    "view.front": _space(lambda vp: vp.axis_view(np.array([0, 0, 1.0]))),
    "view.right": _space(lambda vp: vp.axis_view(np.array([1.0, 0, 0]))),
    "view.selection": _space(lambda vp: vp.selection_view()),
}


# --- every mode -------------------------------------------------------------------------------------------------------
def _undo(vp, e):
    vp.undo()


def _redo(vp, e):
    vp.redo()


def _delete_points(vp, e):
    if not _idle(vp):
        return  # (in the middle of a drag: the points are being moved)
    vp.delete_selection(hard=True)  # (Del dissolves them)


def _pen(vp, e):
    if not _idle(vp) or not _once(e):
        return None if not _once(e) else False
    tool = vp.ws.draw_tool  # pen or brush; if one of them is already on, the key switches between both
    if tool in ("pen", "brush") and not vp.select_mode and not vp.notes_mode:
        return vp.set_draw_tool("brush" if tool == "pen" else "pen")
    return vp.set_draw_tool(getattr(vp.ws, "last_line_tool", "pen"))


def _eraser(vp, e):
    if not _idle(vp) or not _once(e):
        return None if not _once(e) else False
    return vp.set_draw_tool("eraser")


def _edit(vp, e):
    if not _idle(vp):
        return False
    return vp.toggle_edit()


def _notes(vp, e):
    if not _idle(vp):
        return False
    return vp.back_from_notes() if vp.notes_mode and not vp.ws.review_tab else vp.set_notes_mode(True)


# --- drawing and edit -----------------------------------------------------------------------------------------------
@_changed
def _plane_last(vp, e):
    vp.activate_last_custom()


@_changed
def _plane_forward(vp, e):
    vp._shift_plane(vp._plane_step())


@_changed
def _plane_back(vp, e):
    vp._shift_plane(-vp._plane_step())


def _gizmo_tool(tool):
    @_changed
    def run(vp, e):
        vp.gizmo.tool = tool
        vp._paste_restore = None  # deliberately chosen: stays
        vp._leave_value_tool()  # transforming ends hardness/smoothing
        if not vp.select_mode:  # transforming exists only in selection mode
            vp.set_select_mode(True)
    return run


def _axis_mode(vp, e):
    if not vp.select_mode:
        vp.set_select_mode(True)
    return vp.set_axis_mode(not vp.ws.axis_mode)


@_changed
def _delete(vp, e):
    if not _idle(vp):
        return
    vp.delete_selection()


@_changed
def _remove(vp, e):
    if not _idle(vp):
        return
    vp.delete_selection(remove=True)


def _linked(how):
    @_changed
    def run(vp, e):
        if how == "loop" and not _idle(vp):
            return False
        vp.select_linked(how)
    return run


def _patch(vp, e):
    return vp.do_patch()


def _split_loft(vp, e):
    return vp.divide_loft()


def _value(kind, hardness=None):
    def run(vp, e):
        if not _once(e):
            return None
        if hardness is not None:
            return vp.set_hardness(hardness)
        return vp.set_value_tool(kind)
    return run


def _multi(vp, e):
    return vp.set_multi_mode(not vp.multi_mode)


def _hide(how):
    def run(vp, e):
        if not _idle(vp) or not _once(e):
            return None if not _once(e) else False
        return {"hide": vp.hide_selection, "isolate": vp.isolate_selection, "unhide": vp.unhide_all}[how]()
    return run


def _null(vp, e):
    return vp.create_null("null")


def _ungroup(vp, e):
    return vp.dissolve_null()


def _convert(vp, e):
    if _once(e):
        vp.convert_generators()


def _vsnap(vp, e):
    if _once(e):
        vp._set_vsnap(True)


def _penetrate(vp, e):
    if _once(e):
        vp._set_penetrate(True)


# --- drawing --------------------------------------------------------------------------------------------------------
def _paint_mode(vp, e):
    if not _idle(vp):
        return False
    if _once(e):
        vp.set_paint_mode(not vp.ws.paint_mode)  # paint mode on/off


def _preset_plane(index):
    @_changed
    def run(vp, e):
        vp.activate_preset(index)  # base plane by the axis you look from: side (ZY), ground (XZ), front (XY)
    return run


def _colorize(reset):
    def run(vp, e):
        return vp.colorize_surfaces(reset=reset)  # draw mode: tint the active surface
    return run


def _free(vp, e):
    return vp.set_free_draw(not vp.free_draw)


# --- edit -----------------------------------------------------------------------------------------------------------
def _component(comp):
    def run(vp, e):
        return vp.set_component(comp)  # point / edge / surface as in Houdini
    return run


def _fill(vp, e):
    return vp.do_surface()


def _loft(vp, e):
    return vp.do_loft_key()


def _extrude(vp, e):
    return vp.start_extrude()


def _slide(vp, e):
    if _once(e):
        vp._slide_key = True
        if vp.select_mode and vp.ws.component == "point":
            vp.status_changed.emit(keymap.fmt(tr("Hold {key:hold.slide}: drag selected points – they slide along "
            "their line")))


def _seethrough(vp, e):
    """Hold in Edit: see-through (X-Ray) as long as the key is down - clicks and rectangles also catch what is hidden;
    on release as before (was it on already, it stays on)."""
    if not getattr(vp, "_seethrough_key", False) and not vp.xray:
        vp._seethrough_key = True
        vp.set_xray(True)


def _seethrough_end(vp):
    if getattr(vp, "_seethrough_key", False):
        vp._seethrough_key = False
        vp.set_xray(False)


# --- notes (also over a shot note in Shots) ------------------------------------------------------------------------
def _note(action):
    def run(vp, e):
        return vp.notes_tool.key_action(action, e) or False
    return run


# --- shots ----------------------------------------------------------------------------------------------------------
def _shots(fn):
    def run(vp, e):
        if not _idle(vp):
            return False
        fn(vp, e)
    return run


def _shots_tool(tool):
    return _shots(lambda vp, e: vp.set_timing_tool(tool))


def _shots_leave(vp, e):
    vp.set_select_mode(False)  # as from the notes: back to drawing


def _first_last(last):
    def run(vp, e):
        tm = vp._shots()
        vp.set_frame(tm.end if last else tm.start)
    return run


def _play(vp, e):
    vp.ws.play_requested = not vp.ws.playing  # the timeline (timing_ui) plays
    vp.ws.timing_changed.emit()


HANDLERS = {
    "edit.undo": _undo,
    "edit.redo": _redo,
    "edit.delete_points": _delete_points,
    "tool.pen": _pen,
    "tool.eraser": _eraser,
    "mode.edit": _edit,
    "mode.notes": _notes,
    "hold.penetrate": _penetrate,
    "plane.last": _plane_last,
    "plane.forward": _plane_forward,
    "plane.back": _plane_back,
    "edit.translate": _gizmo_tool("translate"),
    "edit.rotate": _gizmo_tool("rotate"),
    "edit.scale": _gizmo_tool("scale"),
    "edit.axis_mode": _axis_mode,
    "edit.delete": _delete,
    "edit.remove": _remove,
    "select.linked": _linked("object"),
    "select.linked_all": _linked("all"),
    "select.loop": _linked("loop"),
    "surface.patch": _patch,
    "surface.split_loft": _split_loft,
    "value.hardness": _value("hardness"),
    "value.hard": _value(None, 1.0),
    "value.soft": _value(None, 0.0),
    "value.smooth": _value("smooth"),
    "draw.multi": _multi,
    "hide.hide": _hide("hide"),
    "hide.isolate": _hide("isolate"),
    "hide.unhide": _hide("unhide"),
    "object.null": _null,
    "object.ungroup": _ungroup,
    "object.convert": _convert,
    "hold.vsnap": _vsnap,
    "draw.paint_mode": _paint_mode,
    "draw.plane_side": _preset_plane(2),
    "draw.plane_ground": _preset_plane(0),
    "draw.plane_front": _preset_plane(1),
    "draw.colorize": _colorize(False),
    "draw.colorize_reset": _colorize(True),
    "draw.free": _free,
    "comp.point": _component("point"),
    "comp.edge": _component("edge"),
    "comp.face": _component("face"),
    "surface.fill": _fill,
    "surface.loft": _loft,
    "surface.extrude": _extrude,
    "hold.slide": _slide,
    "hold.seethrough": _seethrough,
    "notes.delete": _note("delete"),
    "notes.rotate": _note("rotate"),
    "notes.rename": _note("rename"),
    "shots.translate": _shots_tool("translate"),
    "shots.rotate": _shots_tool("rotate"),
    "shots.scale": _shots_tool("scale"),
    "shots.leave": _shots(_shots_leave),
    "shots.prev_frame": _shots(lambda vp, e: vp.step_frame(-1)),
    "shots.next_frame": _shots(lambda vp, e: vp.step_frame(1)),
    "shots.first_frame": _shots(_first_last(False)),
    "shots.last_frame": _shots(_first_last(True)),
    "shots.next_key": _shots(lambda vp, e: vp.jump_key(1)),
    "shots.prev_key": _shots(lambda vp, e: vp.jump_key(-1)),
    "shots.play": _shots(_play),
    "shots.onion": _shots(lambda vp, e: vp.toggle_onion()),
}
RELEASE = {
    "hold.penetrate": lambda vp: vp._set_penetrate(False),
    "hold.vsnap": lambda vp: vp._set_vsnap(False),
    "hold.slide": lambda vp: setattr(vp, "_slide_key", False),
    "hold.seethrough": _seethrough_end,
}
