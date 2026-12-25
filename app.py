"""KI-Kollektiv: Desktop-App. Start: KI-Kollektiv starten.bat"""
import base64
import binascii
import json
import os
import queue
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from pathlib import Path

import keyring
import webview

from kollektiv.anhang import MAX_BYTES, einlesen
from kollektiv.anbieter import DemoProvider, explain, make_provider
from kollektiv import profil
from kollektiv.arbeitsordner import Arbeitsordner
from kollektiv.dateien import clean_name
from kollektiv.gemeinschaft import Gemeinschaft
from kollektiv.kosten import WOCHE, Kosten
from kollektiv.koordinator import TIEFE, Coordinator
from kollektiv.person import Person
from kollektiv.speicher import Store

try:  # Optionale Erweiterung, die nur auf dem eigenen Rechner liegt. Ohne sie laufen alle KIs über API-Schlüssel.
    from kollektiv.abo import WERKZEUG, make_abo, open_login, tool_state
except ModuleNotFoundError:
    WERKZEUG = {}

BASE = Path(__file__).resolve().parent
DIENST = "KI-Kollektiv"
MAX_ANHAENGE = 5
MESSBAR = .005  # Dollar Listenwert. Eine bloße Meldung lohnt keine Messung.
MODI = {"auto", "empfehlung", "sparsam", "team", "gemeinsam", "alle"}
ORIGINAL = {"claude": "https://claude.ai/new", "chatgpt": "https://chatgpt.com/", "deepseek": "https://chat.deepseek.com/"}

# Hier meldet man sich beim Anbieter an, auch mit Google, und erstellt den Schlüssel.
SCHLUESSELSEITE = {"claude": "https://platform.claude.com/settings/keys", "chatgpt": "https://platform.openai.com/api-keys",
                   "deepseek": "https://platform.deepseek.com/api_keys"}


class Api:
    """Alles ohne führenden Unterstrich ist aus dem Fenster heraus aufrufbar."""

    def __init__(self, demo=False):
        self._config = {k: v for k, v in json.loads((BASE / "modelle.json").read_text("utf-8")).items()
                        if not k.startswith("_")}
        self._force_demo = demo
        if demo:  # Die erzwungene Demo fasst echte Daten nicht an.
            self._demo_tmp = tempfile.TemporaryDirectory(prefix="ki-kollektiv-demo-", ignore_cleanup_errors=True)
            self._ordner, self._hinweis = Path(self._demo_tmp.name), ""
        else:
            self._ordner, self._hinweis = profil.open_folder(BASE / "daten", profil.ORDNER)
        self._profil = profil.load(self._ordner)
        self._events = queue.Queue()
        self._busy = threading.Lock()
        self._anhaenge, self._tmp, self._arbeit = {}, None, None
        self._build()

    def _keys(self):
        if self._force_demo:
            return {}
        return {ki: key for ki in self._config if (key := keyring.get_password(DIENST, ki))}

    def _abos(self):
        """KIs, die über ein Abo statt über einen Schlüssel laufen."""
        try:
            abos = json.loads((self._ordner / "einstellungen.json").read_text("utf-8")).get("abo", [])
        except (OSError, ValueError, AttributeError):
            return []
        return [] if self._force_demo else [k for k in WERKZEUG if k in abos]

    def _build(self):
        keys, abos = self._keys(), self._abos()
        self._demo = not keys and not abos
        if self._demo:
            providers, store = {k: DemoProvider(k, c) for k, c in self._config.items()}, Store(":memory:")
        else:
            providers = {k: make_abo(k, c, self._ordner / "leer") if k in abos else make_provider(k, c, keys[k])
                         for k, c in self._config.items() if k in abos or k in keys}
            store = Store(self._ordner / "erfahrung.db")
        self._active = list(providers)
        self._gem = Gemeinschaft(BASE / "gemeinschaft", self._ordner, self._config)
        self._co = Coordinator(providers, self._config, store, self._events.put, self._gem,
                               None if self._demo else self._ordner / "bilder",
                               Kosten(None if self._demo else self._ordner / "kontingent.json"))
        self._co.ordner = self._arbeit
        self._co.person = Person(None if self._demo else self._ordner / "ich.json")
        self._co.person.themen(store.topic_history())

    def _run(self, fn, *args):
        if not self._busy.acquire(blocking=False):
            return {"fehler": "Es läuft noch eine Runde."}

        def work():
            co, beginn, runde = self._co, time.time(), {}
            for ki in co.abo:
                self._still(getattr(co.providers[ki], "messbeginn", None))
            try:
                fn(*args)
            except Exception as e:
                self._events.put({"typ": "fertig", "grund": explain(e)})
            finally:
                for ki in co.abo:
                    if (wert := co.store.list_value(ki, beginn)) > MESSBAR and (vorher := self._still(getattr(co.providers[ki], "anfang", None))):
                        runde[ki] = vorher, wert
                self._busy.release()
            self._kontingente(co, runde)
        threading.Thread(target=work, daemon=True).start()
        return {}

    @staticmethod
    def _still(fn, *args):
        """Eine Messung darf nie eine Antwort stören. Ohne neuen Stand gilt der letzte weiter."""
        try:
            return fn(*args) if fn else None
        except Exception:
            return None

    def _kontingente(self, co=None, runde=None):
        """Liest den Stand der Wochenkontingente und das DeepSeek-Guthaben. runde: {ki: (Stand vorher, Listenwert)}"""
        co = co or self._co
        for ki, p in co.providers.items():
            if ki in co.abo:
                gemessen = (runde or {}).get(ki)
                if stand := self._still(p.kontingent, *([True] if gemessen else [])):
                    co.kosten.melde(ki, stand, co.store.list_value(ki, stand["bis"] - WOCHE), p)
                    if gemessen:
                        co.kosten.runde(ki, gemessen[0], stand, gemessen[1], p)
            elif (rest := self._still(getattr(p, "guthaben", None))) is not None:
                co.kosten.guthaben(ki, rest, co.store.list_value(ki, 0, abo=False))

    def status(self):
        return {"demo": self._demo, "aktiv": self._active, "abo": self._abos(), "schluessel": list(self._keys()),
                "profil": {**self._profil, "ordner": str(self._ordner), "hinweis": self._hinweis, "fest_demo": self._force_demo},
                "ordner": self._arbeit.pfad.name if self._arbeit else None,
                "werkzeug": {k: w["name"] for k, w in WERKZEUG.items()},
                "kis": {k: {"name": c["name"], "modell": c["antwort"]["modell"]} for k, c in self._config.items()}}

    # ---------- Profil ----------
    def profil_speichern(self, name, warnen, teilen):
        try:
            self._profil = profil.save(self._ordner, name, warnen, teilen)
            return {}
        except OSError:
            return {"fehler": "Das Profil konnte nicht gespeichert werden."}

    def ordner_oeffnen(self):
        os.startfile(self._ordner)
        return {}

    def verbrauch(self):
        self._kontingente()
        co, k = self._co, self._co.kosten
        abos = {ki: {"monat": k.monat(ki), "woche": k.woche(ki), "bonus": k.bonus(ki, co.providers[ki]), "prozent": k.d["stand"].get(ki, {}).get("prozent")
                     if k.d["stand"].get(ki, {}).get("bis", 0) > time.time() else None} for ki in co.abo}
        return {**co.store.usage(self._config, lambda ki: k.faktor(ki, co.providers.get(ki)), k.faktor), "abos": abos, **co.goals(),
                "gemessen": [ki for ki, p in co.providers.items() if k.gemessen(ki, p)],
                "guthaben": {ki: g["stand"] for ki, g in k.d["guthaben"].items() if ki in co.providers}, "preise": {k: c["antwort"] for k, c in self._config.items()}}

    def abopreis(self, ki, monat):
        if ki not in self._co.abo:
            return {"fehler": "Für diese KI ist kein Abo eingerichtet."}
        try:
            self._co.kosten.preis(ki, str(monat).replace(",", "."))
            return {}
        except ValueError as e:
            return {"fehler": str(e) if str(e).startswith("Bitte") else "Bitte gib eine Zahl ein, zum Beispiel 20."}

    def abobonus(self, ki, an):
        if ki in self._co.abo:
            self._co.kosten.setze_bonus(ki, bool(an))
        return {}

    # ---------- Anhänge ----------
    def anhaengen(self, name, inhalt):
        """Liest eine Datei ein, ohne sie zu verschicken. inhalt ist base64."""
        if len(self._anhaenge) >= MAX_ANHAENGE:
            return {"fehler": f"Es gehen höchstens {MAX_ANHAENGE} Anhänge auf einmal."}
        if not isinstance(inhalt, str) or len(inhalt) > MAX_BYTES * 1.4:
            return {"fehler": "Die Datei ist zu groß, höchstens 15 MB sind möglich."}
        if not self._tmp:  # verschwindet beim Beenden und bei einem neuen Gespräch
            self._tmp = tempfile.TemporaryDirectory(prefix="ki-kollektiv-", ignore_cleanup_errors=True)
        try:
            a = einlesen(name, base64.b64decode(inhalt, validate=True), self._tmp.name)
        except binascii.Error:
            return {"fehler": "Die Datei konnte nicht gelesen werden."}
        except ValueError as e:
            return {"fehler": str(e)}
        nr = uuid.uuid4().hex
        self._anhaenge[nr] = a
        return {"id": nr, "name": a.name, "info": a.beschreibung}

    # ---------- Arbeitsordner ----------
    def ordner_waehlen(self):
        """Gilt nur, solange die App läuft, damit kein Ordner unbemerkt freigegeben bleibt."""
        wahl = webview.windows[0].create_file_dialog(webview.FileDialog.FOLDER)
        return self._freigeben(wahl if isinstance(wahl, str) else wahl[0]) if wahl else {}

    def _freigeben(self, pfad):
        if self._busy.locked():
            return {"fehler": "Bitte warte, bis die laufende Runde fertig ist."}
        try:
            arbeit = Arbeitsordner(pfad, self._ordner / "sicherungen", [self._ordner])
            anzahl = len(arbeit.liste())
        except ValueError as e:
            return {"fehler": str(e)}
        except OSError:
            return {"fehler": "Der Ordner konnte nicht gelesen werden."}
        self._arbeit = self._co.ordner = arbeit
        return {"name": arbeit.pfad.name, "anzahl": anzahl, "wissen": len(arbeit.wissen.g["fakten"]), "hinweis": arbeit.wissen.hinweis}

    # ---------- Wissensgraph des Ordners ----------
    def wissen(self):
        return self._arbeit.wissen.ansicht() if self._arbeit else None

    def _wissen_aendern(self, was, *args):
        if not self._arbeit:
            return {"fehler": "Es ist kein Ordner geöffnet."}
        if self._busy.locked():
            return {"fehler": "Bitte warte, bis die laufende Runde fertig ist."}
        try:
            return {"wert": getattr(self._arbeit.wissen, was)(*args)}
        except ValueError as e:
            return {"fehler": str(e)}
        except OSError:
            return {"fehler": "Die Datei konnte nicht gelesen werden."}

    def wissen_zusammen(self):
        wahl = webview.windows[0].create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                                     file_types=("Wissensgraph (*.json)",))
        return self._wissen_aendern("zusammen", list(wahl)) if wahl else {}

    def wissen_zurueck(self):
        return self._wissen_aendern("zurueck")

    def wissen_entfernen(self, von, art, nach):
        return self._wissen_aendern("entferne", von, art, nach)

    def wissen_sammeln(self, an):
        return self._wissen_aendern("sammeln", an)

    def wissen_speichern(self):
        """Kopie zum Weitergeben. Hochgeladen wird nichts."""
        if not self._arbeit:
            return {"fehler": "Es ist kein Ordner geöffnet."}
        ziel = webview.windows[0].create_file_dialog(webview.FileDialog.SAVE, save_filename=f"Wissen {self._arbeit.pfad.name}.json")
        if not ziel:
            return {}
        ziel = ziel if isinstance(ziel, str) else ziel[0]
        if profil.in_project(ziel, BASE):
            return {"fehler": "Dieser Ordner könnte veröffentlicht werden. Bitte wähle einen anderen."}
        try:
            Path(ziel).write_text(self._arbeit.wissen.als_text(), "utf-8")
            return {"ok": "Gespeichert. Hochgeladen wurde nichts."}
        except OSError:
            return {"fehler": "Das Speichern hat nicht geklappt."}

    # ---------- Wissen über den Menschen ----------
    def ich(self):
        return {**self._co.person.ansicht(), "name": self._profil["name"] or "Du"}

    def ich_aendern(self, was, *args):
        if was not in ("eintragen", "bestaetige", "entferne", "schalte", "leeren"):
            return {"fehler": "Das geht nicht."}
        if self._busy.locked():
            return {"fehler": "Bitte warte, bis die laufende Runde fertig ist."}
        try:
            getattr(self._co.person, was)(*args)
            if was == "schalte" and args[0]:
                self._co.person.themen(self._co.store.topic_history())
            return {}
        except ValueError as e:
            return {"fehler": str(e)}

    def ordner_schliessen(self):
        self._arbeit = self._co.ordner = None
        return {}

    def aenderung(self, nr, an):
        ordner = next((o for r in self._co.rounds if (o := r["ordner"]) and nr in o.aenderungen), None)
        try:
            if not ordner:
                raise ValueError("Diese Änderung ist nicht mehr verfügbar.")
            ordner.setze(nr, bool(an))
            return {}
        except ValueError as e:
            return {"fehler": str(e)}
        except OSError:
            return {"fehler": "Die Datei konnte nicht geschrieben werden. Vielleicht ist sie noch geöffnet."}

    def entfernen(self, nr):
        self._anhaenge.pop(nr, None)
        return {}

    def fragen(self, frage, modus, tiefe="normal", frueher=True, bestaetigt=False):
        frage = str(frage).strip()
        if not frage or modus not in MODI or tiefe not in TIEFE:
            return {"fehler": "Bitte gib eine Frage ein."}
        anhaenge = list(self._anhaenge.values())
        if self._profil["warnen"] and not bestaetigt:
            funde = [f"{was} ({wo})" for wo, text in [("in deiner Frage", frage), *((f"in {a.name}", a.text) for a in anhaenge)]
                     for was in profil.sensitive(text)]
            if funde:
                return {"warnung": funde}
        if self._arbeit:
            self._arbeit.warnen = self._profil["warnen"]
        r = self._run(self._co.ask, frage, modus, anhaenge, tiefe, bool(frueher))
        if "fehler" not in r:
            self._anhaenge.clear()
        return r

    def einzeln(self, ki):
        return self._run(self._co.ask_one, ki)

    def zusammen(self):
        return self._run(self._co.exchange)

    # ---------- Im Original ----------
    def original(self, ki):
        """Text zum Kopieren. Er steht nie in der Adresse, sonst läge er im Browserverlauf."""
        return self._co.original_text(ki)

    def original_oeffnen(self, ki):
        webbrowser.open(ORIGINAL[ki])
        return {}

    def einfuegen(self, ki, text):
        text = str(text).strip()
        if self._busy.locked():
            return {"fehler": "Bitte warte, bis die laufende Runde fertig ist."}
        if ki not in ORIGINAL or not text or len(text) > 200_000 or not self._co.rounds:
            return {"fehler": "Bitte füge die Antwort in das Feld ein."}
        return {"id": self._co.add_original(ki, text), "anzahl": len(self._co.rounds[-1]["beitraege"])}

    def stoppen(self):
        self._co.stop.set()

    def ereignisse(self):
        out = []
        while not self._events.empty():
            out.append(self._events.get())
        return out

    def bewerten(self, beitrag_id, wert):
        self._co.rate(beitrag_id, wert)
        return {}

    # ---------- Ziele ----------
    def ziel_beenden(self, status, nr=None):
        if self._busy.locked():
            return {"fehler": "Bitte warte, bis die laufende Runde fertig ist."}
        try:
            self._co.end_goal(status, nr)
            return {"stand": self._co.goal_state()}
        except ValueError as e:
            return {"fehler": str(e)}

    # ---------- Bilder ----------
    def _bildpfad(self, name):
        if not isinstance(name, str) or not re.fullmatch(r"[0-9a-f]{32}\.(png|jpg)", name):
            raise ValueError("Unbekanntes Bild.")
        return self._co.ablage / name

    def bild(self, name):
        p = self._bildpfad(name)
        return f"data:image/{'png' if p.suffix == '.png' else 'jpeg'};base64,{base64.b64encode(p.read_bytes()).decode()}"

    def bild_speichern(self, name):
        p = self._bildpfad(name)
        return self._speichern(p, f"KI-Kollektiv{p.suffix}")

    def datei_speichern(self, nr, name):
        if not isinstance(nr, str) or not re.fullmatch(r"[0-9a-f]{32}\.[a-z]{2,4}", nr):
            raise ValueError("Unbekannte Datei.")
        name = clean_name(str(name))
        if not name or name.rsplit(".", 1)[1] != nr.rsplit(".", 1)[1]:
            raise ValueError("Unbekannte Datei.")
        return self._speichern(self._co.ablage / nr, name)

    def _speichern(self, p, name):
        ziel = webview.windows[0].create_file_dialog(webview.FileDialog.SAVE, save_filename=name)
        if not ziel:
            return {}
        ziel = ziel if isinstance(ziel, str) else ziel[0]
        if profil.in_project(ziel, BASE):
            return {"fehler": "Dieser Ordner könnte veröffentlicht werden. Bitte wähle einen anderen."}
        try:
            shutil.copyfile(p, ziel)
            return {"ok": "Gespeichert"}
        except OSError:
            return {"fehler": "Das Speichern hat nicht geklappt."}

    def graph(self):
        g = self._co.store.graph()
        for w in g["werte"]:
            w["kosten"] = self._co.real(w["ki"], w["kosten"])
        return g

    # ---------- Gemeinschaft ----------
    def gemeinschaft(self):
        """Fremde Erfahrung und die Vorschau der eigenen Datei. Die Demo hat nichts Echtes zu teilen."""
        paket = None if self._demo else self._gem.paket(self._co.store.contributions())
        return {**self._gem.uebersicht(), "paket": paket}

    def teilen(self):
        """Speichert die eigene Datei auf diesem Rechner. Hochgeladen wird nichts."""
        if not self._profil["teilen"]:
            return {"fehler": "Teilen ist in deinem Profil ausgeschaltet."}
        paket = None if self._demo else self._gem.paket(self._co.store.contributions())
        if not paket or not paket["werte"]:
            return {"fehler": "Es gibt noch keine eigenen Bewertungen."}
        ziel = webview.windows[0].create_file_dialog(webview.FileDialog.SAVE, save_filename=f"{paket['person']}.json")
        if not ziel:
            return {}
        try:
            Path(ziel if isinstance(ziel, str) else ziel[0]).write_text(
                json.dumps(paket, ensure_ascii=False, indent=1), "utf-8")
            return {"ok": "Gespeichert. Hochgeladen wurde nichts."}
        except OSError:
            return {"fehler": "Die Datei konnte nicht gespeichert werden."}

    def hinzufuegen(self):
        wahl = webview.windows[0].create_file_dialog(webview.FileDialog.OPEN, file_types=("Erfahrungsdatei (*.json)",))
        if not wahl:
            return {}
        try:
            self._gem.hinzufuegen(wahl[0])
            return {"ok": "Hinzugefügt."}
        except ValueError as e:
            return {"fehler": str(e)}
        except OSError:
            return {"fehler": "Die Datei konnte nicht gelesen werden."}

    def ausschliessen(self, person, an):
        self._gem.sperren(person, bool(an))
        return {}

    def schluessel_holen(self, ki):
        """Öffnet den normalen Browser. Im App-Fenster selbst lässt Google keine Anmeldung zu."""
        webbrowser.open(SCHLUESSELSEITE[ki])
        return {}

    def abo_status(self):
        return {ki: tool_state(ki) for ki in WERKZEUG}

    def anmelden(self, ki):
        try:
            open_login(ki)
            return {}
        except Exception as e:
            return {"fehler": explain(e)}

    def schluessel(self, eingaben, abos=()):
        """Leere Felder bleiben unverändert, None löscht den Schlüssel."""
        if not self._busy.acquire(blocking=False):
            return {"fehler": "Bitte warte, bis die laufende Runde fertig ist."}
        try:
            for ki, key in eingaben.items():
                if ki not in self._config:
                    continue
                if key is None:
                    if keyring.get_password(DIENST, ki):
                        keyring.delete_password(DIENST, ki)
                elif key.strip():
                    keyring.set_password(DIENST, ki, key.strip())
            (self._ordner / "einstellungen.json").write_text(json.dumps({"abo": [k for k in WERKZEUG if k in abos]}), "utf-8")
            self._build()
            return {}
        finally:
            self._busy.release()

    def neu(self):
        if self._busy.locked():
            return {"fehler": "Bitte warte, bis die laufende Runde fertig ist."}
        self._co.rounds.clear()
        self._co.ziel = None  # bleibt offen und lässt sich unter „Verbrauch“ noch abschließen
        self._anhaenge.clear()
        if self._tmp:
            self._tmp.cleanup()
            self._tmp = None
        self._co.last_used.clear()
        return {}


def create_window(demo=False):
    return webview.create_window("KI-Kollektiv", str(BASE / "ui" / "index.html"), js_api=Api(demo),
                                 width=1280, height=860, min_size=(760, 560))


if __name__ == "__main__":
    create_window("--demo" in sys.argv)
    webview.start()
