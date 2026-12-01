"""UI language: every tr() text has an English version, the program runs in English without visible German."""
import ast
import json
import os
import pathlib
import re
import subprocess
import sys

from tests.harness import H

ROOT = pathlib.Path(__file__).resolve().parent.parent
# ambiguous technical terms that are spelled the same in English are not listed here: only clearly German text is searched
GERMAN = re.compile(r"[äöüÄÖÜß]|\b(und|oder|nicht|Fläche|Flächen|Linie|Linien|Notiz|Notizen|Strg|Entf|Auswahl|Zeichnen|"
                    r"Ansicht|Datei|Hilfe|Löschen|Speichern|wählen|Ebene|Stift|Pinsel|Radierer)\b")
SCAN = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
from tests.harness import H
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget
h = H()
board = None
from tests.test_notes import _open_board
note, board = _open_board(h)
found = set()
for w in h.app.allWidgets():
    for get in ("text", "toolTip", "windowTitle", "placeholderText", "title"):
        fn = getattr(w, get, None)
        if callable(fn):
            try:
                value = fn()
            except TypeError:
                continue
            if isinstance(value, str) and value:
                found.add(value)
    for a in w.actions():
        found.update(x for x in (a.text(), a.toolTip()) if x)
sys.stdout.write("@@" + json.dumps(sorted(found), ensure_ascii=False))
sys.stdout.flush()
os._exit(0)
"""


# German texts with one more placeholder than the English source: the plural ending (Punkt{1}); their call sites
# pass it as an extra argument, which the English text ignores
PLURAL_SUFFIX = {"{0} point(s)", "Line width × {0} – {1} line(s)"}


def test_every_text_has_a_german_version(h: H):
    """English is the source text; every tr() literal has its German entry in i18n_de.DE, with the same placeholders."""
    from sketch_machine.i18n_de import DE
    from sketch_machine.i18n import EN as EN_OF_DE
    missing = []
    for path in (ROOT / "sketch_machine").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "tr" and node.args \
                    and isinstance(node.args[0], ast.Constant):
                text = node.args[0].value
                if "legacy_1_6" in path.parts:  # the frozen reader keeps its German sources: found the other way round
                    if text not in EN_OF_DE and text not in DE:
                        missing.append(f"{path.name}:{node.lineno} (frozen, German) {text[:60]}")
                    continue
                if text not in DE:
                    missing.append(f"{path.name}:{node.lineno} {text[:60]}")
                elif set(re.findall(r"\{\d+", text)) != set(re.findall(r"\{\d+", DE[text]))                         and text not in PLURAL_SUFFIX:
                    missing.append(f"{path.name}:{node.lineno} placeholder: {text[:60]}")
    assert not missing, "\n".join(missing[:30])


def test_no_german_ui_in_english(h: H):
    env = dict(os.environ, MULE_LANG="en", PYTHONIOENCODING="utf-8")
    done = subprocess.run([sys.executable, "-c", SCAN], cwd=ROOT, env=env, capture_output=True, encoding="utf-8", timeout=120)
    assert "@@" in done.stdout, done.stderr[-1500:]
    texts = json.loads(done.stdout.split("@@", 1)[1])
    assert len(texts) > 80, f"too few texts found: {len(texts)}"
    german = [t for t in texts if GERMAN.search(t)]
    assert not german, "\n".join(x[:130] for x in german)


def test_first_start_is_english(h: H):
    """Feedback (Linux download): without a saved setting the UI opened in German and the language menu was
    hard to find. The first start is English; a saved choice still applies."""
    from PySide6.QtCore import QSettings
    from sketch_machine import i18n
    settings = QSettings("SketchMachine", "SketchMachine")
    saved = settings.value("language")
    env = os.environ.pop("MULE_LANG", None)
    try:
        settings.remove("language")
        assert i18n._load() == "en" and i18n.saved_language() == "en", "no setting: English"
        i18n.set_language("de")
        assert i18n._load() == "de", "saved choice applies"
    finally:
        if env is not None:
            os.environ["MULE_LANG"] = env
        settings.setValue("language", saved if saved is not None else "de")
    assert i18n.DE["Draw"] == "Zeichnen" and i18n.EN["Zeichnen"] == "Draw"


def test_manual_exists_line_for_line_in_english(h: H):
    from sketch_machine import manual, manual_en
    assert len(manual.TABS) == len(manual_en.TABS)
    for (de, html_de), (en, html_en) in zip(manual.TABS, manual_en.TABS):
        for tag in ("<tr>", "<h2>"):
            assert html_de.count(tag) == html_en.count(tag), f"{de}/{en}: {tag} {html_de.count(tag)} != {html_en.count(tag)}"
        plain = re.sub(r"<[^>]+>", " ", html_en).replace("Sprache / Language", "")
        assert not GERMAN.search(plain), f"{en}: {GERMAN.search(plain)}"


def test_manual_opens_at_the_mode_in_english(h: H):
    code = ("import os, sys; sys.path.insert(0, os.getcwd())\nfrom tests.harness import H\nh = H()\n"
            "from sketch_machine.manual import ManualWindow\nw = ManualWindow()\nfrom sketch_machine.i18n import tr\n"
            "w.open_at(tr('Notizen'))\nsys.stdout.write('@@' + w.tabs.tabText(w.tabs.currentIndex()) + '|' + w.windowTitle())\n"
            "sys.stdout.flush()\nos._exit(0)\n")
    env = dict(os.environ, MULE_LANG="en", PYTHONIOENCODING="utf-8")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, encoding="utf-8", timeout=120)
    assert "@@Notes|Mule Create – Manual" in done.stdout, done.stdout[-200:] + done.stderr[-800:]


def test_language_choice_in_the_preferences(h: H):
    """Feedback from the studio: the language menu once set two check marks. Since 30.11. the language is a choice in
    Preferences → Interface (one combo box: exactly one language); whatever was chosen last applies at the next start,
    and Mule says so once per change."""
    from sketch_machine import app as app_module, i18n, prefs
    win = h.w.open_settings(prefs.INTERFACE)
    combo = win.rows["language"][1]
    shown = []
    original = app_module.QMessageBox.information
    app_module.QMessageBox.information = lambda *a: shown.append(a)
    try:
        i18n.set_language("de")
        shown.clear()
        assert combo.currentData() == "de"
        combo.setCurrentIndex(combo.findData("en"))
        assert i18n.saved_language() == "en" and len(shown) == 1, "saved, notice about the restart"
        combo.setCurrentIndex(combo.findData("de"))
        assert i18n.saved_language() == "de"
        combo.setCurrentIndex(combo.findData("en"))
        assert i18n.saved_language() == "en", "the one chosen last applies"
        if not os.environ.get("MULE_LANG"):
            assert i18n._load() == "en", "English at the next start"
    finally:
        app_module.QMessageBox.information = original
        i18n.set_language("de")
        win.close()
