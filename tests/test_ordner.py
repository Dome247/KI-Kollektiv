import io
import os

import pytest
from openpyxl import Workbook

from test_kollektiv import Fake, Usage, bid, ends, setup
from kollektiv.anhang import einlesen
from kollektiv.arbeitsordner import Arbeitsordner

AENDERE = "Ich mache es grün.\n<<<AENDERE stil/a.css\n<<<<<<< ALT\nfarbe: rot;\n=======\nfarbe: grün;\n>>>>>>> NEU\nAENDERE>>>\n"


@pytest.fixture
def ordner(tmp_path):
    d = tmp_path / "arbeit"
    (d / "stil").mkdir(parents=True)
    (d / "stil" / "a.css").write_bytes("a: b;\r\nfarbe: rot;\r\nc: Käse;".encode("cp1252"))
    (d / "notiz.txt").write_text("Hallo", "utf-8")
    (d / "kontakt.txt").write_text("oma@beispiel.de", "utf-8")
    (d / ".env").write_text("X=1", "utf-8")
    (d / "passwörter.txt").write_text("x", "utf-8")
    (d / ".git").mkdir()
    (d / ".git" / "config").write_text("x", "utf-8")
    (tmp_path / "draussen.txt").write_text("geheim", "utf-8")
    return Arbeitsordner(d, tmp_path / "sicherungen")


def test_reads_only_inside_and_never_secrets(ordner):
    assert ordner.liste() == ["kontakt.txt", "notiz.txt", "stil/a.css"]
    assert ordner.lies("notiz.txt") == "Hallo" and "Käse" in ordner.lies("stil\\a.css")
    for p in ("../draussen.txt", "stil/../../draussen.txt", str(ordner.pfad.parent / "draussen.txt"), "/etc/x", ".env", ".git/config",
              "passwörter.txt", "notiz.txt:strom", "gibtsnicht.txt", "", "..", ". ./x"):
        with pytest.raises(ValueError):
            ordner.lies(p)
    with pytest.raises(ValueError, match="E-Mail"):
        ordner.lies("kontakt.txt")
    ordner.warnen = False
    assert "oma" in ordner.lies("kontakt.txt")


def test_links_cannot_lead_outside(ordner):
    import subprocess
    ziel = ordner.pfad.parent / "fremd"
    ziel.mkdir()
    (ziel / "x.txt").write_text("geheim", "utf-8")
    if os.name != "nt" or subprocess.run(["cmd", "/c", "mklink", "/J", str(ordner.pfad / "link"), str(ziel)],
                                         capture_output=True).returncode:
        pytest.skip("keine Verknüpfungen möglich")
    assert not any("link" in p for p in ordner.liste())
    with pytest.raises(ValueError):
        ordner.lies("link/x.txt")
    assert ordner.vorschlaege("<<<DATEI link/neu.txt\nx\nDATEI>>>")[1] == []


def test_refuses_far_too_wide_folders(tmp_path):
    from pathlib import Path
    for p in (Path.home(), Path(Path.home().anchor), os.environ.get("SystemRoot", "/")):
        with pytest.raises(ValueError):
            Arbeitsordner(p, tmp_path)
    (tmp_path / "profil").mkdir()
    for p in (tmp_path, tmp_path / "profil"):
        with pytest.raises(ValueError, match="Profil"):
            Arbeitsordner(p, tmp_path, [tmp_path / "profil"])


def test_change_waits_for_consent_and_can_be_undone(ordner):
    datei = ordner.pfad / "stil" / "a.css"
    alt = datei.read_bytes()
    rest, (a,), fehler = ordner.vorschlaege(AENDERE)
    assert rest == "Ich mache es grün." and not fehler and datei.read_bytes() == alt
    assert "-farbe: rot;" in a.unterschied and "+farbe: grün;" in a.unterschied
    ordner.setze(a.id, True)
    assert datei.read_bytes() == alt.replace(b"rot", "grün".encode("cp1252"))
    assert [p.read_bytes() for p in ordner.sicherungen.iterdir()] == [alt]
    ordner.setze(a.id, False)
    assert datei.read_bytes() == alt
    datei.write_bytes(b"inzwischen anders")
    with pytest.raises(ValueError, match="inzwischen"):
        ordner.setze(a.id, True)
    assert datei.read_bytes() == b"inzwischen anders"


def test_new_file_and_refused_changes(ordner):
    _, (a,), _ = ordner.vorschlaege("<<<DATEI neu/liste.txt\neins\nDATEI>>>")
    p = ordner.pfad / "neu" / "liste.txt"
    assert not p.exists()
    ordner.setze(a.id, True)
    assert p.read_text() == "eins\n"
    ordner.setze(a.id, False)
    assert not p.exists()
    for name in ("x.bat", "x.ps1", "../x.txt", ".env", "a.lnk"):
        _, neu, fehler = ordner.vorschlaege(f"<<<DATEI {name}\nx\nDATEI>>>")
        assert not neu and fehler
    _, neu, fehler = ordner.vorschlaege(AENDERE.replace("farbe: rot;", "gibt es nicht"))
    assert not neu and "nicht eindeutig" in fehler[0]


class Liest(Fake):
    """Fordert erst eine Datei an und antwortet dann."""
    def __init__(self, b, antwort, wunsch="stil/a.css", stur=False):
        super().__init__(b)
        self.antwort, self.wunsch, self.stur, self.systeme = antwort, wunsch, stur, []

    def answer(self, s, h, p, out):
        self.calls.append((h, p))
        self.systeme.append(s)
        yield f"<<<LIES {self.wunsch}>>>" if self.stur or f"DATEI „{self.wunsch}“" not in p else self.antwort
        out.append(Usage(100, 0, 0, 10))


def test_a_round_with_reading_and_changing(ordner):
    a, b = Liest(bid(95), AENDERE), Liest(bid(70), "NICHTS")
    co, ev = setup(claude=a, deepseek=b)
    co.ordner = ordner
    co.ask("Mach die Farbe grün", "team")
    e = ends(ev)["claude"]
    assert len(a.calls) == 2 and "- stil/a.css" in a.calls[0][1] and "farbe: rot" in a.calls[1][1]
    assert e["eingabe"] == 200 and e["text"] == "Ich mache es grün." and e["aenderungen"][0]["pfad"] == "stil/a.css"
    assert len(b.calls) == 1 and "farbe: rot" in b.calls[0][1]  # bekommt die schon gelesene Datei gleich mit
    assert next(x for x in ev if x["typ"] == "liest")["dateien"] == ["stil/a.css"]
    ordner.setze(e["aenderungen"][0]["id"], True)
    assert "a.css: vom Menschen übernommen" in co.history()[1]["content"]
    co.ordner = None
    co.ask("Danke", "sparsam")
    assert "LIES" not in a.systeme[-1] if len(a.systeme) > 2 else "LIES" not in b.systeme[-1]


def test_withheld_file_is_reported_and_endless_reading_stops(ordner):
    a = Liest(bid(90), "Ohne geht es nicht.", "kontakt.txt")
    co, ev = setup(claude=a)
    co.ordner = ordner
    co.ask("Lies den Kontakt", "sparsam")
    assert "oma@" not in "".join(p for _, p in a.calls) and "zurückgehalten" in str([x for x in ev if x["typ"] == "liest"])
    b = Liest(bid(90), "", "notiz.txt", stur=True)
    co, ev = setup(claude=b)
    co.ordner = ordner
    co.ask("x", "sparsam")
    assert len(b.calls) == 4 and "zu viele" in ends(ev)["claude"]["fehler"]


def test_reads_excel(tmp_path):
    wb, puffer = Workbook(), io.BytesIO()
    wb.active.append(["Miete", 800])
    wb.active.append(["Summe", "=SUM(B1:B1)"])
    wb.save(puffer)
    assert "Miete;800\nSumme;=SUM(B1:B1)" in einlesen("a.xlsx", puffer.getvalue(), tmp_path).text


def test_window_interface_for_folders(ordner, tmp_path):
    import app
    a = app.Api(demo=True)
    assert a._freigeben(str(ordner.pfad)) ["anzahl"] == 3 and a.status()["ordner"] == "arbeit"
    assert "fehler" in a._freigeben(str(a._ordner)) and "fehler" in a.aenderung("x", True)
    a.ordner_schliessen()
    assert a._co.ordner is None
