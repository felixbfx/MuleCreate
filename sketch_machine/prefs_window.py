"""Preferences window (Edit → Preferences…, Ctrl+,): pages on the left, the form on the right, a search field on top
that filters over all pages. Built from the directory prefs.py; every change applies at once (no OK/Cancel), each page
has "↺ Page to defaults". The Keymap page comes from keymap_page.py."""
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton, QScrollArea,
                               QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from . import paths, prefs, ui
from .i18n import tr


class PreferencesWindow(QDialog):
    def __init__(self, main):
        super().__init__(main, Qt.Window)
        self.main = main
        self.setWindowTitle(tr("Preferences"))
        self.resize(860, 600)
        self.rows = {}  # key -> (row widget, label, editor, page index)
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search (all pages) …"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)
        body = QHBoxLayout()
        self.pages = QListWidget()
        self.pages.setFixedWidth(190)
        self.stack = QStackedWidget()
        body.addWidget(self.pages)
        body.addWidget(self.stack, 1)
        lay.addLayout(body, 1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.close)
        bottom.addWidget(close)
        lay.addLayout(bottom)
        self.keymap_page = None
        for index, page in enumerate(prefs.PAGES):
            self.pages.addItem(tr(page))
            self.stack.addWidget(self._build_page(index, page))
        self.pages.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.pages.setCurrentRow(0)
        prefs.signals.changed.connect(self._refresh)

    # --- pages
    def _build_page(self, index, page):
        if page == prefs.KEYMAP:
            from .keymap_page import KeymapPage
            self.keymap_page = KeymapPage(self.main, self)
            return self.keymap_page
        outer = QWidget()
        outer_lay = QVBoxLayout(outer)
        outer_lay.setContentsMargins(8, 0, 0, 0)
        title = QLabel(f"<b>{tr(page)}</b>")
        title.setStyleSheet(f"color: {ui.ACCENT}; font-size: 15px;")
        outer_lay.addWidget(title)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        form = QFormLayout(inner)
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        for pref in prefs.PREFS:
            if pref.page == page:
                self._add_row(form, index, pref)
        extra = getattr(self, "_extra_" + {prefs.FILES: "files", prefs.SYSTEM: "system"}.get(page, "none"), None)
        if extra is not None:
            extra(form)
        scroll.setWidget(inner)
        outer_lay.addWidget(scroll, 1)
        if any(p.page == page for p in prefs.PREFS):
            back = QPushButton(tr("↺ Page to Defaults"))
            back.clicked.connect(lambda _=False, p=page: prefs.reset_page(p))
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(back)
            outer_lay.addLayout(row)
        return outer

    def _add_row(self, form, index, pref):
        text = tr(pref.label) + (tr(" (after restart)") if pref.restart else "")
        editor = self._editor(pref)
        if pref.tip:
            editor.setToolTip(tr(pref.tip))
        if pref.kind == "bool":
            editor.setText(text)
            label = None
            form.addRow(editor)
        else:
            label = QLabel(text)
            if pref.tip:
                label.setToolTip(tr(pref.tip))
            form.addRow(label, editor)
        self.rows[pref.key] = (label, editor, index, pref)
        self._show_value(pref.key)

    def _editor(self, pref):
        kind = pref.kind
        if kind == "bool":
            w = QCheckBox()
            w.toggled.connect(lambda on, p=pref: prefs.put(p.key, (not on) if p.invert else on))
        elif kind == "int":
            w = QSpinBox()
            w.setRange(int(pref.lo), int(pref.hi))
            w.setSuffix(tr(pref.suffix))
            w.setKeyboardTracking(False)
            w.valueChanged.connect(lambda v, p=pref: prefs.put(p.key, v))
        elif kind == "float":
            w = QDoubleSpinBox()
            f = pref.factor
            w.setDecimals(0 if f != 1 else pref.decimals)
            w.setRange(pref.lo * f, pref.hi * f)
            w.setSingleStep(1 if f != 1 else max(10 ** -pref.decimals, 0.01) * (10 if pref.decimals > 1 else 1))
            w.setSuffix(tr(pref.suffix))
            w.setKeyboardTracking(False)
            w.valueChanged.connect(lambda v, p=pref: prefs.put(p.key, v / p.factor))
        elif kind == "choice":
            w = QComboBox()
            for value, label in pref.choices:
                w.addItem(tr(label), value)
            w.currentIndexChanged.connect(lambda i, p=pref, c=w: self._chosen(p, c.itemData(i)))
        elif kind == "recipe":
            w = QComboBox()
            from . import recipes
            w.addItem(tr("Mule Default"), "")
            for r in recipes.available()[1:]:
                w.addItem(r.name, r.id)
            w.currentIndexChanged.connect(lambda i, p=pref, c=w: prefs.put(p.key, c.itemData(i) or ""))
        elif kind == "mic":
            w = QComboBox()
            from . import review
            w.addItem(tr("System default"), "")
            for dev_id, name in review.microphones():
                w.addItem(name, dev_id)
            w.currentIndexChanged.connect(lambda i, p=pref, c=w: prefs.put(p.key, c.itemData(i) or ""))
        elif kind == "color":
            w = QWidget()
            lay = QHBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            w.swatch = QPushButton()
            w.swatch.setFixedWidth(44)
            w.swatch.clicked.connect(lambda _=False, p=pref: self._pick_color(p))
            back = QPushButton("↺")
            back.setFixedWidth(26)
            back.setToolTip(tr("Default color"))
            back.clicked.connect(lambda _=False, p=pref: prefs.reset(p.key))
            lay.addWidget(w.swatch)
            lay.addWidget(back)
            lay.addStretch(1)
        else:  # text, path
            w = QWidget()
            lay = QHBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            w.edit = QLineEdit()
            w.edit.editingFinished.connect(lambda p=pref, e=w.edit: prefs.put(p.key, e.text().strip()))
            lay.addWidget(w.edit, 1)
            if kind in ("path", "folder"):
                pick = QPushButton("…")
                pick.setFixedWidth(28)
                pick.clicked.connect(lambda _=False, p=pref, e=w.edit: self._pick_path(p, e))
                lay.addWidget(pick)
        return w

    def _chosen(self, pref, value):
        before = prefs.get(pref.key)
        prefs.put(pref.key, value)
        if pref.key == "language" and value != before:
            QMessageBox.information(self, "Sprache / Language",  # in both languages: the new one is what is meant
                                    "Die neue Sprache gilt nach dem nächsten Start von Mule.\n\n"
                                    "The new language applies the next time Mule starts.")

    def _show_value(self, key):
        label, w, _index, pref = self.rows[key]
        value = prefs.get(key)
        w.blockSignals(True)
        try:
            if pref.kind == "bool":
                w.setChecked((not value) if pref.invert else bool(value))
            elif pref.kind == "int":
                w.setValue(int(value))
            elif pref.kind == "float":
                w.setValue(value * pref.factor)
            elif pref.kind in ("choice", "mic", "recipe"):
                i = w.findData(value)
                w.setCurrentIndex(max(i, 0))
            elif pref.kind == "color":
                rgb = _color_of(key)
                w.swatch.setStyleSheet(f"background: rgb{tuple(rgb)}; border: 1px solid {ui.LINE}; "
                                       "min-height: 16px; border-radius: 3px;")
            else:
                w.edit.setText(str(value))
        finally:
            w.blockSignals(False)
        mark = "" if prefs.is_default(key) else f"color: {ui.ACCENT};"  # changed rows: copper
        if label is not None:
            label.setStyleSheet(mark)
        elif pref.kind == "bool":
            w.setStyleSheet(mark)

    def _refresh(self, key, _value):
        if key in self.rows:
            self._show_value(key)

    def _pick_color(self, pref):
        color = QColorDialog.getColor(QColor(*_color_of(pref.key)), self, tr(pref.label))
        if color.isValid():
            prefs.put(pref.key, "#%02x%02x%02x" % color.getRgb()[:3])

    def _pick_path(self, pref, edit):
        if pref.kind == "folder":
            path = QFileDialog.getExistingDirectory(self, tr(pref.label), edit.text() or "")
        else:
            path, _ = QFileDialog.getOpenFileName(self, tr(pref.label), edit.text() or "")
        if path:
            edit.setText(path)
            prefs.put(pref.key, path)

    # --- extra content of some pages
    def _extra_files(self, form):
        from . import backup
        row = QHBoxLayout()
        for text, sub in ((tr("Open backup folder"), backup.FOLDER), (tr("Open Review Backups"), backup.REVIEW_FOLDER)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, s=sub: _open_folder(backup.folder_for(self.main.location, s)))
            row.addWidget(b)
        row.addStretch(1)
        holder = QWidget()
        holder.setLayout(row)
        form.addRow(holder)

    def _extra_system(self, form):
        from . import menus
        form.addRow(tr("Mule version:"), QLabel(menus.version()))
        form.addRow(tr("Graphics (OpenGL):"), QLabel(_gl_name(self.main)))
        where = QLabel(prefs.settings().fileName())
        where.setWordWrap(True)
        where.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow(tr("Preferences are stored in:"), where)
        row = QHBoxLayout()
        log = os.path.join(paths.user_dir(create=False), paths.LOG_NAME)
        b_log = QPushButton(tr("Open Log"))
        b_log.setEnabled(os.path.isfile(log))
        b_log.clicked.connect(lambda: _open_file(log))
        b_data = QPushButton(tr("Open data folder"))
        b_data.clicked.connect(lambda: _open_folder(paths.user_dir()))
        row.addWidget(b_log)
        row.addWidget(b_data)
        row.addStretch(1)
        holder = QWidget()
        holder.setLayout(row)
        form.addRow(holder)
        reset = QPushButton(tr("Reset All Preferences …"))
        reset.setToolTip(tr("All preferences of this window back to their defaults; keyboard shortcuts back to Mule "
                            "Default (your own presets stay as files)"))
        reset.clicked.connect(self._reset_all)
        form.addRow(reset)

    def _reset_all(self):
        if QMessageBox.question(self, tr("Reset All Preferences"), tr(
                "All preferences to their defaults and keyboard shortcuts to Mule Default? Your own keymap presets "
                "stay as files.")) != QMessageBox.Yes:
            return
        prefs.reset_all()
        from . import keymap
        keymap.use_preset(keymap.DEFAULT_PRESET)

    # --- navigation and search
    def open_page(self, page):
        self.pages.setCurrentRow(prefs.PAGES.index(page))
        self.show()
        self.raise_()
        self.activateWindow()

    def _filter(self, text):
        text = text.strip().lower()
        hits = set()
        for key, (label, w, index, pref) in self.rows.items():
            words = (tr(pref.label) + " " + tr(pref.tip) + " " + pref.key).lower()
            shown = not text or text in words
            w.setVisible(shown)
            if label is not None:
                label.setVisible(shown)
            if shown:
                hits.add(index)
        if self.keymap_page is not None:
            k_index = prefs.PAGES.index(prefs.KEYMAP)
            if self.keymap_page.filter_names(text):
                hits.add(k_index)
        for i in range(self.pages.count()):
            page = prefs.PAGES[i]
            self.pages.item(i).setHidden(bool(text) and i not in hits and page != prefs.SYSTEM)
        if text and hits and self.pages.currentRow() not in hits:
            self.pages.setCurrentRow(min(hits))


def _color_of(key):
    from . import theme
    value = prefs.get(key)
    if isinstance(value, str) and len(value) == 7:
        return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))
    pencil, chalk = theme.PENCIL_DEFAULT, theme.CHALK_DEFAULT
    return tuple(pencil if key == "pencil_color" else chalk)


def _gl_name(main):
    try:
        info = main.viewport.renderer.ctx.info
        return f"{info.get('GL_RENDERER', '?')} · OpenGL {info.get('GL_VERSION', '?')}"
    except Exception:  # noqa: BLE001 – no renderer yet
        return "–"


def _open_folder(path):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    os.makedirs(path, exist_ok=True)
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def _open_file(path):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))
