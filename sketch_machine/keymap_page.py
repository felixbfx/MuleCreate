"""Preferences → Keymap: the preset on top (choice plus buttons), below the list of all actions by context.

Click on a key: "Press a key …" – Esc cancels, Backspace clears the binding. A key already used where the action also
acts shows the clash with three answers: swap · remove there · cancel. Changed rows are copper. Mule Default is
read-only: the first change asks for a name and creates an own preset (keymap.py)."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import keymap, ui
from .i18n import tr

GROUPS = ("app", "viewport", "sketch", "draw", "edit", "notes", "shots", "board", "outliner", "fixed")


class KeymapPage(QWidget):
    def __init__(self, main, window=None):
        super().__init__()
        self.main = main
        self.capturing = None  # action id waiting for its new key
        self._space = False
        self._key_filter = None
        self.ask_name = lambda: QInputDialog.getText(self, tr("Own preset"), tr(
            "Mule Default stays unchanged. Name for the new preset:"), text=tr("Mine"))  # (tests replace it)
        self.ask_conflict = self._ask_conflict
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 0, 0, 0)
        title = QLabel(f"<b>{tr('Keymap')}</b>")
        title.setStyleSheet(f"color: {ui.ACCENT}; font-size: 15px;")
        lay.addWidget(title)
        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Preset:")))
        self.preset = QComboBox()
        self.preset.setMinimumWidth(180)
        self.preset.activated.connect(lambda i: self._use(self.preset.itemText(i)))
        top.addWidget(self.preset, 1)
        self.buttons = {}
        for key, text, slot in (("save", tr("Save As …"), self.save_as), ("rename", tr("Rename …"), self.rename),
                                ("delete", tr("Delete"), self.delete), ("export", tr("Export …"), self.export),
                                ("import", tr("Import …"), self.import_)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            top.addWidget(b)
            self.buttons[key] = b
        lay.addLayout(top)
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search action …"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda t: self.filter_names(t))
        row.addWidget(self.search, 1)
        self.key_search = QPushButton(tr("Press a key to search"))
        self.key_search.setCheckable(True)
        self.key_search.setToolTip(tr("Finds what is on a key: click, then press the key"))
        self.key_search.toggled.connect(self._key_search_toggled)
        row.addWidget(self.key_search)
        self.reset_all = QPushButton(tr("↺ All to Mule Default"))
        self.reset_all.clicked.connect(lambda: self._use(keymap.DEFAULT_PRESET))
        row.addWidget(self.reset_all)
        lay.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels([tr("Action"), tr("Key"), ""])
        self.tree.setColumnWidth(0, 330)
        self.tree.setColumnWidth(1, 180)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.installEventFilter(self)
        lay.addWidget(self.tree, 1)
        self.info = QLabel()
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.items = {}
        self._build()
        keymap.signals.changed.connect(self.refresh)
        self.refresh()

    # --- list
    def _build(self):
        groups = {}
        for g in GROUPS:
            item = QTreeWidgetItem([tr(keymap.CONTEXT_NAMES[g])])
            item.setFirstColumnSpanned(True)
            f = item.font(0)
            f.setBold(True)
            item.setFont(0, f)
            self.tree.addTopLevelItem(item)
            item.setExpanded(True)
            groups[g] = item
        for a in keymap.ACTIONS:
            item = QTreeWidgetItem([keymap.name(a.id), "", ""])
            item.setData(0, Qt.UserRole, a.id)
            if a.fixed:
                item.setForeground(0, QBrush(QColor(ui.TEXT_DIM)))
                item.setForeground(1, QBrush(QColor(ui.TEXT_DIM)))
                item.setToolTip(1, tr("Fixed: not changeable"))
            else:
                item.setToolTip(1, tr("Click: press the new key (Esc cancels, Backspace clears)"))
                item.setToolTip(2, tr("Back to Mule Default"))
            groups[a.ctx if a.ctx in groups else "fixed"].addChild(item)
            self.items[a.id] = item

    def refresh(self):
        names = keymap.preset_names()
        self.preset.blockSignals(True)
        self.preset.clear()
        self.preset.addItems(names)
        self.preset.setCurrentText(keymap.active_preset())
        self.preset.blockSignals(False)
        own = not keymap.is_default_active()
        for key in ("rename", "delete"):
            self.buttons[key].setEnabled(own)
        dev = keymap.deviations()
        for aid, item in self.items.items():
            a = keymap.BY_ID[aid]
            if a.fixed:
                item.setText(1, keymap.display(a.keys[0]))
                continue
            shown = ", ".join(keymap.display(k) for k in keymap.keys(aid)) or "–"
            item.setText(1, tr("Press a key …") if self.capturing == aid else shown)
            changed = aid in dev
            item.setText(2, "↺" if changed else "")
            color = QBrush(QColor(ui.ACCENT)) if changed else QBrush(QColor(ui.TEXT))
            item.setForeground(0, color)
            item.setForeground(1, color)
        lines = [tr("Mule Default is read-only – the first change creates a preset of your own.")
                 if not own else tr("Preset “{0}”: {1} deviation(s) from Mule Default, saved in {2}")
                 .format(keymap.active_preset(), len(dev), keymap.presets_dir())]
        problems = [keymap.last_problem()] if keymap.last_problem() else []
        problems += [p for p in keymap.preset_report() if p not in (problems[0] if problems else "")]
        if problems:  # (files written by hand that cannot be used: said, never a reason to fail)
            lines.append(tr("Passed over: {0}").format(" ".join(problems)))
        self.info.setText("\n".join(lines))

    def filter_names(self, text):
        """Show only actions whose name (or key) contains text -> True if any matches."""
        text = (text or "").strip().lower()
        self._key_filter = None
        return self._apply_filter(lambda aid: not text or text in keymap.name(aid).lower()
                                  or text in " ".join(keymap.keys(aid)).lower())

    def filter_key(self, combo):
        """Show only actions bound to this key (search by pressing a key)."""
        self._key_filter = combo
        return self._apply_filter(lambda aid: combo in keymap.keys(aid))

    def _apply_filter(self, keep):
        any_hit = False
        for i in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(i)
            shown = 0
            for j in range(group.childCount()):
                item = group.child(j)
                hit = keep(item.data(0, Qt.UserRole))
                item.setHidden(not hit)
                shown += hit
            group.setHidden(shown == 0)
            any_hit = any_hit or shown > 0
        return any_hit

    # --- presets
    def _use(self, name):
        self.capturing = None
        keymap.use_preset(name)

    def save_as(self):
        name, ok = QInputDialog.getText(self, tr("Save preset as"), tr("Name:"),
                                        text=keymap.active_preset() if not keymap.is_default_active() else tr("Mine"))
        if ok and name.strip():
            if name.strip() == keymap.DEFAULT_PRESET:
                return QMessageBox.information(self, tr("Keymap"), tr("Mule Default is read-only."))
            keymap.save_preset(name)

    def rename(self):
        old = keymap.active_preset()
        name, ok = QInputDialog.getText(self, tr("Rename preset"), tr("New name:"), text=old)
        if ok and name.strip() and name.strip() != old:
            keymap.rename_preset(old, name)

    def delete(self):
        name = keymap.active_preset()
        if QMessageBox.question(self, tr("Delete preset"), tr("Delete preset “{0}”? Mule Default applies afterwards.")
                                .format(name)) == QMessageBox.Yes:
            keymap.delete_preset(name)

    def export(self):
        name = keymap.active_preset()
        path, _ = QFileDialog.getSaveFileName(self, tr("Export preset"), name + ".json", tr("Keymap (*.json)"))
        if path:
            keymap.export_preset(name, path)

    def import_(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr("Import preset"), "", tr("Keymap (*.json)"))
        if not path:
            return None
        try:
            name, unknown, clashes = keymap.import_preset(path)
        except FileExistsError as exc:
            if QMessageBox.question(self, tr("Import preset"), tr("There already is a preset “{0}”. Overwrite?")
                                    .format(exc.args[0])) != QMessageBox.Yes:
                return None
            name, unknown, clashes = keymap.import_preset(path, overwrite=True)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Import preset"), str(exc))
            return None
        keymap.use_preset(name)
        notes = []
        if unknown:
            notes.append(tr("Skipped (unknown in this Mule): {0}").format(", ".join(unknown)))
        if clashes:
            notes.append(tr("Used twice: {0}").format("; ".join(
                f"{keymap.display(k)}: {keymap.name(a)} / {keymap.name(b)}" for a, b, k in clashes)))
        if notes:
            QMessageBox.information(self, tr("Import preset"), "\n\n".join(notes))
        return name

    # --- rebinding
    def _clicked(self, item, column):
        aid = item.data(0, Qt.UserRole)
        if aid is None or keymap.BY_ID[aid].fixed:
            return
        if column == 2 and item.text(2):
            return self._ensure_own() and keymap.reset_keys(aid)
        if column in (0, 1):
            self.begin_capture(aid)

    def begin_capture(self, aid):
        self.key_search.setChecked(False)
        self.capturing = aid
        self._space = False
        self.refresh()
        self.tree.setFocus()

    def _key_search_toggled(self, on):
        self.capturing = None
        if on:
            self.key_search.setText(tr("Press a key …"))
            self.tree.setFocus()
        else:
            self.key_search.setText(tr("Press a key to search"))
            if self._key_filter is not None:
                self.filter_names(self.search.text())
        self.refresh()

    def eventFilter(self, obj, e):
        if obj is self.tree and e.type() in (QEvent.KeyPress, QEvent.ShortcutOverride) and \
                (self.capturing is not None or self.key_search.isChecked()):
            if e.type() == QEvent.ShortcutOverride:
                e.accept()  # the key belongs to the capture, not to a menu shortcut
                return True
            self._captured(e)
            return True
        if obj is self.tree and e.type() == QEvent.KeyRelease and e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space = False
        return super().eventFilter(obj, e)

    def _captured(self, e):
        k = e.key()
        if k in (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta, Qt.Key_AltGr):
            return  # a modifier alone: wait for the key
        aid = self.capturing
        if k == Qt.Key_Space and not e.modifiers() and (aid is None or keymap.BY_ID[aid].ctx != "board"):
            self._space = True  # held: prefix for Space+key (viewport); released without a key: Space itself
            return
        if k == Qt.Key_Escape:
            self.capturing = None
            self.key_search.setChecked(False)
            return self.refresh()
        if aid is None:  # search by key
            found = keymap.combo(e, space=self._space)
            self.key_search.blockSignals(True)
            self.key_search.setChecked(False)
            self.key_search.setText(tr("Press a key to search"))
            self.key_search.blockSignals(False)
            self.filter_key(found)
            return
        self.capturing = None
        if k in (Qt.Key_Backspace,) and not e.modifiers():
            self.assign(aid, "")
            return
        self.assign(aid, keymap.combo(e, space=self._space))

    def _ensure_own(self):
        """Mule Default is read-only: the first change asks once for a name and creates an own preset."""
        if not keymap.is_default_active():
            return True
        name, ok = self.ask_name()
        if not ok or not name.strip() or name.strip() == keymap.DEFAULT_PRESET:
            self.refresh()
            return False
        keymap.save_preset(name.strip(), {})
        return True

    def assign(self, aid, key_string):
        """Bind key_string to aid (empty: no key) with the clash check -> True if bound."""
        key_string = keymap.normalize(key_string)
        if key_string and not keymap.allowed(aid, key_string):
            self.refresh()
            self.info.setText(tr(  # (a line, no dialog: the next key can follow right away)
                "{0} is not possible here: commands of the whole window need Ctrl, Alt or an F key (otherwise typing "
                "a note would trigger them); Space as a prefix exists only in the viewport.").format(
                keymap.display(key_string)))
            return False
        clashes = keymap.conflicts_of(aid, key_string) if key_string else []
        answer = self.ask_conflict(aid, key_string, clashes) if clashes else "ok"
        if answer == "cancel":
            return self.refresh() or False
        if answer == "swap":
            problem = self.swap_problem(aid, key_string, clashes)
            if problem:
                self.refresh()
                self.info.setText(problem)
                return False
        if not self._ensure_own():
            return False
        old = keymap.keys(aid)
        if answer == "swap":
            for other in clashes:
                keymap.set_keys(other, [k for k in keymap.keys(other) if k != key_string] + list(old[:1]))
        elif answer == "remove":
            for other in clashes:
                keymap.set_keys(other, [k for k in keymap.keys(other) if k != key_string])
        keymap.set_keys(aid, [key_string] if key_string else [])
        return True

    def swap_problem(self, aid, key_string, clashes):
        """Why swapping is not possible (None: it is). A swap binds two actions anew, so both follow the same rules as
        any binding: the other action gets aid's old key – allowed for it (no plain letter for a window command) and
        clashing with nothing but aid where it acts."""
        old = keymap.key(aid)
        if not old:
            return None  # (the others just lose the key)
        for other in clashes:
            if not keymap.allowed(other, old) or set(keymap.conflicts_of(other, old)) - {aid}:
                return tr("Swapping is not possible: {0} cannot take {1} (commands of the whole window need Ctrl, Alt "
                          "or an F key; or the key is used there). Choose “Remove there” or another key.").format(
                    keymap.name(other), keymap.display(old))
        return None

    def _ask_conflict(self, aid, key_string, clashes):
        box = QMessageBox(self)
        box.setWindowTitle(tr("Key in use"))
        box.setText(tr("{0} is used by: {1}").format(
            keymap.display(key_string), ", ".join(f"{keymap.name(c)} ({tr(keymap.CONTEXT_NAMES[keymap.BY_ID[c].ctx])})"
                                                  for c in clashes)))
        problem = self.swap_problem(aid, key_string, clashes)
        if problem:
            box.setInformativeText(problem)
        swap = box.addButton(tr("Swap"), QMessageBox.AcceptRole)
        swap.setEnabled(problem is None)
        remove = box.addButton(tr("Remove there"), QMessageBox.DestructiveRole)
        box.addButton(tr("Cancel"), QMessageBox.RejectRole)
        box.exec()
        return "swap" if box.clickedButton() is swap else "remove" if box.clickedButton() is remove else "cancel"
