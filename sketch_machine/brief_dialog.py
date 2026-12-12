"""Assignment dialog at brief export: sets only what the AI cannot clarify from the scene itself – assignment in
one sentence, notes for this export, "Builds on" (review round for a running chat), the brief recipe and focus on the
selection. Scope of the round, kinds of work, bindingness, tools and way of working the AI clarifies in its first
message from the notes. Stored in the core (object "brief", read by core/read.brief; brief.task_clean).
"Brief recipe" picks the brief recipe (recipes.py): Mule Default (the light brief, preselected), Mule Image (look
pictures before 3D), Mule Legacy (the earlier package with hooks) or one of the user's / the community's – a review
round keeps the recipe of its brief. Kept short on purpose (Felix, 2026-11-30): one line per recipe, open points and
the autoprompt folded away (ui.Collapsible)."""
import html
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QPlainTextEdit, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

from . import brief, brief_v4, recipes, ui
from .i18n import tr


def autoprompt(name, folder, task, switch=False):
    """Sentence for the AI chat after the export – the same for every model (comparison), with Mule tools
    (MCP) if the AI has them. It comes with the recipe (template "start"; review round: "review_start"). switch:
    the brief this builds on changes its type – a start sentence for a new chat, not a review round."""
    from . import i18n, review_round
    task = task or {}
    if not switch and review_round.is_brief(task.get("based_on")):  # review round
        base = review_round.base_of(task["based_on"])
        recipe = brief_v4.recipe_of(base) or recipes.Missing(recipes.read_lock(base))
        text = recipe.render("review_start", {"round": review_round.round_number(folder or ""), "project_name": name,
                                              "round_dir": os.path.normpath(folder) if folder else ""}, i18n.LANG)
        return (text or tr("Review round {0} for „{1}“ is in {2}. Read review.md there completely and go on with the "
        "work.").format(
            review_round.round_number(folder or ""), name, os.path.normpath(folder) if folder else folder)).strip()
    recipe = recipes.get(task.get("recipe"))
    return recipe.render("start", {"project_name": name, "brief_dir": os.path.normpath(folder) if folder else "",
                                   "recipe": {"id": recipe.id, "name": recipe.name, "version": recipe.version}},
                         i18n.LANG).strip()


def _dim(label):
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {ui.TEXT_DIM}")
    return label


class BriefDialog(QDialog):
    def __init__(self, parent=None, task=None, selected=0, checks=None, name="skizze", folder="", clarified=None,
                 timing_interp=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Sketch Brief – Assignment"))
        self.setMinimumWidth(600)
        task = brief.task_clean(task)
        self.checks = checks or {}  # brief.precheck: open items from the scene, text for the hints
        form = QFormLayout(self)

        self.task = QLineEdit(task.get("task", ""))
        self.task.setPlaceholderText(tr("Goal of this export – one sentence"))
        form.addRow(tr("Assignment in one sentence:"), self.task)
        self.notes = QPlainTextEdit(task.get("notes", ""))
        self.notes.setPlaceholderText(tr("For this export only, overrides notes: priorities, what to leave out, "
        "changes"))
        self.notes.setFixedHeight(self.notes.fontMetrics().lineSpacing() * 3 + 12)
        form.addRow(tr("Notes on this export:"), self.notes)
        # review round: feedback for the running chat of an earlier brief (review_round.py) – no folder to choose
        self.folder = folder  # proposed folder of this export (also for the autoprompt)
        self.based_on = QLineEdit(task.get("based_on", ""))
        self.based_on.setReadOnly(True)
        self.based_on.setPlaceholderText(tr("nothing – normal export, a new brief"))
        pick = QPushButton(tr("Choose …"))
        pick.setToolTip(tr("Brief folder the running chat works in – this export becomes a review round in it. With "
        "another brief recipe below, the brief there changes its type instead."))
        pick.clicked.connect(self._pick_based_on)
        unpick = QPushButton("×")
        unpick.setToolTip(tr("No review round – normal export"))
        unpick.setStyleSheet("padding: 5px 0")  # the theme's 14 px side padding would hide the ×
        unpick.setFixedWidth(unpick.fontMetrics().horizontalAdvance("×") + 20)
        unpick.clicked.connect(lambda: self.based_on.setText(""))
        brow = QWidget()
        blay = QHBoxLayout(brow)
        blay.setContentsMargins(0, 0, 0, 0)
        blay.addWidget(self.based_on, 1)
        blay.addWidget(pick)
        blay.addWidget(unpick)
        self.based_on_row = brow
        form.addRow(tr("Builds on:"), brow)
        self.based_on_info = _dim(QLabel())
        form.addRow("", self.based_on_info)
        self.based_on.textChanged.connect(self._sync)

        # brief recipe (recipes.py): the whole way of working of a brief – rules, roles, hooks, agents, texts
        self.recipe_combo = QComboBox()
        self.recipe_combo.setToolTip(tr("Recipe of the brief: its whole way of working – rules, roles, hooks, agents "
        "and the sentence for the chat"))
        more = QToolButton()
        more.setText("…")
        more.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(more)
        menu.addAction(tr("New recipe …"), self._new_recipe)
        menu.addAction(tr("Copy as my own recipe …"), self._copy_recipe)
        menu.addSeparator()
        menu.addAction(tr("Import recipe (.zip) …"), self._import_recipe)
        menu.addAction(tr("Import recipe from folder …"), self._import_recipe_folder)
        menu.addSeparator()
        menu.addAction(tr("Show contents …"), self._show_recipe)
        menu.addAction(tr("Open recipe folder"), self._open_recipe_dir)
        menu.addAction(tr("Reload"), lambda: self._fill_recipes(self.recipe_combo.currentData()))
        more.setMenu(menu)
        rrow = QWidget()
        rlay = QHBoxLayout(rrow)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.addWidget(self.recipe_combo, 1)
        rlay.addWidget(more)
        self.recipe_row = rrow
        form.addRow(tr("Brief recipe:"), rrow)
        self.recipe_info = _dim(QLabel())  # one line: what this brief is (+ warnings for recipes Mule did not check)
        form.addRow("", self.recipe_info)
        self._recipes = {}
        from . import prefs
        # the recipe for a new brief; "Builds on" shows the recipe of that brief until the artist picks one here – a
        # different one then changes the brief's type (Felix, 2026-12-04)
        self._recipe_picked = False
        self._new_brief_recipe = task.get("recipe") or prefs.get("brief_recipe") or recipes.DEFAULT_ID
        self._fill_recipes(self._new_brief_recipe)
        self._follow_brief()
        self.recipe_combo.currentIndexChanged.connect(self._pick_recipe)
        self.recipe_combo.activated.connect(self._pick_recipe)  # also when the one already shown is chosen
        self.based_on.textChanged.connect(self._follow_brief)

        # timing cameras (only if there are any): stepped as in Mule or linear between the poses
        self.timing_combo = QComboBox()
        self.timing_combo.addItem(tr("stepped – as in Mule (each position holds until the next)"), "step")
        self.timing_combo.addItem(tr("linear between the positions (make it smooth afterwards in your 3D software)"), "linear")
        self.timing_combo.setCurrentIndex(1 if timing_interp == "linear" else 0)
        form.addRow(tr("Shot cameras:"), self.timing_combo)
        form.setRowVisible(self.timing_combo, timing_interp is not None)

        self.focus = QCheckBox(tr("build only the selection ({0} object(s)) – the rest of the scene is context").format(selected))
        form.addRow(tr("Scope:"), self.focus)
        form.setRowVisible(self.focus, bool(selected))

        # what was clarified with the AI (MCP write_clarified): is in every export – view or delete (only at export)
        self.clarified, self.clear_clarified = clarified or {}, False
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        n = len(self.clarified.get("answers", []))
        self.clarified_label = QLabel(tr("{0} point(s)").format(n, 'e' if n != 1 else '')
                                      + (tr(" and a summary") if self.clarified.get("summary") else "")
                                      + tr(" – included in every export")
                                      + (tr(" (+{0} in the history)").format(len(self.clarified['history']))
                                         if self.clarified.get("history") else ""))
        show = QPushButton(tr("View"))
        show.clicked.connect(self._show_clarified)
        self.clarified_drop = QPushButton(tr("Delete"))
        self.clarified_drop.setCheckable(True)
        self.clarified_drop.toggled.connect(self._drop_clarified)
        lay.addWidget(self.clarified_label, 1)
        lay.addWidget(show)
        lay.addWidget(self.clarified_drop)
        form.addRow(tr("Clarified with the AI:"), row)
        form.setRowVisible(row, bool(self.clarified))

        # open points of the scene, folded away: the AI asks about them in its first message; fixing them in the scene
        # is the artist's choice (the export is always possible)
        box = QWidget()
        blay = QVBoxLayout(box)
        blay.setContentsMargins(18, 0, 0, 0)
        blay.addWidget(_dim(QLabel(tr("The AI clarifies the scope of the round, types of work, binding level, tools "
        "and way of working in the first round from your notes and asks about what "
        "stays open."))))
        self.hints = QLabel()
        self.hints.setWordWrap(True)
        self.hints.setTextFormat(Qt.RichText)
        scroll = QScrollArea()
        scroll.setWidget(self.hints)
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(200)
        scroll.setFrameShape(QScrollArea.NoFrame)
        self.hints_box = scroll
        blay.addWidget(scroll)
        self.points = ui.Collapsible("", box)
        form.addRow(self.points)
        self.task.textChanged.connect(self._sync)
        self.notes.textChanged.connect(self._sync)

        # autoprompt: sentence for the AI chat, in the clipboard after the export; follows the settings until the user
        # changes it themselves – the text itself folded away
        self.name = name
        self.copy_prompt = QCheckBox(tr("Autoprompt – on the clipboard after export (Ctrl+V in the chat)"))
        from . import prefs
        self.copy_prompt.setChecked(prefs.get("brief_copy_prompt"))
        form.addRow(self.copy_prompt)
        self.prompt = QPlainTextEdit()
        self.prompt.setFixedHeight(self.prompt.fontMetrics().lineSpacing() * 5 + 12)
        self.prompt.setToolTip(tr("Generated from the settings; your own changes stay"))
        self._prompt_auto = True  # False as soon as the user writes themselves
        self._filling = False
        self.prompt.textChanged.connect(self._prompt_edited)
        self.prompt_box = ui.Collapsible(tr("Autoprompt text"), self.prompt)
        form.addRow(self.prompt_box)
        self.copy_prompt.toggled.connect(self._show_prompt_box)
        form.setRowVisible(self.prompt_box, self.copy_prompt.isChecked())
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        buttons.addButton(tr("Export"), QDialogButtonBox.AcceptRole)
        clear = QPushButton(tr("Clear"))
        clear.setToolTip(tr("Set everything to “not specified” – the brief then contains no assignment"))
        clear.clicked.connect(self._clear)
        buttons.addButton(clear, QDialogButtonBox.ResetRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self._sync()
        self.adjustSize()

    def _sync(self):
        """Info lines, open points and autoprompt follow the settings."""
        if hasattr(self, "based_on_info"):
            self.based_on_info.setText(self.based_on_text())
            self.layout().setRowVisible(self.based_on_info, bool(self.based_on_info.text()))
        if hasattr(self, "recipe_info"):
            self.recipe_info.setText(self.recipe_text())
            self.recipe_info.setToolTip(self.recipe_tip())
        if not hasattr(self, "points"):
            return  # still under construction
        hints = brief.part_hints(self.values(), self.checks.get("text", "")) + self.checks.get("points", [])
        self.hints.setText("<br>".join("• " + html.escape(h) for h in hints))
        self.hints_box.setVisible(bool(hints))
        self.points.set_summary(points_summary(len(hints)))
        if getattr(self, "_prompt_auto", False):
            self._filling = True
            switch = self.switch_folder()
            self.prompt.setPlainText(autoprompt(self.name, switch or self.round_folder() or self.folder, self.values(),
                                                bool(switch)))
            self._filling = False

    def _show_prompt_box(self, on):
        self.layout().setRowVisible(self.prompt_box, on)
        if self.isVisible():
            self.adjustSize()

    # ---- brief recipe

    def _pick_recipe(self, *_):
        self._recipe_picked = True
        self._sync()

    def _follow_brief(self, *_):
        """As long as no recipe was picked in this dialog: the one of the brief this builds on, otherwise the one for
        new briefs."""
        from . import review_round
        if self._recipe_picked:
            return
        b = self.based_on.text().strip()
        lock = recipes.read_lock(review_round.base_of(b)) if review_round.is_brief(b) else None
        k = self.recipe_combo.findData((lock or {}).get("id") or self._new_brief_recipe)
        if k < 0:
            k = self.recipe_combo.findData(recipes.DEFAULT_ID)
        self.recipe_combo.blockSignals(True)
        self.recipe_combo.setCurrentIndex(max(k, 0))
        self.recipe_combo.blockSignals(False)
        self._sync()

    def switch_folder(self):
        """The brief this builds on when a recipe other than its own was picked: the brief changes its type in place.
        Otherwise None (review round or new brief)."""
        from . import review_round
        b = self.based_on.text().strip()
        wanted = self.recipe_combo.currentData()
        if not (self._recipe_picked and wanted and review_round.is_brief(b)):
            return None
        base = review_round.base_of(b)
        return base if (recipes.read_lock(base) or {}).get("id") != wanted else None

    def _fill_recipes(self, wanted):
        """Recipes into the list; broken ones are shown but cannot be chosen. A wanted recipe that is missing falls
        back to Mule's own (the info line says so)."""
        self.recipe_combo.blockSignals(True)
        self.recipe_combo.clear()
        self._recipes = {}
        pick = 0
        for r in recipes.available():
            if r.own and r.id == recipes.DEFAULT_ID:  # the light brief, preselected
                label = tr("Mule Default ({0})").format(r.version)
            elif r.builtin:  # the earlier package with hooks, roles and levels – still choosable, older locks name it
                label = tr("Mule Legacy ({0})").format(r.version)
            else:
                label = r.label() + (f" – {r.author}" if r.author else "")
            self.recipe_combo.addItem(label, r.id if r.ok else None)
            k = self.recipe_combo.count() - 1
            if not r.ok:
                self.recipe_combo.model().item(k).setEnabled(False)
                self.recipe_combo.setItemData(k, tr("Not usable: ") + "; ".join(r.problems), Qt.ToolTipRole)
            else:
                self._recipes.setdefault(r.id, r)
                if r.id == wanted:
                    pick = k
        self._recipe_missing = wanted if wanted and wanted not in self._recipes else None
        self.recipe_combo.setCurrentIndex(pick)
        self.recipe_combo.blockSignals(False)
        if hasattr(self, "points"):
            self._sync()

    def recipe(self):
        return self._recipes.get(self.recipe_combo.currentData()) or recipes.default()

    def _hooks_missing(self):
        """Programs the gate hooks need that this machine lacks (asked once per dialog)."""
        if not hasattr(self, "_hook_missing"):
            self._hook_missing = brief_v4.hook_programs()[2]
        return self._hook_missing

    def recipe_text(self):
        """Info line under the recipe choice: one line what the brief is; a second only for what needs a look (a
        recipe Mule did not check, hooks without their programs, a missing recipe). The rest is in the tooltip."""
        from . import review_round
        b = self.based_on.text().strip()
        if b and review_round.is_brief(b) and not self.switch_folder():
            base = review_round.base_of(b)
            lock = recipes.read_lock(base) or {}
            r = brief_v4.recipe_of(base)
            if r is None and lock:
                broken = next((x for x in recipes.available() if x.id == lock["id"] and not x.ok), None)
                if broken:
                    return tr("Review round: the brief's recipe „{0}“ is installed but not usable right now ({1}) – "
                    "the round brings no new version.").format(broken.name, "; ".join(broken.problems[:2]))
                return tr("Review round: the brief uses „{0}“ {1} – not installed on this machine, the round brings "
                "no new version.").format(lock.get("name") or lock["id"], lock.get("version", ""))
            if r is None:
                return tr("Review round: the brief names no recipe – the round brings the review only, no way of "
                "working.")
            text = tr("Review round: the brief's recipe applies – {0}.").format(r.label())
            old = lock.get("version") or ""
            if (recipes.version_key(old) or (0,)) < (recipes.version_key(r.version) or (0,)):
                # a newer version goes into the running brief with this round – say so, and whose it is
                text += " " + tr("This round brings the newer version {1} instead of {0} into the running brief.").format(old or "?", r.version)
                if lock.get("author") is not None and lock.get("author") != r.author:
                    text += " " + tr("Careful: another author than the brief's („{0}“ instead of „{1}“) – check the "
                    "recipe in its folder first.").format(r.author or "–", lock.get("author") or "–")
            return text
        r = self.recipe()
        lines = []
        if self._recipe_missing:
            lines.append(tr("The saved recipe „{0}“ is not installed here – Mule Default applies.").format(self._recipe_missing))
        lines.append(r.summary or r.label())
        sm = recipes.summary(r)
        warn = []
        if not r.own:
            warn += [tr("by {0}").format(r.author)] if r.author else []
            warn.append(tr("{0} hook command(s)").format(len(sm["hooks"])))
            warn.append(tr("not checked by Mule – look at it before the first run (…)"))
            if sm["network"]:
                warn.append(tr("{0} place(s) with network/download in scripts").format(len(sm["network"])))
        if sm["mode"] in ("bypassPermissions", "acceptEdits"):
            warn.append(tr("permission mode „{0}“").format(sm["mode"]))
        if sm["unreadable"]:
            warn.append(tr("unreadable settings – not checked"))
        if sm["hooks"] and self._hooks_missing():
            warn.append(tr("The hooks need something this computer lacks: {0} – without it the rules only hold in "
            "the chat").format(
                ", ".join(self._hooks_missing())))
        if warn:
            lines.append(" · ".join(warn))
        return "\n".join(lines)

    def recipe_tip(self):
        """Tooltip of the info line: the recipe's full description and its facts."""
        r = self.recipe()
        sm = recipes.summary(r)
        meta = [tr("by {0}").format(r.author)] if r.author else []
        if r.made_for:
            meta.append(tr("for {0}").format(", ".join(r.made_for)))
        if r.size:
            meta.append(tr("size: {0}").format(r.size))
        meta.append(tr("{0} hook command(s)").format(len(sm["hooks"])))
        return "\n".join(x for x in (r.description, " · ".join(meta)) if x)

    def _show_recipe(self):
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(QMessageBox.NoIcon, tr("Brief recipe"), summary_text(self.recipe()), QMessageBox.Close, self)
        box.exec()

    def _open_recipe_dir(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(recipes.user_dir()))

    def _new_recipe(self, name=None):
        """A nearly empty recipe of one's own, ready for a Claude session that writes it. -> Recipe or None."""
        if name is None:
            from PySide6.QtWidgets import QInputDialog
            name, ok = QInputDialog.getText(self, tr("New recipe"), tr("Name of the recipe (e.g. „Creature“, "
            "„Small prop“):"))
            if not ok or not name.strip():
                return None
        r = recipes.create_empty(name.strip())
        sentence = tr("This is a new brief recipe for Mule in {0}. Read START_HERE.md and FORMAT.md. What I want it "
        "to do: ").format(os.path.normpath(r.path))
        return self._made_recipe(r, sentence)

    def _copy_recipe(self, name=None):
        """The chosen recipe as a recipe of one's own to change. -> Recipe or None."""
        src = self.recipe()
        if name is None:
            from PySide6.QtWidgets import QInputDialog
            name, ok = QInputDialog.getText(self, tr("Copy as my own recipe"),
                                            tr("Name of the copy of „{0}“:").format(src.name), text=tr("{0} – my version").format(src.name))
            if not ok or not name.strip():
                return None
        r = recipes.copy_recipe(src, name.strip())
        sentence = tr("This is my brief recipe „{1}“ for Mule in {0}, a copy of „{2}“. Read START_HERE.md and "
        "FORMAT.md. What I want to change: ").format(os.path.normpath(r.path), r.name, src.label())
        return self._made_recipe(r, sentence)

    def _made_recipe(self, r, sentence):
        """New recipe: choose it, sentence for a Claude session into the clipboard, open its folder."""
        from PySide6.QtWidgets import QApplication, QMessageBox
        self._recipe_picked = True
        self._fill_recipes(r.id)
        QApplication.clipboard().setText(sentence)
        self.recipe_made = r.path  # tests: no folder window
        if not getattr(self, "quiet", False):
            QMessageBox.information(self, tr("Brief recipe"), tr("„{0}“ is now in\n{1}\nand chosen in the "
            "dialog.\n\nHow to work on it: start a session of "
            "your AI assistant in exactly this folder and paste "
            "the sentence from the clipboard (Ctrl+V) – it "
            "tells the AI where the guide and the format are; "
            "add what the recipe should do differently. Changes "
            "apply from the next export (… → Reload).").format(r.name, os.path.normpath(r.path)))
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(r.path))
        return r

    def _import_recipe_folder(self, path=None, ask=True):
        """A recipe folder from somewhere – checked and copied like a zip. -> Recipe or None."""
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        if not path:
            path = QFileDialog.getExistingDirectory(self, tr("Choose the recipe folder (with recipe.toml)"))
            if not path:
                return None
        try:
            r = recipes.unpack_folder(path)
        except recipes.RecipeError as exc:
            QMessageBox.warning(self, tr("Import recipe"), str(exc))
            return None
        return self._install_checked(r, ask, tr("The folder stays where it is."))

    def _import_recipe(self, path=None, ask=True):
        """Unpack a recipe zip, show what it does on this machine, install after confirmation. -> Recipe or None."""
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr("Import recipe"), "", tr("Recipe (*.zip)"))
            if not path:
                return None
        try:
            r = recipes.unpack(path)
        except recipes.RecipeError as exc:
            QMessageBox.warning(self, tr("Import recipe"), str(exc))
            return None
        return self._install_checked(r, ask, tr("The zip file stays where it is."))

    def _install_checked(self, r, ask, stays):
        """Show what an unpacked recipe does, copy it into the recipe folder after confirmation, choose it."""
        from PySide6.QtWidgets import QMessageBox
        try:
            if not r.ok:
                QMessageBox.warning(self, tr("Import recipe"), tr("This recipe is not usable:") + "\n• "
                                    + "\n• ".join(r.problems))
                return None
            exists = os.path.exists(recipes.target_of(r))
            if ask:
                where = tr("Mule copies it as a folder to {0}. {1}").format(
                    os.path.normpath(recipes.target_of(r)), stays)
                box = QMessageBox(QMessageBox.Question, tr("Import recipe"),
                                  summary_text(r) + "\n\n" + where + "\n\n"
                                  + (tr("A recipe „{0}“ is already installed – replace it?").format(r.id)
                                     if exists else tr("Install?")),
                                  QMessageBox.Yes | QMessageBox.No, self)
                if box.exec() != QMessageBox.Yes:
                    return None
            try:
                installed = recipes.install_unpacked(r, replace=exists)
            except recipes.RecipeError as exc:
                QMessageBox.warning(self, tr("Import recipe"), str(exc))
                return None
        finally:
            recipes.discard(r)
        self._recipe_picked = True
        self._fill_recipes(installed.id)
        return installed

    def round_folder(self):
        """Folder of the review round when "Builds on" points to a brief, otherwise None."""
        from . import review_round
        b = self.based_on.text().strip()
        if not b or not review_round.is_brief(b) or self.switch_folder():
            return None
        return review_round.next_folder(b)

    def based_on_text(self):
        """Where the review round goes – or why none."""
        from . import review_round
        b = self.based_on.text().strip()
        if not b:
            return ""
        if not review_round.is_brief(b):
            return tr("There is no Sketch Brief (brief.json) there – choose the brief folder the running chat works "
            "in.")
        switch = self.switch_folder()
        if switch:
            old = recipes.read_lock(switch) or {}
            return tr("The brief in {0} changes its type: {1} → {2}. No review round and no second folder – notes, "
            "pictures and the way of working are renewed there, results stay. Start a new chat in this "
            "folder.").format(os.path.normpath(switch), old.get("name") or old.get("id") or "–", self.recipe().name)
        target = review_round.next_folder(b)
        return tr("Review round {0} – goes to {1} without picking a folder. No new rules, hooks or work folder: it "
        "holds only what changed in the notes since the last export, plus the current state. You paste the "
        "sentence into the running chat. For another type of brief, choose its recipe below.").format(
            review_round.round_number(target), os.path.normpath(target))

    def _pick_based_on(self):
        from PySide6.QtWidgets import QFileDialog
        start = self.based_on.text() or os.path.dirname(self.folder or "")
        d = QFileDialog.getExistingDirectory(self, tr("Choose the brief folder of the running chat"), start)
        if d:
            from . import review_round
            inside = os.path.join(d, f"{self.name}_brief")  # the folder around the brief was picked
            base = review_round.brief_around(d) or (inside if review_round.is_brief(inside) else d)
            self.based_on.setText(os.path.normpath(base))

    def clarified_text(self):
        """What was clarified, for reading (summary, then question → answer)."""
        c = self.clarified
        parts = [c["summary"], ""] if c.get("summary") else []
        parts += [f"• {a['question']} → " + (tr("the AI decides") if a["answer"] == "decide" else a["answer"])
                  for a in c.get("answers", [])]
        if c.get("history"):
            parts += ["", tr("History (no longer valid):"), *[f"• {a['question']} → {a['answer']}" for a in c["history"]]]
        return "\n".join(parts).strip()

    def _show_clarified(self):
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(QMessageBox.NoIcon, tr("Clarified with the AI"), self.clarified_text(), QMessageBox.Close, self)
        box.exec()

    def _drop_clarified(self, on):
        self.clear_clarified = on
        self.clarified_drop.setText(tr("Keep") if on else tr("Delete"))
        self.clarified_label.setEnabled(not on)
        self.clarified_label.setToolTip(tr("Will be deleted on export") if on else "")

    def _prompt_edited(self):
        if not self._filling and self._prompt_auto:
            self._prompt_auto = False
            self.prompt_box.set_summary(tr("Autoprompt text (your own version)"))

    def prompt_text(self, folder=None):
        """Autoprompt for the chat; folder: actual folder (replaces the proposed one)."""
        text = self.prompt.toPlainText().strip()
        if not (folder and self.folder):
            return text
        # the sentence names the folder normalized (autoprompt); replace in both spellings
        return text.replace(os.path.normpath(self.folder), os.path.normpath(folder)).replace(self.folder, folder)

    def _clear(self):
        self.task.clear()
        self.notes.clear()
        self.based_on.setText("")
        self._sync()

    def timing_interp(self):
        return self.timing_combo.currentData()

    def values(self):
        """Assignment as stored (only what was specified). A review round keeps the recipe of its brief and does not
        change the one for new briefs."""
        recipe = (self._new_brief_recipe if self.round_folder() else self.recipe_combo.currentData()) or ""
        return brief.task_clean({
            "task": self.task.text(), "notes": self.notes.toPlainText(),
            "based_on": self.based_on.text(),
            "recipe": recipe})


def points_summary(n):
    """Header of the folded open points: how many, and that the AI asks about them."""
    if not n:
        return tr("Nothing open – the AI clarifies scope and way of working in its first message")
    if n == 1:
        return tr("1 open point – the AI asks about it in its first message")
    return tr("{0} open points – the AI asks about them in its first message").format(n)


def summary_text(r):
    """What a recipe is and does on this machine – before importing and on request in the dialog. A help for
    looking, not a guarantee: the files themselves decide."""
    sm = recipes.summary(r)
    def clean(cmd):
        for k, v in (("{{bash}}", "bash"), ("{{powershell}}", "powershell"), ("{{brief_dir}}", "<Brief>"),
                     ("{{work_dir}}", "<Arbeitsordner>")):
            cmd = cmd.replace(k, v)
        return cmd
    out = [f"{r.name} {r.version}" + (f" – {r.author}" if r.author else ""), r.description, ""]
    if r.made_for or r.size:
        out.append(tr("Made for: {0}").format(", ".join(r.made_for) + (f" · {r.size}" if r.size else "")))
    out.append(tr("Tool: {0} · brief interface {1}").format(r.harness, r.interface))
    if r.forked_from:
        out.append(tr("Forked from: {0}").format(r.forked_from))
    out.append(tr("Files: {0} (brief folder {1}, work folder {2})").format(sm["files"], len(sm["brief"]), len(sm["work"])))
    out.append(tr("Checksum: {0}").format(recipes.digest(r)[:16]))
    out += ["", tr("Hooks – commands the AI assistant runs on your machine ({0}):").format(len(sm["hooks"]))]
    out += [f"• {e}: {clean(c)}" for e, c in sm["hooks"]] or [tr("• none")]
    if sm["allow"] or sm["mode"]:
        out += ["", tr("Allowed without asking:") + " " + ", ".join(sm["allow"] or ["–"])
                + (tr(" · permission mode „{0}“").format(sm["mode"]) if sm["mode"] else "")]
    if sm["mcp"]:
        out += ["", tr("Own MCP servers: {0}").format(", ".join(sm["mcp"]))]
    if sm["other"]:
        out += ["", tr("Further settings for the AI assistant:")]
        out += [f"• {f}: {k} = {clean(v)}" for f, k, v in sm["other"][:12]]
    if sm["unreadable"]:
        out += ["", tr("NOT CHECKED – cannot be read: {0}. This overview does not show what is in it.").format(
            ", ".join(sm["unreadable"]))]
    if sm["network"]:
        out += ["", tr("Network/download in scripts ({0}):").format(len(sm["network"]))]
        out += [f"• {f}:{k}  {t}" for f, k, t in sm["network"][:12]]
        if len(sm["network"]) > 12:
            out.append(tr("• … and {0} more").format(len(sm["network"]) - 12))
    out += ["", tr("A recipe is instructions and program at once: rules and roles steer the AI, hooks run on your "
    "machine. This overview does not replace reading the files – only use recipes whose source you "
    "trust.")]
    return "\n".join(x for x in out if x is not None).replace("\n\n\n", "\n\n")
