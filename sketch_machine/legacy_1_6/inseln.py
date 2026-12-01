"""Objekt-Inseln (Umbau-Plan Schritt 4): Ein Linienobjekt teilt nichts mit einem anderen.

    - Ein Punkt gehört genau einem Objekt; Verbindungen gibt es nur innerhalb eines Objekts.
    - Eine Fläche hängt nur an Linien ihres eigenen Objekts.
    - Malerei und Linien, die auf einer Fläche liegen, gehören zum Objekt dieser Fläche.

Wer zwei Objekte verbinden will, legt sie zusammen. (Felix, 11.11.: „Verbindung zwischen Objekten gibt es nicht mehr“.)

translate() bringt eine ältere Szene in diese Form – beim Öffnen, einmal. Auf einer Szene, die schon so ist, tut es
nichts. Die Reihenfolge ist wichtig: erst alles ins richtige Objekt ziehen, dann die übrigen gemeinsamen Punkte trennen.
Andersherum verlören Flächen Linien, die sie mitformen (Hafenszene 11.11.: fünf Flächen verformten sich).

check() zählt, was noch über Objektgrenzen hängt (Tests, Prüfmodus).
"""
import collections

from . import network


def _line_objects(scene):
    from .scene import SurfaceObject
    return [s for s in scene.strokes if not isinstance(s, SurfaceObject)]


def check(scene):
    """Was noch über Objektgrenzen hängt: dict(points, surfaces, paint, lines) – alles 0 heißt: Inseln."""
    network.sync(scene)
    objs = _line_objects(scene)
    own = {id(c): st.id for st in objs for c in st.curves}
    owner_of = {c.id: st for st in objs for c in st.curves}
    points = sum(1 for refs in network.refs_by_pid(scene).values() if len({own.get(id(c)) for c, _k in refs}) > 1)
    surfaces = sum(1 for s in scene.surfaces if not s.aid and len(scene.line_owner_counts(s, owner_of)) > 1)
    surf_owner = {s.id: s.owner for s in scene.surfaces if not s.aid}  # (Hilfsflächen sind wie Hilfsebenen: frei)
    paint = lines = 0
    for st in objs:
        if st.flipbook is not None:
            continue
        for c in st.curves:
            o = surf_owner.get(c.plane_id)
            if o is not None and o != st.id:
                if c.paint:
                    paint += 1
                else:
                    lines += 1
    return {"points": points, "surfaces": surfaces, "paint": paint, "lines": lines}


def _found(scene, curves=None):
    """Was gerade über eine Objektgrenze liegt, als Menge: (Flächen-id, ids der beteiligten Objekte) für jede Fläche
    an Linien mehrerer Objekte (kennt Scene.assign_owners schon), (Linien-id, Objekt-id) für jede Linie auf der Fläche
    eines anderen Objekts (curves: nur diese ansehen)."""
    surf_owner = {s.id: s.owner for s in scene.surfaces if not s.aid}
    found = set(getattr(scene, "_split_surfaces", ()) if curves is None else ())
    if curves is None:
        for st in _line_objects(scene):
            if st.flipbook is not None:
                continue
            for c in st.curves:
                if c.plane_id is not None:
                    o = surf_owner.get(c.plane_id)
                    if o is not None and o != st.id:
                        found.add((c.id, st.id))
    else:
        for c in curves:
            o = surf_owner.get(c.plane_id) if c.plane_id is not None else None
            st = scene.owner_of(c) if o is not None else None
            if st is not None and st.flipbook is None and o != st.id:
                found.add((c.id, st.id))
    return found


def _places(scene):
    """Wo jedes Objekt steht (Gruppe, Auge): Ändert sich das, lohnt ein neuer Versuch für gemerkte Reste."""
    return tuple((o.id, o.parent, bool(o.hidden)) for o in list(scene.strokes) + list(scene.nulls))


def settle(scene, curves=None):
    """Nach einer Handlung: Hat ein Werkzeug etwas über eine Objektgrenze gelegt (Fläche aus Linien zweier Objekte,
    eingefügte Linien auf fremder Fläche), wird es sofort eingeordnet wie beim Übersetzen einer älteren Szene
    (translate): Linien ziehen zum Objekt ihrer Fläche und verbinden sich dort mit dem, was genau an ihren Punkten
    liegt; leer gewordene Objekte verschwinden. Liefert den Bericht von translate oder None, wenn nichts zu tun war.
    (Neue Striche legt der Viewport gleich ins Objekt ihrer Fläche – home_of; das hier ist das Auffangnetz.)
    Billig, solange nichts zu tun ist: Die geteilten Flächen kennt Scene.assign_owners schon (muss vorher gelaufen
    sein), dazu ein Blick auf die Fläche jeder Linie (curves: nur diese, z. B. neue Malstriche). Reste, die sich nicht
    einordnen lassen (zwei Objekte brauchen dieselbe Linie; anderer Generator oder andere Sichtbarkeit), werden
    gemerkt (scene._islands_left) und erst neu versucht, wenn sich an ihnen oder an Gruppen/Sichtbarkeit etwas ändert."""
    if getattr(scene, "islands_pending", False):
        return None
    found = _found(scene, curves)
    left, places = getattr(scene, "_islands_left", (frozenset(), None))
    if not found:
        if curves is None and left:
            scene._islands_left = (frozenset(), None)  # (Reste haben sich erledigt, z. B. durch Undo)
        return None
    if found <= left and (curves is not None or places == _places(scene)):
        return None
    if curves is not None:
        # leichter Weg (Malstriche): Jeder Strich wird für sich eingeordnet – kein Gang über die ganze Szene
        report = {"lines": 0, "on_surface": 0, "paint": 0, "released": 0, "points": 0, "conflicts": [], "changed": False}
        surf = {s.id: s for s in scene.surfaces}
        rest = set()
        for c in curves:
            st = scene.owner_of(c)
            s = surf.get(c.plane_id)
            home = scene.object_by_id(s.owner) if s is not None and not s.aid and s.owner is not None else None
            if st is None or home is None or home is st or st.flipbook is not None:
                continue
            if c.paint and _same_place(scene, st, home):
                st.curves = [x for x in st.curves if x is not c]
                home.curves = home.curves + [c]
                report["paint"] += 1
                report["changed"] = True
            else:
                rest.add((c.id, st.id))
        scene._islands_left = (frozenset(left | rest), places)
        return report if report["changed"] else None
    before = {st.id for st in scene.strokes if st.curves}
    moved = []
    report = translate(scene, moved)
    network.attach_moved(scene, moved)  # am neuen Ort anschließen, was genau aufeinander liegt
    gone = [st for st in scene.strokes if st.id in before and not st.curves and st is not scene.active_stroke
            and st.flipbook is None and not any(f.owner == st.id for f in scene.surfaces)]
    for st in gone:
        scene.strokes.remove(st)
    report["emptied"] = len(gone)
    scene.assign_owners()
    scene._islands_left = (frozenset(_found(scene)), _places(scene))
    return report


def _same_place(scene, a, b):
    """Darf eine Linie von Objekt a nach Objekt b ziehen, ohne dass sich ändert, was man sieht? Nur wenn über beiden
    dieselben Generatoren stehen (dieselbe Symmetrie, dasselbe Array – sonst bekäme oder verlöre sie Kopien) und beide
    gleich sichtbar sind, sie selbst und alles über ihnen (sonst tauchte eine ausgeblendete Linie auf oder verschwände).
    Ein einfaches Null (Ordner) dazwischen ändert nichts am Bild und zählt nicht."""
    def place(o):
        up = scene.ancestors(o)
        return ([n.id for n in up if getattr(n, "kind", "null") != "null"],
                bool(o.hidden) or any(bool(getattr(n, "hidden", False)) for n in up))
    return a.parent == b.parent and bool(a.hidden) == bool(b.hidden) or place(a) == place(b)


def gather(scene, curves):
    """Vor dem Flächenbilden: Liegen die gewählten Linien in mehreren Objekten, ziehen sie in EINES – das mit den
    meisten von ihnen (bei Gleichstand das erste). Erst danach werden Lücken geschlossen und Enden verbunden; sonst
    lehnte das Verbinden zwischen den Objekten ab, und die Lückenregel verformte Enden, ohne sie zu verbinden
    (Durchsicht 12.11.). Was genau aufeinander liegt, wird am neuen Ort ein Punkt. Es bleibt, wo es ist: eine Linie,
    die in ihrem Objekt schon eine Fläche beschreibt, und eine, deren Objekt unter einem anderen Generator steht oder
    anders sichtbar ist (settle meldet solche Reste danach). Liefert die Zahl umgezogener Linien."""
    if not network.ISLANDS or getattr(scene, "islands_pending", False):
        return 0
    owners = {}
    for c in curves:
        st = scene.owner_of(c)
        if st is not None and st.flipbook is None:
            owners.setdefault(st.id, (st, []))[1].append(c)
    if len(owners) < 2:
        return 0
    home = max(owners.values(), key=lambda e: len(e[1]))[0]
    pinned = {cid for s in scene.surfaces if not s.aid for cid in scene.defining_line_ids(s)}
    moved = []
    for st, cs in owners.values():
        if st is home or not _same_place(scene, st, home):
            continue
        go = [c for c in cs if c.id not in pinned]
        if go:
            gone = {id(c) for c in go}
            st.curves = [x for x in st.curves if id(x) not in gone]
            home.curves = home.curves + go
            moved += go
    if moved:
        network.attach_moved(scene, moved)
        # leer gewordene Objekte verschwinden; war eines das aktive, wird es das Zielobjekt
        for st, _cs in list(owners.values()):
            if st is not home and not st.curves and st in scene.strokes                     and not any(f.owner == st.id for f in scene.surfaces):
                if scene.active_stroke is st:
                    scene.active_stroke = home
                scene.strokes.remove(st)
    return len(moved)


def is_backdrop(scene, surface, editing):
    """Kulisse: Gehört surface einem Linienobjekt, das gerade nicht bearbeitet wird? editing: ids der bearbeiteten
    Linienobjekte (Viewport._active_strokes; leer = alle). Flächen ohne Linienobjekt (Zeichenebenen, importierte
    Meshes, Flipbook-Ebenen) und Hilfsflächen sind nie Kulisse – sie gehören keinem Objekt.
    Auf einer Fläche der Kulisse wird nicht gemalt, und eine Linie, die auf sie gezeichnet wird, schwebt: Sie gehört
    zum aktiven Objekt und hängt nicht an der Fläche (Felix 15.11., PLAN.md Entscheidungen 6 und 7)."""
    from .scene import SurfaceObject
    if not isinstance(surface, SurfaceObject) or surface.aid or surface.owner is None or not editing:
        return False
    return surface.owner not in editing and scene.object_by_id(surface.owner) is not None


def home_of(scene, surface, active, editing=None):
    """In welches Linienobjekt gehört ein neuer Strich auf surface, wenn active das aktive Objekt ist? Das Objekt der
    Fläche, wenn es mit bearbeitet wird (editing) – oder None: es bleibt beim aktiven (keine Fläche eines
    Linienobjekts, Hilfsfläche, Flipbook-Ebene, schon das aktive, Kulisse, oder das Objekt der Fläche steht unter einem
    anderen Generator bzw. ist anders sichtbar)."""
    from .scene import SurfaceObject
    if not isinstance(surface, SurfaceObject) or surface.aid or surface.owner is None or active is None:
        return None
    if getattr(active, "flipbook", None) is not None or surface.owner == active.id:
        return None
    if editing is not None and is_backdrop(scene, surface, editing):
        return None
    home = scene.object_by_id(surface.owner)
    if home is None or home not in scene.strokes or not _same_place(scene, active, home):
        return None
    return home


def translate(scene, moved=None):
    """moved: Liste, an die jede umgezogene Linie gehängt wird (für settle).
    Szene in Inseln übersetzen (an Ort und Stelle). Liefert einen Bericht:
    dict(lines, on_surface, paint, released, points, conflicts, changed) – lines: Linien, die eine Fläche eines anderen
    Objekts beschreiben und zu ihr gezogen sind; on_surface/paint: Linien/Malstriche, die auf der Fläche eines anderen
    Objekts lagen und umgezogen sind; released: Linien, deren Haftung an einer fremden Fläche gelöst wurde; points:
    Punkte, die jetzt jedes Objekt für sich hat; conflicts: [(Fläche, Objekt, Linien-id, Grund)] – Linien, die nicht
    umziehen konnten: beide Objekte brauchen sie für eine eigene Fläche („geteilt“), oder die Objekte liegen in
    verschiedenen Gruppen bzw. sind verschieden sichtbar („ort“). Die Linie bleibt dann, wo sie ist, ihre Punkte
    werden getrennt; die Fläche hängt weiter an ihr (check() zählt sie).
    Löst am Ende scene.islands_pending: ab dann hält der Abgleich (network.sync) die Inseln selbst ein."""
    report = {"lines": 0, "on_surface": 0, "paint": 0, "released": 0, "points": 0, "conflicts": [], "changed": False}
    scene.assign_owners()
    objs = _line_objects(scene)
    by_id = {st.id: st for st in objs}
    owner_of = {c.id: st for st in objs for c in st.curves}
    needed = collections.defaultdict(set)  # Linie -> Flächen, die an ihr hängen
    for s in scene.surfaces:
        for cid in scene.defining_line_ids(s):
            needed[cid].add(s.id)
    surf = {s.id: s for s in scene.surfaces}

    # 1. Linien, die eine Fläche eines anderen Objekts beschreiben: ins Objekt der Fläche
    for s in scene.surfaces:
        target = by_id.get(s.owner)
        if target is None or s.aid:
            continue
        for cid in scene.defining_line_ids(s):
            st = owner_of.get(cid)
            if st is None or st is target:
                continue
            if any(surf[i].owner == st.id for i in needed[cid] if i != s.id):
                report["conflicts"].append((s.name, st.name, cid, "geteilt"))
                continue
            if not _same_place(scene, st, target):
                report["conflicts"].append((s.name, st.name, cid, "ort"))
                continue
            c = next((c for c in st.curves if c.id == cid), None)
            if c is None:
                continue
            st.curves = [x for x in st.curves if x is not c]
            target.curves = target.curves + [c]
            owner_of[cid] = target
            report["lines"] += 1
            if moved is not None:
                moved.append(c)

    # 2. Malerei und Linien auf der Fläche eines anderen Objekts: ins Objekt der Fläche (Flipbook-Ebenen behalten
    #    ihr eigenes Objekt; eine Linie, die selbst eine Fläche ihres Objekts beschreibt, bleibt bei ihr)
    surf_owner = {s.id: s.owner for s in scene.surfaces if not s.aid}
    for st in objs:
        if st.flipbook is not None:
            continue
        stay, go = [], collections.defaultdict(list)
        for c in st.curves:
            o = surf_owner.get(c.plane_id)
            if o is not None and o != st.id and o in by_id and (c.paint or c.id not in needed) \
                    and _same_place(scene, st, by_id[o]):
                go[o].append(c)
            else:
                stay.append(c)
        if go:
            st.curves = stay
            for o, cs in go.items():
                by_id[o].curves = by_id[o].curves + cs
                if moved is not None:
                    moved.extend(cs)
                report["paint"] += sum(1 for c in cs if c.paint)
                report["on_surface"] += sum(1 for c in cs if not c.paint)
    # … und die Linie, die eine Fläche ihres eigenen Objekts beschreibt und zugleich auf der Fläche eines anderen
    # haftet: Sie bleibt, wo sie ist, die Haftung wird gelöst (sie verformt sich nicht mehr mit der fremden Fläche)
    for st in objs:
        if st.flipbook is not None:
            continue
        for c in st.curves:
            o = surf_owner.get(c.plane_id)
            if o is not None and o != st.id and o in by_id and not c.paint:
                other = surf.get(c.plane_id)
                if other is not None and c.id in other.attached:
                    del other.attached[c.id]
                c.plane_id = None
                report["released"] += 1

    # 3. Punkte, die danach noch mehrere Objekte teilen: jedes Objekt bekommt seinen eigenen an derselben Stelle
    #    (das Objekt mit den meisten Linien am Punkt behält die alte Punkt-ID)
    network.sync(scene)
    own = {id(c): st.id for st in objs for c in st.curves}
    for pid, refs in list(network.refs_by_pid(scene).items()):
        per = collections.defaultdict(list)
        for c, k in refs:
            per[own.get(id(c))].append((c, k))
        if len(per) < 2:
            continue
        keep = max(per, key=lambda o: (len(per[o]), -(o or 0)))
        for o, lst in per.items():
            if o == keep:
                continue
            fresh = network.new_pid()
            for c, k in lst:
                pids = dict(c.pids)
                pids[k] = fresh
                c.pids = pids
                if c.pattr and pid in c.pattr:
                    pattr = dict(c.pattr)
                    pattr[fresh] = pattr[pid]
                    if pid not in pids.values():
                        del pattr[pid]
                    c.pattr = pattr
        report["points"] += 1
    report["changed"] = bool(report["lines"] or report["on_surface"] or report["paint"] or report["released"]
                             or report["points"])
    scene.islands_pending = False
    network.sync(scene)
    return report
