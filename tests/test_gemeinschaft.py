import json

import pytest

from test_kollektiv import CFG, Fake, bid, setup
from kollektiv.gemeinschaft import HOECHSTGEWICHT, Gemeinschaft, check
from kollektiv.kompetenz import expected_quality

NEU = CFG["claude"]["antwort"]["modell"]


def kennung(i):
    return f"{i:032x}"


def datei(i, hilfreich, bewertet, ki="claude", bereich="Texte", modell=None):
    return {"format": 1, "person": kennung(i), "stand": "2026-12", "werte": [
        {"ki": ki, "modell": modell or CFG[ki]["antwort"]["modell"], "bereich": bereich,
         "bewertet": bewertet, "hilfreich": hilfreich, "kosten": .01}]}


def gemeinschaft(tmp_path, *dateien):
    d = tmp_path / "repo" / "beitraege"
    d.mkdir(parents=True, exist_ok=True)
    for x in dateien:
        (d / f"{x['person']}.json").write_text(json.dumps(x), "utf-8")
    return Gemeinschaft(tmp_path / "repo", tmp_path / "daten", CFG)


def test_own_file_holds_numbers_only(tmp_path):
    co, ev = setup(claude=Fake(bid(90, themen=["Krankheit"]), "Geheime Antwort"))
    co.ask("Geheime Frage", "sparsam")
    g = gemeinschaft(tmp_path)
    assert g.paket(co.store.contributions())["werte"] == []  # Unbewertetes wird nicht geteilt
    co.store.rate([e for e in ev if e["typ"] == "ende"][0]["id"], 1)
    p = g.paket(co.store.contributions())
    assert set(p) == {"format", "person", "stand", "werte"}
    assert set(p["werte"][0]) == {"ki", "modell", "bereich", "bewertet", "hilfreich", "kosten"}
    assert "Geheim" not in json.dumps(p) and "Krankheit" not in json.dumps(p)
    assert p["person"] == g.kennung() == gemeinschaft(tmp_path).kennung()
    assert check(json.loads(json.dumps(p)), CFG) == p


@pytest.mark.parametrize("feld,wert", [
    ("ki", "fremd"), ("ki", []), ("bereich", "<b>"), ("bereich", {}), ("modell", "<img src=x>"), ("bewertet", 0),
    ("bewertet", True), ("bewertet", 1e9), ("hilfreich", 6), ("hilfreich", -1), ("kosten", float("nan")), ("kosten", "1")])
def test_bad_values_are_rejected(feld, wert):
    d = datei(1, 4, 5)
    d["werte"][0][feld] = wert
    with pytest.raises(ValueError):
        check(d, CFG)


def test_bad_files_are_rejected_and_skipped(tmp_path):
    for d in ([], {}, {**datei(1, 1, 1), "person": "../x"}, {**datei(1, 1, 1), "stand": 5},
              {**datei(1, 1, 1), "werte": datei(1, 1, 1)["werte"] * 2}):
        with pytest.raises(ValueError):
            check(d, CFG)
    g = gemeinschaft(tmp_path, datei(1, 4, 5))
    (tmp_path / "repo" / "beitraege" / "kaputt.json").write_bytes(b"\xff{")
    (tmp_path / "repo" / "beitraege" / "gross.json").write_text(" " * 200_000)
    g.laden()
    assert len(g.personen) == 1 and g.fehlerhaft == 2


def test_foreign_ratings_help_but_own_count_more(tmp_path):
    g = gemeinschaft(tmp_path, *[datei(i, 0, 50) for i in range(1, 30)])
    f = g.erfahrung("claude", "Texte", NEU)
    assert f["gewicht"] == HOECHSTGEWICHT and f["personen"] == 29 and f["quote"] == 0
    import time
    eigene = [{"bewertung": 1, "kategorie": "Texte", "themen": [], "modell": NEU, "zeit": time.time()}] * 4
    q = lambda e, f: expected_quality(80, e, "Texte", [], NEU, fremde=f)[0]
    assert q([], f) < q([], None) and q(eigene, f) > 60
    assert g.erfahrung("claude", "Planung", NEU)["gewicht"] == 0


def test_one_person_has_limited_influence(tmp_path):
    g = gemeinschaft(tmp_path, datei(1, 0, 5000), datei(2, 500, 500), datei(3, 500, 500))
    assert g.erfahrung("claude", "Texte", NEU)["quote"] == pytest.approx(50)


def test_old_model_counts_less(tmp_path):
    g = gemeinschaft(tmp_path, datei(1, 5, 5, modell="alt"))
    assert g.erfahrung("claude", "Texte", NEU)["gewicht"] == pytest.approx(.3)


def test_suspicious_person_is_marked_and_fully_removable(tmp_path):
    ehrlich = [datei(i, 8 + i % 2, 10) for i in range(2, 7)]
    g = gemeinschaft(tmp_path, datei(1, 0, 40), *ehrlich)
    assert [p["person"] for p in g.uebersicht()["personen"] if p["auffaellig"]] == [kennung(1)]
    vorher = g.erfahrung("claude", "Texte", NEU)
    g.sperren(kennung(1), True)
    nachher = gemeinschaft(tmp_path).erfahrung("claude", "Texte", NEU)  # gilt auch nach einem Neustart
    assert nachher["personen"] == 5 and nachher["bewertungen"] == 50 and nachher["quote"] > vorher["quote"] + 10
    g.sperren(kennung(1), False)
    assert g.erfahrung("claude", "Texte", NEU) == vorher
    with pytest.raises(ValueError):
        g.sperren("../x", True)


def test_heavy_manipulator_does_not_make_honest_people_look_suspicious(tmp_path):
    g = gemeinschaft(tmp_path, datei(1, 0, 1000), *[datei(i, 8 + i % 2, 10) for i in range(2, 7)])
    assert [p["person"] for p in g.uebersicht()["personen"] if p["auffaellig"]] == [kennung(1)]
    assert g.erfahrung("claude", "Texte", NEU)["quote"] < 10  # bis zum Ausschluss überstimmt so jemand die anderen
    g.sperren(kennung(1), True)
    assert g.erfahrung("claude", "Texte", NEU)["quote"] > 80


def test_shipped_block_list_applies_to_everyone(tmp_path):
    g = gemeinschaft(tmp_path, datei(1, 0, 40))
    (tmp_path / "repo" / "gesperrt.json").write_text(json.dumps([kennung(1)]))
    g.laden()
    assert g.erfahrung("claude", "Texte", NEU)["bewertungen"] == 0
    assert g.uebersicht()["personen"][0]["fuer_alle"]


def test_import_and_own_file(tmp_path):
    g = gemeinschaft(tmp_path)
    f = tmp_path / "x.json"
    f.write_text(json.dumps(datei(7, 3, 4)))
    g.hinzufuegen(f)
    assert g.erfahrung("claude", "Texte", NEU)["bewertungen"] == 4
    eigene = {**datei(8, 3, 4), "person": g.kennung()}
    f.write_text(json.dumps(eigene))
    with pytest.raises(ValueError):
        g.hinzufuegen(f)
    assert len(gemeinschaft(tmp_path, eigene).personen) == 1  # Eigenes aus dem Projekt zählt nicht doppelt


def test_recommendation_answers_nothing_and_names_price_and_basis(tmp_path):
    c, d = Fake(bid(90, tok=1000)), Fake(bid(86, tok=1000))
    co, ev = setup(claude=c, deepseek=d)
    co.gemeinschaft = gemeinschaft(tmp_path, datei(1, 9, 10, ki="deepseek"), datei(2, 9, 10, ki="deepseek"))
    co.ask("F", "empfehlung")
    plan = [e for e in ev if e["typ"] == "plan"][0]
    assert not c.calls and not d.calls and ev[-1]["typ"] == "fertig"
    assert plan["lead"] == "deepseek" and "20 von 2 anderen Personen" in plan["grund"]
    assert "Claude hätte 90 %" in plan["grund"] and "-mal so viel" in plan["grund"]
    co.ask_one("deepseek")
    assert len(d.calls) == 1 and not c.calls


def test_recommendation_ignores_curiosity_and_admits_missing_data():
    from kollektiv.koordinator import recommend
    b = {"claude": dict(bid(), nutzen=82, neugier=0), "deepseek": dict(bid(), nutzen=85, neugier=6)}
    assert recommend(b) == "claude"
    co, ev = setup(claude=Fake(bid(90)))
    co.ask("F", "empfehlung")
    assert "für Claude gibt es in diesem Bereich noch keine Bewertungen" in [e for e in ev if e["typ"] == "plan"][0]["grund"]
