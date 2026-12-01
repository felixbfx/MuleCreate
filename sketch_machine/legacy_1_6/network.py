"""Curve net (F3, trial run): points with their own identity that lines share.

Every knot of a line (ends, corners, inserted points; see components.knots) refers to a net point
(Curve.pids = {knot index: point ID}). What is connected is what has the same point ID – not what happens to lie at the
same place. The position stays in the lines; all references of a point lie at the same place.

Objekt-Inseln (Umbau-Plan Schritt 4, ISLANDS): Ein Punkt gehört genau einem Linienobjekt. Verbunden wird nur
innerhalb eines Objekts – wer zwei Objekte verbinden will, legt sie zusammen. Der Abgleich setzt das an dieser einen
Stelle durch, für jedes Werkzeug: Ein Knoten ohne ID übernimmt nur einen Punkt des EIGENEN Objekts an derselben Stelle,
und teilen sich danach doch Linien verschiedener Objekte einen Punkt (ein Werkzeug hat verbunden, eine Linie ist in ein
anderes Objekt gezogen), bekommt jedes Objekt seinen eigenen – an derselben Stelle, unverbunden.

Wann Punkte entstehen:
  - Linien ohne IDs (alte Dateien, frisch gezeichnete oder von Operationen erzeugte Linien) bekommen sie beim
    nächsten Abgleich: ein Knoten genau auf einem vorhandenen Punkt (Einrasten, Teilen, Füll-Ergänzungen) teilt
    dessen ID, sonst entsteht ein neuer Punkt. Das ist die Übernahme alter Dateien – sie verhalten sich wie bisher.
  - Linien mit IDs behalten sie. Liegen zwei Punkte zufällig übereinander (z. B. eingefügte Kopie), bleiben sie
    getrennt, bis Fuse sie verbindet.
  - Entfernen sich Verweise eines Punkts voneinander (eine Operation hat nur eine Linie bewegt), wird der Punkt an
    dieser Stelle getrennt: die größte Gruppe behält die ID.
"""
import itertools

import numpy as np

from . import components, counters

TOL = components.WELD_TOL
ISLANDS = True  # Verbindungen nur innerhalb eines Linienobjekts (siehe oben)
DRIFT_REL = 1e-5  # so wenig (Anteil der Szenengröße) dürfen Verweise eines Punkts auseinanderliegen: Rechenrauschen
_CELL = 4 * TOL
_NEIGHBOURS = [(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1)]
_ids = itertools.count(1)


def new_pid():
    return next(_ids)


def _cell(p):
    return tuple(int(c) for c in np.floor(np.asarray(p) / _CELL))


def net_curves(scene):
    """Lines that belong to the net (not painting: it has no points)."""
    return [c for st in scene.strokes for c in st.curves if not c.paint and len(c.points) >= 2]


def _remap(c, ks):
    """Transfer stored IDs to the current knots (after inserting, splitting, resampling …): same index
    (at the same place, as far as known), otherwise an old knot at the same place; the rest get new points."""
    old, old_pos = c.pids or {}, getattr(c, "_pid_pos", None) or {}
    pts, n = c.points, len(c.points)
    out, used = {}, set()
    for k in ks:
        pid = None
        if k in old and (k not in old_pos or np.linalg.norm(old_pos[k] - pts[k]) < TOL):
            pid = old[k]
        else:
            for j, q in old_pos.items():
                if j in old and old[j] not in used and np.linalg.norm(q - pts[k]) < TOL:
                    pid = old[j]
                    break
        if pid is not None and pid not in used:
            out[k] = pid
            used.add(pid)
    if components.is_closed(pts) and 0 in out:  # seam: start and end are the same point
        out[n - 1] = out[0]
    return out


# counter: rises on every assignment of points/knots/pids/paint of a line and on every new line (Curve.__setattr__).
# sync asks hundreds of times per frame (every surface on sync) – without change the counter plus the lists
# of the strokes suffice, instead of rebuilding the key over all lines.
EPOCH = [0]
NET_FIELDS = frozenset(("points", "knots", "pids", "paint"))


def _fast_key(scene):
    lists = [st.curves for st in scene.strokes]
    return EPOCH[0], scene.strokes, len(scene.strokes), lists, [len(cl) for cl in lists]


def _fast_hit(scene):
    fast = getattr(scene, "_net_fast", None)
    if fast is None or fast[1] is not getattr(scene, "_net_sync", None):
        return False
    (epoch, strokes, n, lists, lens), _ = fast
    if epoch != EPOCH[0] or strokes is not scene.strokes or n != len(strokes) or len(lists) != n:
        return False
    # hold on to the lists themselves (not their id): a new list at an old address would otherwise go unnoticed
    return all(st.curves is cl and len(cl) == k for st, cl, k in zip(strokes, lists, lens))


PER_OBJECT = True  # Abgleich je Linienobjekt: nur Objekte, an denen sich etwas geändert hat (Umbau-Plan Schritt 4d)
VERIFY_OBJECTS = False  # Tests: nach jedem Abgleich je Objekt den vollen Abgleich nachlaufen lassen – er darf nichts ändern
FULL_SHARE = 0.6  # ab diesem Anteil geänderter Linien: gleich alles (der Abgleich je Objekt spart dann nichts)


def sync(scene):
    """Sync point IDs of all lines (cheap if nothing has changed). Returns statistics (dict).
    Mit Objekt-Inseln teilt ein Linienobjekt nichts mit einem anderen – also wird nur abgeglichen, was sich geändert
    hat (_sync_objects); die Kulisse kostet einen Schlüsselvergleich. Ohne Inseln (ältere Szene vor dem Übersetzen):
    alles auf einmal (_sync_all)."""
    if _fast_hit(scene):
        return scene._net_sync[1]
    islands = ISLANDS and not getattr(scene, "islands_pending", False)
    if islands and PER_OBJECT:
        return _sync_objects(scene)
    scene.__dict__.pop("_net_objs", None)
    return _sync_all(scene, islands)


def _obj_curves(st):
    return [c for c in st.curves if not c.paint and len(c.points) >= 2]


def _obj_key(curves):
    return tuple((id(c), id(c.points), c.knots, id(c.pids)) for c in curves)


def _obj_entry(st, curves):
    """Gemerkter Stand eines abgeglichenen Linienobjekts: [Objekt, Schlüssel, Punkt-IDs, Statistik, Verweise (erst
    bei Bedarf – refs_by_pid), größte Koordinate]."""
    pids = set()
    entries = []
    for c in curves:
        for k, pid in (c.pids or {}).items():
            pids.add(pid)
            entries.append((c, k, None, pid))
    return [st, _obj_key(curves), pids, _stats(entries), None]


def _extent(curves):
    lo = hi = None
    for c in curves:
        a, b = c.points.min(axis=0), c.points.max(axis=0)
        lo, hi = (a, b) if lo is None else (np.minimum(lo, a), np.maximum(hi, b))
    return (lo, hi)


def _sync_full(scene):
    """Alles abgleichen und den Stand je Objekt neu anlegen."""
    stats = _sync_all(scene, True)
    objs = {}
    lo = hi = None
    for st in scene.strokes:
        curves = _obj_curves(st)
        objs[st.id] = _obj_entry(st, curves)
        if curves:
            a, b = _extent(curves)
            lo, hi = (a, b) if lo is None else (np.minimum(lo, a), np.maximum(hi, b))
    scene._net_objs = {"state": scene._net_sync, "objs": objs, "box": (lo, hi)}
    return stats


def _sync_objects(scene):
    table = scene.__dict__.get("_net_objs")
    state = scene.__dict__.get("_net_sync")
    if table is None or table["state"] is not state:
        return _sync_full(scene)
    old = table["objs"]
    lists = {st.id: _obj_curves(st) for st in scene.strokes}
    counters.C["netz_schluessel"] += sum(len(v) for v in lists.values())
    if len(lists) != len(scene.strokes):  # (doppelte Objekt-id: nichts für den schnellen Weg)
        return _sync_full(scene)
    changed = [st for st in scene.strokes
               if (e := old.get(st.id)) is None or e[0] is not st or e[1] != _obj_key(lists[st.id])]
    if not changed and len(old) == len(lists):
        scene._net_fast = (_fast_key(scene), state)
        return state[1]
    n_changed = sum(len(lists[st.id]) for st in changed)
    if n_changed > FULL_SHARE * max(sum(len(v) for v in lists.values()), 1):
        return _sync_full(scene)
    ids = {st.id for st in changed}
    # Trägt eine geänderte Linie einen Punkt, den ein unverändertes Objekt hat (sie ist umgezogen oder eingefügt), muss
    # zwischen den Objekten getrennt werden – das entscheidet der volle Abgleich (wer die meisten Linien am Punkt hat).
    mine = {pid for st in changed for c in lists[st.id] for pid in (c.pids or {}).values()}
    for oid, e in old.items():
        if oid not in ids and oid in lists and not mine.isdisjoint(e[2]):
            return _sync_full(scene)
    curves = [c for st in changed for c in lists[st.id]]
    own = {id(c): n for n, st in enumerate(scene.strokes) if st.id in ids for c in lists[st.id]}
    lo, hi = table["box"]
    if curves:
        a, b = _extent(curves)
        lo, hi = (a, b) if lo is None else (np.minimum(lo, a), np.maximum(hi, b))
    _sync_curves(scene, curves, own, True, None if lo is None else float(np.linalg.norm(hi - lo)))
    objs = {}
    for st in scene.strokes:
        objs[st.id] = _obj_entry(st, lists[st.id]) if st.id in ids else old[st.id]
    stats = {"points": 0, "shared": 0, "free_ends": 0}
    for e in objs.values():
        for k in stats:
            stats[k] += e[3][k]
    scene._net_gen = scene.__dict__.get("_net_gen", 0) + 1
    scene._net_sync = (("objects", scene._net_gen), stats)
    scene._net_objs = {"state": scene._net_sync, "objs": objs, "box": (lo, hi)}
    scene._net_fast = (_fast_key(scene), scene._net_sync)
    if VERIFY_OBJECTS:
        _verify_objects(scene, stats)
    return stats


def _verify_objects(scene, stats):
    """Prüfmodus: Der volle Abgleich über alle Linien darf nach dem Abgleich je Objekt nichts mehr zu tun finden –
    keine Punkt-ID ändert sich, kein Punkt rückt, die Statistik ist dieselbe."""
    mine, objs, fast = scene._net_sync, scene._net_objs, scene._net_fast
    before = [(c, dict(c.pids or {}), c.points) for c in net_curves(scene)]
    full = _sync_all(scene, True, force=True)
    for c, pids, pts in before:
        assert c.pids == pids, f"Abgleich je Objekt: der volle Abgleich vergibt Punkt-IDs anders (Linie {c.id})"
        # (Rechenrauschen darf der zweite Durchgang glätten: Ein Knoten ohne ID, der im ersten Durchgang den Punkt
        # daneben übernommen hat, rückt erst im nächsten exakt auf ihn – wie bisher beim nächsten Abgleich)
        assert c.points is pts or (c.points.shape == pts.shape and float(np.abs(c.points - pts).max()) < TOL),             f"Abgleich je Objekt: Punkte rücken (Linie {c.id})"
    assert full == stats, f"Abgleich je Objekt: Statistik {stats} statt {full}"
    scene._net_sync, scene._net_objs = mine, objs
    scene._net_fast = (_fast_key(scene), mine)


def _sync_all(scene, islands, force=False):
    curves = net_curves(scene)
    # Objekt jeder Linie (Inseln): id(Linie) -> Nummer ihres Linienobjekts in dieser Szene
    # (eine eben geladene ältere Szene wird erst übersetzt – inseln.translate zieht zuerst Linien in ihr Objekt und
    # trennt dann; trennte der Abgleich vorher, verlören Flächen Linien, die sie mitformen)
    own = {id(c): n for n, st in enumerate(scene.strokes) for c in st.curves} if islands else {}
    # … das Objekt gehört in den Schlüssel: Zieht eine Linie in ein anderes Objekt, ohne dass sich die Reihenfolge
    # aller Linien ändert (Strg+G mit den letzten Linien), muss neu getrennt werden (Durchsicht 12.11., F2)
    key = (islands,) + tuple((id(c), own.get(id(c)), id(c.points), c.knots, id(c.pids)) for c in curves)
    counters.C["netz_schluessel"] += len(curves)
    cache = getattr(scene, "_net_sync", None)
    if not force and cache is not None and cache[0] == key:
        scene._net_fast = (_fast_key(scene), cache)
        return cache[1]
    entries = _sync_curves(scene, curves, own, islands, None)
    stats = _stats(entries)
    key = (islands,) + tuple((id(c), own.get(id(c)), id(c.points), c.knots, id(c.pids)) for c in curves)
    scene._net_sync = (key, stats)
    scene._net_fast = (_fast_key(scene), scene._net_sync)  # after the sync (it assigns pids/points itself)
    return stats


def _sync_curves(scene, curves, own, islands, extent):
    """Der Abgleich selbst über curves (alle Netzlinien oder die der geänderten Objekte). own: id(Linie) -> Nummer
    ihres Objekts; extent: Größe der ganzen Szene, wenn curves nur ein Teil ist (Maß für Rechenrauschen)."""
    counters.C["netz_abgleich"] += 1
    counters.C["netz_linien"] += len(curves)
    entries = []  # [curve, k, pos, pid]
    for c in curves:
        ks = components.knots(c)
        pids = c.pids if c.pids is not None and set(c.pids) == set(ks) else _remap(c, ks) if c.pids else {}
        for k in ks:
            entries.append([c, k, c.points[k], pids.get(k)])
    # separated references of a point: at each place a group of its own, the largest keeps the ID. Tiny
    # deviations (numerical noise, e.g. when a surface updates its lines) do not separate: the references are
    # put back onto one place.
    if entries:
        allp = np.array([e[2] for e in entries])
        size = float(np.linalg.norm(np.ptp(allp, axis=0))) if extent is None else extent
        drift = max(DRIFT_REL * size, TOL)
    groups, first = {}, {}
    shares = []
    lead = np.zeros(len(entries), np.int64)  # per reference: the first reference of the same point
    for i, e in enumerate(entries):
        lead[i] = i
        if e[3] is not None:
            groups.setdefault(e[3], []).append(e)
            lead[i] = first.setdefault(e[3], i)
    # if all references of a point lie EXACTLY on top of each other, there is nothing to separate and nothing to smooth – this is
    # almost always the case; check only the remaining points individually (before: every point on every sync, during a drag every frame)
    apart = np.flatnonzero(np.any(allp != allp[lead], axis=1)) if entries else ()
    loose = {entries[i][3] for i in apart}
    for pid, refs in groups.items():
        if len(refs) < 2 or pid not in loose:
            continue
        if islands:
            # Inseln: Verbunden ist, was dieselbe ID trägt – der Abstand trennt nicht mehr (Felix 24.11.: wer zieht,
            # nimmt Verbundenes mit; nur Alt trennt, network.detach). Liegen die Verweise eines Punkts in einem Objekt
            # auseinander, ziehen alle dem nach, der sich bewegt hat. (Verweise anderer Objekte trennt der Schritt
            # weiter unten, unabhängig vom Ort.)
            per_obj = {}
            for e in refs:
                per_obj.setdefault(own.get(id(e[0])), []).append(e)
            for es in per_obj.values():
                if len(es) > 1:
                    _pull_together(es, pid, shares)
            continue
        clusters = []
        for e in refs:
            for cl in clusters:
                if np.linalg.norm(cl[0][2] - e[2]) < drift:
                    cl.append(e)
                    break
            else:
                clusters.append([e])
        clusters.sort(key=len, reverse=True)
        for cl in clusters[1:]:
            fresh = new_pid()
            for e in cl:
                e[3] = fresh
        for cl in clusters:  # smooth noise: all references exactly onto one place
            if len(cl) > 1 and any(np.linalg.norm(e[2] - cl[0][2]) > 0 for e in cl[1:]):
                target = cl[0][2].copy()
                for e in cl:
                    if np.linalg.norm(e[2] - target) > 0:
                        pts = e[0].points.copy()
                        pts[e[1]] = target
                        e[0].points = pts
                        shares.append((e[0], e[1], cl[0][0], cl[0][1]))
                        e[2] = target
    # (Objekt mit Lage: auch relativ zum Objekt derselbe Punkt – sonst lägen sie nach jedem Zug wieder auseinander.
    # Erst am Ende: Jedes Setzen von points rechnet alle Punkte der Linie neu um und verwürfe frühere Übernahmen.)
    for c, k, other, j in shares:
        c._share_local(k, other, j)
    # knots without ID: on an existing point -> its ID, otherwise a new point
    grid = {}
    if any(e[3] is None for e in entries):  # only those without an ID need the grid (usually nobody)
        for e in entries:
            if e[3] is not None:
                grid.setdefault(_cell(e[2]), []).append(e)
    for e in entries:
        if e[3] is not None:
            continue
        x, y, z = _cell(e[2])
        hit = None
        mine = own.get(id(e[0]))
        for dx, dy, dz in _NEIGHBOURS:
            for o in grid.get((x + dx, y + dy, z + dz), ()):
                # (Inseln: nur ein Punkt des eigenen Objekts – auf dem Punkt eines anderen liegt er nur)
                if o[3] is not None and np.linalg.norm(o[2] - e[2]) < TOL and (not islands or own.get(id(o[0])) == mine):
                    hit = o[3]
                    break
            if hit is not None:
                break
        e[3] = hit if hit is not None else new_pid()
        grid.setdefault((x, y, z), []).append(e)
    if islands:
        # Punkte, die Linien mehrerer Objekte teilen: Das Objekt mit den meisten Linien am Punkt (bei Gleichstand das
        # erste in der Szene) behält ihn, jedes andere bekommt seinen eigenen an derselben Stelle.
        per = {}
        for e in entries:
            per.setdefault(e[3], {}).setdefault(own.get(id(e[0])), []).append(e)
        for pid, groups_ in per.items():
            if len(groups_) < 2:
                continue
            keep = max(groups_, key=lambda o: (len(groups_[o]), -(o if o is not None else -1)))
            for o, es in groups_.items():
                if o == keep:
                    continue
                fresh = new_pid()
                for e in es:
                    e[3] = fresh
                    c = e[0]
                    if c.pattr and pid in c.pattr:  # Drehung/Größe des Punkts wandern mit
                        pattr = dict(c.pattr)
                        pattr[fresh] = pattr[pid]
                        if not any(x[0] is c and x[3] == pid for x in entries):
                            del pattr[pid]
                        c.pattr = pattr
    by_curve = {}
    for c, k, p, pid in entries:
        by_curve.setdefault(id(c), (c, {}, {}))
        by_curve[id(c)][1][k] = pid
        by_curve[id(c)][2][k] = p.copy()
    for c, pids, pos in by_curve.values():
        fresh = c.pids != pids
        if fresh:
            c.pids = pids
        if fresh or c.__dict__.get("_pid_at") is not c.points:
            # only if points or IDs have changed: the same dictionary means "unchanged" (this is how the
            # undo copy knows it can keep using the image of the line from the last step, Scene._twin_memo)
            c._pid_pos = pos
            c._pid_at = c.points
    return entries


def _pull_together(es, pid, shares):
    """Verweise EINES Punkts in einem Objekt liegen auseinander: alle auf einen Ort. Den gibt vor, wer sich seit dem
    letzten Abgleich bewegt hat (gemerkter Ort _pid_pos); weiß das keiner, der erste ohne gemerkten Ort, sonst der
    erste Verweis."""
    def state(e):
        c, k = e[0], e[1]
        was = (c.__dict__.get("_pid_pos") or {}).get(k) if (c.pids or {}).get(k) == pid else None
        return 2 if was is None else 0 if np.array_equal(was, e[2]) else 1  # 1 bewegt, 2 unbekannt, 0 steht

    states = [state(e) for e in es]
    lead = es[states.index(1)] if 1 in states else es[states.index(2)] if 2 in states else es[0]
    target = lead[2].copy()
    for e in es:
        if e is not lead and not np.array_equal(e[2], target):
            pts = e[0].points.copy()
            pts[e[1]] = target
            e[0].points = pts
            e[2] = target
        if e is not lead:
            shares.append((e[0], e[1], lead[0], lead[1]))


def detach(scene, moved):
    """Ausdrücklich trennen: Die Knoten moved [(Linie, Knotenindex)] lösen sich von allem, was sonst an ihren Punkten
    hängt, bleiben untereinander aber verbunden (Alt-Ziehen). Drehung und Größe des Punkts (pattr) gehen mit.
    -> Zahl der gelösten Punkte."""
    refs = refs_by_pid(scene)
    mine = {(id(c), k) for c, k in moved}
    fresh, todo = {}, {}
    for c, k in moved:
        pid = (c.pids or {}).get(k)
        if pid is None or all((id(o), j) in mine for o, j in refs.get(pid, ())):
            continue
        todo.setdefault(id(c), (c, {}))[1][k] = fresh.setdefault(pid, new_pid())
    for c, change in todo.values():
        pids, pattr = dict(c.pids), None
        for k, new in change.items():
            old = pids[k]
            pids[k] = new
            if c.pattr and old in c.pattr:
                pattr = dict(c.pattr) if pattr is None else pattr
                pattr[new] = pattr[old]
        if pattr is not None:
            for old in set(c.pids.values()) - set(pids.values()):
                pattr.pop(old, None)
            c.pattr = pattr
        c.pids = pids
    return len(fresh)


def _stats(entries):
    curves_of = {}
    for c, k, p, pid in entries:
        curves_of.setdefault(pid, set()).add(id(c))
    ends = [(c, k, pid) for c, k, p, pid in entries if k in (0, len(c.points) - 1)]
    free = sum(1 for c, k, pid in ends if len(curves_of[pid]) == 1 and not components.is_closed(c.points))
    return {"points": len(curves_of), "shared": sum(1 for s in curves_of.values() if len(s) > 1), "free_ends": free}


def merge_at(scene, point, tol=TOL):
    """Deliberate connecting (snapping, welding, V): all knots exactly at point become one point – also those
    that already had points of their own. Returns the number of merged points (0: there already was one)."""
    sync(scene)
    point = np.asarray(point, float)
    hits = [(c, k) for c in net_curves(scene) for k, pid in (c.pids or {}).items()
            if np.linalg.norm(c.points[k] - point) < tol]
    # Inseln: je Linienobjekt für sich – Punkte verschiedener Objekte liegen dort nur aufeinander
    per = {}
    for c, k in hits:
        per.setdefault(_island(scene, c), set()).add(c.pids[k])
    per = [pids for pids in per.values() if len(pids) > 1]
    if not per:
        return 0
    counts = {}
    for c in net_curves(scene):
        for pid in (c.pids or {}).values():
            counts[pid] = counts.get(pid, 0) + 1
    total = 0
    for pids in per:
        keep = max(pids, key=lambda p: (counts.get(p, 0), -p))
        gone = pids - {keep}
        total += len(gone)
        for c in net_curves(scene):
            if c.pids and gone & set(c.pids.values()):
                c.pids = {k: keep if pid in gone else pid for k, pid in c.pids.items()}
    sync(scene)
    return total


def attach_moved(scene, moved):
    """Umgezogene Linien (inseln.gather/settle) am neuen Ort anschließen: Jeder ihrer Knoten wird mit EINEM Punkt
    seines neuen Objekts verbunden, der genau dort liegt (vorher waren es zwei Objekte, die Punkte lagen nur
    aufeinander). Alles andere bleibt, wie es ist – Punkte anderer Objekte und bewusst getrennte Punkte an derselben
    Stelle werden nicht verschmolzen (Durchsicht 23.11., R1: merge_at tat das an jeder Stelle in jeder Insel).
    Liefert die Zahl der Verbindungen."""
    sync(scene)
    made = 0
    for c in moved:
        st = scene.owner_of(c)
        if st is None:
            continue
        for k in sorted((c.pids or {}).keys()):
            pid = (c.pids or {}).get(k)
            if pid is None or k >= len(c.points):
                continue
            p = c.points[k]
            best = None
            for o in st.curves:
                if o is c or o.paint or len(o.points) < 2 or not o.pids:
                    continue
                if np.any(p < o.points.min(axis=0) - TOL) or np.any(p > o.points.max(axis=0) + TOL):
                    continue
                for j, q in o.pids.items():
                    if q != pid and j < len(o.points) and np.linalg.norm(o.points[j] - p) < TOL:
                        best = (o, j)
                        break
                if best is not None:
                    break
            if best is not None and join(scene, best[0], best[1], c, k) is not False:
                made += 1
    return made


def _island(scene, curve):
    """Insel einer Linie: ihr Linienobjekt (Verbindungen gibt es nur darin). Ohne Inseln oder solange eine ältere
    Szene noch nicht übersetzt ist: alles eine."""
    if not ISLANDS or getattr(scene, "islands_pending", False):
        return None
    st = scene.owner_of(curve)
    return st.id if st is not None else None


def same_island(scene, a, b):
    """Dürfen diese beiden Linien verbunden werden?"""
    return _island(scene, a) == _island(scene, b)


def join(scene, a, ka, b, kb):
    """Knoten ka von Linie a und Knoten kb von Linie b ausdrücklich zu einem Punkt machen (gleiche ID, gleiche Lage –
    b rückt auf a). Kein Suchen nach Lage: die Verbindung steht, egal wie nah andere Linien sind.
    Linien verschiedener Objekte werden nicht verbunden und nicht bewegt (Inseln) -> False."""
    sync(scene)
    if not same_island(scene, a, b):
        return False
    pa, pb = pid_of(a, ka), pid_of(b, kb)
    target = a.points[ka].copy()
    # all lines at point pb move along (otherwise another connection there would tear)
    for c in net_curves(scene):
        moved = [k for k, pid in (c.pids or {}).items() if pid == pb] if pb is not None else []
        if c is b and kb not in moved:
            moved.append(kb)
        if moved:
            pts = c.points.copy()
            pts[moved] = target
            c.points = pts
    sync(scene)
    pa, pb = pid_of(a, ka), pid_of(b, kb)
    if pa is None or pb is None or pa == pb:
        return
    for c in net_curves(scene):
        if c.pids and pb in c.pids.values():
            c.pids = {k: pa if pid == pb else pid for k, pid in c.pids.items()}
    sync(scene)


def move_point(scene, curve, k, point):
    """Move the net point at knot k of curve to point – with all lines that share it (moving only one
    would tear the connection)."""
    sync(scene)
    pid = pid_of(curve, k)
    point = np.asarray(point, float)
    for c in net_curves(scene):
        ks = [j for j, p in (c.pids or {}).items() if p == pid] if pid is not None else []
        if c is curve and k not in ks:
            ks.append(k)
        if ks:
            pts = c.points.copy()
            pts[ks] = point
            c.points = pts
    sync(scene)


def knot_at(curve, point, i=None, t=None, tol=None, keep=False):
    """Knot of the line at point (existing within tol, otherwise inserted at piece i, fraction t, or at the nearest
    place). Returns the knot index; the knot lies exactly on point afterwards – except keep and it was already there (then
    it stays where it is: an existing net point is not moved)."""
    point = np.asarray(point, float)
    tol = TOL if tol is None else tol
    ks = components.knots(curve)
    near = [k for k in ks if np.linalg.norm(curve.points[k] - point) < tol]
    if near:
        k = min(near, key=lambda j: np.linalg.norm(curve.points[j] - point))
        if keep:
            return k
    else:
        if i is None:
            _, i, t = _closest(curve, point)
        k = components.insert_point(curve, i, t)
    if np.linalg.norm(curve.points[k] - point) > 0:
        pts = curve.points.copy()
        pts[k] = point
        curve.points = pts
        components.knots(curve)
    return k


def crossings(a, b, tol):
    """Places where lines a and b cross in space (closer than tol): [(point_on_a, point_on_b)].
    One place per contact (the closest); lines that only appear to cross (on screen) lie farther apart."""
    pa, pb = np.asarray(a.points, float), np.asarray(b.points, float)
    if len(pa) < 2 or len(pb) < 2:
        return []
    if np.any(pa.min(axis=0) - tol > pb.max(axis=0)) or np.any(pb.min(axis=0) - tol > pa.max(axis=0)):
        return []
    p0, d1 = pa[:-1], np.diff(pa, axis=0)
    q0, d2 = pb[:-1], np.diff(pb, axis=0)
    # only piece pairs whose bounding boxes touch (with tol)
    lo_a, hi_a = np.minimum(pa[:-1], pa[1:]) - tol, np.maximum(pa[:-1], pa[1:]) + tol
    lo_b, hi_b = np.minimum(pb[:-1], pb[1:]), np.maximum(pb[:-1], pb[1:])
    hits = []
    for i in range(len(p0)):
        near = np.flatnonzero(np.all(lo_a[i] <= hi_b, axis=1) & np.all(hi_a[i] >= lo_b, axis=1))
        if not len(near):
            continue
        r = p0[i] - q0[near]
        a_ = d1[i] @ d1[i]
        e = np.einsum("ij,ij->i", d2[near], d2[near])
        b_ = d2[near] @ d1[i]
        c_ = r @ d1[i]
        f = np.einsum("ij,ij->i", d2[near], r)
        den = a_ * e - b_ * b_
        s = np.where(den > 1e-18, np.clip((b_ * f - c_ * e) / np.maximum(den, 1e-18), 0, 1), 0.0)
        t = np.clip((b_ * s + f) / np.maximum(e, 1e-18), 0, 1)
        s = np.clip((b_ * t - c_) / max(a_, 1e-18), 0, 1)
        ca = p0[i] + s[:, None] * d1[i]
        cb = q0[near] + t[:, None] * d2[near]
        d = np.linalg.norm(ca - cb, axis=1)
        for j in np.flatnonzero(d < tol):
            hits.append((float(d[j]), i + float(s[j]), ca[j], cb[j]))
    hits.sort(key=lambda h: h[1])
    out, last = [], None  # merge neighboring hits of the same contact: the closest place
    for h in hits:
        if last is not None and h[1] - last[1] < 2.0:
            if h[0] < last[0]:
                out[-1], last = (h[2], h[3]), h
            continue
        out.append((h[2], h[3]))
        last = h
    return out


def connect_crossings(scene, curve, others, tol, radius=None):
    """At every crossing of curve with one of the lines others, create a shared point (both lines
    stay whole). Crossings at the ends of curve are skipped (there the rule for line ends connects).
    radius: if the two lines already have a shared point that close, it is the same crossing (grazing
    cut: several hits in a row). Returns the number of new connections."""
    made = 0
    radius = tol if radius is None else max(radius, tol)
    for other in others:
        if other is curve or not same_island(scene, curve, other):
            continue  # (Inseln: die Linie eines anderen Objekts bleibt unberührt – kein Knoten, keine Verbindung)
        for pa, pb in crossings(curve, other, tol):
            m = pb  # on the existing line: it stays as it is – the new stroke comes to it
            if min(np.linalg.norm(curve.points[0] - m), np.linalg.norm(curve.points[-1] - m)) < tol:
                continue
            sync(scene)
            shared = set((curve.pids or {}).values()) & set((other.pids or {}).values())
            if any(np.linalg.norm(curve.points[k] - m) < radius for k, pid in (curve.pids or {}).items() if pid in shared):
                continue
            # an already existing point (knot, possibly connected to other lines) stays put, the other line
            # comes to it
            if any(np.linalg.norm(other.points[k] - m) < tol for k in components.knots(other)):
                kb = knot_at(other, m, tol=tol, keep=True)
                ka = knot_at(curve, other.points[kb], tol=tol, keep=True)  # join moves it together with all that hang on it
                join(scene, other, kb, curve, ka)
            else:
                # a point of the line's own, otherwise unconnected, very close (e.g. the corner detected while drawing, where the
                # stroke bends over a fold) is absorbed into the crossing: resolved (the shape stays), no second point
                # next to it – pulling one of the two would make the line only run out to the other (a needle)
                free = _free_knot_near(scene, curve, m, radius)
                if free is not None:
                    components.dissolve(curve, free)
                kb = knot_at(other, m, tol=tol, keep=True)
                ka = knot_at(curve, other.points[kb], tol=tol, keep=True)  # join moves it together with all that hang on it
                join(scene, other, kb, curve, ka)
            made += 1
    return made


def _free_knot_near(scene, curve, point, radius):
    """Inner knot of the line closer than radius to point, on which no other line hangs – or None."""
    sync(scene)
    refs = refs_by_pid(scene)
    n = len(curve.points)
    near = [k for k in components.knots(curve) if 0 < k < n - 1 and np.linalg.norm(curve.points[k] - point) < radius
            and len(refs.get(pid_of(curve, k), [])) <= 1]
    return min(near, key=lambda k: np.linalg.norm(curve.points[k] - point)) if near else None


def _closest(curve, point):
    a, b = curve.points[:-1], curve.points[1:]
    ab = b - a
    t = np.clip(np.einsum("ij,ij->i", point - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-18), 0, 1)
    d = np.linalg.norm(a + ab * t[:, None] - point, axis=1)
    i = int(np.argmin(d))
    return d[i], i, t[i]


def pid_of(curve, k):
    return (curve.pids or {}).get(k)


def refs_by_pid(scene):
    """{point ID: [(line, knot index)]} after a sync (remembered until the next sync – do not modify)."""
    sync(scene)
    state = getattr(scene, "_net_sync", None)
    cache = getattr(scene, "_net_refs", None)
    if cache is not None and cache[0] is state:
        return cache[1]
    out = {}
    table = scene.__dict__.get("_net_objs")
    if table is not None and table["state"] is state:
        # je Objekt gemerkt: nur geänderte Objekte bauen ihre Verweise neu (ein Punkt gehört genau einem Objekt)
        for st in scene.strokes:
            e = table["objs"][st.id]
            if e[4] is None:
                refs = e[4] = {}
                curves = _obj_curves(st)
                counters.C["netz_verweise"] += len(curves)
                for c in curves:
                    for k, pid in (c.pids or {}).items():
                        refs.setdefault(pid, []).append((c, k))
            out.update(e[4])
        scene._net_refs = (state, out)
        return out
    curves = net_curves(scene)
    counters.C["netz_verweise"] += len(curves)
    for c in curves:
        for k, pid in (c.pids or {}).items():
            out.setdefault(pid, []).append((c, k))
    scene._net_refs = (state, out)
    return out


def degree(refs):
    """How many edges meet at a point (line ends count one, inner knots two)?"""
    d = 0
    for c, k in refs:
        n = len(c.points)
        if components.is_closed(c.points) and k in (0, n - 1):
            d += 1  # seam: listed twice, one edge each"
        else:
            d += 1 if k in (0, n - 1) else 2
    return d


def fresh_ids(curves):
    """Inserted copy: new point IDs, uniform within the copy (what was connected in the copy stays
    connected; nothing is connected to the original)."""
    remap = {}
    for c in curves:
        if c.pids:
            c.pids = {k: remap.setdefault(pid, new_pid()) for k, pid in c.pids.items()}
    for c in curves:  # point attributes hang on the IDs
        if c.pattr:
            c.pattr = {remap[p]: v for p, v in c.pattr.items() if p in remap}
    return remap


def reassign_loaded(curves):
    """Swap loaded IDs for new ones (counting starts anew each session)."""
    return fresh_ids(curves)


# --- Point attributes (F4): orient (quaternion w, x, y, z) and pscale ---

NEUTRAL = (1.0, 0.0, 0.0, 0.0, 1.0)


def get_attr(scene, pid, refs=None):
    """(qw, qx, qy, qz, pscale) of the point – neutral if nothing is set."""
    refs = refs_by_pid(scene) if refs is None else refs
    for c, _ in refs.get(pid, []):
        if c.pattr and pid in c.pattr:
            return c.pattr[pid]
    return NEUTRAL


def set_attr(scene, pid, value, refs=None):
    """Set an attribute of a point on all lines through it (neutral: remove the entry)."""
    refs = refs_by_pid(scene) if refs is None else refs
    neutral = np.allclose(value, NEUTRAL, atol=1e-9)
    for c, _ in refs.get(pid, []):
        if neutral:
            if c.pattr:
                c.pattr.pop(pid, None)
                c.pattr = c.pattr or None
        else:
            c.pattr = dict(c.pattr or {})
            c.pattr[pid] = tuple(float(x) for x in value)


def quat_of(rot):
    """Rotation matrix -> quaternion (w, x, y, z)."""
    m = np.asarray(rot, float)
    w = np.sqrt(max(0.0, 1 + m[0, 0] + m[1, 1] + m[2, 2])) / 2
    x = np.sqrt(max(0.0, 1 + m[0, 0] - m[1, 1] - m[2, 2])) / 2
    y = np.sqrt(max(0.0, 1 - m[0, 0] + m[1, 1] - m[2, 2])) / 2
    z = np.sqrt(max(0.0, 1 - m[0, 0] - m[1, 1] + m[2, 2])) / 2
    x = np.copysign(x, m[2, 1] - m[1, 2])
    y = np.copysign(y, m[0, 2] - m[2, 0])
    z = np.copysign(z, m[1, 0] - m[0, 1])
    q = np.array([w, x, y, z])
    return q / np.linalg.norm(q)


def quat_mul(a, b):
    """Hamilton product a * b (first b, then a)."""
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return np.array([aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw])
