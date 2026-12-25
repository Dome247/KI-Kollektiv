"""Suche und Bilder über die echten SDKs gegen einen nachgestellten Anbieter."""
import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from test_bilder_web import plan
from test_kollektiv import CFG, ClaudeProvider, OpenAIStyleProvider, ProviderError, Usage, bid, ends, setup
from kollektiv.kosten import EURO_JE_DOLLAR
from kollektiv.anbieter import cost, demo_png

URL = "https://example.org/a"


def sse(evs):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in evs)


def claude(r, runde):
    m = {"id": "m", "type": "message", "role": "assistant", "model": r["model"], "stop_sequence": None}
    u = {"input_tokens": 100, "output_tokens": 10, "server_tool_use": {"web_search_requests": 1, "web_fetch_requests": 0}}
    evs = [{"type": "message_start", "message": {**m, "stop_reason": None, "content": [], "usage": u}}]
    def text(i, t, zitat=False):
        evs.append({"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}})
        if zitat:
            evs.append({"type": "content_block_delta", "index": i, "delta": {"type": "citations_delta", "citation": {
                "type": "web_search_result_location", "url": URL, "title": "Seite", "encrypted_index": "x", "cited_text": "c"}}})
        evs.append({"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": t}})
        evs.append({"type": "content_block_stop", "index": i})
    if runde == 0:
        text(0, "Ich suche.")
        evs += [{"type": "content_block_start", "index": 1, "content_block": {
            "type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {}}},
            {"type": "content_block_stop", "index": 1}]
    else:
        text(0, "Es ist ")
        text(1, "so", True)
        text(2, ".")
    return sse([*evs, {"type": "message_delta", "delta": {"stop_reason": "pause_turn" if runde == 0 else "end_turn",
                                                          "stop_sequence": None}, "usage": u}, {"type": "message_stop"}])


def openai_web(r):
    nachricht = {"type": "message", "id": "a", "role": "assistant", "status": "completed", "content": [
        {"type": "output_text", "text": "Neu.", "annotations": [
            {"type": "url_citation", "url": URL, "title": "Seite", "start_index": 0, "end_index": 3}]}]}
    suche = lambda art: {"type": "web_search_call", "id": art, "status": "completed", "action": {"type": art, "query": "q", "url": URL}}
    ende = {"id": "r", "object": "response", "created_at": 1, "model": r["model"], "status": "completed", "error": None,
            "output": [suche("search"), suche("open_page"), nachricht], "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
            "usage": {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 40}, "output_tokens": 10,
                      "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 110}}
    return sse([{"type": "response.web_search_call.searching", "item_id": "s", "output_index": 0, "sequence_number": 1},
                {"type": "response.output_text.delta", "delta": "Neu.", "item_id": "a", "output_index": 1,
                 "content_index": 0, "sequence_number": 2, "logprobs": []},
                {"type": "response.completed", "response": ende, "sequence_number": 3}])


@pytest.fixture
def anbieter():
    seen, fehler = [], {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_POST(self):
            roh = self.rfile.read(int(self.headers["Content-Length"]))
            r = json.loads(roh) if "json" in self.headers["Content-Type"] else roh
            seen.append((self.path, r))
            code, art = 200, "text/event-stream"
            if "images" in self.path:
                art = "application/json"
                if fehler:
                    code, body = fehler["code"], json.dumps({"error": {"message": fehler["text"], "code": fehler["text"]}})
                else:
                    body = json.dumps({"created": 1, "data": [{"b64_json": base64.b64encode(demo_png()).decode()}], "usage": {
                        "input_tokens": 1100, "input_tokens_details": {"text_tokens": 100, "image_tokens": 1000},
                        "output_tokens": 400, "total_tokens": 1500}})
            elif "messages" in self.path:
                body = claude(r, sum("messages" in p for p, _ in seen) - 1)
            else:
                body = openai_web(r)
            self.send_response(code)
            self.send_header("Content-Type", art)
            self.send_header("Content-Length", str(len(body.encode())))
            self.end_headers()
            self.wfile.write(body.encode())
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def bau(ki):
        p = ClaudeProvider(CFG[ki], "test") if ki == "claude" else OpenAIStyleProvider(CFG[ki], "test", ki == "deepseek")
        p.client = p.client.with_options(base_url=f"http://127.0.0.1:{s.server_port}")
        return p
    yield bau, seen, fehler
    s.shutdown()


def test_claude_search_resumes_counts_and_names_sources(anbieter):
    bau, seen, _ = anbieter
    out = []
    text = "".join(bau("claude").answer("s", [], "p", out, web=True))
    assert text == f"Ich suche.\n\nEs ist so.\n\nQuellen:\n- Seite: {URL}"
    assert seen[0][1]["tools"][0]["max_uses"] == 5 and seen[1][1]["messages"][-1]["role"] == "assistant"
    assert (out[0].eingabe, out[0].ausgabe) == (200, 20) and out[0].extra == pytest.approx(.02)
    assert cost(CFG["claude"], "antwort", out[0]) == pytest.approx(200 * 4e-6 + 20 * 20e-6 + .02)


def test_openai_search(anbieter, tmp_path):
    bau, seen, _ = anbieter
    (tmp_path / "f.png").write_bytes(demo_png())
    out, h = [], [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
    text = "".join(bau("chatgpt").answer("s", h, "p", out, web=True, sehen=[tmp_path / "f.png"]))
    pfad, r = seen[0]
    assert text == f"Neu.\n\nQuellen:\n- Seite: {URL}" and pfad.endswith("/responses")
    assert r["store"] is False and r["input"][:2] == h and r["input"][2]["content"][0]["type"] == "input_image"
    assert out == [Usage(60, 40, 0, 10, extra=.01)]  # Nur echte Suchen kosten, das Öffnen einer Seite nicht.


def test_openai_draws_and_edits_with_exact_price(anbieter):
    bau, seen, _ = anbieter
    g = bau("chatgpt")
    g.bid = lambda s, p: ({**bid(90, kat="Bilder"), "bild_erzeugen": True}, Usage())
    co, ev = setup(chatgpt=g)
    co.ask("Male ein Glas", "sparsam")
    e = ends(ev)["chatgpt"]
    assert e["fehler"] is None and len(e["bilder"]) == 1 and not e["geschaetzt"]
    assert e["kosten"] == pytest.approx((100 * 5 + 1000 * 8 + 400 * 30) / 1e6 * EURO_JE_DOLLAR) and e["ausgabe"] == 400
    assert "Voraussichtlich etwa 1,3 Cent." in plan(ev)["grund"]
    co.ask("Mach es blauer", "sparsam")
    assert [p.split("/")[-1] for p, _ in seen] == ["generations", "edits"]
    assert demo_png() in seen[1][1] and "Male ein Glas".encode() in seen[1][1]


@pytest.mark.parametrize("code,text,meldung", [(403, "must be verified", "Organisation"), (400, "moderation_blocked", "abgelehnt")])
def test_image_errors_are_explained_and_not_retried(anbieter, code, text, meldung):
    bau, seen, fehler = anbieter
    fehler.update(code=code, text=text)
    with pytest.raises(ProviderError, match=meldung):
        list(bau("chatgpt").draw("s", [], "p", [], []))
    assert len(seen) == 1


def test_stopped_drawing_is_counted_as_paid():
    from test_bilder_web import Kann

    class Langsam(Kann):
        def draw(self, *a, **k):
            co.stop.set()
            yield ""
            raise AssertionError("hätte stoppen müssen")
    co, ev = setup(chatgpt=Langsam({**bid(90, kat="Bilder"), "bild_erzeugen": True}, "bilder"))
    co.stop.clear()
    co.ask("Male", "sparsam")
    e = ends(ev)["chatgpt"]
    assert e["abgebrochen"] and e["geschaetzt"] and e["kosten"] == CFG["chatgpt"]["bild"]["kosten"] * EURO_JE_DOLLAR


def test_deepseek_searches_without_extra_fee(anbieter):
    bau, seen, _ = anbieter
    d, out = bau("deepseek"), []
    assert d.kann == {"web"}
    assert "".join(d.answer("s", [], "p", out, web=True, tiefe="low")).startswith("Neu.")
    pfad, r = seen[0]
    assert pfad.endswith("/responses") and r["tools"] == [{"type": "web_search"}] and r["reasoning"] == {"effort": "none"}
    assert out == [Usage(60, 40, 0, 10)]
