"""Menu bar of the main window: File · Edit · Object · View · Brief · Window · Help (MENUES_EINSTELLUNGEN_VORSCHLAG §2).

Rule: File = the scene as a file · Edit = undo, clipboard, selection, preferences · Object = everything that creates
or rebuilds something in the scene · View = what you see, without changing the scene · Brief = what goes to the AI ·
Window = panels · Help = learning and diagnosis.

Keys come from the keymap (keymap.py). Menu commands of the main window get a real shortcut (Ctrl/F keys only);
viewport commands only show their key after a tab - a real shortcut would build a surface while typing a note.
"""
import math
import os
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup, QCursor, QKeySequence
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QDockWidget, QDoubleSpinBox, QHBoxLayout, QLabel,
                               QMessageBox, QSlider, QVBoxLayout, QWidget, QWidgetAction)

from . import keymap, paths, prefs, recorder, review
from .i18n import tr


# --- keys from the keymap ------------------------------------------------------------------------------------------
def bind(w, action, aid):
    """Real shortcut of a main-window command (app context), kept up to date when the keymap changes."""
    action.setShortcuts([QKeySequence(k) for k in keymap.keys(aid)])
    action.setAutoRepeat(False)  # held key: once (harbour test: Ctrl+B fired ~20x per second)
    w._key_bound.append((action, aid))
    return action


def hint(w, action, text, aid):
    """Viewport command in a menu: the key only as a hint after a tab (from the keymap, follows changes)."""
    action.setText(f"{text}\t{keymap.label(aid)}")
    w._key_hints.append((action, text, aid))
    return action


def refresh(w):
    """Keymap changed: shortcuts and hints of all menus anew."""
    for action, aid in w._key_bound:
        action.setShortcuts([QKeySequence(k) for k in keymap.keys(aid)])
    for action, text, aid in w._key_hints:
        action.setText(f"{text}\t{keymap.label(aid)}")


def _vp(w, fn):
    """Menu entry acting on the current viewport (like its key): run, then redraw."""
    def run():
        vp = w.viewport
        fn(vp)
        vp._changed()
        vp.setFocus()
    return run


# --- the menus -------------------------------------------------------------------------------------------------------
def build(w):
    w._key_bound, w._key_hints = [], []
    bar = w.menuBar()
    _file_menu(w, bar.addMenu(tr("&File")))
    _edit_menu(w, bar.addMenu(tr("&Edit")))
    _object_menu(w, bar.addMenu(tr("&Object")))
    _view_menu(w, bar.addMenu(tr("&View")))
    _brief_menu(w, bar.addMenu(tr("B&rief")))
    _window_menu(w, bar.addMenu(tr("&Window")))
    _help_menu(w, bar.addMenu(tr("&Help")))


def _command(w, menu, text, aid, slot):
    action = QAction(text, w)
    action.triggered.connect(slot)
    bind(w, action, aid)
    menu.addAction(action)
    return action


def _file_menu(w, menu):
    _command(w, menu, tr("&New"), "file.new", w.new_scene)
    _command(w, menu, tr("&Open…"), "file.open", w.open_scene)
    w.recent_menu = menu.addMenu(tr("Open &Recent"))
    w.recent_menu.aboutToShow.connect(w._fill_recent_menu)
    menu.addSeparator()
    _command(w, menu, tr("&Save"), "file.save", w.save_scene)
    _command(w, menu, tr("Save &as…"), "file.save_as", w.save_scene_as)
    w.init_project_action = menu.addAction(tr("New Mule &Project…"), w.init_project)
    w.init_project_action.setToolTip(tr("Lay out a project folder (references, recordings, assets, Mule scenes, built, "
                                        "output) and save the scene into it: brief and live folder are then found "
                                        "without asking"))
    menu.addSeparator()
    _command(w, menu, tr("&Import geometry…"), "file.import", w.import_geometry)
    export = menu.addMenu(tr("E&xport"))
    _command(w, export, tr("Scene as &USD…"), "file.export_usd", w.export_usd)
    export.addAction(tr("&Curves…"), w.export_curves)
    menu.addSeparator()
    menu.addAction(tr("Open backup folder"), w.open_backup_folder)
    menu.addSeparator()
    _command(w, menu, tr("&Quit"), "file.quit", w.close)


def _edit_menu(w, menu):
    # one history for the whole window (MainWindow.history): the viewport and the boards take the keys themselves
    # (a running tool decides), the menu and every other place arrive at MainWindow.history
    _command(w, menu, tr("&Undo"), "edit.undo", lambda: w.history(redo=False))
    _command(w, menu, tr("&Redo"), "edit.redo", lambda: w.history(redo=True))
    menu.addSeparator()
    # copy & paste: whole objects above the outliner, otherwise the selection in the viewport
    _command(w, menu, tr("&Copy"), "edit.copy", lambda: w.viewport.copy_selection(objects_only=w._over_outliner()))
    _command(w, menu, tr("&Paste"), "edit.paste", lambda: w.viewport.paste(w._paste_mode()))
    _command(w, menu, tr("&Duplicate"), "edit.duplicate", lambda: w.viewport.duplicate(w._paste_mode()))
    _command(w, menu, tr("Repeat duplicate (same &offset)"), "edit.duplicate_repeat",
             lambda: w.viewport.duplicate_repeat(w._paste_mode()))
    menu.addSeparator()
    hint(w, menu.addAction("", _vp(w, lambda vp: vp.delete_selection())), tr("&Delete (dissolve, shape stays)"),
         "edit.delete")
    hint(w, menu.addAction("", _vp(w, lambda vp: vp.delete_selection(hard=True))),
         tr("Delete Points (straight bridge)"), "edit.delete_points")
    hint(w, menu.addAction("", _vp(w, lambda vp: vp.delete_selection(remove=True))), tr("Remove (smooth again)"),
         "edit.remove")
    select = menu.addMenu(tr("&Select"))
    for text, aid, how in ((tr("Linked (in the object)"), "select.linked", "object"),
                           (tr("Linked across Objects"), "select.linked_all", "all"),
                           (tr("Loop by Net Flow"), "select.loop", "loop")):
        hint(w, select.addAction("", _vp(w, lambda vp, m=how: vp.select_linked(m))), text, aid)
    if getattr(w, "cleanup_menu", None) is not None:
        cleanup = menu.addMenu(w.cleanup_menu)  # the same menu as the Cleanup button at the top (that stays)
        cleanup.setText(tr("Cleanup"))
    menu.addSeparator()
    w.prefs_action = _command(w, menu, tr("&Preferences…"), "app.preferences", w.open_settings)


def _object_menu(w, menu):
    add = menu.addMenu(tr("&Add"))
    hint(w, add.addAction("", _vp(w, lambda vp: vp.new_plane())), tr("New Plane"), "view.new_plane")
    hint(w, add.addAction("", _vp(w, lambda vp: vp.new_stroke())), tr("New Stroke"), "view.new_stroke")
    ref = add.addMenu(tr("&Reference Object"))  # sizes to compare: person, car, house
    for name, label in paths.REFERENCES:
        ref.addAction(tr(label), lambda _=False, n=name: w.import_reference(n))
    menu.addSeparator()
    # the three ways of grouping side by side (Felix 30.11., question 4): keys unchanged
    _command(w, menu, tr("Selection to new &object"), "object.to_new_object", lambda: w.viewport.group_selection())
    hint(w, menu.addAction("", _vp(w, lambda vp: vp.create_null("null"))), tr("Group with &Null"), "object.null")
    hint(w, menu.addAction("", _vp(w, lambda vp: vp.dissolve_null())), tr("&Ungroup"), "object.ungroup")
    menu.addSeparator()
    _command(w, menu, tr("Create &instance"), "object.instance", lambda: w.viewport.create_instance())
    _command(w, menu, tr("&Real copy (objects)"), "object.real_copy",
             lambda: w.viewport.duplicate("objects", real=True))
    menu.addSeparator()
    menu.addAction(tr("&Symmetry (mirror selection)"), _vp(w, lambda vp: vp.create_null("symmetry")))
    menu.addAction(tr("&Array (multiply selection)"), _vp(w, lambda vp: vp.create_null("array")))
    hint(w, menu.addAction("", _vp(w, lambda vp: vp.convert_generators())), tr("&Convert to Geometry"),
         "object.convert")
    menu.addSeparator()
    surf = menu.addMenu(tr("&Surfaces"))
    hint(w, surf.addAction("", _vp(w, lambda vp: vp.do_surface())), tr("Fill (two points: connect)"), "surface.fill")
    hint(w, surf.addAction("", _vp(w, lambda vp: vp.do_loft_key())), tr("Loft (points: smooth line)"), "surface.loft")
    _command(w, surf, tr("Straight Loft (points: straight line)"), "surface.loft_straight",
             lambda: w.viewport.do_loft_key(straight=True))
    _command(w, surf, tr("Loft Ring (last cross-section back to the first)"), "surface.loft_ring",
             lambda: w.viewport.do_loft(wrap=True))
    hint(w, surf.addAction("", _vp(w, lambda vp: vp.do_patch())), tr("Curve surface"), "surface.patch")
    hint(w, surf.addAction("", _vp(w, lambda vp: vp.divide_loft())), tr("Split Loft"), "surface.split_loft")
    hint(w, surf.addAction("", _vp(w, lambda vp: vp.start_extrude())), tr("Extrude"), "surface.extrude")
    _command(w, surf, tr("&Round corners (points or corners of edges)"), "surface.bevel",
             lambda: w.viewport.start_bevel())
    pts = menu.addMenu(tr("&Points and Lines"))
    hint(w, pts.addAction("", _vp(w, lambda vp: vp.set_value_tool("hardness"))), tr("Hardness"), "value.hardness")
    hint(w, pts.addAction("", _vp(w, lambda vp: vp.set_hardness(1.0))), tr("Hard"), "value.hard")
    hint(w, pts.addAction("", _vp(w, lambda vp: vp.set_hardness(0.0))), tr("Soft"), "value.soft")
    hint(w, pts.addAction("", _vp(w, lambda vp: vp.set_value_tool("smooth"))), tr("Smooth"), "value.smooth")
    axis = menu.addMenu(tr("A&xis"))
    hint(w, axis.addAction("", _vp(w, _toggle_axis_mode)), tr("Axis Mode"), "edit.axis_mode")
    axis.addAction(tr("Axis to the center"), _vp(w, lambda vp: vp.place_axis("center")))
    axis.addAction(tr("Axis to the bottom center"), _vp(w, lambda vp: vp.place_axis("bottom")))
    axis.addAction(tr("Axis to the selection"), _vp(w, lambda vp: vp.place_axis("selection")))
    axis.addAction(tr("Reset axis"), _vp(w, lambda vp: vp.reset_pivot()))
    show = menu.addMenu(tr("Show/&Hide"))
    hint(w, show.addAction("", _vp(w, lambda vp: vp.hide_selection())), tr("Hide"), "hide.hide")
    hint(w, show.addAction("", _vp(w, lambda vp: vp.isolate_selection())), tr("Isolate"), "hide.isolate")
    hint(w, show.addAction("", _vp(w, lambda vp: vp.unhide_all())), tr("Unhide All"), "hide.unhide")


def _toggle_axis_mode(vp):
    if not vp.select_mode:
        vp.set_select_mode(True)
    vp.set_axis_mode(not vp.ws.axis_mode)


LENSES = (24, 35, 50, 75, 100, 135)  # mm, full frame


def _lens_menu(w, menu):
    """View → Camera → Lens: focal length of the current viewport; the framing stays, only the perspective changes."""
    group = QActionGroup(menu)
    group.setExclusive(True)
    items = {}
    for mm in LENSES:
        a = menu.addAction(f"{mm} mm", lambda mm=mm: w.viewport.set_lens(mm))
        a.setCheckable(True)
        group.addAction(a)
        items[mm] = a
    menu.addSeparator()
    own = menu.addAction(tr("Custom …"), lambda: lens_dialog(w.viewport))
    own.setCheckable(True)
    group.addAction(own)

    def show():
        vp = w.viewport
        mm = vp.lens_mm()
        hit = next((a for m, a in items.items() if abs(m - mm) < 0.05), None)
        for a in group.actions():
            a.setChecked(a is (hit or own))
            a.setEnabled(vp._look is None)  # a shot camera has its own focal length
        own.setText(tr("Custom …") if hit else tr("Custom ({0} mm) …").format(f"{mm:.0f}"))
    menu.aboutToShow.connect(show)


def lens_dialog(vp):
    """Any focal length: slider (log scale) and number, live in the viewport; Cancel restores the lens and framing."""
    if vp._look is not None:
        return vp.set_lens(vp.lens_mm())  # (only the note why not)
    pref = prefs.BY_KEY["focal_mm"]
    lo, hi = pref.lo, pref.hi
    start_mm, start_dist = vp.lens_mm(), vp.cam.dist
    dlg = QDialog(vp.window())
    dlg.setWindowTitle(tr("Lens"))
    lay = QVBoxLayout(dlg)
    row = QHBoxLayout()
    slider = QSlider(Qt.Horizontal)
    slider.setRange(0, 1000)
    slider.setMinimumWidth(260)
    box = QDoubleSpinBox()
    box.setRange(lo, hi)
    box.setDecimals(1)
    box.setSuffix(" mm")
    row.addWidget(slider, 1)
    row.addWidget(box)
    lay.addLayout(row)
    note = QLabel(tr("The framing stays – only the perspective changes. Also for new viewports."))
    note.setWordWrap(True)
    lay.addWidget(note)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    lay.addWidget(buttons)
    to_slider = lambda mm: round(1000 * math.log(mm / lo) / math.log(hi / lo))
    to_mm = lambda v: lo * (hi / lo) ** (v / 1000)

    def set_both(mm, source=None):
        for widget, value in ((slider, to_slider(mm)), (box, mm)):
            if widget is not source:
                widget.blockSignals(True)
                widget.setValue(value)
                widget.blockSignals(False)
        vp.set_lens(mm)
    slider.valueChanged.connect(lambda v: set_both(round(to_mm(v), 1), slider))
    box.valueChanged.connect(lambda mm: set_both(mm, box))
    set_both(start_mm)
    dlg.lens_slider, dlg.lens_box = slider, box  # (tests)
    vp._lens_dialog = dlg
    if dlg.exec() != QDialog.Accepted:
        vp.set_lens(start_mm, keep_framing=False)
        vp.cam.dist = start_dist
        vp.update_view()
    vp._lens_dialog = None
    return vp.lens_mm()


def _view_menu(w, menu):
    cam = menu.addMenu(tr("&Camera"))
    for text, aid, fn in (
            (tr("Perspective"), "view.perspective", lambda vp: vp.perspective_view()),
            (tr("Top"), "view.top", lambda vp: vp.axis_view(_axis(1))),
            (tr("Front"), "view.front", lambda vp: vp.axis_view(_axis(2))),
            (tr("Right"), "view.right", lambda vp: vp.axis_view(_axis(0))),
            (tr("Facing the selection"), "view.selection", lambda vp: vp.selection_view()),
            (tr("Frame Selection"), "view.focus", lambda vp: vp.focus_selection()),
            (tr("Home"), "view.home", lambda vp: vp.home())):
        hint(w, cam.addAction("", _vp(w, fn)), text, aid)
    _lens_menu(w, cam.addMenu(tr("&Lens")))
    views = menu.addMenu(tr("&Viewport"))
    hint(w, views.addAction("", lambda: w.viewport.area and w.viewport.area.toggle_maximize(w.viewport)),
         tr("Maximize"), "view.maximize")
    views.addAction(tr("Split left/right"), lambda: w.viewport.area and w.viewport.area.split(w.viewport, Qt.Horizontal))
    views.addAction(tr("Split top/bottom"), lambda: w.viewport.area and w.viewport.area.split(w.viewport, Qt.Vertical))
    close = views.addAction(tr("Close viewport"), lambda: w.viewport.area and w.viewport.area.close_viewport(w.viewport))
    views.aboutToShow.connect(lambda: close.setEnabled(bool(w.viewport.area and w.viewport.area.count() > 1)))
    menu.addSeparator()
    backdrop = menu.addMenu(tr("Look"))  # bright, dark, sky (like the row at the top right)
    backdrop.addActions(list(w.backdrop_actions.values()))
    res_box = QWidget()  # resolution of all surfaces: a number field (no longer in the top bar)
    res_lay = QHBoxLayout(res_box)
    res_lay.setContentsMargins(28, 2, 10, 4)
    res_lay.addWidget(QLabel(tr("Resolution of all surfaces")))
    res_lay.addWidget(w.res_spin)
    res_holder = QWidgetAction(menu)
    res_holder.setDefaultWidget(res_box)
    menu.addAction(res_holder)
    for action in (w.color_view_action, w.notes_visible_action, w.planes_action, w.xray_action,
                   w.wire_action):
        menu.addAction(action)
    layers = menu.addMenu(tr("Show"))  # mirror of the show/hide button next to X-Ray
    w.layer_menu_actions = {}
    for name, check in w.layer_checks.items():
        a = layers.addAction(check.text())
        a.setCheckable(True)
        a.toggled.connect(lambda on, c=check: c.setChecked(on))
        w.layer_menu_actions[name] = a
    layers.addSeparator()
    group = QActionGroup(layers)
    w.purpose_actions = {}
    for mode, text in (("render", tr("Imports: render form")), ("proxy", tr("Imports: proxy form"))):
        a = layers.addAction(text)
        a.setCheckable(True)
        a.setActionGroup(group)
        a.triggered.connect(lambda _on=False, m=mode: w.choose_purpose(m))
        w.purpose_actions[mode] = a
    layers.aboutToShow.connect(lambda: ([a.setChecked(w.layer_checks[n].isChecked())
                                         for n, a in w.layer_menu_actions.items()], w._sync_purpose()))
    menu.addSeparator()
    w.light_action = menu.addAction(tr("Light"))
    w.light_action.setCheckable(True)
    w.light_action.triggered.connect(lambda on: (w.viewport.set_light(on), w.viewport.setFocus()))
    bands = menu.addAction(tr("Light steps …"))  # slider; also via right-click on the light icon
    bands.triggered.connect(lambda: w.viewport.show_light_bands(QCursor.pos()))
    w.fog_action = menu.addAction(tr("Atmosphere"))
    w.fog_action.setCheckable(True)
    w.fog_action.triggered.connect(lambda on: (w.viewport.set_fog(on), w.viewport.setFocus()))
    atmo = menu.addAction(tr("Atmosphere …"))  # presets and sliders; also via right-click on the haze icon
    atmo.triggered.connect(lambda: w.viewport.show_atmosphere(QCursor.pos()))
    menu.aboutToShow.connect(lambda: (w.light_action.setChecked(bool(w.viewport.ws.light_on)),
                                      w.fog_action.setChecked(bool(w.viewport.ws.fog_on))))
    # (language, start animation, line colors, point size, Color Compress: Preferences → Interface / Viewport)


def _axis(i):
    import numpy as np
    v = np.zeros(3)
    v[i] = 1.0
    return v


def _brief_menu(w, menu):
    _command(w, menu, tr("Export Sketch &Brief…"), "brief.export", w.export_brief)
    menu.addSeparator()
    w.review_action = QAction(tr("Start Review Round"), w)  # deliberately without a key (F9 held: crash 14.11.)
    w.review_action.setToolTip(tr("Review Round – like the daily with your supervisor: walk through everything, talk it through in context, send it once. Your AI assistant turns it into notes and then works on its own. For the first brief and for big changes that belong together"))
    w.review_action.triggered.connect(w.toggle_review)
    menu.addAction(w.review_action)
    w.addAction(w.review_action)
    w.live_action = menu.addAction(tr("Live Review …"), w.open_live)
    w.load_new_action = menu.addAction(tr("Load New Deliveries"), lambda: w.live_panel.load_new())
    w.load_new_action.setToolTip(tr("Bring in what the agents delivered since – without starting a Live Review: no "
                                    "recording, nothing goes to them. Stops by itself when everything new is in"))
    w.load_from_action = menu.addAction(tr("Load New Deliveries From …"), lambda: w.live_panel.load_new(ask=True))
    w.load_from_action.setToolTip(tr("Load New Deliveries from a folder you choose – for a scene that has none yet, or "
                                     "another one"))
    w.watch_action = menu.addAction(tr("Watch Live Folder"))
    w.watch_action.setCheckable(True)
    w.watch_action.setToolTip(tr("New deliveries come in by themselves while the scene is open – without a review, "
                                 "nothing recorded or sent. Stays on until you switch it off"))
    w.watch_action.toggled.connect(lambda on: w.live_panel.set_watching(on))
    w.align_action = menu.addAction(tr("Align Sketch Scale to Delivery …"), lambda: w.align_sketch())
    w.align_action.setToolTip(tr("Scale the sketch evenly – the same in all directions, around the origin – to the size "
                                 "of what the agents delivered. One undo step; the delivered parts stay"))
    w.live_action.setToolTip(tr("Live Review – like a live session with your supervisor: agents build, you watch. Every click and sentence goes straight to them, like dropping a screenshot into the chat. For small corrections while it is built"))
    menu.setToolTipsVisible(True)
    menu.addSeparator()
    menu.addAction(w._review_mark_action())  # the button next to "Review" uses it too (built beforehand)
    w.review_unmark_action = QAction(tr("Undo last mark\tCtrl+Z while marking"), w)
    w.review_unmark_action.triggered.connect(lambda: w.review.undo_mark())
    w.review_unmark_action.setEnabled(False)
    menu.addAction(w.review_unmark_action)
    w._mic_menu = menu.addMenu(tr("Microphone"))
    w._mic_menu.aboutToShow.connect(lambda: w._fill_mic_menu(w._mic_menu))
    w.whisper_action = menu.addAction(tr("Set Up Transcription …"), w.open_whisper_setup)  # (the Review dropdown shows
    # only while a review runs, so it lives here too)
    menu.aboutToShow.connect(lambda: w.whisper_action.setText(
        tr("Transcription set up ✓ – set up again …") if review.whisper_python() is not None else tr("Set Up Transcription …")))
    menu.addAction(tr("Open Reviews Folder"), lambda: _open_folder(review.reviews_dir()))
    menu.addSeparator()
    menu.addAction(tr("AI Assistant Connection …"), lambda: show_connection(w))


def _window_menu(w, menu):
    outliner = w.findChild(QDockWidget, "outliner_dock")
    for dock, text in ((outliner, tr("Outliner")), (w.note_dock, tr("Note")), (w.timing_dock, tr("Shots")),
                       (w.timeline_dock, tr("Timeline")), (w.live_dock, tr("Live"))):
        action = dock.toggleViewAction()  # a check mark each: opens a closed panel again
        action.setText(text)
        menu.addAction(action)
    menu.addSeparator()
    w.pin_note_action = menu.addAction(tr("Note Board in Every Mode"))
    w.pin_note_action.setToolTip(tr("The Note panel also stays visible while drawing, painting and in Edit (like 📌 "
    "in the panel)"))
    w.pin_note_action.setCheckable(True)
    w.pin_note_action.setChecked(w._note_pinned)
    w.pin_note_action.toggled.connect(w.set_note_pinned)
    reset = menu.addAction(tr("Reset workspace"))
    reset.setToolTip(tr("Outliner, note, shots, timeline and the toolbars back in their place – even if a panel was "
                        "undocked or closed"))
    reset.triggered.connect(w.reset_workspace)


def _help_menu(w, menu):
    _command(w, menu, tr("&Manual"), "help.manual", w.show_manual)
    from . import intro
    menu.addAction(tr("&Introduction in Pictures"), lambda: intro.show_intro(w))
    menu.addAction(tr("Ask Your Own &AI (AI_HANDBOOK.md) …"), lambda: intro.show_ai_handbook(w))
    menu.addAction(tr("&Keyboard Shortcuts …"), w.show_keymap)
    menu.addSeparator()
    rec = menu.addMenu(tr("Record Session"))  # a tool for testers and videos, not a display switch
    w.rec_action = rec.addAction(tr("Start Recording"))
    w.rec_action.setToolTip(tr("Logs every input with timestamp and processing time (to review your own work)"))
    w.rec_action.triggered.connect(w.toggle_recording)
    w.rec_obs_action = rec.addAction(tr("Also Start OBS"))
    w.rec_obs_action.setToolTip(tr("Starts and stops the OBS recording too – log and video then run in sync"))
    w.rec_obs_action.setCheckable(True)
    w.rec_obs_action.setChecked(recorder.saved_obs_choice())
    w.rec_obs_action.toggled.connect(recorder.save_obs_choice)
    rec.addAction(tr("Open Recordings Folder"), lambda: _open_folder(recorder.recordings_dir()))
    menu.addSeparator()
    from . import data_info
    menu.addAction(tr("Where Mule keeps its &files …"), lambda: data_info.show(w))
    menu.addAction(tr("Check for &Updates …"), lambda: _check_updates(w))
    menu.addAction(tr("About &Mule"), lambda: show_about(w))


def _check_updates(w):
    from . import updates
    updates.check_now(w)


# --- small windows ---------------------------------------------------------------------------------------------------
def version():
    """Mule's version: the newest entry of CHANGELOG.md ("v0.99.305"), "–" if there is none."""
    try:
        with open(paths.doc_path("CHANGELOG.md"), encoding="utf-8") as f:  # (installed: next to Mule.exe)
            m = re.search(r"v\d+\.\d+\.\d+", f.read(4000))
        return m.group(0) if m else "–"
    except OSError:
        return "–"


def show_about(w):
    QMessageBox.about(w, tr("About Mule"), tr(
        "<b>Mule Create</b> {0}<br><br>3D sketches an AI builds from.<br>License: see LICENSE in the program "
        "folder.<br><a href='https://github.com/felixbfx/MuleCreate'>github.com/felixbfx/MuleCreate</a>").format(version()))


def connection_url():
    from . import mcp_server
    return f"http://127.0.0.1:{mcp_server.PORT}/mcp"


def show_connection(w):
    """Brief → AI assistant connection: the MCP address with a copy button, whether the connection is on."""
    box = QMessageBox(w)
    box.setWindowTitle(tr("AI Assistant Connection"))
    on = getattr(w, "mcp", None) is not None
    box.setText(tr("MCP address: {0}\nStatus: {1}").format(connection_url(), tr("on") if on else tr("off")))
    box.setInformativeText(tr("Enter this address as an MCP server in your AI assistant – it then sees the open "
                              "scene, can take pictures, read notes and write clarifications back."))
    copy = box.addButton(tr("Copy Address"), QMessageBox.ActionRole)
    box.addButton(QMessageBox.Close)
    w._connection_box = box  # (tests)
    box.exec()
    if box.clickedButton() is copy:
        QApplication.clipboard().setText(connection_url())


def _open_folder(path):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    os.makedirs(path, exist_ok=True)
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))
