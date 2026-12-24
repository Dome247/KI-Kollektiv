"""KI-Kollektiv: Desktop-App. Start: KI-Kollektiv starten.bat"""
import base64
import binascii
import json
import queue
import re
import shutil
import sys
import tempfile
import threading
import uuid
import webbrowser
from pathlib import Path

import keyring
import webview

from kollektiv.anhang import MAX_BYTES, einlesen
from kollektiv.anbieter import DemoProvider, explain, make_provider
from kollektiv.dateien import clean_name
from kollektiv.gemeinschaft import Gemeinschaft
from kollektiv.koordinator import TIEFE, Coordinator
from kollektiv.speicher import Store

try:  # Optionale Erweiterung, die nur auf dem eigenen Rechner liegt. Ohne sie laufen alle KIs über API-Schlüssel.
    from kollektiv.abo import WERKZEUG, make_abo, open_login, tool_state
except ModuleNotFoundError:
    WERKZEUG = {}

BASE = Path(__file__).resolve().parent
DIENST = "KI-Kollektiv"
EINSTELLUNGEN = BASE / "daten" / "einstellungen.json"
MAX_ANHAENGE = 5
MODI = {"empfehlung", "sparsam", "team", "gemeinsam", "alle"}
ORIGINAL = {"claude": "https://claude.ai/new", "chatgpt": "https://chatgpt.com/", "deepseek": "https://chat.deepseek.com/"}


class Api:
    """Alles ohne führenden Unterstrich ist aus dem Fenster heraus aufrufbar."""

    def __init__(self, demo=False):
        self._config = {k: v for k, v in json.loads((BASE / "modelle.json").read_text("utf-8")).items()
                        if not k.startswith("_")}
        self._force_demo = demo
        self._events = queue.Queue()
        self._busy = threading.Lock()
        self._anhaenge, self._tmp = {}, None
        self._build()

    def _keys(self):
        if self._force_demo:
            return {}
        return {ki: key for ki in self._config if (key := keyring.get_password(DIENST, ki))}

    def _abos(self):
        """KIs, die über ein Abo statt über einen Schlüssel laufen."""
        try:
            abos = json.loads(EINSTELLUNGEN.read_text("utf-8")).get("abo", [])
        except (OSError, ValueError, AttributeError):
            return []
        return [] if self._force_demo else [k for k in WERKZEUG if k in abos]

    def _build(self):
        keys, abos = self._keys(), self._abos()
        self._demo = not keys and not abos
        if self._demo:
            providers, store = {k: DemoProvider(k, c) for k, c in self._config.items()}, Store(":memory:")
        else:
            (BASE / "daten").mkdir(exist_ok=True)
            providers = {k: make_abo(k, c, BASE / "daten" / "leer") if k in abos else make_provider(k, c, keys[k])
                         for k, c in self._config.items() if k in abos or k in keys}
            store = Store(BASE / "daten" / "erfahrung.db")
        self._active = list(providers)
        self._gem = Gemeinschaft(BASE / "gemeinschaft", BASE / "daten", self._config)
        self._co = Coordinator(providers, self._config, store, self._events.put, self._gem,
                               None if self._demo else BASE / "daten" / "bilder")

    def _run(self, fn, *args):
        if not self._busy.acquire(blocking=False):
            return {"fehler": "Es läuft noch eine Runde."}

        def work():
            try:
                fn(*args)
            except Exception as e:
                self._events.put({"typ": "fertig", "grund": explain(e)})
            finally:
                self._busy.release()
        threading.Thread(target=work, daemon=True).start()
        return {}

    def status(self):
        return {"demo": self._demo, "aktiv": self._active, "abo": self._abos(), "schluessel": list(self._keys()),
                "werkzeug": {k: w["name"] for k, w in WERKZEUG.items()},
                "kis": {k: {"name": c["name"], "modell": c["antwort"]["modell"]} for k, c in self._config.items()}}

    def verbrauch(self):
        return {**self._co.store.usage(self._config), "preise": {k: c["antwort"] for k, c in self._config.items()}}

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

    def entfernen(self, nr):
        self._anhaenge.pop(nr, None)
        return {}

    def fragen(self, frage, modus, tiefe="normal", frueher=True):
        frage = str(frage).strip()
        if not frage or modus not in MODI or tiefe not in TIEFE:
            return {"fehler": "Bitte gib eine Frage ein."}
        anhaenge = list(self._anhaenge.values())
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
        try:
            shutil.copyfile(p, ziel if isinstance(ziel, str) else ziel[0])
            return {"ok": "Gespeichert"}
        except OSError:
            return {"fehler": "Das Speichern hat nicht geklappt."}

    def graph(self):
        return self._co.store.graph()

    # ---------- Gemeinschaft ----------
    def gemeinschaft(self):
        """Fremde Erfahrung und die Vorschau der eigenen Datei. Die Demo hat nichts Echtes zu teilen."""
        paket = None if self._demo else self._gem.paket(self._co.store.contributions())
        return {**self._gem.uebersicht(), "paket": paket}

    def teilen(self):
        """Speichert die eigene Datei auf diesem Rechner. Hochgeladen wird nichts."""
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
            EINSTELLUNGEN.parent.mkdir(exist_ok=True)
            EINSTELLUNGEN.write_text(json.dumps({"abo": [k for k in WERKZEUG if k in abos]}), "utf-8")
            self._build()
            return {}
        finally:
            self._busy.release()

    def neu(self):
        if self._busy.locked():
            return {"fehler": "Bitte warte, bis die laufende Runde fertig ist."}
        self._co.rounds.clear()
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
