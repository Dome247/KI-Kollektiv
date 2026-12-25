"""Voneinander lesen, aus Früherem lernen, Original-Antworten, Nachdenken und Dateien."""
import pytest
from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader

from test_bilder_web import plan
from test_kollektiv import Fake, ProviderError, bid, ends, setup
from kollektiv import dateien
from kollektiv.anbieter import Usage


class Redet(Fake):
    """Antwortet je nach Aufgabe anders und merkt sich, was es zu lesen bekam."""
    def __init__(self, name, e=80, pruefung="NICHTS", **k):
        super().__init__(bid(e), **k)
        self.name, self.pruefung, self.tiefen = name, pruefung, []

    def answer(self, s, h, p, out, tiefe="medium"):
        self.calls.append((h, p))
        self.tiefen.append(tiefe)
        if self.fail:
            raise ProviderError("kaputt")
        yield (f"Ergebnis {self.name}" if "beste gemeinsame Antwort" in p else self.pruefung if "Lies die Beiträge" in p
               else f"Entwurf {self.name}")
        out.append(Usage(100, 0, 0, 100))


def test_everyone_reads_the_others_then_one_result():
    a, b, c = Redet("A", 90, "B irrt bei x"), Redet("B"), Redet("C", 60)
    c.b["beitragen"] = False  # Auch wer sich zurückhalten würde, liest und schreibt hier mit.
    co, ev = setup(claude=a, chatgpt=b, deepseek=c)
    co.ask("Frage", "gemeinsam")
    for x, andere in ((a, "BC"), (b, "AC"), (c, "AB")):
        assert all(f"Entwurf {o}" in x.calls[1][1] for o in andere)
        assert "Entwurf" not in x.calls[0][1] and x.tiefen[1] == "low"
    letzter = next(x for x in (a, b, c) if len(x.calls) == 3)
    assert "B irrt bei x" in letzter.calls[2][1] and "NICHTS" not in letzter.calls[2][1]
    assert sum(len(x.calls) for x in (a, b, c)) == 7 and "Voraussichtlich" in plan(ev)["grund"]
    text = co.history()[1]["content"]
    assert "Gemeinsames Ergebnis" in text and "Entwurf" not in text
    entwurf = next(e for e in ev if e["typ"] == "ende" and e["rolle"] == "haupt" and e["ki"] == "chatgpt")
    co.rate(entwurf["id"], 1)
    assert "Entwurf B" in co.history()[1]["content"]
    fertig = next(e for e in ev if e["typ"] == "ende" and e["rolle"] == "gemeinsam")
    co.rate(fertig["id"], 1)
    assert co.rounds[0]["ergebnis"]["wert"] == 1
    assert "Entwurf B" not in co.history()[1]["content"]  # Das hilfreiche Ergebnis genügt.


def test_done_marker_is_removed_and_does_not_stop_the_others():
    a, b = Fake(bid(95), "FERTIG: Hallo"), Fake(bid(80), "FERTIG: Hallo")
    co, ev = setup(claude=a, chatgpt=b)
    co.ask("Frage", "team")
    enden = [e for e in ev if e["typ"] == "ende"]
    assert [e["rolle"] for e in enden] == ["haupt", "ergaenzung"]
    assert all(e["text"] == "Hallo" for e in enden)
    a.text = b.text = "FERTIG: NICHTS"
    co.ask("Frage", "team")
    assert [e for e in ev if e["typ"] == "ende"][-1]["nichts"]


def test_exchange_later_and_with_a_failure():
    a, b = Redet("A", 95), Redet("B")
    co, ev = setup(claude=a, chatgpt=b)
    co.ask("Frage", "sparsam")
    with pytest.raises(ProviderError):
        co.exchange()
    co.ask_one("chatgpt" if a.calls else "claude")
    a.fail = True
    co.exchange()
    assert co.rounds[0]["ergebnis"]["ki"] == "chatgpt"


def test_answer_from_the_website_joins_and_is_not_shared():
    a = Redet("A")
    co, ev = setup(claude=a)
    co.ask("Frage", "sparsam")
    assert "Entwurf A" in co.original_text("deepseek") and "Entwurf A" not in co.original_text("claude")
    nr = co.add_original("deepseek", "Von der Webseite")
    co.exchange()
    assert "Von der Webseite" in a.calls[-1][1] and co.rounds[0]["ergebnis"]
    co.rate(nr, 1)
    assert [x["modell"] for x in co.store.contributions() if x["id"] == nr] == [None]


def test_learns_from_helpful_answers_of_earlier_conversations():
    a = Redet("A")
    co, ev = setup(claude=a)
    co.ask("Wie pflanze ich Tomaten im Garten?", "sparsam")
    nr = ends(ev)["claude"]["id"]
    co.rounds.clear()
    co.ask("Welche Tomaten passen in meinen Garten?", "sparsam")
    assert "FRÜHEREN" not in a.calls[-1][1]
    co.rate(nr, 1)
    co.rounds.clear()
    co.ask("Welche Tomaten passen in meinen Garten?", "sparsam")
    assert "Entwurf A" in a.calls[-1][1] and "frühere hilfreiche" in plan(ev)["grund"]
    assert "FRÜHEREN" not in co.history()[0]["content"]
    co.rounds.clear()
    co.ask("Welche Tomaten passen in meinen Garten?", "sparsam", frueher=False)
    assert "FRÜHEREN" not in a.calls[-1][1]
    co.ask("Was ist die Hauptstadt von Peru?", "sparsam")
    assert "FRÜHEREN" not in a.calls[-1][1]


def test_thinking_depth_reaches_the_model_and_the_estimate():
    a = Redet("A")
    co, ev = setup(claude=a)
    kosten = []
    for t in ("schnell", "normal", "gruendlich"):
        co.rounds.clear()
        co.last_used.clear()
        co.store.usual_output = lambda ki, geplant: geplant
        co.ask("Frage", "sparsam", tiefe=t)
        kosten.append(plan(ev)["meldungen"]["claude"]["kosten"])
    assert a.tiefen == ["low", "medium", "high"] and kosten == sorted(set(kosten))


TEXT = """Bitte schön.

<<<DATEI ../../Übersicht.xlsx
Posten;Betrag
Miete;800
Strom;60.5
Summe;=SUM(B2:B3)
Böse;=WEBSERVICE("http://x")
Böse2;=cmd|'/c calc'!A1
PLZ;01234
DATEI>>>
"""
MD = "# Titel\n\nHallo **Welt** & <b>Größe</b>\n\n- eins\n- zwei\n\n1. a\n2. b\n\n|A|B|\n|--|--|\n|1|2|\n\n```\ncode\n```\n"


def test_builds_a_spreadsheet_without_dangerous_formulas(tmp_path):
    rest, fertig, fehler = dateien.extract(TEXT, tmp_path)
    assert rest == "Bitte schön." and not fehler and fertig[0]["name"] == "Übersicht.xlsx"
    blatt = load_workbook(tmp_path / fertig[0]["id"]).active
    assert [blatt.cell(r, 2).value for r in (2, 3, 4)] == [800, 60.5, "=SUM(B2:B3)"]
    assert [blatt.cell(r, 2).data_type for r in (4, 5, 6)] == ["f", "s", "s"]
    assert blatt["B7"].value == "01234"


def test_builds_word_and_pdf(tmp_path):
    text = f"<<<DATEI a.docx\n{MD}DATEI>>>\n<<<DATEI a.pdf\n{MD}DATEI>>>\n"
    _, (word, pdf), fehler = dateien.extract(text, tmp_path)
    doc = Document(tmp_path / word["id"])
    assert not fehler and doc.paragraphs[0].text == "Titel" and doc.tables[0].cell(1, 1).text == "2"
    inhalt = PdfReader(tmp_path / pdf["id"]).pages[0].extract_text()
    assert "Größe" in inhalt and "Titel" in inhalt and "1. a" in inhalt and "2. b" in inhalt


@pytest.mark.parametrize("name", ["x.exe", "x.bat", "x.js", "x", "x.pdf.lnk"])
def test_refuses_programs(tmp_path, name):
    rest, fertig, fehler = dateien.extract(f"<<<DATEI {name}\nx\nDATEI>>>", tmp_path)
    assert not fertig and fehler and not list(tmp_path.iterdir())


def test_file_in_a_round_is_offered_and_stays_changeable():
    a = Fake(bid(90), text=TEXT)
    co, ev = setup(claude=a)
    co.ask("Mach eine Tabelle", "sparsam")
    e = ends(ev)["claude"]
    assert e["text"] == "Bitte schön." and (co.ablage / e["dateien"][0]["id"]).is_file()
    assert "Strom;60.5" in co.history()[1]["content"]


def test_price_counts_subscriptions_by_share():
    a, b = Redet("A"), Redet("B")
    a.abo = True
    co, ev = setup(claude=a, deepseek=b)
    co.ask("Frage", "gemeinsam")
    k = [b["kosten"] for b in plan(ev)["meldungen"].values()]
    from kollektiv.koordinator import cents
    assert f"{cents(1.5 * sum(k) + max(k))}, Abos anteilig gerechnet." in plan(ev)["grund"]
