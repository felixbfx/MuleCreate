"""Who may talk to the local MCP servers (Mule and Houdini): AI clients yes, web pages no. Real requests over HTTP."""
import http.client
import importlib.util
import json
import os
import sys
import threading
import types
from http.server import ThreadingHTTPServer

from sketch_machine import mcp_server

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JSON = {"Content-Type": "application/json"}


def _houdini():
    spec = importlib.util.spec_from_file_location(
        "sm_houdini_mcp", os.path.join(ROOT, "houdini_mcp", "scripts", "python", "sm_houdini_mcp.py"))
    mod = importlib.util.module_from_spec(spec)
    had = sys.modules.get("hou")
    sys.modules["hou"] = types.ModuleType("hou")  # Houdini is only needed once a tool runs
    try:
        spec.loader.exec_module(mod)
    finally:
        if had is None:
            del sys.modules["hou"]
        else:
            sys.modules["hou"] = had
    return mod


class _Mcp:
    def __init__(self):
        self.ran = 0

    def handle(self, m):
        self.ran += 1
        return {"jsonrpc": "2.0", "id": m.get("id"), "result": {}}


def _ask(mod, headers, method="POST"):
    """(status, did the server carry it out)"""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), mod._Handler)
    httpd.daemon_threads = True
    httpd.mcp = _Mcp()
    threading.Thread(target=httpd.serve_forever, args=(0.02,), daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
        c.request(method, "/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call"}), headers)
        status = c.getresponse().status
        c.close()
        return status, httpd.mcp.ran
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_ai_clients_get_through(h):
    for mod in (mcp_server, _houdini()):
        for extra in ({}, {"Content-Type": "application/json; charset=utf-8"}, {"Host": "localhost:8770"},
                      {"Host": "[::1]:8770"}, {"Origin": "vscode-file://vscode-app"},
                      {"Origin": "http://localhost:6274"}, {"Origin": "http://tauri.localhost"}):
            assert _ask(mod, {**JSON, **extra}) == (200, 1), (mod.__name__, extra)


def test_web_pages_are_refused(h):
    for mod in (mcp_server, _houdini()):
        for extra in ({"Origin": "https://example.com"}, {"Origin": "null"}, {"Origin": ""},
                      {"Origin": "http://localhost.example.com"}, {"Origin": "http://127.0.0.1.example.com:8770"},
                      {"Origin": "http://localhost@example.com"}, {"Origin": "chrome-extension://abc"},
                      {"Origin": "http://[broken"},
                      {"Host": "example.com:8770"}, {"Host": "127.0.0.1.example.com"}):
            assert _ask(mod, {**JSON, **extra}) == (403, 0), (mod.__name__, extra)


def test_a_page_cannot_send_without_asking_first(h):
    for mod in (mcp_server, _houdini()):
        for kind in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x",
                     "text/plain; application/json"):
            assert _ask(mod, {"Content-Type": kind}) == (415, 0), (mod.__name__, kind)
        assert _ask(mod, {}) == (415, 0)
        status, ran = _ask(mod, {"Origin": "https://example.com", "Access-Control-Request-Method": "POST"}, "OPTIONS")
        assert status >= 400 and ran == 0  # the question is never answered with a permission


def test_houdini_keeps_the_answer_of_a_long_call(h):
    """A call over the time limit says so and keeps running; the tool wait gets its answer, once."""
    import threading
    mod = _houdini()
    mod.TIMEOUT = 0.05
    box, done = {}, threading.Event()
    for _twice in range(2):
        try:
            mod._answer(box, done)
            raise AssertionError("not finished yet")
        except TimeoutError as exc:
            assert "wait" in str(exc)
    box["result"] = ("built", False)
    done.set()
    assert mod._wait_late() == ("built", False)
    assert "nothing is running" in mod._wait_late()[0][0]["text"]
