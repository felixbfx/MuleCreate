"""Szenendatei (Umbau-Plan Schritt 7): Zahlenblöcke statt Text.

Eine Szene ist ein Baum aus Wörterbüchern und Listen (Scene.to_dict) – Namen, Verweise, Einstellungen – und an seinen
Blättern Zahlenfelder (Punkte, Breiten, Netze) und Bilder. Die Binärdatei schreibt den Baum als JSON-Kopf und jedes
Feld als Block dahinter, so wie es im Speicher steht (float64: nach dem Laden bit-genau dieselben Zahlen, nichts
rechnet deshalb neu). Die Textfassung (.mulea) ist derselbe Baum mit den Zahlen als Listen – zum Lesen, Vergleichen
und Wiedereinlesen (wie .usdc und .usda).

Aufbau der Binärdatei:
    MAGIC (8 Bytes) | Länge des Kopfs (uint64, little endian) | Kopf (JSON, UTF-8) | Nullen bis zur 8er-Grenze | Blöcke
Im Kopf steht an der Stelle eines Felds {"@a": [Anfang, Datentyp, [Form]]}, an der Stelle von Bytes (Bilder der
Notiztafeln) {"@b": [Anfang, Länge]}. Anfang zählt ab dem ersten Block; jeder Block beginnt an einer 8er-Grenze.

Ältere Szenen (reiner JSON-Text, Versionen bis 5) liest load() weiter.
"""
import base64
import json
import os
import threading

import numpy as np

MAGIC = b"MULEBIN1"
_RESERVED = ("@a", "@b", "@d")  # Schlüssel im Kopf: Feld, Bytes, eingepacktes Wörterbuch


def _tmp(path):
    """Name der Datei, in die zuerst geschrieben wird – je Vorgang und Faden ein eigener."""
    return f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"


def _replace(tmp, path):
    try:
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)  # (Ziel gesperrt: keinen Rest liegen lassen)
        except OSError:
            pass
        raise
TEXT_EXT = (".mulea", ".json")  # mit dieser Endung schreibt Scene.save die Textfassung


def is_binary(path):
    try:
        with open(path, "rb") as f:
            return f.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


class Packed:
    """Gepackte Szene: Kopf (JSON, Bytes) und die Blöcke dahinter (Felder und Bytes, noch nicht kopiert)."""
    __slots__ = ("head", "blocks")

    def __init__(self, head, blocks):
        self.head, self.blocks = head, blocks

    def digest(self):
        import hashlib
        h = hashlib.sha1(self.head)
        for b in self.blocks:
            h.update(b)
        return h.hexdigest()


def _buffer(a):
    return a.tobytes() if a.ndim == 0 or not a.size else memoryview(a).cast("B")


def pack(doc):
    """Baum mit Feldern -> Packed. Dasselbe Feld (dasselbe Objekt) steht nur einmal. Läuft im Hauptfaden: Danach hängt
    nichts mehr an veränderlichen Teilen der Szene – nur an Feldern, und die werden nie an Ort und Stelle geändert."""
    blocks, seen = [], {}
    at = [0]

    def block(data, size):
        off = at[0]
        blocks.append(data)
        pad = (-size) % 8
        if pad:
            blocks.append(b"\0" * pad)
        at[0] += size + pad
        return off

    def walk(v):
        t = type(v)
        if t is dict:
            out = {str(k): walk(x) for k, x in v.items()}
            # (ein Wörterbuch der Szene, das zufällig genau wie ein Verweis aussieht: einpacken)
            return {"@d": out} if len(out) == 1 and next(iter(out)) in _RESERVED else out
        if t is list or t is tuple:
            return [walk(x) for x in v]
        if t is np.ndarray:
            hit = seen.get(id(v))
            if hit is None:
                if v.dtype == object:
                    return walk(v.tolist())
                a = np.ascontiguousarray(v)
                if a.dtype.byteorder == ">":
                    a = a.astype(a.dtype.newbyteorder("<"))
                hit = seen[id(v)] = (v, {"@a": [block(_buffer(a), a.nbytes), a.dtype.str, list(a.shape)]})
            return hit[1]
        if t is bytes or t is bytearray:
            return {"@b": [block(bytes(v), len(v)), len(v)]}
        if isinstance(v, np.generic):
            return v.item()
        return v

    head = json.dumps(walk(doc), separators=(",", ":")).encode("utf-8")
    return Packed(head, blocks)


def write_packed(path, packed):
    """Gepackte Szene schreiben – erst daneben, dann umbenennen: nie eine halb geschriebene Datei."""
    head = packed.head
    tmp = _tmp(path)
    try:
        with open(tmp, "wb") as f:
            f.write(MAGIC)
            f.write(len(head).to_bytes(8, "little"))
            f.write(head)
            f.write(b"\0" * ((-(len(MAGIC) + 8 + len(head))) % 8))
            for b in packed.blocks:
                f.write(b)
    except OSError:
        try:
            os.remove(tmp)  # (Platte voll: keinen Rest liegen lassen)
        except OSError:
            pass
        raise
    _replace(tmp, path)


def write_binary(path, doc):
    write_packed(path, pack(doc))


def read_binary(path):
    with open(path, "rb") as f:
        buf = f.read()
    if buf[:len(MAGIC)] != MAGIC:
        raise ValueError("keine binäre Mule-Szene")
    n = int.from_bytes(buf[len(MAGIC):len(MAGIC) + 8], "little")
    start = len(MAGIC) + 8
    head = json.loads(buf[start:start + n].decode("utf-8"))
    base = start + n
    base += (-base) % 8

    def walk(v):
        t = type(v)
        if t is dict:
            if len(v) == 1:
                if "@a" in v:
                    off, dtype, shape = v["@a"]
                    count = int(np.prod(shape)) if shape else 1
                    return np.frombuffer(buf, dtype=np.dtype(dtype), count=count, offset=base + off).reshape(shape)
                if "@b" in v:
                    off, size = v["@b"]
                    return buf[base + off:base + off + size]
                if "@d" in v:
                    return {k: walk(x) for k, x in v["@d"].items()}
            return {k: walk(x) for k, x in v.items()}
        if t is list:
            return [walk(x) for x in v]
        return v

    return walk(head)


def _plain(v):
    """Felder und Bytes für die Textfassung (json.dumps default=)."""
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, (bytes, bytearray)):
        return base64.b64encode(bytes(v)).decode("ascii")
    raise TypeError(type(v).__name__)


def to_text(doc, indent=1):
    return json.dumps(doc, indent=indent, default=_plain)


def write_text(path, doc, indent=1):
    text = to_text(doc, indent)
    tmp = _tmp(path)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    _replace(tmp, path)


def write(path, doc, text=None):
    """Szene schreiben: Textfassung bei Endung .mulea/.json (oder text=True), sonst binär."""
    if text is None:
        text = path.lower().endswith(TEXT_EXT)
    (write_text if text else write_binary)(path, doc)


def read(path):
    """Szenendatei lesen -> Baum. Binär, Textfassung oder ältere JSON-Szene."""
    if is_binary(path):
        return read_binary(path)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Writer:
    """Schreiben im Hintergrund: Gepackt wird im Hauptfaden (pack), das Prüfen auf Gleichheit und das Schreiben läuft
    in einem eigenen Faden. Aufträge laufen nacheinander; wait() wartet auf alle (Beenden, Tests)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._threads = []
        self.errors = []  # [Fehler] – der Aufrufer holt sie ab (take_errors)

    def submit(self, job):
        """job() läuft im Hintergrund; ein Fehler landet in errors."""
        def run():
            try:
                with self._lock:
                    job()
            except Exception as exc:  # (Platte voll, Ziel gesperrt …)
                self.errors.append(exc)

        t = threading.Thread(target=run, name="mule-save", daemon=False)
        self._threads = [x for x in self._threads if x.is_alive()] + [t]
        t.start()
        return t

    def busy(self):
        return any(t.is_alive() for t in self._threads)

    def wait(self):
        for t in list(self._threads):
            t.join()
        self._threads = []

    def take_errors(self):
        out, self.errors = self.errors, []
        return out


WRITER = Writer()
