"""Help → "Where Mule keeps its files" (2026-11-16): one overview of everything Mule writes outside the user's own
scenes – program folder, user data folder (recipes, reviews, recordings, speech recognition …), settings, backups –
with sizes, and how to remove all of it. Mule has no installer: removing Mule means deleting these places."""
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from . import paths, prefs
from .i18n import tr

# what the user data folder holds: name → what it is (unknown entries are listed by name)
PARTS = (("recipes", "brief recipes – your own and imported ones"),
         ("Reviews", "spoken feedback (View → Review)"),
         ("Aufnahmen", "click logs of the recorder (only when switched on)"),
         ("whisper_venv", "speech recognition for reviews (only when set up)"),
         ("bible", "your copy of the workflow bible"),
         ("mule.log", "log of the last start"),
         (".mcp.json", "your own MCP entries for brief folders"),
         (".codex", "your own MCP entries for the AI assistant"))


def size(path):
    """Bytes of a file or folder (0 if missing)."""
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for base, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(base, f))
            except OSError:
                pass
    return total


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def program_dir():
    return os.path.dirname(sys.executable) if paths.FROZEN else paths.ROOT


def text():
    """The overview as plain text (also for tests)."""
    from . import backup
    data = paths.user_dir(create=False)
    lines = [tr("Program: {0}").format(os.path.normpath(program_dir())),
             tr("   Mule writes nothing in here. Deleting this folder = removing Mule.") if paths.FROZEN else
             tr("   Source version: bible, log and MCP entries are here in the repo."), ""]
    if os.path.isdir(data):
        lines.append(tr("Your data: {0} ({1})").format(os.path.normpath(data), human(size(data))))
        known = dict(PARTS)
        names = sorted(os.listdir(data), key=lambda n: ([p for p, _ in PARTS] + [n]).index(n))
        for n in names:
            lines.append(f"   • {n} – {tr(known[n]) if n in known else tr('(made by Mule or by you)')} "
                         f"({human(size(os.path.join(data, n)))})")
        if not names:
            lines.append(tr("   (empty)"))
    else:
        lines.append(tr("Your data: {0} – not created yet").format(os.path.normpath(data)))
    lines.append(tr("   Kept when you update; delete it when you remove Mule completely."))
    settings = prefs.settings().fileName()
    lines += ["", tr("Preferences: {0}").format(settings),
              tr("   window, colours, language, pen pressure … ({0})").format(
                  tr("Windows registry") if sys.platform == "win32" else tr("a file"))]
    unsaved = backup.folder_for(None)
    lines += ["", tr("Backups of unsaved scenes: {0}").format(os.path.normpath(unsaved))
              + ("" if os.path.isdir(unsaved) else tr(" – none yet")),
              "", tr("Next to your own files: „backups“ next to every saved scene, brief folders and „work_<name>“ "
                     "where you export."),
              "", tr("Removing Mule completely: delete the program folder and the data folder, the preferences with "
                     "„Delete preferences …“ below.")]
    return "\n".join(lines)


def show(parent):
    """The overview with "Open data folder" and "Delete preferences …"."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    box = QMessageBox(parent)
    box.setWindowTitle(tr("Where Mule keeps its files"))
    box.setText(text())
    box.setTextInteractionFlags(Qt.TextSelectableByMouse)  # paths can be copied
    open_btn = box.addButton(tr("Open data folder"), QMessageBox.ActionRole)
    clear_btn = box.addButton(tr("Delete preferences …"), QMessageBox.DestructiveRole)
    box.addButton(tr("Close"), QMessageBox.RejectRole)
    box.exec()
    if box.clickedButton() is open_btn:
        QDesktopServices.openUrl(QUrl.fromLocalFile(paths.user_dir()))
    elif box.clickedButton() is clear_btn:
        if QMessageBox.question(parent, tr("Delete preferences"), tr(
                "Delete all of Mule's preferences (window, colours, language, pen pressure …)? Scenes, recipes and "
                "reviews stay. This cannot be undone; Mule uses its defaults at the next start.")) == QMessageBox.Yes:
            prefs.settings().clear()
