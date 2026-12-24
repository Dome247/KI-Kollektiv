import json
import time

import pytest

from test_kollektiv import Fake, Usage, bid, ends, setup
from kollektiv.person import MENSCH, TAG, Person, split_text


def offen(p):
    return {(f["von"], f["art"], f["nach"]) for f in p.g["fakten"] if not f["vorbei"]}


def plus(art, nach):
    return ("+", MENSCH, art, nach)


def alt(p, nach, tage):
    next(f for f in p.g["fakten"] if f["nach"] == nach)["zuletzt"] = time.time() - tage * TAG


def test_only_the_humans_own_words_count():
    p = Person()
    neu, _ = p.merke([plus("lernt", "Python programmieren"), plus("mag", "Jazz"), plus("erreichbar", "oma@beispiel.de")],
                     "Ich lerne gerade Python, schreib oma@beispiel.de", "Claude")
    assert neu == ["Mensch lernt Python programmieren"] and offen(p) == {(MENSCH, "lernt", "Python programmieren")}


def test_new_replaces_old_but_not_without_reason():
    p = Person()
    p.merke([plus("wohnt in", "Berlin"), plus("mag", "Kaffee")], "Ich wohne in Berlin und mag Kaffee", "Claude")
    assert "wohnt in | Berlin" in p.auszug("Ich wohne jetzt in Köln")[0]
    neu, vorbei = p.merke([plus("wohnt in", "Köln"), ("-", MENSCH, "wohnt in", "Berlin"), ("-", MENSCH, "mag", "Kaffee")],
                          "Ich wohne jetzt in Köln", "ChatGPT")
    assert vorbei == ["Mensch wohnt in Berlin"] and offen(p) == {(MENSCH, "wohnt in", "Köln"), (MENSCH, "mag", "Kaffee")}
    assert "Berlin" not in p.auszug("Berlin Köln wohnen")[0]
    assert p.merke([("-", MENSCH, "mag", "Kaffee")], "Ich trinke keinen Kaffee mehr", "Claude")[1] == ["Mensch mag Kaffee"]


def test_fades_unless_mentioned_or_confirmed():
    p = Person()
    p.merke([plus("lernt", "Gitarre"), plus("baut", "Gartenhaus")], "Ich lerne Gitarre und baue ein Gartenhaus", "Claude")
    alt(p, "Gitarre", 120)
    stand = {f["nach"]: f["stand"] for f in p.ansicht()["fakten"]}
    assert stand == {"Gitarre": "verblasst", "Gartenhaus": "aktuell"}
    assert "Gitarre" not in p.auszug("Was koche ich heute?")[0] and "vielleicht überholt" in p.auszug("Welche Gitarre?")[0]
    p.erwaehnt("Welche Gitarre?")
    assert p.ansicht()["fakten"][0]["stand"] == "aktuell" and "überholt" not in p.auszug("Gitarre")[0]
    alt(p, "Gitarre", 400)
    p.bestaetige(MENSCH, "lernt", "Gitarre")
    assert all(f["stand"] == "aktuell" for f in p.ansicht()["fakten"])


def test_often_mentioned_lasts_longer():
    f = {"zuletzt": time.time() - 120 * TAG, "zahl": 1}
    assert Person.staerke(f) < .25 < Person.staerke({**f, "zahl": 8})


def test_starts_with_all_topics_and_forgets_for_good(tmp_path):
    p, jetzt = Person(tmp_path / "ich.json"), time.time()
    verlauf = [("Python", "Programmieren", 3, jetzt - 9 * TAG, jetzt), ("Kochen", "Alltag", 1, jetzt - 300 * TAG, jetzt - 300 * TAG)]
    p.themen(verlauf)
    p.themen(verlauf)
    a = {f["nach"]: f for f in p.ansicht()["fakten"]}
    assert a["Python"]["zahl"] == 3 and a["Kochen"]["stand"] == "verblasst" and len(a) == 2
    p.entferne(MENSCH, "fragt zu", "Kochen")
    p = Person(tmp_path / "ich.json")
    p.themen(verlauf)
    assert [f["nach"] for f in p.g["fakten"]] == ["Python"] and "Kochen" not in (tmp_path / "ich.json").read_text("utf-8")
    p.leeren()
    p.themen(verlauf)
    assert not p.g["fakten"]


def test_own_entries_switch_and_damaged_file(tmp_path):
    p = Person(tmp_path / "ich.json")
    p.eintragen("Ich mag kurze Antworten")
    with pytest.raises(ValueError, match="E-Mail"):
        p.eintragen("ich@beispiel.de")
    assert "kurze Antworten" in p.auszug("Hallo")[0]
    p.schalte(False)
    assert Person(tmp_path / "ich.json").auszug("Antworten") == ("", 0) and p.merke([plus("mag", "Tee")], "Ich mag Tee", "x") == ([], [])
    (tmp_path / "ich.json").write_text(json.dumps([1]), "utf-8")
    assert Person(tmp_path / "ich.json").hinweis and list(tmp_path.glob("ich.beschaedigt*"))


def test_excerpt_stays_small():
    p = Person()
    for i in range(500):
        p._add(MENSCH, "mag", f"Gericht {i} mit Nudeln", "x")
    text, n = p.auszug("Nudeln")
    assert len(text) < 1500 and n <= 26


class Merkt(Fake):
    def __init__(self, b, block):
        super().__init__(b)
        self.block, self.systeme = block, []

    def answer(self, s, h, p, out):
        self.systeme.append(s)
        self.calls.append((h, p))
        yield "Gute Idee.\n<<<ICH\n" + self.block + "\nICH>>>"
        out.append(Usage(100, 0, 0, 10))


def test_round_learns_uses_and_respects_the_checkbox():
    a, b = Merkt(bid(95, themen=["Musik"]), "+ Mensch | lernt | Gitarre"), Merkt(bid(70, themen=["Musik"]), "+ Mensch | übt | Gitarre")
    co, ev = setup(claude=a, deepseek=b)
    co.ask("Ich lerne Gitarre, wie übe ich?", "alle")
    e = ends(ev)
    lead = next(x["lead"] for x in ev if x["typ"] == "plan")
    assert e["claude"]["text"] == e["deepseek"]["text"] == "Gute Idee."
    assert sum(len(x["ich_neu"]) for x in e.values()) == 1 and e[lead]["ich_neu"]
    assert (MENSCH, "fragt zu", "Musik") in offen(co.person)
    ev.clear()
    co.ask("Und welche Gitarre?", "sparsam")
    assert any("ÜBER DEN MENSCHEN" in p and "Gitarre" in p for _, p in a.calls[1:] + b.calls[1:])
    assert "über dich" in next(x["grund"] for x in ev if x["typ"] == "plan") and "ÜBER DEN" not in str(co.history())
    vorher = len(co.person.g["fakten"])
    a.block = b.block = "+ Mensch | spielt | Klavier"
    n = len(a.calls), len(b.calls)
    co.ask("Ich spiele Klavier", "alle", frueher=False)
    assert "ÜBER DEN" not in str([p for _, p in a.calls[n[0]:] + b.calls[n[1]:]]) and "<<<ICH" not in a.systeme[-1] + b.systeme[-1]
    assert len(co.person.g["fakten"]) == vorher


def test_text_without_block_stays_untouched():
    assert split_text(" a\n") == (" a\n", [])


def test_window_interface():
    import app
    a = app.Api(demo=True)
    assert a.ich_aendern("eintragen", "Ich mag Tee") == {} and "fehler" in a.ich_aendern("eintragen", " ") and "fehler" in a.ich_aendern("_save")
    assert a.ich()["fakten"][0]["nach"] == "Ich mag Tee" and a.ich()["name"] == "Du"


def test_topics_stay_private_unless_they_fit():
    p = Person()
    p.themen([("Vulkane", "Wissen", 4, time.time(), time.time())])
    assert p.auszug("Was koche ich heute?") == ("", 0) and "Vulkane" in p.auszug("Welche Vulkane gibt es?")[0]
