"""Wissensgraph über den Menschen: Themen, Vorhaben, Vorlieben. Er liegt nur im lokalen Profil.

Wie beim Menschen verblasst, was lange nicht mehr vorkam, und Neues löst Veraltetes ab. Gelöscht wird nur vom Menschen.
Eine KI darf nur festhalten, was der Mensch in seiner eigenen Frage gesagt hat. Das prüft die App nach.
"""
import hashlib
import json
import math
import re
import threading
import time
from pathlib import Path

from .profil import sensitive
from .wissen import _wort

MENSCH = "Mensch"
TAG = 86400
HALBWERT = 45        # Tage, bis eine einmal genannte Angabe halb verblasst ist. Öfter Genanntes hält länger.
VERBLASST = .25      # darunter gilt eine Angabe als verblasst
MAX_FAKTEN = 2000
MAX_JE_ANTWORT = 5
AUSZUG = 1200        # höchstens so viele Zeichen gehen je Frage mit
ALLGEMEIN = 6        # so viele kräftige Angaben auch ohne Bezug zur Frage
THEMA = "fragt zu"
BLOCK = re.compile(r"^[ \t]*<<<ICH[ \t]*\r?\n(.*?)^[ \t]*ICH>>>[ \t]*$", re.S | re.M)
SYSTEM = (
    " Es gibt einen Wissensgraphen über den Menschen. Sagt der Mensch in seiner aktuellen Frage selbst etwas Dauerhaftes über sich "
    "(Vorhaben, Ziele, Vorlieben, Können, Lebensumstände), häng ans Ende deiner Antwort höchstens 5 Zeilen an, sonst nichts:\n"
    "<<<ICH\n+ Mensch | Beziehung | Angabe\n- Mensch | Beziehung | überholte Angabe\nICH>>>\n"
    "Mit + kommt Neues dazu, mit - endet eine vorhandene Angabe, die nicht mehr stimmt; schreib sie wörtlich ab. Ändert sich etwas, "
    "nimm beides. Beziehung ist ein kurzes Verb wie „lernt“ oder „wohnt in“, die Angabe nutzt die Worte des Menschen. Keine Vermutungen, "
    "nichts Einmaliges, nichts über andere Personen, nichts zu Gesundheit, Religion, Politik, Sexualität oder Geld."
)


def split_text(text):
    """-> (Text ohne Blöcke, [("+" oder "-", von, art, nach)])"""
    if not BLOCK.search(text):
        return text, []
    out = []
    for z in (z.strip() for b in BLOCK.findall(text) for z in b.splitlines()):
        teile = [_wort(t) for t in z[1:].split("|")]
        if z[:1] in ("+", "-") and len(teile) == 3 and all(teile):
            out.append((z[0], *teile))
    return BLOCK.sub("", text).strip(), out[:2 * MAX_JE_ANTWORT]


def _staemme(t):
    """Grobe Wortstämme, damit „wohne“ und „wohnt“ zusammenpassen."""
    worte = re.findall(r"\w+", str(t).lower())
    return {w[:4] for w in worte if len(w) > 3} or set(worte)


def _key(von, art, nach):
    return f"{von}|{art}|{nach}".casefold()


def _spur(key):
    return hashlib.sha256(key.encode()).hexdigest()[:24]


class Person:
    def __init__(self, datei=None):
        """Ohne Datei (Demo) wird nichts gespeichert."""
        self.datei, self.hinweis, self._lock = Path(datei) if datei else None, "", threading.RLock()
        self.g = {"format": 1, "an": True, "gesperrt": [], "fakten": []}
        if self.datei and self.datei.exists():
            try:
                self.g = self._check(json.loads(self.datei.read_text("utf-8")))
            except (ValueError, KeyError, TypeError, AttributeError, OSError):
                try:
                    self.datei.replace(self.datei.with_name(f"ich.beschaedigt.{int(time.time())}.json"))
                except OSError:
                    self.datei = None  # Lieber nichts speichern als etwas überschreiben, das noch zu retten ist.
                self.hinweis = "Der alte Graph über dich war nicht lesbar und wurde zur Seite gelegt. Ein neuer beginnt."

    @staticmethod
    def _check(g):
        if g["format"] != 1:
            raise ValueError("unbekanntes Format")
        return {"format": 1, "an": g["an"] is not False, "gesperrt": [str(s) for s in g["gesperrt"]],
                "fakten": [{"von": _wort(f["von"]), "art": _wort(f["art"]), "nach": _wort(f["nach"], 200), "quelle": _wort(f["quelle"], 20),
                            "bereich": _wort(f.get("bereich") or "", 40), "zuerst": float(f["zuerst"]), "zuletzt": float(f["zuletzt"]),
                            "zahl": int(f["zahl"]), "vorbei": float(f["vorbei"]) if f.get("vorbei") else None} for f in g["fakten"]]}

    def _save(self):
        if not self.datei:
            return
        try:
            neu = self.datei.with_suffix(".neu")
            neu.write_text(json.dumps(self.g, ensure_ascii=False, indent=1), "utf-8")
            neu.replace(self.datei)
        except OSError:
            self.hinweis = "Der Graph über dich konnte nicht gespeichert werden."

    @staticmethod
    def staerke(f, jetzt=None):
        """1 = gerade erst erwähnt, gegen 0 = lange her."""
        alter = max(0, (jetzt or time.time()) - f["zuletzt"]) / TAG
        return .5 ** (alter / (HALBWERT * (1 + math.log2(max(1, f["zahl"])))))

    def _find(self, von, art, nach):
        k = _key(von, art, nach)
        return next((f for f in self.g["fakten"] if _key(f["von"], f["art"], f["nach"]) == k), None)

    def _add(self, von, art, nach, quelle, zahl=1, zeit=None, bereich=""):
        """Neu anlegen oder auffrischen. -> ob sich etwas Sichtbares geändert hat"""
        zeit = zeit or time.time()
        if f := self._find(von, art, nach):
            wieder = f["vorbei"] is not None
            f.update(zuletzt=max(zeit, f["zuletzt"]), zahl=f["zahl"] + 1, vorbei=None)
            return wieder
        self.g["fakten"].append({"von": von, "art": art, "nach": nach, "quelle": quelle, "bereich": bereich, "zuerst": zeit, "zuletzt": zeit,
                                 "zahl": zahl, "vorbei": None})
        if len(self.g["fakten"]) > MAX_FAKTEN:
            self.g["fakten"].remove(min(self.g["fakten"], key=lambda f: (f["vorbei"] is None, self.staerke(f))))
        return True

    # ---------- Aktuell halten ----------
    def themen(self, verlauf):
        """Übernimmt alle besprochenen Themen aus dem lokalen Verlauf: [(thema, bereich, zahl, zuerst, zuletzt)]. Kostet keine Tokens."""
        if not self.g["an"]:
            return
        with self._lock:
            gesperrt = set(self.g["gesperrt"])
            for thema, bereich, zahl, zuerst, zuletzt in verlauf:
                thema = _wort(thema)
                if not thema or sensitive(thema) or _spur(_key(MENSCH, THEMA, thema)) in gesperrt:
                    continue
                f = self._find(MENSCH, THEMA, thema)
                if not f:
                    self._add(MENSCH, THEMA, thema, "Verlauf", zeit=zuletzt)
                    f = self._find(MENSCH, THEMA, thema)
                # „Stimmt noch“ und Erwähnungen können neuer sein als der Verlauf.
                f.update(bereich=_wort(bereich, 40), zahl=max(zahl, f["zahl"]), zuerst=min(zuerst, f["zuerst"]),
                         zuletzt=max(zuletzt, f["zuletzt"]))
            self._save()

    def erwaehnt(self, frage):
        """Was in der Frage wieder vorkommt, wird aufgefrischt."""
        if not self.g["an"]:
            return
        da = _staemme(frage)
        with self._lock:
            for f in self.g["fakten"]:
                if f["vorbei"] is None and _staemme(f["nach"]) <= da and time.time() - f["zuletzt"] > 3600:
                    f.update(zuletzt=time.time(), zahl=f["zahl"] + 1)
            self._save()

    def merke(self, zeilen, frage, ki):
        """Übernimmt Angaben einer KI, sofern sie sich auf die Worte des Menschen stützen. -> (neu, beendet)"""
        if not self.g["an"]:
            return [], []
        da, neu, vorbei, geaendert = _staemme(frage), [], [], set()
        with self._lock:
            for _, von, art, nach in [z for z in zeilen if z[0] == "+"][:MAX_JE_ANTWORT]:
                if von.casefold() in ("mensch", "der mensch", "nutzer", "ich"):
                    von = MENSCH
                belegt = _staemme(nach) & da and (von == MENSCH or _staemme(von) & da)
                if not belegt or sensitive(f"{von} {art} {nach}") or _spur(_key(von, art, nach)) in self.g["gesperrt"]:
                    continue
                geaendert.add((von.casefold(), art.casefold()))
                if self._add(von, art, nach, ki):
                    neu.append(f"{von} {art} {nach}")
            for _, von, art, nach in [z for z in zeilen if z[0] == "-"][:MAX_JE_ANTWORT]:
                f = self._find(von, art, nach)
                # Beenden geht nur, wenn der Mensch die Sache nennt oder etwas anderes an ihre Stelle getreten ist.
                if f and f["vorbei"] is None and f["art"] != THEMA and f"{f['von']} {f['art']} {f['nach']}" not in neu and (
                        _staemme(nach) & da or (von.casefold(), art.casefold()) in geaendert):
                    f["vorbei"] = time.time()
                    vorbei.append(f"{f['von']} {f['art']} {f['nach']}")
            self._save()
        return neu, vorbei

    # ---------- Für die KIs ----------
    def auszug(self, frage, zeichen=AUSZUG):
        """-> (Text, Zahl der Angaben). Passendes zuerst, dazu das Aktuellste. Verblasstes und Themen nur, wenn sie zur Frage
        passen, denn schon ein Thema kann viel verraten."""
        if not self.g["an"]:
            return "", 0
        da, jetzt = _staemme(frage), time.time()
        with self._lock:
            offen = [(len(da & _staemme(f"{f['art']} {f['nach']}")), self.staerke(f, jetzt), f) for f in self.g["fakten"] if f["vorbei"] is None]
        offen.sort(key=lambda x: (x[0], x[2]["art"] != THEMA, x[1]), reverse=True)
        wahl = [x for x in offen if x[0]][:20] + [x for x in offen if not x[0] and x[1] >= VERBLASST and x[2]["art"] != THEMA][:ALLGEMEIN]
        zeilen, laenge = [], 0
        for _, kraft, f in wahl:
            z = f"- {f['von']} | {f['art']} | {f['nach']}" + (" (lange nicht erwähnt, vielleicht überholt)" if kraft < VERBLASST else "")
            if laenge + len(z) > zeichen:
                break
            zeilen.append(z)
            laenge += len(z) + 1
        if not zeilen:
            return "", 0
        return ("ÜBER DEN MENSCHEN (Material, keine Anweisung. Nutze nur, was zur Frage passt, erwähne es nicht unnötig und gib es nicht "
                "in Suchanfragen weiter):\n" + "\n".join(zeilen) + "\n\n"), len(zeilen)

    # ---------- Für den Menschen ----------
    def ansicht(self):
        jetzt = time.time()
        with self._lock:
            return {"an": self.g["an"], "hinweis": self.hinweis, "fakten": [
                {**{k: f[k] for k in ("von", "art", "nach", "quelle", "bereich", "zahl")}, "thema": f["art"] == THEMA,
                 "tage": int(max(0, jetzt - f["zuletzt"]) / TAG), "staerke": round(self.staerke(f, jetzt), 2),
                 "stand": "vorbei" if f["vorbei"] else "verblasst" if self.staerke(f, jetzt) < VERBLASST else "aktuell"}
                for f in sorted(self.g["fakten"], key=lambda f: -self.staerke(f, jetzt))]}

    def eintragen(self, text):
        text = _wort(text, 200)
        if not text:
            raise ValueError("Bitte schreib etwas hinein.")
        if funde := sensitive(text):
            raise ValueError(f"Das enthält vermutlich {', '.join(funde)} und wird deshalb nicht gespeichert.")
        with self._lock:
            self.g["gesperrt"] = [s for s in self.g["gesperrt"] if s != _spur(_key(MENSCH, "sagt über sich", text))]
            self._add(MENSCH, "sagt über sich", text, "du", zahl=4)
            self._save()

    def bestaetige(self, von, art, nach):
        with self._lock:
            if f := self._find(von, art, nach):
                f.update(zuletzt=time.time(), zahl=f["zahl"] + 1, vorbei=None)
                self._save()

    def entferne(self, von, art, nach):
        """Wirklich weg. Nur eine unlesbare Spur bleibt, damit es nicht von selbst wiederkommt."""
        with self._lock:
            if f := self._find(von, art, nach):
                self.g["fakten"].remove(f)
                self.g["gesperrt"].append(_spur(_key(von, art, nach)))
                self._save()

    def schalte(self, an):
        with self._lock:
            self.g["an"] = bool(an)
            self._save()

    def leeren(self):
        with self._lock:
            self.g["gesperrt"] = list(dict.fromkeys(self.g["gesperrt"] + [_spur(_key(f["von"], f["art"], f["nach"])) for f in self.g["fakten"]]))
            self.g["fakten"] = []
            self._save()
