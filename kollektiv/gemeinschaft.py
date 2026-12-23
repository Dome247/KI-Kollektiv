"""Gemeinsame Erfahrung: Zählwerte vieler Personen, je Person eine Datei.

Eine Datei enthält nur eine zufällige Kennung und Zahlen je KI-Modell und Bereich, nie Fragen, Antworten oder Themen.
Weil jede Bewertung zu einer Kennung gehört, lässt sich eine Person jederzeit vollständig ausschließen.
"""
import json
import re
import uuid
from datetime import date
from math import isfinite, sqrt
from pathlib import Path

from .anbieter import KATEGORIEN

GEWICHT_FREMDE = .2       # eine fremde Bewertung zählt ein Fünftel einer eigenen aus demselben Bereich
HOECHSTGEWICHT = 3        # alle fremden zusammen zählen höchstens so viel wie 3 eigene
HOECHSTENS_PRO_PERSON = 1000  # so viele Bewertungen je Modell und Bereich zählen von einer Person
GEWICHT_ALTES_MODELL = .3
AUFFAELLIG_AB = 10        # erst ab so vielen Bewertungen in einem Bereich wird verglichen
AUFFAELLIG_PERSONEN = 3   # und nur, wenn so viele andere Personen dort bewertet haben
VERGLEICH_PRO_PERSON = 10 # beim Vergleich wiegen alle ähnlich viel, sonst gälten bei einem Vielbewerter die Ehrlichen als auffällig
AUFFAELLIG_ABWEICHUNG = 4 # in Standardabweichungen

MAX_BYTES = 100_000
KENNUNG = re.compile(r"[0-9a-f]{32}")
MODELL = re.compile(r"[A-Za-z0-9._:/ -]{1,60}")


def _ganzzahl(x):
    return isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 100_000


def check(daten, kis):
    """Prüft eine fremde Datei streng und übernimmt nur bekannte Felder. Wirft ValueError."""
    if not isinstance(daten, dict) or daten.get("format") != 1 or not isinstance(daten.get("werte"), list):
        raise ValueError("Das ist keine gültige Erfahrungsdatei.")
    person, stand = daten.get("person"), daten.get("stand")
    if not isinstance(person, str) or not KENNUNG.fullmatch(person):
        raise ValueError("Die Kennung in der Datei ist ungültig.")
    if not isinstance(stand, str) or not re.fullmatch(r"\d{4}-\d{2}", stand):
        raise ValueError("Der Stand in der Datei ist ungültig.")
    werte, gesehen = [], set()
    for w in daten["werte"]:
        if not isinstance(w, dict):
            raise ValueError("Die Datei enthält ungültige Werte.")
        ki, modell, bereich, n, h, kosten = (w.get(k) for k in
                                             ("ki", "modell", "bereich", "bewertet", "hilfreich", "kosten"))
        if (not isinstance(ki, str) or ki not in kis or bereich not in KATEGORIEN
                or not isinstance(modell, str) or not MODELL.fullmatch(modell)
                or not _ganzzahl(n) or not _ganzzahl(h) or not 0 < n or h > n
                or isinstance(kosten, bool) or not isinstance(kosten, (int, float))
                or not isfinite(kosten) or not 0 <= kosten <= 100 or (ki, modell, bereich) in gesehen):
            raise ValueError("Die Datei enthält ungültige Werte.")
        gesehen.add((ki, modell, bereich))
        werte.append({"ki": ki, "modell": modell, "bereich": bereich, "bewertet": n, "hilfreich": h, "kosten": kosten})
    return {"format": 1, "person": person, "stand": stand, "werte": werte}


def _lies(pfad):
    pfad = Path(pfad)
    if pfad.stat().st_size > MAX_BYTES:
        raise ValueError("Die Datei ist zu groß.")
    try:
        return json.loads(pfad.read_text("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Das ist keine gültige Erfahrungsdatei.") from None


class Gemeinschaft:
    def __init__(self, mitgeliefert, eigen, config):
        self.mitgeliefert, self.eigen, self.config = Path(mitgeliefert), Path(eigen), config
        self.laden()

    # ---------- Eigene Datei ----------
    def kennung(self):
        """Zufällig erzeugt, ohne Bezug zu Name, Konto oder Rechner."""
        f = self.eigen / "kennung.txt"
        if f.is_file() and KENNUNG.fullmatch(k := f.read_text("utf-8").strip()):
            return k
        k = uuid.uuid4().hex
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(k, "utf-8")
        return k

    def paket(self, beitraege):
        """Fasst die eigenen Bewertungen zusammen. Genau das, was hier steht, landet in der Datei."""
        zellen = {}
        for b in beitraege:
            if b["bewertung"] is None or not b["modell"]:
                continue
            z = zellen.setdefault((b["ki"], b["modell"], b["kategorie"]), [0, 0, 0.0])
            z[0] += 1
            z[1] += b["bewertung"]
            z[2] += b["kosten"]
        return {"format": 1, "person": self.kennung(), "stand": date.today().strftime("%Y-%m"),
                "werte": [{"ki": ki, "modell": m, "bereich": k, "bewertet": n, "hilfreich": h,
                           "kosten": round(kosten / n, 5)} for (ki, m, k), (n, h, kosten) in sorted(zellen.items())]}

    # ---------- Fremde Dateien ----------
    def laden(self):
        personen, fehlerhaft = {}, 0
        for ordner in (self.mitgeliefert / "beitraege", self.eigen / "gemeinschaft"):  # Selbst Hinzugefügtes gilt.
            for f in sorted(ordner.glob("*.json")):
                try:
                    p = check(_lies(f), self.config)
                    personen[p["person"]] = p
                except (OSError, ValueError):
                    fehlerhaft += 1
        ich = self.eigen / "kennung.txt"
        if ich.is_file():
            personen.pop(ich.read_text("utf-8").strip(), None)  # Eigenes zählt schon voll.
        self.personen, self.fehlerhaft = personen, fehlerhaft
        self.fuer_alle_gesperrt = self._liste(self.mitgeliefert / "gesperrt.json")
        self.gesperrt = self._liste(self.eigen / "gesperrt.json")

    @staticmethod
    def _liste(pfad):
        try:
            return {x for x in _lies(pfad) if isinstance(x, str) and KENNUNG.fullmatch(x)}
        except (OSError, ValueError, TypeError):
            return set()

    def hinzufuegen(self, pfad):
        p = check(_lies(pfad), self.config)
        if p["person"] == self.kennung():
            raise ValueError("Das ist deine eigene Datei. Deine Bewertungen zählen schon.")
        ziel = self.eigen / "gemeinschaft" / f"{p['person']}.json"
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_text(json.dumps(p, ensure_ascii=False, indent=1), "utf-8")
        self.laden()

    def sperren(self, person, an):
        """Alle Bewertungen einer Person entfernen oder wieder aufnehmen. Die Datei bleibt liegen."""
        if not isinstance(person, str) or not KENNUNG.fullmatch(person):
            raise ValueError("Unbekannte Kennung.")
        neu = self.gesperrt | {person} if an else self.gesperrt - {person}
        self.eigen.mkdir(parents=True, exist_ok=True)
        (self.eigen / "gesperrt.json").write_text(json.dumps(sorted(neu)), "utf-8")
        self.gesperrt = neu

    # ---------- Auswertung ----------
    def _aktive(self):
        weg = self.gesperrt | self.fuer_alle_gesperrt
        return [p for k, p in self.personen.items() if k not in weg]

    def erfahrung(self, ki, bereich, modell):
        """-> {quote, gewicht, bewertungen, personen} für die Auswahl"""
        summe = gewicht = 0.0
        n, personen = 0, set()
        for p in self._aktive():
            for w in p["werte"]:
                if w["ki"] == ki and w["bereich"] == bereich:
                    g = min(w["bewertet"], HOECHSTENS_PRO_PERSON) * (1 if w["modell"] == modell else GEWICHT_ALTES_MODELL)
                    summe += g * w["hilfreich"] / w["bewertet"]
                    gewicht += g
                    n += w["bewertet"]
                    personen.add(p["person"])
        return {"quote": 100 * summe / gewicht if gewicht else 0, "bewertungen": n, "personen": len(personen),
                "gewicht": min(HOECHSTGEWICHT, GEWICHT_FREMDE * gewicht)}

    def _auffaellig(self, person, aktive):
        """Weicht jemand irgendwo sehr stark von allen anderen ab? Nur ein Hinweis, kein Beweis."""
        for w in person["werte"]:
            n = w["bewertet"]
            if n < AUFFAELLIG_AB:
                continue
            andere = [x for p in aktive if p is not person for x in p["werte"]
                      if all(x[k] == w[k] for k in ("ki", "modell", "bereich"))]
            if len(andere) < AUFFAELLIG_PERSONEN:
                continue
            m = [(min(x["bewertet"], VERGLEICH_PRO_PERSON), x["hilfreich"] / x["bewertet"]) for x in andere]
            zahl = sum(g for g, _ in m) + 2
            q = (sum(g * r for g, r in m) + 1) / zahl
            if abs(w["hilfreich"] - n * q) >= AUFFAELLIG_ABWEICHUNG * sqrt(q * (1 - q) * n * (1 + n / zahl)):
                return True
        return False

    def uebersicht(self):
        aktive = self._aktive()
        zellen = sorted({(w["ki"], w["bereich"]) for p in aktive for w in p["werte"]})
        werte = []
        for ki, bereich in zellen:
            e = self.erfahrung(ki, bereich, self.config[ki]["antwort"]["modell"])
            werte.append({"ki": ki, "bereich": bereich, **e})
        weg = self.gesperrt | self.fuer_alle_gesperrt
        return {"werte": werte, "fehlerhaft": self.fehlerhaft, "personen": sorted(
            ({"person": k, "stand": p["stand"], "bewertungen": sum(w["bewertet"] for w in p["werte"]),
              "gesperrt": k in weg, "fuer_alle": k in self.fuer_alle_gesperrt,
              "auffaellig": self._auffaellig(p, aktive)} for k, p in self.personen.items()),
            key=lambda x: (not x["auffaellig"], -x["bewertungen"]))}
