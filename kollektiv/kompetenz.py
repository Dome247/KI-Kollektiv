"""Kompetenzgraph: Welche KI kann was, und mit welchem Aufwand?

Knoten sind KIs, Bereiche und Themen. Jede deiner Bewertungen verstärkt oder schwächt die Verbindungen dazwischen.
Alles ist gewöhnliche Rechnung auf diesem Rechner, es wird kein Modell trainiert.
"""
import time
from math import sqrt

VERTRAUEN = 4             # Selbsteinschätzung zählt so viel wie 4 Bewertungen von dir
GEWICHT_THEMA = 3.0       # eine Bewertung zum selben Thema zählt dreifach
GEWICHT_BEREICH = 1.0     # im selben Bereich einfach
GEWICHT_SONST = 0.1       # sonst nur als schwacher Hinweis
GEWICHT_ALTES_MODELL = .3 # Erfahrung mit einem Vorgängermodell gilt nur noch teilweise
HALBWERTSZEIT_TAGE = 90   # nach so vielen Tagen zählt eine Bewertung nur noch halb
NEUGIER = 6               # Bonus in Punkten für KIs, über die noch wenig bekannt ist
MINDEST_ANTEIL = .75      # Wer unter drei Vierteln der besten Aussicht liegt, kommt nicht nur wegen des Preises dran
MINDEST_CHANCE = 5        # Prozent, damit eine unpassende KI rechnerisch nicht unendlich teuer wird


def _alter(zeit, jetzt):
    return .5 ** (max(0, jetzt - zeit) / 86400 / HALBWERTSZEIT_TAGE)


def expected_quality(eignung, erfahrungen, kategorie, themen, modell, jetzt=None, fremde=None):
    """-> (erwartete Trefferquote in %, Gewicht der Erfahrung)

    erfahrungen: Zeilen einer KI mit bewertung, kategorie, themen, modell, zeit
    fremde: gemeinsame Erfahrung anderer Personen mit quote und gewicht (siehe gemeinschaft.py)
    """
    jetzt = jetzt or time.time()
    summe, gewicht, gesucht = VERTRAUEN * eignung, 0.0, {t.lower() for t in themen}
    for e in erfahrungen:
        if gesucht & {t.lower() for t in e["themen"]}:
            w = GEWICHT_THEMA
        else:
            w = GEWICHT_BEREICH if e["kategorie"] == kategorie else GEWICHT_SONST
        w *= _alter(e["zeit"], jetzt)
        if e["modell"] and e["modell"] != modell:
            w *= GEWICHT_ALTES_MODELL
        summe += w * 100 * e["bewertung"]
        gewicht += w
    if fremde:
        summe += fremde["gewicht"] * fremde["quote"]
        gewicht += fremde["gewicht"]
    return summe / (VERTRAUEN + gewicht), gewicht


def supplement_rate(versuche, jetzt=None):
    """Wie oft hatte diese KI wirklich etwas zu ergänzen? Beginnt optimistisch bei 100 %."""
    jetzt = jetzt or time.time()
    gewichte = [(_alter(v["zeit"], jetzt), v["ergebnis"] == "ok") for v in versuche]
    return (VERTRAUEN + sum(w for w, ok in gewichte if ok)) / (VERTRAUEN + sum(w for w, _ in gewichte))


def helpers(bids, lead, moeglich):
    """Wer soll die Hauptantwort ergänzen? Nur, wer die erwarteten Kosten bis zum Ziel wirklich senkt."""
    chance, preis, dazu = bids[lead]["chance"] / 100, bids[lead]["kosten"] + bids[lead].get("runde", 0), []
    for ki in sorted(moeglich, key=lambda k: bids[k]["kosten"] / max(1, bids[k]["ergaenzung"])):
        # Halb, weil KIs oft dieselben Lücken haben und eine Ergänzung deshalb seltener hilft als eine eigene Antwort.
        neu = 1 - (1 - chance) * (1 - bids[ki]["ergaenzung"] / 200)
        if (preis + bids[ki]["kosten"]) / neu < preis / chance:
            chance, preis = neu, preis + bids[ki]["kosten"]
            dazu.append(ki)
    return dazu, preis / chance


def add_scores(bids):
    """Rechnet auf das Ziel um: Führt eine Frage mit 50 % Aussicht ans Ziel, braucht es im Mittel zwei davon.

    kosten: eine Antwort dieser KI, runde: was bei jeder Frage ohnehin anfällt, chance: Aussicht je Frage in Prozent
    nutzen: 100 für die KI mit den geringsten Kosten bis zum Ziel, für andere entsprechend weniger, plus Neugier
    """
    for b in bids.values():
        b["chance"] = max(MINDEST_CHANCE, b.get("chance", b["qualitaet"]))
        b["fragen"] = 100 / b["chance"]
        b["zielkosten"] = (b["kosten"] + b.get("runde", 0)) * b["fragen"]
    minimum = min((b["zielkosten"] for b in bids.values()), default=0)
    beste = max((b["chance"] for b in bids.values() if b.get("beitragen", True)), default=0)
    for b in bids.values():
        b["neugier"] = NEUGIER / sqrt(1 + b.get("erfahrung", 0))
        b["nutzen"] = (100 * minimum / b["zielkosten"] if b["zielkosten"] else 100) + b["neugier"]
        if b["chance"] < MINDEST_ANTEIL * beste:
            b["nutzen"] -= 100
