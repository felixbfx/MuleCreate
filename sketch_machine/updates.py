"""Is there a newer Mule? Looks at the public releases on GitHub – at most once a day at startup (Preferences → System
→ "Look for updates at startup") and on request (Help → Check for Updates …).

Only asks and offers: a quiet button at the right end of the menu bar, a click shows what is new and opens the
download page. Nothing is downloaded or installed by Mule. The request carries nothing about the user or the scene
(GitHub sees the internet address, as with any web page); without internet nothing happens. What comes back is data:
the version must look like one, the page opened is always PAGE, the text is shown as plain text.
"""
import json
import re
import threading
import time
import urllib.request

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox, QPushButton

from . import menus, paths, prefs, ui
from .i18n import tr

API = "https://api.github.com/repos/felixbfx/MuleCreate/releases/latest"
PAGE = "https://github.com/felixbfx/MuleCreate/releases/latest"
TIMEOUT = 8  # seconds
EVERY = 20 * 3600  # seconds between two automatic looks (a bit under a day: the same time tomorrow counts)
MOST = 2_000_000  # bytes read at most
TEXT = 1500  # characters of the release text shown at most
LAST_KEY, SKIP_KEY = "update_last_look", "update_skipped"  # (handling, no preferences: not in prefs.PREFS)


def numbers(version):
    """"v0.99.313" -> (0, 99, 313); None if it is not a version."""
    m = re.fullmatch(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})", str(version or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def newer(found, own):
    a, b = numbers(found), numbers(own)
    return a is not None and b is not None and a > b


def changes(body):
    """The part of the release text under "Changes", as short plain text."""
    text = str(body or "").replace("\r", "")
    text = text.split("**Changes**", 1)[-1] if "**Changes**" in text else ""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"<[^>]*>", "", text)).replace("**", "").strip()
    return text if len(text) <= TEXT else text[:TEXT].rsplit("\n", 1)[0].rstrip() + "\n…"


def latest():
    """(version, what is new) of the newest public release. Raises OSError / ValueError when it cannot be read."""
    request = urllib.request.Request(API, headers={"User-Agent": "Mule", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
        data = json.loads(answer.read(MOST).decode("utf-8"))
    tag = data.get("tag_name") if isinstance(data, dict) else None
    if numbers(tag) is None:
        raise ValueError("no version in the answer")
    return tag, changes(data.get("body"))


def _look(window, done):
    """Asks in the background; done(result) in the window's thread, result = (version, text) or None (not reached)."""
    box = []

    def work():
        try:
            box.append(latest())
        except Exception:  # noqa: BLE001 – no internet, proxy, limit of GitHub, odd answer: all the same to the user
            box.append(None)

    timer = QTimer(window)

    def poll():
        if box:
            timer.stop()
            timer.deleteLater()
            done(box[0])

    timer.timeout.connect(poll)
    timer.start(200)
    threading.Thread(target=work, name="mule-updates", daemon=True).start()


def at_startup(window):
    """Once a day, if switched on: with a newer version (not skipped) the button appears."""
    if not prefs.get("update_look"):
        return
    store = prefs.settings()
    try:
        last = float(store.value(LAST_KEY) or 0)
    except (TypeError, ValueError):
        last = 0.0
    known = str(store.value(LAST_KEY + "_found") or "")  # found earlier today: offered again without asking again
    if 0 <= time.time() - last < EVERY:
        if newer(known, menus.version()) and known != store.value(SKIP_KEY):
            show_button(window, known, "")
        return

    def done(result):
        if result is None:
            return  # (the next start tries again)
        prefs.settings().setValue(LAST_KEY, time.time())
        prefs.settings().setValue(LAST_KEY + "_found", result[0])
        if newer(result[0], menus.version()) and result[0] != prefs.settings().value(SKIP_KEY):
            show_button(window, *result)

    _look(window, done)


def show_button(window, version, text):
    """The quiet hint at the right end of the menu bar."""
    button = QPushButton(tr("Update: {0}").format(version))
    button.setCursor(Qt.PointingHandCursor)
    button.setFocusPolicy(Qt.NoFocus)  # (the keys stay with the viewport)
    button.setToolTip(tr("A newer Mule is available – click to see what is new"))
    button.setStyleSheet(f"QPushButton {{ color: {ui.ACCENT}; border: none; padding: 2px 10px; font-weight: bold; }}")
    button.clicked.connect(lambda: offer(window, version, text))
    window.menuBar().setCornerWidget(button, Qt.TopRightCorner)
    button.show()
    window.update_button = button


def offer(window, version, text):
    """What is new; opens the download page, or leaves this version out from now on."""
    box = QMessageBox(window)
    box.setWindowTitle(tr("Mule update"))
    box.setTextFormat(Qt.PlainText)
    box.setText(tr("Mule {0} is available – you have {1}.").format(version, menus.version()))
    box.setInformativeText(
        tr("Download Mule_Windows.zip, unzip it into a new folder and start Mule from there. Your scenes and "
           "preferences stay; the old folder can be deleted.") if paths.FROZEN else
        tr("You are running the source version: get the new source from the download page (or git pull)."))
    if text:
        box.setDetailedText(text)
    page = box.addButton(tr("Open Download Page"), QMessageBox.AcceptRole)
    box.addButton(tr("Later"), QMessageBox.RejectRole)
    skip = box.addButton(tr("Skip This Version"), QMessageBox.DestructiveRole)
    box.setDefaultButton(page)
    window._update_box = box  # (tests)
    box.exec()
    if box.clickedButton() is page:
        QDesktopServices.openUrl(QUrl(PAGE))
    elif box.clickedButton() is skip:
        prefs.settings().setValue(SKIP_KEY, version)
        if getattr(window, "update_button", None) is not None:
            window.update_button.hide()


def check_now(window):
    """Help → Check for Updates …: always answers, also a skipped version."""
    window.statusBar().showMessage(tr("Looking for updates …"), (TIMEOUT + 2) * 1000)

    def done(result):
        window.statusBar().clearMessage()
        if result is None:
            QMessageBox.information(window, tr("Mule update"), tr(
                "GitHub could not be reached. The newest version is always here:\n{0}").format(PAGE))
        elif newer(result[0], menus.version()):
            offer(window, *result)
        else:
            QMessageBox.information(window, tr("Mule update"),
                                    tr("Mule is up to date ({0}).").format(menus.version()))

    _look(window, done)
