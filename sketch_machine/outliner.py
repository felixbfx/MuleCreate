"""Outliner: lists planes, imported items (meshes), stroke objects and their surfaces; selection synchronized in both
directions.

Hierarchy as in Cinema 4D: nulls (also symmetry and array) stand under "Groups" and show the objects below them;
what lies in a null no longer stands in its category. Dragging onto a null hangs it underneath, dragging onto a category
(or into the empty) brings it to the top level.

On the core (PLAN_2, package 4b): the outliner reads objects, hierarchy, visibility and names directly from the core scene.
Each row permanently belongs to one id (object or surface) - `_rows`. After a write, `rebuild()` asks the core what
has changed since its last number (Scene.changed_since) and touches only the rows of those objects
(plus whatever inherits from them: the color, visibility and binding state of a null apply to everything below it). A row
is deleted only when its object is really removed; undo and redo are the same case. Renaming, the eye and reparenting
write through Scene.write (core/hierarchy.py, via the viewport)."""
import math
import re

import shiboken6
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QCursor, QFont, QFontMetrics, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QStyledItemDelegate,
                               QLineEdit, QMenu, QSlider, QToolButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from . import brief, counters, keymap, prefs, theme, ui
from .i18n import tr
from .core import hierarchy, read, model

ID_ROLE = Qt.UserRole
PAINT_ROLE = Qt.UserRole + 40  # row "Painting" of a line object: its id
OPT_ROLE = Qt.UserRole + 41  # option row (panel on expand): id of its object or surface
NAME, MATERIAL, BRIEF, INFO, EYE = range(5)  # columns
COLUMN_WIDTHS = {NAME: 170, MATERIAL: 84, BRIEF: 76, INFO: 76}  # default widths (draggable, stored per machine)
RELOAD_ROLE = Qt.UserRole + 7  # row gets the reload symbol: "import" or "live"
BRIEF_ROLE = Qt.UserRole + 2  # row has a brief field: (text, own level?) – drawn like a dropdown
COLOR_ROLE = Qt.UserRole + 1  # color of the null under which the row lies (QColor) – stripe and tint
KIND_INFO = {"null": "Null", "symmetry": tr("Symmetry"), "array": "Array", "instance": tr("Instance")}
# colors for nulls (muted, readable on light and dark background)
NULL_COLORS = ((tr("Red"), (200, 90, 80)), ("Orange", (215, 140, 65)), (tr("Yellow"), (200, 180, 70)), (tr("Green"), (105, 170, 95)),
               (tr("Turquoise"), (75, 165, 165)), (tr("Blue"), (90, 130, 205)), (tr("Violet"), (150, 110, 195)),
               (tr("Pink"), (205, 110, 160)))
STRIPE_PX = 4  # color stripe at the left edge
TINT_ALPHA = 30  # tint of the color in the row background (0..255)
SHOW = ("lines", "null", "plane", "mesh")  # kinds that get a row (notes, scene, brief: no)
GRAY = QColor(140, 140, 140)

counters.NAMES.setdefault("outliner_zeilen", "outliner rows whose content was (re)filled")
counters.NAMES.setdefault("outliner_neu", "outliner rows created")


def natural_key(name):
    """Sort key by name, numbers as numbers: "Part 2" before "Part 10", "001_x" before "002_y"."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", (name or "").lower()) if t]


class BriefDelegate(QStyledItemDelegate):
    """Column "Brief": like a small dropdown (frame, arrow) – shows that you can choose here, without a
    real selection field per row (with many meshes that slowed the rebuild)."""

    def paint(self, p, option, index):
        cell = index.data(BRIEF_ROLE)
        if cell is None:
            return super().paint(p, option, index)
        text, own = cell
        r = option.rect.adjusted(3, 3, -4, -3)
        p.save()
        p.setRenderHint(p.RenderHint.Antialiasing)
        hover = bool(option.state & option.state.State_MouseOver)
        p.setPen(QColor(ui.ACCENT if hover else ui.LINE))
        p.setBrush(QColor(ui.PANEL).lighter(115 if hover else 105))
        p.drawRoundedRect(r, 3, 3)
        p.setPen(QColor(ui.TEXT if own else ui.TEXT_DIM))
        p.drawText(r.adjusted(6, 0, -14, 0), Qt.AlignVCenter | Qt.AlignLeft,
                   option.fontMetrics.elidedText(text, Qt.ElideRight, max(r.width() - 20, 8)))
        p.setPen(QColor(ui.TEXT_DIM))
        p.drawText(r.adjusted(0, 0, -5, 0), Qt.AlignVCenter | Qt.AlignRight, "▾")
        p.restore()


class Outliner(QTreeWidget):
    def __init__(self, workspace):
        super().__init__()
        self.ws = workspace
        self.setHeaderLabels(["Name", "Material", "Brief", "Info", ""])
        self.setItemDelegateForColumn(BRIEF, BriefDelegate(self))
        self.setItemDelegateForColumn(MATERIAL, BriefDelegate(self))  # material: painted like a dropdown, menu on click
        # option rows (surface, null, plane): the embedded panel is only created on expanding – one
        # widget per row cost ~0.7 s at ~150 surfaces (harbor test 09.11.)
        self._lazy = set()  # ids whose option row builds its panel on the (next) expand
        self.itemExpanded.connect(self._ensure_panel)
        self.setMouseTracking(True)  # brief field is highlighted under the cursor
        self.headerItem().setToolTip(BRIEF, tr("Binding level for the brief: how closely the AI sticks to this "
        "object (nulls: everything below) – empty: as in the assignment"))
        # header row: the separator lines resize name, material and info (widths stored per machine); what does not
        # fit in the outliner scrolls horizontally
        head = self.header()
        head.setStretchLastSection(False)
        head.setMinimumSectionSize(24)
        self._picture_open = set()  # load image ticked, still without a file
        settings = prefs.settings()
        for col, width in COLUMN_WIDTHS.items():
            head.setSectionResizeMode(col, QHeaderView.Interactive)
            self.setColumnWidth(col, int(settings.value(f"outliner_width_{col}", width)))
        head.setSectionResizeMode(EYE, QHeaderView.Fixed)
        self.setColumnWidth(EYE, 26)  # eye: show/hide
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        head.sectionResized.connect(self._on_section_resized)
        self.setIndentation(14)  # nest groups: names stay readable
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.setMinimumWidth(230)
        self._syncing = False
        self._expanded = set()  # rows (not nulls) that are expanded (arrow on the left)
        self._collapsed = set()  # collapsed nulls (new ones are open)
        self._from_outliner = False  # selection came from the outliner itself: do not scroll there
        self._shown_selection = set()  # selection at the last update (changed in the viewport: scroll there)
        self._filter = ""  # search field: only matching names (and their parents)
        self.search = None
        self.setDragDropMode(QAbstractItemView.DragDrop)  # re-parenting itself in dropEvent (Qt moves nothing)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)

        self.groups_root = QTreeWidgetItem([tr("Groups")])
        self.planes_root = QTreeWidgetItem([tr("Planes")])
        self.meshes_root = QTreeWidgetItem(["Import"])  # imported meshes, also as USD hierarchy
        self.strokes_root = QTreeWidgetItem([tr("Strokes")])
        self.roots = (self.groups_root, self.planes_root, self.meshes_root, self.strokes_root)
        for root in self.roots:
            root.setFlags(Qt.ItemIsEnabled | Qt.ItemIsDropEnabled)
            font = root.font(0)
            font.setBold(True)
            root.setFont(0, font)
        self.addTopLevelItems(list(self.roots))
        self.expandAll()
        self.reload_all = self._reload_all_button()
        # what the outliner shows - exactly one row per id (object or surface) for as long as it exists
        self._core = None  # the core scene whose state the rows show
        self._rev = -1  # its number at the last follow-up
        self._rows = {}  # id -> row
        self._wo = {}  # id -> (object id, surface id or None)
        self._keys = {}  # id -> sort key that places the row among its siblings
        self._opt = {}  # id -> option row (plane, surface, symmetry/array)
        self._paint = {}  # object id -> "Painting" row
        self._snapshot = {}  # object id -> parts of the core object that its rows were filled from
        self._handling = None  # (drawing aids visible, timing) at the last fill
        self._active = set()  # active plane/surface/mesh/line object at the last fill (bold)

        self.itemSelectionChanged.connect(self._on_selection)
        self.itemChanged.connect(self._on_renamed)
        self.itemClicked.connect(self._on_clicked)
        self.itemExpanded.connect(lambda item: self._remember_expanded(item, True))
        self.itemCollapsed.connect(lambda item: self._remember_expanded(item, False))
        self._recursing = False  # Shift+click on the arrow: everything below as well
        self.itemExpanded.connect(lambda item: self._shift_expand(item, True))
        self.itemCollapsed.connect(lambda item: self._shift_expand(item, False))
        # update delayed: never move or delete items in the middle of a signal of the tree itself
        self._rebuild_timer = QTimer(self, singleShot=True, interval=0)
        self._rebuild_timer.timeout.connect(self.rebuild)
        workspace.scene_changed.connect(self._rebuild_timer.start)
        workspace.toggles_changed.connect(self._rebuild_timer.start)
        self.rebuild()

    @property
    def vp(self):
        """The most recently used viewport (selection and renaming go through it)."""
        return self.ws.current

    def _on_section_resized(self, index, old, new):
        if index in COLUMN_WIDTHS:
            prefs.settings().setValue(f"outliner_width_{index}", int(new))

    def panel(self):
        """Outliner with a search field above it (for the dock)."""
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search …"))
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip(tr("Only objects with this text in their name (and the groups they are in)"))
        self.search.textChanged.connect(self.set_filter)
        lay.addWidget(self.search)
        lay.addWidget(self)
        return box

    def drawRow(self, painter, option, index):
        """Rows under a null with color: tint in the background and stripe at the left edge."""
        color = index.siblingAtColumn(0).data(COLOR_ROLE)
        if color is not None:
            tint = QColor(color)
            tint.setAlpha(TINT_ALPHA)
            painter.fillRect(option.rect, tint)
        super().drawRow(painter, option, index)
        if color is not None:
            painter.fillRect(0, option.rect.top(), STRIPE_PX, option.rect.height(), QColor(color))

    # --- reading on the core ----------------------------------------------------------------------------------------
    def _find(self, k):
        """(object, surface or None) for id k on the current core - or None."""
        core = self.vp.scene.core
        where = self._wo.get(k) if core is self._core else None
        if where is None:
            return hierarchy.find(core, k)
        o = core.objects.get(where[0])
        if o is None:
            return None
        if where[1] is None:
            return o, None
        fl = o.surface(where[1])
        return (o, fl) if fl is not None else None

    def _is_null(self, k):
        hit = self._find(k) if k is not None else None
        return hit is not None and hit[1] is None and hit[0].kind == "null"

    def _ancestors(self, o):
        """Nulls above o, the nearest first."""
        core, out, seen = self._core, [], {o.id}
        n = core.objects.get(o.parent) if o.parent is not None else None
        while n is not None and n.id not in seen:
            seen.add(n.id)
            out.append(n)
            n = core.objects.get(n.parent) if n.parent is not None else None
        return out

    @staticmethod
    def _aid(fl):
        return bool(model.helper_surface(fl))

    @staticmethod
    def _binding(o, fl):
        return (fl.settings if fl is not None else o.settings).get("binding" if fl is not None else "binding")

    def _binds(self, hit):
        """Objects with binding state for the brief: meshes, nulls and surfaces (without helper surfaces)."""
        o, fl = hit
        return (not self._aid(fl)) if fl is not None else o.kind in ("mesh", "null")

    def _flip(self, o):
        return (o.kind == "plane" and bool(o.settings.get("flipbook"))) or \
            (o.kind == "lines" and o.settings.get("flipbook") is not None)

    def _import_group(self, o, children):
        """Null that holds only imported meshes (e.g. the hierarchy of a USD file): stands under "Import"."""
        if o.kind != "null" or o.settings.get("kind", "null") != "null":
            return False
        under, open = [], list(children.get(o.id, ()))
        while open:
            x = open.pop()
            under.append(x)
            open += children.get(x.id, ())
        return any(x.kind == "mesh" for x in under) and \
            all(x.kind == "mesh" or (x.kind == "null" and x.settings.get("kind", "null") == "null") for x in under)

    def _children(self):
        children = {}
        for o in self._core.objects.values():
            if o.parent is not None and o.kind in SHOW:
                children.setdefault(o.parent, []).append(o)
        return children

    # --- Rows: create, place, fill, remove ------------------------------------------------------
    def _new_row(self, k, oid, fid):
        counters.C["outliner_neu"] += 1
        item = QTreeWidgetItem()
        item.setData(0, ID_ROLE, k)
        self._rows[k], self._wo[k] = item, (oid, fid)
        o = self._core.objects[oid]
        if fid is not None or o.kind == "plane" or (o.kind == "null" and o.settings.get("kind") in ("symmetry", "array")):
            props = QTreeWidgetItem()
            props.setFlags(Qt.ItemIsEnabled)
            props.setData(0, OPT_ROLE, k)
            item.addChild(props)  # across the whole width: only possible in the tree (_ensure_panel)
            self._opt[k] = props
            self._lazy.add(k)
        return item

    def _slot(self, k, children=None):
        """The row under which the row of k stands."""
        oid, fid = self._wo[k]
        o = self._core.objects[oid]
        if fid is not None:
            if not self._aid(o.surface(fid)):
                return self._rows[oid]  # under its line object
            # Helper surfaces are pure projection surfaces like helper planes: with the planes (or in the null of their object)
            up = self._rows.get(o.parent) if o.parent is not None else None
            return up if up is not None and self._is_null(o.parent) else self.planes_root
        if o.kind == "plane":
            return self.planes_root
        up = self._rows.get(o.parent) if o.parent is not None else None
        if up is not None and self._wo[o.parent][1] is None and self._core.objects[o.parent].kind == "null":
            return up
        if o.kind == "null":
            return self.meshes_root if self._import_group(o, children if children is not None else self._children()) \
                else self.groups_root
        return self.meshes_root if o.kind == "mesh" else self.strokes_root

    def _key(self, k):
        oid, fid = self._wo[k]
        o = self._core.objects[oid]
        if fid is None and o.kind == "plane":
            return (1, 0 if o.settings.get("preset") else 1, [], oid)  # planes in the order they were created
        name = o.surface(fid).name if fid is not None else o.name
        return (2, 0, natural_key(name), k)

    def _key_of(self, item):
        k = item.data(0, ID_ROLE)
        return self._keys.get(k, (0,)) if k is not None else (0,)  # option row, painting: first

    def _set(self, k, children=None):
        """Bring the row of k to its place (parent row, sorted by name). -> moved?"""
        item, target, key = self._rows[k], self._slot(k, children), self._key(k)
        cur = item.parent()
        if cur is target:
            i = cur.indexOfChild(item)
            if (i == 0 or self._key_of(cur.child(i - 1)) <= key) and \
                    (i + 1 >= cur.childCount() or key <= self._key_of(cur.child(i + 1))):
                self._keys[k] = key
                return False
        if cur is not None:
            cur.takeChild(cur.indexOfChild(item))
        self._keys[k] = key
        lo, hi = 0, target.childCount()
        while lo < hi:
            mid = (lo + hi) // 2
            if self._key_of(target.child(mid)) < key:
                lo = mid + 1
            else:
                hi = mid
        target.insertChild(lo, item)
        return True

    def _after_paste(self, item):
        """A row is in the tree (new or again): Qt has forgotten expansion and the panels below it - restore from what was
                remembered (the panels build themselves on expand)."""
        open = []

        def go(it):
            for c in range(it.childCount()):
                ch = it.child(c)
                k = ch.data(0, OPT_ROLE)
                if k is not None and self.itemWidget(ch, 0) is None:
                    self._lazy.add(k)
                elif ch.data(0, ID_ROLE) is not None:
                    go(ch)
            k = it.data(0, ID_ROLE)
            if it.childCount() and (k not in self._collapsed if self._is_null(k) else k in self._expanded):
                open.append(it)
        go(item)
        for it in open:
            it.setExpanded(True)
            self._ensure_panel(it)

    def _fill(self, k):
        """Contents of the row of k from the core (name, info, color, eye, brief, material, state)."""
        counters.C["outliner_zeilen"] += 1
        item = self._rows[k]
        oid, fid = self._wo[k]
        o = self._core.objects[oid]
        fl = o.surface(fid) if fid is not None else None
        sc, vp = self.vp.scene, self.vp
        before = self._ancestors(o)
        own_ids = o.settings.get("color") if fl is None and o.kind == "null" else None
        color = own_ids or next((n.settings["color"] for n in before if n.settings.get("color")), None)
        hidden = (bool(fl.settings.get("hidden")) if fl is not None else not o.visible)
        pale = any(not n.visible for n in before) or (fl is not None and not o.visible)  # above a null (or object)
        active = k in self._active
        editable, drag, drop, info, icon = True, fl is None and o.kind != "plane", False, "", None
        if fl is not None:
            name = fl.name
            if self._aid(fl):
                info = tr("Helper surface")
                pale |= not vp.planes_visible
        else:
            name = o.name
            if o.kind == "plane":
                preset = bool(o.settings.get("preset"))
                info = " · ".join(t for t, on in ((tr("fixed"), preset), (tr("active"), active)) if on)
                editable = not preset
                pale |= not preset and not vp.planes_visible
            elif o.kind == "null":
                kind = o.settings.get("kind", "null")
                drop = True
                icon = {"symmetry": "mirror", "array": "array", "instance": "array"}.get(kind, "null")
                if kind == "instance":  # instance: of what, and how many there are of this source
                    src = (o.settings.get("params") or {}).get("source")
                    src_obj = self._core.objects.get(src) if src is not None else None
                    if src_obj is not None and src_obj.kind in ("lines", "mesh", "null") and src_obj.id != o.id:
                        n = sum(1 for x in self._core.objects.values() if x.kind == "null" and
                                x.settings.get("kind") == "instance" and (x.settings.get("params") or {}).get("source") == src)
                        info = tr("Instance of „{0}“ · {1}×").format(src_obj.name, n)
                    else:
                        info = tr("Instance without a source")
                else:
                    number = sum(1 for x in self._core.objects.values() if x.parent == o.id and x.kind in SHOW)
                    info = f"{KIND_INFO.get(kind, 'Null')} · {number}"
            elif o.kind == "mesh":
                missing = read.mesh_missing(o)
                n = o.geo.net.triangle_count if not missing else 0
                count = f"{n:,}" if tr("tris") != "Dr." else f"{n:,}".replace(",", ".")
                info = tr("missing") if missing else f"{count} {tr('tris')}"
                sc = None if missing else o.geo.net.scatter
                if sc is not None:  # copies that are only shown (grass, forest): how many
                    k = f"{sc.instance_count:,}" if tr("tris") != "Dr." else f"{sc.instance_count:,}".replace(",", ".")
                    info = (f"{info} · " if n else "") + f"{k} {tr('inst.')}"
                if active:
                    info += tr(" · active")
                pale |= missing
            else:
                n = len(o.geo.lines)
                info = tr("{0} line(s)").format(n, 'n' if n != 1 else '')
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if editable:
            flags |= Qt.ItemIsEditable
        if drag:
            flags |= Qt.ItemIsDragEnabled
        if drop:
            flags |= Qt.ItemIsDropEnabled
        if self._flip(o) and not self.ws.timing_mode:  # flipbook outside timing: visible, not selectable/editable
            flags, pale = Qt.ItemIsEnabled, True
        if item.text(NAME) != name:
            item.setText(NAME, name)
        item.setText(INFO, info)
        item.setFlags(flags)
        item.setData(0, COLOR_ROLE, QColor(*color) if color else None)
        font = QFont(item.font(0))
        font.setBold(active)
        item.setFont(0, font)
        for col in (NAME, INFO):
            item.setData(col, Qt.ForegroundRole, QBrush(GRAY) if pale or hidden else None)
        item.setIcon(0, ui.icon(icon) if icon else QIcon())
        cell, tip = None, ""
        if self._binds((o, fl)):  # brief: own binding level bright, inherited from the null pale, none: "–"
            level, source, own = self._binding(o, fl), name, True
            if not level:  # inherited from the nearest null above that has one
                n = next((n for n in before if n.settings.get("binding")), None)
                level, source, own = (n.settings["binding"], n.name, False) if n is not None else (None, None, False)
            text = (("" if own else "↳ ") + tr(brief.TASK_LEVELS[level][0]).split(" – ")[0]) if level else "–"
            cell = (text, bool(level) and own)
            tip = tr("Click: binding level for the brief") + ("" if not level or own else tr(" (from {0})").format(source))
        item.setData(BRIEF, BRIEF_ROLE, cell)
        item.setToolTip(BRIEF, tip)
        if fl is not None and not self._aid(fl):
            m = fl.settings.get("material", "paper")
            item.setData(MATERIAL, BRIEF_ROLE, (tr(dict(theme.MATERIALS).get(m, m)), True))
            item.setToolTip(MATERIAL, keymap.fmt(tr('Surface material (display only) – applies to all selected '
            'surfaces if this one is among them; color: {key:draw.colorize} '
            'in draw mode')))
        else:
            item.setData(MATERIAL, BRIEF_ROLE, None)
            item.setToolTip(MATERIAL, "")
        root = self._reload_roots().get(oid) if fl is None else None
        item.setIcon(INFO, ui.icon("load_new") if root else QIcon())
        item.setData(INFO, RELOAD_ROLE, root)
        item.setToolTip(INFO, "" if not root else tr("Load the newest deliveries of the live folder") if root == "live"
                        else tr("Reload: read the files of this import again if they changed (e.g. reworked in Houdini)"))
        item.setIcon(EYE, ui.icon("eye_off" if hidden else "eye"))
        item.setToolTip(EYE, tr("Show") if hidden else keymap.fmt(tr('Hide ({key:hide.hide}) – '
        '{key:hide.unhide} shows everything')))
        props = self._opt.get(k)
        if props is not None:
            props.setData(0, COLOR_ROLE, QColor(*color) if color else None)
        if fl is None and o.kind == "lines":
            self._fill_painting(o)

    def _fill_painting(self, o):
        """Paint layer: its own row under the object, its own eye (Felix 11/15 Nov) - only when there are paint strokes."""
        n = len(o.paint) if o.settings.get("flipbook") is None else 0
        row, st = self._paint.get(o.id), self._rows[o.id]
        if not n:
            if row is not None:
                del self._paint[o.id]
                st.removeChild(row)
                shiboken6.delete(row)
            return
        if row is None:
            row = self._paint[o.id] = QTreeWidgetItem([tr("Paint")])
            row.setFlags(Qt.ItemIsEnabled)
            row.setData(0, PAINT_ROLE, o.id)
            row.setToolTip(EYE, tr("Show/hide this object's paint"))
            st.insertChild(0, row)
        src = bool(o.settings.get("paint_hidden"))
        row.setText(INFO, tr("{0} stroke(s)").format(n))
        row.setIcon(EYE, ui.icon("eye_off" if src else "eye"))
        for col in (NAME, INFO):
            row.setForeground(col, QBrush(GRAY if src else QColor(170, 170, 170)))

    def _panel_new(self, k):
        """The panel of the option row of k shows old values. If it still has the same build (the same fields), it writes
                the core's values into its fields without signals - so a drag on its slider does not end when the drag
                itself writes (one undo step per drag). Otherwise it is rebuilt on the (next) expand."""
        props = self._opt.get(k)
        if props is None:
            return
        box = self.itemWidget(props, 0)
        hit = self._find(k)
        if box is not None and hit is not None and getattr(box, "build", None) is not None \
                and box.build == self._build(*hit):
            box.fill(*hit)
            return
        if box is not None:
            self.removeItemWidget(props, 0)  # (Qt frees it when the event loop runs again)
        self._lazy.add(k)
        if props.parent() is not None and props.parent().isExpanded():
            self._ensure_panel(props.parent())

    def _remove(self, oid):
        """Object oid is removed from the core: delete its rows (and those of its surfaces). Rows of other objects
                below them (they still exist) come out -> their ids (to be placed anew)."""
        st = self._snapshot.pop(oid, None)
        if st is None:
            return []
        ks = [oid] + [f.id for f in st[4] if self._wo.get(f.id, (None,))[0] == oid]
        items = []
        for k in ks:
            items.append(self._rows.pop(k))
            for d in (self._wo, self._keys, self._opt):
                d.pop(k, None)
            self._lazy.discard(k)
        self._paint.pop(oid, None)
        homeless = []
        for item in items:
            for c in reversed(range(item.childCount())):
                ch = item.child(c)
                if ch.data(0, ID_ROLE) in self._rows:
                    item.takeChild(c)
                    homeless.append(ch.data(0, ID_ROLE))
        for item in items:
            if item.parent() is not None:
                item.parent().removeChild(item)
        for item in items:
            shiboken6.delete(item)
        return homeless

    def _surfaces(self, o, old, new_slot, fill, panels):
        """Surface rows of a line object according to its record: create new ones, delete removed ones, fill the others."""
        before = {f.id: f for f in old} if old is not None else {}
        for fl in o.surfaces:
            a = before.pop(fl.id, None)
            if fl.id not in self._rows:
                self._new_row(fl.id, o.id, fl.id)
                new_slot.add(fl.id)
                fill.add(fl.id)
                continue
            if self._wo[fl.id][0] != o.id:  # (surface came from another object: objects merged)
                self._wo[fl.id] = (o.id, fl.id)
                new_slot.add(fl.id)
            if a is not fl:
                fill.add(fl.id)
                if a is None or a.name != fl.name or self._aid(a) != self._aid(fl):
                    new_slot.add(fl.id)
                if a is None or a.settings is not fl.settings:
                    panels.add(fl.id)
        for fid in before:
            if self._wo.get(fid, (None,))[0] == o.id:  # (otherwise it now belongs to another object)
                item = self._rows.pop(fid)
                for d in (self._wo, self._keys, self._opt):
                    d.pop(fid, None)
                self._lazy.discard(fid)
                if item.parent() is not None:
                    item.parent().removeChild(item)
                shiboken6.delete(item)
                fill.discard(fid)
                new_slot.discard(fid)

    @staticmethod
    def _parts(o):
        return (o.name, o.parent, o.visible, o.settings, o.surfaces, o.paint, len(o.geo.lines))

    # --- follow ------------------------------------------------------------------------------------
    def rebuild(self):
        """Bring the outliner up to the state of the core and of handling. Only rows affected by the writing since the
                last time are touched; a new scene builds all rows once."""
        if self._syncing:  # (from within its own follow-up: right afterwards)
            return QTimer.singleShot(0, self.rebuild)
        self._syncing = True
        try:
            core = self.vp.scene.core
            if core is not self._core:
                self._all_new(core)
            else:
                self._follow()
            self._selection()
        finally:  # never be left behind with the display switched off or a stuck _syncing
            self.setUpdatesEnabled(True)
            self._syncing = False

    def _state(self):
        sc = self.vp.scene
        active = {sc.canvas, sc.active_surface, sc.active_object} - {None}
        return (self.vp.planes_visible, self.ws.timing_mode), active

    def _all_new(self, core):
        """Another scene: delete all rows of the old one, build those of the new one once (children onto free rows,
                then per parent row at once)."""
        self.setUpdatesEnabled(False)
        for root in self.roots:
            for old in root.takeChildren():
                shiboken6.delete(old)
        self._core, self._rev = core, core.rev
        self._rows, self._wo, self._keys, self._opt, self._paint, self._snapshot = {}, {}, {}, {}, {}, {}
        # what was expanded and collapsed applies to the old scene (ids start over in every scene)
        self._lazy, self._expanded, self._collapsed = set(), set(), set()
        self._handling, self._active = self._state()
        for o in core.objects.values():
            if o.kind not in SHOW:
                continue
            self._snapshot[o.id] = self._parts(o)
            self._new_row(o.id, o.id, None)
            for fl in o.surfaces if o.kind == "lines" else ():
                self._new_row(fl.id, o.id, fl.id)
        children = self._children()
        groups = {}
        for k in self._rows:
            target = self._slot(k, children)
            self._keys[k] = self._key(k)
            groups.setdefault(id(target), (target, []))[1].append(k)
        for k in self._rows:
            self._fill(k)
        for target, ks in sorted(groups.values(), key=lambda g: g[0] in self.roots):  # roots last (in the tree)
            ks.sort(key=self._keys.__getitem__)
            target.addChildren([self._rows[k] for k in ks])
        for root in self.roots:
            for c in range(root.childCount()):
                self._after_paste(root.child(c))
        self._roots()
        if self._filter:
            self._apply_filter()

    def _follow(self):
        core = self._core
        handling, active = self._state()
        if core.rev == self._rev and handling == self._handling and active == self._active:
            return
        objects, gone = core.changed_since(self._rev)
        self._rev = core.rev
        new_slot, fill, subtrees, panels = set(), set(), set(), set()
        structure = False
        for o in objects:
            if o.kind not in SHOW:
                continue
            old = self._snapshot.get(o.id)
            self._snapshot[o.id] = self._parts(o)
            if old is None or o.id not in self._rows:
                self._new_row(o.id, o.id, None)
                new_slot.add(o.id)
                fill.update((o.id, o.parent))  # (at the null above: the count below)
                structure = True
                old = None
            else:
                name, parent, visible, settings, _fl, paint, n = old
                if name != o.name or parent != o.parent:
                    new_slot.add(o.id)
                    structure = True
                if parent != o.parent:  # now inherits from other nulls; the count below is no longer right there
                    subtrees.add(o.id)
                    fill.update((o.id, parent, o.parent))
                if (name, visible, n) != (o.name, o.visible, len(o.geo.lines)) or settings is not o.settings \
                        or paint is not o.paint:
                    fill.add(o.id)
                if settings is not o.settings or name != o.name:
                    panels.add(o.id)
                if visible != o.visible or (o.kind == "null" and settings is not o.settings):
                    subtrees.add(o.id)  # color, visibility, binding state apply to everything below
                    if o.kind == "lines":  # helper surfaces do not stand under their object
                        fill.update(f.id for f in o.surfaces)
            if o.kind == "lines" and (old is None or old[4] is not o.surfaces):
                self._surfaces(o, old[4] if old is not None else None, new_slot, fill, panels)
        for oid in gone:
            if oid in self._snapshot:
                structure = True
                fill.add(self._snapshot[oid][1])
            new_slot.update(self._remove(oid))
        if structure:  # what becomes part of the group under "Import" (or no longer), and instances (source, count)
            children = self._children()
            for o in core.objects.values():
                if o.kind == "null" and o.parent is None:
                    new_slot.add(o.id)
                if o.kind == "null" and o.settings.get("kind") == "instance":
                    fill.add(o.id)
        else:
            children = None
        moved = [k for k in new_slot if k in self._rows and self._set(k, children)]
        if handling != self._handling:  # drawing aids, timing: planes, helper surfaces, flipbook
            for k, (oid, fid) in self._wo.items():
                o = core.objects[oid]
                if o.kind == "plane" or self._flip(o) or (fid is not None and self._aid(o.surface(fid))):
                    fill.add(k)
        fill.update(k for k in active ^ self._active if k in self._rows)
        self._handling, self._active = handling, active
        for k in subtrees:
            item = self._rows.get(k)
            if item is not None:
                open = [item]
                while open:
                    it = open.pop()
                    for c in range(it.childCount()):
                        ch = it.child(c)
                        if ch.data(0, ID_ROLE) is not None:
                            fill.add(ch.data(0, ID_ROLE))
                            open.append(ch)
        for k in fill:
            if k in self._rows:
                self._fill(k)
        for k in panels:
            self._panel_new(k)
        for k in moved:
            if k in self._rows:
                self._after_paste(self._rows[k])
        self._roots()
        if self._filter and (moved or fill):
            self._apply_filter()

    def _roots(self):
        for root in self.roots:  # do not show empty groups (e.g. no meshes)
            root.setHidden(root.childCount() == 0)
        # "Reload" at "Import": only when there is something to read again (an import or the live group)
        self.reload_all.setVisible(bool(self._reload_roots()))

    def _reload_all_button(self):
        """Framed "Reload" button in the "Import" row, right after its name (Felix 11.12.: the small symbol per import
        was too hidden): reads every changed import again and loads the live folder's newest deliveries. A real widget
        in the row (setItemWidget) - the category row is never rebuilt, only its children; it hides with the row."""
        box = QWidget()
        box.setObjectName("reloadAllBox")
        box.setStyleSheet("#reloadAllBox { background: transparent; }")
        box.setAttribute(Qt.WA_TranslucentBackground)
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 1, 0, 1)
        lay.setSpacing(0)
        font = self.meshes_root.font(0)
        lay.addSpacing(QFontMetrics(font).horizontalAdvance(self.meshes_root.text(0)) + 14)  # the name stays readable
        button = QToolButton()
        button.setObjectName("reloadAll")
        button.setText(tr("Reload"))
        button.setIcon(ui.icon("load_new"))
        button.setIconSize(QSize(18, 18))
        button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        button.setCursor(Qt.PointingHandCursor)
        button.setFocusPolicy(Qt.NoFocus)
        button.setToolTip(tr("Reload everything: read every import again whose files changed and load the newest "
                             "deliveries of the live folder – no undo step, nothing is sent"))
        button.setStyleSheet(
            f"QToolButton#reloadAll {{ background: {ui.RAISED}; color: {ui.TEXT}; border: 1px solid {ui.LINE};"
            f" border-radius: 4px; padding: 1px 8px 1px 5px; font-weight: 600; }}"
            f"QToolButton#reloadAll:hover {{ border: 1px solid {ui.ACCENT}; color: {ui.ACCENT}; }}"
            f"QToolButton#reloadAll:pressed {{ background: {ui.ACCENT_SOFT}; }}")
        button.clicked.connect(self._reload_everything)
        lay.addWidget(button)
        lay.addStretch(1)
        self.setItemWidget(self.meshes_root, NAME, box)
        self.meshes_root.setSizeHint(NAME, QSize(-1, max(box.sizeHint().height(), 24)))
        button.setVisible(False)
        return button

    def _reload_everything(self):
        """The "Reload" button: what Load Latest does - all imports, then the live folder's newest deliveries."""
        win = self.window()
        if hasattr(win, "load_latest"):
            win.load_latest()
        self.vp.setFocus()

    def _selection(self):
        """selection of the viewport on the rows; newly chosen from the viewport: groups above open, scroll there."""
        vp = self.vp
        selected = set(vp.selection)
        # edit mode: also the objects to which selected lines, edges and points belong (e.g. after a double click
        # on a surface in point/edge mode the stroke objects of its lines)
        selected |= {r[1] for r in (*vp.edge_selection, *vp.seg_selection, *vp.point_selection)}
        is_ = {i.data(0, ID_ROLE) for i in self.selectedItems()} - {None}
        for k in selected ^ is_:
            row = self._rows.get(k)
            if row is not None:
                row.setSelected(k in selected)
        new = [self._rows[k] for k in selected - self._shown_selection if k in self._rows]
        if new and not self._from_outliner:
            first = min(new[:200], key=self._path)
            up = first.parent()
            while up is not None:
                if not up.isExpanded():
                    up.setExpanded(True)
                    self._collapsed.discard(up.data(0, ID_ROLE))
                up = up.parent()
            self.scrollToItem(first, QAbstractItemView.EnsureVisible)
        self._shown_selection, self._from_outliner = selected, False

    def _path(self, item):
        out = []
        while item.parent() is not None:
            out.append(item.parent().indexOfChild(item))
            item = item.parent()
        out.append(self.indexOfTopLevelItem(item))
        return out[::-1]

    # --- Klicks ---------------------------------------------------------------------------------------------
    def _on_clicked(self, item, column):
        """Click on the eye: show/hide object; otherwise only return focus to the viewport (keyboard shortcuts)."""
        k = item.data(0, ID_ROLE)
        paint_of = item.data(0, PAINT_ROLE)
        if paint_of is not None and column == EYE:
            hit = self._find(paint_of)
            if hit is not None:
                self.vp.set_paint_hidden(paint_of, not hit[0].settings.get("paint_hidden"))
            return self.vp.setFocus()
        hit = self._find(k) if k is not None else None
        if column == BRIEF and hit is not None and self._binds(hit):
            return self._binding_menu(k)
        if column == MATERIAL and hit is not None and item.data(MATERIAL, BRIEF_ROLE) is not None:
            return self._material_menu(k)
        if column == INFO and item.data(INFO, RELOAD_ROLE) and hit is not None and self._on_symbol(item):
            return self._reload(k, item.data(INFO, RELOAD_ROLE))
        if column == EYE and hit is not None:
            o, fl = hit
            self.vp.set_hidden(k, not (fl.settings.get("hidden") if fl is not None else not o.visible))
        elif hit is not None and (self.vp.edge_selection or self.vp.point_selection or self.vp.seg_selection) \
                and not QApplication.keyboardModifiers() & (Qt.ShiftModifier | Qt.ControlModifier):
            # the row was already highlighted because of its selected points/edges: the selection of the rows did not
            # change (_on_selection was not asked) – the click means the whole object
            self._from_outliner = True
            self.vp.set_selection([k])
        self.vp.setFocus()

    def mouseReleaseEvent(self, e):
        """Where the click ended: itemClicked (emitted in here) only says the row and the column - the reload symbol
        fills only the left end of the info cell (_on_symbol)."""
        self._click_at = e.position().toPoint()
        try:
            super().mouseReleaseEvent(e)
        finally:
            self._click_at = None

    def _on_symbol(self, item):
        """Did the click hit the reload symbol of the row (the icon at the left of the info cell, about 20 px), not
        just somewhere in the cell? The symbol is a place: without a mouse position nothing is hit."""
        at = getattr(self, "_click_at", None)
        if at is None:
            return False
        cell = self.visualRect(self.indexFromItem(item, INFO))
        return cell.left() <= at.x() < cell.left() + max(20, self.iconSize().width() + 6)

    def _reload_roots(self):
        """refresh.reload_roots, once per core revision (asked by every row)."""
        from . import refresh
        rev = (getattr(self._core, "rev", None), len(self._core.objects))  # (quiet writes - live parts - keep rev)
        if getattr(self, "_reload_rev", object()) != rev or getattr(self, "_reload_core", None) is not self._core:
            self._reload_map, self._reload_rev, self._reload_core = refresh.reload_roots(self._core), rev, self._core
        return self._reload_map

    def _reload(self, k, kind):
        """Reload symbol: an import's files again (its objects only), or the live folder's newest deliveries."""
        win = self.window()
        if not hasattr(win, "load_latest"):
            return
        oid = self._wo[k][0] if k in self._wo else k
        if kind == "live":
            win.load_latest(imports=False)
        else:
            win.load_latest(only={oid, *self._core.below(oid)}, deliveries=False)
        self.vp.setFocus()

    def _shift_expand(self, item, on):
        if self._syncing or self._recursing or not QApplication.keyboardModifiers() & Qt.ShiftModifier:
            return
        self._recursing = True
        try:
            self.set_expanded_below(item, on)
        finally:
            self._recursing = False

    def _remember_expanded(self, item, on):
        k = item.data(0, ID_ROLE)
        if self._syncing or k is None:
            return
        if self._is_null(k):
            (self._collapsed.discard if on else self._collapsed.add)(k)
            return
        (self._expanded.add if on else self._expanded.discard)(k)

    def _ensure_panel(self, item):
        """Expanded: build the panels of the option rows directly below now (once, until their object changes)."""
        for c in range(item.childCount()):
            ch = item.child(c)
            k = ch.data(0, OPT_ROLE)
            if k is not None and k in self._lazy:
                self._lazy.discard(k)
                hit = self._find(k)
                if hit is None:
                    continue
                o, fl = hit
                ch.setFirstColumnSpanned(True)
                self.setItemWidget(ch, 0, self._surface_options(k, fl) if fl is not None else
                                   self._picture_options(k, o.settings.get("picture")) if o.kind == "plane" else
                                   self._null_options(o, ch))

    # --- Search, expand/collapse ---
    def set_filter(self, text):
        self._filter = text.strip().lower()
        self._syncing = True
        self._apply_filter()
        self._syncing = False

    def _apply_filter(self):
        """Search field: hide rows without the text in the name – except groups containing a hit (those
        are expanded). Empty: everything as stored."""
        text = self._filter

        def visit(item):
            oid = item.data(0, ID_ROLE)
            hit = bool(text) and oid is not None and text in item.text(0).lower()
            below = False
            for k in range(item.childCount()):
                below = visit(item.child(k)) or below
            if oid is None and item not in self.roots:  # option row, painting: like its object
                item.setHidden(bool(text))
                return False
            if not text:
                if item in self.roots:
                    item.setHidden(item.childCount() == 0)
                else:
                    item.setHidden(False)
                return False
            item.setHidden(not (hit or below))
            if below:
                item.setExpanded(True)
            return hit or below

        for root in self.roots:
            visit(root)

    def set_expanded_below(self, item, on):
        """Expand/collapse a group together with all groups below (surface options stay as they are)."""
        item.setExpanded(on)
        for k in range(item.childCount()):
            child = item.child(k)
            if child in self.roots or self._is_null(child.data(0, ID_ROLE)):
                self.set_expanded_below(child, on)

    def _expand_all(self, on):
        for root in self.roots:
            self.set_expanded_below(root, on)

    def _expand_below_id(self, k, on):
        row = self._rows.get(k)  # (looked up on triggering: the menu holds no row)
        if row is not None:
            self.set_expanded_below(row, on)

    # --- Drag and drop: hierarchy ---
    def _drop_target(self, event):
        """Null id under which it is dropped (None: top level)."""
        item = self.itemAt(event.position().toPoint())
        pos = self.dropIndicatorPosition()
        inside = False
        while item is not None and item.data(0, ID_ROLE) is None and item not in self.roots:
            item, inside = item.parent(), True  # option row: counts as its object (for a null: into it)
        if item is None or item in self.roots:
            return None
        hit = self._find(item.data(0, ID_ROLE))
        if hit is None:
            return None
        o, fl = hit
        if fl is None and o.kind == "null" and (pos == QAbstractItemView.OnItem or inside):
            return o.id
        return o.parent  # next to an object (or a surface): into the same null as this one

    def dragMoveEvent(self, event):
        super().dragMoveEvent(event)
        if event.source() is self:
            event.acceptProposedAction()

    def dropEvent(self, event):
        if event.source() is not self:
            return event.ignore()
        target = self._drop_target(event)
        ids = self._selected_ids()
        event.setDropAction(Qt.IgnoreAction)  # let Qt move nothing: the rows follow the core
        event.accept()
        self.vp.set_parent(ids, target)

    def _context_menu(self, pos):
        """Right click. The commands remember ids, not rows."""
        item = self.itemAt(pos)
        oid = item.data(0, ID_ROLE) if item is not None else None
        hit = self._find(oid) if oid is not None else None
        obj = hit[0] if hit is not None and hit[1] is None else None
        menu = QMenu(self)
        paint_of = item.data(0, PAINT_ROLE) if item is not None else None
        if paint_of is not None:  # "Painting" row: only its own commands
            owner = self._find(paint_of)
            if owner is not None:
                src = bool(owner[0].settings.get("paint_hidden"))
                menu.addAction(tr("Show paint") if src else tr("Hide paint"),
                               lambda: self.vp.set_paint_hidden(paint_of, not src))
                menu.addAction(tr("Delete paint"), lambda: self.vp.delete_paint(paint_of))
                menu.exec(self.viewport().mapToGlobal(pos))
            return
        if hit is not None:
            menu.addAction(tr("Duplicate as instance (same geometry, own placement)") + "\t" +
                           keymap.label("edit.duplicate"), self._duplicate)
            menu.addAction(tr("Real copy (with everything below)"), lambda: self._duplicate(real=True))
            menu.addAction(tr("Delete (with everything below)") + "\t" + keymap.label("outliner.delete"), self._delete)
            menu.addSeparator()
        menu.addAction(tr("Group with Null") + "\t" + keymap.label("object.null"), lambda: self.vp.create_null("null"))
        menu.addAction(tr("Symmetry (mirror selection)"), lambda: self.vp.create_null("symmetry"))
        menu.addAction(tr("Array (multiply selection)"), lambda: self.vp.create_null("array"))
        is_null = obj is not None and obj.kind == "null"
        if is_null:
            menu.addSeparator()
            colors = menu.addMenu(tr("Color"))
            ids = [i for i in self._selected_ids() if self._is_null(i)] or [oid]
            for name, rgb in NULL_COLORS:
                pix = QPixmap(14, 14)
                pix.fill(QColor(*rgb))
                colors.addAction(QIcon(pix), name, lambda rgb=rgb: self.vp.set_null_color(ids, rgb))
            colors.addSeparator()
            colors.addAction(tr("None (as above)"), lambda: self.vp.set_null_color(ids, None))
            kind = obj.settings.get("kind", "null")
            if kind == "instance":
                menu.addAction(tr("Make independent (real copy)") + "\t" + keymap.label("object.convert"),
                               self.vp.convert_generators)
            elif kind != "null":
                menu.addAction(tr("Convert (real geometry)") + "\t" + keymap.label("object.convert"),
                               self.vp.convert_generators)
            menu.addAction(tr("Ungroup") + "\t" + keymap.label("object.ungroup"), self.vp.dissolve_null)
        if obj is not None and obj.parent is not None:
            menu.addAction(tr("To top level"), lambda: self.vp.set_parent(self._selected_ids(), None))
        core = self.vp.scene.core
        # import with proxies: render or proxy form just for this part of the scene (else as the scene) - the choice
        # belongs to the null; on a mesh it is that of the null above it (its twin beside it follows the same choice)
        holder = read.purpose_holder(core, obj.id) if obj is not None and obj.kind in ("null", "mesh") else None
        if holder is not None and (obj.kind == "null" or obj.settings.get("purpose") in ("render", "proxy")) \
                and read.has_proxies(core, holder):
            forms = menu.addMenu(tr("Show form"))
            own = core.objects[holder].settings.get(read.PURPOSE_KEY)
            for mode, text in ((None, tr("As the scene (Imports switch at the top)")), ("render", tr("Render form")),
                               ("proxy", tr("Proxy form"))):
                a = forms.addAction(text, lambda m=mode: self.vp.set_purpose_view(m, holder))
                a.setCheckable(True)
                a.setChecked(own == mode)
        menu.addSeparator()
        if is_null:
            menu.addAction(tr("Expand with everything below\tShift+click on the arrow"),
                           lambda: self._expand_below_id(oid, True))
            menu.addAction(tr("Collapse with everything below"), lambda: self._expand_below_id(oid, False))
        menu.addAction(tr("Expand all"), lambda: self._expand_all(True))
        menu.addAction(tr("Collapse all"), lambda: self._expand_all(False))
        menu.exec(self.viewport().mapToGlobal(pos))

    def _selected_ids(self):
        return [i.data(0, ID_ROLE) for i in self.selectedItems() if i.data(0, ID_ROLE) is not None]

    def _duplicate(self, real=False):
        """Duplicate selected objects - first as an instance (same geometry, own position). real: as new objects - a
                null together with everything below it (lines and surfaces stay connected among themselves, not with the
                original)."""
        ids = self._selected_ids()
        if ids:
            self.vp.selection = ids
            self.vp.edge_selection, self.vp.point_selection, self.vp.seg_selection = [], [], []
            self.vp.duplicate("objects", real=real)

    def _delete(self):
        self.vp.delete_objects(self._selected_ids())

    def keyPressEvent(self, e):
        if self.state() != QAbstractItemView.EditingState:
            if keymap.match(e, "outliner") == "outliner.delete":  # Ctrl+D duplicate: menu of the main window
                return self._delete()
            # letter shortcuts (Alt+G group, Shift+G ungroup, H/Alt+H, Ctrl+G …) also apply when the focus
            # currently lies in the outliner (harbor test: Alt+G after a click in the outliner did nothing)
            if Qt.Key_A <= e.key() <= Qt.Key_Z and not (e.modifiers() & Qt.ControlModifier and e.key() == Qt.Key_A):
                vp = self.vp
                vp.setFocus()
                return vp.keyPressEvent(e)
        super().keyPressEvent(e)

    def _binding_menu(self, k):
        """Binding-level menu; if the object is selected, the choice applies to all selected (one undo step)."""
        hit = self._find(k)
        if hit is None:
            return
        current = self._binding(*hit)
        menu = QMenu(self)
        choices = [(None, tr("As in the assignment / null above"))] + [(key, tr(label)) for key, (label, _t) in brief.TASK_LEVELS.items()]
        for n, (key, label) in enumerate(choices):
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(current == key)
            act.setData(key)
            if n == 0:
                menu.addSeparator()
        chosen = menu.exec(QCursor.pos())
        if chosen is not None:
            ids = self._selected_ids()
            self.vp.set_binding(ids if k in ids else [k], chosen.data())
        self.vp.setFocus()

    def _material_menu(self, sid):
        """Click in the material column: menu of the materials (if the surface is selected, for all selected)."""
        hit = self._find(sid)
        if hit is None or hit[1] is None:
            return
        current = hit[1].settings.get("material", "paper")
        menu = QMenu(self)
        for key, name in theme.MATERIALS:
            act = menu.addAction(tr(name))
            act.setCheckable(True)
            act.setChecked(current == key)
            act.setData(key)
        chosen = menu.exec(QCursor.pos())
        if chosen is not None:
            self._set_material(sid, chosen.data())
        self.vp.setFocus()

    def _set_material(self, sid, key):
        """Material dropdown: if the surface is selected, all selected surfaces get the material (one undo step)."""
        ids = self._selected_ids()
        self.vp.set_surface_material(ids if sid in ids else [sid], key)

    # --- Panels of the option rows (values from the core, built on expand) ---------------------------------
    @staticmethod
    def _build(o, fl):
        """Which fields the panel of (o, fl) has - equal: it can be filled with new values (_panel_new)."""
        if fl is not None:
            return ("surface",)
        if o.kind == "null":
            return ("null", o.settings.get("kind", "null"), (o.settings.get("params") or {}).get("mode", "radial"))
        return None

    def _slider(self, tip, value, on_change):
        """Slider of a panel: a drag is ONE undo step - while it is being dragged the step stays open
                (on_change(value, drag)); letting go closes it. A click or key beside it: one step per value."""
        sl = QSlider(Qt.Horizontal)
        sl.setRange(0, 100)
        sl.setValue(value)
        sl.setFocusPolicy(Qt.NoFocus)
        sl.setToolTip(tip)
        sl.valueChanged.connect(lambda v: on_change(v, sl.isSliderDown()))
        sl.sliderReleased.connect(self.vp.drag_end)
        return sl

    @staticmethod
    def _set_still(widget, setter, value):
        widget.blockSignals(True)
        setter(value)
        widget.blockSignals(False)

    def _surface_options(self, sid, fl):
        """Options of a surface (expanded): helper surface, transparency (0 = opaque) and resolution of the net
        (×0.25 … ×4, middle ×1)."""
        box = QWidget()
        lay = QGridLayout(box)  # stacked: fits the narrow outliner
        lay.setContentsMargins(4, 0, 8, 2)
        lay.setHorizontalSpacing(6)
        lay.setVerticalSpacing(0)
        transp = self._slider(tr("Surface transparency (0 = opaque)"), 0,
                                lambda v, drag: self.vp.set_surface_opacity(sid, 1.0 - v / 100, drag=drag))
        res = self._slider(tr("Mesh resolution: left ×0.25, middle ×1, right ×4 (the shape stays)"), 50,
                             lambda v, drag: self.vp.set_surface_resolution(sid, 0.25 * 16 ** (v / 100), drag=drag))
        aid = QCheckBox(tr("Helper surface"))
        aid.setFocusPolicy(Qt.NoFocus)
        aid.setToolTip(tr("Projection surface for drawing on only (like a helper plane): no material, hides nothing, "
        "hidden with the drawing aids – frozen: follows no line, only the gizmo moves it "
        "(double-click selects it)"))
        aid.toggled.connect(lambda on: self.vp.set_surface_aid(sid, on))
        lay.addWidget(aid, 0, 0, 1, 2)
        for row, (label, sl) in enumerate(((tr("Transparency"), transp), (tr("Resolution"), res)), start=1):
            text = QLabel(label)
            text.setToolTip(sl.toolTip())
            lay.addWidget(text, row, 0)
            lay.addWidget(sl, row, 1)
        lay.setColumnStretch(1, 1)
        box.setMaximumWidth(max(self.viewport().width() - 2 * self.indentation(), 120))

        def fill_fn(_o, fl):
            e = fl.settings
            aid_on = self._aid(fl)
            if not transp.isSliderDown():
                self._set_still(transp, transp.setValue, round((1.0 - float(e.get("opacity", 1.0))) * 100))
            if not res.isSliderDown():
                self._set_still(res, res.setValue,
                                  round((math.log(max(float(e.get("resolution", 1.0)), 0.25)) / math.log(16) + 0.5) * 100))
            self._set_still(aid, aid.setChecked, aid_on)
            transp.setEnabled(not aid_on)
        box.build, box.fill = ("surface",), fill_fn
        fill_fn(None, fl)
        return box

    def _picture_options(self, oid, pic):
        """Image on the helper plane: checkbox Load image, below file, Project and Lock."""
        from PySide6.QtWidgets import QHBoxLayout, QPushButton
        pic = model.raw(pic) if pic else None
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(4, 0, 8, 2)
        lay.setSpacing(2)
        shown = bool(oid in self._picture_open or (pic and pic.get("on")))
        load = QCheckBox(tr("Load Picture"))
        load.setChecked(shown)
        load.setFocusPolicy(Qt.NoFocus)
        load.setToolTip(tr("Project a picture onto this surface from one direction: for tracing and as a reference"))
        lay.addWidget(load)
        row = QWidget()  # stacked: fits the narrow outliner
        column = QVBoxLayout(row)
        column.setContentsMargins(18, 0, 0, 0)
        column.setSpacing(2)
        rows = QHBoxLayout()
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(6)
        file_btn = QPushButton(tr("File …") if not pic else tr("Other file …"))
        file_btn.setFocusPolicy(Qt.NoFocus)
        file_btn.clicked.connect(lambda: self.vp.load_picture_dialog(oid))
        column.addWidget(file_btn)
        column.addLayout(rows)
        project = QPushButton("Project")
        project.setFocusPolicy(Qt.NoFocus)
        project.setToolTip(tr("Project the picture from the current camera view"))
        project.setEnabled(bool(pic) and not pic.get("locked"))
        project.clicked.connect(lambda: self.vp.project_picture(oid))
        rows.addWidget(project)
        lock = QCheckBox("Lock")
        lock.setFocusPolicy(Qt.NoFocus)
        lock.setToolTip(tr("Locks Project so the picture can't jump by accident"))
        lock.setChecked(bool(pic and pic.get("locked")))
        lock.setEnabled(bool(pic))
        lock.toggled.connect(lambda on: self.vp.set_picture_locked(oid, on))
        rows.addWidget(lock)
        lay.addWidget(row)
        row.setVisible(shown)  # attach first: visible without a parent it would briefly be its own window

        def toggled(on):
            (self._picture_open.add if on else self._picture_open.discard)(oid)
            row.setVisible(on)
            self.vp.set_picture_on(oid, on)
            self.scheduleDelayedItemsLayout()
        load.toggled.connect(toggled)
        box.setMaximumWidth(max(self.viewport().width() - 2 * self.indentation(), 120))
        return box

    def _params(self, nid):
        """Settings of a generator as they stand in the core now."""
        hit = self._find(nid)
        return model.raw(hit[0].settings.get("params") or {}) if hit is not None else {}

    def _null_options(self, null, row_item):
        """Settings of a generator. Selection fields and buttons act immediately (one undo step), numbers on
        confirm or arrow, sliders: one undo step per drag. Changes in the core fill the fields (fill) – the panel is
        only rebuilt when its fields change (mode, kind)."""
        from PySide6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QPushButton, QSpinBox, QToolButton
        box = QWidget()
        lay = QGridLayout(box)
        lay.setContentsMargins(4, 0, 8, 2)
        lay.setHorizontalSpacing(6)
        lay.setVerticalSpacing(1)
        nid, vp, kind = null.id, self.vp, null.settings.get("kind", "null")
        prm = model.raw(null.settings.get("params") or {})
        rows, fills = [], []  # fills: per field f(params) - writes the value from the core into it (without signals)
        still = self._set_still

        def combo(items, key, default):
            c = QComboBox()
            c.setFocusPolicy(Qt.NoFocus)
            for value, text in items:
                c.addItem(text, value)
            values = [v for v, _ in items]
            fills.append(lambda p: still(c, c.setCurrentIndex, values.index(p.get(key, default))
                                         if p.get(key, default) in values else 0))
            c.currentIndexChanged.connect(lambda i: vp.set_null_param(nid, key, c.itemData(i)))
            return c

        def number(key, default, lo, hi, step=1.0, decimals=2, integer=False):
            s = QSpinBox() if integer else QDoubleSpinBox()
            if not integer:
                s.setDecimals(decimals)
            s.setRange(lo, hi)
            s.setSingleStep(step)
            s.setKeyboardTracking(False)  # only on confirm, not on every digit
            cast = int if integer else float
            fills.append(lambda p: still(s, s.setValue, cast(p.get(key, default))))
            s.valueChanged.connect(lambda v: vp.set_null_param(nid, key, cast(v)))
            return s

        def axes_toggles(key):
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(2)
            for i, name in enumerate("XYZ"):
                cb = QToolButton()
                cb.setText(name)
                cb.setCheckable(True)
                cb.setFixedWidth(24)
                cb.setFocusPolicy(Qt.NoFocus)
                cb.setToolTip(tr("Axis {0} on/off").format(name))
                fills.append(lambda p, cb=cb, i=i: still(cb, cb.setChecked, bool(p.get(key, [True] * 3)[i])))
                cb.toggled.connect(lambda on, i=i: vp.set_null_param(
                    nid, key, [on if k == i else bool(x) for k, x in enumerate(self._params(nid).get(key, [True] * 3))]))
                h.addWidget(cb)
            h.addStretch(1)
            return w

        def amount(key, tip):
            sl = self._slider(tip, 0, lambda v, drag: vp.set_null_param(nid, key, v / 100, drag=drag))
            fills.append(lambda p: None if sl.isSliderDown() else still(sl, sl.setValue, round(float(p.get(key, 0.0)) * 100)))
            return sl

        def toggle(on_text, off_text, key, value_of, tip):
            b = QPushButton()
            b.setFocusPolicy(Qt.NoFocus)
            b.setToolTip(tip)

            def fill(p):
                users = value_of(p)
                if b.isCheckable():
                    still(b, b.setChecked, users)
                b.setText(on_text if users else off_text)
            fills.append(fill)
            return b

        if kind != "null":
            on = toggle(tr("On"), tr("Off"), "on", lambda p: bool(p.get("on", True)),
                        tr("Generator on/off – off: nothing cut or multiplied, the content stays as it is"))
            on.setCheckable(True)
            on.clicked.connect(lambda checked: vp.set_null_param(nid, "on", bool(checked)))
            rows.append(("Generator", on))
        if kind == "symmetry":
            rows.append((tr("Plane"), combo([("zy", "ZY (X)"), ("xz", "XZ (Y)"), ("xy", "XY (Z)")], "plane", "zy")))
            side = toggle(tr("+ side"), tr("− side"), "side", lambda p: p.get("side", 1) >= 0,
                          tr("Which side of the mirror plane the original shows (the other is the mirror image)"))
            side.clicked.connect(lambda: vp.set_null_param(nid, "side", -1 if self._params(nid).get("side", 1) >= 0 else 1))
            rows.append((tr("Keep"), side))
        elif kind == "array":
            mode = prm.get("mode", "radial")
            rows.append((tr("Mode"), combo([("radial", tr("Circle (around Y)")), ("linear", "Linear"),
                                         ("line", tr("Along line"))], "mode", "radial")))
            rows.append((tr("Count"), number("count", 6, 1, 1000, 1, integer=True)))
            if mode == "radial":
                rows.append((tr("Angle °"), number("angle", 360.0, -3600, 3600, 15, 1)))
            elif mode == "linear":
                for i in range(3):
                    s = QDoubleSpinBox()
                    s.setDecimals(2)
                    s.setRange(-1000, 1000)
                    s.setSingleStep(0.1)
                    s.setKeyboardTracking(False)
                    s.setToolTip(tr("Offset per copy along ") + "XYZ"[i] + tr(" of the null"))
                    fills.append(lambda p, s=s, i=i: still(s, s.setValue, float(list(p.get("offset", [1.0, 0.0, 0.0]))[i])))
                    s.valueChanged.connect(lambda v, i=i: vp.set_null_param(
                        nid, "offset", [v if k == i else float(x) for k, x in
                                        enumerate(self._params(nid).get("offset", [1.0, 0.0, 0.0]))]))
                    rows.append((tr("Offset ") + "XYZ"[i], s))
            else:
                core = self.vp.scene.core
                for key, label in (("path", tr("Line")), ("up", tr("Up line"))):
                    b = QPushButton()
                    b.setFocusPolicy(Qt.NoFocus)
                    b.setToolTip(tr("Take the selected line (Edit, edge mode)") +
                                 (tr(" – without an up line the null's Y axis is carried along") if key == "up" else ""))

                    def fill(p, b=b, key=key):
                        lid = p.get(key)
                        existing = lid is not None and any(o.kind == "lines" and o.geo.line(lid) is not None
                                                     for o in core.objects.values())
                        b.setText(("✓ " if existing else "") + tr("from selection"))
                    fills.append(fill)
                    b.clicked.connect(lambda _=False, key=key: vp.assign_array_line(nid, key))
                    rows.append((label, b))
            rows.append((tr("Rotation °"), number("spin", 0.0, -3600, 3600, 5, 1)))
            rows.append((tr("Random rot."), amount("rand_rot", tr("0 = none, 1 = up to ±180° (axes below)"))))
            rows.append(("", axes_toggles("rot_axes")))
            rows.append((tr("Random offs."), amount("rand_off", tr("0 = none, 1 = up to ± the content's size (axes "
            "below)"))))
            rows.append(("", axes_toggles("off_axes")))
            rows.append(("Seed", number("seed", 1, 0, 99999, 1, integer=True)))
        for row, (label, widget) in enumerate(rows):
            text = QLabel(label)
            text.setToolTip(widget.toolTip())
            lay.addWidget(text, row, 0)
            lay.addWidget(widget, row, 1)
        lay.setColumnStretch(1, 1)
        depth, it = 0, row_item
        while it.parent() is not None:  # indented as deep as the row stands in the tree
            depth, it = depth + 1, it.parent()
        box.setMaximumWidth(max(self.viewport().width() - (depth + 1) * self.indentation() - 4, 120))

        def fill_fn(o, _fl):
            p = model.raw(o.settings.get("params") or {})
            for f in fills:
                f(p)
        box.build, box.fill = self._build(null, None), fill_fn
        fill_fn(null, None)
        return box

    def _on_selection(self):
        if self._syncing:
            return
        self._from_outliner = True
        ids = [item.data(0, ID_ROLE) for item in self.selectedItems()]
        current = self.currentItem()
        if current is not None and current.isSelected() and current.data(0, ID_ROLE) in ids:
            cid = current.data(0, ID_ROLE)
            ids = [i for i in ids if i != cid] + [cid]  # last clicked becomes active
        self.vp.set_selection(ids)

    def _on_renamed(self, item, column):
        if self._syncing or column != 0 or item.data(0, ID_ROLE) is None:
            return
        self.vp.rename(item.data(0, ID_ROLE), item.text(0))
