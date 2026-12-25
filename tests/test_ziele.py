"""Kosten bis zum erreichten Ziel."""
import pytest

from test_bilder_web import plan
from test_kollektiv import CFG, Fake, bid, setup
from kollektiv.anbieter import Usage
from kollektiv.kompetenz import add_scores
from kollektiv.speicher import Store


def stand(ev):
    return [e for e in ev if e["typ"] == "ziel"][-1]["stand"]


def test_a_goal_collects_all_questions_until_it_is_reached():
    co, ev = setup(claude=Fake(bid(80)))
    co.ask("Bau mir eine Tabelle", "sparsam")
    erste = stand(ev)
    assert erste["runden"] == 1 and erste["erwartet_fragen"] == pytest.approx(1.25) and not erste["teuer"]
    co.ask("Da fehlt noch was", "sparsam")
    assert "Frage 2 zum selben Ziel" in co.providers["claude"].calls[1][1] and "Bau mir eine Tabelle" in co.providers["claude"].calls[1][1]
    z = stand(ev)
    bezahlt = sum(e["kosten"] for e in ev if e["typ"] in ("ende", "meldungskosten"))
    assert z["id"] == erste["id"] and z["runden"] == 2 and z["kosten"] == pytest.approx(bezahlt)
    co.end_goal("erreicht")
    assert co.goal_state() is None
    co.ask("Etwas anderes", "team")
    assert stand(ev)["runden"] == 1 and "selben Ziel" not in co.providers["claude"].calls[2][1]
    u = co.goals()
    assert [z["status"] for z in u["ziele"]] == ["offen", "erreicht"]
    assert u["arbeitsweisen"][0]["fragen"] == 2 and u["arbeitsweisen"][0]["je_ziel"] == pytest.approx(bezahlt)


def test_an_advice_costs_but_is_no_attempt():
    co, ev = setup(claude=Fake(bid(80)))
    co.ask("F", "empfehlung")
    assert "Bis zum Ziel voraussichtlich 1,2 Fragen" in plan(ev)["grund"] and co.store.goals() == []
    co.ask_one("claude")
    assert stand(ev)["runden"] == 1 and stand(ev)["kosten"] > 0


def test_given_up_goals_make_the_reached_ones_more_expensive():
    co, _ = setup(claude=Fake(bid(80)))
    for status in ("erreicht", "aufgegeben"):
        co.ask("F", "sparsam")
        co.end_goal(status)
    w = co.goals()["arbeitsweisen"][0]
    assert (w["erreicht"], w["beendet"], w["fragen"]) == (1, 2, 2)
    co.end_goal("offen", co.store.goals()[0]["id"])  # Irrtum, zurückgenommen
    assert co.goals()["arbeitsweisen"][0]["beendet"] == 1
    with pytest.raises(ValueError):
        co.end_goal("fertig", 1)


def test_who_needs_many_questions_is_no_longer_cheap():
    """Die billige KI bekommt gute Bewertungen, braucht aber vier Fragen, die teurere eine."""
    billig, gut = dict(qualitaet=85, kosten=1, runde=.5), dict(qualitaet=85, kosten=2, runde=.5)
    bids = {"billig": dict(billig), "gut": dict(gut)}
    add_scores(bids)
    assert bids["billig"]["nutzen"] > bids["gut"]["nutzen"]
    bids = {"billig": dict(billig, chance=25), "gut": dict(gut, chance=80)}
    add_scores(bids)
    assert bids["billig"]["zielkosten"] == 6 and bids["gut"]["zielkosten"] == pytest.approx(3.125)
    assert bids["gut"]["nutzen"] > bids["billig"]["nutzen"]


def test_finished_goals_teach_who_gets_there():
    s = Store(":memory:")
    u = Usage(1, 0, 0, 1)
    z = s.new_goal("F")
    for runde, ki in ((1, "deepseek"), (2, "deepseek"), (3, "claude")):
        s.goal_round(z, "sparsam")
        nr = s.add(ki, "Wissen", "haupt", "F", "A", 80, .01, 1, ["Optik"])
        s.measure(ki, "m", "haupt", "ok", u, 1, .01, beitrag_id=nr, kategorie="Wissen", ziel=(z, runde))
    assert s.goal_attempts() == []
    s.end_goal(z, "erreicht")
    v = {e["ki"]: (e["bewertung"], e["themen"]) for e in s.goal_attempts()}
    assert v == {"deepseek": (0, ["Optik"]), "claude": (1, ["Optik"])}


def test_selection_follows_the_goals():
    co, ev = setup(claude=Fake(bid(80)), deepseek=Fake(bid(80)))
    erster = co.ask("F", "sparsam") or plan(ev)["lead"]
    for _ in range(6):  # Wer hier antwortet, kommt nie ans Ziel.
        if plan(ev)["lead"] != erster:
            break
        co.end_goal("aufgegeben")
        co.ask("F", "sparsam")
    assert plan(ev)["lead"] != erster and plan(ev)["meldungen"][erster]["chance"] < 60


def test_window_can_finish_a_goal():
    import app
    a = app.Api(demo=True)
    a._co.ask("F", "sparsam")
    nr = a.verbrauch()["ziele"][0]["id"]
    assert a.ziel_beenden("erreicht") == {"stand": None} and a.verbrauch()["ziele"][0]["status"] == "erreicht"
    assert a.ziel_beenden("offen", nr) == {"stand": None} and a.ziel_beenden("x", nr)["fehler"]
    a._co.ask("G", "sparsam")
    a.neu()
    assert a._co.ziel is None


def test_estimate_knows_what_the_access_always_sends():
    co, _ = setup(chatgpt=Fake(bid(80)))
    co.rounds.append({"frage": "F", "beitraege": {}})
    vorher = co.estimate("chatgpt", bid(80), "F")
    for e in (9900, 10000, 15000):
        co.store.measure("chatgpt", CFG["chatgpt"]["antwort"]["modell"], "haupt", "ok", Usage(e // 2, e - e // 2, 0, 5), 1, .01, kategorie="Alltag")
    mehr = (co.estimate("chatgpt", bid(80), "F") - vorher) / .935
    assert mehr == pytest.approx((4450 * 2 + 4450 * .1) / 1e6, rel=.01)


def test_hint_only_when_it_is_worth_it():
    co, ev = setup(claude=Fake(bid(80)))
    co.ask("F", "sparsam")
    co.ask("G", "sparsam")
    co.ziel["kosten"] = 1e-9
    assert not co.goal_state()["teuer"]  # Bruchteile eines Cents
    co.store.measure("claude", "m", "haupt", "ok", Usage(), 1, .5, ziel=(co.ziel["id"], 2))
    assert co.goal_state()["teuer"]
