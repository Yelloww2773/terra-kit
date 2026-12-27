"""(c) Oliver Bedernik · Terra-Kit 4.1 · atlas.py

Atlas: die Terrae eines Chats als ein Buch (Sammelband, PDF), nahtlos vereinigt. Jede Terra ist ein Teil (I, II, III …):
kein eigenes Titelblatt, sondern ein Auftakt über ihrer ersten Provinz; die Provinzen sind durch den Band gezählt
(Provinzkopf „Provinz VIII (II A)“: Zählung im Band, Teil und Code der Terra); ein gemeinsames Repetitorium am Ende
wiederholt jeden Teil für sich. Gesetzt mit denselben Bausteinen wie das Einzelwerk (skript.py). Für den ganzen Band
gelten Titelseite, Impressum mit Bestandsverzeichnis, Gesamtinhalt, Zum Gebrauch, Abkürzungen, Abbildungsverzeichnis,
Quellenverzeichnis und Sachregister. Seiten werden durchgezählt; Querverweise tragen die Seitenzahl.

Verweise: innerhalb eines Teils wie im Einzelwerk („→ B3, S 147“); auf einen anderen Teil des Atlas mit Teilziffer
(„→ II B3, S 214“), aus [[KURZ:B3]] mit dem Kurzzeichen der Terra. Abbildungen und Tabellen je Teil gezählt („Abb II.3“).
Daumenregister: ein Reiter je Teil, darin der Buchstabe des laufenden Kapitels in dessen Provinzfarbe (im Repetitorium L).

Satz: Zuerst wird jede Terra für sich umbrochen (Umbruchplan, zwischengespeichert in <aus>/atlas_cache); der Atlas
übernimmt die Pläne aller Teile als Startplan und korrigiert nur noch, was sich im Band ändert. Ändert sich eine Terra,
wird nur sie neu umbrochen. Der Plan des fertigen Bandes wird ebenfalls gespeichert; ein Neusatz ohne Änderung beginnt mit ihm.

Aufruf:  python3 atlas.py atlas.json [--aus ORDNER] [--nur-pruefen] [--laeufe N] [--neu]
Ergebnis: <Titel>_v<Version>_<JJJJ-MM>.pdf, dazu _bericht.json, _kontakt.png, nahtliste.md
"""
import argparse
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parent
sys.path.insert(0, str(KIT))
import satz  # noqa: E402
import skript as B  # noqa: E402
from satz import esc, NBSP  # noqa: E402
from diagramm import FARBEN  # noqa: E402

VERSION = satz.VERSION
def roemisch(n):
    """Ganze Zahl → römische Ziffer (Provinzen werden im Atlas durchgezählt, auch über XII hinaus)."""
    out = ""
    for wert, z in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
                    (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= wert:
            out, n = out + z, n - wert
    return out
TITELEI_ZIELE = {"t-impressum", "t-vorwort", "t-inhalt", "t-gebrauch", "t-abk", "t-abbildungen", "t-quellen", "t-register"}
STAND_ABSTAND_MONATE = 3  # weiter auseinander liegende Stände der Teile: Warnung
TEIL_FARBE = FARBEN["tinte"][0]  # Reiter der Teile im Daumenregister; die Kapitelmarke darin trägt die Provinzfarbe


# ── Teile ─────────────────────────────────────────────────────────────
class Teil:
    """Eine Terra im Atlas. vor: Präfix der Sprungziele (t2-), b: Präfix der Satzschlüssel (2:)."""

    def __init__(self, nr, werk, datei):
        self.nr, self.roem, self.werk, self.datei = nr, roemisch(nr), werk, datei
        self.vor, self.b = f"t{nr}-", f"{nr}:"
        m = werk["meta"]
        self.kurz = m.get("kurz") or m["titel"].split()[-1][:3].upper()  # wie anki.py
        self.codes = {a["code"] for a in B.alle_abschnitte(werk)} | {f'{k["code"]}U' for k in werk["kapitel"] if k.get("abschluss")}
        self.s = None

    def farben(self):
        """Kapitelbuchstabe → dunkle Provinzfarbe (aus meta.provinzen, sonst nach Position); L in Tinte."""
        prov = {p["code"]: p["farbe"] for p in self.werk["meta"].get("provinzen", [])}
        out = {k["code"]: FARBEN[prov.get(k["code"], B.KAPITELFARBE.get(k["code"], "petrol"))][0] for k in self.werk["kapitel"]}
        out["L"] = FARBEN["tinte"][0]
        return out


def teilplan(plan, t):
    """Ausschnitt des Atlasplans für einen Teil, Schlüssel ohne Teilpräfix (so setzt skript.py die Kapitel)."""
    n = len(t.b)
    return {"gleiten": {k[n:]: v for k, v in plan.get("gleiten", {}).items() if k.startswith(t.b)},
            "umbruch": {k[n:] for k in plan.get("umbruch", ()) if k.startswith(t.b)},
            "laufweite": {k[n:]: v for k, v in plan.get("laufweite", {}).items() if k.startswith(t.b)},
            "anker": plan.get("anker", {})}


def mit_praefix(plan, t):
    """Umbruchplan einer Terra (Einzelsatz) → Schlüssel mit Teilpräfix für den Atlas."""
    return {"gleiten": {t.b + k: v for k, v in plan.get("gleiten", {}).items()},
            "umbruch": [t.b + k for k in plan.get("umbruch", [])],
            "laufweite": {t.b + k: v for k, v in plan.get("laufweite", {}).items()}}


def umschreiben(h, t, rb_versatz):
    """HTML eines Teils für den Band: Sprungziele und Verweise erhalten das Teilpräfix (t2-), Satzschlüssel das
    Schlüsselpräfix (2:), Randbelege fortlaufende Nummern. Ziele der Titelei und des Quellenverzeichnisses bleiben."""
    v = t.vor

    def ziel(x):
        return x if x.startswith("q-") or x in TITELEI_ZIELE else v + x
    h = re.sub(r'(?<=\s)id="rb-(\d+)"', lambda m: f'id="rb-{int(m.group(1)) + rb_versatz}"', h)
    h = re.sub(r'(?<=\s)data-rb="(\d+)"', lambda m: f'data-rb="{int(m.group(1)) + rb_versatz}"', h)
    h = re.sub(r'(?<=\s)id="(?!rb-\d)([^"]+)"', lambda m: f'id="{ziel(m.group(1))}"', h)
    h = re.sub(r'(?<=\s)((?:xlink:)?href)="#([^"]+)"', lambda m: f'{m.group(1)}="#{ziel(m.group(2))}"', h)
    h = re.sub(r"url\(#([^)]+)\)", lambda m: f"url(#{ziel(m.group(1))})", h)
    h = re.sub(r'(?<=\s)data-ziel="([^"]+)"', lambda m: f'data-ziel="{ziel(m.group(1))}"', h)
    h = re.sub(r'(?<=\s)data-(b|code)="([^"]*)"', lambda m: f'data-{m.group(1)}="' + " ".join(t.b + x for x in m.group(2).split()) + '"', h)
    return h.replace('<section class="kapitel', f'<section data-teil="{t.nr}" class="kapitel')


def fremdverweise(h, teile):
    """[[KURZ:B3]] auf eine Terra dieses Atlas → anklickbarer Verweis mit Teilziffer und Seitenzahl („II B3, S 214“).
    Verweise auf Terrae außerhalb des Atlas bleiben Sigle und Code."""
    nach_kurz = {t.kurz: t for t in teile}

    def ersetzen(m):
        t, code = nach_kurz.get(m.group(1)), m.group(2)
        if not t or code not in t.codes:
            return m.group(0)
        return f'<a class="vw" href="#{t.vor}k-{code}">{t.roem}{NBSP}{code}</a>'
    return re.sub(r'<span class="vw-ext">([A-Z]{2,5})' + NBSP + r'([A-GL][1-9][0-9]?U?)</span>', ersetzen, h)


# ── Prüfung und Zusammenführung ──────────────────────────────────────
def laden(atlas_pfad):
    """atlas.json und die werk.json der Terrae → (Atlas, Teile, Fehler, Warnungen, Hinweise)."""
    import jsonschema
    pfad = Path(atlas_pfad).resolve()
    atlas = json.loads(pfad.read_text(encoding="utf-8"))
    schema = json.loads((KIT / "schema_atlas.json").read_text(encoding="utf-8"))
    fehler = [f'atlas.json {"/".join(str(x) for x in e.absolute_path) or "(Wurzel)"}: {e.message}'
              for e in sorted(jsonschema.Draft202012Validator(schema).iter_errors(atlas), key=lambda e: list(e.absolute_path))]
    warn, hinweise, teile = [], [], []
    if fehler:
        return atlas, teile, fehler, warn, hinweise
    gesehen = set()
    for i, e in enumerate(atlas["terrae"], 1):
        datei = (pfad.parent / e["datei"]).resolve()
        if datei in gesehen:
            fehler.append(f"Terra doppelt im Atlas: {e['datei']}")
            continue
        gesehen.add(datei)
        if not datei.exists():
            fehler.append(f"Teil {roemisch(i)}: Datei fehlt: {e['datei']} (werk.json im Chat anhängen)")
            continue
        werk = json.loads(datei.read_text(encoding="utf-8"))
        if str(werk.get("standard", "")) != "4.0":
            fehler.append(f"Teil {roemisch(i)}: {e['datei']} ist kein Werk nach Standard 4.0 (Werke 3.x zuerst mit umsetzen.py überführen)")
            continue
        f, w = B.pruefe(werk, datei.parent)
        fehler += [f"Teil {roemisch(i)}: {x}" for x in f]
        warn += [f"Teil {roemisch(i)}: {x}" for x in w]
        teile.append(Teil(i, werk, datei))
    if fehler:
        return atlas, teile, fehler, warn, hinweise
    kurz = {}
    for t in teile:
        kurz.setdefault(t.kurz, []).append(t.roem)
    for k, rs in kurz.items():
        if len(rs) > 1:
            warn.append(f"Kurzzeichen {k} in den Teilen {', '.join(rs)}: Verweise [[{k}:…]] sind nicht eindeutig (meta.kurz setzen)")
    stände = sorted(t.werk["meta"]["stand"] for t in teile)
    monate = lambda s: int(s[:4]) * 12 + int(s[5:7])
    if monate(stände[-1]) - monate(stände[0]) > STAND_ABSTAND_MONATE:
        warn.append(f"Stände der Teile liegen mehr als {STAND_ABSTAND_MONATE} Monate auseinander ({stände[0]} bis {stände[-1]}); ältere Teile auf Aktualität prüfen")
    for t in teile:  # Verweise auf eine Terra des Atlas mit unbekanntem Code
        nach_kurz = {x.kurz: x for x in teile}
        for ort, text in B.texte(t.werk):
            for k, code in re.findall(r"\[\[([A-Z]{2,5}):([A-GL][1-9][0-9]?)\]\]", text):
                if k in nach_kurz and code not in nach_kurz[k].codes:
                    fehler.append(f"Teil {t.roem} {ort}: Verweis [[{k}:{code}]] zielt auf Teil {nach_kurz[k].roem}, dort gibt es {code} nicht")
    return atlas, teile, fehler, warn, hinweise


def abkuerzungen_vereinigen(teile, warn, hinweise):
    """Abkürzungen aller Teile; gleiche Abkürzung mit abweichender Bedeutung: die ausführlichere, wenn sie die andere
    enthält (Hinweis), sonst beide Bedeutungen mit Teilziffer (Warnung)."""
    out = {}
    for t in teile:
        for a, b in t.werk.get("abkuerzungen", []):
            if a not in out:
                out[a] = (b, t.roem)
                continue
            alt, r = out[a]
            if alt == b or alt.startswith(b):
                continue
            if b.startswith(alt):
                out[a] = (b, r)
                hinweise.append(f"Abkürzung {a}: ausführlichere Bedeutung aus Teil {t.roem} übernommen")
                continue
            out[a] = (f"{alt}; in Teil {t.roem}: {b}", r)
            warn.append(f"Abkürzung {a} bedeutet in Teil {r} „{alt}“, in Teil {t.roem} „{b}“")
    return [[a, b] for a, (b, _) in out.items()]


def _jahre(q):
    text = " ".join(str(v) for k, v in q.items() if k not in ("kurz", "abruf", "sigle", "rand", "fn"))
    return set(re.findall(r"\b(1[89]\d\d|20\d\d)\b", text)), set(re.findall(r"(\d+)\.\s?Aufl", text))


def quellen_vereinigen(teile, warn, hinweise):
    """Quellen aller Teile, zusammengeführt nach Kurzzitat. Weichen die Angaben ab, gilt die vollständigere (mehr Felder,
    etwa Adresse und Abrufdatum), bei Gleichstand die frühere in Buchreihenfolge: Hinweis. Abweichende Jahre oder
    Auflagen: Warnung (dieselbe Auflage verwenden)."""
    out, herkunft = {}, {}
    for t in teile:
        for q in t.werk["quellen"]:
            k = q["kurz"]
            if k not in out:
                out[k], herkunft[k] = q, t
                continue
            a = {x: y for x, y in out[k].items() if x not in ("sigle", "rand", "fn")}
            b = {x: y for x, y in q.items() if x not in ("sigle", "rand", "fn")}
            if a == b:
                continue
            if _jahre(out[k]) != _jahre(q) and any(_jahre(q)) and any(_jahre(out[k])):
                warn.append(f"Quelle {k}: Jahr oder Auflage weicht zwischen Teil {herkunft[k].roem} und Teil {t.roem} ab; dieselbe Auflage verwenden")
            if len(b) > len(a):
                hinweise.append(f"Quelle {k}: Angaben weichen ab; verwendet wird die vollständigere aus Teil {t.roem}")
                out[k], herkunft[k] = q, t
            else:
                hinweise.append(f"Quelle {k}: Angaben weichen ab; verwendet wird die aus Teil {herkunft[k].roem}")
    return out, herkunft


# ── Bausteine des Bandes ─────────────────────────────────────────────
class Atlas:
    """Der Band: Teile, gemeinsame Angaben, Rahmen für Kopf- und Fußzeilen. Dient setze() als werk_ref."""

    def __init__(self, atlas, teile, warn, hinweise):
        self.atlas, self.teile = atlas, teile
        m = atlas["meta"]
        self.stand = sorted(t.werk["meta"]["stand"] for t in teile)[0]  # maßgeblich: der älteste Teil
        arten = {t.werk["modul"].get("stand_art", "Stand") for t in teile}
        self.stand_art = arten.pop() if len(arten) == 1 else "Stand"
        doms = {t.werk["modul"]["domaene"] for t in teile}
        self.domaene = doms.pop() if len(doms) == 1 else ("gemischt" if doms & set(satz.JURISTISCH) else sorted(doms)[0])
        stile = [satz.zitierstil(t.werk) for t in teile]
        self.stil = max(set(stile), key=stile.count)
        self.abk = abkuerzungen_vereinigen(teile, warn, hinweise)
        self.quellen, self.quellen_herkunft = quellen_vereinigen(teile, warn, hinweise)
        self.pseudo = {"meta": {**m, "stand": self.stand}, "modul": {"stand_art": self.stand_art, "domaene": self.domaene, "zitierstil": self.stil,
                                                                     "primaerquelle": teile[0].werk["modul"]["primaerquelle"]},
                       "kapitel": [k for t in teile for k in t.werk["kapitel"]], "quellen": list(self.quellen.values()),
                       "abkuerzungen": self.abk}
        self.rahmen = {"titel": esc(m["titel"]), "untertitel": esc(m["untertitel"]), "stand": esc(self.stand_text()), "provinzen": [],
                       "teile": [{"nr": t.roem, "titel": esc(t.werk["meta"]["titel"]), "dunkel": TEIL_FARBE, "provinzen": t.farben()} for t in teile]}
        self.randbelege, self.seitenformat = [], []

    def stand_text(self):
        j, mo = self.stand.split("-")
        return f"{self.stand_art} {B.MONATE[int(mo) - 1]} {j}"

    def teil_von(self, bid):
        nr, _, rest = bid.partition(":")
        return (self.teile[int(nr) - 1], rest) if nr.isdigit() and rest and int(nr) <= len(self.teile) else (None, bid)

    def gleiten_erlaubt(self, plan, bid):
        t, rest = self.teil_von(bid)
        if not t:
            return False
        kap = next((k for k in t.werk["kapitel"] + [B.rep_kapitel(t.werk)] if k and rest.startswith(k["code"])), None)
        return bool(kap) and B.gleiten_moeglich(kap, teilplan(plan, t), rest)

    def kapitel_schluessel(self, bid):
        t, rest = self.teil_von(bid)
        return (t.nr if t else 0, rest[:1])


def titelseite(A):
    """Titelseite des Bandes wie die der Terrae: Standard „siegel“ (Plakette aus dem Titel des Atlas oder meta.siegel_saat), die Legende
    nach Teilen mit den durchgezählten Provinzen; wahlweise „band-relief“ mit dem Register der Teile."""
    m = A.atlas["meta"]
    if m.get("titelseite") == "band-relief":
        zeilen = "".join(
            f'<a class="tb-reiter" href="#teil-{t.nr}" style="--p:{TEIL_FARBE}"><span class="tb-etikett"><b>Teil {t.roem} · {esc(t.werk["meta"]["titel"])}</b>'
            f'<span>{esc(t.werk["meta"]["untertitel"])}</span></span><span class="tb-daumen">{t.roem}</span></a>' for t in A.teile)
        return B.titel_band_veredelt(A.pseudo, register=f'<nav class="tb-register" aria-label="Teile">{zeilen}</nav>')
    eintraege = []
    for t in A.teile:
        f = t.farben()
        for i, k in enumerate(t.werk["kapitel"]):
            eintraege.append((f'Teil {t.roem} · {t.werk["meta"]["titel"]}' if i == 0 else None, k["nr"], k["name_de"], f[k["code"]], f'{t.vor}p-{k["code"]}'))
    return B.titel_siegel(A.pseudo, legende=B.siegel_legende(eintraege, "Teile und Provinzen"))


def impressum(A):
    """Impressum: Motto (falls angegeben), Werkzeile, Bestandsverzeichnis der Teile, Haftung, Sprachgebrauch, Zitiervorschlag."""
    m, mt = A.atlas["meta"], A.atlas.get("motto")
    t0 = A.teile[0]
    erste = t0.werk["kapitel"][0]["abschnitte"][0]["code"]
    jahr = A.stand[:4]
    bestand = "".join(f'<li><b>Teil {t.roem}</b> {esc(t.werk["meta"]["titel"])}. {esc(t.werk["meta"]["untertitel"])}. '
                      f'Version {esc(t.werk["meta"]["version"])}, {B.stand_text(t.werk)}.</li>' for t in A.teile)
    zeilen = [
        f'<b>{esc(m["titel"])}</b>. {esc(m["untertitel"])}. Version {esc(m["version"])}, {A.stand_text()}.'
        + (f' Zur Lehrveranstaltung {esc(satz.ohne_kursnummer(m["lehrveranstaltung"]))}.' if m.get("lehrveranstaltung") else ""),
        f'Der Band vereinigt {len(A.teile)} Terrae; jede gilt in ihrer eigenen Fassung und mit ihrem eigenen Stand. '
        f'Maßgeblich für den Band ist der älteste Stand.<ul class="bestand">{bestand}</ul>',
        f'Alle Angaben ohne Gewähr. Der Band dient dem Studium{satz.HAFTUNG.get(A.domaene, "")}.',
        B.sprachgebrauch(A.domaene),
        f'<b>Zitiervorschlag:</b> <i>Bedernik</i>, {esc(m["titel"])} ({jahr}) Teil I, {erste}.',
        'Quellen und Entstehung: siehe Quellenverzeichnis, Seite <a class="sz" href="#t-quellen"></a>.',
        f'Satz: Terra-Kit {VERSION} (Atlas); Schriften Cormorant Garamond, Spectral und Alegreya Sans.',
        f'<b>© Oliver Bedernik, {esc(m.get("ort", "Wien"))} {jahr}.</b> Alle Rechte vorbehalten.']
    ep = (f'<div class="epigraph"><div class="ep-lat">{satz.md(mt["lat"], latein=True)}</div><div class="ep-de">{satz.md(mt["de"])}</div>'
          f'<div class="ep-st">{satz.md(mt["stelle"], latein=True)}</div></div>') if mt else '<div class="epigraph"></div>'
    return (f'<section class="titelei-seite impressum-seite" id="t-impressum">{ep}'
            '<div class="impressum">' + "".join(f"<p>{z}</p>" for z in zeilen) + "</div></section>")


def vorwort(A):
    absaetze = A.atlas.get("vorwort")
    if not absaetze:
        return ""
    m = A.atlas["meta"]
    j, mo = A.stand.split("-")
    return ('<section class="titelei-seite vorwort-seite" id="t-vorwort"><div class="titelzeile"><div class="tz-ober">Titelei</div>'
            '<h1 class="teil">Vorwort</h1></div><div class="vorwort">' + "".join(f"<p>{satz.md(p)}</p>" for p in absaetze)
            + f'<p class="gruss">Oliver Bedernik, {esc(m.get("ort", "Wien"))}, im {B.MONATE[int(mo) - 1]} {j}</p></div></section>')


def inhalt(A):
    """Gesamtinhalt in zwei Stufen: Teile mit ihren Provinzen und dem Repetitorium; Abschnitte stehen im Provinzkopf."""
    vorn = (B._toczeile("t-vorwort", "Vorwort") if A.atlas.get("vorwort") else "") + B._toczeile("t-gebrauch", "Zum Gebrauch") + B._toczeile("t-abk", "Abkürzungen und Zitierweise")
    karten = [f'<div class="tocp tocv farbe-grau"><table>{vorn}</table></div>']
    hoehen = [vorn.count("<tr>") * 6.6 + 4.6]
    for t in A.teile:
        w, f = t.werk, t.farben()
        zeilen = [B._toczeile(f'{t.vor}p-{k["code"]}', f'{esc(k["nr"])}{NBSP}·{NBSP}{esc(k.get("name_lat", k["name_de"]))}', f'<i style="--k:{f[k["code"]]}">{k["code"]}</i>')
                  for k in w["kapitel"]]
        karten.append(f'<div class="tocp atlas-teil" style="--p:{TEIL_FARBE};--p-hell:{FARBEN["tinte"][2]}"><div class="k"><span class="pchip">Teil {t.roem}</span>'
                      f'<a class="pt" href="#teil-{t.nr}">{esc(w["meta"]["titel"])}</a><div class="pd">{esc(w["meta"]["untertitel"])}</div>'
                      f'<span class="n"><a class="sz" href="#teil-{t.nr}"></a></span></div><table>{"".join(zeilen)}</table></div>')
        hoehen.append(21 + 4.6 + B._zeilen_mm([f'{k["nr"]} · {k.get("name_lat", k["name_de"])}' for k in w["kapitel"]], 46, 6.3, 4.2))
    mit_rep = [t for t in A.teile if t.werk.get("repetitorium")]
    if mit_rep:
        zeilen = [B._toczeile(f"{t.vor}p-L", f'Teil {t.roem}{NBSP}·{NBSP}{esc(t.werk["repetitorium"]["name_de"])}', f'<i style="--k:{FARBEN["tinte"][0]}">L</i>')
                  for t in mit_rep]
        karten.append(f'<div class="tocp atlas-teil" style="--p:{TEIL_FARBE};--p-hell:{FARBEN["tinte"][2]}"><div class="k"><span class="pchip">Provinz {A.rep_nr}</span>'
                      f'<a class="pt" href="#{mit_rep[0].vor}p-L">Repetitorium</a><div class="pd">Wiederholung Teil für Teil</div>'
                      f'<span class="n"><a class="sz" href="#{mit_rep[0].vor}p-L"></a></span></div><table>{"".join(zeilen)}</table></div>')
        hoehen.append(21 + 4.6 + B._zeilen_mm([f'Teil {t.roem} · {t.werk["repetitorium"]["name_de"]}' for t in mit_rep], 46, 6.3, 4.2))
    hinten = (B._toczeile("t-abbildungen", "Abbildungsverzeichnis") if A.n_abb >= satz.ABB_MIN_VERZEICHNIS else "") \
        + B._toczeile("t-quellen", "Quellenverzeichnis") + B._toczeile("t-register", "Sachregister")
    karten.append(f'<div class="tocp tocv farbe-grau"><table>{hinten}</table></div>')
    hoehen.append(hinten.count("<tr>") * 6.6 + 4.6)
    return ('<section class="titelei-seite spalten-seite" id="t-inhalt"><div class="titelzeile"><div class="tz-ober">Titelei</div><h1 class="teil">Inhalt</h1>'
            f'<div class="teil-unter">{len(A.teile)} Teile, die Provinzen durch den Band gezählt, am Ende ein gemeinsames Repetitorium. Die Abschnitte stehen im Kopf jeder Provinz; '
            'Seitenzahlen und Codes sind im PDF anklickbar, die Lesezeichenleiste bildet die ganze Gliederung ab.</div></div>'
            + B.zweispaltig(karten, hoehen) + "</section>")


def zum_gebrauch(A):
    """Zum Gebrauch: links Aufbau des Bandes, Verweise, Belege, Daumenregister, Stand; rechts die Bausteine wie im Einzelwerk."""
    t0 = A.teile[0]
    s = A.hilfe  # Farbschlüssel gehören zur einzelnen Terra (hilfe.rollen ist leer)
    probe = {**t0.werk, "kapitel": [k for t in A.teile for k in t.werk["kapitel"]]}
    roh = B.zum_gebrauch(probe, s)
    m = re.search(r'<table class="gebrauch"><tr><td>.*?</td><td>(.*)</td></tr></table>', roh, re.S)
    rechts = m.group(1).replace("Abbildungen und Tabellen sind fortlaufend nummeriert (Abb 3, Tab 1)",
                                "Abbildungen und Tabellen sind je Teil nummeriert (Abb II.3, Tab I.1)")
    a0 = t0.werk["kapitel"][0]["abschnitte"][0]["code"]
    zweiter = A.teile[1]
    b0 = zweiter.werk["kapitel"][0]["abschnitte"][0]["code"]
    n_prov = sum(len(t.werk["kapitel"]) for t in A.teile)
    links = (
        f'<h3>Aufbau</h3><p>Der Atlas vereinigt <b>{len(A.teile)} Terrae</b> als Teile I bis {A.teile[-1].roem} mit zusammen <b>{n_prov} Provinzen</b>, '
        'durch den Band gezählt. Jeder Teil beginnt mit einem Auftakt über seiner ersten Provinz; Codes, Farben und Kästen bleiben wie im Einzelwerk, '
        f'die Klammer im Provinzkopf nennt Teil und Code (Provinz {zweiter.werk["kapitel"][0]["nr"]} ({zweiter.roem}{NBSP}{zweiter.werk["kapitel"][0]["code"]})). '
        f'Am Ende wiederholt ein gemeinsames Repetitorium (Provinz {A.rep_nr}) jeden Teil für sich. '
        'Titelei, Abbildungsverzeichnis, Quellenverzeichnis und Sachregister gelten für den ganzen Band.</p>'
        f'<h3>Verweise</h3><p><a class="vw" href="#{t0.vor}k-{a0}">{a0}</a> verweist auf einen Abschnitt desselben Teils, '
        f'<a class="vw" href="#{zweiter.vor}k-{b0}">{zweiter.roem}{NBSP}{b0}</a> auf einen Abschnitt eines anderen Teils; beide sind anklickbar und tragen die Seitenzahl. '
        f'<span class="vw-ext">ADM{NBSP}D7</span> nennt eine Terra außerhalb dieses Atlas. Abb und Tab führen zur Grafik oder Tabelle.</p>'
        '<h3>Kerninhalt</h3><p>Der Schlüssel markiert, was nach den Hinweisen der Lehrveranstaltung sicher sitzen muss; Unmarkiertes ist Stoff, nicht Beiwerk.</p>'
        '<h3>Belege am Rand</h3><p>Die Fundstelle steht rechts neben der Zeile, in der die Aussage endet; ein Klick führt zur Vollangabe im '
        'gemeinsamen Quellenverzeichnis.</p>'
        '<h3>Daumenregister</h3><p>Am rechten Seitenrand steht je Teil ein Reiter mit römischer Ziffer; das farbige Feld darin trägt den '
        'Buchstaben der laufenden Provinz in deren Farbe, im Repetitorium ein L.</p>'
        f'<h3>{esc(A.stand_art)}</h3><p>Jeder Teil gilt in seinem eigenen Stand (Bestandsverzeichnis im Impressum). Maßgeblich für den Band ist der älteste: '
        f'{A.stand_text()}.</p>')
    return (f'<section class="titelei-seite" id="t-gebrauch"><div class="titelzeile"><div class="tz-ober">Titelei</div><h1 class="teil">Zum Gebrauch</h1></div>'
            f'<table class="gebrauch"><tr><td>{links}</td><td>{rechts}</td></tr></table></section>')


def abkuerzungen(A):
    h = B.abkuerzungen_seite(A.pseudo)
    return (h.replace("Abschnittscode; mit Sigle für Abschnitte einer anderen Terra",
                      "Abschnittscode im selben Teil; mit Teilziffer (→ II B2) in einem anderen Teil, mit Sigle außerhalb des Atlas")
             .replace("→ B2, → ADM D7", "→ B2, → II B2, → ADM D7"))


def teil_auftakt(t):
    """Auftakt eines Teils als Großüberschrift über seiner ersten Provinz (statt eines eigenen Titelblatts): Teilziffer groß
    links, Titel, Untertitel und Stand rechts, kräftige Linie darüber, feine darunter."""
    m = t.werk["meta"]
    return (f'<div class="teil-auftakt" id="teil-{t.nr}"><div class="ta-ziffer"><span>Teil</span><b>{t.roem}</b></div>'
            f'<div class="ta-text"><h1 class="ta-titel">{esc(m["titel"])}</h1><div class="ta-unter">{esc(m["untertitel"])}</div>'
            f'<div class="ta-stand">Version {esc(m["version"])} · {B.stand_text(t.werk)}</div></div></div>')


def teil_html(A, t, plan, rb_versatz):
    """Ein Teil → (Provinzen mit Auftakt, Repetitorium als Teilblock für das gemeinsame Repetitorium), umgeschrieben für
    den Band. Beides mit demselben Satzobjekt, damit Randbelege und Register des Teils fortlaufend bleiben."""
    w, s = t.werk, t.s
    s.reg, s.randbelege, s.ohne_fn = [], [], False
    sub = teilplan(plan, t)
    kap = "".join(B.kapitel_html({**w, "repetitorium": None}, s, sub))
    rep = ""
    if w.get("repetitorium"):
        kopf, inhalt_ = B.repetitorium_teile(w, s, sub)
        rep = f'<div class="rep-teil" data-rep-teil="{t.nr}"><div class="auftakt">{kopf}</div>{inhalt_}</div>'
    kap, rep = umschreiben(kap, t, rb_versatz), umschreiben(rep, t, rb_versatz)
    kap = kap.replace('<div class="auftakt">', '<div class="auftakt">' + teil_auftakt(t), 1)
    kap = re.sub(r'<span class="pchip">Provinz ([IVXLCDM]+) \(([A-G])\)</span>',
                 lambda m: f'<span class="pchip">Provinz {m.group(1)} ({t.roem}{NBSP}{m.group(2)})</span>', kap)
    rep = re.sub(r'<span class="pchip">Provinz ([IVXLCDM]+) \(L\)</span>(<h1 class="ptitel" id="[^"]+">)[^<]*(</h1>)',
                 lambda m: f'<span class="pchip">Provinz {m.group(1)} (L) · Teil {t.roem}</span>{m.group(2)}{esc(w["meta"]["titel"])}{m.group(3)}', rep)
    return kap, rep


def repetitorium(A, teile_html):
    """Gemeinsames Repetitorium am Ende des Bandes: eine Provinz in Tinte, darin je Teil ein Block (neue Seite) mit Kopf,
    eigenen Abschnitten und generierten Teilen der Terra."""
    if not any(teile_html):
        return ""
    pc, pm, ph = FARBEN["tinte"]
    return (f'<section class="kapitel repetitorium" data-kap="L" data-nr="{A.rep_nr}" data-lat="Repetitorium" style="--p:{pc};--pm:{pm};--p-hell:{ph}">'
            + "".join(teile_html) + "</section>")


def abbildungsverzeichnis(A):
    zeilen = []
    for t in A.teile:
        for schl, k, a, bl in B.listen(t.werk):
            for b in bl:
                if b["typ"] != "abbildung":
                    continue
                art = {"zeitstrahl": "Zeitstrahl", "zeitleiste": "Zeitleiste", "diagramm": "BPMN" if b.get("stil") == "bpmn" else "Flussdiagramm",
                       "baum": "Organigramm", "kurve": "Kurve", "tkonto": "T-Konto", "bild": "Bild", "svg": "Grafik"}.get(b["variante"], "Grafik")
                code = B.abschnitt_von(t.werk, schl)
                zid = t.vor + ("p-" + k["code"] if code == k["code"] else "k-" + code.replace("·Ü", "U").replace("·", ""))
                zeilen.append(f'<tr><td class="nr"><a href="#{t.vor}abb-{b["id"]}">Abb{NBSP}{t.s.nummer[("abb", b["id"])]}</a></td>'
                              f'<td class="t">{t.s.md(b["titel"], latein=True)}<span class="art">{art}</span></td><td class="nw">{t.s.md(b["nachweis"])}</td>'
                              f'<td class="wo"><a class="kc farbe-{B.KAPITELFARBE.get(k["code"], "petrol")}" href="#{zid}">{t.roem}{NBSP}{code}</a></td>'
                              f'<td class="n"><a class="sz" href="#{t.vor}abb-{b["id"]}"></a></td></tr>')
    if len(zeilen) < satz.ABB_MIN_VERZEICHNIS:
        return ""
    return ('<section class="titelei-seite anhang" id="t-abbildungen"><div class="titelzeile"><div class="tz-ober">Anhang</div><h1 class="teil">Abbildungsverzeichnis</h1>'
            f'<div class="teil-unter">{len(zeilen)} Abbildungen aus {len(A.teile)} Teilen, je Teil nummeriert; Nummer und Seitenzahl führen zur Abbildung, der Code zum Abschnitt.</div></div>'
            '<table class="av"><thead><tr><th>Nr</th><th>Titel</th><th>Nachweis</th><th>Abschnitt</th><th>Seite</th></tr></thead>'
            f'<tbody>{"".join(zeilen)}</tbody></table></section>')


def _verwendung(t):
    """Kurzzitat → Abschnittscodes eines Teils (aus abschnitt.quellen und den @-Belegen der Blöcke), in Lesefolge."""
    schluessel = {x: q["kurz"] for q in t.werk["quellen"] for x in B.quell_schluessel(q)}
    out = {}
    for k in t.werk["kapitel"] + [x for x in [B.rep_kapitel(t.werk)] if x]:
        for a in k["abschnitte"]:
            qs = list(a.get("quellen", []))
            for b in a["bloecke"]:
                for text in B.block_texte(b):
                    for q in re.findall(r"@([A-Za-z0-9ÄÖÜäöü]+)", text):
                        q = schluessel.get(q, q)
                        if q not in qs:
                            qs.append(q)
            for q in qs:
                out.setdefault(q, []).append(a["code"])
    return out


def quellenverzeichnis(A):
    """Gemeinsames Quellenverzeichnis: Gattungen nach dem Zitierstil des Bandes, je Quelle Kurzzitat, Vollangabe (im Stil
    ihres Teils) und Verwendung je Teil als Chips („II B3“); ab zwölf Abschnitten eines Teils die Provinzen."""
    nutz = {t.nr: _verwendung(t) for t in A.teile}
    stil_von = {t.nr: satz.zitierstil(t.werk) for t in A.teile}
    m = A.atlas["meta"]
    out = [satz.einheit(
        '<div class="titelzeile"><div class="tz-ober">Anhang</div><h1 class="teil">Quellenverzeichnis</h1>'
        f'<div class="teil-unter">{esc(m["titel"])}, Version {esc(m["version"])}, {A.stand_text()}; {len(A.quellen)} Quellen aus {len(A.teile)} Teilen</div></div>'
        '<div class="qv-legende"><div><b>Kurzzitat</b>So wird die Quelle in allen Teilen angeführt.</div>'
        f'<div><b>Vollangabe</b>Zitiert {satz.STIL_TEXT[A.stil]}; Autoren in Kapitälchen.</div>'
        '<div><b>Verwendet in</b>Abschnitte, die sich auf die Quelle stützen, mit Teilziffer; Farbe der Provinz.</div></div>',
        seite="titelei", neue_seite="1", name="Quellenverzeichnis")]
    nr = 0
    for gattungen, titel in satz.GLIEDERUNG[A.stil]:
        qs = [q for q in A.quellen.values() if q.get("gattung") in gattungen]
        if not qs:
            continue
        qs.sort(key=lambda q: satz._sortierschluessel(q.get("abk") or q["kurz"]))
        zeilen = []
        for q in qs:
            chips = []
            for t in A.teile:
                codes = nutz[t.nr].get(q["kurz"], [])
                if len(codes) > 12:  # Lehrbuch der Lehrveranstaltung: Provinzen statt Abschnitte
                    kap = {}
                    for c in codes:
                        kap.setdefault(c[0], c)
                    chips += [f'<a class="kc farbe-{B.KAPITELFARBE.get(k, "petrol")}" href="#{t.vor}p-{k}">{t.roem}{NBSP}{k}</a>' for k in kap]
                    chips.append(f'<span class="kc-n">{len(codes)} Abschnitte</span>')
                else:
                    chips += [f'<a class="kc farbe-{B.KAPITELFARBE.get(c[0], "petrol")}" href="#{t.vor}k-{c}">{t.roem}{NBSP}{c}</a>' for c in codes]
            stil = stil_von[A.quellen_herkunft[q["kurz"]].nr]
            zeilen.append(f'<tr><td class="kurz">{satz.md(q["kurz"], latein=True)}</td><td class="voll">{satz.zitat_voll(q, stil)}</td><td class="wo">{"".join(chips)}</td></tr>')
        out.append(satz.einheit(
            f'<h2 class="qv-h"><span class="nr">{satz.ROEMISCH[nr]}</span>{titel}</h2>'
            '<table class="qv teilbar"><thead><tr><th>Kurzzitat</th><th>Vollangabe</th><th>Verwendet in</th></tr></thead>'
            f'<tbody>{"".join(zeilen)}</tbody></table>', seite="titelei", name=f"Quellen {titel}"))
        nr += 1
    grundlagen = " ".join(f'Teil {t.roem}: Primärquelle {satz.md(t.werk["modul"]["primaerquelle"])}, Sekundärquelle {satz.md(t.werk["modul"]["sekundaerquelle"])}.'
                          for t in A.teile)
    kritik = [t for t in A.teile if t.werk.get("quellenkritik")]
    stand = " ".join(f'Teil {t.roem}: {B.stand_text(t.werk)}.' for t in A.teile)
    rechts = (f"Abweichungen von den Quellen und ihre Korrektur stehen im Repetitorium (Provinz {A.rep_nr}) beim jeweiligen Teil: "
              + ", ".join(f'Teil {t.roem}, Seite <span data-ziel="{t.vor}k-LQ"></span>' for t in kritik) + ". " if kritik else "") + stand
    out.append(satz.einheit(f'<div class="qv-schluss"><div><b>Grundlagen und Entstehung</b>{grundlagen} Hervorgegangen aus den Terrae des Bandes; '
                            f'Abschnittscodes stimmen mit denen der Einzelwerke überein.</div><div><b>Quellenkritik und Stand</b>{rechts}</div></div>',
                            seite="titelei", name="Quellen Schluss"))
    return f'<section class="titelei-seite anhang" id="t-quellen">{B.qv_nachbearbeiten("".join(out))}</section>'


class _RegisterSatz:
    def __init__(self, reg, md):
        self.reg, self.md = reg, md


def sachregister(A, anker):
    """Gemeinsames Sachregister: Registerstellen aller Teile (mit Teilpräfix), Lexica aller Teile."""
    reg = [(art, schl, t.vor + rid) for t in A.teile for art, schl, rid in t.s.reg]
    lex = [{**e, "_ziel": f'{t.vor}k-{e["abschnitt"]}'} for t in A.teile for e in t.werk.get("lexicon", [])]
    werk = {"kapitel": A.pseudo["kapitel"], "lexicon": lex}
    return B.sachregister(werk, _RegisterSatz(reg, A.hilfe.md), anker)


def dokument(A, basis, plan):
    plan = plan or {"gleiten": {}, "umbruch": set(), "laufweite": {}}
    satz.SEITENVERWEIS = False
    A.hilfe.reg, A.hilfe.randbelege, A.hilfe.ohne_fn = [], [], False  # sonst wüchsen die Registeranker von Lauf zu Lauf
    teile_html, rep_html, rb = [], [], []
    for t in A.teile:
        kap, rep = teil_html(A, t, plan, len(rb))
        teile_html.append(fremdverweise(kap, A.teile))
        rep_html.append(fremdverweise(rep, A.teile))
        rb += [fremdverweise(umschreiben(x, t, 0), A.teile) for x in t.s.randbelege]
    A.randbelege = rb
    o = [titelseite(A), impressum(A), vorwort(A), inhalt(A), zum_gebrauch(A), abkuerzungen(A)] + teile_html + [repetitorium(A, rep_html)]
    o += [abbildungsverzeichnis(A), quellenverzeichnis(A), sachregister(A, plan.get("anker", {}))]
    m = A.atlas["meta"]
    return B.huelle(f'{esc(m["titel"])} · {esc(m["untertitel"])}', "".join(o), basis, rb, any(t.s.kx for t in A.teile))


def lesezeichen(pdf_pfad, A, anker):
    """Metadaten, Seitenraster und Lesezeichen: Titelei, je Teil Auftakt › Provinzen › Abschnitte, Repetitorium › Teile, Anhang."""
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter(clone_from=PdfReader(str(pdf_pfad)))
    A.seitenformat = satz.seitenraster(w)
    m = A.atlas["meta"]
    w.add_metadata({"/Title": f'{m["titel"]} · {m["untertitel"]}', "/Author": B.VERMERK,
                    "/Subject": f'Atlas aus {len(A.teile)} Terrae{" (Probesatz)" if m.get("probesatz") else ""}, {A.stand_text()}, Version {m["version"]}',
                    "/Keywords": ", ".join(["Terra", "Atlas", m["titel"]] + [t.werk["meta"]["titel"] for t in A.teile]),
                    "/Creator": f"Terra-Kit {VERSION}, atlas.py", "/Copyright": B.VERMERK})
    fehlend = []

    def ein(titel, ziel, eltern=None):
        if ziel not in anker:
            fehlend.append(ziel)
            return None
        return w.add_outline_item(titel, anker[ziel] - 1, parent=eltern)
    for ziel, titel in (("t-vorwort", "Vorwort"), ("t-inhalt", "Inhalt"), ("t-gebrauch", "Zum Gebrauch"), ("t-abk", "Abkürzungen")):
        if ziel != "t-vorwort" or A.atlas.get("vorwort"):
            ein(titel, ziel)
    for t in A.teile:
        w_ = t.werk
        tp = ein(f'Teil {t.roem} · {w_["meta"]["titel"]}', f"teil-{t.nr}")
        for k in w_["kapitel"]:
            kp = ein(f'{k["nr"]} · {k.get("name_lat", k["name_de"])} ({t.roem} {k["code"]})', f'{t.vor}p-{k["code"]}', tp)
            for a in k["abschnitte"]:
                ein(f'{a["code"]} {re.sub(r"[*_]", "", a["titel"])}', f'{t.vor}k-{a["code"]}', kp)
            if k.get("abschluss"):
                ein(f'{k["code"]}·Ü Auf einen Blick', f'{t.vor}k-{k["code"]}U', kp)
            if any(b["typ"] == "kernsatz" for a in k["abschnitte"] for b in a["bloecke"]):
                ein(f'Kernfakten · Provinz {k["nr"]}', f'{t.vor}kern-{k["code"]}', kp)
    mit_rep = [t for t in A.teile if t.werk.get("repetitorium")]
    rp = ein(f"{A.rep_nr} · Repetitorium", f"{mit_rep[0].vor}p-L") if mit_rep else None
    for t in mit_rep:
        w_, r = t.werk, t.werk["repetitorium"]
        lp = ein(f'Teil {t.roem} · {r["name_de"]}', f"{t.vor}p-L", rp)
        for a in r.get("abschnitte", []):
            ein(f'{a["code"]} {re.sub(r"[*_]", "", a["titel"])}', f'{t.vor}k-{a["code"]}', lp)
        for c, titel in B.GEN:
            if B.gen_vorhanden(w_, c):
                ein(f"L·{c[1]} {titel}", f"{t.vor}k-{c}", lp)
    if A.n_abb >= satz.ABB_MIN_VERZEICHNIS:
        av = ein("Abbildungsverzeichnis", "t-abbildungen")
        for t in A.teile:
            for _, _, _, bl in B.listen(t.werk):
                for b in bl:
                    if b["typ"] == "abbildung":
                        ein(f'Abb {t.s.nummer[("abb", b["id"])]} {re.sub(r"[*_]", "", b["titel"])}', f'{t.vor}abb-{b["id"]}', av)
    ein("Quellenverzeichnis", "t-quellen")
    ein("Sachregister", "t-register")
    w.page_mode = "/UseOutlines"
    with open(pdf_pfad, "wb") as f:
        w.write(f)
    return fehlend


def nahtliste(A):
    return "\n".join(f"# Teil {t.roem} · {t.werk['meta']['titel']}\n\n{B.nahtliste(t.werk)}" for t in A.teile)


# ── Umbruchpläne der Terrae (Einzelsatz, zwischengespeichert) ────────
def plan_schluessel(werk):
    roh = json.dumps(werk, sort_keys=True, ensure_ascii=False) + VERSION
    for css in ("skript.css", "buch.css"):
        roh += (KIT / "vorlage" / css).read_text(encoding="utf-8")
    return hashlib.sha256(roh.encode("utf-8")).hexdigest()[:20]


def plan_der_terra(t, cache, laeufe, neu=False):
    """Umbruchplan einer Terra aus ihrem Einzelsatz; aus dem Zwischenspeicher, solange Werk, Kit und Satzvorlagen gleich sind."""
    datei = cache / f"{plan_schluessel(t.werk)}.json"
    if datei.exists() and not neu:
        return json.loads(datei.read_text(encoding="utf-8")), True
    s = B.Satz(t.werk)
    with tempfile.TemporaryDirectory() as d:
        b = B.setze(lambda plan: B.dokument(t.werk, s, "§BASIS§", plan), Path(d) / "terra.pdf", Path(d), s, laeufe=laeufe)
    cache.mkdir(parents=True, exist_ok=True)
    datei.write_text(json.dumps(b["plan"], ensure_ascii=False), encoding="utf-8")
    return b["plan"], False


def band_schluessel(atlas, A):
    """Schlüssel des Bandplans: atlas.json, die Planschlüssel aller Teile (Werk, Kit-Version, Satzvorlagen) und der Satzcode."""
    roh = json.dumps(atlas, sort_keys=True, ensure_ascii=False) + "".join(plan_schluessel(t.werk) for t in A.teile)
    roh += "".join((KIT / f).read_text(encoding="utf-8") for f in ("atlas.py", "skript.py", "satz.py"))
    return hashlib.sha256(roh.encode("utf-8")).hexdigest()[:20]


def startplan(A, aus, laeufe, neu=False, melden=print):
    plan, aus_cache = {"gleiten": {}, "umbruch": [], "laufweite": {}}, []
    for t in A.teile:
        p, gespeichert = plan_der_terra(t, aus / "atlas_cache", laeufe, neu)
        melden(f"Teil {t.roem}: Umbruchplan {'aus dem Zwischenspeicher' if gespeichert else 'neu ermittelt'} ({len(p['umbruch'])} Seitenwechsel, {len(p['gleiten'])} Gleitstellen)")
        aus_cache.append(gespeichert)
        q = mit_praefix(p, t)
        plan["gleiten"].update(q["gleiten"])
        plan["umbruch"] += q["umbruch"]
        plan["laufweite"].update(q["laufweite"])
    return plan, aus_cache


def vorbereiten(A):
    """Satzobjekte je Teil: Bilder, automatische Quellenkritik, Nummern der Abbildungen und Tabellen mit Teilziffer."""
    n_abb, nr = 0, 0
    for t in A.teile:  # Provinzen durch den Band zählen; das gemeinsame Repetitorium folgt als letzte Provinz
        for k in t.werk["kapitel"]:
            nr += 1
            k["nr"] = roemisch(nr)
    A.rep_nr = roemisch(nr + 1)
    for t in A.teile:
        if t.werk.get("repetitorium"):
            t.werk["repetitorium"]["nr"] = A.rep_nr
        B.vorbereiten(t.werk, t.datei.parent)
        t.s = B.Satz(t.werk)
        t.s.nummer = {k: f"{t.roem}.{v}" for k, v in t.s.nummer.items()}
        t.codes |= {c for c, _ in B.GEN}
        n_abb += sum(1 for k in t.s.nummer if k[0] == "abb")
    A.n_abb = n_abb
    A.hilfe = B.Satz(A.teile[0].werk)  # setzt Registerwörter und die Bausteinproben in „Zum Gebrauch“; ohne Farbschlüssel
    A.hilfe.rollen = {}


def dateiname(meta, stand):
    titel = "_".join(re.sub(r"[^\wÄÖÜäöüß-]+", " ", meta["titel"]).split())
    if not titel.lower().startswith("atlas"):
        titel = "Atlas_" + titel
    return f'{titel}{"_Probesatz" if meta.get("probesatz") else ""}_v{meta["version"]}_{stand}'


def main():
    ap = argparse.ArgumentParser(description="(c) Oliver Bedernik · Terra-Kit 4.1 · Atlas: Sammelband der Terrae als ein Buch")
    ap.add_argument("atlas")
    ap.add_argument("--aus", default="ausgabe")
    ap.add_argument("--nur-pruefen", action="store_true")
    ap.add_argument("--laeufe", type=int, default=24, help="höchstens so viele Korrekturläufe je Satz")
    ap.add_argument("--neu", action="store_true", help="Umbruchpläne der Terrae neu ermitteln (Zwischenspeicher übergehen)")
    arg = ap.parse_args()
    atlas, teile, fehler, warn, hinweise = laden(arg.atlas)
    A = Atlas(atlas, teile, warn, hinweise) if not fehler else None
    for f in fehler:
        print("FEHLER  ", f)
    for x in warn:
        print("WARNUNG ", x)
    for x in hinweise:
        print("HINWEIS ", x)
    print(f"Prüfung: {len(teile)} Teile, {len(fehler)} Fehler, {len(warn)} Warnungen, {len(hinweise)} Hinweise")
    if fehler:
        sys.exit(1)
    aus = Path(arg.aus).resolve()
    aus.mkdir(parents=True, exist_ok=True)
    (aus / "nahtliste.md").write_text(nahtliste(A), encoding="utf-8")
    if arg.nur_pruefen:
        return
    vorbereiten(A)
    band = aus / "atlas_cache" / f"band-{band_schluessel(atlas, A)}.json"  # vor dem Einzelsatz bilden: der Satz ergänzt die Werke
    plan0, _ = startplan(A, aus, arg.laeufe, arg.neu)
    if band.exists() and not arg.neu:
        plan0 = json.loads(band.read_text(encoding="utf-8"))
        print(f'Band: Umbruchplan aus dem Zwischenspeicher ({len(plan0["umbruch"])} Seitenwechsel, {len(plan0["gleiten"])} Gleitstellen)')
    name = dateiname(atlas["meta"], A.stand)
    pdf = aus / f"{name}.pdf"
    bericht = B.setze(lambda plan: dokument(A, "§BASIS§", plan), pdf, aus, A, laeufe=arg.laeufe, plan0=plan0, wartezeit=900_000)
    bericht["fehler"] += [f"Lesezeichen ohne Ziel: {z}" for z in lesezeichen(pdf, A, bericht["anker"])]
    vf, n = B.vermerk_pruefen(pdf)
    bericht["fehler"] += vf
    fremd = satz.ersatzschriften(pdf)
    if fremd:
        bericht["warn"].append(f"Ersatzschriften eingebettet (Zeichen ohne Glyphe in den Hausschriften): {fremd}")
    bericht["seitenformat"] = [f"{b:g} × {h:g} pt ({b * 25.4 / 72:.2f} × {h * 25.4 / 72:.2f} mm)".replace(".", ",") for b, h in A.seitenformat]
    erste = f'{teile[0].vor}p-{teile[0].werk["kapitel"][0]["code"]}'
    bericht["fehler"] += satz.randspalt_pruefen(pdf, [1, bericht["anker"].get(erste, 1)])
    bericht["warn"] += warn
    bericht["hinweise"] = hinweise
    bericht["teile"] = [{"teil": t.roem, "titel": t.werk["meta"]["titel"], "version": t.werk["meta"]["version"], "stand": t.werk["meta"]["stand"],
                         "datei": str(t.datei), "seite": bericht["anker"].get(f"teil-{t.nr}")} for t in teile]
    abb_seiten = [x["seite"] for x in bericht["seiten"] if x["abb"]]
    satz.kontaktabzug(pdf, aus / f"{name}_kontakt.png", markiert=abb_seiten)
    bericht.pop("anker")
    (aus / f"{name}_bericht.json").write_text(json.dumps(bericht, ensure_ascii=False, indent=1), encoding="utf-8")
    text = [x for x in bericht["seiten"] if x["art"] == "text"]
    for z in bericht["korrekturen"]:
        print("SATZ    ", z)
    print("Teile:  " + " · ".join(f'{x["teil"]} ab S {x["seite"]}' for x in bericht["teile"]))
    print(f'Satz: {n} Seiten · {bericht["laeufe"]} Läufe · {bericht["geteilte_absaetze"]} geteilte Absätze · {bericht["einzelzeilen"]} Einzelzeilen'
          f' · Leerraum gesamt {sum(x["leer_mm"] for x in text[1:-1])} mm')
    r = bericht["rand"]
    print(f'Randbelege: {r["anzahl"]} auf {len(r["seiten"])} Seiten · größter Versatz {r["max_versatz_mm"]} mm')
    print("Seitenformat: " + ", ".join(bericht["seitenformat"]))
    for f in bericht["fehler"]:
        print("FEHLER  ", f)
    for k in bericht["konsole"]:
        print("KONSOLE ", k[:160])
    print(f'Ergebnis: {len(bericht["fehler"])} Fehler, {len(bericht["warn"])} Warnungen · {pdf}')
    if not bericht["fehler"]:
        band.parent.mkdir(parents=True, exist_ok=True)
        band.write_text(json.dumps(bericht["plan"], ensure_ascii=False), encoding="utf-8")
    sys.exit(1 if bericht["fehler"] else 0)


if __name__ == "__main__":
    main()
