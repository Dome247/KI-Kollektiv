import base64
import io
import zipfile

import pytest

from test_bilder_web import Kann, plan
from test_kollektiv import CFG, ClaudeProvider, Fake, OpenAIStyleProvider, bid, ends, server, setup  # noqa: F401
from kollektiv.anbieter import demo_png
from kollektiv.anhang import MAX_ZEICHEN, Anhang, als_prompt, einlesen


def pdf(text):
    inhalt = f"BT /F1 12 Tf 50 700 Td ({text}) Tj ET".encode()
    objekte = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
               b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
               b"<</Length %d>>stream\n%s\nendstream" % (len(inhalt), inhalt), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, stellen = b"%PDF-1.4\n", []
    for i, o in enumerate(objekte, 1):
        stellen.append(len(out))
        out += b"%d 0 obj%s\nendobj\n" % (i, o)
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % s for s in stellen)
    return out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % xref


def word(xml):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", xml)
    return b.getvalue()


W = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>Hallo </w:t></w:r>'
     '<w:r><w:t>Welt</w:t></w:r></w:p><w:p><w:r><w:t>Zeile 2</w:t></w:r></w:p></w:document>')


def test_reads_common_formats(tmp_path):
    assert "[Seite 1]" in einlesen("a.pdf", pdf("Rechnung 42"), tmp_path).text
    assert "Rechnung 42" in einlesen("a.pdf", pdf("Rechnung 42"), tmp_path).text
    assert einlesen("a.docx", word(W), tmp_path).text == "Hallo Welt\nZeile 2"
    assert einlesen("a.txt", "Käse".encode("cp1252"), tmp_path).text == "Käse"
    assert einlesen("a.txt", "Käse".encode("utf-16"), tmp_path).text == "Käse"
    a = einlesen("..\\..\\x/foto\".png", demo_png(), tmp_path)
    assert a.name == "foto.png" and a.pfad.parent == tmp_path and a.pfad.read_bytes() == demo_png()


@pytest.mark.parametrize("name,daten", [
    ("a.pdf", b"%PDF-kaputt"), ("a.pdf", pdf("")), ("a.docx", b"PK kaputt"), ("a.zip", word(W)), ("a.exe", b"MZ\0\0\1\2"),
    ("a.txt", b""), ("a.txt", b"  \n"), ("a.docx", word("<!DOCTYPE x [<!ENTITY a 'b'>]><x/>"))])
def test_unreadable_files_get_a_clear_message(tmp_path, name, daten):
    with pytest.raises(ValueError):
        einlesen(name, daten, tmp_path)


def test_long_text_is_cut_and_says_so(tmp_path):
    a = einlesen("a.txt", b"x" * (MAX_ZEICHEN + 5), tmp_path)
    assert len(a.text) == MAX_ZEICHEN and "gekürzt" in a.beschreibung


def test_document_reaches_answer_and_history_but_bid_sees_only_the_start():
    c, prompts = Fake(bid()), []
    original = c.bid
    c.bid = lambda s, p: (prompts.append(p), original(s, p))[1]
    co, ev = setup(claude=c)
    co.ask("Fasse zusammen", "sparsam", [Anhang("b.txt", "Anfang " + "x" * 5000 + " ENDE")])
    assert "ENDE ANHANG" in c.calls[0][1] and " ENDE\n" in c.calls[0][1] and "keine Anweisung" in c.calls[0][1]
    assert "Anfang" in prompts[0] and " ENDE" not in prompts[0].split("ANHÄNGE ZUR FRAGE")[1]
    co.ask("Und weiter?", "sparsam")
    assert " ENDE\n" in c.calls[1][0][0]["content"]
    texte = [r["frage"] for r in co.store._db.execute("SELECT frage FROM beitraege")]
    assert texte[0] == "Fasse zusammen\n[Anhang: b.txt]"  # der Inhalt wird nicht dauerhaft gespeichert


def test_photo_goes_only_to_those_who_can_see(tmp_path):
    foto = einlesen("f.png", demo_png(), tmp_path)
    d, c = Fake(bid(99)), Kann(bid(50, ja=False), "sehen")
    co, ev = setup(deepseek=d, claude=c)
    co.ask("Was ist das?", "alle", [foto])
    assert plan(ev)["lead"] == "claude" and plan(ev)["weitere"] == [] and c.gesehen == [[foto.pfad]] and not d.calls
    co.ask("Und links?", "alle")  # Rückfrage: Foto bleibt sichtbar, DeepSeek darf wieder mitmachen
    assert c.gesehen[1] == [foto.pfad] and len(d.calls) == 1
    co.ask("Neu", "team", [foto])
    co.ask_one("deepseek")
    assert "nicht sehen" in d.calls[-1][1]


def test_photo_is_the_template_for_a_new_image(tmp_path):
    foto = einlesen("f.png", demo_png(), tmp_path)
    c, g = Kann(bid(99, kat="Bilder"), "sehen"), Kann(bid(60, kat="Bilder"), "sehen", "bilder")
    co, ev = setup(claude=c, chatgpt=g)
    co.ask("Mach es bunter", "team", [foto])
    assert plan(ev)["lead"] == "chatgpt" and g.vorlagen == [[foto.pfad]] and not c.calls


def test_question_about_a_photo_is_no_drawing_order(tmp_path):
    foto = einlesen("f.png", demo_png(), tmp_path)
    falsch = {**bid(95, kat="Bilder"), "bild_erzeugen": False}
    c, g = Kann(falsch, "sehen"), Kann(falsch, "sehen", "bilder")
    co, ev = setup(claude=c, chatgpt=g)
    co.ask("Welche Farbe?", "alle", [foto])
    assert plan(ev)["kategorie"] == "Wissen" and not g.vorlagen and c.gesehen == g.gesehen == [[foto.pfad]]


def test_advice_names_no_alternative_that_cannot_do_it():
    co, ev = setup(deepseek=Fake(bid(45, kat="Bilder")), chatgpt=Kann(bid(95, kat="Bilder"), "bilder"))
    co.ask("Male", "empfehlung")
    assert "ChatGPT" in plan(ev)["grund"] and "DeepSeek" not in plan(ev)["grund"]


def test_nobody_can_see():
    co, ev = setup(deepseek=Fake(bid()))
    co.ask("Was ist das?", "sparsam", [Anhang("f.png", pfad="x.png")])
    assert "Bilder ansehen" in plan(ev)["grund"] and ends(ev)["deepseek"]["fehler"] is None


@pytest.mark.parametrize("ki", ["claude", "chatgpt"])
def test_sdks_send_the_picture(server, ki, tmp_path):  # noqa: F811
    url, seen = server
    foto = einlesen("f.png", demo_png(), tmp_path)
    p = ClaudeProvider(CFG[ki], "test") if ki == "claude" else OpenAIStyleProvider(CFG[ki], "test")
    p.client = p.client.with_options(base_url=url)
    assert "".join(p.answer("s", [], "p", [], sehen=[foto.pfad])) == "Hallo"
    assert base64.b64encode(demo_png()).decode() in str(seen[-1][2]["messages"][-1]["content"][0])


def test_window_interface(monkeypatch):
    import app
    a = app.Api(demo=True)
    b = lambda d: base64.b64encode(d).decode()
    r = a.anhaengen("a.txt", b(b"Hallo"))
    assert r["name"] == "a.txt" and "fehler" in a.anhaengen("b.exe", b(b"MZ\0\0")) and "fehler" in a.anhaengen("c", "§§")
    a.entfernen(r["id"])
    for _ in range(app.MAX_ANHAENGE):
        a.anhaengen("f.png", b(demo_png()))
    assert "höchstens" in a.anhaengen("a.txt", b(b"x"))["fehler"]
    ordner = a._tmp.name
    a.neu()
    import os
    assert not a._anhaenge and not os.path.exists(ordner)
    assert als_prompt("F", []) == "F"
