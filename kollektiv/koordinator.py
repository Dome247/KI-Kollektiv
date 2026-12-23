"""Koordination: Erst melden sich alle kurz, dann arbeitet nur, wer etwas beiträgt.

Die Auswahl selbst ist gewöhnliche Rechnung und kostet nichts.
"""
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .anbieter import KATEGORIEN, ProviderError, Usage, cost, explain
from .kompetenz import add_scores, expected_quality, supplement_rate

# Die Stellschrauben fürs Lernen (TOLERANZ, NEUGIER, ...) stehen in kompetenz.py.
MINDEST_EIGNUNG = 40  # So viel Prozent Aussicht auf eine hilfreiche Ergänzung muss es mindestens geben
CACHE_SEKUNDEN = 300
NICHTS = "NICHTS"

SYSTEM_ANTWORT = (
    "Du bist {name} und arbeitest in einem Kollektiv aus Claude, ChatGPT und DeepSeek für einen Menschen. "
    "Ziel ist das beste gemeinsame Ergebnis mit möglichst wenig Gesamtaufwand. Antworte in der Sprache der "
    "Frage, direkt und ohne Vorrede. Im Verlauf stehen Beiträge aller KIs mit Namen in eckigen Klammern; "
    "setze selbst keine solche Kennzeichnung vor deine Antwort."
)
SYSTEM_MELDUNG = (
    "Du schätzt für {name} ein, ob {name} zu einer Frage etwas Sinnvolles beitragen kann. {name} arbeitet im "
    "Kollektiv mit {andere}. Jeder unnötige Beitrag kostet Geld und Lesezeit, jeder fehlende gute Beitrag "
    "verschlechtert das Ergebnis. Beantworte die Frage nicht. Antworte nur mit einem JSON-Objekt mit diesen Feldern:\n"
    "beitragen (true/false): Hat {name} etwas beizutragen, das die anderen nicht ebenso gut und günstiger liefern?\n"
    "beitrag (Text): In einem Satz in der Sprache der Frage: was genau, oder warum nicht.\n"
    "kategorie (Text): genau eine von " + ", ".join(KATEGORIEN) + "\n"
    "themen (Liste): 1 bis 3 kurze Schlagworte zum Fachgebiet, ohne persönliche Angaben, keine Einzelheiten der "
    "Frage. Nimm passende bekannte Themen wörtlich.\n"
    "eignung (ganze Zahl 0-100): Wahrscheinlichkeit, dass der Mensch die Antwort als hilfreich bewertet.\n"
    "antwort_tokens (ganze Zahl): geschätzte Länge der Antwort in Tokens."
)


def pick(bids, modus):
    """bids: {ki: {beitragen, nutzen, ergaenzung}} -> (lead, [weitere])"""
    if not bids:
        return None, []
    pool = {k: b for k, b in bids.items() if b["beitragen"]} or bids  # Irgendwer muss antworten.
    lead = max(pool, key=lambda k: pool[k]["nutzen"])
    if modus == "sparsam":
        return lead, []
    if modus == "alle":
        return lead, [k for k in bids if k != lead]
    return lead, [k for k, b in bids.items()
                  if k != lead and b["beitragen"] and b["ergaenzung"] >= MINDEST_EIGNUNG]


def recommend(bids):
    """Beste Wahl für eine Empfehlung. Neugier zählt hier nicht, denn der Rat soll ehrlich sein."""
    pool = {k: b for k, b in bids.items() if b["beitragen"]} or bids
    return max(pool, key=lambda k: pool[k]["nutzen"] - pool[k]["neugier"])


def cents(kosten):
    c = kosten * 100
    return "unter 0,01 US-Cent" if c < .01 else f"etwa {c:.{1 if c >= 1 else 2}f} US-Cent".replace(".", ",")


def profile_text(profile, namen):
    lines = [f"- {namen[ki]}, {kat}: {w['quote']} % hilfreich bei {w['n']} Bewertungen, "
             f"selbst geschätzt {w['selbst']} %"
             for ki, kats in sorted(profile.items()) if ki in namen for kat, w in sorted(kats.items())]
    return "\n".join(lines) or "Noch keine Bewertungen vorhanden."


class Coordinator:
    def __init__(self, providers, config, store, emit, gemeinschaft=None):
        self.providers, self.config, self.store, self.emit = providers, config, store, emit
        self.gemeinschaft = gemeinschaft
        self.namen = {k: config[k]["name"] for k in providers}
        self.abo = {k for k, p in providers.items() if getattr(p, "abo", False)}
        self.rounds = []
        self.last_used = {}
        self.stop = threading.Event()

    # ---------- Verlauf ----------
    def history(self, before=None):
        out = []
        for r in self.rounds[:before]:
            if r["beitraege"]:
                out.append({"role": "user", "content": r["frage"]})
                out.append({"role": "assistant", "content": "\n\n".join(
                    f"[{self.namen[ki]}]\n{b['text']}" for ki, b in r["beitraege"].items())})
        return out

    # ---------- Phase 1: Meldungen ----------
    def _bid(self, ki, frage, profile):
        name = self.namen[ki]
        andere = " und ".join(n for k, n in self.namen.items() if k != ki) or "niemandem sonst"
        verlauf = self.history(len(self.rounds) - 1)
        kontext = ""
        if verlauf:
            alt = verlauf[-1]["content"]
            kontext = (f"LETZTE FRAGE:\n{verlauf[-2]['content'][:1000]}\n\nLETZTE ANTWORT (gekürzt):\n{alt[:1500]}\n\n")
        prompt = (f"BISHERIGE BEWERTUNGEN DURCH DEN MENSCHEN:\n{profile_text(profile, self.namen)}\n\n"
                  f"BEKANNTE THEMEN: {', '.join(self.store.known_topics()) or 'keine'}\n\n{kontext}FRAGE:\n{frage}")
        start = time.perf_counter()
        bid, u = self.providers[ki].bid(SYSTEM_MELDUNG.format(name=name, andere=andere), prompt)
        sekunden, kosten = time.perf_counter() - start, cost(self.config[ki], "meldung", u)
        self.store.measure(ki, self.config[ki]["meldung"]["modell"], "meldung", "ok", u, sekunden, kosten,
                           abo=ki in self.abo)
        return bid, kosten

    def estimate(self, ki, bid, frage):
        """Grenzkosten: Wer den Verlauf noch im Cache hat, 'steht schon neben dem Wasserhahn'."""
        verlauf = sum(len(m["content"]) for m in self.history(len(self.rounds) - 1)) // 4
        warm = time.time() - self.last_used.get(ki, 0) < CACHE_SEKUNDEN
        u = Usage(eingabe=len(frage) // 4 + 200 + (0 if warm else verlauf), cache=verlauf if warm else 0,
                  ausgabe=int(self.store.usual_output(ki, "haupt") or bid["antwort_tokens"]))
        return cost(self.config[ki], "antwort", u)

    # ---------- Phase 2: Beiträge ----------
    def _contribute(self, ki, runde, rolle, nr):
        frage = runde["frage"]
        prompt = frage
        haupt = runde["beitraege"].get(runde["lead"])
        if rolle == "ergaenzung" and haupt:
            prompt = (f"{frage}\n\n---\nDiese Hauptantwort liegt schon vor, von {self.namen[runde['lead']]}:\n\n"
                      f"{haupt['text']}\n\n---\nErgänze nur, was fehlt, falsch ist oder deutlich besser geht. Wiederhole "
                      f"nichts und fasse dich kurz. Gibt es nichts Wesentliches, antworte nur mit dem Wort {NICHTS}.")
        self.emit({"typ": "start", "ki": ki, "rolle": rolle})
        teile, verbrauch, fehler, abgebrochen = [], [], None, False
        start = time.perf_counter()
        gen = self.providers[ki].answer(SYSTEM_ANTWORT.format(name=self.namen[ki]), self.history(nr), prompt, verbrauch)
        try:
            for t in gen:
                if t:  # Leere Stücke sind nur ein Lebenszeichen, damit der Stopp-Knopf sofort wirkt.
                    teile.append(t)
                    self.emit({"typ": "text", "ki": ki, "text": t})
                if self.stop.is_set():
                    abgebrochen = True
                    break
        except Exception as e:  # Ein ausgefallener Anbieter darf die anderen nicht mitreißen.
            fehler = explain(e)
        finally:
            gen.close()
        sekunden = time.perf_counter() - start
        text = "".join(teile).strip()
        nichts = rolle == "ergaenzung" and text.strip(" .*\"'").upper() == NICHTS
        if verbrauch:
            u = verbrauch[-1]
            self.last_used[ki] = time.time()
        else:  # Abgebrochen: Der Anbieter meldet keinen Verbrauch, also schätzen.
            u = Usage(eingabe=(len(prompt) + sum(len(m["content"]) for m in self.history(nr))) // 4 if teile else 0,
                      ausgabe=len(text) // 3)
        kosten = cost(self.config[ki], "antwort", u)
        beitrag_id = None
        if text and not nichts and not fehler:
            runde["beitraege"][ki] = {"text": text}
            if not abgebrochen:
                beitrag_id = self.store.add(ki, runde["kategorie"], rolle, frage, text,
                                            runde["meldungen"][ki]["eignung"], kosten, u.ausgabe, runde["themen"])
        elif not text and not fehler and not abgebrochen:
            fehler = "Es kam eine leere Antwort zurück."
        ergebnis = "fehler" if fehler else "abgebrochen" if abgebrochen else "nichts" if nichts else "ok"
        self.store.measure(ki, self.config[ki]["antwort"]["modell"], rolle, ergebnis, u, sekunden, kosten,
                           not verbrauch, beitrag_id, ki in self.abo, runde["kategorie"])
        self.emit({"typ": "ende", "ki": ki, "id": beitrag_id, "kosten": kosten, "geschaetzt": not verbrauch,
                   "eingabe": u.eingabe + u.cache + u.cache_neu, "cache": u.cache, "ausgabe": u.ausgabe,
                   "sekunden": sekunden, "abo": ki in self.abo,
                   "nichts": nichts, "abgebrochen": abgebrochen, "fehler": fehler})

    # ---------- Ablauf ----------
    def ask(self, frage, modus):
        self.stop.clear()
        runde = {"frage": frage, "beitraege": {}, "meldungen": {}, "lead": None, "kategorie": "Alltag", "themen": []}
        self.rounds.append(runde)
        nr = len(self.rounds) - 1
        profile = self.store.profile()
        with ThreadPoolExecutor(max_workers=3) as ex:
            jobs = {ki: ex.submit(self._bid, ki, frage, profile) for ki in self.providers}
            for ki, job in jobs.items():
                try:
                    bid, kosten = job.result()
                    runde["meldungen"][ki] = bid
                    self.emit({"typ": "meldungskosten", "ki": ki, "kosten": kosten, "abo": ki in self.abo})
                except Exception as e:
                    self.emit({"typ": "ende", "ki": ki, "id": None, "kosten": 0, "fehler": explain(e)})
        bids = runde["meldungen"]
        if not bids:
            self.emit({"typ": "fertig", "grund": "Keine KI war erreichbar."})
            return
        stimmen = Counter(b["kategorie"] for b in bids.values())
        runde["kategorie"] = max(bids.values(), key=lambda b: (stimmen[b["kategorie"]], b["eignung"]))["kategorie"]
        runde["themen"] = self._topics(bids)
        erfahrungen = {}
        for e in self.store.contributions():
            if e["bewertung"] is not None:
                erfahrungen.setdefault(e["ki"], []).append(e)
        for ki, b in bids.items():
            modell, eigene = self.config[ki]["antwort"]["modell"], erfahrungen.get(ki, [])
            fremde = self.gemeinschaft and self.gemeinschaft.erfahrung(ki, runde["kategorie"], modell)
            b["qualitaet"], b["erfahrung"] = expected_quality(
                b["eignung"], eigene, runde["kategorie"], runde["themen"], modell, fremde=fremde)
            b["basis"] = {"eigene": sum(e["kategorie"] == runde["kategorie"] for e in eigene),
                          "fremde": fremde["bewertungen"] if fremde else 0,
                          "personen": fremde["personen"] if fremde else 0}
            b["ergaenzung"] = b["qualitaet"] * supplement_rate(self.store.supplements(ki, runde["kategorie"]))
            b["kosten"] = self.estimate(ki, b, frage)
        add_scores(bids)
        if modus == "empfehlung":
            runde["lead"] = lead = recommend(bids)
            self.emit({"typ": "plan", "modus": modus, "kategorie": runde["kategorie"], "themen": runde["themen"],
                       "lead": lead, "weitere": [], "meldungen": bids, "grund": self._advice(bids, lead)})
            self.emit({"typ": "fertig"})
            return
        lead, weitere = pick(bids, modus)
        runde["lead"] = lead
        self.emit({"typ": "plan", "kategorie": runde["kategorie"], "themen": runde["themen"], "lead": lead, "weitere": weitere,
                   "meldungen": bids, "grund": "Alle antworten unabhängig voneinander."
                   if modus == "alle" else self._reason(bids, lead)})
        if self.stop.is_set():
            pass
        elif modus == "alle":
            self._parallel([lead, *weitere], runde, "haupt", nr)
        else:
            self._contribute(lead, runde, "haupt", nr)
            # Fällt die Hauptantwort aus, springt der Nächstbeste ein.
            for ki in sorted((k for k in bids if k != lead), key=lambda k: -bids[k]["qualitaet"]):
                if runde["beitraege"] or self.stop.is_set():
                    break
                runde["lead"] = ki
                weitere = [k for k in weitere if k != ki]
                self._contribute(ki, runde, "haupt", nr)
            if not self.stop.is_set() and runde["beitraege"]:
                self._parallel(weitere, runde, "ergaenzung", nr)
        self.emit({"typ": "fertig"})

    def _topics(self, bids):
        """Häufigste Themen aller Meldungen. Bekannte Schreibweisen werden übernommen, damit nichts doppelt entsteht."""
        bekannt = {t.lower(): t for t in self.store.known_topics(1000)}
        zahl = Counter()
        for b in bids.values():
            for t in dict.fromkeys(x.lower() for x in b.get("themen", [])):
                zahl[t] += 1
            for t in b.get("themen", []):
                bekannt.setdefault(t.lower(), t)
        return [bekannt[t] for t, _ in zahl.most_common(3)]

    def _parallel(self, kis, runde, rolle, nr):
        if kis:
            with ThreadPoolExecutor(max_workers=3) as ex:
                list(ex.map(lambda k: self._contribute(k, runde, rolle, nr), kis))

    def ask_one(self, ki):
        """Eine KI nachträglich doch noch fragen, unabhängig von den anderen."""
        self.stop.clear()
        runde = self.rounds[-1]
        if ki not in runde["meldungen"] or ki in runde["beitraege"]:
            raise ProviderError("Diese KI kann hier nicht gefragt werden.")
        self._contribute(ki, runde, "haupt", len(self.rounds) - 1)
        self.emit({"typ": "fertig"})

    def _advice(self, bids, lead):
        """Empfehlung in Worten, mit der besten Alternative und der Grundlage."""
        n, b = self.namen, bids[lead]
        text = [f"Empfehlung: {n[lead]}. {round(b['qualitaet'])} % Aussicht auf eine hilfreiche Antwort, {cents(b['kosten'])}."]
        bester = max(bids, key=lambda k: bids[k]["qualitaet"])
        guenstig = min(bids, key=lambda k: bids[k]["kosten"])
        if round(bids[bester]["qualitaet"]) > round(b["qualitaet"]):
            x = bids[bester]
            faktor = x["kosten"] / b["kosten"] if b["kosten"] else 0
            preis = f"kostet aber etwa {faktor:.0f}-mal so viel" if faktor >= 1.5 else cents(x["kosten"])
            text.append(f"{n[bester]} hätte {round(x['qualitaet'])} %, {preis}.")
        elif bids[guenstig]["kosten"] < b["kosten"]:
            x = bids[guenstig]
            text.append(f"Günstiger wäre {n[guenstig]}: {round(x['qualitaet'])} %, {cents(x['kosten'])}.")
        g = b["basis"]
        teile = [f"{g['eigene']} eigene Bewertung{'en' * (g['eigene'] != 1)}"] if g["eigene"] else []
        if g["fremde"]:
            teile.append(f"{g['fremde']} von {g['personen']} anderen Person{'en' * (g['personen'] != 1)}"
                         if g["personen"] != 1 else f"{g['fremde']} von einer anderen Person")
        text.append(f"Grundlage in diesem Bereich: {' und '.join(teile)}." if teile else
                    f"Grundlage ist vor allem die Selbsteinschätzung, für {n[lead]} gibt es in diesem Bereich noch keine Bewertungen.")
        return " ".join(text)

    def _reason(self, bids, lead):
        n, b = self.namen, bids[lead]
        if len(bids) == 1:
            return f"{n[lead]} ist als einzige KI erreichbar."
        if not any(x["beitragen"] for x in bids.values()):
            return f"Niemand hat sich gemeldet, {n[lead]} übernimmt mit der besten Aussicht."
        pool = {k: x for k, x in bids.items() if x["beitragen"]}
        bester = max(pool, key=lambda k: pool[k]["qualitaet"])
        ohne_neugier = max(pool, key=lambda k: pool[k]["nutzen"] - pool[k]["neugier"])
        if ohne_neugier != lead:
            return f"{n[lead]} darf ran, weil hier noch wenig Erfahrung mit dieser KI vorliegt."
        if lead != bester:
            return f"{n[lead]} übernimmt: fast so gut geeignet wie {n[bester]}, aber mit weniger Aufwand."
        return f"{n[lead]} übernimmt mit {round(b['qualitaet'])} % erwarteter Trefferquote."
