"""Realkosten aus Abopreis und Wochenkontingent."""
import time
from types import SimpleNamespace as NS

import pytest

from kollektiv.kosten import EURO_JE_DOLLAR, WOCHE, Kosten

ABO = NS(abo=True)
BIS = time.time() + 3 * 86400


def test_monthly_price_and_quota_give_real_costs(tmp_path):
    k = Kosten(tmp_path / "k.json")
    assert k.woche("chatgpt") == pytest.approx(20 * 12 / 52)
    k.melde("chatgpt", {"prozent": 11, "bis": BIS}, 5)
    assert 5 * k.faktor("chatgpt", ABO) == pytest.approx(.11 * k.woche("chatgpt"))
    assert k.faktor("deepseek", NS()) == EURO_JE_DOLLAR
    assert Kosten(tmp_path / "k.json").d == k.d


def test_use_outside_the_app_does_not_raise_the_price():
    k = Kosten()
    k.melde("claude", {"prozent": 10, "bis": BIS}, 10)
    vorher = k.faktor("claude", ABO)
    k.melde("claude", {"prozent": 60, "bis": BIS}, 10)
    k.melde("claude", {"prozent": 90, "bis": BIS + WOCHE}, 10)
    assert k.faktor("claude", ABO) == vorher and k.d["stand"]["claude"]["prozent"] == 90


def test_uncertain_values_are_ignored():
    k, start = Kosten(), NS(abo=True, prozent_je_dollar=2)
    assert k.faktor("claude", ABO) == EURO_JE_DOLLAR
    k.melde("claude", {"prozent": 1, "bis": BIS}, 10)
    k.melde("claude", {"prozent": 50, "bis": BIS}, 0)
    assert k.d["wochen"] == {} and k.faktor("claude", start) == pytest.approx(.02 * 20 * 12 / 52)


def test_price_can_be_changed_and_restarts_the_observation():
    k = Kosten()
    k.melde("claude", {"prozent": 10, "bis": BIS}, 10)
    k.preis("claude", "100")
    assert k.monat("claude") == 100 and "claude" not in k.d["wochen"]
    start = NS(abo=True, prozent_je_dollar=2)
    gross = k.faktor("claude", start)
    k.preis("claude", 20)
    klein = k.faktor("claude", start)
    assert gross == pytest.approx(klein)  # fünfmal so teuer, aber auch fünfmal so viel drin
    k.preis("claude", 23.5)
    assert k.faktor("claude", start) == pytest.approx(klein * 23.5 / 20)
    for falsch in ("0", "-5", "nan", "abc"):
        with pytest.raises(ValueError):
            k.preis("claude", falsch)


def test_free_double_quota_is_taken_out(tmp_path):
    normal, doppelt, claude = Kosten(), Kosten(tmp_path / "k.json"), NS(abo=True, bonus=2)
    normal.melde("claude", {"prozent": 18, "bis": BIS}, 40, ABO)
    doppelt.melde("claude", {"prozent": 9, "bis": BIS}, 40, claude)
    assert doppelt.faktor("claude", claude) == pytest.approx(normal.faktor("claude", ABO))
    vorher = doppelt.faktor("claude", claude)
    doppelt.setze_bonus("claude", False)
    neu = Kosten(tmp_path / "k.json")
    assert neu.bonus("claude", claude) == 1 and neu.faktor("claude", claude) == vorher  # Der Preis bleibt nach dem Bonus gleich.


def test_points_are_counted_before_and_after_each_question():
    k, claude = Kosten(), NS(abo=True, bonus=2, prozent_je_dollar=1)
    st = lambda p, bis=BIS: {"prozent": p, "bis": bis}
    for vor, nach in ((10, 12), (40, 42), (60, 60)):  # Zwischen den Fragen wurde anderswo viel verbraucht.
        k.runde("claude", st(vor), st(nach), 10, claude)
    assert not k.gemessen("claude", claude) and k.faktor("claude", claude) == pytest.approx(k.woche("claude") / 100)
    k.runde("claude", st(99), st(1, BIS + WOCHE), 10, claude)  # neue Woche
    k.runde("claude", st(60), st(61), 10, claude)
    assert k.gemessen("claude", claude) and k.faktor("claude", claude) == pytest.approx(10 / 40 * k.woche("claude") / 100)


def test_real_balance_corrects_the_list_price():
    k = Kosten()
    k.guthaben("deepseek", 8.84, 1.30)
    k.guthaben("deepseek", 8.80, 1.35)
    assert not k.gemessen("deepseek") and k.faktor("deepseek") == EURO_JE_DOLLAR
    k.guthaben("deepseek", 18.80, 1.36)  # aufgeladen
    k.guthaben("deepseek", 18.66, 1.56)
    assert k.gemessen("deepseek") and k.faktor("deepseek") == pytest.approx(EURO_JE_DOLLAR * .18 / .25)


def test_a_round_measures_and_never_disturbs(monkeypatch):
    import app
    from kollektiv.anbieter import Usage
    a = app.Api(demo=True)
    p, stand = a._co.providers["claude"], iter([15, 15])
    a._co.abo, p.abo = {"claude"}, True
    p.messbeginn, p.anfang = lambda: 1 / 0, lambda: {"prozent": 10, "bis": BIS}
    p.kontingent = lambda frisch=False: {"prozent": next(stand), "bis": BIS}
    a._co.providers["deepseek"].guthaben = lambda: 1 / 0
    fertig = __import__("threading").Event()
    alt = a._kontingente
    monkeypatch.setattr(a, "_kontingente", lambda *x: (alt(*x), fertig.set()))
    a._run(lambda: a._co.store.measure("claude", "m", "haupt", "ok", Usage(), 1, 10, abo=True))
    assert fertig.wait(5) and a._co.kosten.d["direkt"]["claude"] == {"roh": 5, "punkte": 5, "listenwert": 10}


def test_window_reports_real_costs(tmp_path, monkeypatch):
    import app
    from kollektiv.anbieter import Usage
    a = app.Api(demo=True)
    a._co.abo, a._co.providers["claude"].abo = {"claude"}, True
    a._co.providers["claude"].kontingent = lambda: {"prozent": 10, "bis": BIS}
    a._co.store.measure("claude", "m", "haupt", "ok", Usage(), 1, 10, abo=True)
    v = a.verbrauch()
    assert v["abos"]["claude"]["prozent"] == 10 and v["gesamt"] == pytest.approx(.1 * 20 * 12 / 52)
    assert a.abopreis("claude", "23,50") == {} and a.verbrauch()["abos"]["claude"]["monat"] == 23.5
    assert a.abopreis("claude", "x")["fehler"] and a.abopreis("deepseek", 5)["fehler"]
    assert v["abos"]["claude"]["bonus"] == 1 and a.abobonus("claude", True) == {} and a.verbrauch()["abos"]["claude"]["bonus"] == 2
