"""Der Hub: eine Einordnung statt drei, und Zuteilung nach Kosten bis zum Ziel."""
import pytest

from test_bilder_web import plan
from test_kollektiv import Fake, bid, ends, setup
from kollektiv import koordinator
from kollektiv.kompetenz import add_scores, helpers


@pytest.fixture(autouse=True)
def ausgelernt(monkeypatch):
    monkeypatch.setattr(koordinator, "LERNZIELE", 0)


class Zaehlt(Fake):
    gefragt = 0

    def answer(self, s, h, p, out, tiefe="medium"):
        return super().answer(s, h, p, out)

    def bid(self, s, p):
        self.gefragt += 1
        self.system = s
        return super().bid(s, p)


def drei(e=85, **k):
    b = {**bid(e, ja=False), **k}
    return {ki: Zaehlt(dict(b), ki) for ki in ("claude", "chatgpt", "deepseek")}


def test_only_one_small_model_sees_the_question_and_one_answers():
    f = drei()
    co, ev = setup(**f)
    co.ask("Frage", "auto")
    assert [f[k].gefragt for k in f] == [0, 0, 1] and f["deepseek"].system.startswith("Du ordnest")
    assert sum(len(x.calls) for x in f.values()) == 1
    p = plan(ev)
    assert p["hub"] == "deepseek" and p["weitere"] == [] and "günstigste erwartete Weg" in p["grund"]
    assert co.store.goals()[0]["modus"] == "auto" and set(co.store.goals()[0]["allein"]) == set(f)


def test_next_one_sorts_if_the_first_fails():
    f = drei()
    f["deepseek"].fail_bid = True
    co, ev = setup(**f)
    co.ask("Frage", "auto")
    assert plan(ev)["hub"] == "chatgpt" and ends(ev)[plan(ev)["lead"]]["fehler"] is None
    for x in f.values():
        x.fail_bid = True
    co.end_goal("erreicht")
    co.ask("Frage", "auto")
    assert ev[-1]["typ"] == "fertig" and "Keine KI war erreichbar." in ev[-1]["grund"]


def test_wishes_come_first():
    f = drei(wunsch=["claude"])
    co, ev = setup(**f)
    co.ask("Frag Claude", "auto")
    assert plan(ev)["lead"] == "claude" and "Auf deinen Wunsch: Claude" in plan(ev)["grund"] and len(f["claude"].calls) == 1
    for x in f.values():
        x.b["wunsch"] = ["claude", "chatgpt"]
    co.ask("Claude und ChatGPT zusammen", "auto")
    assert co.rounds[1]["ergebnis"] and set(co.rounds[1]["beitraege"]) == {"claude", "chatgpt"} and not f["deepseek"].calls


def test_help_only_when_it_lowers_the_cost_to_the_goal():
    def bids(chance, preis):
        b = {"a": dict(qualitaet=chance, kosten=1, runde=.1), "b": dict(qualitaet=chance, kosten=preis, runde=.1)}
        add_scores(b)
        b["b"]["ergaenzung"] = 80
        return helpers(b, "a", ["b"])
    assert bids(85, 1)[0] == []            # klappt meist auch allein
    assert bids(20, .5)[0] == ["b"]        # schwierig: Hilfe spart weitere Fragen
    assert bids(20, 9)[0] == []            # Hilfe wäre teurer als eine zweite Frage
    dazu, ziel = bids(20, .5)
    assert ziel == pytest.approx(1.6 / (1 - .8 * .6)) and ziel < 1.1 / .2


def test_help_joins_when_it_pays_off():
    f = drei(20)
    co, ev = setup(**f)
    co.ask("Schwierig", "auto")
    assert plan(ev)["weitere"] == []  # Gleich schwache Hilfe zum gleichen Preis lohnt nicht.
    bids = {k: {"qualitaet": 45, "ergaenzung": 90, "kosten": 1 if k == "claude" else 9, "erfahrung": 0} for k in f}
    bids["chatgpt"]["kosten"] = .2
    add_scores(bids)
    bids["claude"]["nutzen"] = 999
    assert co._hub_plan(co.rounds[0], bids, {}) == ("claude", ["chatgpt"], "team")


def test_a_dragging_goal_changes_the_way():
    f = drei(85)
    co, ev = setup(**f)
    co.ask("Frage", "auto")
    erster = plan(ev)["lead"]
    co.ziel["kosten"] = 1e-6
    from kollektiv.anbieter import Usage
    co.store.measure("claude", "m", "pruefung", "ok", Usage(), 1, .5, ziel=(co.ziel["id"], 1))
    co.ask("Noch immer nicht", "auto")  # erst ab der zweiten Frage gilt ein Ziel als teuer
    p = plan(ev)
    assert p["lead"] != erster or p["weitere"]


def test_the_hub_has_to_prove_its_value():
    co, _ = setup(**drei())
    assert co.goals()["hub"] is None
    co.ask("Frage", "auto")
    co.end_goal("erreicht")
    u = co.goals()
    h, z = u["hub"], u["ziele"][0]
    # Er hat die günstigste KI selbst gewählt: Es bleibt nur das Verteilen als Mehrkosten.
    assert z["dran"] == [h["stamm"]] and h["wert"] == pytest.approx(-h["teile"]["Verteilen"]) and "war gewählt" in z["grund"]


def ziel(kosten, hub, dran, allein, lernen=0, runden=1):
    return {"modus": "auto", "status": "erreicht", "kosten": kosten, "hub": hub, "dran": dran, "runden": runden,
            "allein": {k: [x, 1] for k, x in allein.items()}, "entwicklung": lernen}


def test_value_names_the_reason():
    co, _ = setup(**drei())
    alle = [ziel(2.1, .1, ["chatgpt"], {"claude": 9, "chatgpt": 2}),
            ziel(3.1, .1, ["chatgpt"], {"claude": 1, "chatgpt": 3}),
            ziel(5.1, .1, ["deepseek"], {"claude": 4, "chatgpt": 2, "deepseek": 5}, 2.5),
            ziel(1.1, .1, ["claude"], {"claude": 1, "chatgpt": 4})]
    h = co._hub_value(alle)
    assert h["stamm"] == "chatgpt" and h["allein"] == pytest.approx(2 + 3 + 2 + 4)
    assert "Verteilen" in alle[0]["grund"] and "ausprobiert" in alle[2]["grund"] and alle[3]["grund"] == "günstiger als ChatGPT allein"
    assert h["wert"] == pytest.approx(11 - 11.4) and h["wert"] == pytest.approx(-sum(h["teile"].values()))
    falsch = [ziel(4.1, .1, ["claude"], {"claude": 1, "chatgpt": 2}, runden=4)]  # eine Frage erwartet, vier gebraucht
    co._hub_value([*falsch, ziel(2, 0, ["chatgpt"], {"claude": 2, "chatgpt": 2})])
    assert "brauchte aber mehr" in falsch[0]["grund"]


def test_value_does_not_profit_from_wrong_estimates():
    """Die Antwort war zehnmal kürzer als gedacht. Das macht die anderen KIs genauso billiger, der Hub hat nichts gespart."""
    co, _ = setup(**drei())
    z = {**ziel(1.1, .1, ["claude"], {}), "allein": {"claude": [10, 1], "chatgpt": [5, 1]}}
    h = co._hub_value([z])
    assert h["stamm"] == "chatgpt" and h["allein"] == pytest.approx(.5) and h["wert"] < 0
    # Dachte eine KI zu lange nach, macht das die anderen nicht teurer.
    h = co._hub_value([{**ziel(30.1, .1, ["claude"], {}), "allein": {"claude": [10, 1], "chatgpt": [12, 1]}}])
    assert h["stamm"] == "chatgpt" and h["allein"] == 12


def test_estimate_follows_the_length_of_the_task():
    from kollektiv.anbieter import Usage
    s = setup(**drei())[0].store
    for _ in range(20):  # lange Aufgaben, je doppelt so lang wie geschätzt
        s.measure("claude", "m", "haupt", "ok", Usage(1, 0, 0, 8000), 1, .1, geplant=4000)
    assert s.usual_output("claude", 100) == pytest.approx(200, rel=.02)
    assert s.usual_output("deepseek", 100) == 400


def test_follow_ups_are_not_sorted_again():
    f = drei()
    co, ev = setup(**f)
    co.ask("Frage", "auto")
    co.ask("Und warum?", "auto")
    assert f["deepseek"].gefragt == 1 and plan(ev)["hub"] == "deepseek"
    co.ask("Zeichne es mir", "auto")
    assert f["deepseek"].gefragt == 2
    co.end_goal("erreicht")
    co.ask("Neues", "auto")
    assert f["deepseek"].gefragt == 3


def test_learning_phase_tries_everyone_and_books_the_extra(monkeypatch):
    monkeypatch.setattr(koordinator, "LERNZIELE", 1)
    f = drei()
    co, ev = setup(**f)
    dran = []
    for _ in range(3):
        co.ask("Frage", "auto")
        assert "Lernphase" in plan(ev)["grund"] and plan(ev)["weitere"] == []
        dran.append(plan(ev)["lead"])
        co.ask("Nachfrage", "auto")
        assert plan(ev)["lead"] == dran[-1]  # im selben Ziel bleibt es dabei
        co.end_goal("erreicht")
    assert sorted(dran) == sorted(f)
    co.ask("Frage", "auto")
    assert "Lernphase" not in plan(ev)["grund"]
    u = co.goals()
    gesamt = sum(z["kosten"] for z in u["ziele"] if z["status"] == "erreicht")
    assert 0 < u["entwicklung"] < gesamt
    assert u["hub"]["kosten"] == pytest.approx(gesamt) and u["hub"]["teile"]["Lernphase"] == pytest.approx(u["entwicklung"])


def test_learning_respects_wishes_and_skips_the_hopeless(monkeypatch):
    monkeypatch.setattr(koordinator, "LERNZIELE", 1)
    f = drei(wunsch=["claude"])
    co, ev = setup(**f)
    co.ask("Frag Claude", "auto")
    assert plan(ev)["lead"] == "claude" and "Lernphase" not in plan(ev)["grund"] and co.goals()["entwicklung"] == 0
    bids = {"claude": {"chance": 90, "nutzen": 1}, "chatgpt": {"chance": 40, "nutzen": 99}}
    assert co._learn(co.rounds[0], bids, list(bids), {}) == "claude"
