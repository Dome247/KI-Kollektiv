"""Anbindung der drei KI-Anbieter hinter einer gemeinsamen Schnittstelle.

bid(system, prompt)             -> (dict, Usage)
answer(system, history, prompt) -> Generator von Textstücken, danach self-contained Usage

Wer mehr kann, nennt es im Feld kann:
"web"    -> answer(..., web=True) darf im Internet suchen
"sehen"  -> answer(..., sehen=[Pfade]) bekommt Bilder zu sehen
"bilder" -> draw(..., bilder, vorlagen) hängt fertige Bilder als Bytes an die Liste bilder an
"""
import base64
import json
import struct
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
    },
    "required": ["beitragen", "beitrag", "kategorie", "themen", "eignung", "antwort_tokens", "websuche", "bild_erzeugen"],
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


def is_deepseek_peak(now=None):
    now = now or datetime.now(timezone.utc)
    return now.weekday() < 5 and (1 <= now.hour < 4 or 6 <= now.hour < 10)


def cost(cfg, stufe, u, now=None):
    p = cfg[stufe]
    dollars = (u.eingabe * p["eingabe"] + u.cache * p["cache"]
               + u.cache_neu * p["eingabe"] * 1.25 + u.ausgabe * p["ausgabe"]) / 1e6
    if cfg.get("spitzenzeit_faktor") and is_deepseek_peak(now):
        dollars *= cfg["spitzenzeit_faktor"]
    return dollars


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
            "bild_erzeugen": raw.get("bild_erzeugen") is True}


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


class ClaudeProvider:
    kann = {"sehen"}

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

    def answer(self, system, history, prompt, usage_out, sehen=()):
        msgs = [dict(m) for m in history]
        if msgs:  # Der Verlauf bleibt gleich und wird deshalb zum Cache-Preis wiederverwendet.
            msgs[-1]["content"] = [{"type": "text", "text": msgs[-1]["content"],
                                    "cache_control": {"type": "ephemeral"}}]
        msgs.append({"role": "user", "content": [*claude_images(sehen), {"type": "text", "text": prompt}] if sehen else prompt})
        with self.client.beta.messages.stream(
            model=self.cfg["antwort"]["modell"], max_tokens=64000, system=system, messages=msgs,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        ) as stream:
            yield from stream.text_stream
            final = stream.get_final_message()
        usage_out.append(self._usage(final.usage))
        if final.stop_reason == "refusal":
            raise ProviderError("Claude hat diese Anfrage abgelehnt.")
        if final.stop_reason == "max_tokens":
            yield "\n\n[Antwort wegen Längenlimit abgeschnitten]"


class OpenAIStyleProvider:
    """ChatGPT und DeepSeek sprechen dasselbe Protokoll (Chat Completions)."""

    def __init__(self, cfg, key, deepseek=False):
        self.cfg, self.deepseek = cfg, deepseek
        self.kann = set() if deepseek else {"sehen"}
        self.client = openai.OpenAI(api_key=key, base_url="https://api.deepseek.com" if deepseek
                                    else "https://api.openai.com/v1")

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

    def answer(self, system, history, prompt, usage_out, sehen=()):
        reason = None
        inhalt = [*({"type": "image_url", "image_url": {"url": f"data:{mime(p)};base64,{b64(p)}"}} for p in sehen),
                  {"type": "text", "text": prompt}] if sehen else prompt
        with self.client.chat.completions.create(
            model=self.cfg["antwort"]["modell"], stream=True, stream_options={"include_usage": True},
            messages=[{"role": "system", "content": system}, *history, {"role": "user", "content": inhalt}],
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
        e = self.STAERKEN[self.ki].get(kat, 35)
        return ({"beitragen": e >= 50, "beitrag": f"Demo-Meldung für den Bereich {kat}." if e >= 50
                 else "Hier haben andere mehr beizutragen.", "kategorie": kat, "eignung": e,
                 "themen": [w for w in ("Python", "Autos", "Ideen") if w.lower()[:4] in q], "antwort_tokens": 300}, Usage(eingabe=500, ausgabe=80))

    def answer(self, system, history, prompt, usage_out, sehen=()):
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
