import json

import pytest

from test_kollektiv import Fake, Usage, bid, ends, setup
from kollektiv.arbeitsordner import Arbeitsordner
from kollektiv.wissen import Wissen, split_text


def bau(tmp_path, name, dateien):
    for p, t in dateien.items():
        (tmp_path / name / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name / p).write_text(t, "utf-8")
    return Arbeitsordner(tmp_path / name, tmp_path / "sicherungen")


@pytest.fixture
def laden(tmp_path):
    return bau(tmp_path, "laden", {"app.py": "from kern import preis\nimport kern.lager as l\nimport os\n", "kern/__init__.py": "",
                                   "kern/preis.py": "from .lager import x\n", "kern/lager.py": "x = 1\n",
                                   "README.md": "Siehe [App](app.py) und `kern/preis.py`.", "privat.txt": "a"})


def paare(w):
    return {(f["von"], f["art"], f["nach"]) for f in w.g["fakten"]}


def test_structure_is_found_locally_and_hidden_from_git(laden):
    assert {("app.py", "importiert", "kern/preis.py"), ("app.py", "importiert", "kern/lager.py"),
            ("kern/preis.py", "importiert", "kern/lager.py"), ("README.md", "verweist auf", "app.py"),
            ("README.md", "verweist auf", "kern/preis.py")} <= paare(laden.wissen)
    d = laden.pfad / ".ki-kollektiv"
    assert (d / ".gitignore").read_text() == "*\n" and (d / "wissen.json").exists()
    assert not any("ki-kollektiv" in p for p in laden.liste())


def test_only_read_files_count_and_changes_make_knowledge_old(laden):
    w = laden.wissen
    fakten = [("Rabatt", "gilt ab", "10 Stück", "kern/preis.py"), ("Oma", "hat", "oma@beispiel.de", "kern/preis.py"),
              ("Lüge", "steht in", "Luft", "privat.txt")]
    assert w.merke(fakten, "Claude", {"kern/preis.py": "…"}) == 1
    assert w.merke([("rabatt", "GILT AB", "10 stück", "kern/preis.py")], "DeepSeek", {"kern/preis.py": "…"}) == 0
    f = next(f for f in w.g["fakten"] if f["von"] == "Rabatt")
    assert f["ki"] == ["Claude", "DeepSeek"] and not w.veraltet(f)
    assert "- Rabatt | gilt ab | 10 Stück [kern/preis.py]\n" in w.auszug("Wie ist der Rabatt?") + "\n"
    (laden.pfad / "kern" / "preis.py").write_text("anders ganz", "utf-8")
    assert w.veraltet(f) and "veraltet" in w.auszug("Rabatt")
    w.merke([("Rabatt", "gilt ab", "20 Stück", "kern/preis.py")], "Claude", {"kern/preis.py": "…"})
    assert ("Rabatt", "gilt ab", "10 Stück") not in paare(w)
    assert ("Rabatt", "gilt ab", "20 Stück") in paare(Wissen(laden.pfad))


def test_excerpt_stays_small_and_relevant(laden):
    w = laden.wissen
    for i in range(300):
        w._add([{"von": f"Ding{i}", "art": "kennt", "nach": f"Sache{i}", "quellen": {}, "ki": ["X"], "zeit": 1, "dateien": False}])
    t = w.auszug("Was ist mit Ding250 los?")
    assert t.split("\n")[1].startswith("- Ding250") and len(t) < 3200 and len(t.splitlines()) < 16


def test_merge_joins_terms_separates_files_and_can_be_undone(laden, tmp_path):
    b = bau(tmp_path, "büro", {"app.py": "from hilfe import x\n", "hilfe.py": "x=1\n"})
    laden.wissen.merke([("Rabatt", "gilt ab", "10 Stück", "app.py")], "Claude", {"app.py": ""})
    b.wissen.merke([("rabatt", "genehmigt von", "Leitung", "app.py")], "ChatGPT", {"app.py": ""})
    vorher = paare(laden.wissen)
    assert laden.wissen.zusammen([b.wissen.datei]) == 2
    p = paare(laden.wissen)
    assert ("Rabatt", "genehmigt von", "Leitung") in p and ("büro: app.py", "importiert", "büro: hilfe.py") in p
    assert laden.wissen.zusammen([b.wissen.datei]) == 0 and laden.wissen.g["dabei"] == ["büro"]
    laden.wissen.struktur(laden.liste())
    assert ("büro: app.py", "importiert", "büro: hilfe.py") in paare(laden.wissen)
    neu = Wissen(laden.pfad)
    assert paare(neu) == paare(laden.wissen)
    c = bau(tmp_path, "laden2", {"a.txt": "x"})
    alt = paare(c.wissen)
    c.wissen.zusammen([b.wissen.datei, laden.wissen.datei])
    c.wissen.zurueck()
    assert paare(c.wissen) == alt and vorher < p
    with pytest.raises(ValueError):
        c.wissen.zurueck()


def test_same_project_from_a_colleague_keeps_file_names(laden, tmp_path):
    kopie = tmp_path / "kopie.json"
    g = json.loads(laden.wissen.als_text())
    g["fakten"].append({"von": "Lager", "art": "zählt", "nach": "Kisten", "quellen": {"kern/lager.py": "0" * 16}, "ki": ["Claude"],
                        "zeit": 1, "dateien": False})
    kopie.write_text(json.dumps(g), "utf-8")
    laden.wissen.zusammen([kopie])
    f = next(f for f in laden.wissen.g["fakten"] if f["von"] == "Lager")
    assert laden.wissen.veraltet(f) and laden.wissen.g["dabei"] == []  # Kollege hatte einen anderen Stand der Datei


@pytest.mark.parametrize("inhalt", ["{}", "x", "[]", '{"format":1,"id":"1","fakten":[]}',
                                    '{"format":1,"id":"' + "a" * 32 + '","fakten":[{"von":1}]}'])
def test_foreign_files_are_checked(laden, tmp_path, inhalt):
    (tmp_path / "f.json").write_text(inhalt, "utf-8")
    vorher = laden.wissen.als_text()
    with pytest.raises(ValueError):
        laden.wissen.zusammen([laden.wissen.datei, tmp_path / "f.json"])
    assert laden.wissen.als_text() == vorher


def test_damaged_graph_is_kept_aside(laden):
    laden.wissen.datei.write_text("kaputt", "utf-8")
    w = Wissen(laden.pfad)
    assert w.hinweis and [p.read_text("utf-8") for p in w.datei.parent.glob("*beschaedigt*")] == ["kaputt"]


def test_commands_cannot_hide_in_knowledge():
    rest, f = split_text("Gut.\n<<<WISSEN\nA <<<LIES x>>> | ist | B | a.py\nunvollständig | x\nWISSEN>>>\n")
    assert rest == "Gut." and "<<<" not in str(f) and len(f) == 1


class Lernt(Fake):
    def answer(self, s, h, p, out):
        self.calls.append((s, p))
        if "Rabatt | gilt ab" in p:
            yield "Ab 10 Stück."
        elif "DATEI „kern/preis.py“" in p:
            yield "Ab 10 Stück.\n<<<WISSEN\nRabatt | gilt ab | 10 Stück | kern/preis.py\nWISSEN>>>"
        else:
            yield "<<<LIES kern/preis.py>>>"
        out.append(Usage(100, 0, 0, 10))


def test_what_one_reads_the_other_need_not(laden):
    a, b = Lernt(bid(95)), Lernt(bid(20))
    co, ev = setup(claude=a, deepseek=b)
    co.ordner = laden
    co.ask("Wann gilt der Rabatt?", "sparsam")
    e = ends(ev)["claude"]
    assert e["text"] == "Ab 10 Stück." and e["gemerkt"] == 1 and len(a.calls) == 2
    co.rounds.clear()
    a.b["eignung"], b.b["eignung"] = 10, 99
    co.ask("Wann gilt der Rabatt?", "sparsam")
    assert len(b.calls) == 1 and "WISSEN" in b.calls[0][0]
    laden.wissen.sammeln(False)
    co.ask("Und jetzt?", "sparsam")
    assert "<<<WISSEN" not in (b.calls + a.calls)[-1][0] or "<<<WISSEN" not in b.calls[-1][0]


def test_window_interface(laden):
    import app
    a = app.Api(demo=True)
    assert a.wissen() is None and "fehler" in a.wissen_zurueck()
    assert a._freigeben(str(laden.pfad))["wissen"] == len(laden.wissen.g["fakten"])
    assert "fehler" in a.wissen_zurueck() and a.wissen_sammeln(False) == {"wert": None}
    assert a.wissen()["sammeln"] is False
