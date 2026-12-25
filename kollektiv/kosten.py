"""Realkosten: Was kostet eine Antwort wirklich, in Euro?

Gespeichert wird immer der Listenwert in Dollar, denn der hängt nur von den Tokens ab. Erst für Anzeige und Auswahl wird
umgerechnet: Bei API-Zugängen mit dem Wechselkurs. Bei einem Abo aus Monatspreis, Wochenpreis und dem Anteil des
Wochenkontingents, den ein Dollar Listenwert verbraucht. Geschenktes Kontingent wird herausgerechnet: Bei doppeltem
Guthaben sind 9 % verbraucht so viel wie 18 % des bezahlten Kontingents.

Einzelne Fragen verbrauchen weniger als ein Prozent, und die Anbieter melden nur ganze. Deshalb zählt die App die Stände vor
und nach vielen Fragen zusammen, im Mittel stimmt das. Bei DeepSeek gilt ebenso die Abbuchung vom echten Guthaben.
"""
import json
import threading
from pathlib import Path

EURO_JE_DOLLAR = .935   # Stand 24.12.2026
MONATSPREIS = 20.0      # Euro, in der App je Abo änderbar
WOCHEN = 52 / 12        # Wochen je Monat
WOCHE = 7 * 86400
MIN_PROZENT = 5         # Darunter ist der auf ganze Prozent gerundete Stand zu ungenau
MIN_BEZAHLT = .2         # Ab so viel Dollar Listenwert ist die auf Cent gerundete Abbuchung genau genug
FENSTER = 8             # so viele Kontingentwochen bleiben gemerkt


class Kosten:
    def __init__(self, pfad=None):
        self.pfad, self._lock = Path(pfad) if pfad else None, threading.Lock()
        self.d = {"preise": {}, "stand": {}, "wochen": {}, "bonus": {}, "direkt": {}, "guthaben": {}}
        try:
            alt = json.loads(self.pfad.read_text("utf-8")) if self.pfad else {}
            self.d.update({k: alt[k] for k in self.d if isinstance(alt.get(k), dict)})
        except (OSError, ValueError, AttributeError):
            pass

    def _sichern(self):
        if self.pfad:
            try:
                self.pfad.write_text(json.dumps(self.d), "utf-8")
            except OSError:
                pass  # Beim nächsten Stand klappt es wieder, eine Antwort darf daran nicht scheitern.

    def monat(self, ki):
        p = self.d["preise"].get(ki)
        return p if isinstance(p, (int, float)) and p > 0 else MONATSPREIS

    def woche(self, ki):
        return self.monat(ki) / WOCHEN

    def bonus(self, ki, anbieter=None):
        """Wievielfaches des bezahlten Kontingents es gerade gibt, sonst 1."""
        b = self.d["bonus"].get(ki, getattr(anbieter, "bonus", 1))
        return 2 if b == 2 else 1

    def setze_bonus(self, ki, an):
        with self._lock:
            self.d["bonus"][ki] = 2 if an else 1
            self._sichern()

    def preis(self, ki, monat):
        """Ab dem doppelten oder halben Preis ist es ein anderes Abo mit anderem Kontingent, dann beginnt die Beobachtung neu."""
        monat = float(monat)
        if not 1 <= monat <= 1000:
            raise ValueError("Bitte gib einen Monatspreis zwischen 1 und 1000 Euro ein.")
        with self._lock:
            if not .5 < monat / self.monat(ki) < 2:
                self.d["wochen"].pop(ki, None)
                self.d["stand"].pop(ki, None)
                self.d["direkt"].pop(ki, None)
            self.d["preise"][ki] = monat
            self._sichern()

    def melde(self, ki, stand, listenwert, anbieter=None):
        """stand: {prozent, bis} vom Anbieter. listenwert: Dollar, die diese App in derselben Woche verbraucht hat."""
        with self._lock:
            self.d["stand"][ki] = {"prozent": stand["prozent"], "bis": stand["bis"]}
            if stand["prozent"] >= MIN_PROZENT and listenwert > 0:
                # Nutzung außerhalb der App lässt den Wert nur steigen, nie fallen. Der kleinste ist also der ehrlichste.
                w, neu = self.d["wochen"].setdefault(ki, {}), stand["prozent"] * self.bonus(ki, anbieter) / listenwert
                bis = str(round(stand["bis"] / 3600))
                w[bis] = min(w.get(bis, neu), neu)
                for alt in sorted(w, key=int)[:-FENSTER]:
                    del w[alt]
            self._sichern()

    def runde(self, ki, vorher, nachher, listenwert, anbieter=None):
        """Prozentpunkte, die während einer Frage der App verbraucht wurden. Nutzung dazwischen zählt so nicht mit."""
        punkte = nachher["prozent"] - vorher["prozent"]
        if abs(nachher["bis"] - vorher["bis"]) > 3600 or punkte < 0 or listenwert <= 0:
            return  # Dazwischen begann eine neue Woche.
        with self._lock:
            d = self.d["direkt"].setdefault(ki, {"roh": 0, "punkte": 0, "listenwert": 0})
            d["roh"] += punkte
            d["punkte"] += punkte * self.bonus(ki, anbieter)
            d["listenwert"] += listenwert
            self._sichern()

    def guthaben(self, ki, stand, listensumme):
        """stand: echtes Restguthaben in Dollar. listensumme: Listenwert aller bisherigen API-Aufrufe dieser App."""
        with self._lock:
            g = self.d["guthaben"].setdefault(ki, {"stand": stand, "liste": listensumme, "bezahlt": 0, "listenwert": 0})
            if stand <= g["stand"]:  # Sonst wurde aufgeladen, dann beginnt nur der Vergleich neu.
                g["bezahlt"] += g["stand"] - stand
                g["listenwert"] += max(0, listensumme - g["liste"])
            g.update(stand=stand, liste=listensumme)
            self._sichern()

    def gemessen(self, ki, anbieter=None):
        """Beruht der Preis auf eigenen Messungen vor und nach den Fragen?"""
        if getattr(anbieter, "abo", False):
            return self.d["direkt"].get(ki, {}).get("roh", 0) >= MIN_PROZENT
        g = self.d["guthaben"].get(ki, {})
        return g.get("listenwert", 0) >= MIN_BEZAHLT and g["bezahlt"] > 0

    def faktor(self, ki, anbieter=None):
        """Echte Euro je Dollar Listenwert."""
        if not getattr(anbieter, "abo", False):
            g = self.d["guthaben"].get(ki, {})
            return EURO_JE_DOLLAR * (g["bezahlt"] / g["listenwert"] if self.gemessen(ki, anbieter) else 1)
        if self.gemessen(ki, anbieter):
            d = self.d["direkt"][ki]
            return d["punkte"] / d["listenwert"] * self.woche(ki) / 100
        werte = [w * self.woche(ki) / 100 for w in self.d["wochen"].get(ki, {}).values()]
        if start := getattr(anbieter, "prozent_je_dollar", None):  # gemessen mit einem Abo zum üblichen Monatspreis
            groesser = self.monat(ki) / MONATSPREIS  # Teurere Abos haben etwa im selben Maß mehr Kontingent.
            werte.append(start * self.woche(ki) / 100 / (groesser if groesser >= 2 else 1))
        return min(werte, default=EURO_JE_DOLLAR)
