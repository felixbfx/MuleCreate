"""One name for Mule's preferences, as in Blender and Houdini: "Preferences" (German "Einstellungen") – in the menu,
the window title and every text that means them; "Settings" stays only for other things (a camera's, Claude Code's,
OBS's)."""
import pathlib
import re

LEVEL = "core"
ROOT = pathlib.Path(__file__).resolve().parent.parent
MEANT = ('"&Settings…"', '"Settings"', '"Settings are stored in:"', '"Settings: {0}"', '"Delete settings …"',
         '"Delete settings"', "the settings with")


def test_preferences_not_settings(h=None):
    found = []
    for path in sorted((ROOT / "sketch_machine").rglob("*.py")):
        if path.name == "i18n_de.py" or "legacy_1_6" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for m in MEANT:
            if m in text:
                found.append(f"{path.name}: {m}")
        if re.search(r"Where Mule keeps data, settings", text):
            found.append(f"{path.name}: manual line about the data folder")
    assert not found, found
    from sketch_machine import i18n_de
    for en in ("&Preferences…", "Preferences", "Preferences are stored in:", "Preferences: {0}"):
        assert i18n_de.DE.get(en, "").replace("&", "").startswith("Einstellungen"), en
