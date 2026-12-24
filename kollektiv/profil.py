"""Lokales Benutzerprofil: Persönliches liegt außerhalb des Projektordners und geht nie von selbst nach draußen.

Der Projektordner wird veröffentlicht oder weitergegeben, deshalb darf dort nichts Persönliches liegen.
"""
import json
import os
import re
from pathlib import Path

# Bewusst nicht Desktop oder Dokumente, denn die gleicht OneDrive oft automatisch ab.
ORDNER = Path(os.environ.get("KI_KOLLEKTIV_ORDNER") or Path.home() / ".ki-kollektiv")
VORGABE = {"name": "", "warnen": True, "teilen": False}


def open_folder(alt, neu):
    """Holt Daten einer älteren Version aus dem Projektordner. -> (Ordner, Hinweis für den Menschen)"""
    alt, neu, hinweis = Path(alt), Path(neu), ""
    if not neu.exists() and alt.is_dir():
        try:
            alt.rename(neu)  # Umbenennen klappt ganz oder gar nicht, es geht also nichts verloren.
        except OSError:
            return alt, ("Deine Daten liegen noch im Projektordner, weil sie gerade benutzt werden. Schließ alle Fenster der App "
                         "und starte sie neu. Gib den Projektordner bis dahin nicht weiter.")
    elif (alt / "erfahrung.db").exists():
        hinweis = f"Im Projektordner liegen noch ältere persönliche Daten: {alt}. Gib den Ordner so nicht weiter."
    neu.mkdir(parents=True, exist_ok=True)
    (neu / ".gitignore").write_text("*\n", "utf-8")  # Git übersieht den Ordner, egal wo er liegt.
    return neu, hinweis


def load(ordner):
    try:
        p = json.loads((Path(ordner) / "profil.json").read_text("utf-8"))
        return {k: p[k] if isinstance(p.get(k), type(v)) else v for k, v in VORGABE.items()}
    except (OSError, ValueError, AttributeError):
        return dict(VORGABE)


def save(ordner, name, warnen, teilen):
    p = {"name": " ".join(str(name).split())[:40], "warnen": bool(warnen), "teilen": bool(teilen)}
    (Path(ordner) / "profil.json").write_text(json.dumps(p, ensure_ascii=False), "utf-8")
    return p


def in_project(ziel, projekt):
    """Liegt das Ziel im Projekt oder in einem anderen Git-Ordner? Dann könnte es mit veröffentlicht werden."""
    ordner = Path(ziel).resolve().parent
    return any(p == Path(projekt).resolve() or (p / ".git").exists() for p in (ordner, *ordner.parents))


# ---------- Persönliches erkennen ----------
def _iban(m):
    x = re.sub(r"\s", "", m).upper()
    return 15 <= len(x) <= 34 and int("".join(str(int(c, 36)) for c in x[4:] + x[:4])) % 97 == 1


def _karte(m):
    z = [int(c) for c in re.sub(r"\D", "", m)][::-1]
    return 13 <= len(z) <= 19 and sum(z[::2]) % 10 == -sum(sum(divmod(2 * c, 10)) for c in z[1::2]) % 10


MUSTER = [
    ("ein Zugangsschlüssel", r"\b(?:sk-[\w-]{16,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|AKIA[A-Z0-9]{16})|-----BEGIN [A-Z ]*PRIVATE KEY", None),
    ("ein Passwort", r"(?i)\b(?:passwort|kennwort|password|pin)\b\s*(?:ist|lautet|is|[:=])\s*\S{4,}", None),
    ("eine IBAN", r"\b[A-Za-z]{2}\d{2}(?: ?[A-Za-z0-9]{4}){2,7}(?: ?[A-Za-z0-9]{1,3})?\b", _iban),
    ("eine Kartennummer", r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)", _karte),
    ("eine E-Mail-Adresse", r"\b[\w.+-]+@[\w-]+\.[\w.-]*[A-Za-z]{2,}", None),
    ("eine Telefonnummer", r"(?<![\w/.,-])(?:(?:\+|00)[1-9][\d ()/-]{7,16}\d|0\d{2,5}[ /-]\d[\d -]{4,11}\d)(?!\d)", None),
    ("eine Anschrift", r"(?i)\b[\wäöüß-]+(?:straße|strasse|str\.|weg|allee|gasse|platz)\s+\d{1,4}\s?[a-z]?\b", None),
    ("ein Geburtsdatum", r"(?i)\b(?:geboren|geburtsdatum|geb\.)\D{0,12}\d{1,2}\.\s?(?:\d{1,2}\.|[a-zä]+)\s?\d{2,4}", None),
]


def sensitive(text):
    """Was sieht nach persönlichen Angaben aus? Eine Hilfe gegen Versehen, keine vollständige Prüfung."""
    return [name for name, muster, echt in MUSTER
            if any(not echt or echt(m[0]) for m in re.finditer(muster, text))]
