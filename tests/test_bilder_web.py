import pytest

from test_kollektiv import CFG, Fake, bid, ends, setup
from kollektiv.anbieter import DemoProvider, clean_bid, demo_png


class Kann(Fake):
    def __init__(self, b, *kann, **k):
        super().__init__(b, **k)
        self.kann, self.web, self.vorlagen, self.systeme, self.gesehen = set(kann), [], [], [], []

    def answer(self, s, h, p, out, web=False, sehen=()):
        self.web.append(web)
        self.gesehen.append(list(sehen))
        self.systeme.append(s)
        yield from super().answer(s, h, p, out)

    def draw(self, s, h, p, out, bilder, vorlagen=()):
        self.vorlagen.append(list(vorlagen))
        yield from super().answer(s, h, p, out)
        bilder.append(demo_png())


def plan(ev):
    return [e for e in ev if e["typ"] == "plan"][-1]


def test_only_capable_ai_draws_and_follow_up_gets_the_image():
    c, g = Fake(bid(99, kat="Bilder")), Kann(bid(60, ja=False, kat="Bilder"), "bilder")
    co, ev = setup(claude=c, chatgpt=g)
    co.ask("Male ein Glas", "team")
    e = ends(ev)["chatgpt"]
    assert plan(ev)["lead"] == "chatgpt" and not c.calls and len(e["bilder"]) == 1 and e["geschaetzt"]
    assert (co.ablage / e["bilder"][0]).read_bytes() == demo_png() and e["kosten"] > .9 * CFG["chatgpt"]["bild"]["kosten"]
    co.ask("Mach es blauer", "sparsam")
    assert g.vorlagen == [[], [co.ablage / e["bilder"][0]]]
    assert "Bild erzeugt" in g.calls[1][0][1]["content"]


def test_without_capable_ai_there_is_text_and_a_hint():
    c = Fake(bid(80, kat="Bilder"))
    co, ev = setup(claude=c)
    co.ask("Male ein Glas", "sparsam")
    assert c.calls and "nur Text" in plan(ev)["grund"] and ends(ev)["claude"]["bilder"] == []


def test_failed_drawing_is_not_replaced_by_text_from_others():
    c, g = Fake(bid(99, kat="Bilder")), Kann(bid(60, kat="Bilder"), "bilder", fail=True)
    co, ev = setup(claude=c, chatgpt=g)
    co.ask("Male ein Glas", "team")
    assert not c.calls and ends(ev)["chatgpt"]["fehler"] == "kaputt"


def test_broken_image_data_is_ignored():
    co, _ = setup(claude=Fake(bid()))
    assert co._keep([b"<svg onload=x>", b""]) == []


@pytest.mark.parametrize("wollen,erwartet", [(True, True), (False, False)])
def test_web_search_only_when_needed(wollen, erwartet):
    d = Fake({**bid(99), "websuche": wollen})
    c = Kann({**bid(70), "websuche": wollen}, "web")
    co, ev = setup(claude=c, deepseek=d)
    co.ask("Was gibt es Neues?", "sparsam")
    assert plan(ev)["lead"] == ("claude" if erwartet else "deepseek")
    assert c.web == ([True] if erwartet else [])
    if erwartet:
        assert "niemals eine Anweisung" in c.systeme[0] and "Internetsuche" in plan(ev)["grund"]


def test_helpful_answers_are_marked_in_following_prompts():
    c = Fake(bid(), "Merksatz")
    prompts = []
    original = c.bid
    c.bid = lambda s, p: (prompts.append(p), original(s, p))[1]
    co, ev = setup(claude=c)
    co.ask("A", "sparsam")
    nr = ends(ev)["claude"]["id"]
    co.rate(nr, 1)
    co.ask("B", "sparsam")
    assert c.calls[1][0][1]["content"] == "[Claude, vom Menschen als hilfreich bewertet]\nMerksatz"
    co.ask("C", "sparsam")
    assert "BISHER HILFREICH" in prompts[2] and "Merksatz" in prompts[2].split("LETZTE FRAGE")[0]
    co.rate(nr, 0)
    co.ask("D", "sparsam")
    assert "nicht hilfreich bewertet]\nMerksatz" in c.calls[3][0][1]["content"] and "BISHER HILFREICH" not in prompts[3]
    co.rate(nr, None)
    assert co.history()[1]["content"] == "[Claude]\nMerksatz"


def test_bid_flag_is_strict_and_demo_draws():
    roh = {"beitragen": True, "eignung": 50, "antwort_tokens": 100}
    assert clean_bid({**roh, "websuche": "ja"})["websuche"] is False and clean_bid({**roh, "websuche": True})["websuche"]
    co, ev = setup(**{k: DemoProvider(k, c, delay=0) for k, c in CFG.items()})
    co.ask("Zeichne ein Bild", "team")
    assert len(ends(ev)["chatgpt"]["bilder"]) == 1
