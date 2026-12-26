"""Export des événements bruts : format, niveaux, choix de la personne, vitesse."""

import json
import random
import re
import sys
import time
import tracemalloc
from datetime import date, datetime, timedelta
from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "agent")]

from workprint_agent.clicks import CONTROL_TYPES  # noqa: E402
from workprint_server import events as E  # noqa: E402
from workprint_server.app import create_app  # noqa: E402
from workprint_server.config import Audit, audit_days  # noqa: E402
from workprint_server.db import Database  # noqa: E402
from workprint_server.demo import PROFILS, seed  # noqa: E402

KEY = "cle-de-test-evenements-0123456789"
SCHEMA = json.loads((ROOT / "docs" / "recording-v1.schema.json").read_text(encoding="utf-8"))
D1, D2, D3 = date(2026, 6, 1), date(2026, 6, 2), date(2026, 6, 3)
NOW = datetime(2026, 6, 3, 18)
FILE = "/export-evenements.json"


def ts(d: date, h: int, m: int = 0, s: float = 0) -> float:
    return datetime.combine(d, datetime.min.time()).timestamp() + h * 3600 + m * 60 + s


# -- le schéma JSON du format, sans dépendance de plus : les seuls mots-clés que recording-v1 utilise -------

TYPES = {"object": dict, "array": list, "string": str}
NOTES = {"$schema", "$defs", "title", "description"}


def refused(v, rule, at="") -> str:
    """Première règle du schéma que `v` ne respecte pas, ou une chaîne vide."""
    if isinstance(rule, bool):
        return "" if rule else at + " : interdit"
    for word, x in rule.items():
        if word in NOTES or word in ("then", "else"):
            continue
        ok, sub = True, ""
        if word == "$ref":
            sub = refused(v, SCHEMA["$defs"][x.removeprefix("#/$defs/")], at)
        elif word == "type":
            number = type(v) is int or (x == "number" and type(v) is float)
            ok = number if x in ("integer", "number") else isinstance(v, TYPES[x])
        elif word in ("const", "enum"):
            ok = v in (x if word == "enum" else [x])
        elif word == "pattern":
            ok = not isinstance(v, str) or re.search(x, v) is not None
        elif word in ("minLength", "maxLength"):
            ok = not isinstance(v, str) or (len(v) >= x if word == "minLength" else len(v) <= x)
        elif word == "minimum":
            ok = isinstance(v, str) or v >= x
        elif word == "exclusiveMaximum":
            ok = v < x
        elif word == "required":
            ok = not isinstance(v, dict) or all(k in v for k in x)
        elif word == "properties":
            hits = (refused(v[k], r, f"{at}.{k}") for k, r in x.items() if isinstance(v, dict) and k in v)
            sub = next(filter(None, hits), "")
        elif word == "additionalProperties":
            ok = x or set(v) <= set(rule["properties"])
        elif word == "items":
            sub = next(filter(None, (refused(i, x, f"{at}[{n}]") for n, i in enumerate(v))), "")
        elif word == "allOf":
            sub = next(filter(None, (refused(v, r, at) for r in x)), "")
        elif word == "anyOf":
            ok = any(not refused(v, r, at) for r in x)
        elif word == "oneOf":
            ok = sum(not refused(v, r, at) for r in x) == 1
        elif word == "not":
            ok = bool(refused(v, x, at))
        elif word == "if":
            sub = refused(v, rule.get("else" if refused(v, x, at) else "then", True), at)
        else:
            raise AssertionError("mot-clé de schéma inconnu : " + word)
        if sub or not ok:
            return sub or f"{at} : {word}"
    return ""


def test_the_schema_check_really_refuses():
    good = {"format": "taskmining.recording", "format_version": 1, "id": "r-0123abcd", "person": "p-0123abcd",
            "recorder": {"name": "Workprint", "version": "2.0.0"}, "level": "detailed", "time_zone": "UTC+02:00",
            "start": 1780300000, "end": 1780400000,
            "events": [{"id": "e1", "type": "copy", "start": 1780300000.5, "app": "excel.exe"}]}  # fmt: skip
    assert refused(good, SCHEMA) == ""
    event = good["events"][0]
    for bad in (
        {**good, "person": "Alex"},
        {**good, "text": "x"},
        {**good, "start": 1780300000000},
        {**good, "time_zone": "Paris"},
        {k: v for k, v in good.items() if k != "level"},
        {**good, "events": [{**event, "text": "bonjour"}]},
        {**good, "events": [{**event, "app": "EXCEL.EXE"}]},
        {**good, "level": "essential", "events": [{**event, "control": {"type": "edit"}}]},
        {**good, "events": [{**event, "control": {"type": "list_item", "name": "Alex"}}]},
        {**good, "events": [{**event, "type": "focus", "end": 1780300001, "title": "à alex@exemple.fr"}]},
        {**good, "events": [{**event, "type": "focus", "end": 1780300001, "url": "https://a.example/x"}]},
    ):
        assert refused(bad, SCHEMA), bad


# -- un audit de trois jours ---------------------------------------------------------------------------------


def day_events(d: date) -> list[dict]:
    t = ts(d, 9)
    return [
        {"type": "session", "ts": t, "kind": "start"},
        {"type": "focus", "start": t + 1.23456, "end": t + 20, "app": "OUTLOOK.EXE", "app_name": "Outlook",
         "title": "Relance du %s - Outlook" % d.isoformat()},
        {"type": "copy", "ts": t + 10, "app": "OUTLOOK.EXE", "text": "secret copié"},
        {"type": "focus", "start": t + 20, "end": t + 60, "app": "excel.exe", "app_name": "Microsoft Excel",
         "title": "Suivi.xlsx - Excel", "doc_ext": "xlsx"},
        {"type": "paste", "ts": t + 25, "app": "excel.exe"},
        {"type": "typing", "start": t + 30, "end": t + 40, "app": "excel.exe", "keys": 8, "deletes": 2,
         "text": "secret tapé"},
        {"type": "click", "ts": t + 45, "app": "excel.exe", "control": "Bouton", "name": "Valider",
         "automation_id": "btnOk"},
        {"type": "focus", "start": t + 60, "end": t + 90, "app": "chrome.exe", "app_name": "Google Chrome",
         "title": "Commandes - Portail", "url": "https://portail.example/commandes/12?jeton=abc"},
        {"type": "net", "start": t + 61, "end": t + 90, "app": "chrome.exe", "host": "portail.example", "port": 443},
        {"type": "idle", "start": t + 100, "end": t + 400},
        {"type": "session", "ts": t + 500, "kind": "lock"},
    ]  # fmt: skip


def audit_db(tmp_path, level="detailed", days=(D1, D2, D3), **extra) -> Database:
    db = Database(tmp_path / "w.sqlite")
    db.set_settings(status="running", start=D1.isoformat(), duration="10d", level=level, **extra)
    for d in days:
        counts = db.record(day_events(d))
        assert counts["rejected"] == counts["dropped"] == 0
    return db


def login(db: Database, now=NOW) -> TestClient:
    c = TestClient(create_app(db, KEY, now=now), base_url="http://127.0.0.1:8765")
    assert c.get("/ouvrir?k=" + KEY, follow_redirects=False).status_code == 303
    return c


def form(html: str) -> list[tuple[str, str]]:
    """Ce que le navigateur enverrait : les champs cachés et les cases cochées."""
    found = re.findall(r'<input type="(hidden|checkbox)" name="([^"]+)" value="([^"]*)"( checked)?>', html)
    return [(name, unescape(value)) for kind, name, value, on in found if kind == "hidden" or on]


def save(c: TestClient, without=()) -> dict:
    """Ouvre la page, décoche `without`, enregistre le fichier et le vérifie."""
    r = c.get(FILE, params=[x for x in form(c.get("/evenements").text) if x[1] not in without])
    assert r.status_code == 200, r.text[:500]
    assert r.headers["content-disposition"] == 'attachment; filename="workprint-2026-06.recording.json"'
    data = r.json()
    assert refused(data, SCHEMA) == ""
    starts = [ev["start"] for ev in data["events"]]
    assert starts == sorted(starts)
    assert [ev["id"] for ev in data["events"]] == ["e%d" % (i + 1) for i in range(len(starts))]
    assert all(data["start"] <= ev["start"] <= ev.get("end", ev["start"]) <= data["end"] for ev in data["events"])
    return data


def of_type(data: dict, kind: str) -> list[dict]:
    return [ev for ev in data["events"] if ev["type"] == kind]


# -- le fichier ------------------------------------------------------------------------------------------------


def test_file_says_how_it_was_made_and_keeps_exact_times(tmp_path):
    db = audit_db(tmp_path, excluded=[{"key": "whatsapp.exe"}, {"key": "banque"}])
    data = save(login(db))
    assert data["format"] == "taskmining.recording" and data["format_version"] == 1
    assert data["recorder"] == {"name": "Workprint", "version": "2.0.0"}
    assert data["level"] == "detailed" and data["excluded"] == {"apps": 1, "sites": 1}
    assert {"iban", "card", "fr_nir", "email", "long_number", "path"} <= set(data["masked"])
    assert "gaps" not in data  # Workprint ne garde pas les pauses : absent veut dire « pas connu »
    assert data["start"] == ts(D1, 0) and ts(D3, 17, 59) < data["end"] <= NOW.timestamp()
    t = ts(D1, 9)
    first = data["events"][:11]
    assert [ev["type"] for ev in first] == [
        "session", "focus", "copy", "focus", "paste", "typing", "click", "focus", "site", "idle", "session",
    ]  # fmt: skip
    assert first[1] == {
        "id": "e2", "type": "focus", "start": round(t + 1.23456, 3), "end": t + 20, "app": "outlook.exe",
        "app_name": "Outlook", "title": "Relance du 2026-06-01 - Outlook",
    }  # fmt: skip
    assert first[3]["doc_ext"] == "xlsx"
    assert first[5] == {"id": "e6", "type": "typing", "start": t + 30, "end": t + 40, "app": "excel.exe",
                        "keys": 8, "deletes": 2}  # fmt: skip
    assert first[6]["control"] == {"type": "button", "name": "Valider", "automation_id": "btnOk"}
    assert first[8] == {"id": "e9", "type": "site", "start": t + 61, "end": t + 90, "app": "chrome.exe",
                        "host": "portail.example", "source": "connection"}  # fmt: skip
    assert first[0]["kind"] == "start" and first[10]["kind"] == "lock"


def test_labels_are_drawn_at_random_for_each_file(tmp_path):
    c = login(audit_db(tmp_path))
    a, b = save(c), save(c)
    assert a["id"] != b["id"] and a["person"] != b["person"] and a["events"] == b["events"]


@pytest.mark.parametrize("profil", sorted(PROFILS))
def test_every_demo_profile_gives_a_valid_file(tmp_path, profil):
    db = Database(tmp_path / "w.sqlite")
    p = seed(db, profil=profil)
    c = login(db, now=datetime(2026, 12, 20, 10))  # le moment figé du profil l'emporte
    page = c.get("/evenements").text
    data = c.get(FILE, params=form(page)).json()
    assert refused({**data, "events": data["events"][:300]}, SCHEMA) == ""
    assert data["level"] == p.level and data["events"]
    # tous les relevés, sauf ceux des 10 dernières secondes, que la page n'a peut-être pas montrés
    done = (min(p.now, datetime(2026, 12, 20, 10)) - timedelta(seconds=10)).timestamp()
    noted = 0
    for table in ("focus.t1", "idle.t1", "sessions.ts", "copies.ts", "pastes.ts", "typing.t1", "clicks.ts", "net.t1"):
        name, end = table.split(".")
        noted += db.query(f"SELECT COUNT(*) AS n FROM {name} WHERE {end} <= ?", (done,))[0]["n"]
    assert len(data["events"]) == noted


# -- niveaux ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("level", ["essential", "detailed", "complete"])
def test_only_what_the_current_level_allows_even_if_the_base_holds_more(tmp_path, level):
    db = audit_db(tmp_path, "complete")
    db.set_settings(level=level)  # niveau baissé en gardant ce qui avait été noté
    c = login(db)
    data = save(c)
    raw, page = json.dumps(data), c.get("/evenements").text
    assert data["level"] == level
    for text, need in (("Relance du", 1), ("Suivi.xlsx", 1), ("Valider", 1), ("portail.example", 1), ("commandes", 2)):
        there = ["essential", "detailed", "complete"].index(level) >= need
        assert (text in raw) is there, text
        assert (text in page) is there, text
    kinds = {ev["type"] for ev in data["events"]}
    assert ({"click", "site"} <= kinds) is (level != "essential")
    if level == "complete":
        assert {ev.get("url") for ev in of_type(data, "focus")} == {None, "https://portail.example/commandes/12"}
    for text in ("secret", "jeton"):  # texte copié ou tapé, paramètres d'une adresse : à aucun niveau
        assert text not in raw and text not in page


# -- ce que la personne voit et choisit ----------------------------------------------------------------------------


def test_the_page_shows_every_text_the_file_holds(tmp_path):
    db = audit_db(tmp_path, "complete")
    evil = "<script>alert(1)</script> & \"Alex\" & 'co'"
    db.record(
        [{"type": "focus", "start": ts(D3, 11), "end": ts(D3, 12), "app": "x.exe", "app_name": "X", "title": evil}]
    )
    c = login(db)
    page, data = c.get("/evenements").text, save(c)
    assert evil not in page
    seen = {unescape(x) for x in re.findall(r"<li><span>(.*?)</span>", page)}
    for ev in data["events"]:
        for field in ("title", "url", "host"):
            assert field not in ev or ev[field] in seen, ev
        if "app" in ev:
            assert any(ev["app"] in x and ev.get("app_name", "") in x for x in seen), ev
        for value in list(ev.get("control", {}).values())[1:]:
            assert any(value in x for x in seen), ev
    assert "<mark>34 événements</mark>" in page


def test_a_day_or_a_program_can_be_left_out(tmp_path):
    c = login(audit_db(tmp_path))
    data = save(c, without=("2026-06-01", "outlook.exe"))
    assert data["start"] == ts(D2, 0)
    assert min(ev["start"] for ev in data["events"]) >= ts(D2, 0)
    assert not [ev for ev in data["events"] if ev.get("app") == "outlook.exe"]
    assert "Outlook" not in json.dumps(data)
    assert data["excluded"] == {"apps": 1, "sites": 0}  # combien, jamais lesquels
    # un jour retiré au milieu : rien de ce jour-là
    data = save(c, without=("2026-06-02",))
    assert {datetime.fromtimestamp(ev["start"]).date() for ev in data["events"]} == {D1, D3}
    # l'aperçu suit le choix, et garde les cases décochées pour pouvoir les recocher
    q = [x for x in form(c.get("/evenements").text) if x[1] != "outlook.exe"]
    page = c.get("/evenements", params=q).text
    assert "Relance du" not in page and 'value="outlook.exe">' in page and 'value="excel.exe" checked>' in page
    assert "<h2>Jours <small>3</small></h2>" in page  # la liste défile : son nombre reste visible


def test_a_left_out_day_says_nothing_through_its_neighbours(tmp_path):
    db = audit_db(tmp_path, days=())
    db.record([{"type": "focus", "start": ts(D1, 23, 50), "end": ts(D2, 0, 40), "app": "excel.exe"},
               {"type": "typing", "start": ts(D2, 10), "end": ts(D2, 10, 1), "app": "excel.exe", "keys": 5}])  # fmt: skip
    c = login(db)
    assert of_type(save(c), "focus")[0]["end"] == ts(D2, 0, 40)
    data = save(c, without=("2026-06-02",))  # on ne doit pas voir qu'il a travaillé après minuit
    assert data["end"] == ts(D2, 0) and data["events"][0]["end"] == ts(D2, 0) and len(data["events"]) == 1


def test_what_is_noted_after_the_page_was_opened_stays_out(tmp_path):
    db = audit_db(tmp_path)
    q = form(login(db).get("/evenements").text)
    late = ts(D3, 18, 1)
    db.record([{"type": "focus", "start": late, "end": late + 60, "app": "excel.exe", "title": "Pas encore vu"},
               {"type": "focus", "start": late + 60, "end": late + 90, "app": "nouveau.exe", "title": "Non plus"}])  # fmt: skip
    r = login(db, now=NOW + timedelta(minutes=10)).get(FILE, params=q)
    assert r.status_code == 200 and "vu" not in r.text and "plus" not in r.text and "nouveau" not in r.text
    assert r.json()["excluded"]["apps"] == 0


def test_the_file_is_only_saved_from_the_page(tmp_path):
    c = login(audit_db(tmp_path))
    r = c.get(FILE, follow_redirects=False)  # sans choix : la page d'abord
    assert r.status_code == 303 and r.headers["location"] == "/evenements"
    vu = form(c.get("/evenements").text)[0]
    assert vu[0] == "vu"
    # aucun jour coché : rien à enregistrer, et la page le dit
    r = c.get(FILE, params=[vu, ("logiciel", "excel.exe")])
    assert r.url.path == "/evenements" and "Coche au moins un jour" in r.text and FILE + '" disabled' in r.text
    r = c.get(FILE, params=[vu, ("jour", "0001-01-01"), ("jour", "9999-12-31")])
    assert r.status_code == 200 and "Coche au moins un jour" in r.text
    # une valeur illisible est refusée : ce qu'on voulait retirer ne doit jamais rester par erreur
    for bad in ([vu, ("jour", "hier")], [("vu", "nan"), ("jour", "2026-06-01")], [("vu", "x")]):
        assert c.get(FILE, params=bad).status_code == 400, bad
        assert c.get("/evenements", params=bad).status_code == 400, bad


def test_the_whole_file_can_be_read_before_it_is_saved(tmp_path):
    c = login(audit_db(tmp_path))
    q = form(c.get("/evenements").text)
    r = c.get(FILE, params=[*q, ("voir", "1")])
    assert r.headers["content-type"].startswith("text/plain") and "content-disposition" not in r.headers
    assert json.loads(r.text)["events"] == c.get(FILE, params=q).json()["events"]


def test_events_need_the_local_key_and_a_started_audit(tmp_path):
    db = audit_db(tmp_path)
    c = TestClient(create_app(db, KEY, now=NOW), base_url="http://127.0.0.1:8765")
    for path in ("/evenements", FILE, FILE + "?vu=1780500000&jour=2026-06-01"):
        assert c.get(path, follow_redirects=False).status_code == 401
    db.set_settings(status="setup")
    for path in ("/evenements", FILE + "?vu=1780500000&jour=2026-06-01"):
        r = login(db).get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/demarrage"


def test_what_was_excluded_without_erasing_stays_out(tmp_path):
    db = audit_db(tmp_path, "complete")
    db.set_settings(excluded=[{"key": "outlook.exe"}, {"key": "portail"}], level="essential")
    db.record([{"type": "copy", "ts": ts(D3, 9, 1, 15), "app": "chrome.exe"},
               {"type": "paste", "ts": ts(D3, 11), "app": "chrome.exe"}])  # fmt: skip
    with db.conn() as c:  # noté sur le site avant l'exclusion
        c.execute("INSERT INTO copies (ts, app) VALUES (?, 'chrome.exe')", (ts(D2, 9, 1, 15),))
    data = save(login(db))
    assert {ev["app"] for ev in data["events"] if "app" in ev} == {"excel.exe", "chrome.exe"}
    assert [ev["start"] for ev in data["events"] if ev.get("app") == "chrome.exe"] == [ts(D3, 11)]
    assert data["excluded"] == {"apps": 1, "sites": 1}


def test_an_excluded_site_left_open_past_midnight_stays_out(tmp_path):
    db = audit_db(tmp_path, days=())
    db.record([{"type": "focus", "start": ts(D1, 23, 50), "end": ts(D2, 0, 40), "app": "chrome.exe", "title": "Portail"},
               {"type": "copy", "ts": ts(D2, 0, 10), "app": "chrome.exe"},
               {"type": "copy", "ts": ts(D2, 10), "app": "chrome.exe"}])  # fmt: skip
    db.set_settings(excluded=[{"key": "portail"}])
    c = login(db)
    assert "<mark>1 événement</mark>" in c.get("/evenements").text
    assert [ev["start"] for ev in save(c)["events"]] == [ts(D2, 10)]


def test_an_excluded_site_just_left_stays_out(tmp_path):
    db = audit_db(tmp_path)
    t = NOW.timestamp()  # la fenêtre a fini trop tard pour être montrée, pas la copie faite dedans
    db.record([{"type": "focus", "start": t - 60, "end": t - 5, "app": "chrome.exe", "title": "Portail"},
               {"type": "copy", "ts": t - 30, "app": "chrome.exe"}])  # fmt: skip
    db.set_settings(excluded=[{"key": "portail"}])
    assert not [ev for ev in save(login(db))["events"] if ev["start"] >= t - 60]


# -- champ utilisé -----------------------------------------------------------------------------------------------------


def field_columns(db: Database, present: bool):
    """Avec ou sans les colonnes du champ, quelle que soit la version de la base."""
    with db.conn() as c:
        for table in ("typing", "pastes"):
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for col in ("control", "name", "automation_id", "parent"):
                if (col in have) != present:
                    c.execute(
                        f"ALTER TABLE {table} ADD COLUMN {col} TEXT" if present else f"ALTER TABLE {table} DROP {col}"
                    )


def test_fields_are_absent_when_the_base_has_no_column_for_them(tmp_path):
    db = audit_db(tmp_path)
    field_columns(db, present=False)
    data = save(login(db))
    assert not [ev for ev in data["events"] if "control" in ev and ev["type"] != "click"]


def test_fields_are_included_when_the_base_has_them(tmp_path):
    db = audit_db(tmp_path)
    field_columns(db, present=True)
    with db.conn() as c:
        c.execute("UPDATE typing SET control='Champ', name='Référence', automation_id='txtRef', parent='frmCommande'")
        c.execute("UPDATE pastes SET control='Cellule / ligne', name='Alex', automation_id='', parent='Fiche de Alex'")
    client = login(db)
    data = save(client)
    field = {"type": "edit", "name": "Référence", "automation_id": "txtRef", "parent": "frmCommande"}
    assert [ev["control"] for ev in of_type(data, "typing")] == [field] * 3
    assert [ev["control"] for ev in of_type(data, "paste")] == [{"type": "data_item"}] * 3  # le nom est du contenu
    assert "control" not in of_type(data, "copy")[0]
    assert "Champ · Référence · txtRef · frmCommande" in client.get("/evenements").text
    db.set_settings(level="essential")
    assert not [ev for ev in save(client)["events"] if "control" in ev]


# -- textes que le format refuse -----------------------------------------------------------------------------------


def test_every_control_type_of_the_agent_has_a_stable_name():
    known = set(SCHEMA["$defs"]["control"]["properties"]["type"]["enum"])
    assert set(CONTROL_TYPES.values()) == set(E.CONTROLS) and set(E.CONTROLS.values()) <= known
    assert E.control("Autre", "x", "", "", "a.exe") == {"type": "other"}
    assert E.control("", "x", "id", "", "a.exe") is None  # rien n'a pu être lu


@pytest.mark.parametrize(
    ("kind", "name", "app", "kept"),
    [
        ("Bouton", "Valider", "divalto.exe", "Valider"),
        ("Onglet", "Adresses", "divalto.exe", "Adresses"),
        ("Onglet", "Compte de Alex", "chrome.exe", None),  # titre de la page
        ("Onglet", "Feuille Alex", "excel.exe", None),  # nom de la feuille
        ("Lien", "Alex", "divalto.exe", None),
        ("Bouton", "Ouvrir devis.pdf (lecture seule)", "divalto.exe", None),
        ("Bouton", "Écrire à alex@exemple.fr", "divalto.exe", None),
        ("Bouton", "Payer [CARTE]", "divalto.exe", None),
        ("Bouton", "Appeler 04 03 55 50 123", "divalto.exe", None),
    ],
)
def test_names_that_look_like_content_are_left_out(kind, name, app, kept):
    assert E.control(kind, name, "", "", app).get("name") == kept


@pytest.mark.parametrize(
    ("text", "cleaned"),
    [
        ("Devis 2026-0412.pdf - Lecteur", "Devis 2026-0412.pdf - Lecteur"),
        ("Écrire à alex@exemple.fr - Outlook", "Écrire à [E-MAIL] - Outlook"),
        ("Écrire à alex%40exemple.fr", "Écrire à [E-MAIL]"),
        (r"C:\Users\Alex\Bureau\bilan.docx - Word", "[DOSSIER]bilan.docx - Word"),
        ("Dossier 123 456 789", "Dossier [NUMÉRO]"),
        ("Microsoft\u200b Edge\n", "Microsoft Edge"),
        (" \u200b ", ""),
    ],
)
def test_titles_are_cleaned(text, cleaned):
    assert E.clean(text, 300) == cleaned


@pytest.mark.parametrize(
    ("url", "cleaned"),
    [
        ("https://a.example/clients/12/modifier", "https://a.example/clients/12/modifier"),
        ("https://alex:x@A.example:8443/a", "https://a.example:8443/a"),
        ("https://a.example/m/alex@b.example/boite", "https://a.example/m/[CODE]/boite"),
        ("https://a.example/x;jsessionid=1A/y", "https://a.example/x/y"),
        ("https://a.example/n/046%2D454%2D286", "https://a.example/n/[CODE]"),
        ("https://a.example/n/046/454/286", "https://a.example/n/[NUMÉRO]"),
        ("https://a.example/r/3f2b8c1e-9d4a-4b7c-8e21-5a6f7b8c9d0e", "https://a.example/r/[CODE]"),
        ("https://a.example/r/deadbeef-cafe-babe-face-feedfacecafe", "https://a.example/r/[CODE]"),
        ("https://a.example/Fiche%20de%20Alex", "https://a.example/[CODE]"),
        ("http://192.168.1.20/app", "http://192.168.1.20/app"),
        ("http://pc-de-alex/x", ""),
        ("http://pc-de-alex.local/x", ""),
        ("file:///C:/x.html", ""),
        ("http://[x", ""),
        ("", ""),
    ],
)
def test_page_addresses_are_cleaned(url, cleaned):
    assert E.clean_url(url) == cleaned


def test_cleaned_text_is_always_accepted_by_the_format():
    rnd = random.Random(1)
    parts = ["a", "Z", "9", "12", "@", ".", "/", "\\", "C:\\", "/home/", " ", "-", "%40", "%2D", "%", "é", "\u200b",
             "\n", "\ud83d", "[", "]", "deadbeef", "https://", "x.fr", ";", ":", "°", "_"]  # fmt: skip
    rules = SCHEMA["$defs"]
    for _ in range(4000):
        text = "".join(rnd.choices(parts, k=rnd.randint(1, 30)))
        title, url = E.clean(text, 300), E.clean_url("https://a.example/" + text)
        assert not title or not refused(title, rules["clean"]), ascii(text)
        assert not url or not refused(url, rules["url"]), ascii(text)
        assert not refused(E.program(text), rules["app"]), ascii(text)
        assert not refused(E.control("Bouton", text, text, text, "a.exe"), rules["control"]), ascii(text)


@pytest.mark.parametrize(
    "part", ["a", "a@", "C:\\", "\\", "/home/", "1,,", "12345678 x", "%4\u200b0", "a%40b.", "a-", "a."]
)
def test_a_very_long_text_does_not_slow_the_file(part):
    t0 = time.perf_counter()
    E.clean(part * 20_000, 300)
    E.clean_url("https://a.example/" + part * 20_000)
    assert time.perf_counter() - t0 < 1  # moins de 20 ms chacun sur un PC de bureau


def test_odd_rows_never_spoil_the_file(tmp_path):
    db = audit_db(tmp_path, "complete", days=(D1,))
    t = ts(D1, 14)
    with db.conn() as c:
        typed = "INSERT INTO typing (t0, t1, app, keys, deletes) VALUES (?,?,?,?,?)"
        c.execute(typed, (t, t - 5, "excel.exe", 5, 1))  # horloge du PC reculée
        c.execute("INSERT INTO idle VALUES (?,?,0)", (t, t - 5))
        c.execute(typed, (t + 1, t + 2, "inconnu", 0, 3))
        c.execute(
            "INSERT INTO focus VALUES (?,?,1,'','Écrire à alex@exemple.fr','','123','http://pc-de-alex/')", (t, t + 1)
        )
        c.executemany(
            "INSERT INTO net VALUES (?,?,'excel.exe',?,443,1,?)",
            [(t, t + 1, "pc-de-alex", 1), (t, t + 1, "imprimante.exemple.fr", 1), (t, t + 1, "192.168.1.20", 1)],
        )
    data = save(login(db))
    assert "alex" not in json.dumps(data)
    late = [ev for ev in data["events"] if ev["start"] >= t]
    assert [{k: v for k, v in ev.items() if k not in ("id", "start", "end")} for ev in late] == [
        {"type": "focus", "app": "unknown", "app_name": "Écrire à [E-MAIL]"},
        {"type": "site", "app": "excel.exe", "host": "192.168.1.20", "source": "connection"},
        {"type": "typing", "app": "unknown"},
    ]


# -- fuseau horaire ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after", "place", "zone"),
    [
        (120, 120, "Europe/Paris", "UTC+02:00"),  # l'heure n'a pas changé : le décalage est exact
        (-360, -360, "", "UTC-06:00"),
        (-210, -210, "", "UTC-03:30"),
        (0, 0, "", "UTC+00:00"),
        (120, 60, "Europe/Paris", "Europe/Paris"),
        (120, 60, "", "UTC+02:00"),  # lieu inconnu : le décalage du début
    ],
)
def test_time_zone(monkeypatch, before, after, place, zone):
    change = ts(D2, 3)
    monkeypatch.setattr(E, "_offset", lambda t: before if t < change else after)
    monkeypatch.setattr(E, "_place", lambda: place)
    assert E.time_zone([(ts(D1, 0), ts(D2, 0)), (ts(D3, 0), ts(D3, 12))]) == zone
    assert re.search(SCHEMA["properties"]["time_zone"]["pattern"], zone)


def test_the_offset_is_the_one_of_this_pc():
    t = ts(D1, 12)
    assert E._offset(t) * 60 == datetime.fromtimestamp(t).astimezone().utcoffset().total_seconds()


@pytest.mark.skipif(sys.platform != "win32", reason="bibliothèque ICU de Windows")
def test_windows_gives_the_name_of_the_place():
    assert re.fullmatch(r"[A-Za-z_]+(/[A-Za-z0-9_+-]+)*", E._windows_zone())


# -- vitesse sur un long audit --------------------------------------------------------------------------------------------


def test_six_months_are_written_quickly_without_filling_the_memory(tmp_path):
    rnd = random.Random(1)
    days = audit_days(date(2026, 1, 5), "6m")
    db = Database(tmp_path / "w.sqlite")
    db.set_settings(status="running", level="detailed", duration="6m", start="2026-01-05")
    cols = {"focus": "t0, t1, dur, app, app_name, title", "copies": "ts, app", "pastes": "ts, app",
            "typing": "t0, t1, app, keys, deletes", "clicks": "ts, app, control, name, automation_id"}  # fmt: skip
    rows: dict[str, list] = {table: [] for table in cols}
    for d in days:
        t = ts(d, 8)
        for i in range(400):
            app = rnd.choice(("outlook.exe", "excel.exe", "chrome.exe"))
            rows["focus"].append((t, t + 80, 80, app, app[:-4], "Dossier %d - %s" % (rnd.randint(1, 5000), app)))
            rows["copies" if i % 2 else "pastes"].append((t + 10, app))
            rows["typing"].append((t + 20, t + 40, app, 50, 1))
            rows["clicks"].append((t + 50, app, "Bouton", "Valider", "btnOk"))
            t += 85
    with db.conn() as c:
        for table, values in rows.items():
            marks = ",".join("?" * len(values[0]))
            c.executemany(f"INSERT INTO {table} ({cols[table]}) VALUES ({marks})", values)
    n = sum(map(len, rows.values()))
    assert n >= 200_000
    audit = Audit.load(db.settings(), datetime.combine(days[-1] + timedelta(1), datetime.min.time()))
    choice = E.Choice(audit.now.timestamp(), frozenset(days), frozenset(("outlook.exe", "excel.exe", "chrome.exe")))
    t0 = time.perf_counter()
    assert sum(chunk.count(b"\n{") for chunk in E.recording(db, audit, choice)) == n
    assert time.perf_counter() - t0 < 15  # environ 2 s sur un PC de bureau
    tracemalloc.start()
    try:
        part = E.recording(db, audit, choice)
        size = sum(len(next(part)) for _ in range(40))
        assert tracemalloc.get_traced_memory()[1] < size  # plus d'écrit que de mémoire prise
    finally:
        tracemalloc.stop()
        part.close()


def test_everything_can_be_erased_while_a_download_is_paused(tmp_path):
    db = audit_db(tmp_path, days=())
    db.record([{"type": "focus", "start": ts(d, 8) + 60 * i, "end": ts(d, 8) + 60 * i + 50, "app": "excel.exe",
                "title": "Fiche confidentielle"} for d in (D1, D2, D3) for i in range(400)])  # fmt: skip
    audit = Audit.load(db.settings(), NOW)
    part = E.recording(db, audit, E.Choice(NOW.timestamp(), frozenset((D1, D2, D3)), frozenset(("excel.exe",))))
    start = next(part)
    db.erase_all()  # le navigateur n'a pas encore demandé la suite
    left = b"".join(f.read_bytes() for f in tmp_path.glob("w.sqlite*"))
    assert b"confidentielle" not in left
    data = json.loads(start + b"".join(part))
    assert refused(data, SCHEMA) == "" and 0 < len(data["events"]) < 1200  # ce qui est effacé ne sort plus
