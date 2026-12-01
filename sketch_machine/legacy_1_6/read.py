"""(Nicht eingefroren.) Der Eingang des Lesers: Datei der Fassungen 1–6 -> Szene des alten Modells, so wie das alte
Programm sie nach dem Öffnen, dem Übersetzen in Objekt-Inseln und dem Sichern und Wiederöffnen hielt.

Das ist der Weg, den tools/szene_umwandeln.py bis v0.99.304 außerhalb des Programms ging (Stand etappe-2-prototyp-7
öffnen, in Inseln übersetzen, als Fassung 6 sichern) und den kern/aus_alt.aus_datei danach mit dem Leser der Fassung 6
fortsetzte – hier in einem Zug und im Speicher. Gemessen an allen Testszenen und Felix' Dateien: derselbe Kern wie über
die zwei Sprünge (Bericht 7_alte_dateien.md).
"""
import itertools
import os

import numpy as np

from . import inseln, network, scene as scene_mod
from .scene import Scene

VERSIONS = (1, 2, 3, 4, 5, 6)


def _ids_der_lines(data):
    """Bis Fassung 4 trug eine Linie keine Kennung (der eingefrorene Stand – und main – brach dort mit KeyError 'id'
    ab). Die Kennungen braucht nur der Verweis einer Fläche auf ihre Linien; den gibt es erst ab Fassung 5. Jede Linie
    ohne Kennung bekommt eine, die in der Datei frei ist."""
    belegt = [o["id"] for key in ("planes", "strokes", "surfaces", "meshes", "nulls", "notes")
              for o in data.get(key) or () if isinstance(o.get("id"), int)]
    free = itertools.count(max(belegt, default=0) + 1)
    for s in data.get("strokes") or ():
        for c in s.get("curves") or ():
            if "id" not in c:
                c["id"] = next(free)


def _counter_from_front():
    """Kennungen und Punkt-IDs zählt das alte Modell in Modul-Zählern. Jedes Lesen beginnt bei 1: Dieselbe Datei gibt
    dieselben Kennungen, gleich wie oft vorher gelesen wurde (wie beim Öffnen in einem frischen Programm)."""
    scene_mod._ids = itertools.count(1)
    network._ids = itertools.count(1)


class _WithoutAbgleich(Scene):
    """Lesen einer Fassung 6 ohne den Abgleich der Flächen am Ende von Scene.from_dict: Das ist der Leser, für den
    kern/aus_alt.py gebaut und gemessen ist (Scene.lies des Programms bis 1f87162). Ein weiterer Abgleich verschiebt
    auf einer schwingenden Fläche (netz_multi_v004, net_close_lines) die Bindungen der Linien – weiter weg von dem,
    was das alte Mule zeigte (Bericht 7_alte_dateien.md)."""

    def sync_lofts(self, *args, **kwargs):
        return None

    def drop_pending(self):
        return []  # (ohne Abgleich hat keine Fläche ihr Gitter: nichts verwerfen – aus_alt rechnet nicht mit dem Gitter)


def _abgleich(scene):
    """Was das Fenster des alten Programms nach jeder Änderung tat (Viewport._changed)."""
    scene.sync_lofts()
    scene.assign_owners()
    if inseln.settle(scene) is not None:
        scene.sync_lofts()
    network.sync(scene)


def _shape(s):
    """Die gezeigte Form einer Fläche des alten Modells (in der Welt): Kurvenfläche und Loft ihr Gitter (r, m, 3),
    Füllfläche ihr Netz (Punkte, Dreiecke, uv) – oder None (keine zu haben)."""
    try:
        if type(s).__name__ in ("PatchSurface", "LoftSurface"):
            g = np.array(s.grid(), float)
            return g if g.ndim == 3 and g.shape[0] >= 2 and g.shape[1] >= 2 and np.isfinite(g).all() else None
        if getattr(s, "kind", None) == "fill":
            mesh = s.netmesh if s.netmesh is not None and s.rest is not None else s.fill_mesh()
            if mesh is None or not len(mesh[0]):
                return None
            verts = np.array(mesh[0], float)
            uv = np.array(mesh[2], float) if len(mesh) > 2 and mesh[2] is not None else np.zeros((len(verts), 2))
            return verts, np.array(mesh[1], np.int32), uv
    except Exception:  # (das alte Modell kann die Form nicht geben)
        return None
    return None


def read(data, path):
    """Baum einer Datei der Fassungen 1–6 (scenefile.read) -> Szene des alten Modells. data wird verändert."""
    version = data.get("version", 1)
    if data.get("format") != scene_mod.FILE_FORMAT or version not in VERSIONS:
        raise ValueError(scene_mod.tr("Keine Mule-Szene."))
    if version < 5:
        _ids_der_lines(data)
    basis = os.path.dirname(os.path.abspath(path))
    # 1. Öffnen wie das alte Programm (Scene.load) und in Objekt-Inseln übersetzen (tools/szene_umwandeln.py)
    _counter_from_front()
    scene = Scene.from_dict(data, basis)
    scene.asset_dir = Scene.assets_dir_for(os.path.abspath(path))
    scene.assign_owners()
    _abgleich(scene)
    shown = {s.id: _shape(s) for s in scene.surfaces}  # was das alte Programm nach dem Öffnen zeigte (main)
    inseln.translate(scene)
    scene.islands_pending = False
    _abgleich(scene)
    _abgleich(scene)
    # 2. Sichern und wieder öffnen (im Speicher): Danach steht genau das da, was eine Datei der Fassung 6 trägt –
    # was nur das laufende Programm wusste (Zwischenstände des Abgleichs), ist weg. Darauf baut kern/aus_alt.
    tree = scene.to_dict(basis, raw=True)
    before = scene
    _counter_from_front()
    scene = _WithoutAbgleich.from_dict(tree, basis)
    scene.__class__ = Scene  # (gelesen ist gelesen: von hier an die gewöhnliche Szene des alten Modells)
    # Die Form jeder Fläche, wie das alte Programm sie nach dem Öffnen zeigte – vor dem Übersetzen in Inseln und vor
    # dem Sichern. kern/aus_alt braucht sie für eine Fläche, die mit ihrer Form kommt (Rand in einem anderen Objekt,
    # ohne Objekt): Nach dem Übersetzen rechnet das alte Modell eine solche Fläche anders (ihre Linien liegen jetzt
    # in einer anderen Insel), nach dem Lesen ohne Abgleich steht nur das Ungeformte da (oder nichts, wenn die Datei
    # das Gitter nicht trägt). Gezeigt hat Mule bis v0.99.304 diese. (Gleiche Reihenfolge der Flächen: to_dict
    # schreibt und from_dict liest sie der Reihe nach; das Übersetzen behält die Flächen und ihre Kennungen.)
    scene.shown = {}
    if [s.name for s in scene.surfaces] == [s.name for s in before.surfaces]:
        for new, old in zip(scene.surfaces, before.surfaces):
            if shown.get(old.id) is not None:
                scene.shown[new.id] = shown[old.id]
    scene.asset_dir = Scene.assets_dir_for(os.path.abspath(path))
    network.fresh_ids(network.net_curves(scene))
    network.sync(scene)
    scene.assign_owners()
    return scene
