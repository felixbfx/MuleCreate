"""Mule's own UI never names a particular AI product or model (Felix 09.12.: always "AI assistant" / "KI-Assistent").
Checked: every tr() text and its German version, the help "Where Mule keeps its files", the in-app manual (German and
English) and the preferences. Comments, the agent package and recipe files written into brief folders are not UI."""
import ast
import os
import pathlib
import re
import tempfile

from tests.harness import H

ROOT = pathlib.Path(__file__).resolve().parent.parent
PRODUCT = re.compile(r"\b(Codex|Claude|Anti-?Gravity|Antigravity|Gemini|ChatGPT|GPT|OpenAI|Anthropic|Copilot)\b")


def _hits(texts):
    return [t[:80] for t in texts if isinstance(t, str) and PRODUCT.search(t)]


def test_data_info_names_no_product(h: H):
    """The overview of Mule's files describes each entry of the data folder without a product name – also the
    `.codex` folder, in both languages."""
    from sketch_machine import data_info, i18n, paths
    from sketch_machine.i18n_de import DE
    assert not _hits(desc for _name, desc in data_info.PARTS), _hits(desc for _name, desc in data_info.PARTS)
    assert not _hits(DE.get(desc, "") for _name, desc in data_info.PARTS)
    old = {k: os.environ.get(k) for k in ("APPDATA", "XDG_DATA_HOME")}
    base = tempfile.mkdtemp()
    os.environ["APPDATA"] = os.environ["XDG_DATA_HOME"] = base
    lang = i18n.LANG
    try:
        os.makedirs(os.path.join(paths.user_dir(), ".codex"))
        for each in ("de", "en"):
            i18n.LANG = each
            line = next(l for l in data_info.text().splitlines() if "• .codex" in l)
            assert not PRODUCT.search(line.replace(".codex", "")), (each, line)
    finally:
        i18n.LANG = lang
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_ui_texts_name_no_product(h: H):
    """Every tr() literal in the program and every German translation."""
    from sketch_machine.i18n_de import DE
    found = []
    for path in (ROOT / "sketch_machine").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "tr" and node.args \
                    and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                if PRODUCT.search(node.args[0].value):
                    found.append(f"{path.name}:{node.lineno} {node.args[0].value[:60]}")
    found += [f"i18n_de: {v[:60]}" for v in _hits(list(DE) + list(DE.values()))]
    assert not found, "\n".join(found)


def test_introduction_pictures_name_no_product(h: H):
    """The texts of the introduction in pictures (Help → Introduction, sketch_machine/intro.py reads
    docs/handbook/pictures.json, written by packaging/handbook_images.py)."""
    import json
    data = json.loads((ROOT / "docs" / "handbook" / "pictures.json").read_text(encoding="utf-8"))
    texts = [t for p in data.values() for t in [p.get("title"), p.get("summary"), *p.get("steps", []),
                                                *(text for _n, text in p.get("legend", []))]]
    assert not _hits(texts), _hits(texts)


def test_manual_and_preferences_name_no_product(h: H):
    from sketch_machine import manual, manual_en, prefs
    pages = [html for _t, html in manual.TABS + manual_en.TABS]
    assert not _hits(pages), _hits(pages)
    texts = [x for p in prefs.PREFS for x in (p.label, p.tip)] if hasattr(prefs, "PREFS") else []
    assert not _hits(texts), _hits(texts)
