"""Erfahrungsspeicher: Was hat welche KI beigetragen, und wie hilfreich war es?"""
import json
import re
import sqlite3
import threading
import time
from collections import Counter
from itertools import islice
from pathlib import Path

from .profil import sensitive


class Store:
    def __init__(self, path):
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute(
                """CREATE TABLE IF NOT EXISTS beitraege (
                    id INTEGER PRIMARY KEY, zeit REAL, ki TEXT, kategorie TEXT, rolle TEXT,
                    frage TEXT, antwort TEXT, selbst INTEGER, kosten REAL,
                    ausgabe_tokens INTEGER, bewertung INTEGER)"""
            )
            # Jeder Aufruf zählt, auch Meldungen und Ergänzungen ohne Inhalt: Auch sie sind Aufwand.
            self._db.execute(
                """CREATE TABLE IF NOT EXISTS messungen (
                    id INTEGER PRIMARY KEY, zeit REAL, ki TEXT, modell TEXT, art TEXT, ergebnis TEXT,
                    eingabe INTEGER, cache INTEGER, ausgabe INTEGER, sekunden REAL, kosten REAL,
                    geschaetzt INTEGER, beitrag_id INTEGER, abo INTEGER DEFAULT 0)"""
            )
            self._db.execute("CREATE TABLE IF NOT EXISTS themen (beitrag_id INTEGER, thema TEXT)")
            # Ein Ziel umfasst alle Fragen, bis der Mensch hat, was er wollte. status: offen, erreicht oder aufgegeben
            self._db.execute("CREATE TABLE IF NOT EXISTS ziele (id INTEGER PRIMARY KEY, zeit REAL, frage TEXT, runden INTEGER,"
                             " modus TEXT, status TEXT, allein TEXT, entwicklung REAL DEFAULT 0)")
            if "allein" not in {r["name"] for r in self._db.execute("PRAGMA table_info(ziele)")}:
                self._db.execute("ALTER TABLE ziele ADD COLUMN allein TEXT")
            if "entwicklung" not in {r["name"] for r in self._db.execute("PRAGMA table_info(ziele)")}:
                self._db.execute("ALTER TABLE ziele ADD COLUMN entwicklung REAL DEFAULT 0")
        self._upgrade(path)

    def _upgrade(self, path):
        """Ergänzt Spalten in älteren Dateien. Vorher wird eine Sicherung angelegt."""
        with self._lock:
            da = {r["name"] for r in self._db.execute("PRAGMA table_info(messungen)")}
            neu = [s for s in ("abo INTEGER DEFAULT 0", "kategorie TEXT", "ziel INTEGER", "runde INTEGER", "geplant REAL") if s.split()[0] not in da]
            if not neu:
                return
            if str(path) != ":memory:":
                ziel = sqlite3.connect(str(Path(path).with_suffix(".sicherung.db")))
                self._db.backup(ziel)
                ziel.close()
            with self._db:
                for s in neu:
                    self._db.execute(f"ALTER TABLE messungen ADD COLUMN {s}")
                self._db.execute("UPDATE messungen SET kategorie=(SELECT kategorie FROM beitraege b"
                                 " WHERE b.id=beitrag_id) WHERE beitrag_id IS NOT NULL")

    def add(self, ki, kategorie, rolle, frage, antwort, selbst, kosten, ausgabe_tokens, themen=()):
        with self._lock, self._db:
            cur = self._db.execute(
                "INSERT INTO beitraege (zeit, ki, kategorie, rolle, frage, antwort, selbst, kosten, ausgabe_tokens)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (time.time(), ki, kategorie, rolle, frage, antwort, selbst, kosten, ausgabe_tokens),
            )
            self._db.executemany("INSERT INTO themen VALUES (?,?)", [(cur.lastrowid, t) for t in themen])
            return cur.lastrowid

    def measure(self, ki, modell, art, ergebnis, u, sekunden, kosten, geschaetzt=False, beitrag_id=None,
                abo=False, kategorie=None, ziel=None, geplant=None):
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO messungen (zeit, ki, modell, art, ergebnis, eingabe, cache, ausgabe, sekunden, kosten,"
                " geschaetzt, beitrag_id, abo, kategorie, ziel, runde, geplant) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (time.time(), ki, modell, art, ergebnis, u.eingabe + u.cache + u.cache_neu, u.cache, u.ausgabe,
                 sekunden, kosten, int(geschaetzt), beitrag_id, int(abo), kategorie, *(ziel or (None, None)), geplant))

    def list_value(self, ki, seit, abo=True):
        """Listenwert in Dollar, den die App seit diesem Zeitpunkt über das Abo oder die API verbraucht hat."""
        with self._lock:
            return self._db.execute("SELECT TOTAL(kosten) FROM messungen WHERE ki=? AND abo=? AND zeit>=?", (ki, int(abo), seit)).fetchone()[0]

    # ---------- Ziele ----------
    def new_goal(self, frage):
        with self._lock, self._db:
            return self._db.execute("INSERT INTO ziele (zeit, frage, runden, modus, status) VALUES (?,?,0,NULL,'offen')",
                                    (time.time(), " ".join(frage.split())[:120])).lastrowid

    def goal_round(self, nr, modus):
        """Zählt eine Frage zum Ziel. Wechselt die Arbeitsweise, gilt es als gemischt."""
        with self._lock, self._db:
            self._db.execute("UPDATE ziele SET runden=runden+1, modus=CASE WHEN modus IS NULL OR modus=? THEN ? ELSE 'gemischt' END"
                             " WHERE id=?", (modus, modus, nr))

    def goal_alone(self, nr, allein):
        """Merkt sich die Schätzung, was das Ziel mit nur einer KI kosten würde: {ki: Euro}"""
        with self._lock, self._db:
            self._db.execute("UPDATE ziele SET allein=? WHERE id=?", (json.dumps(allein), nr))

    def goal_learning(self, nr, euro):
        """Mehrkosten, die nur entstanden sind, um Erfahrung zu sammeln."""
        with self._lock, self._db:
            self._db.execute("UPDATE ziele SET entwicklung=entwicklung+? WHERE id=?", (euro, nr))

    def end_goal(self, nr, status):
        if status not in ("offen", "erreicht", "aufgegeben"):
            raise ValueError("Unbekannter Stand.")
        with self._lock, self._db:
            self._db.execute("UPDATE ziele SET status=? WHERE id=?", (status, nr))

    def goals(self, nr=None):
        """Ziele mit Listenwerten: kosten = [(ki, abo, Dollar)]. Neueste zuerst."""
        with self._lock:
            out = [{**dict(r), "kosten": [], "hub": [], "dran": [], "allein": json.loads(r["allein"] or "{}")} for r in self._db.execute(
                "SELECT * FROM ziele WHERE runden>0 AND (? IS NULL OR id=?) ORDER BY zeit DESC", (nr, nr))]
            je = {z["id"]: z for z in out}
            for r in self._db.execute("SELECT ziel, ki, abo, SUM(kosten) k, TOTAL(CASE WHEN art='meldung' THEN kosten END) h FROM messungen WHERE ziel IS NOT NULL"
                                      " AND (? IS NULL OR ziel=?) GROUP BY ziel, ki, abo", (nr, nr)):
                if r["ziel"] in je:
                    je[r["ziel"]]["kosten"].append((r["ki"], r["abo"], r["k"]))
                    je[r["ziel"]]["hub"].append((r["ki"], r["abo"], r["h"]))
            for r in self._db.execute("SELECT DISTINCT ziel, ki FROM messungen WHERE ziel IS NOT NULL AND art!='meldung' AND ergebnis='ok'"
                                      " AND (? IS NULL OR ziel=?)", (nr, nr)):
                if r["ziel"] in je:
                    je[r["ziel"]]["dran"].append(r["ki"])
        return out

    def goal_attempts(self):
        """Wie oft führte eine Antwort dieser KI ans Ziel? Jedes beendete Ziel zählt je KI einmal, egal wie lang es war.

        bewertung ist der Anteil der Fragen, mit denen das Ziel erreicht wurde: bei der ersten Frage 1, bei der vierten 1/4."""
        with self._lock:
            themen = {}
            for r in self._db.execute("SELECT beitrag_id, thema FROM themen"):
                themen.setdefault(r["beitrag_id"], []).append(r["thema"])
            rows = self._db.execute(
                "SELECT m.ziel, m.runde, m.ki, m.modell, m.zeit, m.kategorie, m.beitrag_id, z.status, z.runden FROM messungen m"
                " JOIN ziele z ON z.id=m.ziel WHERE z.status!='offen' AND m.art='haupt' AND m.ergebnis='ok' ORDER BY m.id").fetchall()
        je = {}
        for r in rows:
            e = je.setdefault((r["ziel"], r["ki"]), {"ki": r["ki"], "runden": set(), "themen": set(), "ziel": False})
            e.update(modell=r["modell"], zeit=r["zeit"], kategorie=r["kategorie"])
            e["runden"].add(r["runde"])
            e["themen"].update(themen.get(r["beitrag_id"], []))
            e["ziel"] |= r["status"] == "erreicht" and r["runde"] == r["runden"]
        return [{**e, "bewertung": e["ziel"] / len(e["runden"]), "themen": list(e["themen"])} for e in je.values()]

    def rate(self, beitrag_id, wert):
        if wert not in (0, 1, None):
            raise ValueError("Bewertung muss 0, 1 oder None sein")
        with self._lock, self._db:
            self._db.execute("UPDATE beitraege SET bewertung=? WHERE id=?", (wert, beitrag_id))

    def contributions(self):
        """Alle Beiträge mit Themen und Aufwand, ohne Texte."""
        with self._lock:
            themen = {}
            for r in self._db.execute("SELECT beitrag_id, thema FROM themen"):
                themen.setdefault(r["beitrag_id"], []).append(r["thema"])
            rows = self._db.execute(
                "SELECT b.id, b.zeit, b.ki, b.kategorie, b.bewertung, b.selbst, b.kosten, m.modell, m.sekunden,"
                " m.ausgabe FROM beitraege b LEFT JOIN messungen m ON m.beitrag_id=b.id GROUP BY b.id").fetchall()
        return [{**dict(r), "themen": themen.get(r["id"], [])} for r in rows]

    def topic_history(self):
        """Alle besprochenen Themen: [(thema, bereich, zahl der Fragen, zuerst, zuletzt)]. Ohne Themen zählt der Bereich."""
        with self._lock:
            return [tuple(r) for r in self._db.execute(
                "SELECT COALESCE(t.thema, b.kategorie), b.kategorie, COUNT(DISTINCT b.frage), MIN(b.zeit), MAX(b.zeit)"
                " FROM beitraege b LEFT JOIN themen t ON t.beitrag_id=b.id GROUP BY LOWER(COALESCE(t.thema, b.kategorie))")]

    def helpful(self, frage, themen, ohne=(), anzahl=2):
        """Früher als hilfreich bewertete Antworten, die zur Frage passen: gleiches Thema oder mehrere gleiche Wörter."""
        def words(t):
            return set(re.findall(r"\w{5,}", t.lower()))
        gesucht, worte = {t.lower() for t in themen}, words(frage)
        with self._lock:
            zu = {}
            for r in self._db.execute("SELECT beitrag_id, thema FROM themen"):
                zu.setdefault(r["beitrag_id"], set()).add(r["thema"].lower())
            rows = self._db.execute("SELECT id, ki, frage, antwort FROM beitraege WHERE bewertung=1 AND kategorie!='Bilder'"
                                    " ORDER BY id DESC LIMIT 1000").fetchall()
        treffer = []
        for r in rows:
            gleich = len(worte & words(r["frage"]))
            punkte = 2 * len(gesucht & zu.get(r["id"], set())) + gleich
            if r["id"] not in ohne and punkte >= 2:
                treffer.append((punkte, r["id"], dict(r)))
        # Persönliches geht nicht ungefragt ein zweites Mal hinaus.
        sauber = (t[2] for t in sorted(treffer, key=lambda t: t[:2], reverse=True)
                  if not sensitive(t[2]["frage"] + "\n" + t[2]["antwort"]))
        return list(islice(sauber, anzahl))

    def supplements(self, ki, kategorie):
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT zeit, ergebnis FROM messungen WHERE ki=? AND kategorie=? AND art='ergaenzung'"
                " AND ergebnis IN ('ok','nichts')", (ki, kategorie))]

    def known_topics(self, limit=40):
        with self._lock:
            return [r["thema"] for r in self._db.execute(
                "SELECT thema FROM themen GROUP BY thema ORDER BY COUNT(*) DESC, MAX(beitrag_id) DESC LIMIT ?", (limit,))]

    def graph(self):
        """Knoten und Verbindungen für die Anzeige."""
        werte, bereiche, themen = {}, Counter(), {}
        for b in self.contributions():
            bereiche[b["kategorie"]] += 1
            for t in b["themen"]:
                themen.setdefault(t, Counter())[b["kategorie"]] += 1
            for art, name in [("bereich", b["kategorie"]), *(("thema", t) for t in b["themen"])]:
                w = werte.setdefault((b["ki"], art, name), {"n": 0, "bewertet": 0, "hilfreich": 0, "selbst": 0,
                                                            "kosten": 0, "sekunden": 0, "gemessen": 0, "tokens": 0})
                w["n"] += 1
                w["selbst"] += b["selbst"]
                w["kosten"] += b["kosten"]
                if b["bewertung"] is not None:
                    w["bewertet"] += 1
                    w["hilfreich"] += b["bewertung"]
                if b["sekunden"] is not None:
                    w["gemessen"] += 1
                    w["sekunden"] += b["sekunden"]
                    w["tokens"] += b["ausgabe"]
        out = []
        for (ki, art, name), w in werte.items():
            g = w["gemessen"]
            sek = w["sekunden"] / g if g else None
            out.append({"ki": ki, "art": art, "name": name, "n": w["n"], "bewertet": w["bewertet"],
                        "hilfreich": w["hilfreich"], "selbst": round(w["selbst"] / w["n"]),
                        "kosten": w["kosten"] / w["n"], "sekunden": sek, "tokens": w["tokens"] / g if g else None})
        return {"bereiche": [k for k, _ in bereiche.most_common()], "werte": out,
                "themen": [{"name": t, "bereich": c.most_common(1)[0][0], "n": sum(c.values())}
                           for t, c in sorted(themen.items(), key=lambda x: -sum(x[1].values()))]}

    def profile(self):
        """{ki: {kategorie: {n, quote, selbst}}}, nur aus bewerteten Beiträgen."""
        with self._lock:
            rows = self._db.execute(
                "SELECT ki, kategorie, COUNT(*) n, AVG(bewertung)*100 quote, AVG(selbst) selbst"
                " FROM beitraege WHERE bewertung IS NOT NULL GROUP BY ki, kategorie"
            ).fetchall()
        out = {}
        for r in rows:
            out.setdefault(r["ki"], {})[r["kategorie"]] = {
                "n": r["n"], "quote": round(r["quote"]), "selbst": round(r["selbst"])}
        return out

    def usage(self, config, faktor=lambda ki: 1, dollar=lambda ki: 1):
        """Durchschnittswerte je KI und Bereich, plus Anteil der Abstimmung an den Gesamtkosten.

        faktor(ki): Euro je Dollar Listenwert beim jetzigen Zugang, dollar(ki): dasselbe für API-Aufrufe."""
        ok = "FROM messungen m LEFT JOIN beitraege b ON b.id=m.beitrag_id WHERE m.art!='meldung' AND m.ergebnis='ok'"
        werte = ("m.ki, COUNT(*) n, AVG(m.eingabe) eingabe, AVG(m.cache) cache, AVG(m.ausgabe) ausgabe,"
                 " AVG(m.sekunden) sekunden, AVG(m.kosten) kosten")
        with self._lock:
            je_ki = [dict(r) for r in self._db.execute(
                f"SELECT {werte}, SUM(b.bewertung) hilfreich, COUNT(b.bewertung) bewertet,"
                f" SUM(CASE WHEN b.bewertung IS NOT NULL THEN m.kosten END) kosten_bewertet {ok} GROUP BY m.ki")]
            je_bereich = [dict(r) for r in self._db.execute(
                f"SELECT {werte}, b.kategorie {ok} AND b.kategorie IS NOT NULL GROUP BY m.ki, b.kategorie")]
            summen = [dict(r) for r in self._db.execute(
                "SELECT ki, TOTAL(CASE WHEN abo=0 THEN kosten END) api,"
                " TOTAL(CASE WHEN abo=1 THEN kosten END) listenwert,"
                " TOTAL(CASE WHEN abo=0 AND (art='meldung' OR ergebnis='nichts') THEN kosten END) abstimmung,"
                " TOTAL(CASE WHEN abo=1 AND (art='meldung' OR ergebnis='nichts') THEN kosten END) abstimmung_abo"
                " FROM messungen GROUP BY ki ORDER BY ki")]
        for r in summen:
            r["real"] = r["api"] * dollar(r["ki"]) + r["listenwert"] * faktor(r["ki"])
        gesamt = sum(r["real"] for r in summen)
        abstimmung = sum(r["abstimmung"] * dollar(r["ki"]) + r["abstimmung_abo"] * faktor(r["ki"]) for r in summen)
        for r in je_bereich:
            r["kosten"] *= faktor(r["ki"])
        for r in je_ki:
            r["kosten"] *= faktor(r["ki"])
            p = config[r["ki"]]["antwort"]
            schreiben = r["ausgabe"] * p["ausgabe"]
            lesen = (r["eingabe"] - r["cache"]) * p["eingabe"] + r["cache"] * p["cache"]
            r["schreibanteil"] = round(100 * schreiben / (schreiben + lesen)) if schreiben + lesen else 0
            # Auch nicht hilfreiche Beiträge haben gekostet, deshalb alle bewerteten durch die hilfreichen.
            r["je_hilfreich"] = r["kosten_bewertet"] * faktor(r["ki"]) / r["hilfreich"] if r["hilfreich"] else None
        return {"ki": {r["ki"]: r for r in je_ki}, "bereich": je_bereich, "gesamt": gesamt,
                "abstimmung": abstimmung, "summen": summen}

    def bid_cost(self, ki):
        """Üblicher Listenwert einer Einschätzung, None ohne Erfahrung."""
        with self._lock:
            return self._db.execute("SELECT AVG(kosten) FROM (SELECT kosten FROM messungen WHERE ki=? AND art='meldung'"
                                    " AND ergebnis='ok' ORDER BY id DESC LIMIT 20)", (ki,)).fetchone()[0]

    def usual_base(self, ki, modell):
        """Was der Zugang selbst jedes Mal mitschickt: (Tokens, Anteil aus dem Cache). Die kürzeste letzte Frage zeigt es."""
        with self._lock:
            r = self._db.execute(
                "SELECT COUNT(*) n, MIN(eingabe) e, TOTAL(cache) c, TOTAL(eingabe) s FROM (SELECT eingabe, cache FROM messungen WHERE ki=?"
                " AND modell=? AND art='haupt' AND ergebnis='ok' AND geschaetzt=0 AND kategorie!='Bilder' ORDER BY id DESC LIMIT 30)",
                (ki, modell)).fetchone()
        return (r["e"], r["c"] / r["s"]) if r["n"] >= 3 and r["s"] else (0, 0)

    def usual_output(self, ki, geplant):
        """Ausgabe-Tokens für eine Antwort dieser geschätzten Länge, samt Nachdenken.

        Gelernt wird das Verhältnis von tatsächlicher zu geschätzter Länge. Ein bloßer Durchschnitt würde kurze Fragen nach
        langen Aufgaben viel zu teuer erscheinen lassen. Vorab gilt ein grober Startwert, DeepSeek denkt lange nach."""
        with self._lock:
            r = self._db.execute(
                "SELECT TOTAL(ausgabe) a, TOTAL(geplant) g FROM (SELECT ausgabe, geplant FROM messungen WHERE ki=? AND art='haupt'"
                " AND ergebnis='ok' AND geschaetzt=0 AND geplant>0 ORDER BY id DESC LIMIT 20)", (ki,)).fetchone()
        return geplant * (600 * {"deepseek": 4}.get(ki, 1) + r["a"]) / (600 + r["g"])
