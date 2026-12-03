"""Hint at a newer Mule (updates.py): versions, the daily look, the button, skipping – never with the real internet."""
import json
import time

from PySide6.QtWidgets import QMessageBox

from sketch_machine import menus, prefs, updates
from tests.harness import H


def _wait(h, until, seconds=3.0):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        h.pump(0.05)


def _clean(h):
    store = prefs.settings()
    for key in (updates.LAST_KEY, updates.LAST_KEY + "_found", updates.SKIP_KEY):
        store.remove(key)
    h.w.update_button = None
    h.w.menuBar().setCornerWidget(None)


def test_versions_are_compared_as_numbers(h: H):
    assert updates.newer("v0.99.1000", "v0.99.313") and updates.newer("v1.0.0", "v0.99.313")
    assert not updates.newer("v0.99.313", "v0.99.313") and not updates.newer("v0.99.99", "v0.99.313")
    for odd in (None, "", "–", "latest", "v1.2", "v1.2.3; rm", "v9.9.9\n<b>"):
        assert not updates.newer(odd, "v0.99.313"), odd
        assert not updates.newer("v0.99.400", odd), odd
    assert updates.numbers(menus.version()), "Mule knows its own version"


def test_answer_of_github_is_only_data(h: H):
    body = "Downloads\n**Changes**\n\n- <b>**Points**</b> [here](https://evil.example/x)\n" + "line\n" * 1000
    text = updates.changes(body)
    assert text.startswith("- Points here") and "evil" not in text and len(text) <= updates.TEXT + 5
    real = updates.urllib.request.urlopen

    class Answer:
        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self, most):
            return self.data[:most]

    try:
        asked = []

        def fake(request, timeout):
            asked.append(request)
            return Answer(json.dumps({"tag_name": "v0.99.999", "body": body, "html_url": "https://evil.example"}).encode())

        updates.urllib.request.urlopen = fake
        assert updates.latest()[0] == "v0.99.999"
        assert asked[0].full_url == updates.API and set(asked[0].headers.values()) == {"Mule", "application/vnd.github+json"}
        updates.urllib.request.urlopen = lambda request, timeout: Answer(b'{"tag_name": "../../x"}')
        try:
            updates.latest()
            raise AssertionError("a tag that is no version is refused")
        except ValueError:
            pass
    finally:
        updates.urllib.request.urlopen = real


def test_daily_look_button_and_skip(h: H):
    real, calls = updates.latest, []
    real_exec = QMessageBox.exec
    try:
        _clean(h)
        updates.latest = lambda: calls.append(1) or ("v0.99.99999", "- new")
        prefs.put("update_look", False)
        updates.at_startup(h.w)
        h.pump(0.5)
        assert not calls, "switched off: no request"
        prefs.reset("update_look")
        updates.at_startup(h.w)
        _wait(h, lambda: h.w.update_button is not None)
        assert len(calls) == 1 and h.w.update_button.text().endswith("v0.99.99999")
        h.w.update_button = None
        updates.at_startup(h.w)  # second start on the same day: no request, the hint is still there
        h.pump(0.4)
        assert len(calls) == 1 and h.w.update_button is not None
        QMessageBox.exec = lambda box: next(b for b in box.buttons() if box.buttonRole(b) == QMessageBox.DestructiveRole).click()
        h.w.update_button.click()
        assert not h.w.update_button.isVisible(), "skipped: the hint goes"
        prefs.settings().setValue(updates.LAST_KEY, time.time() - 2 * 86400)
        h.w.update_button = None
        updates.at_startup(h.w)
        h.pump(0.6)
        assert len(calls) == 2 and h.w.update_button is None, "a skipped version is not offered again"
    finally:
        updates.latest, QMessageBox.exec = real, real_exec
        _clean(h)


def test_without_internet_nothing_happens(h: H):
    real = updates.latest
    try:
        _clean(h)

        def offline():
            raise OSError("no internet")

        updates.latest = offline
        updates.at_startup(h.w)
        h.pump(0.6)
        assert h.w.update_button is None
        assert not prefs.settings().value(updates.LAST_KEY), "the next start tries again"
        updates.latest = lambda: (menus.version(), "")
        updates.at_startup(h.w)
        h.pump(0.6)
        assert h.w.update_button is None, "own version: no hint"
    finally:
        updates.latest = real
        _clean(h)
