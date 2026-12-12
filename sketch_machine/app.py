import math
import os
import sys

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QCursor, QIcon
from PySide6.QtWidgets import (QApplication, QCheckBox, QDockWidget, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QMainWindow, QMenu, QMessageBox, QSizePolicy, QSlider, QToolBar, QToolButton, QVBoxLayout,
                               QButtonGroup, QDoubleSpinBox, QWidget, QWidgetAction)

from . import theme, ui
from .note_board import NoteBoard
from .outliner import Outliner
from .core import file, hierarchy, read
from .core import precompute  # noqa: F401 – fixes the code identity of its workers at start (IDENTITY)
from .views import ViewArea
from .workspace import CLEANUP_DIST_RANGE, Workspace
from . import assoc, backup, keymap, live, menus, paths, prefs, project, recorder, review, startup
from .i18n import tr

FILE_FILTER = tr("Mule scene (*.mule *.sketch.json);;Mule scene as text (*.mulea);;JSON (*.json)")
GEOMETRY_FILTER = tr("Geometry (*.obj *.usd *.usda *.usdc *.usdz);;All files (*)")


class _Choice(QWidgetAction):
    """A row of the Review menu: bold title and a dim line that says what it is for. run None: shown, not usable."""

    def __init__(self, menu, title, text, run):
        super().__init__(menu)
        self.setText(title)
        box = QFrame()
        box.setObjectName("choice")
        box.setStyleSheet(f"QFrame#choice {{ border-radius: 4px; }} QFrame#choice:hover {{ background: {ui.ACCENT_SOFT}; }}"
                          if run else "")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(1)
        head = QLabel(title)
        head.setStyleSheet(f"font-weight: bold; color: {ui.TEXT if run else ui.TEXT_DIM};")
        line = QLabel(text)
        line.setWordWrap(True)
        line.setFixedWidth(340)
        line.setStyleSheet(f"color: {ui.TEXT_DIM}; font-size: 11px;")
        lay.addWidget(head)
        lay.addWidget(line)
        box.setAttribute(Qt.WA_Hover, bool(run))
        self.setDefaultWidget(box)
        self.setEnabled(run is not None)
        if run is not None:
            self.triggered.connect(lambda: run())
            box.mouseReleaseEvent = lambda _e: (menu.close(), self.trigger())

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        QApplication.instance().setStyleSheet(ui.STYLE)  # Anthracite + copper (also menus, tooltips, dialogs)
        self.last_brief = None  # folder of the last brief export (MCP: write_clarified writes there)
        self.ws = Workspace()
        self.ws.status_changed.connect(self.statusBar().showMessage)
        self.ws.scene_changed.connect(self._update_title)
        self.views = ViewArea(self.ws)
        self.setCentralWidget(self.views)

        self.outliner = Outliner(self.ws)
        dock = QDockWidget("Outliner", self)
        dock.setObjectName("outliner_dock")
        dock.setWidget(self.outliner.panel())  # with a search field above
        self.addDockWidget(Qt.RightDockWidgetArea, dock)  # outliner on the right, toolbar on the left
        # "Note" panel below the outliner: the active note (only in Notes mode; dockable like any panel)
        self.note_panel = NoteBoard(self.views, overlay=False, on_maximize=self._maximize_note,
                                    on_scope=self._set_note_scope, on_pin=self.set_note_pinned)
        self._note_scope = "local"
        self._note_pinned = prefs.settings().value("note_pinned", False, type=bool)
        self.note_panel.pin_button.setChecked(self._note_pinned)
        self.ws.note_panel = self.note_panel
        self.note_dock = QDockWidget(tr("Note"), self)
        self.note_dock.setObjectName("note_dock")
        self.note_dock.setWidget(self.note_panel)
        self.addDockWidget(Qt.RightDockWidgetArea, self.note_dock)
        self.splitDockWidget(dock, self.note_dock, Qt.Vertical)
        self.note_dock.hide()
        self._notes_shown = False
        self._note_dock_sized = False
        self.ws.scene_changed.connect(self._sync_note_panel)
        self.ws.scene_changed.connect(self._sync_note_overlay)
        # Shots (prototype): timeline at the bottom, Shots panel on the right - visible only in Shots mode. The panel is a
        # note board like the Note panel (Local: clicked shot note, Global: shot note of the whole scene)
        from .timing_ui import TimelinePanel
        self.timeline = TimelinePanel(self.ws)
        self.timeline_dock = QDockWidget(tr("Timeline"), self)
        self.timeline_dock.setObjectName("timeline_dock")
        self.timeline_dock.setWidget(self.timeline)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.timeline_dock)
        self.shots_panel = NoteBoard(self.views, overlay=False, on_maximize=self._maximize_shot,
                                     on_scope=self._set_shot_scope)
        self.shots_panel.pin_button.hide()
        self.shots_panel.empty.setText(tr("Click a shot note in the viewport (double-click creates one) – its "
                                          "cameras, references and texts are shown here. Global: the note for all "
                                          "shots."))
        self._shot_scope = "local"
        self.ws.shots_panel = self.shots_panel
        self.timing_dock = QDockWidget("Shots", self)
        self.timing_dock.setObjectName("timing_dock")
        self.timing_dock.setWidget(self.shots_panel)
        self.addDockWidget(Qt.RightDockWidgetArea, self.timing_dock)
        self.splitDockWidget(dock, self.timing_dock, Qt.Vertical)
        # Live review (prototype, live.py): agents deliver parts, feedback goes straight back
        from . import live, live_panel
        self.review = review.ReviewSession(self)
        self.live = live.LiveSession(self)
        self.live.said.connect(lambda text: self.statusBar().showMessage(text, 8000))
        self.live.changed.connect(self._live_changed)
        self.live.align_offer.connect(lambda k: self.align_sketch(k))
        self.live_panel = live_panel.LivePanel(self.live)
        self.live_dock = QDockWidget(tr("Live"), self)
        self.live_dock.setObjectName("live_dock")
        self.live_dock.setWidget(self.live_panel)
        self.addDockWidget(Qt.RightDockWidgetArea, self.live_dock)
        self.splitDockWidget(dock, self.live_dock, Qt.Vertical)
        self.live_dock.hide()
        self.live_bar = live_panel.LiveBar(self.live, self.views)
        self.delivery_toast = live_panel.DeliveryToast(self.live, self.views)
        self.ws.toggles_changed.connect(self._sync_timing_docks)
        self.ws.scene_changed.connect(self._sync_shots_panel)
        self.ws.timing_changed.connect(self._sync_shots_panel)

        keymap.load_at_start()  # the keymap preset of last time (Mule Default if none, or if it cannot be read)
        problem = keymap.last_problem()
        if problem:  # (the start goes on; the keymap page shows it too)
            QTimer.singleShot(0, lambda: self.statusBar().showMessage(problem, 20000))
        self._apply_display_prefs()
        self._build_toolbar()
        menus.build(self)  # File · Edit · Object · View · Brief · Window · Help (menus.py)
        self._no_auto_repeat()
        prefs.signals.changed.connect(self._pref_changed)  # Preferences window, bars: every change applies at once
        keymap.signals.changed.connect(self._keymap_changed)  # a key rebound: menus, tooltips, status follow
        self.resize(1400, 850)
        self._default_state = self.saveState()  # factory position of all panels and bars (View -> Reset workspace)
        state = prefs.settings().value("window_state")
        if state is not None:  # position of the panels (e.g. Note below the viewport)
            self.restoreState(state)
        self.note_dock.hide()
        self.timeline_dock.hide()
        self.timing_dock.hide()
        self.live_dock.hide()
        self.recorder = recorder.Recorder(self)
        self._rec_label = QLabel()
        self._rec_label.setStyleSheet("color: #d23c3c; font-weight: bold; padding: 0 8px;")
        self._rec_label.hide()
        self.statusBar().addPermanentWidget(self._rec_label)
        self._delivery_label = QLabel()  # live review: the last delivery, on the right
        self._delivery_label.setStyleSheet("color: #33ad52; padding: 0 8px;")
        self._delivery_label.hide()
        self.statusBar().addPermanentWidget(self._delivery_label)
        self.live.delivered.connect(self._live_delivered)
        self._rec_timer = QTimer(self)
        self._rec_timer.setInterval(500)
        self._rec_timer.timeout.connect(self._update_rec_label)
        self.recorder.changed.connect(self._recorder_changed)
        self.review.changed.connect(self._review_changed)
        self.review.transcribed.connect(self._review_transcribed)
        self.review.marked.connect(self._review_marked)
        self.review.unmarked.connect(self._review_unmarked)
        self.review.aiming.connect(self._review_aiming)
        self.review.marking_changed.connect(self._review_marking)
        self.review_sender = review.ReviewSender(self, self.review)
        self.review_sender.state.connect(self._style_review)
        self.review_sender.done.connect(self._review_sent)
        self._send_frame = 0
        self._send_spin = QTimer(self, interval=150)
        self._send_spin.timeout.connect(self._spin_send)
        self.viewport.emit_status()
        if self._note_pinned:
            QTimer.singleShot(0, self._sync_note_panel)
        # automatic backup (settings: on/off, interval; "backups" folder next to the scene)
        self._backup_hash = None
        self._backup_timer = QTimer(self)
        self._backup_timer.timeout.connect(self._backup_when_idle)
        self._restart_backup_timer()
        self._update_title()
        self.viewport.setFocus()

    # --- Backup, recently opened, settings ---
    def _restart_backup_timer(self):
        self._backup_timer.stop()
        if backup.enabled():
            self._backup_timer.start(backup.minutes() * 60 * 1000)

    def _backup_when_idle(self):
        """Backup from the timer: never in the middle of a stroke or drag (in large scenes it takes noticeable time) - while
        a mouse button is pressed, try again shortly."""
        if QApplication.mouseButtons() != Qt.NoButton:
            QTimer.singleShot(500, self._backup_when_idle)
            return
        self.auto_backup(wait=False)

    def _backup_collect(self):
        """Collect the result of the background backup (every 200 ms until it is there)."""
        from . import scenefile
        box = self.__dict__.get("_backup_box")
        if box is None:
            return
        errors = scenefile.WRITER.take_errors()
        if errors:
            self._backup_box = None
            self.statusBar().showMessage(tr("Backup failed: {0}").format(errors[0]), 8000)
            return
        if not box:
            QTimer.singleShot(200, self._backup_collect)
            return
        self._backup_box = None
        target, digest = box[0]
        if self.__dict__.get("_backup_scene") is self.viewport.scene:  # (meanwhile a different scene: its state counts anew)
            self._backup_hash = digest
        self._backup_scene = None
        if target:
            self.statusBar().showMessage(tr("Backup: {0}").format(target), 4000)

    def auto_backup(self, wait=True):
        """Backup of the scene if it was changed since saving or the last backup -> file or None.
        wait=False (the timer): packed at once, written in the background – _backup_collect collects the result.
        The open boards are read, never committed: the backup is no undo step and rebuilds nothing (note_board.pending)."""
        from .note_board import pending_boards
        scene = self.viewport.scene
        boards = pending_boards(self.viewport)
        if not scene.dirty and not boards:
            return None
        if not wait:
            if self.__dict__.get("_backup_box") is not None:
                return None  # the previous backup is still writing
            box = self._backup_box = []
            self._backup_scene = scene
            try:
                backup.write_async(scene, scene.location, {"views": self.views.state()}, self._backup_hash,
                                   lambda target, digest: box.append((target, digest)), boards=boards)
            except OSError as exc:
                self._backup_box = None
                self.statusBar().showMessage(tr("Backup failed: {0}").format(exc), 8000)
                return None
            QTimer.singleShot(200, self._backup_collect)
            return None
        try:
            target, self._backup_hash = backup.write(scene, scene.location, {"views": self.views.state()}, self._backup_hash,
                                                     boards=boards)
        except OSError as exc:
            self.statusBar().showMessage(tr("Backup failed: {0}").format(exc), 8000)
            return None
        if target:
            self.statusBar().showMessage(tr("Backup: {0}").format(target), 4000)
        return target

    def _fill_recent_menu(self):
        menu = self.recent_menu
        menu.clear()
        items = backup.recent()
        for path in items:
            name = os.path.basename(path)
            menu.addAction(f"{name}  —  {os.path.dirname(path)}", lambda p=path: self.open_recent(p))
        if not items:
            menu.addAction(tr("(none yet)")).setEnabled(False)
        menu.addSeparator()
        menu.addAction(tr("Clear list"), backup.clear_recent).setEnabled(bool(items))
        menu.addAction(tr("Open backup folder"), self.open_backup_folder)

    def open_recent(self, path):
        if not os.path.isfile(path):
            QMessageBox.warning(self, tr("Open failed"), tr("The file no longer exists:\n{0}").format(path))
            return
        if self._confirm_discard():
            self.load_path(path)

    def open_backup_folder(self):
        folder = backup.folder_for(self.location)
        os.makedirs(folder, exist_ok=True)
        _open_folder(folder)

    def open_settings(self, page=None):
        """Edit → Preferences… (prefs_window.py): one window, pages on the left; changes apply at once."""
        if getattr(self, "prefs_window", None) is None:
            from .prefs_window import PreferencesWindow
            self.prefs_window = PreferencesWindow(self)
        self.prefs_window.open_page(page or prefs.PAGES[self.prefs_window.pages.currentRow()])
        return self.prefs_window

    def _keymap_changed(self):
        """The keymap changed (preset, a key rebound): menu shortcuts and hints, tooltips and the status line anew."""
        menus.refresh(self)
        self._no_auto_repeat()  # (an action with a key now: a held key triggers it once)
        self.outliner.rebuild()  # (tooltips with keys)
        self.viewport.emit_status()

    def _apply_display_prefs(self):
        """At the start: what the preferences say about the look (line colors, point size, Color Compress)."""
        for key in ("pencil_color", "chalk_color"):
            self._pref_changed(key, prefs.get(key), redraw=False)
        self.ws.point_scale = prefs.get("point_scale")
        theme.COLOR_COMPRESS = prefs.get("color_compress")

    def _pref_changed(self, key, value, redraw=True):
        """A setting changed (Preferences window, a bar, a reset): apply it at once and keep the bars in step."""
        vps = self.ws.viewports
        if key in ("pencil_color", "chalk_color"):
            name = "pencil" if key == "pencil_color" else "chalk"
            if isinstance(value, str) and len(value) == 7:
                theme.set_stroke_colors(**{name: tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))})
            else:
                theme.set_stroke_colors(**{name: theme.PENCIL_DEFAULT if name == "pencil" else theme.CHALK_DEFAULT})
            if redraw:
                for vp in vps:
                    vp._changed()
        elif key == "viewport_backdrop" and theme.backdrop() != value:
            self._set_backdrop(value, persist=False)
        elif key == "color_view" and self.color_view_action.isChecked() != value:
            self._set_color_view(value, persist=False)
        elif key in ("color_compress", "point_scale"):
            if key == "color_compress":
                theme.COLOR_COMPRESS = value
            else:
                self.ws.point_scale = value
            for vp in vps:
                vp.update()
        elif key == "surface_res":
            _set_quiet(self.res_spin, float(value))
            self.viewport.set_display_resolution(value)
        elif key == "material_scale":
            _set_quiet(self.material_slider, round(math.log10(max(value, 0.1)) * 100))
            self.viewport.set_material_scale(value)
        elif key.startswith("pressure_"):
            self.ws.pressure[key[len("pressure_"):]] = value
            self._sync_toggles()
        elif key in ("snap_angle", "snap_scale", "snap_move"):
            setattr(self.ws, key, value)
        elif key == "pen_max_world":
            self.viewport.set_pen_max_world(value)
        elif key == "cleanup_dist":
            self.ws.cleanup_dist = value
            self._show_cleanup_dist()
        elif key in ("backup_on", "backup_minutes"):
            self._restart_backup_timer()
        elif key == "recorder_obs" and getattr(self, "rec_obs_action", None) is not None:
            _set_quiet(self.rec_obs_action, value)
        elif key == "xray_opacity":
            _set_quiet(self.opacity_slider, round(value * 100))
            self.viewport.set_xray_opacity(value)
        elif key == "wire_opacity":
            _set_quiet(self.wire_slider, round(value * 100))
            self.viewport.set_wire_opacity(value)
        elif key == "pen_world_mode":
            self.viewport.set_pen_world_mode(value)
            self.viewport.emit_status()
        elif key in ("extrude_surface", "free_upright"):
            setattr(self.ws, key, value)
        elif key == "snap_backdrop":
            _set_quiet(self.snap_all_action, value)
            _set_quiet(self.snap_own_action, not value)
            self.viewport.set_snap_backdrop(value)
            self.magnet_action.setIcon(ui.icon("magnet_all" if value else "magnet"))
        elif key == "key_tips":
            keymap.refresh_texts()

    @property
    def viewport(self):
        """The most recently used viewport: menu, toolbar and outliner act there."""
        return self.ws.current

    # --- UI ---
    def _show_cleanup_dist(self):
        lo, hi = CLEANUP_DIST_RANGE
        _set_quiet(self.cleanup_dist_slider, round(math.log(self.ws.cleanup_dist / lo) / math.log(hi / lo) * 100))
        self.cleanup_dist_value.setText(_length_text(self.ws.cleanup_dist))

    def show_manual(self):
        """Manual (Help -> Manual, F1) - opens at the tab of the current mode."""
        if getattr(self, "_manual", None) is None:
            from .manual import ManualWindow
            self._manual = ManualWindow(self)
        vp = self.viewport
        self._manual.open_at("Shots" if vp.timing_mode else tr("Notes") if vp.notes_mode else "Edit" if vp.select_mode
                             else tr("Draw"))

    def show_keymap(self):
        """Help → Keyboard shortcuts: the Keymap page of the preferences."""
        return self.open_settings(prefs.KEYMAP)

    def history(self, redo=False):
        """Undo/redo of the Edit menu – one history for the whole window, redo reachable wherever undo is (Felix' hand
        test 30.11.: a panel that became empty on undo swallowed redo). The viewport and the boards take Ctrl+Z/Y
        themselves (ShortcutOverride: a running tool decides), text fields have their own; everything else arrives here.
        Focus in a board (overlay, Note or Shots panel): the board serves the history (it first adopts what the artist
        did on it, afterwards it shows the new state) – otherwise the viewport."""
        from .note_board import NoteBoard
        w = QApplication.focusWidget()
        while w is not None and not isinstance(w, NoteBoard):
            w = w.parentWidget()
        if w is not None and w.vp is not None:
            return w.undo(redo=redo)
        self.commit_boards()  # (like the board itself: what is on the open boards first – otherwise their next
        # commit would write over what was undone, and redo would be gone)
        (self.viewport.redo if redo else self.viewport.undo)()

    def commit_boards(self):
        """What the artist did on the open boards (large board, Note and Shots panel) into the scene – before saving,
        exporting, undo, closing (note_board.commit_open_boards: the one way to all boards). A commit never closes the
        open step of a running gesture (G5: closing mid-tool merged the boards into it): the gesture ends first, taken
        over as when its input is withdrawn (Viewport.gesture_end); a step still open after that belongs to someone
        else, and the boards wait."""
        from .note_board import commit_open_boards
        for v in self.ws.viewports:
            v.gesture_end()
        if self.viewport.scene.core.open:
            return
        commit_open_boards(self.viewport)

    def _over_outliner(self):
        o = self.outliner
        return o.isVisible() and o.rect().contains(o.mapFromGlobal(QCursor.pos()))

    def _paste_mode(self):
        return "objects" if self._over_outliner() else "elements"

    def _build_toolbar(self):
        settings = prefs.settings()  # (internal: recent colors)
        for attr in ("snap_angle", "snap_scale", "snap_move"):  # snap steps (Preferences → Input & Navigation)
            setattr(self.ws, attr, prefs.get(attr))
        vp_focus = lambda: self.viewport.setFocus()

        def act(icon_name, tip, checkable=True, text=None, group=None):
            a = QAction(ui.icon(icon_name) if icon_name else QIcon(), text or tip.split(":")[0], self, checkable=checkable)
            keymap.bind_text(a, "setToolTip", tip)  # (keys in it follow the keymap)
            if group is not None:
                group.addAction(a)
            return a

        # --- top: base state Draw | Select, on the right globals ---
        top = QToolBar(tr("Mode"), self)
        top.setObjectName("modes")
        top.setMovable(False)
        top.setToolButtonStyle(Qt.ToolButtonTextOnly)
        modes = QActionGroup(self)
        self.draw_mode_action = QAction(tr("Draw"), self, checkable=True, checked=True)
        keymap.bind_text(self.draw_mode_action, "setToolTip", keymap.fmt(tr('Draw: pen/brush ({key:tool.pen}), '
        'eraser ({key:tool.eraser}), '
        '{key:draw.colorize} colors the active '
        'surface – {key:mode.edit} switches to '
        'Edit')))
        self.select_action = QAction("Edit", self, checkable=True)
        keymap.bind_text(self.select_action, "setToolTip", keymap.fmt(tr('Edit: select, transform, fill, extrude '
        '({key:mode.edit} switches, as in Blender)')))
        self.notes_mode_action = QAction(tr("Notes"), self, checkable=True)
        keymap.bind_text(self.notes_mode_action, "setToolTip", keymap.fmt(tr('Notes ({key:mode.notes}): headings in '
        'space, with leader lines to lines and '
        'points, each backed by a note board '
        'with text and images – local prompts')))
        self.timing_mode_action = QAction("Shots", self, checkable=True)
        self.timing_mode_action.setToolTip(tr("Shots (prototype): paint flipbook layers over time, shot notes with "
        "cameras – no keyframe animation"))
        self.review_tab_action = QAction(tr("Review"), self, checkable=True)
        self.review_tab_action.setToolTip(tr("Review: look at what was built and say what you want – a Review Round "
                                             "(the daily: everything in context, sent once) or a Live Review (agents build, "
                                             "every click goes straight to them). The note board stays beside the view"))
        for a in (self.draw_mode_action, self.select_action, self.notes_mode_action, self.timing_mode_action):
            modes.addAction(a)
            top.addAction(a)
        top.addSeparator()  # making on the left, looking and answering on the right
        modes.addAction(self.review_tab_action)
        top.addAction(self.review_tab_action)
        self.review_tab_action.triggered.connect(lambda: (self.viewport.set_review_tab(True), vp_focus()))
        self.timing_mode_action.triggered.connect(lambda: (self.viewport.set_timing_mode(True), vp_focus()))
        self.draw_mode_action.triggered.connect(lambda: (self.viewport.set_select_mode(False), vp_focus()))
        self.select_action.triggered.connect(lambda: (self.viewport.set_select_mode(True), vp_focus()))
        self.draw_mode_action.triggered.connect(lambda: (self.viewport.set_notes_mode(False), vp_focus()))
        self.notes_mode_action.triggered.connect(lambda: (self.viewport.set_notes_mode(True), vp_focus()))
        self._build_cleanup_menu(top)
        self._build_review_button(top)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        top.addWidget(spacer)
        top.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.planes_action = act("planes", tr("Show/hide drawing aids: own planes and drawing surfaces"))
        self.planes_action.setChecked(True)
        self.planes_action.toggled.connect(lambda on: self.viewport.set_planes_visible(on))
        self.xray_action = act("xray", tr("See-through (X-Ray): everything semi-transparent, hidden parts softly "
        "visible – in Edit clicks and rectangles also select what is hidden. Right-click: opacity, material"),
                               text=tr("See-through (X-Ray)"))
        self.xray_action.toggled.connect(lambda on: self.viewport.set_xray(on))
        self.wire_action = act("wire", tr("Wireframe: in see-through adds the edges of imported meshes – right-click: "
                                          "opacity"), text=tr("Wireframe"))
        self.wire_action.toggled.connect(lambda on: (self.viewport.set_wireframe(on), vp_focus()))
        self.wire_slider = QSlider(Qt.Horizontal)
        self.wire_slider.setRange(0, 100)
        self.wire_slider.setValue(round(self.ws.wire_opacity * 100))
        self.wire_slider.setFixedWidth(140)
        self.wire_slider.setToolTip(tr("Wireframe: edge opacity"))
        self.wire_slider.valueChanged.connect(lambda v: prefs.put("wire_opacity", v / 100))
        self.wire_menu = QMenu(self)
        wire_box = QWidget()
        wire_lay = QHBoxLayout(wire_box)
        wire_lay.setContentsMargins(10, 6, 10, 6)
        wire_label = QLabel()
        wire_label.setPixmap(ui.icon("wire").pixmap(18, 18))
        wire_lay.addWidget(wire_label)
        wire_lay.addWidget(self.wire_slider)
        wire_holder = QWidgetAction(self)
        wire_holder.setDefaultWidget(wire_box)
        self.wire_menu.addAction(wire_holder)
        # X-Ray opacity: right-click on the X-Ray icon
        self.opacity_slider = QSlider(Qt.Horizontal)
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(round(self.ws.xray_opacity * 100))  # (saved: Preferences → Viewport)
        self.opacity_slider.setFixedWidth(140)
        self.opacity_slider.setToolTip(tr("X-Ray: opacity of the front layer (hidden parts 40 % of it)"))
        self.opacity_slider.valueChanged.connect(lambda v: prefs.put("xray_opacity", v / 100))
        self.mesh_menu = QMenu(self)
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(10, 6, 10, 6)
        mesh_label = QLabel()
        mesh_label.setPixmap(ui.icon("xray").pixmap(18, 18))
        lay.addWidget(mesh_label)
        lay.addWidget(self.opacity_slider)
        holder = QWidgetAction(self)
        holder.setDefaultWidget(box)
        self.mesh_menu.addAction(holder)
        # material scale of the surfaces (logarithmic 1/10 ... 10, middle = 1)
        mat_box = QWidget()
        mat_lay = QHBoxLayout(mat_box)
        mat_lay.setContentsMargins(10, 6, 10, 6)
        mat_lay.addWidget(QLabel("Material"))
        self.material_slider = QSlider(Qt.Horizontal)
        self.material_slider.setRange(-100, 100)
        self.material_slider.setFixedWidth(140)
        self.material_slider.setToolTip(tr("Material scale of the surfaces: left finer, right coarser (display only)"))
        start = prefs.get("material_scale")
        self.material_slider.setValue(round(math.log10(max(start, 0.1)) * 100))
        self.viewport.set_material_scale(start)
        self.material_slider.valueChanged.connect(lambda v: prefs.put("material_scale", 10 ** (v / 100)))
        mat_lay.addWidget(self.material_slider)
        mat_holder = QWidgetAction(self)
        mat_holder.setDefaultWidget(mat_box)
        self.mesh_menu.addAction(mat_holder)
        # viewport quality: resolution of all surfaces (x 0.25 ... 4, logarithmic, middle = 1), saved per machine -
        # at the top of the bar
        # a number field (Felix 10.12.: typed, not slid), in the View menu - applied when the number is confirmed
        self.res_spin = QDoubleSpinBox()
        self.res_spin.setRange(0.25, 4.0)
        self.res_spin.setSingleStep(0.25)
        self.res_spin.setDecimals(2)
        self.res_spin.setPrefix("× ")
        self.res_spin.setKeyboardTracking(False)  # (recompute all surfaces only for the finished number)
        self.res_spin.setToolTip(tr("Resolution of all surfaces (viewport quality): multiplies each surface's "
        "slider in the Outliner. Displayed mesh only – the shape stays, curves are "
        "recalculated each time. The export has its own slider."))
        start = prefs.get("surface_res")
        self.res_spin.setValue(start)
        self.viewport.set_display_resolution(start)
        self.res_spin.valueChanged.connect(lambda v: prefs.put("surface_res", float(v)))
        # viewport background: drawing paper, chalkboard or sky - the look button at the top right (_build_look_switch)
        # and View -> Look
        backdrops = QActionGroup(self)
        self.backdrop_actions = {}
        for name, icon_name, tip in (
                ("paper", "sun", tr("Drawing paper: light viewport with pencil strokes")),
                ("chalk", "moon", tr("Chalkboard: dark viewport with chalk strokes (surfaces stay the same)")),
                ("sky", "sky", tr("Sky: the sky of the scene's sun behind everything – low sun, evening sky"))):
            a = act(icon_name, tip, group=backdrops)
            a.triggered.connect(lambda _=False, n=name: (self._set_backdrop(n), vp_focus()))
            self.backdrop_actions[name] = a
        self.color_view_action = act("palette", tr("Color view: surfaces and brush in color – off: everything black "
        "and white"), text=tr("Color view"))
        self.color_view_action.setChecked(prefs.get("color_view"))
        theme.COLOR_VIEW = self.color_view_action.isChecked()
        self.color_view_action.toggled.connect(lambda on: (self._set_color_view(on), vp_focus()))
        self.notes_visible_action = act("note", tr("Show/hide notes"), text=tr("Notes"))
        self.notes_visible_action.setChecked(True)
        self.notes_visible_action.toggled.connect(lambda on: (self.viewport.set_notes_visible(on), vp_focus()))
        # right side as before v0.99.346 (Felix 10.12.: the Display menu hid too much) - what is shown, how it is
        # shown, resolution, then the look
        for a in (self.notes_visible_action, self.planes_action, self.xray_action, self.wire_action):
            top.addAction(a)
        self._build_layers_button(top)
        top.addWidget(self._build_purpose_switch())
        for a, menu in ((self.xray_action, self.mesh_menu), (self.wire_action, self.wire_menu)):
            b = top.widgetForAction(a)
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda pos, b=b, m=menu: m.popup(b.mapToGlobal(pos)))
        top.addSeparator()
        top.addAction(self.color_view_action)
        top.addWidget(self._build_look_switch())
        self._set_backdrop(self._stored_backdrop(), persist=False)
        self.addToolBar(Qt.TopToolBarArea, top)
        for a in top.actions():  # buttons with an icon show only the icon, mode switches only text
            w = top.widgetForAction(a)
            if w is not None and a in (self.draw_mode_action, self.select_action, self.notes_mode_action,
                                       self.review_tab_action):
                w.setToolButtonStyle(Qt.ToolButtonTextOnly)

        # --- left: toolbar, depending on the mode ---
        rail = QToolBar(tr("Tools"), self)
        rail.setObjectName("rail")
        rail.setMovable(False)
        rail.setOrientation(Qt.Vertical)
        rail.setIconSize(QSize(26, 26))
        rail.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.rail = rail
        self.draw_items, self.select_items = [], []

        def add(items, *things):
            for t in things:
                if isinstance(t, QAction):
                    rail.addAction(t)
                    items.append(t)
                else:
                    items.append(rail.addWidget(t))

        def sep(items):
            items.append(rail.addSeparator())

        tools = QActionGroup(self)
        self.draw_action = act("pen", keymap.fmt(tr('Pen ({key:tool.pen} – {key:tool.pen} again: brush)')), group=tools)
        self.brush_action = act("brush", keymap.fmt(tr('Brush ({key:tool.pen} – {key:tool.pen} again: pen): draws '
        'like the pen, in color with an oil-brush texture')), group=tools)
        self.brush_action.triggered.connect(lambda: (self.viewport.set_draw_tool("brush"), vp_focus()))
        self.draw_action.setChecked(True)
        self.erase_action = act("eraser", keymap.fmt(tr('Eraser ({key:tool.eraser}): lines and paint, Ctrl lines '
        'only, {key:hold.penetrate} through everything')), group=tools)
        self.draw_action.triggered.connect(lambda: (self.viewport.set_draw_tool("pen"), vp_focus()))
        self.erase_action.triggered.connect(lambda: (self.viewport.set_draw_tool("eraser"), vp_focus()))
        self.paint_mode_action = act("paintmode", keymap.fmt(tr('Paint mode ({key:draw.paint_mode}): pen and brush '
        'lay color flat on the surface – no editable lines, '
        'the newest stroke is on top')))
        self.paint_mode_action.toggled.connect(lambda on: (self.viewport.set_paint_mode(on), vp_focus()))
        self.free_action = act("free", keymap.fmt(tr('Free mode ({key:draw.free}): start on a line or a surface, '
        'draws in the camera-facing plane through that point')))
        self.free_action.toggled.connect(lambda on: (self.viewport.set_free_draw(on), vp_focus()))
        self.multi_action = act("multi", keymap.fmt(tr('Multi ({key:draw.multi}): draw on several surfaces at once – '
        'a click adds/removes surfaces, a click on empty space clears '
        'the set. Off (default): active surface only, a click '
        'switches it')))
        self.multi_action.toggled.connect(lambda on: self.viewport.set_multi_mode(on))
        self.magnet_action = act("magnet", tr("Magnet: stroke start and end snap to lines (snap radius in pixels) – "
        "off: draw freely"))
        self.magnet_action.setChecked(self.ws.magnet)  # (Preferences → Drawing: magnet at the start)
        self.magnet_action.toggled.connect(lambda on: (self.viewport.set_magnet(on), vp_focus()))
        add(self.draw_items, self.draw_action, self.brush_action, self.erase_action)
        sep(self.draw_items)
        # switches that modify the tools (not tools themselves): paint mode, Free, Multi, Magnet
        add(self.draw_items, self.paint_mode_action, self.free_action, self.multi_action, self.magnet_action)
        # Right-click on the magnet: what it snaps to (backdrop is off, can be switched on – Felix 11.11.)
        self.magnet_menu = QMenu(self)
        snap_group = QActionGroup(self)
        self.snap_own_action = QAction(tr("Edited objects only"), self, checkable=True, checked=True)
        self.snap_all_action = QAction(tr("Backdrop too (position only, no connection)"), self, checkable=True)
        for a in (self.snap_own_action, self.snap_all_action):
            snap_group.addAction(a)
            self.magnet_menu.addAction(a)
        self.snap_all_action.setChecked(prefs.get("snap_backdrop"))
        self.viewport.set_snap_backdrop(prefs.get("snap_backdrop"))
        self.snap_all_action.toggled.connect(self._set_snap_backdrop)
        magnet_button = self.rail.widgetForAction(self.magnet_action)
        if magnet_button is not None:
            magnet_button.setContextMenuPolicy(Qt.CustomContextMenu)
            magnet_button.customContextMenuRequested.connect(
                lambda pos: self.magnet_menu.popup(magnet_button.mapToGlobal(pos)))
        sep(self.draw_items)
        # tool options: pen/brush = Smooth
        self.smooth_slider = self._rail_slider(tr("Smooth: the pen tip trails behind the cursor on a string – its radius in world units, 1 mm to 10 m (0 = off)"))
        self.smooth_slider.valueChanged.connect(lambda v: self.viewport.set_smooth(v / 100))
        self.viewport.set_pen_max_world(prefs.get("pen_max_world"))
        smooth_icon = QLabel()
        smooth_icon.setPixmap(ui.icon("smooth").pixmap(20, 20))
        smooth_icon.setToolTip(self.smooth_slider.toolTip())
        smooth_icon.setAlignment(Qt.AlignCenter)
        self.pen_options = [smooth_icon, self.smooth_slider]
        # color (brush, tinting surfaces with F): current color -> color wheel with the recent colors
        recent = settings.value("recent_colors", [], type=list) or []
        self.ws.recent_colors = [tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)) for h in recent
                                 if isinstance(h, str) and len(h) == 7][:theme.RECENT_COLORS]
        self.color_action = QAction(self)
        keymap.bind_text(self.color_action, "setToolTip", keymap.fmt(tr('Color of brush and surfaces '
        '({key:draw.colorize} in draw mode colors) – '
        'click: color wheel and recent colors')))
        self.color_action.triggered.connect(self._open_color_popup)
        self.swap_action = act("swap", tr("Switch swatches: grays ⇄ recently used colors"), checkable=False)
        self.swap_action.triggered.connect(self._swap_swatches)
        self.tone_actions = []
        tone_group = QActionGroup(self)
        for k in range(len(theme.GRAY_TONES)):
            a = QAction(self, checkable=True, checked=k == 0)
            a.triggered.connect(lambda _=False, i=k: (self._pick_swatch(i), vp_focus()))
            tone_group.addAction(a)
            self.tone_actions.append(a)
        self._color_popup = None
        # pressure sensitivity (graphics tablet) per tool, saved in the settings
        for tool in self.ws.pressure:
            self.ws.pressure[tool] = prefs.get(f"pressure_{tool}")
        self.pressure_slider = self._rail_slider(tr("Pressure sensitivity"))
        self.pressure_slider.valueChanged.connect(self._set_pressure)
        pressure_icon = QLabel()
        pressure_icon.setPixmap(ui.icon("pressure").pixmap(20, 20))
        pressure_icon.setAlignment(Qt.AlignCenter)
        self.pressure_icon = pressure_icon
        option_items = []
        for wdg in self.pen_options:
            option_items.append(rail.addWidget(wdg))
        self.pen_option_items = option_items[:]
        rail.addAction(self.color_action)  # only the current color; grays/recent colors in the color wheel (swatches gone)
        self.tone_items = [self.color_action]
        self._refresh_swatches()
        self.pressure_items = [rail.addWidget(self.pressure_icon), rail.addWidget(self.pressure_slider)]
        self.draw_items += self.pen_option_items + self.pressure_items  # color: always visible

        transforms = QActionGroup(self)
        transforms.setExclusionPolicy(QActionGroup.ExclusionPolicy.ExclusiveOptional)
        self.transform_actions = {}
        for tool, name, tip in (("translate", "translate", keymap.fmt(tr('Move ({key:edit.translate})'))), ("rotate", "rotate", keymap.fmt(tr('Rotate ({key:edit.rotate})'))),
                                ("scale", "scale", keymap.fmt(tr('Scale ({key:edit.scale})')))):
            a = act(name, tip, group=transforms)
            a.triggered.connect(lambda on, t=tool: (self.viewport.set_transform_tool(t if on else None), vp_focus()))
            self.transform_actions[tool] = a
        self.axis_action = act("axis", keymap.fmt(tr('Axis mode ({key:edit.axis_mode}): the gizmo moves/rotates only '
        'the pivot of the selection')))
        self.axis_action.toggled.connect(lambda on: self.viewport.set_axis_mode(on))
        # Right-click on the axis button: where the axis of the selected object belongs (Felix 11.11.)
        self.axis_menu = QMenu(self)
        self.axis_menu.addAction(tr("Axis to the center"), lambda: self.viewport.place_axis("center"))
        self.axis_menu.addAction(tr("Axis to the bottom center"), lambda: self.viewport.place_axis("bottom"))
        self.axis_menu.addAction(tr("Axis to the selection"), lambda: self.viewport.place_axis("selection"))
        self.axis_menu.addAction(tr("Reset axis"), lambda: self.viewport.reset_pivot())
        axis_button = self.rail.widgetForAction(self.axis_action)
        if axis_button is not None:
            axis_button.setContextMenuPolicy(Qt.CustomContextMenu)
            axis_button.customContextMenuRequested.connect(
                lambda pos: self.axis_menu.popup(axis_button.mapToGlobal(pos)))
        self.local_action = act("local", keymap.fmt(tr('Align local instead of world ({key:view.space} cycles world, '
        'local, camera)')))
        self.local_action.toggled.connect(lambda on: (self.viewport.set_local_space(on), vp_focus()))
        add(self.select_items, *self.transform_actions.values())
        sep(self.select_items)
        self.view_space_action = act("view_space", keymap.fmt(tr('Align from view: axes follow the camera, for move, '
        'rotate and scale ({key:view.space} cycles world, '
        'local, camera)')))
        self.view_space_action.toggled.connect(lambda on: (self.viewport.set_view_space(on), vp_focus()))
        add(self.select_items, self.axis_action, self.local_action, self.view_space_action)
        sep(self.select_items)
        comp_group = QActionGroup(self)
        self.component_actions = {}
        for key, (comp, tip) in enumerate((
                ("point", keymap.fmt(tr('Select points ({key:comp.point}): line ends and corners; connected lines '
                'deform softly along'))),
                ("edge", keymap.fmt(tr('Select edges ({key:comp.edge}): lines or pieces between two points'))),
                ("face", keymap.fmt(tr('Select surfaces ({key:comp.face}): surfaces (double-click: with the lines on '
                'them)')))), start=1):
            a = act(comp, tip, group=comp_group)
            a.setChecked(comp == "edge")
            a.triggered.connect(lambda _=False, c=comp: (self.viewport.set_component(c), vp_focus()))
            self.component_actions[comp] = a
        add(self.select_items, *self.component_actions.values())
        # drag points: automatic / soft / hard (point and edge mode); hardness (K) and smoothing (J) only via key
        knot_group = QActionGroup(self)
        self.knot_actions = {}
        for mode, tip in (("auto", tr("Drag points: automatic – points on curves soft, at corners hard (default)")),
                          ("soft", tr("Drag points: always soft – the line bends without a kink up to the neighbor "
                          "points")),
                          ("hard", tr("Drag points: always hard – straight up to the neighbor points, with a kink at "
                          "the point"))):
            a = act(f"knot_{mode}", tip, group=knot_group)
            a.setChecked(mode == "auto")
            a.triggered.connect(lambda _=False, m=mode: (self.viewport.set_knot_mode(m), vp_focus()))
            self.knot_actions[mode] = a
        self.knot_sep = rail.addSeparator()
        for a in self.knot_actions.values():
            rail.addAction(a)
        self._build_review_rail(rail)
        self.addToolBar(Qt.LeftToolBarArea, rail)

        self.ws.toggles_changed.connect(self._sync_toggles)
        self.ws.scene_changed.connect(self._sync_toggles)  # T/R/E, Esc etc. by key
        self._sync_toggles()

    def _build_review_rail(self, rail):
        """Left bar in the Review tab: the two ways to review, the Mark tool, the colors of the marker pen and its width
        (Ctrl+wheel or Ctrl + right drag in the view, as with the brush)."""
        from PySide6.QtWidgets import QToolButton
        self.review_items = []

        def button(icon_name, tip, slot, checkable=False, size=26):
            # like the other rail buttons: a drawn icon (gray, copper when on), the rail's padding
            b = QToolButton()
            if icon_name:
                b.setIcon(ui.icon(icon_name))
            b.setIconSize(QSize(size, size))
            b.setToolTip(tip)
            b.setCheckable(checkable)
            b.setToolButtonStyle(Qt.ToolButtonIconOnly)
            b.clicked.connect(slot)
            self.review_items.append(rail.addWidget(b))
            return b
        self.round_button = button("review_round", tr("Review Round – like the daily with your supervisor: everything in context, "
                                            "sent once (Send Review), for the first brief and big changes. Click again: "
                                            "stop"), lambda: self.toggle_review(), True)
        self.live_button = button("review_live", tr("Live Review – like a live session: agents build, you watch, every click goes "
                                           "straight to them. Click again: stop"),
                                  lambda: self.live.stop() if self.live.recording else self.open_live(), True)
        self.load_new_button = button("load_new", tr("Load Latest") + ": " + tr(
            "every imported file that changed on disk (e.g. reworked in Houdini) is read again, and what the agents "
            "delivered since comes in – no undo step, nothing recorded or sent. Stops by itself. Right click: choose "
            "the live folder"),
                                      lambda: self.live.end() if self.live.catching and not self.live.watching
                                      else self.load_latest(), True)
        self.load_new_button.setContextMenuPolicy(Qt.CustomContextMenu)
        self.load_new_button.customContextMenuRequested.connect(
            lambda _pos: None if self.live.active else self.live_panel.load_new(ask=True))
        self.watch_button = button("watch", tr("Watch Live Folder: new deliveries come in by themselves while the scene is "
                                               "open – no review, nothing recorded or sent. Click again: stop"),
                                   lambda on: self.live_panel.set_watching(on), True)
        self.review_items.append(rail.addSeparator())
        self.mark_rail_button = button("mark", tr("Mark (on while recording in the Review tab): a click sets a mark, drag "
                                                "draws a stroke, right click paints on a picture of the view"),
                                       lambda on: self.review.set_marking(on), True)
        self.mark_color_buttons = []
        for rgb, name in review.MARK_COLORS:
            b = button(None, tr("Marker pen: {0}").format(tr(name)), lambda _=False, c=rgb: self.review.set_mark_color(c),
                       size=24)
            self.mark_color_buttons.append((b, rgb))
        self.mark_width_label = QLabel()
        self.mark_width_label.setAlignment(Qt.AlignCenter)
        self.mark_width_label.setToolTip(tr("Width of the marker pen – Ctrl+wheel or Ctrl + right drag in the view, as "
                                            "with the brush"))
        self.mark_width_label.setStyleSheet(f"color: {ui.TEXT_DIM}; font-size: 11px; padding: 2px 0 6px 0;")
        self.review_items.append(rail.addWidget(self.mark_width_label))
        self.review.style_changed.connect(self._style_mark_pen)
        self._style_mark_pen()

    def _style_mark_pen(self):
        from .note_board import _dot_icon
        rv = self.review
        for b, rgb in self.mark_color_buttons:
            b.setIcon(_dot_icon(QColor(*rgb), tuple(rgb) == tuple(rv.mark_color), size=24))
        self.mark_width_label.setText(f"{rv.mark_width:.3g} px")

    def _build_look_switch(self):
        """"Look: Bright ▾" at the top right - one large framed button with the current look and its icon; the menu
        holds Bright, Dark and Sky (Felix 11.12.: a dropdown again, but a clear, framed button - a single paper icon
        looked like a file to import, the row of three took too much room)."""
        self.look_names = {"paper": tr("Bright"), "chalk": tr("Dark"), "sky": tr("Sky")}
        menu = QMenu(self)
        for name, text in self.look_names.items():
            self.backdrop_actions[name].setText(text)
            menu.addAction(self.backdrop_actions[name])
        self.look_button = QToolButton()
        self.look_button.setObjectName("look")
        self.look_button.setMenu(menu)
        self.look_button.setPopupMode(QToolButton.InstantPopup)
        self.look_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.look_button.setToolTip(tr("Look of the view: bright (drawing paper), dark (chalkboard) or sky"))
        self.look_button.setMinimumHeight(30)
        self.look_button.setStyleSheet(
            f"QToolButton#look {{ border: 1px solid {ui.LINE}; border-radius: 6px; padding: 4px 22px 4px 10px; "
            f"color: {ui.TEXT}; }}"
            f"QToolButton#look:hover {{ border-color: {ui.ACCENT}; background: {ui.ACCENT_SOFT}; }}"
            "QToolButton#look::menu-indicator { subcontrol-position: right center; right: 7px; }")
        self._show_look()
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.addWidget(self.look_button)
        return box

    def _show_look(self):
        """The look button names the current look: "Look: Dark" with its icon."""
        name = next((n for n, a in self.backdrop_actions.items() if a.isChecked()), "paper")
        self.look_button.setText(tr("Look") + ": " + self.look_names[name])
        self.look_button.setIcon(self.backdrop_actions[name].icon())

    def _build_layers_button(self, top):
        """Next to X-Ray: show/hide lines, color lines and painting individually (check marks, the menu stays open).
        The button lights up as long as something is hidden."""
        self.layers_action = QAction(ui.icon("layers"), tr("Show/Hide"), self, checkable=True)
        self.layers_action.setToolTip(tr("Show/hide: lines, color lines, paint and surfaces separately (display only)"))
        menu = QMenu(self)
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(12, 8, 12, 8)
        self.layer_checks = {}
        for name, text in (("lines", tr("Lines")), ("brush", tr("Color lines")), ("paint", tr("Paint")), ("surfaces", tr("Surfaces"))):
            check = QCheckBox(text)
            check.setChecked(True)
            check.toggled.connect(lambda on, n=name: self._set_layer(n, on))
            lay.addWidget(check)
            self.layer_checks[name] = check
        holder = QWidgetAction(self)
        holder.setDefaultWidget(box)
        menu.addAction(holder)
        self.layers_action.setMenu(menu)
        top.addAction(self.layers_action)
        button = top.widgetForAction(self.layers_action)
        button.setPopupMode(QToolButton.InstantPopup)
        button.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0; }")

    def _build_purpose_switch(self):
        """Right after Show/Hide: "Imports: Render ▾" - one framed dropdown like the look button, with the scene's
        form and its symbol; the menu holds Render and Proxy (Felix 12.12.: a dropdown like Look, not two buttons
        side by side; 11.12.: the choice hidden in the Show/Hide menu was not to be found). Greyed out with a tooltip
        that says why when nothing in the scene has a proxy form; per import or live part: right-click in the
        outliner."""
        self.purpose_names = {"render": tr("Render"), "proxy": tr("Proxy")}
        menu = QMenu(self)
        group = QActionGroup(menu)
        self.purpose_buttons = {}
        for mode, icon_name in (("render", "form_render"), ("proxy", "form_proxy")):
            a = menu.addAction(ui.icon(icon_name), self.purpose_names[mode])
            a.setCheckable(True)
            a.setActionGroup(group)
            a.triggered.connect(lambda _=False, m=mode: (self.choose_purpose(m), self.viewport.setFocus()))
            self.purpose_buttons[mode] = a
        menu.setToolTipsVisible(True)
        b = QToolButton()
        b.setObjectName("purpose")
        b.setMenu(menu)
        b.setPopupMode(QToolButton.InstantPopup)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        b.setMinimumHeight(30)
        b.setStyleSheet(
            f"QToolButton#purpose {{ border: 1px solid {ui.LINE}; border-radius: 6px; padding: 4px 22px 4px 10px; "
            f"color: {ui.TEXT}; }}"
            f"QToolButton#purpose:hover {{ border-color: {ui.ACCENT}; background: {ui.ACCENT_SOFT}; }}"
            f"QToolButton#purpose:disabled {{ color: {ui.LINE}; }}"
            "QToolButton#purpose::menu-indicator { subcontrol-position: right center; right: 7px; }")
        self.purpose_switch = b
        self._purpose_seen = None
        self.ws.scene_changed.connect(self._sync_purpose_if_changed)
        self.ws.toggles_changed.connect(self._sync_purpose_if_changed)
        self._sync_purpose()
        holder = QWidget()
        outer = QHBoxLayout(holder)
        outer.setContentsMargins(6, 0, 6, 0)
        outer.addWidget(b)
        return holder

    def choose_purpose(self, mode):
        """Render or proxy form of the imports. Imports from before v0.99.345 first get their proxy forms
        (refresh.add_proxy_forms) - in the same undo step as the switch. The step closes here in any case, also when
        the scene's choice stays the same (set_purpose_view then writes nothing): an open step would keep every writer
        waiting for a free core (Load Latest, the MCP) waiting for good."""
        from . import refresh
        sc = self.viewport.scene
        if mode == "proxy" and refresh.unknown_purposes(sc.core, sc.basis):
            n = refresh.add_proxy_forms(sc.core, sc.basis)
            self.statusBar().showMessage(tr("{0} older import(s) got their proxy form").format(n), 8000)
        self.viewport.set_purpose_view(mode)
        if sc.core.open:  # (the proxy forms were added, the choice was already the scene's)
            sc.core.step()
            for vp in self.ws.viewports:
                vp._changed()
            self.viewport.toggles_changed.emit()
        self._sync_purpose()  # (also when nothing changed: a click on the lit choice keeps it lit)

    def _sync_purpose_if_changed(self):
        """After a change of the scene: the switch is looked at again only when the core has changed since (a stroke
        drawn, an import, Undo) - not on every mouse move that redraws."""
        core = self.viewport.scene.core
        if self._purpose_seen != (id(core), core.rev):
            self._sync_purpose()

    def _sync_purpose(self):
        """The render/proxy switch shows the scene's state; greyed out if nothing in the scene switches form (older
        imports, which may still get their forms, count as maybe) - its tooltip then says why."""
        from . import refresh
        sc = self.viewport.scene
        core = sc.core
        self._purpose_seen = (id(core), core.rev)
        on = read.has_proxies(core) or refresh.unknown_purposes(core, sc.basis)
        mode = read.purpose_view(core)
        tip = tr("Imports and live parts: show the finished render form or the light proxy form (display only; "
                 "pictures for the AI assistant always show the render form). Parts with the USD purpose \"render\" "
                 "vanish from the proxy form, parts with \"proxy\" from the render form, parts without a purpose show "
                 "in both. Live parts start in the proxy form until you switch here. Per import or live part: "
                 "right-click in the outliner") if on else \
            tr("Nothing to switch: nothing in this scene has the USD purpose \"render\" or \"proxy\" (on meshes or "
               "point instancer prototypes) - imports and live parts alike. Everything shows in both forms.")
        self.purpose_switch.setToolTip(tip)
        self.purpose_switch.setEnabled(on)
        self.purpose_switch.setText(tr("Imports") + ": " + self.purpose_names[mode])
        self.purpose_switch.setIcon(self.purpose_buttons[mode].icon())
        for m, b in self.purpose_buttons.items():
            b.setChecked(m == mode)
            b.setEnabled(on)
            b.setToolTip(tip)
        for m, a in getattr(self, "purpose_actions", {}).items():
            a.setChecked(m == mode)
            a.setEnabled(on)

    def _set_layer(self, name, on):
        self.viewport.set_layer_visible(name, on)
        self.layers_action.setChecked(not all(c.isChecked() for c in self.layer_checks.values()))

    def _build_cleanup_menu(self, top):
        """Edit: "Cleanup" at the top - a click welds and merges (what it is used for nearly always), the arrow opens
        the menu: remove duplicates, snap distance, "Global" = on everything (button glows then), the rest under
        "More"."""
        from PySide6.QtWidgets import QToolButton
        button = QToolButton()
        button.setText(tr("Cleanup"))
        button.setPopupMode(QToolButton.MenuButtonPopup)
        button.setToolTip(tr("Click: weld + merge (close gaps, split lines back into one) – arrow: more cleanup. "
                             "Acts on the selection; with “Global” on the whole scene"))
        button.clicked.connect(lambda: self.viewport.run_cleanup("all"))
        menu = QMenu(button)
        self.cleanup_global_action = menu.addAction(tr("Global – apply to the whole scene"))
        self.cleanup_global_action.setCheckable(True)
        self.cleanup_global_action.toggled.connect(lambda on: self.viewport.set_cleanup_global(on))
        # snap range: how close (in space, world units) ends or an end and a line must be to be welded,
        # docked or merged - independent of zoom; logarithmic slider
        gap_box = QWidget()
        gap_lay = QHBoxLayout(gap_box)
        gap_lay.setContentsMargins(10, 4, 10, 4)
        gap_lay.addWidget(QLabel(tr("Snap distance")))
        self.cleanup_dist_slider = QSlider(Qt.Horizontal)
        self.cleanup_dist_slider.setRange(0, 100)
        self.cleanup_dist_slider.setFixedWidth(120)
        self.cleanup_dist_slider.setToolTip(tr("Close gaps, weld, merge: ends (or an end and a line) closer in space "
        "than this get connected – independent of zoom"))
        gap_value = self.cleanup_dist_value = QLabel()
        gap_value.setMinimumWidth(48)
        lo, hi = CLEANUP_DIST_RANGE
        self.ws.cleanup_dist = prefs.get("cleanup_dist")
        self._show_cleanup_dist()
        self.cleanup_dist_slider.valueChanged.connect(lambda v: prefs.put("cleanup_dist", lo * (hi / lo) ** (v / 100)))
        gap_lay.addWidget(self.cleanup_dist_slider)
        gap_lay.addWidget(gap_value)
        gap_holder = QWidgetAction(menu)
        gap_holder.setDefaultWidget(gap_box)
        menu.addAction(gap_holder)
        menu.addSeparator()
        menu.addAction(tr("Clean up: weld + merge"), lambda: self.viewport.run_cleanup("all"))
        menu.addAction(tr("Remove duplicate lines"), lambda: self.viewport.run_cleanup("duplicates"))
        more = menu.addMenu(tr("More"))  # (seldom used - the session protocols: 44 of 66 uses were weld + merge)
        for key, text in (("weld", tr("Weld (close gaps)")),
                          ("crossings", tr("Connect ends and crossings (loose ends near lines, crossings in space)")),
                          ("fuse", tr("Merge (split lines back into one)")), (None, None),
                          ("straighten", tr("Straighten nearly straight pieces")), ("dissolve", tr("Dissolve inserted points")),
                          ("tiny", tr("Delete tiny lines and points")),
                          ("empty", tr("Delete empty stroke objects")), (None, None),
                          ("relink", tr("Reattach surfaces to their lines"))):
            if key is None:
                more.addSeparator()
                continue
            more.addAction(text, lambda k=key: self.viewport.run_cleanup(k))
        button.setMenu(menu)
        self.cleanup_menu = menu  # (also Edit → Cleanup)
        self.cleanup_button = button
        self.cleanup_item = top.addWidget(button)

    def _review_mark_action(self):
        """Action of the "Mark" tool (menu and button), created once."""
        if getattr(self, "review_mark_action", None) is not None:
            return self.review_mark_action
        # "Mark" tool: on at start, every click into a view or onto a board sets a mark
        self.review_mark_action = QAction(tr("Mark"), self, checkable=True)
        self.review_mark_action.setToolTip(tr("During the review: every click in the view or on a picture on a board "
                                              "sets a mark (the ring shows first what it hits). Navigate with Alt or "
                                              "Space as always. Off: keep working normally, the review keeps "
                                              "recording"))
        self.review_mark_action.toggled.connect(lambda on: self.review.set_marking(on))
        self.review_mark_action.setEnabled(False)
        return self.review_mark_action

    def load_latest(self, only=None, imports=True, deliveries=True):
        """Load Latest (Review bar, outliner reload symbol): changed imports again (refresh.py; only: these object ids),
        then the newest deliveries of the scene's live folder - only a folder Mule knows for this scene; without one
        nothing is asked. The button of the rail shows afterwards whether something keeps loading (the deliveries) -
        otherwise it springs back at once, also while the imports still wait for a gesture to end."""
        from . import refresh
        sc = self.viewport.scene

        def run():
            n, warnings = refresh.reload(sc.core, sc.basis, only)
            self.viewport._changed()
            text = tr("{0} changed file(s) read again").format(n) if n else tr("Imports are up to date")
            if warnings:
                text += " – " + tr("{0} could not be read").format(len(warnings))
            self.statusBar().showMessage(text, 8000)
        try:
            if imports:
                sc.core.when_idle(run)
            if deliveries and not self.live.active:  # (a live review or watching: deliveries come in by themselves)
                self._catch_up_deliveries()
        finally:
            self._style_review()

    def _catch_up_deliveries(self):
        """The newest deliveries of the scene's live folder - only a folder Mule knows for this scene."""
        try:
            path = (live.parts_folder(self) or live.remembered_live(self) or live.brief_folder(self)
                    or live.project_folder(self))
        except OSError:
            path = None
        if path and os.path.isdir(path):
            try:
                self.live.catch_up(path)
            except OSError as exc:
                self.statusBar().showMessage(tr("The folder cannot be used: {0}").format(exc), 8000)

    def _build_review_button(self, top):
        """Notes: "Review" menu next to Shots - start/end, Here!, microphone, folder; visible in Notes mode and
        while a review is running (then red with elapsed time)."""
        from PySide6.QtWidgets import QToolButton
        button = QToolButton()
        button.setText(tr("Review"))
        button.setPopupMode(QToolButton.InstantPopup)
        button.setToolTip(tr("Review: talk your feedback while you walk through the scene – as a Review Round (collect, "
                             "then hand over) or as a Live Review (straight to the agents while they build)"))
        self.review_menu = QMenu(button)
        self.review_menu.aboutToShow.connect(self._fill_review_menu)
        button.setMenu(self.review_menu)
        self.review_button = button
        self.review_item = top.addWidget(button)
        mark = QToolButton()  # "Mark" tool - visible only during the review
        mark.setDefaultAction(self._review_mark_action())
        mark.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.review_mark_button = mark
        self.review_mark_item = top.addWidget(mark)
        self.review_mark_item.setVisible(False)
        send = QToolButton()
        send.setText(tr("Send Review"))
        send.clicked.connect(self.send_review)
        self.review_send_button = send
        self.review_send_item = top.addWidget(send)

    def _fill_review_menu(self):
        menu = self.review_menu
        menu.clear()
        rv, lv = self.review, self.live
        if lv.recording:
            menu.addAction(_Choice(menu, tr("Stop Live Review"), tr("The agents keep building; what you started to say "
                                                                    "is sent first. Mule keeps loading what they still "
                                                                    "deliver until every message is answered"), lv.stop))
            menu.addAction(_Choice(menu, tr("Review Round"), tr("Stop the Live Review first"), None))
        elif rv.active:
            menu.addAction(_Choice(menu, tr("Stop Review Round"), tr("The recording is kept – Send Review hands it "
                                                                     "over"), self.toggle_review))
            menu.addAction(_Choice(menu, tr("Live Review …"), tr("Send or stop the Review Round first"), None))
        else:
            if lv.winding:
                menu.addAction(_Choice(menu, "⏳  " + tr("Stop Waiting for the Agents"), tr(
                    "{0} message(s) are not answered yet. Mule stops watching the live folder – what arrives later "
                    "loads at the next Live Review").format(lv.open_messages()), lv.end))
            menu.addAction(_Choice(menu, "●  " + tr("Start Review Round"), tr("Like the daily with your supervisor: "
                "everything in context, sent once – for the first brief and for big changes. Your AI assistant then "
                "works on its own"), self.toggle_review))
            if lv.watching:
                menu.addAction(_Choice(menu, "👁  " + tr("Stop Watching"), tr("Stops watching the live folder; "
                    "what arrives later comes at the next Live Review, Load New Deliveries or Watch"),
                    lambda: self.live_panel.set_watching(False)))
            elif lv.catching:
                menu.addAction(_Choice(menu, "⟳  " + tr("Stop Loading"), tr("Stops looking into the live folder; "
                    "what is not loaded yet comes at the next Live Review or Load New Deliveries"), lv.end))
            menu.addAction(_Choice(menu, "⚡  " + tr("Live Review …"), tr("Like a live session: agents build, you "
                "watch – every click goes straight to them, like a screenshot in the chat"), self.open_live))
        menu.addSeparator()
        menu.addAction(self.review_mark_action)
        menu.addAction(self.review_unmark_action)
        menu.addSeparator()
        mics = menu.addMenu(tr("Microphone"))
        self._fill_mic_menu(mics)
        ready = review.whisper_python() is not None
        menu.addAction(tr("Transcription set up ✓ – set up again …") if ready else
                       tr("Set Up Transcription …"), self.open_whisper_setup)
        last = review.find_review()
        info = menu.addAction(tr("Last review: {0}").format(os.path.basename(last)) if last else
                              tr("No review recorded yet"))
        info.setEnabled(False)
        menu.addAction(tr("Open Reviews Folder"), lambda: _open_folder(review.reviews_dir()))

    def send_review(self):
        self._round_unsent = False
        if self.review_sender.phase == "working" and not self.review.active:  # click "Claude is working": off
            self.review_sender.stop_waiting()
            return
        status, folder = self.review_sender.send()
        if status == "none":
            self.statusBar().showMessage(tr("No review recorded yet – Review → Start review"), 5000)
        elif status == "transcribing":
            self.statusBar().showMessage(tr("Review sent – transcribing, then tell your AI assistant"), 8000)
        elif status == "ready":
            self.statusBar().showMessage(tr("Review ready – write “Review is ready” in the chat with your AI "
                                            "assistant (the sentence is on the clipboard, Ctrl+V)"), 15000)

    def _spin_send(self):
        self._send_frame += 1
        self._style_review()

    def _review_sent(self, name, made):
        self.statusBar().showMessage(keymap.fmt(tr('Review “{0}”: {1} draft(s) inserted – ✓ Accept on the board, '
        '{key:edit.undo} takes them all back')).format(name, made), 20000)

    def _style_review(self):
        if getattr(self, "review", None) is None or getattr(self, "review_button", None) is None:
            return  # when building the window
        sender = getattr(self, "review_sender", None)
        phase = sender.phase if sender is not None else "idle"
        sending = phase != "idle"
        button = self.review_send_button
        if phase in ("transcribing", "working"):
            if not self._send_spin.isActive():
                self._send_spin.start()
            wait = tr("Transcribing …") if phase == "transcribing" else tr("AI assistant is working …")
            button.setText("◐◓◑◒"[self._send_frame % 4] + " " + wait)
            if phase == "working":
                button.setToolTip(tr("Your AI assistant is calling Mule tools right now. If nothing comes for two "
                                     "minutes, this turns off by itself. Click: turn it off now"))
            button.setStyleSheet(f"QToolButton {{ color: {ui.ACCENT}; font-weight: bold; }}")
        else:
            if getattr(self, "_send_spin", None) is not None:
                self._send_spin.stop()
            if phase == "ready":
                button.setText(tr("Ready – tell your AI assistant"))
                button.setToolTip(tr("Write “Review is ready” in the chat with your AI assistant – the sentence is "
                                     "on the clipboard (Ctrl+V). Click again: copy it again"))
                button.setStyleSheet(f"QToolButton {{ color: {ui.ACCENT}; }}")
            else:
                button.setText(tr("Send Review"))
                button.setToolTip(tr("Finish the review: stop recording, transcribe, back up the scene "
                                     "(review_backups) – then tell your AI assistant in the chat; the drafts appear "
                                     "all at once in the open scene"))
                button.setStyleSheet("")
        on = self.review.active
        live_on = self.live.recording
        if getattr(self, "review_action", None) is not None:  # (one at a time: the other would end it or lose its recording)
            self.review_action.setEnabled(not live_on)
            self.review_action.setText(tr("Stop Review Round") if on and not live_on else tr("Start Review Round"))
        if getattr(self, "live_action", None) is not None:
            self.live_action.setEnabled(live_on or not on)
        if getattr(self, "load_new_action", None) is not None:
            self.load_new_action.setEnabled(not self.live.active)
            self.load_from_action.setEnabled(not self.live.active)
            self.watch_action.blockSignals(True)
            self.watch_action.setChecked(self.live.watching)
            self.watch_action.blockSignals(False)
            self.watch_action.setEnabled(not self.live.active or self.live.catching)
        if on:
            s = int(self.review.elapsed())
            kind = tr("Live") if self.live.recording else tr("Review Round")
            self.review_button.setText(f"● {kind} {s // 60:d}:{s % 60:02d}")
            self.review_button.setStyleSheet("QToolButton { background: rgba(210, 60, 60, 0.25); "
                                             "border: 1px solid #d23c3c; color: #d23c3c; font-weight: bold; }")
        elif self.live.watching:  # Watch Live Folder: no review, everything new comes in until switched off
            self.review_button.setText("👁 " + tr("Watching live folder"))
            self.review_button.setStyleSheet(f"QToolButton {{ border: 1px solid {ui.ACCENT}; color: {ui.ACCENT}; }}")
        elif self.live.catching:  # Load New Deliveries: no review, only loading
            self.review_button.setText("⟳ " + tr("Loading new deliveries …"))
            self.review_button.setStyleSheet(f"QToolButton {{ border: 1px solid {ui.ACCENT}; color: {ui.ACCENT}; }}")
        elif self.live.winding:  # stopped, the agents still deliver: clearly not recording
            self.review_button.setText("⏳ " + tr("Live Review: agents still working …"))
            self.review_button.setStyleSheet(f"QToolButton {{ border: 1px solid {ui.ACCENT}; color: {ui.ACCENT}; }}")
        else:
            self.review_button.setText(tr("Review"))
            self.review_button.setStyleSheet("")
        vp = self.viewport
        # The top bar shows only what is needed right now (Felix 05.12.): the tools live in the Review tab's rail.
        # - the red "● Review Round 3:12" / "● Live 0:40" (or "⏳ agents still working") while something runs – in
        #   every mode, with its menu to stop it; nothing while idle, not even in the tab
        # - Send Review only for a Review Round: while it records, once it stopped and is not sent yet, while sending
        round_on = on and not live_on
        if round_on:
            self._round_unsent = True  # (a stopped round waits for Send Review; send_review clears it)
        unsent = self.__dict__.get("_round_unsent", False) and not live_on
        self.review_item.setVisible(on or sending or self.live.winding or self.live.catching)
        self.review_send_item.setVisible(round_on or sending or unsent)
        self.review_mark_item.setVisible(on and not vp.ws.review_tab)  # (in the tab: the rail's Mark)
        if getattr(self, "round_button", None) is not None:
            for b, value, enabled in ((self.round_button, on and not live_on, not live_on),
                                      (self.live_button, live_on, not (on and not live_on)),
                                      # (Load Latest always: during a live review or while watching it reads the
                                      # imports only - the deliveries come in by themselves)
                                      (self.load_new_button, self.live.catching and not self.live.watching, True),
                                      (self.watch_button, self.live.watching, not self.live.active
                                       or self.live.catching),
                                      (self.mark_rail_button, self.review.marking, on)):
                b.blockSignals(True)
                b.setChecked(value)
                b.blockSignals(False)
                b.setEnabled(enabled)
            recording = "QToolButton:checked { background: rgba(210, 60, 60, 0.28); border: 1px solid #d23c3c; }"
            self.round_button.setStyleSheet(recording)  # (red while it records, as the Review button)
            self.live_button.setStyleSheet(recording)
        if on:
            self.review_mark_button.setStyleSheet(
                "QToolButton:checked { background: rgba(225, 0, 160, 0.22); border: 1px solid #e100a0; "
                "color: #e100a0; font-weight: bold; }" if self.review.marking else "")

    def _style_cleanup(self, on):
        self.cleanup_button.setStyleSheet(
            f"QToolButton {{ background: rgba(208, 138, 94, 0.28); border: 1px solid {ui.ACCENT}; color: {ui.ACCENT}; }}"
            if on else "")

    # --- Colors ---
    def _swatch_colors(self):
        """Colors of the five swatches: gray tones or the recent colors."""
        if self.ws.swatch_mode == "color":
            recent = list(self.ws.recent_colors[:len(self.tone_actions)])
            return [tuple(c) for c in recent] + [None] * (len(self.tone_actions) - len(recent))
        return [tuple(theme.gray_tone(t)) for t in theme.GRAY_TONES]

    def _refresh_swatches(self):
        rgb255 = lambda c: [int(round(255 * x)) for x in c]
        self.color_action.setIcon(ui.swatch(rgb255(self.ws.paint_color), current=True))
        current = tuple(round(x, 3) for x in self.ws.paint_color)
        for k, (a, c) in enumerate(zip(self.tone_actions, self._swatch_colors())):
            a.setEnabled(c is not None)
            a.setIcon(ui.swatch(rgb255(c) if c is not None else [60, 60, 62]))
            a.setToolTip((tr("Gray {0}").format(k + 1) if self.ws.swatch_mode == "gray" else tr("Recent color {0}").format(k + 1))
                         if c is not None else tr("no color used yet"))
            a.blockSignals(True)
            a.setChecked(c is not None and tuple(round(x, 3) for x in c) == current)
            a.blockSignals(False)

    def _swap_swatches(self):
        self.ws.swatch_mode = "color" if self.ws.swatch_mode == "gray" else "gray"
        self._refresh_swatches()

    def _pick_swatch(self, k):
        c = self._swatch_colors()[k]
        if c is not None:
            self._use_color(c, remember=self.ws.swatch_mode == "color")

    def _use_color(self, rgb, remember=True, persist=True):
        """Set color; remember: into the recent colors (newest first, remembered globally). Choosing the color changes
        nothing in the scene - in edit only "Apply" in the color picker colors the selection (_apply_color)."""
        self.viewport.set_paint_color(rgb)
        if remember:
            recent = [c for c in self.ws.recent_colors if max(abs(a - b) for a, b in zip(c, rgb)) > 1 / 255]
            self.ws.recent_colors = [tuple(rgb)] + recent[:theme.RECENT_COLORS - 1]
            if persist:
                prefs.settings().setValue(
                    "recent_colors", ["#" + "".join(f"{int(round(x * 255)):02x}" for x in c) for c in self.ws.recent_colors])
        self._refresh_swatches()

    def _open_color_popup(self):
        from .colorpick import ColorPopup
        if self._color_popup is None:
            self._color_popup = ColorPopup(self)
            self._color_popup.picked.connect(lambda rgb, final: self._use_color(rgb, remember=final))
            self._color_popup.applied.connect(self._apply_color)
        button = self.rail.widgetForAction(self.color_action)
        pos = button.mapToGlobal(button.rect().topRight()) if button is not None else self.cursor().pos()
        self._color_popup.show_at(pos, self.ws.paint_color, self.ws.recent_colors, apply=self.viewport.select_mode)

    def _apply_color(self, rgb, reset=False):
        """"Apply" in the color picker (edit): selected surfaces and brush lines get the color."""
        if not reset:
            self._use_color(rgb, remember=True)
        self.viewport.apply_color(rgb, reset=reset)

    def _set_color_view(self, on, persist=True):
        theme.COLOR_VIEW = bool(on)
        if self.color_view_action.isChecked() != on:
            self.color_view_action.blockSignals(True)
            self.color_view_action.setChecked(on)
            self.color_view_action.blockSignals(False)
        if persist:
            prefs.put("color_view", bool(on))
        for vp in self.ws.viewports:
            vp.update()

    def _set_pressure(self, value, persist=True):
        tool = self.viewport.ws.draw_tool
        self.viewport.set_pressure(tool, value / 100)
        if persist:
            prefs.put(f"pressure_{tool}", value / 100)

    def _no_auto_repeat(self):
        """A held key triggers a command once - also the buttons of the bars and F9 (Qt repeats a held shortcut about
        every 40 ms: the session protocols counted 820 roundings from 143 presses). Undo/redo too: one step per press."""
        for a in self.findChildren(QAction):
            if a.shortcuts():  # (only keys repeat; buttons without a key stay as Qt makes them)
                a.setAutoRepeat(False)

    def _set_dark(self, on, persist=True):
        """Chalkboard (True) or drawing paper (False)."""
        self._set_backdrop("chalk" if on else "paper", persist)

    @staticmethod
    def _stored_backdrop():
        """The look of last time. Until the look row there was only the chalkboard switch "viewport_dark": who had it
        on gets Dark, once - the old key goes, a stored look wins over it."""
        s = prefs.settings()
        if s.contains("viewport_dark"):
            dark = str(s.value("viewport_dark")).strip().lower() in ("true", "1")
            s.remove("viewport_dark")
            if dark and s.value("viewport_backdrop") is None:
                prefs.put("viewport_backdrop", "chalk")
        return prefs.get("viewport_backdrop") or "paper"

    def _set_backdrop(self, name, persist=True):
        """Viewport background - drawing paper, chalkboard or sky (follows the scene's sun) - for all viewports."""
        name = name if name in theme.BACKDROPS else "paper"
        theme.set_backdrop(name)
        for n, a in self.backdrop_actions.items():
            if a.isChecked() != (n == name):
                a.blockSignals(True)
                a.setChecked(n == name)
                a.blockSignals(False)
        self._show_look()
        if persist:
            prefs.put("viewport_backdrop", name)
        for vp in self.ws.viewports:
            vp.update()

    def _rail_slider(self, tip):
        s = QSlider(Qt.Vertical)
        s.setRange(0, 100)
        s.setFixedHeight(90)
        s.setToolTip(tip)
        s.sliderReleased.connect(lambda: self.viewport.setFocus())  # keyboard shortcuts stay in the viewport
        return s

    def _set_snap_backdrop(self, on):
        prefs.put("snap_backdrop", bool(on))  # (saved; _pref_changed applies it)
        self.magnet_action.setIcon(ui.icon("magnet_all" if on else "magnet"))
        self.viewport.setFocus()

    def _sync_toggles(self):
        """Update the buttons when a mode was switched by key."""
        vp = self.viewport
        sel = vp.select_mode
        notes = vp.notes_mode
        timing_on = vp.timing_mode
        review_tab = bool(vp.ws.review_tab)
        checks = [(self.review_tab_action, review_tab), (self.notes_mode_action, notes and not review_tab), (self.timing_mode_action, timing_on), (self.notes_visible_action, vp.notes_visible), (self.multi_action, vp.multi_mode), (self.free_action, vp.free_draw),
                  (self.magnet_action, vp.ws.magnet), (self.planes_action, vp.planes_visible),
                  (self.xray_action, vp.xray), (self.wire_action, vp.ws.wireframe), (self.select_action, sel), (self.draw_mode_action, not sel and not notes and not timing_on),
                  (self.axis_action, vp.ws.axis_mode), (self.local_action, vp.gizmo.space == "local"),
                  (self.view_space_action, vp.gizmo.space == "view"),
                  (self.draw_action, vp.ws.draw_tool == "pen"), (self.brush_action, vp.ws.draw_tool == "brush"),
                  (self.erase_action, vp.ws.draw_tool == "eraser"), (self.paint_mode_action, vp.ws.paint_mode)]
        checks += [(a, vp.gizmo.tool == t) for t, a in self.transform_actions.items()]
        checks += [(a, vp.ws.component == c) for c, a in self.component_actions.items()]
        checks += [(a, vp.ws.knot_mode == m) for m, a in self.knot_actions.items()]
        knots_visible = sel and vp.ws.component in ("point", "edge")
        for a in [self.knot_sep, *self.knot_actions.values()]:
            a.setVisible(knots_visible)
        for action, value in checks:
            if action.isChecked() != value:
                action.blockSignals(True)
                action.setChecked(value)
                action.blockSignals(False)
        tool = vp.ws.draw_tool
        for item in self.draw_items:
            item.setVisible(not sel and not notes)
        self.cleanup_item.setVisible(sel)
        self._style_review()
        for item in self.tone_items:  # color (brush, tinting surfaces with F): in every mode except Notes
            item.setVisible(not notes)
        if self.cleanup_global_action.isChecked() != vp.ws.cleanup_global:
            self.cleanup_global_action.blockSignals(True)
            self.cleanup_global_action.setChecked(vp.ws.cleanup_global)
            self.cleanup_global_action.blockSignals(False)
        self._style_cleanup(vp.ws.cleanup_global)
        for item in self.select_items:
            item.setVisible(sel)
        for item in self.review_items:
            item.setVisible(review_tab)
        if review_tab != self.__dict__.get("_review_tab_was", False):  # into the tab: marking on, out: off (it records on)
            self._review_tab_was = review_tab
            if self.review.active:
                self.review.set_marking(review_tab)
        if review_tab != self.__dict__.get("_review_layout_on", False):
            QTimer.singleShot(0, lambda on=review_tab: self._review_layout(on))
        if not sel and not notes:  # options only for the active tool
            for item in self.pen_option_items:
                item.setVisible(tool in ("pen", "brush"))
            tip = {"pen": tr("Pen pressure sensitivity: stroke width – 0 = always the same, 1 = lightest touch 10 %, "
            "firmest 200 % of pen size"),
                   "brush": tr("Brush pressure sensitivity: stroke width – 0 = always the same, 1 = 10 % to 200 %"),
                   "eraser": tr("Eraser pressure sensitivity: eraser size – 0 = always the same, 1 = 10 % to 200 %")}[tool]
            self.pressure_slider.setToolTip(tip)
            self.pressure_icon.setToolTip(tip)
            value = round(vp.ws.pressure[tool] * 100)
            if self.pressure_slider.value() != value:
                self.pressure_slider.blockSignals(True)
                self.pressure_slider.setValue(value)
                self.pressure_slider.blockSignals(False)

    def _sync_timing_docks(self):
        """Timeline and Shots panel: only in Shots mode."""
        on = bool(self.ws.timing_mode)
        for dock in (self.timeline_dock, self.timing_dock):
            if dock.isVisible() != on:
                dock.setVisible(on)
        if on and not getattr(self, "_timing_docks_sized", False):
            self._timing_docks_sized = True  # the first time: the Shots panel gets a good half of the height
            outliner = self.findChild(QDockWidget, "outliner_dock")
            if self.dockWidgetArea(outliner) == self.dockWidgetArea(self.timing_dock) and not self.timing_dock.isFloating():
                h = max(self.timing_dock.parentWidget().height(), 400)
                self.resizeDocks([outliner, self.timing_dock], [int(h * 0.35), int(h * 0.65)], Qt.Vertical)
            self.resizeDocks([self.timeline_dock], [150], Qt.Vertical)
        self._sync_shots_panel()
        if on:
            self.timeline.refresh()
        elif self.ws.playing:
            self.timeline.set_playing(False)

    def _sync_shots_panel(self):
        """Shots panel: in Shots mode the clicked shot note (or the global one) - like the Note panel."""
        panel, vp = self.shots_panel, self.viewport
        if panel.committing:
            return
        if not self.ws.timing_mode:
            if panel.note_id is not None:
                panel.commit()
                panel.show_note(vp, None)
            return
        tm = read.shots(vp.scene)
        if self._shot_scope == "global":
            note = tm.global_note
        else:
            note = tm.note_by_id(vp.ws.active_note) if vp.ws.active_note is not None else None
            note = note if note is not tm.global_note else None
        nid = note.id if note is not None else None
        if nid != panel.note_id:
            panel.commit()
            panel.show_note(vp, nid)
        elif note is not None and not panel.edited() and (note.board != panel.loaded or note.title != panel.loaded_title):
            panel.show_note(vp, nid)  # undo, overlay or heading changed in the viewport
        else:
            panel.refresh_shot_rows()  # camera entered/left: ⟲ ➜ on/off

    def _set_shot_scope(self, scope):
        self._shot_scope = scope
        for key, b in self.shots_panel.scope_buttons.items():
            b.setChecked(key == scope)
        self._sync_shots_panel()

    def _maximize_shot(self):
        nid = self.shots_panel.note_id
        if nid is not None:
            from .note_board import open_board
            open_board(self.viewport, nid)

    def _sync_note_panel(self):
        """Note panel: visible in Notes mode, shows the active note (switching takes over changes)."""
        panel, vp = self.note_panel, self.viewport
        if panel.committing:
            return
        notes = vp.notes_mode or self._note_pinned  # pinned: also while drawing, painting and in edit
        if notes != self._notes_shown:
            self._notes_shown = notes
            self.note_dock.setVisible(notes)
            if notes and not self._note_dock_sized and not self.note_dock.isFloating():
                self._note_dock_sized = True  # the first time: the panel gets a good half of the height
                docks = [self.findChild(QDockWidget, "outliner_dock"), self.note_dock]
                if self.dockWidgetArea(docks[0]) == self.dockWidgetArea(self.note_dock):
                    h = max(self.note_dock.parentWidget().height(), 400)
                    self.resizeDocks(docks, [int(h * 0.42), int(h * 0.58)], Qt.Vertical)
        if not notes:
            if panel.note_id is not None:
                panel.commit()
                panel.show_note(vp, None)
            return
        if self._note_scope == "global":
            note = read.project_note(vp.scene)
        else:
            note = read.note(vp.scene, vp.ws.active_note)
            if note is not None and read.is_shot_note(vp.scene, note.id):
                note = None  # shot notes are in the Shots panel
        nid = note.id if note is not None else None
        if nid != panel.note_id:
            panel.commit()
            panel.show_note(vp, nid)
        elif note is not None and not panel.edited() and (note.board != panel.loaded or note.title != panel.loaded_title):
            panel.show_note(vp, nid)  # undo, overlay or heading changed in the viewport

    def _sync_note_overlay(self):
        """Large note board (overlay): shows the core like the panels – after an undo/redo that did not come through
        it (menu, toolbar, another board) it loads the new state; if its note is gone, it closes. Only shows: writes
        nothing (what the artist did on it and has not yet adopted stays, as in the panels)."""
        board = getattr(self, "_note_board", None)
        if board is None or board.note_id is None or board.committing or board.vp is None:
            return
        note = read.note(board.vp.scene, board.note_id)
        if note is None:
            board.close_board()
        elif not board.edited() and (note.board != board.loaded or note.title != board.loaded_title):
            board._load(note, keep_view=True)

    def align_sketch(self, offered=None):
        """Align Scale (align_scale.py): the sketch evenly to the size of the delivery. offered: the factor Mule found at
        the first deliveries into the scene (it asks then by itself); None: asked for from the menu or the Live panel."""
        from . import align_scale
        core = self.viewport.scene.core
        k = align_scale.factor(core, self.viewport._extent) if offered is None else offered
        if k is None:
            self.statusBar().showMessage(tr("Align Scale needs a sketch and delivered parts in the scene"), 8000)
            return False
        text = tr("The delivery is {0:.2f} times as large as your sketch. Scale the sketch to it – evenly in all "
                  "directions, around the origin? The delivered parts stay as they are; Ctrl+Z takes it back.").format(k)
        if offered is not None:
            text = tr("The first delivery is in.") + " " + text
        if QMessageBox.question(self, tr("Align Scale"), text) != QMessageBox.Yes:
            return False
        align_scale.apply(core, k)
        self.viewport._changed()
        self._update_title()
        self.statusBar().showMessage(tr("Sketch scaled by {0:.2f}").format(k), 8000)
        return True

    def _review_layout(self, on):
        """The panels of the Review tab (Felix 07.12.): Live on top – its switches at hand – the note board below it,
        the outliner as a tab beside the note board. Leaving the tab puts the outliner back on top with the note board
        below it. Panels the artist made float are left where they are."""
        if on == self.__dict__.get("_review_layout_on", False) or on != bool(self.viewport.ws.review_tab):
            return
        self._review_layout_on = on
        outliner = self.findChild(QDockWidget, "outliner_dock")
        docks = (outliner, self.note_dock, self.live_dock)
        if any(d.isFloating() or self.dockWidgetArea(d) != Qt.RightDockWidgetArea for d in docks):
            if on:
                self.live_dock.show()
            return
        if on:
            self.live_dock.show()
            self.note_dock.show()
            self.splitDockWidget(self.live_dock, self.note_dock, Qt.Vertical)
            self.tabifyDockWidget(self.note_dock, outliner)
            self.note_dock.raise_()
            h = max(self.live_dock.parentWidget().height(), 400)
            self.resizeDocks([self.live_dock, self.note_dock], [int(h * 0.4), int(h * 0.6)], Qt.Vertical)
            return
        shown = self.note_dock.isVisibleTo(self)
        self.removeDockWidget(self.note_dock)  # (out of the tab group: split under the outliner again)
        self.addDockWidget(Qt.RightDockWidgetArea, self.note_dock)
        self.splitDockWidget(outliner, self.note_dock, Qt.Vertical)
        self.note_dock.setVisible(shown)
        outliner.show()
        self.live_dock.setVisible(self.live.active)

    def reset_workspace(self):
        """View -> Reset workspace: all panels and bars docked again at their factory place. The
        outliner is always there; Note, Shots and timeline show as usual by mode (Notes or pin, Shots)."""
        docks = [self.findChild(QDockWidget, "outliner_dock"), self.note_dock, self.timing_dock, self.timeline_dock, self.live_dock]
        for dock in docks:
            dock.setFloating(False)
        self.restoreState(self._default_state)
        docks[0].show()
        for dock in docks[1:]:  # at the factory they were open when remembered: by mode again
            dock.hide()
        self.live_dock.setVisible(self.live.active)
        self._notes_shown = False
        self._note_dock_sized = self._timing_docks_sized = False  # redistribute heights as on first opening
        self._sync_note_panel()
        self._sync_timing_docks()
        self.viewport.setFocus()
        self.viewport.notify(tr("Workspace reset"))

    def set_note_pinned(self, on):
        """Pin the note board: the Note panel stays visible in every mode (pin in the panel, View menu)."""
        on = bool(on)
        self._note_pinned = on
        prefs.settings().setValue("note_pinned", on)
        for widget in (self.note_panel.pin_button, getattr(self, "pin_note_action", None)):
            if widget is not None and widget.isChecked() != on:
                widget.blockSignals(True)
                widget.setChecked(on)
                widget.blockSignals(False)
        self._notes_shown = not (self.viewport.notes_mode or on)  # forces show/hide, also after the close button of the panel
        self._sync_note_panel()

    # --- Recording ---
    def toggle_recording(self):
        if self.recorder.active:
            self.recorder.stop()
        else:
            self.recorder.start(with_obs=self.rec_obs_action.isChecked())

    def _recorder_changed(self):
        rec = self.recorder
        self.rec_action.setText(tr("Stop Recording") if rec.active else tr("Start Recording"))
        self._rec_label.setVisible(rec.active or self.review.active)
        if rec.active or self.review.active:
            self._rec_timer.start()
            self._update_rec_label()
        else:
            self._rec_timer.stop()
            if rec.folder:
                self.statusBar().showMessage(tr("Recording saved: {0}").format(rec.folder), 10000)

    # --- Review (review.py) ---
    def open_live(self):
        """Brief → Live Review …: the panel, and the question for the folder if none is running."""
        self.show_live()
        if not self.live.recording:
            self.live_panel.choose()

    def show_live(self):
        """The live panel, with room for a list of parts."""
        fresh = not self.live_dock.isVisibleTo(self)
        self.live_dock.show()
        self.live_dock.raise_()
        if fresh and self.live_dock.height() < 360 and not self.live_dock.isFloating():
            self.resizeDocks([self.live_dock], [max(360, self.height() // 2)], Qt.Vertical)

    def _live_delivered(self, name, version, answers):
        """Right in the status bar: the last delivery (stays until the next one or until the live review ends)."""
        import datetime
        text = "✓ " + tr("{0} v{1} delivered").format(name, version) + (
            " – " + tr("answers {0}").format(", ".join(answers)) if answers else "")
        self._delivery_label.setText(f"{text}  ·  {datetime.datetime.now():%H:%M}")
        self._delivery_label.show()

    def _live_changed(self):
        now = (self.live.active, self.live.recording, self.live.winding, self.live.catching, self.live.watching)
        if self.live.active and not (self.__dict__.get("_live_was") or (False,))[0]:
            self._delivery_label.hide()  # (after a live review the last delivery stays until the next one starts)
        if self.__dict__.get("_live_was") != now:
            self._live_was = now
            self._style_review()

    def toggle_review(self):
        if self.live.recording:
            self.live.stop()
            return
        if self.review.active:
            self.review.stop()
            return
        self.review.start()
        self._offer_whisper()

    def _offer_whisper(self):
        """Without Whisper, offer once to set up transcription (the review records anyway)."""
        if review.whisper_python() is not None or prefs.get("whisper_ask_off"):
            return
        box = QMessageBox(QMessageBox.Question, tr("Set up transcription?"), tr(
            "The review is recording. For the transcript – so the AI understands what you say – Mule needs Whisper "
            "once (runs only on this computer, about 2–4 GB). Set it up now? It runs in the background, you can keep "
            "reviewing."), parent=self)
        go = box.addButton(tr("Set Up …"), QMessageBox.AcceptRole)
        box.addButton(tr("Later"), QMessageBox.RejectRole)
        never = box.addButton(tr("Don't ask again"), QMessageBox.DestructiveRole)
        box.exec()
        if box.clickedButton() is go:
            self.open_whisper_setup()
        elif box.clickedButton() is never:
            prefs.put("whisper_ask_off", True)

    def open_whisper_setup(self):
        from . import whisper_setup
        dlg = whisper_setup.SetupDialog(self)
        dlg.setModal(False)  # set up in the background, the recording continues
        dlg.show()
        self._whisper_dialog = dlg

    def _review_marking(self, on):
        """"Mark" tool on/off (keep button, menu and session the same)."""
        if self.review_mark_action.isChecked() != on:
            self.review_mark_action.blockSignals(True)
            self.review_mark_action.setChecked(on)
            self.review_mark_action.blockSignals(False)
        self._style_review()

    def _review_marked(self, n, hit, name):
        if hit:
            self.statusBar().showMessage(tr("Here! – mark {0} on {1}").format(n, name or "?"), 3000)
        else:
            self.statusBar().showMessage(tr("Here! – mark {0}: nothing under the cursor (picture and spot only)")
                                         .format(n), 3500)

    def _review_unmarked(self, n):
        self.statusBar().showMessage(tr("Mark {0} taken back").format(n) if n else tr("No mark to take back"),
                                     3000)

    def _review_aiming(self, name):
        if name == "-":
            return
        self.statusBar().showMessage(tr("Mark: {0} – a click sets the mark").format(name) if name
                                     else tr("Mark: nothing under the cursor – a click still sets the mark (picture "
                                     "and spot only)"),
                                     1500)

    def _fill_mic_menu(self, menu):
        menu.clear()
        chosen = review.saved_microphone()
        group = []
        for dev_id, name in [("", tr("System default"))] + review.microphones():
            a = menu.addAction(name)
            a.setCheckable(True)
            a.setChecked(dev_id == chosen)
            a.triggered.connect(lambda _=False, d=dev_id: review.save_microphone(d))
            group.append(a)
        if len(group) == 1:
            menu.addAction(tr("(no microphone found)")).setEnabled(False)

    def _review_changed(self):
        rv = self.review
        self.review_action.setText(tr("Stop Review Round") if rv.active and not self.live.active else tr("Start Review Round"))
        self.review_mark_action.setEnabled(rv.active)
        self.review_unmark_action.setEnabled(rv.active)
        self._style_review()
        if rv.active and not self.__dict__.get("_review_was_active"):  # a review starts: into the Review tab
            self._review_tab_was = True
            self.viewport.set_review_tab(True)
        self._review_was_active = rv.active
        if rv.active:
            self._rec_label.show()
            self._rec_timer.start()
            self._update_rec_label()
            if not rv.audio.ok:
                QMessageBox.warning(self, tr("Review"), tr("No sound: {0}. Camera and cursor are recorded anyway.").format(rv.audio.error))
        else:
            if not self.recorder.active:
                self._rec_label.hide()
                self._rec_timer.stop()
            if rv.folder:
                msg = tr("Review saved – transcribing in the background …") if rv.transcribing() else \
                    tr("Review saved: {0}").format(rv.folder)
                self.statusBar().showMessage(msg, 10000)

    def _review_transcribed(self, folder, ok):
        name = os.path.basename(folder)
        if ok:
            self.statusBar().showMessage(tr("Review “{0}” transcribed – tell your AI assistant: “Turn the last "
                                            "review into notes”").format(name), 15000)
        else:
            self.statusBar().showMessage(tr("Review “{0}”: no transcript (Whisper not found or an error – see "
                                            "transkript_fehler.txt). Your AI assistant can try again later.").format(name), 15000)

    def _update_rec_label(self):
        rec = self.recorder
        parts = []
        if rec.active:
            s = int(rec.elapsed())
            obs = ""
            if rec.obs is not None:
                obs = " · OBS ●" if rec.obs.recording else " · OBS …"
            parts.append(f"● REC {s // 3600:d}:{s // 60 % 60:02d}:{s % 60:02d}{obs}")
        if self.review.active:
            self._style_review()
            s = int(self.review.elapsed())
            parts.append(f"● REVIEW {s // 60:d}:{s % 60:02d}" + ("" if self.review.audio.ok else tr(" (no sound)"))
                         + (tr(" · Mark: a click sets a mark, Ctrl+Z takes it back") if self.review.marking
                            else tr(" · marking off")))
        self._rec_label.setText("   ".join(parts))

    def _set_note_scope(self, scope):
        """Note panel: Local (clicked note) or Global (note of the whole scene)."""
        self._note_scope = scope
        for key, b in self.note_panel.scope_buttons.items():
            b.setChecked(key == scope)
        self._sync_note_panel()

    def _maximize_note(self):
        """Board of the note in the panel across the whole program window (the global note does not become "active" in the process)."""
        nid = self.note_panel.note_id
        if nid is None:
            return
        if nid == read.PROJECT_NOTE:
            from .note_board import open_board
            open_board(self.viewport, nid)
        else:
            self.viewport.notes_tool.open_board(nid)

    def _update_title(self):
        name = os.path.basename(self.location) if self.location else tr("Untitled")  # (converted: <name>_core.mule*)
        star = "*" if self.viewport.scene.dirty else ""
        self.setWindowTitle(f"{name}{star} – Mule Create" + (f" [{tag}]" if (tag := os.environ.get("MULE_TITLE_TAG")) else ""))

    # --- File ---
    def _confirm_discard(self):
        if not self.viewport.scene.dirty:
            return True
        answer = QMessageBox.question(self, tr("Unsaved changes"), tr("Save changes?"),
                                      QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if answer == QMessageBox.Save:
            return self.save_scene()
        return answer == QMessageBox.Discard

    def new_scene(self):
        if self._confirm_discard():
            self.last_brief = None
            self._backup_hash = None
            self.viewport.set_scene(file.empty())

    def open_scene(self):
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("Open scene"), self.scene_folder(), FILE_FILTER)
        if path:
            self.load_path(path)

    def load_path(self, path):
        """Load a scene from a file (Open dialog, double-click on a scene)."""
        from .core import model
        try:
            # Mule runs on the core: a file in the core format is read directly, one of the file versions 1–6
            # (older Mule) is converted once (core/file.py, core/from_legacy.py, sketch_machine/legacy_1_6)
            scene, data = file.open_scene(path)
        except Exception as exc:  # file broken or wrong format
            QMessageBox.warning(self, tr("Open failed"), str(exc))
            return
        self.last_brief = None
        # (converted: Save never overwrites the old file – the old Mule could no longer read it afterwards;
        # file.save rejects it too. The session has no path yet, "Save" asks for the name and suggests
        # Session.location: <name>_core.mule)
        self._backup_hash = None
        backup.add_recent(path)
        if data.get("views"):  # viewport layout with all cameras
            self.views.set_state(data["views"])
        self.viewport.set_scene(scene)
        if data.get("format") != model.FORMAT:
            missing = scene.report.get("missing") or {}
            held = sum((scene.report.get("held") or {}).values())
            self.statusBar().showMessage(
                tr("Scene from an older Mule converted – saving creates a new file, the old one stays.")
                + (" " + tr("{0} surface(s) carried over with their shape only (frozen: their border was not in "
                            "their object).").format(held) if held else "")
                + (" " + tr("Not carried over:") + " " + ", ".join(f"{k} {v}" for k, v in missing.items()) if missing else ""),
                12000)
        without = read.without_shape(scene.core)
        if without:
            self.statusBar().showMessage(tr("{0} surface(s) without a shape are not shown").format(len(without)), 12000)
        if scene.warnings:
            QMessageBox.warning(self, tr("Geometry missing"),
                                tr("These files could not be loaded:\n\n") + "\n".join(scene.warnings))

    def import_geometry(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Import geometry"), os.path.dirname(self.location or ""),
                                                GEOMETRY_FILTER)
        for path in paths:
            self.statusBar().showMessage(tr("Loading {0} …").format(os.path.basename(path)))
            QApplication.setOverrideCursor(Qt.WaitCursor)
            QApplication.processEvents()
            try:
                top = self.viewport.import_mesh(path)
            except Exception as exc:
                QMessageBox.warning(self, tr("Import failed"), f"{os.path.basename(path)}:\n{exc}")
                continue
            finally:
                QApplication.restoreOverrideCursor()
            from .core import read
            sc = self.viewport.scene
            core = sc.core
            parts = [core.objects[i] for i in [top] + core.below(top) if core.objects[i].kind == "mesh"]
            tris = sum(read.mesh_net(m).triangle_count for m in parts)
            copies = sum(read.mesh_net(m).scatter.instance_count for m in parts if read.mesh_net(m).scatter is not None)
            self.statusBar().showMessage(tr("Imported: {0} ({1:,} triangles").format(core.objects[top].name, tris)
                                         + (tr(", {0:,} instances shown only").format(copies) if copies else "")
                                         + (tr(", {0} meshes in the file's hierarchy)").format(len(parts)) if len(parts) > 1 else ")"),
                                         5000)

    def import_reference(self, name):
        """Reference object in real size (person 1.80 m, car, house) at the origin – only for comparing sizes."""
        from .core import hierarchy
        path = os.path.join(paths.REFERENCE_DIR, name + ".usda")
        try:
            top = self.viewport.import_mesh(path)
        except Exception as exc:
            QMessageBox.warning(self, tr("Import failed"), f"{os.path.basename(path)}:\n{exc}")
            return
        sc = self.viewport.scene
        lo, hi = hierarchy.box(sc.core, [top])
        self.statusBar().showMessage(tr("Reference object inserted: {0} ({1:.2f} × {2:.2f} × {3:.2f} m)").format(
            sc.core.objects[top].name, *(hi - lo)), 5000)

    def save_scene(self, quiet=False):
        """Save; quiet: without a window - an error comes back as OSError (MCP: a dialog blocked the call)."""
        if self.path is None:
            return self.save_scene_as()
        self.commit_boards()
        try:
            file.save(self.viewport.scene, self.path, extra={"views": self.views.state()})
        except OSError as exc:
            if quiet:
                raise
            QMessageBox.warning(self, tr("Save failed"), str(exc))
            return False
        backup.add_recent(self.path)
        try:
            project.prepare_scene(self.path)  # (in a Mule project: its brief and live folder are there from the start)
        except OSError:
            pass
        self._update_title()
        self.statusBar().showMessage(tr("Saved: {0}").format(self.path), 4000)
        return True

    def init_project(self):
        """File > New Mule Project: lay out a project folder (project.py) and save the open scene into its 04_mule."""
        start = project.find(self.location)
        start = os.path.dirname(start) if start else os.path.join(os.path.expanduser("~"), "Desktop")
        root = QFileDialog.getExistingDirectory(self, tr("Choose or make the project folder (its name is the "
                                                         "project's name)"), start)
        if not root:
            return False
        if project.find(root) not in (None, os.path.abspath(root)):
            QMessageBox.warning(self, tr("New Mule Project"), tr("„{0}“ lies inside the Mule project „{1}“ – "
                                "choose a folder outside of it.").format(root, project.find(root)))
            return False
        fresh = not os.listdir(root) or os.path.isfile(os.path.join(root, project.MARKER))
        if not fresh and QMessageBox.question(self, tr("New Mule Project"), tr("„{0}“ already has content. Add the "
                "Mule folders to it? Nothing that is there is changed or moved.").format(root)) != QMessageBox.Yes:
            return False
        try:
            root = project.create(root)
        except OSError as exc:
            QMessageBox.warning(self, tr("New Mule Project"), str(exc))
            return False
        self.statusBar().showMessage(tr("Mule project: {0}").format(root), 8000)
        if self.path and project.find(self.path) == root:
            return True  # (the scene already lies in it)
        name = assoc.strip_ext(os.path.basename(self.path)) if self.path else os.path.basename(root)
        path, _ = QFileDialog.getSaveFileName(self, tr("Save the scene into the project"),
                                              os.path.join(project.mule_folder(root), name + assoc.EXT), FILE_FILTER)
        if not path:
            return True
        before, self.path = self.path, assoc.with_ext(path)
        if not self.save_scene():
            self.path = before
        return True

    def brief_start(self):
        """Where the brief of the open scene goes by default: in a Mule project 05_built/<project>_brief, else beside it."""
        return (project.brief_home(self.location) if self.path else None) or             os.path.join(self.scene_folder(), f"{self.scene_base()}_brief")

    @property
    def path(self):
        """The file that "Save" writes to without asking – it belongs to the open session (Session.path; None: new
        or converted and not yet saved)."""
        return self.viewport.scene.path

    @path.setter
    def path(self, value):
        self.viewport.scene.path = value or None

    @property
    def location(self):
        """What the open scene stands for – name and folder for backups, brief export, review (Session.location)."""
        return self.viewport.scene.location

    def scene_folder(self):
        """The folder of the open scene (next to its file; new and unsaved: Documents/Mule, like the backups)."""
        return os.path.dirname(os.path.abspath(self.location)) if self.location else backup.home()

    def scene_base(self):
        return assoc.strip_ext(os.path.basename(self.location or "skizze"))

    def export_brief_to(self, folder=None):
        """Export the brief without a dialog (MCP export_brief): with the saved assignment, without focus. Without folder
        next to the scene as <scene>_brief. Returns the folder."""
        from . import brief
        base = self.scene_base()
        self.commit_boards()
        task = brief.task_clean(read.brief(self.viewport.scene.core)[0])
        if folder is None and task.get("based_on"):  # review round
            return self._export_review_round(task, None, None)
        target = folder or self.brief_start()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            brief.export(self.viewport.scene, self.viewport, target, base)
        finally:
            QApplication.restoreOverrideCursor()
        self.last_brief = target
        live.remember_brief(self.location, target)
        self.statusBar().showMessage(tr("Sketch Brief (via the AI assistant): {0}").format(target), 8000)
        return target

    def claude_prompt(self, target):
        """Autoprompt for the AI chat after the export (as in the brief dialog)."""
        from .brief_dialog import autoprompt
        return autoprompt(self.scene_base(), target, read.brief(self.viewport.scene.core)[0])

    def export_brief(self):
        """Export the Sketch Brief (brief.md, brief.json, views, scene.usd, note images) into a folder."""
        from PySide6.QtWidgets import QDialog
        from . import brief, review_round
        from .brief_dialog import BriefDialog
        scene = self.viewport.scene
        # selection as focus only if checked (otherwise a forgotten selection would narrow the brief)
        chosen = [i for i in self.viewport.ws.selection if read.find(scene.core, i) is not None]
        self.commit_boards()
        QApplication.setOverrideCursor(Qt.WaitCursor)  # analysis for the hints in the dialog (reused on export)
        try:
            data = brief.analyse(scene)
        finally:
            QApplication.restoreOverrideCursor()
        base = self.scene_base()
        start = self.brief_start()
        from . import timing_export
        old_task, clarified = read.brief(scene.core)  # (task and clarifications are in the core, object "brief")
        interp = read.shots(scene).interp
        dlg = BriefDialog(self, old_task, len(chosen), brief.precheck(scene, data), base, start,
                          clarified, interp if timing_export.has_cameras(scene) else None)
        if dlg.exec() != QDialog.Accepted:
            return
        task, switch = dlg.values(), dlg.switch_folder()
        if timing_export.has_cameras(scene) and dlg.timing_interp() != interp:
            self._set_timing_interp(dlg.timing_interp())  # remembered with the scene (also applies to the USD export)
        if task != old_task or dlg.clear_clarified:  # (Delete in the dialog: discard what was clarified with the AI)
            hierarchy.write_brief(scene.core, task, {} if dlg.clear_clarified else None)
        self._update_title()
        focus = chosen if dlg.focus.isChecked() else None
        copy_prompt = dlg.copy_prompt.isChecked()
        prefs.put("brief_copy_prompt", copy_prompt)
        if task.get("based_on"):  # review round for the running chat
            if not switch:
                return self._export_review_round(task, focus, data, copy_prompt, dlg)
            target = switch  # another type of brief in the same folder
        else:
            home = project.brief_home(self.location) if self.path else None  # (one brief per Mule project)
            folder = QFileDialog.getExistingDirectory(self, tr("Choose a folder for the Sketch Brief"),
                                                      home or os.path.dirname(start))
            if not folder:
                return
            target = project.export_target(self.location, folder, base) if home else                 review_round.export_target(folder, base)
            if target != home and os.path.basename(target) != f"{base}_brief" and review_round.is_brief(target):
                # a brief with another name was picked (older version of the scene, or another object)
                if QMessageBox.question(self, tr("Update brief"), tr("{0} already is a Sketch Brief. Update it with "
                "the scene „{1}“? Its notes and pictures are replaced, results stay. (For a separate brief, choose a "
                "folder outside of it.)").format(target, base)) != QMessageBox.Yes:
                    return
        from . import brief_v4, recipes
        if task.get("recipe") and recipes.find(task["recipe"]) is None:
            # the chosen recipe went missing or broke after the dialog (e.g. edited meanwhile): never switch silently
            if QMessageBox.question(self, tr("Brief recipe"), tr("The recipe „{0}“ is not installed or not usable "
            "right now. Export with Mule Default?").format(task["recipe"])) != QMessageBox.Yes:
                return
        if brief_v4.running(target, recipes.get(task.get("recipe"))):  # do not swap rules in the middle of a run
            if QMessageBox.question(self, tr("Run in progress"), tr("A run is already going on in {0}. Rules, roles "
            "and hooks stay as they are; only content and "
            "pictures are rewritten (brief.md, project.md, "
            "views, notes). Export anyway?").format(brief_v4.work_dir(target)) if not switch else
            tr("A run is already going on in {0}. Changing the type of the brief ends its way of working: rules, roles "
            "and hooks are replaced, results stay. Change it?").format(brief_v4.work_dir(target))) != QMessageBox.Yes:
                return
        self.commit_boards()
        saved = []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            files = brief.export(self.viewport.scene, self.viewport, target, base, focus=focus, data=data,
                                 switch=bool(switch), saved=saved)
        except Exception as exc:
            QMessageBox.warning(self, tr("Export failed"), str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.last_brief = target
        live.remember_brief(self.location, target)
        self.statusBar().showMessage(tr("Sketch Brief: {0} files in {1}").format(len(files), target), 8000)
        if copy_prompt and dlg.prompt_text():  # autoprompt for the AI chat (subscription): paste, the AI reads the brief
            # (with a switch the sentence already names the brief's folder)
            QApplication.clipboard().setText(dlg.prompt_text(None if switch else target))
            self.statusBar().showMessage(tr("Sketch Brief in {0} – autoprompt copied: start a new AI session in "
            "exactly this folder, then Ctrl+V").format(target), 10000)
        if saved:  # nothing a run wrote is lost – say where it is
            QMessageBox.information(self, tr("Update brief"), tr("{0} file(s) in this brief had been changed since the "
            "last export. Mule saved them before replacing or removing them, in:\n{1}").format(
                len(saved), os.path.join(brief_v4.work_dir(target), recipes.KEPT_DIR)))

    def _export_review_round(self, task, focus, data, copy_prompt=False, dlg=None):
        """"Builds on": export as a review round into the brief folder of the running chat (review_round.py) - without
        folder choice, without package and hooks. -> folder of the round or None."""
        from . import brief, review_round
        from .brief_dialog import autoprompt
        if not review_round.is_brief(task["based_on"]):
            if dlg is None:  # MCP: message to Claude instead of dialog
                raise ValueError(f"no Sketch Brief (brief.json) in {task['based_on']} – the review round needs the "
                                 "brief folder of the running chat (export dialog, „Baut auf“)")
            QMessageBox.warning(self, tr("Review round"), tr("There is no Sketch Brief (brief.json) in {0}. Under "
            "“Builds on”, choose the brief folder the running chat "
            "works in.").format(task["based_on"]))
            return None
        base = review_round.base_of(task["based_on"])
        target = review_round.next_folder(base)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            files = brief.export(self.viewport.scene, self.viewport, target, self.scene_base(), focus=focus, data=data,
                                 review_round=True)
        except Exception as exc:
            if dlg is None:
                raise
            QMessageBox.warning(self, tr("Export failed"), str(exc))
            return None
        finally:
            QApplication.restoreOverrideCursor()
        self.last_brief = base  # what was clarified (write_clarified) belongs into the brief of the running run
        live.remember_brief(self.location, base)
        n = review_round.round_number(target)
        self.statusBar().showMessage(tr("Review round {0}: {1} files in {2}").format(n, len(files), target), 8000)
        if copy_prompt:
            own = dlg is not None and not dlg._prompt_auto and dlg.prompt.toPlainText().strip()
            QApplication.clipboard().setText(own or autoprompt(self.scene_base(), target, task))
            self.statusBar().showMessage(tr("Review round {0} in {1} – sentence copied: paste it into the running "
            "chat (Ctrl+V)").format(n, target), 12000)
        return target

    def export_usd(self):
        """Scene as USD (usd_export): hierarchy, surfaces as polymeshes, imported meshes referenced -
        resolution of the surfaces as a multiple of the one in the viewport."""
        from . import usd_export
        start = os.path.join(self.scene_folder(), f"{self.scene_base()}.usd")
        path, _ = QFileDialog.getSaveFileName(self, tr("Export scene as USD"), start,
                                              tr("USD binary (*.usd *.usdc);;USD text (*.usda)"))
        if not path:
            return
        options = self._usd_options()
        if options is None:
            return
        mult, tubes = options
        self.commit_boards()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            usd_export.write(self.viewport.scene, path, mult=mult, tubes=tubes)
        except Exception as exc:
            QMessageBox.warning(self, tr("Export failed"), str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.statusBar().showMessage(tr("Scene as USD: {0}").format(path), 8000)

    def _usd_options(self):
        """Small dialog: resolution of the surfaces (x viewport) and whether lines additionally come as tubes.
        None: cancelled."""
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout
        from . import usd_export
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Scene as USD"))
        form = QFormLayout(dlg)
        mult = QDoubleSpinBox(decimals=2, minimum=0.25, maximum=4.0, singleStep=0.25, value=usd_export.DEFAULT_MULT)
        mult.setToolTip(tr("Grid surfaces (lofts, curve surfaces) relative to the viewport density – which is very "
        "dense for smooth display; imported geometry always stays as it is"))
        form.addRow(tr("Surface resolution (× viewport):"), mult)
        tubes = QCheckBox(tr("Also export lines as tubes (polymesh, diameter = stroke width)"))
        form.addRow(tubes)
        from PySide6.QtWidgets import QComboBox
        from . import timing_export
        scene = self.viewport.scene
        interp = QComboBox()  # timing cameras: only if there are any
        interp.addItem(tr("stepped – as in Mule (each position holds until the next)"), "step")
        interp.addItem(tr("linear between the positions (make it smooth afterwards in your 3D software)"), "linear")
        interp.setCurrentIndex(1 if read.shots(scene).interp == "linear" else 0)
        form.addRow(tr("Shot cameras:"), interp)
        form.setRowVisible(interp, timing_export.has_cameras(scene))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec() != QDialog.Accepted:
            return None
        if timing_export.has_cameras(scene) and interp.currentData() != read.shots(scene).interp:
            self._set_timing_interp(interp.currentData())
        return mult.value(), tubes.isChecked()

    def _set_timing_interp(self, interp):
        """Camera interpolation for the export ("step"/"linear"): content of the scene, written into the core (timing
        settings of the scene object) as an undo step of its own."""
        core = self.viewport.scene.core
        e = core.objects[0].settings
        core.write(0, settings=dict(e, timing=dict(e["timing"], interp=interp)))
        core.step()
        self.viewport._changed()
        self._update_title()

    def export_curves(self):
        """Only the curves (curve_export): USD for 3D programs or JSON for scripts and AI chats."""
        from . import curve_export
        options = self._curve_options()
        if options is None:
            return
        kind, hidden, tubes = options
        filters = tr("Curves as JSON (*.json)") if kind == "json" else tr("USD binary (*.usd *.usdc);;USD text "
        "(*.usda)")
        path, _ = QFileDialog.getSaveFileName(self, tr("Export curves"),
                                              curve_export.default_path(self.location, kind), filters)
        if not path:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if kind == "json":
                count, dropped = curve_export.write_json(self.viewport.scene, path, hidden, self.viewport.fov)
            else:
                count, dropped = curve_export.write_usd(self.viewport.scene, path, hidden, tubes, self.viewport.fov)
        except Exception as exc:
            QMessageBox.warning(self, tr("Export failed"), str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.statusBar().showMessage(tr("{0} curves, {1} duplicates left out: {2}").format(count, dropped, path), 8000)

    def _curve_options(self):
        """Small dialog: format, hidden items, tubes (USD only). None: cancelled; otherwise (format, hidden, tubes)."""
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QRadioButton
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Export curves"))
        form = QFormLayout(dlg)
        usd = QRadioButton(tr("USD – for Houdini, Blender, Maya"), checked=True)
        form.addRow(usd)
        form.addRow(QRadioButton(tr("JSON – for scripts and AI chats (readable text)")))
        hidden = QCheckBox(tr("Include hidden objects"))
        form.addRow(hidden)
        tubes = QCheckBox(tr("Also as tubes (polymesh, diameter = stroke width)"))
        usd.toggled.connect(tubes.setEnabled)
        form.addRow(tubes)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec() != QDialog.Accepted:
            return None
        return ("usd" if usd.isChecked() else "json"), hidden.isChecked(), usd.isChecked() and tubes.isChecked()

    def save_scene_as(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Save scene"),
                                              self.location or os.path.join(self.scene_folder(), "szene" + assoc.EXT),
                                              FILE_FILTER)
        if not path:
            return False
        before, self.path = self.path, assoc.with_ext(path)
        if not self.save_scene():
            self.path = before  # (rejected, e.g. a scene of an older Mule as target: file.save)
            return False
        return True

    def closeEvent(self, e):
        self.commit_boards()
        if self._confirm_discard():
            if self.recorder.active:
                self.recorder.stop()
            if self.live.active:
                self.live.end()
            if self.review.active:
                self.review.stop()  # Claude fetches the transcript later (review_read)
            if self.__dict__.get("_review_layout_on"):
                self.viewport.ws.review_tab = False
                self._review_layout(False)  # (the next start begins in drawing: the outliner on top)
            prefs.settings().setValue("window_state", self.saveState())
            e.accept()
        else:
            e.ignore()


def main():
    """Everything in one go (self-test, or with the start animation switched off); the normal start goes through
    launch.py, which shows the animation while this module is still loading."""
    paths.start_log()
    if "--selftest" in sys.argv:
        from . import selftest
        selftest.use_throwaway_settings()
    app = startup.make_application()
    window = make_window(app)
    startup.start(window, lambda: show_window(window))
    sys.exit(app.exec())


def make_window(app):
    """The main window with the AI connection, not shown yet. Exits here in a self-test."""
    window = MainWindow()
    if "--selftest" in sys.argv:
        from . import selftest
        sys.exit(selftest.run(window, app, sys.argv[sys.argv.index("--selftest") + 1]))
    from . import mcp_server
    window.mcp = None
    if prefs.get("mcp_on"):  # the AI assistant sees the scene: http://127.0.0.1:<port>/mcp (Preferences → Brief & AI)
        mcp_server.PORT = prefs.get("mcp_port")
        window.mcp = mcp_server.start(window, mcp_server.PORT)
    if not os.environ.get("MULE_TITLE_TAG"):  # (a tagged prototype does not grab the double-click)
        assoc.register()  # double-click on a .mule scene opens this Mule (Windows only, per user)
    return window


def show_window(window):
    """Shows the window once the start animation is over; then the scene from a double-click and the intro question."""
    from . import mcp_server
    window.show()
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):  # double-click on a scene; load after showing
        QTimer.singleShot(startup.FADE_MS + 50, lambda: window.load_path(sys.argv[1]))
    from . import intro
    QTimer.singleShot(startup.FADE_MS + 600, lambda: intro.ask_at_first_start(window))  # once: offer the intro
    from . import updates
    QTimer.singleShot(startup.FADE_MS + 1500, lambda: updates.at_startup(window))  # at most once a day
    if window.mcp is None and prefs.get("mcp_on"):  # port taken: otherwise the AI silently talks to the other Mule
        QTimer.singleShot(startup.FADE_MS + 100, lambda: window.statusBar().showMessage(tr(
            "AI connection off: port {0} is in use (is another Mule running?) – the AI then sees the other Mule"
        ).format(mcp_server.PORT), 20000))


def _set_quiet(widget, value):
    """Set a slider or check without triggering its own handler (the value comes from the preferences)."""
    if (widget.isChecked() if hasattr(widget, "isChecked") and widget.isCheckable() else widget.value()) == value:
        return
    widget.blockSignals(True)
    if hasattr(widget, "setChecked") and widget.isCheckable():
        widget.setChecked(bool(value))
    else:
        widget.setValue(value)
    widget.blockSignals(False)


def _open_folder(path):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def _length_text(d):
    """Length in world units (meters) readable: mm, cm or m."""
    return f"{d * 1000:.2g} mm" if d < 0.01 else f"{d * 100:.2g} cm" if d < 1 else f"{d:.2g} m"


def _spacer(width):
    """Fixed spacing in a bar (sliders do not bump into neighboring icons)."""
    w = QWidget()
    w.setFixedWidth(width)
    return w
