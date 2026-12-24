import sqlite3

import pytest

from kollektiv import profil
from kollektiv.speicher import Store


@pytest.fixture
def api(tmp_path, monkeypatch):
    import app
    (tmp_path / "projekt").mkdir()
    for d in ("ui", "gemeinschaft"):
        (tmp_path / "projekt" / d).mkdir()
    (tmp_path / "projekt" / "modelle.json").write_bytes((app.BASE / "modelle.json").read_bytes())
    monkeypatch.setattr(app, "BASE", tmp_path / "projekt")
    monkeypatch.setattr(profil, "ORDNER", tmp_path / "ich")
    monkeypatch.setattr(app.keyring, "get_password", lambda *a: None)
    return app.Api()


def test_old_data_moves_out_of_the_project(tmp_path):
    alt, neu = tmp_path / "daten", tmp_path / "ich"
    alt.mkdir()
    (alt / "erfahrung.db").write_bytes(b"x")
    assert profil.open_folder(alt, neu) == (neu, "")
    assert not alt.exists() and (neu / "erfahrung.db").read_bytes() == b"x"
    assert (neu / ".gitignore").read_text() == "*\n"
    alt.mkdir()
    (alt / "erfahrung.db").write_bytes(b"alt")
    assert "ältere persönliche Daten" in profil.open_folder(alt, neu)[1]
    assert (neu / "erfahrung.db").read_bytes() == b"x"


def test_data_in_use_stays_complete(tmp_path):
    alt, neu = tmp_path / "daten", tmp_path / "ich"
    alt.mkdir()
    db = sqlite3.connect(alt / "erfahrung.db")
    db.execute("CREATE TABLE t (x)")
    ordner, hinweis = profil.open_folder(alt, neu)
    db.close()
    assert ordner == alt and "neu" in hinweis and (alt / "erfahrung.db").exists() and not neu.exists()


@pytest.mark.parametrize("text,was", [
    ("Meine IBAN ist DE89 3704 0044 0532 0130 00", "IBAN"), ("Karte 4111 1111 1111 1111", "Kartennummer"),
    ("schreib an max@beispiel.de", "E-Mail"), ("Ruf 0171 2345678 an", "Telefon"), ("+49 30 1234567", "Telefon"),
    ("Passwort: geheim123", "Passwort"), ("sk-abcdefghijklmnop1234", "schlüssel"),
    ("Ich wohne Musterstraße 12", "Anschrift"), ("geboren am 3. Mai 1990", "Geburtsdatum")])
def test_recognises_personal_data(text, was):
    assert any(was in f for f in profil.sensitive(text))


@pytest.mark.parametrize("text", [
    "Was ist die Hauptstadt von Peru?", "Python 3.15.3 vom 8. Dezember 2026", "Wie sichere ich mein Passwort?",
    "Rechne 1234567890123 mal 2", "Welche Bücher erschienen 2019 - 2024?", "Der Weg 2 ist besser", "10.1000/182 und 01.02.2024"])
def test_ordinary_questions_pass(text):
    assert profil.sensitive(text) == []


def test_warns_before_anything_is_sent(api):
    aufrufe = []
    api._run = lambda fn, *a: aufrufe.append(a) or {}
    assert "E-Mail" in api.fragen("Schreib an a@b.de", "team")["warnung"][0] and not aufrufe
    assert api.fragen("Schreib an a@b.de", "team", "normal", True, True) == {} and len(aufrufe) == 1
    api.profil_speichern("Test", False, False)
    assert api.fragen("Schreib an a@b.de", "team") == {}


def test_profile_is_private_by_default_and_lives_outside(api, tmp_path):
    p = api.status()["profil"]
    assert p["warnen"] and not p["teilen"] and p["ordner"] == str(tmp_path / "ich")
    assert "ausgeschaltet" in api.teilen()["fehler"]
    api.profil_speichern("  Anna \n B ", True, True)
    assert profil.load(tmp_path / "ich") == {"name": "Anna B", "warnen": True, "teilen": True}
    assert not (tmp_path / "projekt" / "daten").exists()


def test_refuses_to_save_into_project_or_git_folders(tmp_path):
    (tmp_path / "anderes" / ".git").mkdir(parents=True)
    (tmp_path / "p" / "tief").mkdir(parents=True)
    assert profil.in_project(tmp_path / "p" / "tief" / "a.png", tmp_path / "p")
    assert profil.in_project(tmp_path / "anderes" / "a.png", tmp_path / "p")
    assert not profil.in_project(tmp_path / "a.png", tmp_path / "p")


def test_personal_answers_are_not_reused_later():
    s = Store(":memory:")
    for text in ("Tomaten brauchen Sonne", "Frag Oma: oma@beispiel.de"):
        s.rate(s.add("claude", "Alltag", "haupt", "Tomaten pflanzen Garten", text, 80, 0, 1, ["Garten"]), 1)
    assert [r["antwort"] for r in s.helpful("Tomaten im Garten", ["Garten"])] == ["Tomaten brauchen Sonne"]


def test_key_pages_open_only_known_addresses(monkeypatch):
    import app
    auf = []
    monkeypatch.setattr(app.webbrowser, "open", auf.append)
    a = app.Api(demo=True)
    for ki in a._config:
        a.schluessel_holen(ki)
    assert len(auf) == 3 and all(u.startswith("https://platform.") for u in auf)
    with pytest.raises(KeyError):
        a.schluessel_holen("https://fremd.example")
