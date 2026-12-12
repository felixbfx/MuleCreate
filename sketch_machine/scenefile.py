"""Scene file (rebuild plan step 7): blocks of numbers instead of text.

A scene is a tree of dictionaries and lists (Scene.to_dict) - names, references, settings - and, at its leaves,
number fields (points, widths, nets) and images. The binary file writes the tree as a JSON header and each field
as a block behind it, just as it stands in memory (float64: after loading, bit-for-bit the same numbers, so
nothing recomputes). The text version (.mulea) is the same tree with the numbers as lists - for reading, comparing
and reading back in (like .usdc and .usda).

Layout of the binary file:
    MAGIC (8 bytes) | length of the header (uint64, little endian) | header (JSON, UTF-8) | zeros up to the 8-byte boundary | blocks
In the header, a field stands as {"@a": [start, dtype, [shape]]}, bytes (images of the note boards) as
{"@b": [start, length]}. Start counts from the first block; each block begins on an 8-byte boundary.
In the text version, bytes stand as {"@b64": "..."} (base64) - so they come back as bytes when read.

This file writes and reads the container; what stands in the tree is read by core/model.from_tree (core format) or by the
frozen reader sketch_machine/legacy_1_6 (versions 1-6, with its own frozen scenefile).
"""
import base64
import json
import os
import threading

import numpy as np

MAGIC = b"MULEBIN1"
_RESERVED = ("@a", "@b", "@d")  # keys in the header: field, bytes, packed dictionary


def _tmp(path):
    """name of the file that is written to first - a separate one per operation and strand."""
    return f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"


def _replace(tmp, path):
    try:
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)  # (target locked: leave no remainder behind)
        except OSError:
            pass
        raise
TEXT_EXT = (".mulea", ".json")  # Scene.save writes the text version with this extension


def is_binary(path):
    try:
        with open(path, "rb") as f:
            return f.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


class Packed:
    """Packed scene: header (JSON, bytes) and the blocks behind it (fields and bytes, not yet copied)."""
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
    """Tree with fields -> Packed. The same field (the same object) stands only once. The fields are not copied:
        they are never changed in place (core blocks) - so packing may run in the background."""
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
            # (a dictionary of the scene that happens to look exactly like a reference: pack it)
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
    """Write a packed scene - first beside it, then rename: never a half-written file."""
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
            os.remove(tmp)  # (disk full: leave no remainder behind)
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
        raise ValueError("not a binary Mule scene")
    return from_bytes(buf)


def read_head(path):
    """Only the tree of a scene file, without its blocks (point tables, pictures stay unread: their places are left as
    {"@a": …}/{"@b": …}) – names, kinds and settings such as mesh paths, fast even for big scenes."""
    if not is_binary(path):
        return read(path)
    with open(path, "rb") as f:
        f.seek(len(MAGIC))
        n = int.from_bytes(f.read(8), "little")
        return json.loads(f.read(n).decode("utf-8"))


def as_bytes(doc):
    """Tree with fields -> bytes in block format (like a binary file; for the system clipboard)."""
    packed = pack(doc)
    head = packed.head
    pad = b"\0" * ((-(len(MAGIC) + 8 + len(head))) % 8)
    return b"".join([MAGIC, len(head).to_bytes(8, "little"), head, pad, *(bytes(b) for b in packed.blocks)])


def from_bytes(buf):
    """Bytes in block format -> tree (fields read directly from buf)."""
    if buf[:len(MAGIC)] != MAGIC:
        raise ValueError("not binary Mule data")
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
    """Fields and bytes for the text version (json.dumps default=)."""
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, (bytes, bytearray)):
        return {"@b64": base64.b64encode(bytes(v)).decode("ascii")}
    raise TypeError(type(v).__name__)


def _from_text(d):
    """Counterpart of _plain when reading the text version (json.load object_hook): {"@b64": ...} -> bytes."""
    if len(d) == 1 and "@b64" in d:
        return base64.b64decode(d["@b64"])
    return d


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
    """Write a scene: text version for the extension .mulea/.json (or text=True), otherwise binary."""
    if text is None:
        text = path.lower().endswith(TEXT_EXT)
    (write_text if text else write_binary)(path, doc)


def read(path):
    """Read a scene file -> tree. Binary or text version."""
    if is_binary(path):
        return read_binary(path)
    with open(path, encoding="utf-8") as f:
        return json.load(f, object_hook=_from_text)


class Writer:
    """Writing in the background (backup: tree, packing, checking for equality and writing from an immutable
        copy of the scene) in a strand of its own. Jobs run one after another; wait() waits for all (quit, tests)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._threads = []
        self.errors = []  # [errors] - the caller picks them up (take_errors)

    def submit(self, job):
        """job() runs in the background; an error ends up in errors."""
        def run():
            try:
                with self._lock:
                    job()
            except Exception as exc:  # (disk full, target locked ...)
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
