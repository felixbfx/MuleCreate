"""Eingefrorener Leser der Dateifassungen 1–6 – das alte Szenenmodell, wie es zuletzt alle alten Dateien lesen konnte.

Mule auf dem Kern liest und schreibt das Kern-Format (kern/modell.py, "mule-kern"). Was davor geschrieben wurde –
Fassung 1 bis 5 von Mule bis v0.99.304 (main, Alpha 1.8; JSON, Endungen .mule, .mulea, .sketch.json) und Fassung 6 der
Prototypen der Etappe 2 (binär oder Text) –, liest dieser Ordner. Er ist eine unveränderte Kopie des Programmstands
`etappe-2-prototyp-7` (2b12906): dem letzten, der alle diese Fassungen öffnen, in Objekt-Inseln übersetzen und als
Fassung 6 sichern konnte. Er wurde mit genau diesen Dateien geprüft; Fassung 5 hat sich bis v0.99.304 nicht geändert.

Regeln:
- Die Dateien unter EINGEFROREN werden NIE geändert – auch nicht für Aufräumen, Umbenennen oder Stil. Der Test
  tests/test_alte_fassungen.py prüft jede Datei gegen den Git-Blob des Stands. Wer hier einen Fehler findet, behebt ihn
  in lesen.py (vor oder nach dem eingefrorenen Lesen), nie im eingefrorenen Code.
- Nicht eingefroren sind nur: dieses __init__.py, i18n.py (Meldungen in der Sprache des Programms) und lesen.py (der
  Eingang: lies). Der einzige Verwender ist kern/aus_alt.py. Kein anderes Modul des Programms importiert von hier.
- Der Ordner hängt an nichts Lebendem außer i18n.tr – das lebende Programm kann sich ändern, ohne dass sich das Lesen
  alter Dateien ändert. Das Bearbeiten im alten Modell (Gizmo, Kopieren, Instanzen) ist nicht dabei; die Verweise auf
  generators, instances, arrays, convert und clipboard im eingefrorenen Code liegen auf Wegen, die das Lesen nie geht.
- Er fällt weg, wenn keine Datei vor dem Kern-Format mehr gelesen werden muss (Entscheidung Felix).
"""

SNAPSHOT = "etappe-2-prototyp-7"  # (Commit 2b12906)

# Datei -> Git-Blob im Stand (git rev-parse etappe-2-prototyp-7:sketch_machine/<Datei>)
FROZEN = {
    "cage.py": "08015a922aada11190f901ee0b0c3abcd7bd23d3",
    "components.py": "19729182f055f99c014c33a05de0b0d75c48fb9a",
    "counters.py": "0921b4bf6d1228dd8eafcec74d6f6991fea7984a",
    "extrude.py": "e208bb565a220c03a8da6253a465eaa8e4a27bf6",
    "extruding.py": "ebcdb755860680aa9ef0c03036b2af66513b9823",
    "fill.py": "d5ad763fefe2380086f7abe9dcadcbab2bc91cbf",
    "geometry.py": "6e7e2d79c966bd007c7394ba1528dee3095b2f8a",
    "inseln.py": "f216ffedd05825443a60ca5e82264001d1ccac87",
    "light.py": "8c9c82ebde80b2188c4e1769f7d78900c2817898",
    "loft.py": "6047c2a6a92591540f50d28e452577688d57cedb",
    "lru.py": "c358d6db8543eba5598640710b22a03f2f8dedcd",
    "netfill.py": "ffe30ddcc05263d5b3a8e966a63f77bf097fb463",
    "netsurf.py": "39422804762b0fcffcb7a30ba98099eb0f56cce2",
    "network.py": "3fd4896fd0f1cf11ef7609f28a7f01f34d4d8d29",
    "notes.py": "6003a896afd78459b9f2201667daeeaa3f08863b",
    "patch.py": "132f3bb632268e0f1ebe5676c79feab4a0600c52",
    "patchnet.py": "e7cb31b238974cf51162de3a87e5f78c2b58482f",
    "scene.py": "4a1656dde13688996a40bdbbd3650899aff1d3d2",
    "scene_surfaces.py": "9d621f7a4c0abcdc6e7b2df4a983b2a3afaba0ba",
    "scenefile.py": "668e5c2bab4434d7058e46d071466517e4da5a41",
    "timing.py": "372e520bd719afa9c576d44b07f76b180279d8ac",
    "video.py": "6aea37620b1094d4bab9776a7a7b6ec9da80c3a7",
}
