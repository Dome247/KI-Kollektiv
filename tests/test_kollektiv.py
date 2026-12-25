import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import json
from kollektiv.anbieter import (ClaudeProvider, OpenAIStyleProvider, ProviderError, Usage, clean_bid, cost)
from kollektiv.kompetenz import add_scores, expected_quality, supplement_rate
from kollektiv.koordinator import Coordinator, pick
from kollektiv.speicher import Store

CFG = {k: v for k, v in json.loads((Path(__file__).parents[1] / "modelle.json").read_text("utf-8")).items() if k[0] != "_"}


def bid(e=80, ja=True, kat="Texte", tok=300, themen=()):
    return {"beitragen": ja, "beitrag": "x", "kategorie": kat, "eignung": e, "antwort_tokens": tok,
            "themen": list(themen)}


class Fake:
    def __init__(self, b, text="Antwort", fail_bid=False, fail=False):
        self.b, self.text, self.fail_bid, self.fail, self.calls = b, text, fail_bid, fail, []

    def bid(self, s, p):
        if self.fail_bid:
            raise ProviderError("kaputt")
        return dict(self.b), Usage(100, 0, 0, 50)

    def answer(self, s, h, p, out):
        self.calls.append((h, p))
        if self.fail:
            raise ProviderError("kaputt")
        yield self.text
        out.append(Usage(100, 0, 0, 100))


def setup(**p):
    ev = []
    return Coordinator(p, CFG, Store(":memory:"), ev.append), ev


def ends(ev):
    return {e["ki"]: e for e in ev if e["typ"] == "ende"}


def scored(**kw):
    """{ki: (qualitaet, kosten, erfahrung)}"""
    b = {k: dict(bid(), qualitaet=q, kosten=c, erfahrung=n, ergaenzung=q) for k, (q, c, n) in kw.items()}
    add_scores(b)
    return b


def test_effort_decides_between_similar_but_not_clearly_better():
    assert pick(scored(claude=(90, 5, 9), deepseek=(84, 1, 9)), "sparsam") == ("deepseek", [])
    assert pick(scored(claude=(90, 5, 9), deepseek=(75, 1, 9)), "sparsam") == ("claude", [])


def test_curiosity_gives_unknown_a_chance():
    assert pick(scored(claude=(80, 1, 50), deepseek=(77, 1, 0)), "sparsam")[0] == "deepseek"


def test_someone_answers_even_if_nobody_volunteers():
    b = {"claude": dict(bid(ja=False), qualitaet=20, kosten=1)}
    add_scores(b)
    assert pick(b, "team") == ("claude", [])


def exp(wert, kat="Texte", themen=(), modell="neu", tage=0):
    import time
    return {"bewertung": wert, "kategorie": kat, "themen": list(themen), "modell": modell, "zeit": time.time() - tage * 86400}


def test_learning_from_ratings():
    q = lambda e, **k: expected_quality(90, e, "Texte", ["Briefe"], "neu", **k)
    assert q([]) == (90, 0)
    schlecht = q([exp(0)] * 4)[0]
    assert schlecht == pytest.approx(45, abs=.1)
    assert q([exp(0, themen=["briefe"])] * 4)[0] < schlecht         # gleiches Thema wiegt mehr
    assert q([exp(0, kat="Planung")] * 4)[0] > 80                   # fremder Bereich kaum
    assert schlecht < q([exp(0, tage=90)] * 4)[0] < 90              # Altes verblasst
    assert schlecht < q([exp(0, modell="alt")] * 4)[0] < 90         # Vorgängermodell zählt weniger


def test_useless_supplements_are_no_longer_requested():
    import time
    v = [{"zeit": time.time(), "ergebnis": "nichts"}] * 6
    assert supplement_rate([]) == 1 and supplement_rate(v) == pytest.approx(.4, abs=.01)
    c, d = Fake(bid(95), "Haupt"), Fake(bid(80, themen=["Briefe"]), "NICHTS")
    co, ev = setup(claude=c, deepseek=d)
    for _ in range(12):
        co.ask("F", "team")
    assert 3 <= len(d.calls) < 8


def test_topics_build_the_graph_and_keep_their_spelling():
    c = Fake(bid(95, themen=["Python", "Tests"]))
    co, ev = setup(claude=c)
    co.ask("F", "sparsam")
    co.store.rate(ends(ev)["claude"]["id"], 1)
    c.b = bid(95, themen=["python"])
    co.ask("G", "sparsam")
    g = co.store.graph()
    assert [(t["name"], t["bereich"], t["n"]) for t in g["themen"]] == [("Python", "Texte", 2), ("Tests", "Texte", 1)]
    w = next(x for x in g["werte"] if x["name"] == "Python")
    assert (w["n"], w["bewertet"], w["hilfreich"]) == (2, 1, 1)
    plan = [e for e in ev if e["typ"] == "plan"][-1]
    assert plan["themen"] == ["Python"] and plan["meldungen"]["claude"]["erfahrung"] == pytest.approx(3, abs=.01)


def test_team_supplements_see_main_answer_and_nichts_is_dropped():
    c, d, g = Fake(bid(95), "Haupt"), Fake(bid(70), "NICHTS."), Fake(bid(20, ja=False))
    co, ev = setup(claude=c, deepseek=d, chatgpt=g)
    co.ask("Frage", "team")
    assert "Haupt" in d.calls[0][1] and not g.calls
    assert ends(ev)["deepseek"]["nichts"] and ends(ev)["deepseek"]["id"] is None
    assert list(co.rounds[0]["beitraege"]) == ["claude"] and ev[-1]["typ"] == "fertig"


def test_all_mode_is_independent_and_history_carries_over():
    f = {k: Fake(bid(), k.upper()) for k in CFG}
    co, _ = setup(**f)
    co.ask("Eins", "alle")
    assert all(x.calls == [([], "Eins")] for x in f.values())
    co.ask("Zwei", "sparsam")
    used = [x for x in f.values() if len(x.calls) == 2]
    assert len(used) == 1
    h = used[0].calls[1][0]
    assert [m["role"] for m in h] == ["user", "assistant"] and "[ChatGPT]\nCHATGPT" in h[1]["content"]


def test_failures_fall_through_to_next():
    co, ev = setup(claude=Fake(bid(95), fail=True), deepseek=Fake(bid(60)), chatgpt=Fake(bid(), fail_bid=True))
    co.ask("F", "team")
    assert ends(ev)["claude"]["fehler"] and ends(ev)["chatgpt"]["fehler"]
    assert list(co.rounds[0]["beitraege"]) == ["deepseek"] and co.rounds[0]["lead"] == "deepseek"


def test_every_call_is_measured():
    co, ev = setup(claude=Fake(bid(95), "Haupt"), deepseek=Fake(bid(70), "NICHTS"))
    co.ask("Frage", "team")
    rows = [tuple(r) for r in co.store._db.execute(
        "SELECT ki, art, ergebnis, eingabe, ausgabe FROM messungen ORDER BY art, ki")]
    assert rows == [("deepseek", "ergaenzung", "nichts", 100, 100), ("claude", "haupt", "ok", 100, 100),
                    ("claude", "meldung", "ok", 100, 50), ("deepseek", "meldung", "ok", 100, 50)]
    e = ends(ev)["claude"]
    assert (e["eingabe"], e["ausgabe"]) == (100, 100) and e["sekunden"] >= 0


def test_usage_report():
    co, ev = setup(claude=Fake(bid(95), "Haupt"), deepseek=Fake(bid(70), "NICHTS"))
    assert co.store.usage(CFG)["gesamt"] == 0
    co.ask("A", "team")
    co.store.rate(ends(ev)["claude"]["id"], 1)
    co.ask("B", "team")
    co.store.rate(ends(ev)["claude"]["id"], 0)
    r = co.store.usage(CFG)
    c = r["ki"]["claude"]
    assert set(r["ki"]) == {"claude"} and c["n"] == 2 and c["ausgabe"] == 100
    assert c["kosten"] == pytest.approx(.0024) and c["je_hilfreich"] == pytest.approx(.0048) and c["schreibanteil"] == 83
    assert [(x["ki"], x["kategorie"]) for x in r["bereich"]] == [("claude", "Texte")]
    assert 0 < r["abstimmung"] < r["gesamt"] and r["gesamt"] - r["abstimmung"] == pytest.approx(.0048)


def test_usage_counts_api_by_rate_and_subscription_by_share():
    store = Store(":memory:")
    faktor = {"claude": .01, "deepseek": .9}.get
    assert store.usage(CFG, faktor, lambda ki: .9)["summen"] == []
    store.measure("claude", "m", "haupt", "ok", Usage(), 1, 10, abo=True)
    store.measure("claude", "m", "meldung", "ok", Usage(), 1, .4, abo=True)
    store.measure("claude", "m", "haupt", "ok", Usage(), 1, .5)
    store.measure("deepseek", "m", "ergaenzung", "nichts", Usage(), 1, .02)
    report = store.usage(CFG, faktor, lambda ki: .9)
    rows = {r["ki"]: r["real"] for r in report["summen"]}
    assert rows["claude"] == pytest.approx(10.4 * .01 + .5 * .9) and rows["deepseek"] == pytest.approx(.018)
    assert report["gesamt"] == pytest.approx(sum(rows.values()))
    assert report["abstimmung"] == pytest.approx(.004 + .018)
    assert store.list_value("claude", 0) == pytest.approx(10.4) and store.list_value("claude", 9e12) == 0


def test_old_database_gets_new_column(tmp_path):
    import sqlite3
    d = sqlite3.connect(tmp_path / "a.db")
    d.execute("CREATE TABLE messungen (id INTEGER PRIMARY KEY, zeit REAL, ki TEXT, modell TEXT, art TEXT, ergebnis TEXT,"
              " eingabe INTEGER, cache INTEGER, ausgabe INTEGER, sekunden REAL, kosten REAL, geschaetzt INTEGER, beitrag_id INTEGER)")
    d.commit(); d.close()
    s = Store(tmp_path / "a.db")
    s.measure("claude", "m", "haupt", "ok", Usage(1, 0, 0, 1), 1, 1, abo=True)
    assert s._db.execute("SELECT abo FROM messungen").fetchone()[0] == 1
    assert (tmp_path / "a.sicherung.db").is_file()


def test_everything_down():
    co, ev = setup(claude=Fake(bid(), fail_bid=True))
    co.ask("F", "team")
    assert ev[-1] == {"typ": "fertig", "grund": "Keine KI war erreichbar."}


def test_ask_one_afterwards_and_rating_builds_profile():
    co, ev = setup(claude=Fake(bid(90)), chatgpt=Fake(bid(30, ja=False)))
    co.ask("F", "sparsam")
    co.ask_one("chatgpt")
    co.store.rate(ends(ev)["chatgpt"]["id"], 1)
    assert co.store.profile() == {"chatgpt": {"Texte": {"n": 1, "quote": 100, "selbst": 30}}}
    with pytest.raises(ProviderError):
        co.ask_one("chatgpt")


def test_warm_context_is_cheaper():
    import time
    co, _ = setup(claude=Fake(bid(), "x" * 40000))
    co.ask("F", "sparsam")
    co.rounds.append({"frage": "G", "beitraege": {}})
    warm = co.estimate("claude", bid(), "G")
    co.last_used["claude"] = time.time() - 999
    assert warm < co.estimate("claude", bid(), "G") / 2


def test_stop_marks_aborted_and_estimates_cost():
    co, ev = setup(claude=Fake(bid()))
    old = co.emit
    co.emit = lambda e: (old(e), co.stop.set() if e["typ"] == "text" else None)
    co.ask("F", "team")
    e = ends(ev)["claude"]
    assert e["abgebrochen"] and e["geschaetzt"] and e["id"] is None


@pytest.mark.parametrize("bad", [None, {}, {"beitragen": "ja"}, {"beitragen": True, "eignung": "viel", "antwort_tokens": 1}])
def test_bad_bids_rejected(bad):
    with pytest.raises(ProviderError):
        clean_bid(bad)


def test_costs_and_deepseek_peak():
    assert cost(CFG["claude"], "antwort", Usage(1_000_000, 0, 0, 1_000_000)) == pytest.approx(24)
    u = Usage(1_000_000)
    assert cost(CFG["deepseek"], "antwort", u, datetime(2026, 12, 23, 2, tzinfo=timezone.utc)) == pytest.approx(1.32)
    assert cost(CFG["deepseek"], "antwort", u, datetime(2026, 12, 23, 12, tzinfo=timezone.utc)) == pytest.approx(.66)


# ---- Echte SDKs gegen einen lokalen Testserver: prüft Anfrageform und Auswertung ----
@pytest.fixture
def server():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    seen = []
    b = json.dumps(bid())

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_POST(self):
            r = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, dict(self.headers), r))
            claude = "messages" in self.path
            if claude:
                u = {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 7, "cache_creation_input_tokens": 0}
                m = {"id": "m", "type": "message", "role": "assistant", "model": r["model"], "stop_sequence": None, "usage": u}
                full = {**m, "stop_reason": "end_turn", "content": [{"type": "text", "text": b}]}
                evs = [{"type": "message_start", "message": {**m, "stop_reason": None, "content": []}},
                       {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                       {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hallo"}},
                       {"type": "content_block_stop", "index": 0},
                       {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 5}},
                       {"type": "message_stop"}]
                sse = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in evs)
            else:
                u = {"prompt_tokens": 17, "completion_tokens": 5, "total_tokens": 22, "prompt_tokens_details": {"cached_tokens": 7}}
                m = {"id": "c", "created": 1, "model": r["model"]}
                full = {**m, "object": "chat.completion", "usage": u, "choices": [
                    {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": b}}]}
                evs = [{**m, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"content": "Hallo"}, "finish_reason": None}]},
                       {**m, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                       {**m, "object": "chat.completion.chunk", "choices": [], "usage": u}]
                sse = "".join(f"data: {json.dumps(e)}\n\n" for e in evs) + "data: [DONE]\n\n"
            body = (sse if r.get("stream") else json.dumps(full)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream" if r.get("stream") else "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}", seen
    s.shutdown()


@pytest.mark.parametrize("ki", list(CFG))
def test_real_sdks(server, ki):
    url, seen = server
    p = ClaudeProvider(CFG[ki], "test") if ki == "claude" else OpenAIStyleProvider(CFG[ki], "test", ki == "deepseek")
    p.client = p.client.with_options(base_url=url)
    b, u = p.bid("s", "p")
    assert b["eignung"] == 80 and u == Usage(10, 7, 0, 5)
    out = []
    h = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
    assert "".join(p.answer("s", h, "p", out)) == "Hallo" and out == [Usage(10, 7, 0, 5)]
    assert h[1]["content"] == "b"
    assert seen[0][2]["model"] == CFG[ki]["meldung"]["modell"] and seen[1][2]["model"] == CFG[ki]["antwort"]["modell"]
    if ki == "claude":
        assert seen[1][2]["fallbacks"] == "default"
        assert seen[1][2]["messages"][1]["content"][0]["cache_control"] == {"type": "ephemeral"}
