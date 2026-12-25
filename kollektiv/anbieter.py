"""Anbindung der drei KI-Anbieter hinter einer gemeinsamen Schnittstelle.

bid(system, prompt)             -> (dict, Usage)
answer(system, history, prompt) -> Generator von Textstücken, danach self-contained Usage

Wer mehr kann, nennt es im Feld kann:
"web"    -> answer(..., web=True) darf im Internet suchen
"sehen"  -> answer(..., sehen=[Pfade]) bekommt Bilder zu sehen
tiefe: "low", "medium" oder "high", wie gründlich vor der Antwort nachgedacht wird
"bilder" -> draw(..., bilder, vorlagen) hängt fertige Bilder als Bytes an die Liste bilder an
"""
import base64
import json
import struct
import threading
import time
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import anthropic
import openai

from .anhang import mime

KATEGORIEN = ["Programmieren", "Texte", "Wissen", "Analyse & Logik", "Kreatives", "Planung", "Alltag", "Bilder"]

BID_SCHEMA = {
    "type": "object",
    "properties": {
        "beitragen": {"type": "boolean"},
        "beitrag": {"type": "string"},
        "kategorie": {"type": "string", "enum": KATEGORIEN},
        "themen": {"type": "array", "items": {"type": "string"}},
        "eignung": {"type": "integer"},
        "antwort_tokens": {"type": "integer"},
        "websuche": {"type": "boolean"},
        "bild_erzeugen": {"type": "boolean"},
        "wunsch": {"type": "array", "items": {"type": "string", "enum": ["claude", "chatgpt", "deepseek"]}},
    },
    "required": ["beitragen", "beitrag", "kategorie", "themen", "eignung", "antwort_tokens", "websuche", "bild_erzeugen", "wunsch"],
    "additionalProperties": False,
}


class ProviderError(Exception):
    """Fehler mit einer Meldung, die direkt angezeigt werden kann."""


@dataclass
class Usage:
    eingabe: int = 0       # nicht gecachte Eingabe-Tokens
    cache: int = 0         # aus dem Cache gelesen
    cache_neu: int = 0     # in den Cache geschrieben (nur Claude, 1,25-facher Preis)
    ausgabe: int = 0
    extra: float = 0           # zusätzliche Dollar, etwa für Internetsuchen
    fest: float | None = None  # bekannter Gesamtpreis in Dollar, etwa für Bilder


def is_deepseek_peak(now=None):
    now = now or datetime.now(timezone.utc)
    return now.weekday() < 5 and (1 <= now.hour < 4 or 6 <= now.hour < 10)


def cost(cfg, stufe, u, now=None):
    if u.fest is not None:
        return u.fest
    p = cfg[stufe]
    dollars = (u.eingabe * p["eingabe"] + u.cache * p["cache"]
               + u.cache_neu * p["eingabe"] * 1.25 + u.ausgabe * p["ausgabe"]) / 1e6
    if cfg.get("spitzenzeit_faktor") and is_deepseek_peak(now):
        dollars *= cfg["spitzenzeit_faktor"]
    return dollars + u.extra


def clean_bid(raw):
    """Prüft die Meldung eines Modells, denn Modellausgaben sind nie garantiert korrekt."""
    if not isinstance(raw, dict) or not isinstance(raw.get("beitragen"), bool):
        raise ProviderError("Die Selbsteinschätzung war unlesbar.")
    try:
        eignung = max(0, min(100, int(raw.get("eignung"))))
        tokens = max(50, min(20000, int(raw.get("antwort_tokens"))))
    except (TypeError, ValueError, OverflowError):
        raise ProviderError("Die Selbsteinschätzung war unvollständig.") from None
    kat = raw.get("kategorie")
    themen = raw.get("themen") if isinstance(raw.get("themen"), list) else []
    themen = [t for t in (" ".join(x.split()).strip(" .,#")[:40] for x in themen if isinstance(x, str)) if t][:3]
    return {"beitragen": raw["beitragen"], "beitrag": str(raw.get("beitrag") or "")[:400],
            "kategorie": kat if kat in KATEGORIEN else "Alltag",
            "themen": themen, "eignung": eignung, "antwort_tokens": tokens,
            "websuche": raw.get("websuche") is True,
            "bild_erzeugen": raw.get("bild_erzeugen") is True,
            "wunsch": [k for k in ("claude", "chatgpt", "deepseek") if k in (raw["wunsch"] if isinstance(raw.get("wunsch"), list) else [])]}


def _parse_json(text):
    try:
        return json.loads(text or "")
    except json.JSONDecodeError:
        raise ProviderError("Die Selbsteinschätzung war unlesbar.") from None


def explain(e):
    """Übersetzt SDK-Fehler. Beide SDKs benutzen dieselben Klassennamen."""
    for sdk in (anthropic, openai):
        if isinstance(e, sdk.AuthenticationError):
            return "Der API-Schlüssel wurde abgelehnt. Bitte in den Einstellungen prüfen."
        if isinstance(e, sdk.PermissionDeniedError):
            return "Der API-Schlüssel hat keine Berechtigung für dieses Modell."
        if isinstance(e, sdk.NotFoundError):
            return "Das Modell wurde nicht gefunden. Bitte modelle.json prüfen."
        if isinstance(e, sdk.RateLimitError):
            return "Limit erreicht oder kein Guthaben mehr beim Anbieter."
        if isinstance(e, sdk.APIStatusError):
            if e.status_code == 402:
                return "Kein Guthaben mehr beim Anbieter."
            return f"Fehler {e.status_code} vom Anbieter: {str(e.message)[:200]}"
        if isinstance(e, sdk.APIConnectionError):
            return "Keine Verbindung zum Anbieter."
    if isinstance(e, ProviderError):
        return str(e)
    return f"Unerwarteter Fehler ({type(e).__name__})."


def b64(pfad):
    return base64.b64encode(Path(pfad).read_bytes()).decode()


def claude_images(pfade):
    return [{"type": "image", "source": {"type": "base64", "media_type": mime(p), "data": b64(p)}} for p in pfade]


def missing_sources(text, quellen):
    """Quellen, die der Anbieter getrennt mitliefert und die im Text noch fehlen. quellen: {adresse: titel}"""
    neu = [f"- {titel or adresse}: {adresse}" for adresse, titel in quellen.items() if adresse not in text]
    return "\n\nQuellen:\n" + "\n".join(neu[:8]) if neu else ""


def waiting(fn):
    """Führt fn nebenher aus und liefert leere Lebenszeichen, damit der Stopp-Knopf wirkt. Rückgabe: Ergebnis von fn."""
    ergebnis = {}

    def work():
        try:
            ergebnis["wert"] = fn()
        except Exception as e:
            ergebnis["fehler"] = e
    t = threading.Thread(target=work, daemon=True)
    t.start()
    while t.is_alive():
        t.join(.25)
        yield ""
    if "fehler" in ergebnis:
        raise ergebnis["fehler"]
    return ergebnis["wert"]


class ClaudeProvider:
    kann = {"sehen", "web"}

    def __init__(self, cfg, key):
        self.cfg = cfg
        self.client = anthropic.Anthropic(api_key=key)

    @staticmethod
    def _usage(u):
        return Usage(u.input_tokens, u.cache_read_input_tokens or 0,
                     u.cache_creation_input_tokens or 0, u.output_tokens)

    def bid(self, system, prompt):
        r = self.client.with_options(timeout=45).messages.create(
            model=self.cfg["meldung"]["modell"], max_tokens=3000, system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": BID_SCHEMA}},
        )
        if r.stop_reason != "end_turn":
            raise ProviderError("Keine Selbsteinschätzung erhalten.")
        text = next((b.text for b in reversed(r.content) if b.type == "text"), "")
        return clean_bid(_parse_json(text)), self._usage(r.usage)

    def answer(self, system, history, prompt, usage_out, web=False, sehen=(), tiefe="medium"):
        msgs = [dict(m) for m in history]
        if msgs:  # Der Verlauf bleibt gleich und wird deshalb zum Cache-Preis wiederverwendet.
            msgs[-1]["content"] = [{"type": "text", "text": msgs[-1]["content"],
                                    "cache_control": {"type": "ephemeral"}}]
        msgs.append({"role": "user", "content": [*claude_images(sehen), {"type": "text", "text": prompt}] if sehen else prompt})
        extra = {"tools": [{"type": "web_search_20260318", "name": "web_search", "max_uses": 5}]} if web else {}
        summe, text, quellen, luecke = Usage(), "", {}, False
        for _ in range(4):  # Lange Suchen unterbricht der Anbieter mit pause_turn, dann geht es hier weiter.
            with self.client.beta.messages.stream(
                model=self.cfg["antwort"]["modell"], max_tokens=64000, system=system, messages=msgs,
                output_config={"effort": tiefe},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **extra,
            ) as stream:
                for ev in stream:
                    if ev.type == "content_block_start" and ev.content_block.type not in ("text", "thinking"):
                        luecke = bool(text)
                        yield ""
                    elif ev.type == "content_block_delta" and ev.delta.type == "text_delta":
                        t = ("\n\n" if luecke else "") + ev.delta.text
                        luecke = False
                        text += t
                        yield t
                final = stream.get_final_message()
            u = self._usage(final.usage)
            suchen = getattr(getattr(final.usage, "server_tool_use", None), "web_search_requests", None) or 0
            summe = Usage(summe.eingabe + u.eingabe, summe.cache + u.cache, summe.cache_neu + u.cache_neu,
                          summe.ausgabe + u.ausgabe, summe.extra + suchen * self.cfg.get("suche", {}).get("kosten", 0))
            usage_out[:] = [summe]
            for b in final.content:
                for z in getattr(b, "citations", None) or []:
                    if str(getattr(z, "url", "")).startswith("http"):
                        quellen.setdefault(z.url, getattr(z, "title", None))
            if final.stop_reason != "pause_turn":
                break
            msgs.append({"role": "assistant", "content": final.content})
        if rest := missing_sources(text, quellen):
            yield rest
        if final.stop_reason == "refusal":
            raise ProviderError("Claude hat diese Anfrage abgelehnt.")
        if final.stop_reason == "max_tokens":
            yield "\n\n[Antwort wegen Längenlimit abgeschnitten]"


class OpenAIStyleProvider:
    """ChatGPT und DeepSeek sprechen dasselbe Protokoll (Chat Completions). Beide können suchen, Bilder gibt es nur bei OpenAI."""

    def __init__(self, cfg, key, deepseek=False):
        self.cfg, self.deepseek = cfg, deepseek
        self.kann = {"web"} if deepseek else {"sehen", "web", "bilder"}
        self.client = openai.OpenAI(api_key=key, base_url="https://api.deepseek.com" if deepseek
                                    else "https://api.openai.com/v1")

    def guthaben(self):
        """Echtes Restguthaben in Dollar, nur DeepSeek verrät es."""
        if self.deepseek:
            infos = self.client.with_options(timeout=10).get("/user/balance", cast_to=object).get("balance_infos") or []
            return next((float(x["total_balance"]) for x in infos if x.get("currency") == "USD"), None)

    @staticmethod
    def _usage(u):
        details = getattr(u, "prompt_tokens_details", None)
        cached = getattr(u, "prompt_cache_hit_tokens", None) or getattr(details, "cached_tokens", None) or 0
        return Usage(eingabe=u.prompt_tokens - cached, cache=cached, ausgabe=u.completion_tokens)

    def bid(self, system, prompt):
        if self.deepseek:
            extra = {"max_tokens": 1000, "response_format": {"type": "json_object"},
                     "extra_body": {"thinking": {"type": "disabled"}}}
        else:
            extra = {"max_completion_tokens": 3000, "reasoning_effort": "low",
                     "response_format": {"type": "json_schema", "json_schema": {
                         "name": "meldung", "strict": True, "schema": BID_SCHEMA}}}
        r = self.client.with_options(timeout=45).chat.completions.create(
            model=self.cfg["meldung"]["modell"],
            messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}], **extra)
        return clean_bid(_parse_json(r.choices[0].message.content)), self._usage(r.usage)

    def answer(self, system, history, prompt, usage_out, web=False, sehen=(), tiefe="medium"):
        if web:
            yield from self._answer_web(system, history, prompt, usage_out, sehen, tiefe)
            return
        if tiefe == "medium":
            extra = {}  # Voreinstellung des Anbieters
        elif self.deepseek:
            extra = {"extra_body": {"thinking": {"type": "disabled"}}} if tiefe == "low" else {"reasoning_effort": "max"}
        else:
            extra = {"reasoning_effort": tiefe}
        reason = None
        inhalt = [*({"type": "image_url", "image_url": {"url": f"data:{mime(p)};base64,{b64(p)}"}} for p in sehen),
                  {"type": "text", "text": prompt}] if sehen else prompt
        with self.client.chat.completions.create(
            model=self.cfg["antwort"]["modell"], stream=True, stream_options={"include_usage": True},
            messages=[{"role": "system", "content": system}, *history, {"role": "user", "content": inhalt}], **extra,
        ) as stream:
            for chunk in stream:
                if chunk.usage:
                    usage_out[:] = [self._usage(chunk.usage)]
                for c in chunk.choices:
                    if c.delta and c.delta.content:
                        yield c.delta.content
                    reason = c.finish_reason or reason
        if reason == "content_filter":
            raise ProviderError("Der Anbieter hat diese Anfrage gefiltert.")
        if reason == "length":
            yield "\n\n[Antwort wegen Längenlimit abgeschnitten]"

    def _answer_web(self, system, history, prompt, usage_out, sehen, tiefe):
        """Die Suche läuft bei OpenAI und DeepSeek über die Responses-Schnittstelle."""
        if self.deepseek:
            tiefe = {"low": "none", "high": "max"}.get(tiefe, tiefe)
        name = self.cfg["name"]
        inhalt = [*({"type": "input_image", "image_url": f"data:{mime(p)};base64,{b64(p)}"} for p in sehen),
                  {"type": "input_text", "text": prompt}]
        text, ende = "", None
        with self.client.responses.create(
            model=self.cfg["antwort"]["modell"], instructions=system, stream=True, store=False,
            input=[*history, {"role": "user", "content": inhalt}], tools=[{"type": "web_search"}],
            **({} if tiefe == "medium" else {"reasoning": {"effort": tiefe}}),
        ) as stream:
            for ev in stream:
                if ev.type == "response.output_text.delta":
                    text += ev.delta
                    yield ev.delta
                elif ev.type == "response.output_item.added" and ev.item.type == "message" and text:
                    text += "\n\n"  # Vor und nach einer Suche entstehen getrennte Textblöcke.
                    yield "\n\n"
                elif ev.type in ("response.completed", "response.incomplete", "response.failed"):
                    ende = ev.response
                elif ev.type == "error":
                    raise ProviderError(f"{name} meldet: {str(ev.message)[:200]}")
                else:
                    yield ""
        if ende is None:
            raise ProviderError("Die Antwort brach vorzeitig ab.")
        quellen, suchen = {}, 0
        for o in ende.output or []:
            if o.type == "web_search_call":
                suchen += getattr(getattr(o, "action", None), "type", "search") == "search"
            for c in (getattr(o, "content", None) or []) if o.type == "message" else []:
                for z in getattr(c, "annotations", None) or []:
                    if z.type == "url_citation" and z.url.startswith("http"):
                        quellen.setdefault(z.url, z.title)
        if u := ende.usage:
            cached = getattr(u.input_tokens_details, "cached_tokens", 0) or 0
            usage_out[:] = [Usage(u.input_tokens - cached, cached, 0, u.output_tokens,
                                  suchen * self.cfg.get("suche", {}).get("kosten", 0))]
        if ende.status == "failed":
            raise ProviderError(f"{name} meldet: {str(getattr(ende.error, 'message', '') or 'Fehler')[:200]}")
        if rest := missing_sources(text, quellen):
            yield rest
        if ende.status == "incomplete":
            yield "\n\n[Antwort abgeschnitten]"

    def draw(self, system, history, prompt, usage_out, bilder, vorlagen=()):
        """Erzeugt ein Bild oder ändert die Vorlagen. Das Bildmodell kennt das Gespräch nicht, deshalb die Kurzfassung."""
        b = self.cfg["bild"]
        if history:
            alt = "\n".join(m["content"][:1500] for m in history[-2:])
            prompt = f"Hintergrund aus dem Gespräch:\n{alt}\n\nAUFTRAG:\n{prompt}"
        args = {"model": b["modell"], "prompt": prompt[-30000:], "quality": b["qualitaet"], "output_format": "png", "n": 1}
        client = self.client.with_options(timeout=240, max_retries=0)  # Ein zweiter Versuch könnte doppelt kosten.
        try:
            if vorlagen:
                dateien = [(Path(p).name, Path(p).read_bytes(), mime(p)) for p in vorlagen]
                r = yield from waiting(lambda: client.images.edit(image=dateien, **args))
            else:
                r = yield from waiting(lambda: client.images.generate(**args))
        except openai.PermissionDeniedError:
            raise ProviderError("OpenAI gibt Bilder für diesen Schlüssel nicht frei. Oft muss dafür erst die Organisation "
                                "auf platform.openai.com bestätigt werden.") from None
        except openai.BadRequestError as e:
            if "moderation" in str(e).lower() or "safety" in str(e).lower():
                raise ProviderError("OpenAI hat dieses Bild abgelehnt.") from None
            raise
        bilder.extend(base64.b64decode(x.b64_json) for x in r.data or [] if x.b64_json)
        if u := r.usage:
            d = u.input_tokens_details
            preis = (d.text_tokens * b["text_ein"] + d.image_tokens * b["bild_ein"] + u.output_tokens * b["ausgabe"]) / 1e6
            usage_out[:] = [Usage(u.input_tokens, 0, 0, u.output_tokens, fest=preis)]
        else:
            usage_out[:] = [Usage(fest=b["kosten"])]


def demo_png(n=160):
    """Kleiner Farbverlauf als Platzhalter für ein erzeugtes Bild."""
    zeilen = b"".join(b"\0" + bytes(c for x in range(n) for c in (11 + x // 3, 110 + y // 2, 117 + x // 2))
                      for y in range(n))
    def teil(art, d):
        return struct.pack(">I", len(d)) + art + d + struct.pack(">I", zlib.crc32(art + d))
    return (b"\x89PNG\r\n\x1a\n" + teil(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0))
            + teil(b"IDAT", zlib.compress(zeilen)) + teil(b"IEND", b""))


class DemoProvider:
    """Vorgetäuschte KI zum Ausprobieren ohne Schlüssel. Ruft nichts im Internet auf."""
    STAERKEN = {"claude": {"Texte": 90, "Programmieren": 88}, "chatgpt": {"Alltag": 85, "Kreatives": 88, "Bilder": 90},
                "deepseek": {"Analyse & Logik": 90, "Programmieren": 84}}

    def __init__(self, ki, cfg, delay=0.03):
        self.ki, self.cfg, self.delay = ki, cfg, delay
        self.kann = {"claude": {"sehen"}, "chatgpt": {"sehen", "bilder"}}.get(ki, set())

    def bid(self, system, prompt):
        time.sleep(self.delay * 10)
        q = prompt.rsplit("FRAGE:", 1)[-1].split("\n\nANHÄNGE")[0].lower()
        kat = next((k for k, words in {
            "Bilder": ["bild", "zeichne", "male "],
            "Programmieren": ["code", "python", "app", "programm"], "Texte": ["text", "brief", "mail"],
            "Analyse & Logik": ["rechne", "vergleich", "warum", "analys"],
            "Kreatives": ["idee", "geschichte", "name"]}.items() if any(w in q for w in words)), "Alltag")
        e = 80 if system.startswith("Du ordnest") else self.STAERKEN[self.ki].get(kat, 35)
        return ({"beitragen": e >= 50, "beitrag": f"Demo-Meldung für den Bereich {kat}." if e >= 50
                 else "Hier haben andere mehr beizutragen.", "kategorie": kat, "eignung": e,
                 "themen": [w for w in ("Python", "Autos", "Ideen") if w.lower()[:4] in q], "antwort_tokens": 300}, Usage(eingabe=500, ausgabe=80))

    def answer(self, system, history, prompt, usage_out, sehen=(), tiefe="medium"):
        text = (f"**Demo-Antwort von {self.cfg['name']}.** Dieser Text ist fest eingebaut.\n\n"
                "- Es wurde keine echte KI gefragt\n- Trage in den Einstellungen API-Schlüssel ein, "
                "um echte Antworten zu bekommen")
        for w in text.split(" "):
            time.sleep(self.delay)
            yield w + " "
        usage_out.append(Usage(eingabe=600, ausgabe=300))

    def draw(self, system, history, prompt, usage_out, bilder, vorlagen=()):
        time.sleep(self.delay * 10)
        yield "Demo-Bild, ohne echte KI erzeugt."
        bilder.append(demo_png())
        usage_out.append(Usage(eingabe=600, ausgabe=50))


def make_provider(ki, cfg, key):
    return ClaudeProvider(cfg, key) if ki == "claude" else OpenAIStyleProvider(cfg, key, ki == "deepseek")
