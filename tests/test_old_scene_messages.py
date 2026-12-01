"""Messages after opening a scene are in the UI language (review G5 follow-up): the count of surfaces without a shape
and the list of what an older scene could not carry over were German in the English UI."""
import os
import pathlib
import re
import tempfile

from tests.harness import H

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_surfaces_without_shape_message_is_translated(h: H):
    from sketch_machine import app, i18n
    path = os.path.join(tempfile.mkdtemp(prefix="mule_msg_"), "scene.mule")
    h.save(path)
    real, old = app.read.without_shape, i18n.LANG
    app.read.without_shape = lambda core: [1, 2]
    shown = {}
    try:
        for lang in ("en", "de"):
            i18n.LANG = lang
            h.w.load_path(path)
            shown[lang] = h.w.statusBar().currentMessage()
    finally:
        app.read.without_shape, i18n.LANG = real, old
    assert shown == {"en": "2 surface(s) without a shape are not shown",
                     "de": "2 Fläche(n) ohne Form werden nicht gezeigt"}, shown


def test_keymap_names_are_english_source(h: H):
    """Found on the way: the keymap named Redo in German ("Wiederherstellen") – in the English UI, too."""
    from sketch_machine import keymap
    assert keymap.BY_ID["edit.redo"].name == "Redo"


def test_not_carried_over_list_is_translated(h: H):
    """The conversion's report names what it could not carry over in English source text through tr()."""
    src = (ROOT / "sketch_machine" / "core" / "from_legacy.py").read_text(encoding="utf-8")
    keys = re.findall(r"(?:missing|held)\[(.*)\] \+= 1", src)
    assert keys, "no report keys found"
    german = [k for k in keys if re.search(r"Fläche|ohne|Linie|mit Rand", k)]
    assert not german, german
    assert all("tr(" in k for k in keys), keys
