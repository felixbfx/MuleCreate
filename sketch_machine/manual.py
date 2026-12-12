"""In-app manual (Help → Manual, F1): a separate window with tabs – Start, Draw, Edit, Surfaces,
Notes, View, Keys. Opens at the tab of the mode the user is currently in. Keep it short: one line per topic.

Content as terse HTML; fixed keys are written [Esc], [Ctrl] – they are shown as small key caps. Every key that can be
rebound is a placeholder {k:action id}: the manual shows the key as it is bound right now (keymap.py), and the tab
Keys is made from the keymap itself."""
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QTabWidget, QTextBrowser, QVBoxLayout, QWidget

from . import i18n, keymap, ui
from .i18n import tr

KEYS_MARK = "@KEYS@"  # the tab Keys: made from the keymap when shown
KEY_GROUPS = ("app", "viewport", "sketch", "draw", "edit", "notes", "shots", "board", "outliner", "fixed")


def _cap(aid):
    """The bound key of an action in key caps: Ctrl+B -> [Strg]+[B] (unbound: –)."""
    k = keymap.key(aid)
    if not k:
        return "–"
    parts = ["+"] if k == "+" else keymap.display(k).split("+")
    return "+".join("[" + p.replace("[", "&#91;").replace("]", "&#93;") + "]" for p in parts)


def _keys(text):
    """{k:action} -> its key, [Key] -> key cap."""
    text = re.sub(r"\{k:([a-z_.]+)\}", lambda m: _cap(m.group(1)), text)
    return re.sub(r"\[([^\]]+)\]", r'<span class="key">&nbsp;\1&nbsp;</span>', text)


def _table(rows):
    body = "".join(f'<tr><td class="what">{a}</td><td class="how">{b}</td></tr>' for a, b in rows)
    return f'<table width="100%" cellspacing="0" cellpadding="6">{body}</table>'


def _section(title, intro="", rows=()):
    out = f"<h2>{title}</h2>"
    if intro:
        out += f"<p>{intro}</p>"
    if rows:
        out += _table(rows)
    return out


def keys_html():
    """The tab Keys: every action of the keymap by context, with the key bound now (changeable ones), then the fixed."""
    out = ""
    for group in KEY_GROUPS:
        rows = []
        for a in keymap.ACTIONS:
            if a.ctx != group:
                continue
            if a.fixed:
                rows.append((keymap.name(a.id), keymap.display(a.keys[0])))
            else:
                rows.append((keymap.name(a.id), " · ".join("{k:%s}" % a.id if i == 0 else _old(k)
                                                            for i, k in enumerate(keymap.keys(a.id))) or "–"))
        if rows:
            out += _section(tr(keymap.CONTEXT_NAMES[group]), "", rows)
    return out


def _old(k):
    return "+".join("[" + p.replace("[", "&#91;").replace("]", "&#93;") + "]" for p in keymap.display(k).split("+"))


def tabs():
    """(title, HTML) of every tab in the UI language, keys as bound now."""
    return [(title, _keys(keys_html() if html == KEYS_MARK else html)) for title, html in _tabs()]


KEYS_TAB = "Keys" if i18n.LANG == "en" else "Tasten"


CSS = f"""
body {{ color: {ui.TEXT}; font-size: 13px; }}
h1 {{ color: {ui.ACCENT}; font-size: 20px; font-weight: 600; margin-bottom: 2px; }}
h2 {{ color: {ui.ACCENT}; font-size: 15px; font-weight: 600; margin-top: 18px; margin-bottom: 4px; }}
p {{ color: {ui.TEXT}; margin-top: 2px; margin-bottom: 6px; }}
p.lead {{ color: {ui.TEXT_DIM}; }}
td.what {{ color: {ui.TEXT}; border-bottom: 1px solid {ui.LINE}; }}
td.how {{ color: {ui.TEXT_DIM}; border-bottom: 1px solid {ui.LINE}; width: 34%; }}
.key {{ background-color: {ui.RAISED}; color: {ui.TEXT}; font-family: Consolas, monospace; font-size: 12px; }}
"""

START = "<h1>Mule Create</h1>" + """<p class="lead">Im Raum skizzieren wie auf Papier. Die Zeichnung sind die
Linien; Ebenen sind Transparentpapier, auf das man zeichnet. Aus Linien werden Flächen, Notizen sind Prompts für die
spätere Weiterverarbeitung in Houdini.</p>""" + \
    _section("Drei Modi", "Jeder Modus hat links seine eigene Leiste.", [
        ("<b>Zeichnen</b>: Stift, Pinsel, Radierer", "{k:tool.pen} {k:tool.eraser} · [Esc]"),
        ("<b>Edit</b>: wählen, bewegen, Flächen bauen", "{k:mode.edit}"),
        ("<b>Notizen</b>: Überschriften und Bretter im Raum", "{k:mode.notes}"),
    ]) + \
    _section("Kamera", "", [
        ("Drehen · Schieben · Zoomen zum Mauszeiger (das Mausrad zoomt auch)", "[Alt]/[Space] + [LMB] · [MMB] · [RMB]"),
        ("Perspektive · Top · Front · Right", "{k:view.perspective} … {k:view.right}"),
        ("Gerade auf die Auswahl schauen (danach {k:view.new_plane}: Ebene genau dort)", "{k:view.selection}"),
        ("Auswahl (auch Punkte und Kanten) fokussieren · Home", "{k:view.focus} · {k:view.home}"),
        ("Viewport maximieren · teilen", "{k:view.maximize} · Rechtsklick → Split"),
        ("Objektiv: 24 bis 135 mm oder eigene Brennweite – der Ausschnitt bleibt, nur die Perspektive ändert sich",
         "Ansicht → Kamera → Objektiv"),
    ]) + \
    _section("Datei", "", [
        ("Speichern · Öffnen · Neu", "{k:file.save} · {k:file.open} · {k:file.new}"),
        ("Neues Mule-Projekt: legt einen Projektordner an (Referenzen, Aufnahmen, Assets, 04_mule, 05_built, Ausgabe) und speichert die Szene hinein – Brief- und Live-Ordner findet Mule dann ohne Nachfragen", "Datei → Neues Mule-Projekt …"),
        ("Geometrie importieren (USD: Hierarchie wie in Solaris) · Sketch Brief exportieren", "{k:file.import} · {k:brief.export}"),
        ("Referenzobjekt einfügen (Größenvergleich): Mensch 1,80 m, Auto, Einfamilienhaus", "Objekt → Hinzufügen"),
        ("Brief-Auftrag beim Export: Auftrag in einem Satz, Hinweise, nur besprechen, Look-Vorstufe (den Rest klärt "
         "die KI aus den Notizen)", "{k:brief.export}"),
        ("Screenshot als Hero-Kamera fürs Brief (Bild + USD-Kamera), Name darunter", "Haken oben rechts am Bild"),
        ("Bildunterschrift im Brett (wofür das Bild steht, worauf es ankommt – steht im Brief hinter dem Bild)",
         "Rechtsklick aufs Bild"),
        ("Brief mit der KI besprechen: Autoprompt nach dem Export in der Zwischenablage, dein KI-Assistent sieht die "
         "Szene (MCP)", "Haken im Brief-Dialog"),
        ("Bau-Brief (Mule Default): START_HERE.md, kurzer Vertrag CONTRACT.md, Lehren, project.md, Arbeitsordner "
         "work_<Name> daneben – keine Hooks; jeder KI-Assistent findet den Vertrag selbst",
         "START_HERE.md"),
        ("Mule Legacy: Arbeitsweise mit Regeln, Rollen und Hooks – Sitzung des KI-Assistenten im Brief-Ordner starten; Stufe "
         "live ändern", "SET: level=scout|study|final"),
        ("Review-Runde: Feedback für den laufenden Chat – ohne Ordnerwahl nach <Brief>/review_rounds/, nur was sich an "
         "den Notizen geändert hat, keine neuen Regeln; den Satz im selben Chat einfügen", "„Baut auf“ im Brief-Dialog"),
        ("Arbeitsweise des Bau-Briefs wählen: Mule Default, Mule Legacy oder ein eigenes Recipe (Regeln, Rollen, Hooks, Texte); "
         "neues oder kopiertes Recipe anlegen, als .zip oder Ordner importieren, Inhalt ansehen", "„Brief-Recipe“ im Brief-Dialog · …"),
        ("Sichtkarte (Detail nur, wo man es sieht) in Blender, ein Befehl; Werkzeug prüfen",
         "tools/vis_map/vis_blender.py · --selftest"),
        ("Szene als USD exportieren (Flächen als Polymeshes, Meshes referenziert)", "{k:file.export_usd}"),
        ("Startanimation beim Programmstart (Klick oder Taste überspringt)", "Einstellungen → Oberfläche"),
        ("Arbeitsbereich zurücksetzen: Outliner, Notiz und Leisten wieder an ihrem Platz · geschlossenes Panel "
         "einzeln öffnen", "Menü Fenster"),
        ("Aufnahme: jede Eingabe mit Zeit und Rechendauer mitschreiben, OBS startet auf Wunsch mit", "Hilfe → Sitzung aufnehmen"),
        ("Review-Runde – das Daily mit dem Supervisor: durchgehen, alles im Zusammenhang einsprechen, einmal abschicken; "
         "dein KI-Assistent macht daraus Entwurfs-Notizen. Für den ersten Brief und große Änderungen", "Tab Review · Menü Brief"),
        ("Tab Review (ganz rechts): links Review-Runde ● und Live-Review ⚡, Markieren und die Farben des Markierstifts, rechts oben das Live-Panel, darunter das Note-Board und der Outliner als Reiter daneben. Ein roter Punkt zeigt in jedem Modus, dass aufgenommen wird", "Tab Review"),
        ("Markierstift: Farbe per Punkt in der linken Leiste, Breite wie beim Pinsel; Farbe und Breite gehen mit an die Agenten", "Strg+Mausrad · Strg + rechts ziehen"),
        ("Während des Reviews markieren: Klick in die Ansicht setzt eine Marke, Klick auf ein Bild im Brett merkt sich "
         "das Bild für die Notiz zum Teil", "Werkzeug Markieren · [Strg]+[Z] Marke zurück"),
        ("Mit Strich oder bemaltem Bild markieren: ziehen zeichnet eine Linie über die Teile (verschwindet mit dem Review), "
         "Rechtsklick malt wie im Brett in ein Bild der Ansicht", "Werkzeug Markieren · ziehen · Rechtsklick · [Enter] hinzufügen"),
        ("Live-Review – die Live-Session: Agenten liefern ihre Bauteile als USD, während sie bauen, jedes erscheint sofort. Teil anklicken, "
         "sprechen, Enter: die Nachricht geht direkt an sie zurück (orange: deine Nachricht, rot: abgeschickt, kurz lila: "
         "neu, grün: abgenommen – als Umriss um das Teil). Mit Brief nimmt Mule den Ordner live/ im Arbeitsordner von selbst", "Tab Review · Brief → Live-Review …"),
        ("Nach „Live-Review stoppen“ lädt Mule weiter, was die Agenten noch liefern, bis jede Nachricht beantwortet ist; jede Lieferung meldet sich grün in der Ansicht und rechts in der Statusleiste", "Menü Review → Nicht mehr auf die Agenten warten"),
        ("Neue Lieferungen laden: holt, was inzwischen geliefert wurde, ohne Live-Review zu starten – keine Aufnahme, hört von selbst auf; eine neue Szene fragt einmal nach dem Ordner, Rechtsklick/„Laden aus …“ wählt einen anderen", "Brief → Neue Lieferungen laden · Tab Review"),
        ("Live-Ordner beobachten: alles Neue kommt von selbst rein, solange die Szene offen ist – ohne Review, bis du es ausschaltest", "Brief → Live-Ordner beobachten · Auge im Tab Review"),
        ("Größe angleichen: der Sketch gleichmäßig auf die Größe der Lieferung (ein Faktor für alle Richtungen, um den Ursprung) – Mule bietet es einmal an, wenn die ersten Lieferungen da sind", "Brief → Sketch-Größe an Lieferung angleichen … · Live-Panel"),
        ("Review-Entwurf übernehmen bzw. die Stelle anhören (gestrichelte Notiz)", "Brett: ✓ Übernehmen · ▶ Anhören"),
        ("Die Pfeile deines KI-Assistenten folgen Text und Bild, wenn du sie im Brett verschiebst oder skalierst", "Brett"),
        ("Nur Kurven exportieren: USD für 3D-Programme, JSON für Skripte und KI-Chats, Dicke je Punkt", "Datei → Exportieren → Kurven"),
        ("Rückgängig · Wiederholen (auch Auswahl)", "{k:edit.undo} · {k:edit.redo}"),
    ])

DRAW = _section("Werkzeuge", "", [
    ("Stift (Grafit) ↔ Pinsel (Farbe, Öltextur)", "{k:tool.pen}"),
    ("Radierer – [Strg] nur Linien, [Strg]+[Shift] ganze Linien", "{k:tool.eraser}"),
    ("Malmodus: Farbe flach auf die Fläche, keine editierbaren Linien", "{k:draw.paint_mode}"),
    ("Aktive Fläche einfärben · zurück", "{k:draw.colorize} · {k:draw.colorize_reset}"),
]) + \
    _section("Worauf", "Gezeichnet wird auf die aktive Ebene oder Fläche (getönt, kräftiger Rand).", [
        ("Fläche aktivieren", "Klick"),
        ("Grundebene nach Blickachse (Seite · Boden · Front) · letzte eigene", "{k:draw.plane_side} {k:draw.plane_ground} {k:draw.plane_front} · {k:plane.last}"),
        ("Neue Ebene aus der Ansicht", "{k:view.new_plane}"),
        ("Neues Stroke-Objekt (in der Gruppe, in der du arbeitest)", "{k:view.new_stroke}"),
        ("Ebene verschieben (Mausrad: wahlweise, Einstellungen → Eingabe & Navigation)", "{k:plane.back} {k:plane.forward} · [Shift]+[RMB]"),
        ("Multi: auf mehrere Flächen zugleich", "{k:draw.multi}"),
        ("Frei: ohne Ebene, an Linien/Flächen ansetzen", "{k:draw.free}"),
        ("Bild auf Hilfsebene/-fläche: Bild laden, Project aus der Kamera, Lock sperrt", "Pfeil davor im Outliner"),
    ]) + \
    _section("Striche", "", [
        ("Am Ende stillhalten: Gerade, Kreis, Rechteck, Bogen", "½ s halten"),
        ("Gerade in 10°-Schritten", "[Strg]"),
        ("Einrasten an Punkten (Ringe) und Linien der Zeichenfläche (aus: Magnet-Knopf)", "automatisch"),
        ("Stiftgröße · Dicke aller Linien", "[Strg]+Mausrad · [Strg]+[Shift]+Mausrad"),
        ("Größte Strichbreite (Standard 50 m, bis 5 km)", "Einstellungen → Zeichnen"),
    ])

EDIT = _section("Wählen", "", [
    ("Punkte · Kanten · Flächen", "{k:comp.point} {k:comp.edge} {k:comp.face}"),
    ("Punkte des aktiven Objekts zeigen: Objekt wählen", "Klick auf Linie"),
    ("Ersetzen · dazu · weg", "Klick · [Shift] · [Strg]"),
    ("Rechteck (Verdecktes nur mit X-Ray)", "Ziehen · auf einem Punkt [Shift]+Ziehen"),
    ("Punkt verschieben, parallel zum Bildschirm (gewählte gehen mit)", "Punkt ziehen"),
    ("Abbrechen · Auswahl aufheben (bleibt in Edit)", "[Esc]"),
    ("Zu einem anderen Objekt springen (bearbeiten)", "Doppelklick darauf"),
    ("Loop · Fläche samt Linien (am bearbeiteten Objekt)", "Doppelklick"),
    ("Verbunden: im Objekt · überall · Loop nach Netzfluss", "{k:select.linked} · {k:select.linked_all} · {k:select.loop}"),
    ("Punkte ziehen: Auto · Weich · Hart", "Leiste links"),
    ("Ausblenden · Isolieren · alles zeigen", "{k:hide.hide} · {k:hide.isolate} · {k:hide.unhide}"),
    ("Gewählte Flächen und Pinsellinien färben (Bleistift bleibt) · Färbung der Flächen zurücksetzen",
     "Farbwahl → Anwenden · [Shift]+Klick"),
    ("Bleistift ↔ Pinselstrich umwandeln", "Rechtsklick"),
]) + \
    _section("Bewegen", "", [
        ("Verschieben · Drehen · Skalieren", "{k:edit.translate} · {k:edit.rotate} · {k:edit.scale}"),
        ("Einrasten (fein mit [Shift])", "[Strg]"),
        ("Auf Punkt einrasten und verbinden", "{k:hold.vsnap} halten"),
        ("Nur die Auswahl, Nachbarn bleiben", "[Alt] beim Ziehen"),
        ("Pivot verschieben · Achsen: Welt → Lokal → Kamera", "{k:edit.axis_mode} · {k:view.space}"),
    ]) + \
    _section("Punkte und Kanten", "Linien sind verbunden, wenn sie sich einen Punkt teilen (gefüllter Punkt); ein "
             "offener Ring ist ein freies Ende.", [
                 ("Punkt einfügen · gleich verschieben", "[Strg]+Klick · [Strg]+Ziehen"),
                 ("Zwei Punkte gerade verbinden (mehrere: die Fläche zwischen ihren Kanten)", "{k:surface.fill}"),
                 ("Linie durch die gewählten Punkte: weich · gerade", "{k:surface.loft} · {k:surface.loft_straight}"),
                 ("Punkte auf ihrer Linie gleiten lassen", "{k:hold.slide} halten + ziehen"),
                 ("Durchsicht, um Verdecktes zu wählen", "{k:hold.seethrough} halten"),
                 ("<b>Härte</b> (an/aus): Ecke formen – Punkt: alle Linien knicken, Kante: die Querlinien knicken (Falte)", "{k:value.hardness}"),
                 ("Ganz hart · ganz weich", "{k:value.hard} · {k:value.soft}"),
                 ("<b>Glätten</b> (an/aus): anklicken, ziehen – Radius in Welt-Einheiten (1 mm–10 m), auf jedem Objekt gleich", "{k:value.smooth}"),
                 ("Auflösen (Form bleibt) · entfernen (glatt neu) · löschen (gerade Brücke)",
                  "{k:edit.delete} · {k:edit.remove} · {k:edit.delete_points}"),
                 ("Ecken abrunden ([F]: rund ↔ Fase)", "{k:surface.bevel}"),
                 ("Dicke der gewählten Linien", "[Strg]+Mausrad"),
             ]) + \
    _section("Ordnen", "", [
        ("Kopieren · Einfügen · Duplizieren · wiederholen", "{k:edit.copy} · {k:edit.paste} · {k:edit.duplicate} · {k:edit.duplicate_repeat}"),
        ("In eine andere Szene oder ein zweites Mule-Fenster kopieren: über dem Outliner einfügen (Brett-Elemente samt Bildern)",
         "{k:edit.copy} · {k:edit.paste}"),
        ("Auswahl in neues Objekt – Flächen, deren Linien alle umziehen, ziehen mit um", "{k:object.to_new_object}"),
        ("Mehrere Linienobjekte zusammenlegen (ihre Flächen stehen danach unter dem einen)", "Objekte wählen, {k:object.to_new_object}"),
        ("Aufräumen: verschweißen + zusammenführen · Pfeil: Doppeltes, Mehr", "Aufräumen oben"),
    ]) + \
    _section("Gruppen", "Wie in Cinema 4D: ein Null sammelt Objekte im Outliner und bewegt sie mit.", [
        ("Null aus der Auswahl", "{k:object.null}"),
        ("Gruppe auflösen (Objekte bleiben)", "{k:object.ungroup}"),
        ("Umhängen: auf ein Null ziehen · zurück: auf eine Rubrik", "Outliner"),
        ("Linien + gewählte Fläche/Objekte in eine neue Gruppe (am Ort der Linien)", "{k:object.to_new_object}"),
        ("Farbe eines Nulls (gilt darunter bis zum nächsten Null mit Farbe)", "Rechtsklick → Farbe"),
        ("Alles darunter auf-/zuklappen", "[Shift]+Klick auf den Pfeil"),
        ("Suchen · Namensspalte breiter ziehen", "Feld über dem Outliner · Kopfzeile"),
        ("Verbindlichkeit fürs Brief (Null: alles darunter)", "Spalte „Brief“ im Outliner"),
        ("Nur das Null bewegen", "{k:edit.axis_mode}"),
    ]) + \
    _section("Symmetrie und Array", "Generatoren: bearbeitet wird das Original, Spiegelung und Kopien folgen live "
             "(nur Anzeige).", [
        ("Symmetrie · Array aus der Auswahl (ohne: neues Stroke darin; übernimmt Lage des gewählten Nulls)", "Menü Objekt"),
        ("An/aus · Spiegelebene · behaltene Seite · Modus, Anzahl, Zufall", "Outliner, unter dem Generator"),
        ("Strich-Enden rasten an der Spiegelebene ein", "Magnet an"),
        ("Klick auf eine Kopie wählt ihren Generator", "Edit"),
        ("Pfad · Up-Linie (Entlang Linie): Linie wählen, übernehmen", "Outliner"),
        ("Konvertieren: echte Linien und Flächen (geschnitten, verschweißt)", "{k:object.convert}"),
    ])

SURFACES = _section("Flächen bauen", "Flächen entstehen aus Linien und folgen ihnen; die Linien auf einer Fläche "
                    "formen sie.", [
                        ("Fläche aus gewählten Linien", "{k:surface.fill}"),
                        ("Loft: weich · gerade · ringförmig · Kurvenfläche erzwingen", "{k:surface.loft} · {k:surface.loft_straight} · {k:surface.loft_ring} · {k:surface.patch}"),
                        ("Loft teilen", "{k:surface.split_loft}"),
                        ("Linie von Rand zu Rand: Netzlinie, die Fläche geht genau und rund durch sie", "automatisch"),
                        ("Extrudieren (Achse: [X] [Y] [Z] [N]) – Linie an jedem Punkt ab 5° Knick, ab 15° eigene Wände", "{k:surface.extrude}"),
                        ("Fläche extrudieren: sie wandert nach oben", "Flächenmodus, {k:surface.extrude}"),
                        ("Fläche bewegen: alle ihre Linien und ihre Malerei wandern mit", "Fläche wählen, Gizmo"),
                    ]) + \
    _section("Aussehen", "Flächen decken wie echte Flächen; ihr Material ist nur Darstellung.", [
        ("Material", "Klick in die Material-Spalte im Outliner"),
        ("Hilfsfläche (eingefroren, nur Gizmo bewegt sie) · Transparenz · Auflösung", "Pfeil vor der Fläche"),
        ("Material-Maßstab", "Rechtsklick auf Durchsicht"),
        ("Licht: gezeichnet oder realistisch (Meshes), Belichtung", "Rechtsklick auf Licht"),
        ("HDRI als Licht, wahlweise als Hintergrund, drehen", "Rechtsklick auf Licht → HDRI"),
        ("Einfärben · zurück", "Zeichnen: {k:draw.colorize} · {k:draw.colorize_reset}"),
    ])

NOTES = _section("Notizen", "Kurze Überschriften im Raum – Prompts für später. Immer aufrecht.", [
    ("Neue Notiz: an einer Linie oder im Leeren", "Doppelklick"),
    ("Umbenennen · drehen · löschen", "{k:notes.rename} · {k:notes.rotate} · {k:notes.delete}"),
    ("Verschieben ([Shift]: senkrecht)", "Ziehen"),
    ("Weitere Hinweislinie: vom Ring unten links ziehen", "Ziehen"),
    ("Größe, mit Kamera drehen, lösen", "Rechtsklick"),
    ("Krake: Ankerpunkt mit Krake (magenta mit Ring, an der gewählten Notiz) anklicken – seine Arme erscheinen (nochmal: aus)", "Klick"),
    ("Krake: vom angeklickten Ankerpunkt auf gleichartige Teile ziehen", "[Shift] + Ziehen"),
    ("Krake: Teil im Viewport dazu / wieder heraus (Notiz bzw. Ankerpunkt gewählt)", "[Shift] + Klick"),
    ("Krake: die ganze Gruppe (Null) des angeklickten Teils dazu", "[Strg] + [Shift] + Klick"),
    ("Krake: gewählte Objekte/Linien an den Anker · Arm entfernen · leeren", "Rechtsklick · {k:notes.delete} am Ring"),
    ("Gewählte Notiz: verbundene Teile leuchten magenta · nur die eines Ankers ([Esc]: alle)", "Klick auf Ankerpunkt"),
    ("Von Flächen Verdecktes fehlt (Modus Notizen: blass, X-Ray: alles)", "–"),
]) + \
    _section("Notizbrett", "Text und Bilder zur Notiz (Lokal) oder zur Szene (Global), Panel unter dem Outliner.", [
        ("Groß öffnen", "⤢"),
        ("Anheften: Brett bleibt in jedem Modus sichtbar (Referenz beim Zeichnen, Malen, Edit)", "📌 · Menü Fenster"),
        ("Ansicht als Bild einfügen (an der Notiz oder im Brett) · zurückfliegen", "Kamera · Doppelklick aufs Bild"),
        ("Malen: Stift · Radierer · aus (Farbe: Punkte oben im Brett)", "{k:board.pen} · {k:board.eraser} · [Esc] / ✎"),
        ("Pinselbreite im Brett (gleich bei jedem Zoom; Strg+Mausrad auf Bild/Text ohne Malen: skalieren)", "[Strg] + Mausrad / rechte Maustaste ziehen"),
        ("Dicke der Striche im Brett (gewählte, sonst alle)", "[Strg] + [Shift] + Mausrad / rechte Maustaste ziehen"),
        ("Pfeil von Beschriftung auf Bild: Verbindung leuchtet kurz nach dem Absetzen auf (gewählter Strich: dauerhaft)", "Stift"),
        ("Backdrop: Rahmen mit Titel um die Auswahl – am Reiter verschieben (Inhalt wandert mit), im Brief ein Abschnitt", "{k:board.backdrop} · ▭"),
        ("Auto-Backdrops: Rahmen um alles, was nah beieinander liegt", "{k:board.auto_backdrops} · Rechtsklick ▭"),
        ("Gerade / Kreis / Rechteck / Bogen: am Strichende stillhalten", "halten"),
        ("Ganze Striche radieren", "[Strg]+[Shift] + Radierer"),
        ("Bild/Text einfügen (auch Bild aus dem Browser) · Dateien hineinziehen", "{k:board.paste} · Drag & Drop"),
        ("Gewählte Elemente von Brett zu Brett: kopieren · ausschneiden · einfügen (Global ↔ Lokal)",
         "{k:board.copy} · {k:board.cut} · {k:board.paste}"),
        ("Video hineinziehen (Pfeile und Unterschriften wie bei Bildern): Knopf/[Leertaste] spielt, Zeitleiste ziehen · Rechtsklick: Standbild", "Drag & Drop"),
        ("Bild/Text skalieren (Bilder liegen immer unter den Strichen)", "Ecke ziehen · [Strg]+Mausrad"),
        ("Screenshots neu aufnehmen (fehlende, sonst alle; gleiche Kamera und Format, Darstellung wie eingestellt)", "↻ (oben im Brett)"),
        ("Einen Screenshot neu aufnehmen (Shift: aus der jetzigen Ansicht)", "↻ oben rechts am Bild"),
        ("Rückgängig · Wiederholen (gemeinsam mit dem 3D-View)", "{k:board.undo} · {k:board.redo}"),
        ("Zoomen · verschieben", "Mausrad / [Alt]+[RMB] · [MMB]"),
    ])

TIMING = _section("Shots (Prototyp)", "Zeitliche Abläufe zeigen, ohne zu animieren: Zeichnungen gelten, bis die nächste kommt, Kameras springen von Stellung zu Stellung. Shot-Notizen funktionieren wie Notizen – mit eigenem Panel Shots (Lokal/Global).", [
    ("Flipbook-Ebene anlegen (nur in Shots; nur hier bemalbar)", "{k:view.new_plane}"),
    ("Flipbook-Ebene samt allen Zeichnungen bewegen · drehen · skalieren (Gizmo; kein Mausrad) · Gizmo weg", "{k:shots.translate} {k:shots.rotate} {k:shots.scale} · [Esc]"),
    ("Frame · erster/letzter · nächste/vorige Zeichnung", "{k:shots.prev_frame} {k:shots.next_frame} · {k:shots.first_frame} {k:shots.last_frame} · {k:shots.next_key} {k:shots.prev_key}"),
    ("Malen/Radieren bei einem Frame: in seiner Zeichnung – gibt es keine, wird die geltende kopiert (weitermalen)", "Stift / Pinsel / Radierer"),
    ("Leere Zeichnung · Zeichnung löschen", "Timeline"),
    ("Zeichnung verschieben (Timing ändern) · löschen", "Raute ziehen · Rechtsklick"),
    ("Onion-Skin (vorige Zeichnung 30 %, nächste angedeutet) · abspielen (jeder Frame)", "{k:shots.onion} · {k:shots.play}"),
    ("Shot-Notiz anlegen (an einer Zeichnung: daran angeheftet) · anklicken: ihr Brett im Panel Shots", "Doppelklick · Klick"),
    ("Shot-Notiz verschieben · Hinweislinie zu weiteren Ebenen · löschen", "ziehen · am Ring ziehen · {k:notes.delete}"),
    ("Globale Shot-Notiz (für alle Shots)", "Panel Shots → Global"),
    ("Neue Kamera aus der Ansicht (ihr Bild kommt ins Brett)", "🎥 im Brett / an der Notiz"),
    ("Kamera wählen · durchschauen · verlassen", "Klick aufs Symbol · Doppelklick (Symbol, Bild) / 👁 · [Esc]"),
    ("Jede Stellung ist ein Bild im Brett, darunter ihre Einstellungen: Farbe, Name, Frame, Brennweite", "Leiste unterm Bild"),
    ("In der Kamera: Stellung ändern (keine Fahrt) · neue Stellung ab hier (Fahrt, neues Bild)", "⟲ · ➜"),
    ("Brennweite der Stellung (hält den Ausschnitt; [Alt]: reiner Zoom) · Stellung löschen", "Regler · Bild löschen"),
    ("Frame der Stellung · Symbolgröße · Bild neu aufnehmen", "Rechtsklick auf „ab F…“ · Rechtsklick aufs Bild · ↻"),
    ("Export: Kameras gestuft oder linear (Brief- und USD-Dialog), im Brief der Teil Shots mit Bildern und Brettern", "{k:brief.export} · {k:file.export_usd}"),
])

VIEW = _section("Oben rechts", "", [
    ("Notizen ein-/ausblenden", "Notizen-Knopf oben rechts"),
    ("Zeichenhilfen (aus: Ergebnis roh, ohne Ebenen und Hilfsflächen)", "Zeichenhilfen-Icon"),
    ("Durchsicht (X-Ray) – Meshes mit allen Schichten; Rechtsklick: Deckkraft", "Knopf oben rechts"),
    ("Drahtgitter in der Durchsicht dazuschalten – alle Kanten; Rechtsklick: Deckkraft", "Knopf oben rechts"),
    ("Linien, Farblinien, Malerei, Flächen einzeln ausblenden", "Ein-/Ausblenden-Icon"),
    ("Importe mit Proxys: Render- oder Proxy-Form zeigen (je Import: Rechtsklick im Outliner)", "Schalter „Importe: Render | Proxy“ oben rechts"),
    ("Farbansicht ↔ Schwarz-Weiß · Color Compress", "Knopf oben rechts · Einstellungen → Viewport"),
    ("Look der Ansicht: hell, dunkel oder Himmel", "Look oben rechts"),
    ("Auflösung aller Flächen (Viewport-Qualität, als Zahl)", "Ansicht → Auflösung aller Flächen"),
    ("Neueste laden: geänderte Importe und neue Live-Lieferungen", "Download-Knopf im Review · Neu-laden-Symbol im Outliner"),
    ("Bleistiftfarbe (hell) und Kreidefarbe (dunkel)", "Einstellungen → Viewport"),
    ("Unten im Viewport: aktives Werkzeug und Schalter", "–"),
    ("Sprache der Oberfläche (Deutsch/English, gilt nach dem Neustart)", "Einstellungen → Oberfläche"),
    ("Einstellungen: Oberfläche, Viewport, Eingabe, Tastenkürzel, Zeichnen, Dateien, Brief & KI, System – mit Suche",
     "{k:app.preferences}"),
    ("Wo Mule Daten, Einstellungen und Sicherungen ablegt – mit Größe; Mule ganz entfernen", "Hilfe → Wo Mule Dateien ablegt …"),
]) + \
    _section("Licht", "Eine Sonne, reine Darstellung – Linien, Flächen und importierte Meshes werfen und empfangen Schatten.", [
        ("Licht an/aus", "Knopf unter dem Achsen-Gizmo"),
        ("Sonne setzen: Himmelsscheibe unten rechts", "Knopf darunter"),
        ("Licht-Stufen (3 … fließend; je weniger Stufen, desto stärker werden kleine Wellen geglättet)", "Rechtsklick aufs Licht-Icon"),
        ("Atmosphäre: Dunst nach Entfernung und Höhe über allem in der Ansicht", "Knopf unter dem Sonnen-Knopf"),
        ("Atmosphäre-Voreinstellungen und Regler: Sichtweite, Dunsthöhe, Beginn, Stärke, Sonnenschein",
         "Rechtsklick aufs Atmosphäre-Icon"),
    ])

KEYS = KEYS_MARK  # made from the keymap (keys_html), with the keys as bound now

TABS = (("Start", START), ("Zeichnen", DRAW), ("Edit", EDIT), ("Flächen", SURFACES), ("Notizen", NOTES),
        ("Shots", TIMING), ("Ansicht", VIEW), ("Tasten", KEYS))

STYLE = f"""
QTabWidget::pane {{ border: none; border-top: 1px solid {ui.LINE}; }}
QTabBar::tab {{ background: transparent; color: {ui.TEXT_DIM}; padding: 7px 16px; border: none;
               border-bottom: 2px solid transparent; }}
QTabBar::tab:hover {{ color: {ui.TEXT}; }}
QTabBar::tab:selected {{ color: {ui.ACCENT}; border-bottom: 2px solid {ui.ACCENT}; }}
QTextBrowser {{ background: {ui.PANEL}; border: none; padding: 14px 22px; }}
"""


def _tabs():
    """Tabs in the UI language."""
    if i18n.LANG == "en":
        from .manual_en import TABS as english
        return english
    return TABS


class ManualWindow(QWidget):
    """Own window next to the drawing (not modal: one can keep working)."""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle(tr("Mule Create – Manual"))
        self.setStyleSheet(STYLE)
        self.resize(720, 620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        # first thing in the manual: the introduction in pictures and the way to the AI handbook
        top = QHBoxLayout()
        top.setContentsMargins(10, 8, 10, 4)
        self.intro_button = QPushButton(tr("▶  Introduction in pictures"))
        self.intro_button.setStyleSheet(f"QPushButton {{ background: {ui.ACCENT}; color: {ui.BG}; font-weight: 600; "
                                        f"border: 0; border-radius: 5px; padding: 7px 16px; }}")
        self.intro_button.clicked.connect(self._open_intro)  # bound methods, no lambda holding self: no cycle
        self.ai_button = QPushButton(tr("Ask your own AI (AI_HANDBOOK.md)"))
        self.ai_button.clicked.connect(self._open_ai_handbook)
        top.addWidget(self.intro_button)
        top.addWidget(self.ai_button)
        top.addStretch(1)
        lay.addLayout(top)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        for title, html in tabs():
            page = QTextBrowser()
            page.document().setDefaultStyleSheet(CSS)
            page.setHtml(f"<body>{html}</body>")
            self.tabs.addTab(page, title.replace("&", "&&"))  # & would otherwise be swallowed as a shortcut marker
        lay.addWidget(self.tabs)
        keymap.signals.changed.connect(self.render)  # a key rebound: the manual shows the new key

    def render(self):
        """Fill the tabs anew (the keys as bound now)."""
        for i, (_title, html) in enumerate(tabs()):
            page = self.tabs.widget(i)
            pos = page.verticalScrollBar().value()
            page.setHtml(f"<body>{html}</body>")
            page.verticalScrollBar().setValue(pos)

    def _open_intro(self):
        from . import intro
        intro.show_intro(self.parent() or self)

    def _open_ai_handbook(self):
        from . import intro
        intro.show_ai_handbook(self)

    def open_at(self, title):
        """Show and jump to tab title (e.g. that of the current mode)."""
        names = [t for t, _ in _tabs()]
        if title in names:
            self.tabs.setCurrentIndex(names.index(title))
        self.show()
        self.raise_()
        self.activateWindow()
