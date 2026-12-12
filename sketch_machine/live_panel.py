"""Live review, what one sees of it (live.py does the work): the "Live" panel with the parts and their states, and the bar
at the bottom of the view while a message is being made."""
import os

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import brief_v4, live, prefs, project, ui
from .core import read
from .i18n import tr


def state_text(state):
    return {live.DRAFT: tr("in your message"), live.SENT: tr("sent"), live.WORKING: tr("being worked on"),
            live.APPROVED: tr("approved"), live.NEW: tr("new"), live.SEEN: tr("seen"), live.UPDATED: tr("updated"),
            live.FIXED: tr("in the scene")}[state]


ORDER = {live.DRAFT: 0, live.NEW: 1, live.UPDATED: 2, live.WORKING: 3, live.SENT: 4, live.SEEN: 5, live.APPROVED: 6,
         live.FIXED: 7}
_DOTS = {}


def dot(state):
    if state not in _DOTS:
        pix = QPixmap(28, 28)
        pix.fill(Qt.transparent)
        g = QPainter(pix)
        g.setRenderHint(QPainter.Antialiasing)
        color = QColor.fromRgbF(*live.COLORS[state])
        if state in (live.SENT, live.FIXED):  # sent, nobody is on it yet / taken into the scene: only a ring
            pen = g.pen()
            pen.setColor(color)
            pen.setWidth(4)
            g.setPen(pen)
            g.drawEllipse(7, 7, 14, 14)
        else:
            g.setPen(Qt.NoPen)
            g.setBrush(color)
            g.drawEllipse(5, 5, 18, 18)
        g.end()
        _DOTS[state] = QIcon(pix)
    return _DOTS[state]


class LivePanel(QWidget):
    """Parts of the live folder with version and state; click: fly there, right click: versions, approve."""

    def __init__(self, session):
        super().__init__()
        self.live = session
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 8, 8, 8)
        self.start = QPushButton(tr("Start Live Review …"))
        self.start.clicked.connect(self.toggle)
        self.copy = QPushButton(tr("Copy Text for the Agent"))
        self.copy.setToolTip(tr("One sentence with the folder – paste it into the chat with your agent, it finds everything "
                                "else there"))
        self.copy.clicked.connect(self.copy_prompt)
        self.other = QPushButton(tr("Other Folder …"))
        self.other.setToolTip(tr("A live review in a folder you choose (with a brief, Mule uses the live folder in its "
                                 "work folder by itself)"))
        self.other.clicked.connect(lambda: (self.live.end(), self.choose(ask=True)))
        self.load = QPushButton(tr("Load New Deliveries"))
        self.load.setToolTip(tr("Bring in what the agents delivered since – without starting a Live Review: no "
                                "recording, nothing goes to them. Stops by itself when everything new is in"))
        self.load.clicked.connect(lambda: self.load_new())
        self.load_from = QPushButton(tr("Load From …"))
        self.load_from.setToolTip(tr("Load New Deliveries from a folder you choose – for a scene that has none yet, or "
                                     "another one"))
        self.load_from.clicked.connect(lambda: self.load_new(ask=True))
        top = QHBoxLayout()
        top.addWidget(self.start)
        top.addWidget(self.load)
        top.addWidget(self.load_from)
        top.addWidget(self.other)
        top.addWidget(self.copy)
        box.addLayout(top)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setStyleSheet(f"color: {ui.TEXT_DIM};")
        box.addWidget(self.info)
        self.follow = QCheckBox(tr("Swap parts as they arrive"))
        self.follow.setChecked(True)
        self.follow.toggled.connect(self.live.set_follow)
        self.colors = QCheckBox(tr("Show colors"))
        self.colors.setChecked(True)
        self.colors.setToolTip(tr("While a Live Review runs, parts are tinted by their state: purple new, green updated "
                                  "after your feedback, red being built, orange in your message. A part you clicked "
                                  "once has no color"))
        self.colors.toggled.connect(lambda on: self.live.set_colors(on=on))
        self.approved_on = QCheckBox(tr("Approved"))
        self.approved_on.setToolTip(tr("Also tint approved parts turquoise"))
        self.approved_on.toggled.connect(lambda on: self.live.set_colors(approved=on))
        self.outline_on = QCheckBox(tr("Outline"))
        self.outline_on.setToolTip(tr("Also draw an outline on the edge of each colored part"))
        self.outline_on.toggled.connect(lambda on: self.live.set_colors(outline=on))
        self.watch = QCheckBox(tr("Watch Live Folder"))
        self.watch.setToolTip(tr("New deliveries come in by themselves while the scene is open – without a review, "
                                 "nothing recorded or sent. Stays on until you switch it off"))
        self.watch.toggled.connect(self.set_watching)
        self.align = QPushButton(tr("Align Scale …"))
        self.align.setToolTip(tr("Scale the sketch evenly – the same in all directions, around the origin – to the size "
                                 "of what the agents delivered. One undo step; the delivered parts stay"))
        self.align.clicked.connect(lambda: self.live.window.align_sketch())
        row = QHBoxLayout()
        row.addWidget(self.watch)
        row.addWidget(self.follow)
        row.addWidget(self.colors)
        row.addWidget(self.approved_on)
        row.addWidget(self.outline_on)
        row.addStretch()
        row.addWidget(self.align)
        box.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels([tr("Part"), tr("Version"), tr("State")])
        self.tree.setColumnWidth(0, 170)
        self.tree.setColumnWidth(1, 60)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self.fly(it.data(0, Qt.UserRole)))
        box.addWidget(self.tree, 1)
        self._shown = None
        self._later = QTimer(self, interval=60, singleShot=True)  # (many parts at once: one look)
        self._later.timeout.connect(self.refresh)
        self.live.changed.connect(self._later.start)
        self.refresh()

    def toggle(self):
        if self.live.recording:
            self.live.stop()
        elif self.live.winding or self.live.catching:
            self.live.end()
        else:
            self.choose()

    def choose(self, ask=False):
        """Start a live review: in the live folder of the scene's brief, else where its live parts come from (nothing to
        choose), otherwise – or with ask – in a folder the artist picks."""
        if self.live.window.review.active and not self.live.recording:  # (its recording would be lost)
            self.live.said.emit(tr("A Review Round is recording – send or stop it first"))
            return
        if not ask:
            try:
                path = live.brief_folder(self.live.window)
            except OSError:
                path = None
            path = path or live.parts_folder(self.live.window)  # (no brief: where the scene's live parts come from)
            if not path:
                try:  # (a scene in a Mule project: its live folder in 05_built, before any brief)
                    path = live.project_folder(self.live.window)
                except OSError:
                    path = None
            if path:
                return self.begin(path)
        last = prefs.settings().value("live_folder") or ""
        suggestion = last if os.path.isdir(last) else live.default_folder(self.live.window.location)
        os.makedirs(suggestion, exist_ok=True)
        path = QFileDialog.getExistingDirectory(self, tr("Folder for the live review (parts come in, feedback goes out)"),
                                                suggestion)
        if path:
            self.begin(path)

    def load_new(self, ask=False):
        """Load New Deliveries (once, it stops by itself)."""
        if self.live.active:
            self.live.said.emit(tr("Mule is watching the live folder – new parts come in by themselves"))
            return
        path = self._folder(ask)
        if path:
            try:
                self.live.catch_up(path)
            except OSError as exc:
                self.live.said.emit(tr("The folder cannot be used: {0}").format(exc))

    def set_watching(self, on):
        """Watch Live Folder on/off: new deliveries come in by themselves while the scene is open (no review)."""
        if not on:
            if self.live.watching:
                self.live.end()
                self.live.said.emit(tr("Stopped watching the live folder"))
            return
        if self.live.watching:
            return
        if self.live.recording or self.live.winding:
            self.live.said.emit(tr("A Live Review is running – it loads new deliveries anyway"))
            self.live.changed.emit()  # (the switch goes back)
            return
        if self.live.window.review.active:
            self.live.said.emit(tr("A Review Round is recording – send or stop it first"))
            self.live.changed.emit()
            return
        path = self._folder(False)
        if not path:
            self.live.changed.emit()
            return
        if self.live.catching:
            self.live.end()
        try:
            self.live.watch(path)
        except OSError as exc:
            self.live.said.emit(tr("The folder cannot be used: {0}").format(exc))
            self.live.changed.emit()

    def _folder(self, ask):
        """The live folder to load from: where the scene's live parts came from, else the one last used with this
        scene, else the brief's; otherwise – or with ask – the artist picks it (never silently the folder of another
        scene: a fresh scene would have pulled in the kitchen). None: cancelled."""
        path = None
        if not ask:
            path = live.parts_folder(self.live.window) or live.remembered_live(self.live.window)
            if not path:
                try:
                    path = live.brief_folder(self.live.window) or live.project_folder(self.live.window)
                except OSError:
                    path = None
        if not path:
            last = prefs.settings().value("live_folder") or ""
            path = QFileDialog.getExistingDirectory(
                self, tr("Live folder to load from (the folder with parts/ inside)"),
                last if os.path.isdir(last) else live.default_folder(self.live.window.location))
        if not path:
            return None
        if not os.path.isdir(os.path.join(path, "parts")) and os.path.isdir(os.path.join(path, "live", "parts")):
            path = os.path.join(path, "live")  # (the work folder picked instead of its live folder)
        return path

    def begin(self, path):
        prefs.settings().setValue("live_folder", path)
        live.remember_live(getattr(self.live.window, "location", None), path)
        try:
            self.live.start(path)
        except OSError as exc:
            self.live.said.emit(tr("The folder cannot be used: {0}").format(exc))
            return
        self.copy_prompt()
        self.live.window._offer_whisper()

    def copy_prompt(self):
        if self.live.folder is not None:
            QApplication.clipboard().setText(self.live.prompt())
            self.live.said.emit(tr("Text for the agent is on the clipboard (Ctrl+V in the chat)"))

    def fly(self, name):
        p = self.live.folder.parts.get(name) if self.live.active else None
        oid = (p.object if p.object is not None else self.live.fixed_object(name)) if p is not None else None
        if oid is not None and read.find(self.live.core, oid) is not None:
            self.live.window.viewport.focus(oid)

    def _where(self):
        """Where Load New Deliveries would look, said before it is pressed."""
        w = self.live.window
        found = live.parts_folder(w) or live.remembered_live(w)
        if not found and w.path:
            home = project.brief_home(w.location)
            found = brief_v4.live_dir(home) if home else None
        if found:
            return tr("Load New Deliveries looks in: {0}").format(live.short_folder(found))
        return tr("This scene has no live folder yet: Load New Deliveries uses its brief's, or asks you")

    def refresh(self):
        on = self.live.active
        self.start.setText(tr("Stop Live Review") if self.live.recording else
                           tr("Stop Waiting for the Agents") if self.live.winding else
                           tr("Stop Watching") if self.live.watching else
                           tr("Stop Loading") if self.live.catching else tr("Start Live Review …"))
        self.load.setVisible(not on)
        self.watch.blockSignals(True)
        self.watch.setChecked(self.live.watching)
        self.watch.blockSignals(False)
        self.load_from.setVisible(not on)
        self.copy.setEnabled(self.live.folder is not None)
        self.follow.setEnabled(on)
        self.colors.setEnabled(on)
        self.approved_on.setEnabled(on and self.live.show_colors)
        self.outline_on.setEnabled(on and self.live.show_colors)
        if not on:
            self.info.setText(tr("Live Review – like a live session with your supervisor: agents deliver parts into a "
                                 "folder while they build, Mule shows them at once. Click a part, talk, press Enter: it "
                                 "goes straight back to them. For the first brief and big changes that belong together: "
                                 "a Review Round (Review menu).")
                              + "\n\n" + self._where())
            self.tree.clear()
            self._shown = None
            return
        f = self.live.folder
        waiting = self.live.waiting()
        loading = len(self.live._asked)
        text = [f.path]
        if self.live.winding:
            text.insert(0, "⏳ " + tr("Live Review: agents still working … ({0} open message(s)) – not recording, "
                                      "Mule loads what they deliver and stops by itself when all are answered")
                        .format(self.live.open_messages()))
        if self.live.watching:
            text.insert(0, "👁 " + tr("Watching the live folder – no review, new deliveries come in by themselves"))
        elif self.live.catching:
            text.insert(0, "⟳ " + tr("Loading new deliveries – no review, it stops by itself"))
        if loading:
            text.append(tr("loading {0} part(s) …").format(loading))
        if waiting:
            text.append(tr("{0} new version(s) are waiting").format(len(waiting)))
        if self.live.sending:
            text.append(tr("{0} message(s) are being written down …").format(len(self.live.sending)))
        if not f.parts:
            text.append(tr("No parts yet – the folder “parts” is empty"))
        if f.said_back:
            text.append(tr("Answer to {0}").format(f.said_back))
        self.info.setText("\n".join(text))
        rows = []
        for p in f.parts.values():
            state = self.live.state(p)
            fixed = self.live.fixed_version(p.name)
            v = f"v{fixed or p.version}" + (f" / {p.latest}" if p.latest != (fixed or p.version) else "")
            what = tr("cannot be read") if p.error else state_text(state)
            if fixed and p.latest > fixed:
                what = tr("in the scene – v{0} waits").format(p.latest)
            elif p.object is None and not p.error and not fixed:
                if p.gone_since is not None:
                    continue
                what = tr("loading …")
            tip = [p.name]
            if p.info.get("triangles"):
                tip.append(tr("{0:,} triangles").format(p.info["triangles"]))
            if p.info.get("instances"):
                tip.append(tr("{0:,} instances (shown only)").format(p.info["instances"]))
            tip += [x for x in (p.error, p.note and tr("Note: {0}").format(p.note), p.by and tr("From: {0}").format(p.by)) if x]
            tip += p.info.get("notes") or []
            tip += [f"{m.id}: {state_text(m.state)}" for m in f.open_for(p.name)]
            if fixed:
                o = self.live.core.objects.get(self.live.fixed_object(p.name))
                tip.append(tr("Taken into the scene: {0}").format(o.settings.get("path") if o is not None else ""))
            rows.append((ORDER[state], p.name, state, v, what, "\n".join(tip), bool(p.error)))
        rows.sort(key=lambda r: (r[0], r[1].lower()))
        if rows == self._shown:
            return
        self._shown = rows
        chosen = {i.data(0, Qt.UserRole) for i in self.tree.selectedItems()}
        at = self.tree.verticalScrollBar().value()
        self.tree.clear()
        for _o, name, state, v, what, tip, bad in rows:
            it = QTreeWidgetItem([name, v, what])
            it.setData(0, Qt.UserRole, name)
            it.setIcon(0, dot(state))
            for c in range(3):
                it.setToolTip(c, tip)
            if bad:
                it.setForeground(2, QColor("#e0605a"))
            self.tree.addTopLevelItem(it)
            it.setSelected(name in chosen)
        self.tree.verticalScrollBar().setValue(at)

    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is None or not self.live.active:
            return
        self.menu_for(item.data(0, Qt.UserRole)).exec(self.tree.viewport().mapToGlobal(pos))

    def menu_for(self, name):
        chosen = [i.data(0, Qt.UserRole) for i in self.tree.selectedItems()] or [name]
        p = self.live.folder.parts[name]
        menu = QMenu(self)
        menu.addAction(tr("Fly There"), lambda: self.fly(name))
        if self.live.fixed_version(name):  # taken into the scene: no versions to show, it can only become live again
            menu.addAction(tr("Make Live Again"), lambda: [self.live.unfix(n) for n in chosen if self.live.fixed_version(n)])
            return menu
        a = menu.addAction(tr("Approve"), lambda: self.live.approve([n for n in chosen if self.live.folder.parts[n].version]))
        a.setToolTip(tr("Good as it is: the part is copied out of the live folder and taken into the scene for good"))
        menu.addSeparator()
        have = self.live.versions(name)
        for number, _path in reversed(have[-12:]):
            a = QAction(tr("Show version {0}").format(number) + (tr(" (newest)") if number == have[-1][0] else ""), menu)
            a.setCheckable(True)
            a.setChecked(number == p.version)
            a.triggered.connect(lambda _=False, n=number: self.live.show_version(name, n))
            menu.addAction(a)
        return menu


class LiveBar(QFrame):
    """At the bottom of the view while a message is being made: what it is about, type along, send, approve, discard."""

    def __init__(self, session, area):
        super().__init__(area)
        self.live, self.area = session, area
        self.setObjectName("live_bar")
        orange = QColor.fromRgbF(*live.COLORS[live.DRAFT]).name()
        self.setStyleSheet(f"#live_bar {{ background: {ui.PANEL}; border: 1px solid {orange}; border-radius: 8px; }}"
                           f" #live_bar QLabel {{ background: transparent; }}")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 8, 8)
        self.label = QLabel()
        self.label.setMaximumWidth(520)
        self.text = QLineEdit()
        self.text.setPlaceholderText(tr("just talk, or type here"))
        self.text.setMinimumWidth(200)
        self.text.textChanged.connect(self.live.set_typed)
        self.text.returnPressed.connect(self.live.send)
        self.send = QPushButton(tr("Send  ⏎"))
        self.send.setStyleSheet(f"color: {orange}; font-weight: bold;")
        self.send.clicked.connect(self.live.send)
        self.ok = QPushButton(tr("Approve"))
        self.ok.setToolTip(tr("The marked parts are good as they are"))
        self.ok.clicked.connect(lambda: self.live.approve())
        self.no = QPushButton(tr("Discard"))
        self.no.setToolTip(tr("Nothing is sent. Ctrl+Z only takes back the last mark"))
        self.no.clicked.connect(self.live.discard)
        for w in (self.send, self.ok, self.no):
            w.setFocusPolicy(Qt.NoFocus)  # the view keeps the focus: Enter sends, navigating goes on
        for w in (self.label, self.text, self.send, self.ok, self.no):
            row.addWidget(w)
        area.installEventFilter(self)
        self.live.changed.connect(self.refresh)
        self.hide()

    def _where(self):
        """Where Load New Deliveries would look, said before it is pressed."""
        w = self.live.window
        found = live.parts_folder(w) or live.remembered_live(w)
        if not found and w.path:
            home = project.brief_home(w.location)
            found = brief_v4.live_dir(home) if home else None
        if found:
            return tr("Load New Deliveries looks in: {0}").format(live.short_folder(found))
        return tr("This scene has no live folder yet: Load New Deliveries uses its brief's, or asks you")

    def refresh(self):
        d = self.live.draft
        if d is None:
            if self.isVisibleTo(self.area):
                had = self.text.hasFocus()
                self.hide()
                self.text.clear()
                if had:
                    self.live.window.viewport.setFocus()
            return
        names = d.parts(self.live)
        what = ", ".join(names[:3]) + (f" +{len(names) - 3}" if len(names) > 3 else "") if names else tr("the whole scene")
        mic = "" if self.live.window.review.audio is not None and self.live.window.review.audio.ok else "  ·  " + tr("no sound")
        counts = [(d.count("mark"), tr("1 mark"), tr("{0} marks")), (d.count("stroke"), tr("1 stroke"), tr("{0} strokes")),
                  (d.count("sketch"), tr("1 picture"), tr("{0} pictures"))]
        said = "  ·  ".join(one if n == 1 else many.format(n) for n, one, many in counts if n)
        also = "  ·  " + tr("also points at {0}").format(", ".join(d.others())) if d.others() else ""
        self.label.setText(f"<b>{what}</b>  ·  " + (said or tr("1 mark")) + also + mic)
        self.ok.setEnabled(bool(names))
        self.show()
        self.raise_()
        self.place()

    def place(self):
        self.adjustSize()
        w = min(self.sizeHint().width(), self.area.width() - 24)
        self.setGeometry((self.area.width() - w) // 2, self.area.height() - self.sizeHint().height() - 46, w,
                         self.sizeHint().height())

    def eventFilter(self, obj, e):
        if obj is self.area and e.type() == QEvent.Resize and self.isVisibleTo(self.area):
            self.place()
        return False


class DeliveryToast(QFrame):
    """Top right in the view, green: which parts were just delivered (during a live review and while it winds down).
    New deliveries add a line; it goes away a while after the last one."""
    SHOW_MS = 7000
    LINES = 6

    def __init__(self, session, area):
        super().__init__(area)
        self.live, self.area = session, area
        self.setObjectName("delivery_toast")
        green = QColor.fromRgbF(*live.COLORS[live.UPDATED]).name()
        self.setStyleSheet(f"#delivery_toast {{ background: {ui.PANEL}; border: 1px solid {green}; border-radius: 8px; }}"
                           f" #delivery_toast QLabel {{ background: transparent; color: {green}; }}")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 8, 12, 8)
        self.label = QLabel()
        box.addWidget(self.label)
        self.lines = []
        self._timer = QTimer(self, singleShot=True, interval=self.SHOW_MS)
        self._timer.timeout.connect(self._fade)
        area.installEventFilter(self)
        session.delivered.connect(self.add)
        self.hide()

    def add(self, name, version, answers):
        line = "✓ " + tr("{0} v{1} delivered").format(name, version)
        if answers:
            line += " – " + tr("answers {0}").format(", ".join(answers))
        self.lines = (self.lines + [line])[-self.LINES:]
        self.label.setText("\n".join(self.lines))
        self.show()
        self.raise_()
        self.place()
        self._timer.start()

    def _fade(self):
        self.lines = []
        self.hide()

    def place(self):
        self.adjustSize()
        hint = self.sizeHint()
        self.setGeometry(self.area.width() - hint.width() - 16, 16, hint.width(), hint.height())

    def eventFilter(self, obj, e):
        if obj is self.area and e.type() == QEvent.Resize and self.isVisibleTo(self.area):
            self.place()
        return False
