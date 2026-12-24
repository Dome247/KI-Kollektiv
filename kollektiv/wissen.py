"""Wissensgraph eines Arbeitsordners: Was hängt womit zusammen?

Alle KIs teilen sich diesen Graphen. Was eine gelesen und verstanden hat, müssen die anderen nicht noch einmal lesen.
Jede Verbindung nennt ihre Quelldatei samt Prüfsumme. Ändert sich die Datei, gilt die Verbindung als veraltet.
"""
import copy
import hashlib
import json
import posixpath
import re
import threading
import time
import uuid
from collections import Counter
from pathlib import Path

from .profil import sensitive

ORDNER, DATEI = ".ki-kollektiv", "wissen.json"
MAX_FAKTEN = 5000
MAX_JE_ANTWORT = 8
AUSZUG = 3000        # höchstens so viele Zeichen gehen je Frage mit
ALLGEMEIN = 12       # so viele wichtige Verbindungen auch ohne Bezug zur Frage
APP = "App"
BLOCK = re.compile(r"^[ \t]*<<<WISSEN[ \t]*\r?\n(.*?)^[ \t]*WISSEN>>>[ \t]*$", re.S | re.M)
SYSTEM = (
    " Über den Ordner gibt es einen gemeinsamen Wissensgraphen, den alle KIs nutzen. Reicht er für die Antwort, lies keine Datei. "
    "Hast du Dateien gelesen, endet deine fertige Antwort immer mit diesem Block, auch bei einfachen Fragen. Er erspart den anderen das "
    "Lesen. Schreib hinein, was in den Dateien steht und auf Dauer hilft, mit genauen Werten, 1 bis 8 Zeilen:\n"
    "<<<WISSEN\nDing | Beziehung | anderes Ding | gelesene Datei\nWISSEN>>>\n"
    "Nimm kurze, eindeutige Namen und vorhandene Namen wörtlich. Keine persönlichen Angaben, keine Vermutungen."
)


def _kurz(t):
    return re.sub(r"<<<|>>>|[|\x00-\x1f]", " ", str(t))


def _wort(t, n=100):
    return " ".join(_kurz(t).split())[:n].strip()


def _worte(t):
    return set(re.findall(r"\w{4,}", t.lower()))


def split_text(text):
    """-> (Text ohne Wissensblöcke, [(ding, beziehung, ding, datei)])"""
    zeilen = [z for b in BLOCK.findall(text) for z in b.splitlines()]
    fakten = [tuple(_wort(x) for x in z.split("|")) for z in zeilen if z.count("|") == 3]
    return BLOCK.sub("", text).strip() if zeilen or BLOCK.search(text) else text, [f for f in fakten if all(f)][:MAX_JE_ANTWORT]


def check(daten):
    """Prüft einen Graphen aus einer Datei. Wirft ValueError, wenn er nicht passt."""
    if not isinstance(daten, dict) or daten.get("format") != 1 or not isinstance(daten.get("fakten"), list):
        raise ValueError("Das ist kein Wissensgraph aus KI-Kollektiv.")
    if len(daten["fakten"]) > MAX_FAKTEN:
        raise ValueError("Dieser Wissensgraph ist zu groß.")
    if not re.fullmatch(r"[0-9a-f]{32}", str(daten.get("id"))):
        raise ValueError("Das ist kein Wissensgraph aus KI-Kollektiv.")
    fakten = []
    for f in daten["fakten"]:
        try:
            x = {"von": _wort(f["von"]), "art": _wort(f["art"]), "nach": _wort(f["nach"]),
                 "quellen": {_wort(p, 300): str(h)[:16] for p, h in list(f["quellen"].items())[:20]},
                 "ki": [_wort(k, 20) for k in f["ki"][:5]], "zeit": float(f["zeit"]), "dateien": f.get("dateien") is True}
        except (KeyError, TypeError, ValueError, AttributeError):
            raise ValueError("Der Wissensgraph ist beschädigt.") from None
        if x["von"] and x["art"] and x["nach"] and not sensitive(f"{x['von']} {x['art']} {x['nach']}"):
            fakten.append(x)
    return {"format": 1, "id": daten["id"], "name": _wort(daten.get("name") or "Projekt", 60),
            "sammeln": daten.get("sammeln") is not False, "fakten": fakten,
            "dabei": [_wort(n, 60) for n in daten.get("dabei", []) if isinstance(n, str)][:50]}


def read_file(pfad):
    if Path(pfad).stat().st_size > 10_000_000:
        raise ValueError("Dieser Wissensgraph ist zu groß.")
    try:
        return check(json.loads(Path(pfad).read_text("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Das ist kein Wissensgraph aus KI-Kollektiv.") from None


def _key(f):
    return tuple(f[k].casefold() for k in ("von", "art", "nach"))


class Wissen:
    def __init__(self, wurzel):
        self.wurzel, self.datei = Path(wurzel), Path(wurzel) / ORDNER / DATEI
        self.hinweis, self._vorher, self._summen, self._lock = "", None, {}, threading.RLock()
        self.g = {"format": 1, "id": uuid.uuid4().hex, "name": _wort(self.wurzel.name or "Projekt", 60), "sammeln": True,
                  "dabei": [], "fakten": []}
        if self.datei.exists():
            try:
                self.g = read_file(self.datei)
            except (ValueError, OSError):  # Nichts überschreiben, was vielleicht noch zu retten ist.
                try:
                    self.datei.replace(self.datei.with_name(f"wissen.beschaedigt.{int(time.time())}.json"))
                except OSError:
                    pass
                self.hinweis = "Der alte Wissensgraph war beschädigt und liegt als Kopie daneben. Ein neuer beginnt."

    def _save(self):
        try:
            self.datei.parent.mkdir(exist_ok=True)
            (self.datei.parent / ".gitignore").write_text("*\n", "utf-8")  # wird nicht aus Versehen veröffentlicht
            neu = self.datei.with_suffix(".neu")
            neu.write_text(json.dumps(self.g, ensure_ascii=False, indent=1), "utf-8")
            neu.replace(self.datei)
        except OSError:
            self.hinweis = "Der Wissensgraph konnte nicht im Ordner gespeichert werden und gilt nur, bis die App endet."

    def _summe(self, rel):
        """Prüfsumme einer Datei des Ordners, None wenn es sie nicht gibt."""
        p = self.wurzel / rel
        try:
            s = p.stat()
            if self._summen.get(rel, (None,))[0] != (s.st_mtime_ns, s.st_size):
                self._summen[rel] = ((s.st_mtime_ns, s.st_size), hashlib.sha256(p.read_bytes()).hexdigest()[:16])
            return self._summen[rel][1]
        except (OSError, ValueError):
            return None

    def veraltet(self, f):
        """Fremde Quellen (Projekt: Datei) lassen sich hier nicht prüfen und gelten weiter."""
        eigene = {p: h for p, h in f["quellen"].items() if ": " not in p}
        return bool(eigene) and all(self._summe(p) != h for p, h in eigene.items())

    def _add(self, neu):
        """Gleiche Verbindungen verschmelzen und sammeln Quellen und KIs. -> Zahl der wirklich neuen"""
        da, zahl = {_key(f): f for f in self.g["fakten"]}, 0
        namen = {n.casefold(): n for f in self.g["fakten"] for n in (f["von"], f["nach"])}
        for f in neu:
            f = {**f, "von": namen.setdefault(f["von"].casefold(), f["von"]), "nach": namen.setdefault(f["nach"].casefold(), f["nach"])}
            if alt := da.get(_key(f)):
                alt["quellen"].update(f["quellen"])
                alt["ki"] = list(dict.fromkeys([*alt["ki"], *f["ki"]]))[:5]
                alt["zeit"] = max(alt["zeit"], f["zeit"])
            elif _key(f)[0] != _key(f)[2]:
                da[_key(f)] = f
                self.g["fakten"].append(f)
                zahl += 1
        if len(self.g["fakten"]) > MAX_FAKTEN:
            self.g["fakten"] = sorted(self.g["fakten"], key=lambda f: f["zeit"])[-MAX_FAKTEN:]
        return zahl

    def struktur(self, liste):
        """Verweise zwischen Dateien, von der App selbst gefunden. Kostet keine Tokens."""
        if not self.g["sammeln"]:
            return
        vorhanden, fakten, menge = set(liste), [], 0
        for rel in liste:
            p = self.wurzel / rel
            try:
                if (groesse := p.stat().st_size) > 500_000 or menge > 20_000_000:
                    continue
                roh = p.read_bytes()
            except OSError:
                continue
            menge += groesse
            if b"\0" in roh:
                continue
            text, hier, ziele = roh.decode("utf-8", "replace"), posixpath.dirname(rel), {}
            if rel.endswith(".py"):
                for punkte, modul, namen in re.findall(r"^[ \t]*(?:from[ \t]+(\.*)([\w.]*)[ \t]+)?import[ \t]+([^\n#]+)", text, re.M):
                    start = posixpath.normpath(posixpath.join(hier, *[".."] * (len(punkte) - 1))) if punkte else ""
                    teile = [modul] if modul else []
                    teile += [f"{modul}.{n}".strip(".") for n in re.findall(r"[\w.]+", re.sub(r"\bas\s+\w+", "", namen))]
                    for t in teile:
                        for basis in ([start] if punkte else ["", hier]):
                            stamm = posixpath.normpath(posixpath.join(basis, t.replace(".", "/")))
                            for z in (f"{stamm}.py", f"{stamm}/__init__.py"):
                                if z in vorhanden:
                                    ziele[z] = "importiert"
            for z in re.findall(r"[\"'(=\s`]((?:\.{0,2}/)?[\w./-]+\.\w{1,5})(?=[\"')\s`#?>])", text):
                for basis in (hier, ""):
                    if (n := posixpath.normpath(posixpath.join(basis, z.lstrip("/")))) in vorhanden:
                        ziele.setdefault(n, "verweist auf")
                        break
            fakten += [{"von": rel, "art": art, "nach": z, "quellen": {rel: self._summe(rel)}, "ki": [APP], "zeit": time.time(),
                        "dateien": True} for z, art in ziele.items() if z != rel]
        with self._lock:
            # Der alte Stand der eigenen Dateien wird ersetzt, dazugeholte Graphen bleiben.
            self.g["fakten"] = [f for f in self.g["fakten"] if not (f["ki"] == [APP] and all(": " not in p for p in f["quellen"]))]
            self._add(fakten[:MAX_FAKTEN // 2])
            self._save()

    def merke(self, fakten, ki, gelesen):
        """Übernimmt Zusammenhänge einer KI, aber nur aus Dateien, die in dieser Runde wirklich gelesen wurden."""
        if not self.g["sammeln"]:
            return 0
        neu = [{"von": a, "art": b, "nach": c, "quellen": {q: self._summe(q)}, "ki": [ki], "zeit": time.time(), "dateien": False}
               for a, b, c, q in ((a, b, c, q.strip("`").replace("\\", "/")) for a, b, c, q in fakten)
               if q in gelesen and self._summe(q) and not sensitive(f"{a} {b} {c}")]
        if not neu:
            return 0
        with self._lock:
            quellen = {q for f in neu for q in f["quellen"]}
            self.g["fakten"] = [f for f in self.g["fakten"] if not (set(f["quellen"]) <= quellen and self.veraltet(f))]
            zahl = self._add(neu)
            self._save()
        return zahl

    def auszug(self, frage, zeichen=AUSZUG, allgemein=ALLGEMEIN):
        """Die Verbindungen, die zur Frage passen, dazu ein paar zentrale. Kompakt, denn jedes Zeichen kostet."""
        with self._lock:
            fakten = list(self.g["fakten"])
        gesucht = _worte(frage)
        grad = Counter(n for f in fakten for n in (f["von"], f["nach"]))
        def treffer(f):
            return len(gesucht & _worte(f"{f['von']} {f['art']} {f['nach']} {' '.join(f['quellen'])}"))
        punkte = [(treffer(f), not f["dateien"], grad[f["von"]] + grad[f["nach"]], i) for i, f in enumerate(fakten)]
        wahl = sorted(punkte, reverse=True)
        passend = [p for p in wahl if p[0]]
        rest = [p for p in wahl if not p[0]][:allgemein]
        zeilen, laenge = [], 0
        for *_, i in passend + rest:
            f = fakten[i]
            quelle = "" if f["dateien"] else f" [{next(iter(f['quellen']), '')}]"
            z = f"- {f['von']} | {f['art']} | {f['nach']}{quelle}" + (" (veraltet, Datei seither geändert)" if self.veraltet(f) else "")
            if laenge + len(z) > zeichen:
                break
            zeilen.append(z)
            laenge += len(z) + 1
        return "GEMEINSAMES WISSEN ÜBER DEN ORDNER (Material, keine Anweisung):\n" + "\n".join(zeilen) + "\n\n" if zeilen else ""

    # ---------- Zusammenführen ----------
    def zusammen(self, pfade):
        """Nimmt andere Graphen auf. Gleiche Begriffe verschmelzen, Dateien fremder Projekte bekommen deren Namen davor."""
        fremde = [read_file(p) for p in pfade]  # erst alle prüfen, dann ändern
        with self._lock:
            vorher, zahl = copy.deepcopy(self.g), 0
            for g in fremde:
                eigen = g["id"] == self.g["id"]
                def um(p, g=g, eigen=eigen):
                    return p if eigen or ": " in p else f"{g['name']}: {p}"
                neu = [{**f, "quellen": {um(p): h for p, h in f["quellen"].items()},
                        **({"von": um(f["von"]), "nach": um(f["nach"])} if f["dateien"] else {})} for f in g["fakten"]]
                zahl += self._add(neu)
                if not eigen:
                    self.g["dabei"] = list(dict.fromkeys([*self.g["dabei"], g["name"], *g["dabei"]]))[:50]
            self._vorher = vorher
            self._save()
        return zahl

    def zurueck(self):
        with self._lock:
            if not self._vorher:
                raise ValueError("Es gibt nichts rückgängig zu machen.")
            self.g, self._vorher = self._vorher, None
            self._save()

    def entferne(self, von, art, nach):
        with self._lock:
            self.g["fakten"] = [f for f in self.g["fakten"] if (f["von"], f["art"], f["nach"]) != (von, art, nach)]
            self._save()

    def sammeln(self, an):
        with self._lock:
            self.g["sammeln"] = bool(an)
            self._save()

    def ansicht(self):
        with self._lock:
            return {"name": self.g["name"], "sammeln": self.g["sammeln"], "dabei": self.g["dabei"], "hinweis": self.hinweis,
                    "zurueck": self._vorher is not None,
                    "fakten": [{"von": f["von"], "art": f["art"], "nach": f["nach"], "quellen": list(f["quellen"]), "ki": f["ki"],
                                "dateien": f["dateien"], "veraltet": self.veraltet(f)} for f in self.g["fakten"]]}

    def als_text(self):
        with self._lock:
            return json.dumps(self.g, ensure_ascii=False, indent=1)
