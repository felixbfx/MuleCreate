"""UI language: tr("English text") returns the German translation in German, otherwise the text itself.

English is the source language of the code; the German texts live in i18n_de.py (DE = {English: German}). Texts
that still arrive in German (the frozen reader legacy_1_6 calls tr with its German sources) are found the other way
round and shown in English.

The language is fixed at startup (setting "language", View → Language, takes effect after restart); constants
at module level also use tr(). MULE_LANG overrides the setting (tests, recordings). Internal names, file format and
the artist's notes stay untranslated.
"""
import os

from . import prefs
from .i18n_de import DE

LANGUAGES = prefs.BY_KEY["language"].choices
_DEFAULT = prefs.default("language")  # first start (no saved setting) opens in English; Preferences → Interface


def _load():
    lang = os.environ.get("MULE_LANG") or prefs.get("language")
    return lang if lang in dict(LANGUAGES) else _DEFAULT


LANG = _load()


def saved_language():
    """The language chosen for the next start."""
    return prefs.get("language")


def set_language(lang):
    """Remembers the language for the next start."""
    prefs.put("language", lang)


EN = {de: en for en, de in DE.items()}  # German -> English (German sources of the frozen reader)


def tr(text):
    if LANG == "de":
        return DE.get(text, text)
    return EN.get(text, text)


def artist_language():
    """Language in which the AI talks to the artist."""
    return "English" if LANG == "en" else "German"
