"""Noms à masquer : reconnaissance, écriture, rappel sur le déjà noté, secret de la liste."""

import logging
import random
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "agent")]

from workprint_server.app import create_app  # noqa: E402
from workprint_server.db import Database  # noqa: E402
from workprint_server.names import Names, doubts, parse_names  # noqa: E402

KEY = "cle-de-test-noms-0123456789abcdef"
POST = {"origin": "http://127.0.0.1:8765", "content-type": "application/json"}
T0 = datetime(2026, 6, 1, 9).timestamp()
NOW = datetime(2026, 6, 1, 15)


def make_db(tmp_path, level="complete", names=(), **extra) -> Database:
    db = Database(tmp_path / "w.sqlite")
    db.set_settings(**{"status": "running", "start": "2026-06-01", "duration": "10d", "level": level, **extra})
    if names:
        db.add_names(list(names))
    return db


def client(db, **kwargs) -> TestClient:
    c = TestClient(create_app(db, KEY, now=NOW, **kwargs), base_url="http://127.0.0.1:8765")
    assert c.get(f"/ouvrir?k={KEY}", follow_redirects=False).status_code == 303
    return c


def files(tmp_path) -> bytes:
    """Tout ce qui est sur le disque : la base et son journal."""
    return b"".join(f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())


# -- reconnaître un nom -------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "Jean-Marc Côté",
        "Côté, Jean-Marc",
        "COTE JEAN MARC",
        "cote_jean.marc",
        "Côté    Jean\u00a0Marc",
        "Jean\u2011Marc Co\u0302te\u0301",  # trait d'union insécable, accents décomposés
        "Co\u200bté Jean-Marc",  # caractère invisible au milieu
        "CôtéJeanMarc",
        "jeanmarccote",
        "Côté\tJean-Marc",  # deux cellules d'un tableau
    ],
)
@pytest.mark.parametrize("listed", ["Jean-Marc Côté", "Côté, Jean-Marc", "  cote   jean marc "])
def test_a_name_is_found_however_it_is_written(listed, text):
    assert Names([listed]).mask(f"Dossier {text}, 2024") == "Dossier [CLIENT], 2024"


@pytest.mark.parametrize(
    ("listed", "text", "expected"),
    [
        ("Martin", "Voyage en Martinique", "Voyage en Martinique"),
        ("Martin", "Saint-Martin, Martins, demartin", "Saint-[CLIENT], Martins, demartin"),
        ("Martin", "Martin2024.pdf - T1_MARTIN_v2.xlsx", "[CLIENT]2024.pdf - T1_[CLIENT]_v2.xlsx"),
        ("Martin", "FactureMartin.pdf, btnMartinOk, XMLMartin", "Facture[CLIENT].pdf, btn[CLIENT]Ok, XML[CLIENT]"),
        ("L'Heureux", "L’Heureux, LHeureux, L Heureux, l heureux", "[CLIENT], [CLIENT], [CLIENT], [CLIENT]"),
        ("Anne Roy", "Dossier d'Anne Roy", "Dossier d'[CLIENT]"),
        ("Lebon", "le bon de commande", "le bon de commande"),  # deux mots ordinaires ne font pas un nom
        ("De La Tour", "DELATOUR Paul", "[CLIENT] Paul"),  # collé, oui
        ("Jean Roy", "Dupont, Jean ; Roy, Paul", "Dupont, [CLIENT], Paul"),  # voisins : masqués par prudence
        ("Jean Roy", "Jean Tremblay et Paul Roy", "Jean Tremblay et Paul Roy"),
        ("Toitures Nordet inc.", "Toitures Nordet 2024 / TOITURES NORDET INC.", "[CLIENT] 2024 / [CLIENT]."),
        ("M.R. Bâtiment", "MR Batiment, M. R. Bâtiment, bâtiment", "[CLIENT], [CLIENT], bâtiment"),
        ("Mme Anne Roy", "Mme Roy, Anne", "Mme [CLIENT]"),
        ("9123-4567 Québec inc.", "9123-4567 Quebec Inc - bilan", "[CLIENT] - bilan"),
        ("Œuvres Bœuf", "oeuvres_boeuf.docx", "[CLIENT].docx"),
        ("Roy", "Roy et [CARTE]", "[CLIENT] et [CARTE]"),
        ("Carte", "[CARTE] carte", "[CARTE] [CLIENT]"),  # une marque déjà posée n'est jamais relue
        ("Client", "[CLIENT] client", "[CLIENT] [CLIENT]"),
    ],
)
def test_names_and_their_neighbours(listed, text, expected):
    masked = Names([listed]).mask(text)
    assert masked == expected
    assert Names([listed]).mask(masked) == expected  # masquer deux fois ne change rien


def test_the_longest_name_wins():
    assert Names(["Roy", "Roy Tremblay", "Anne Roy Tremblay"]).mask("Anne Roy Tremblay") == "[CLIENT]"


def test_an_empty_list_changes_nothing():
    assert Names([]).mask("Jean Roy") == "Jean Roy"


# -- lire une liste collée ou un fichier -----------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Jean Roy\n\n  Côté,  Anne \r\nJean Roy\n", ["Jean Roy", "Côté, Anne"]),
        ("Roy;Jean\nCôté;Anne", ["Roy, Jean", "Côté, Anne"]),
        ("Roy\tJean", ["Roy, Jean"]),
        ("1023,Roy,Jean,514-555-0100,jean@exemple.test", ["Roy, Jean"]),  # ni numéro, ni courriel
        ('"Roy, Jean";1023', ["Roy, Jean"]),
        ('"Nordet, Côté, Roy et associés"', ["Nordet, Côté, Roy et associés"]),
        ("\ufeffNo;Prénom;Nom;Ville\n1;Jean;Roy;Laval\n2;Anne;Côté;Lévis", ["Roy, Jean", "Côté, Anne"]),
        ("Raison sociale;Ville;Contact\nToitures Nordet inc.;Laval;x", ["Toitures Nordet inc."]),
        ("Client Name,City,Owner\nNordet Roofing Ltd,Laval,x", ["Nordet Roofing Ltd"]),
    ],
)
def test_lists_are_read_from_text_and_csv(text, expected):
    assert parse_names(text)[0] == expected


def test_unclear_columns_are_refused_not_guessed():
    with pytest.raises(ValueError, match="Ligne 2") as error:
        parse_names("Roy;Jean\nCôté;Anne;Laval")
    assert "Côté" not in str(error.value)  # le message ne cite jamais un nom
    names, ignored = parse_names("Roy\n12345\nx\n")
    assert names == ["Roy"] and ignored == 2


# -- écrire -----------------------------------------------------------------------------------------
def events(name="Côté, Anne"):
    return [
        {"type": "focus", "start": T0, "end": T0 + 60, "app": "chrome.exe", "title": f"{name} - T1.pdf",
         "url": "https://anne-cote.exemple.test/dossiers/C%C3%B4t%C3%A9%20Anne/2024"},
        {"type": "copy", "ts": T0 + 1, "app": "excel.exe", "text": f"Nom\t{name}\t4111 1111 1111 1111"},
        {"type": "typing", "start": T0 + 2, "end": T0 + 9, "app": "excel.exe", "keys": 9, "text": f"cher {name}"},
        {"type": "click", "ts": T0 + 3, "app": "excel.exe", "control": "Onglet", "name": name,
         "automation_id": "tab_CoteAnne"},
        {"type": "net", "start": T0, "end": T0 + 9, "app": "chrome.exe", "host": "anne-cote.exemple.test", "port": 443},
    ]  # fmt: skip


def stored(db) -> dict:
    one = lambda sql: db.query(sql)[0][0]  # noqa: E731
    return {
        "title": one("SELECT title FROM focus"),
        "url": one("SELECT url FROM focus"),
        "copy": one("SELECT text FROM copies"),
        "typed": one("SELECT text FROM typing"),
        "button": one("SELECT name FROM clicks"),
        "id": one("SELECT automation_id FROM clicks"),
        "host": one("SELECT host FROM net"),
    }


MASKED_ROWS = {
    "title": "[CLIENT] - T1.pdf",
    "url": "https://client-masque.exemple.test/dossiers/[CLIENT]/2024",  # « [ » est interdit dans un nom de domaine
    "copy": "Nom\t[CLIENT]\t[CARTE]",
    "typed": "cher [CLIENT]",
    "button": "[CLIENT]",
    "id": "tab_[CLIENT]",
    "host": "client-masque.exemple.test",
}


def test_every_stored_text_is_masked(tmp_path):
    db = make_db(tmp_path, names=["Anne Côté"])
    assert db.record(events())["rejected"] == 0
    assert stored(db) == MASKED_ROWS
    c = client(db)
    for path in ("/", "/jours", "/ensemble", "/donnees", "/parametres", "/rapport/complet", "/export.csv"):
        r = c.get(path)
        assert r.status_code == 200, path  # une adresse masquée reste une adresse lisible
        assert "Côté" not in r.text and "Anne" not in r.text, path


@pytest.mark.parametrize("level", ["essential", "detailed", "complete"])
def test_names_are_masked_at_every_level(tmp_path, level):
    db = make_db(tmp_path, level, names=["Anne Côté"])
    db.record(events())
    texts = [
        str(v) for table in ("focus", "copies", "typing", "clicks", "net") for r in db.query(f"SELECT * FROM {table}") for v in r
    ]  # fmt: skip
    assert texts and not any(word in t.lower() for t in texts for word in ("cote", "côté", "anne"))
    assert ("[CLIENT] - T1.pdf" in texts) == (level != "essential")


def test_an_address_without_a_listed_name_is_kept_as_it_was(tmp_path):
    db = make_db(tmp_path, names=["Anne Côté"])
    url = "https://exemple.test/a%20b/%C3%A9t%C3%A9"
    db.record([{"type": "focus", "start": T0, "end": T0 + 9, "app": "chrome.exe", "title": "x", "url": url}])
    assert db.query("SELECT url FROM focus")[0]["url"] == url


def test_a_name_is_masked_before_the_text_is_cut(tmp_path):
    db = make_db(tmp_path, names=["Anne Côté"])
    db.record(
        [
            {"type": "copy", "ts": T0, "app": "a.exe", "text": "x" * 1994 + " Anne Côté"},
            {"type": "focus", "start": T0, "end": T0 + 9, "app": "a.exe", "title": "x" * 294 + " Anne Côté"},
        ]
    )
    assert b"Ann" not in (db.query("SELECT text FROM copies")[0]["text"] + db.query("SELECT title FROM focus")[0]["title"]).encode()  # fmt: skip


@pytest.mark.parametrize("batches", [1, 3])
def test_a_name_typed_in_several_goes_is_masked(tmp_path, batches):
    """Une pause de plus de 5 s coupe la frappe : « … Tremb » puis « lay Lou » puis « is, bonjour »."""
    db = make_db(tmp_path, names=["Louis Tremblay"])
    evs = [
        {"type": "typing", "start": T0 + 60 * i, "end": T0 + 60 * i + 9, "app": "winword.exe", "keys": 9, "text": text}
        for i, text in enumerate(("Pour Tremb", "lay Lou", "is, bonjour"))
    ]
    for part in [evs] if batches == 1 else [[e] for e in evs]:
        db.record(part)
    assert [r["text"] for r in db.query("SELECT text FROM typing ORDER BY t0")] == ["Pour [CLIENT]", "", ", bonjour"]
    assert b"Tremb" not in files(tmp_path).replace(b"Louis Tremblay", b"")  # ni dans le journal de la base


def test_pieces_from_another_program_or_much_later_are_not_joined(tmp_path):
    db = make_db(tmp_path, names=["Tremblay"])
    for i, (app, t, text) in enumerate((("a.exe", 0, "Tremb"), ("b.exe", 20, "lay"), ("a.exe", 5000, "lay"))):
        db.record([{"type": "typing", "start": T0 + t, "end": T0 + t + 5, "app": app, "keys": i + 1, "text": text}])
    assert [r["text"] for r in db.query("SELECT text FROM typing ORDER BY t0")] == ["Tremb", "lay", "lay"]


def test_exclusions_still_see_the_real_title(tmp_path):
    db = make_db(tmp_path, names=["Nordet"], excluded=[{"key": "nordet"}])
    ev = {"type": "focus", "start": T0, "end": T0 + 9, "app": "chrome.exe", "title": "Portail Nordet - Chrome"}
    assert db.record([ev])["dropped"] == 1


def test_a_site_under_a_masked_name_is_not_excluded_in_vain(tmp_path):
    """L'exclusion compare le vrai titre et la vraie adresse : « [CLIENT] » n'y apparaît jamais."""
    db = make_db(tmp_path, names=["Nordet"])
    db.record([{"type": "net", "start": T0, "end": T0 + 9, "app": "chrome.exe", "host": "nordet.test", "port": 443}])
    db.record([{"type": "focus", "start": T0, "end": T0 + 9, "app": "chrome.exe", "title": "Portail Nordet"}])
    for key in ("client-masque.test", "Portail [CLIENT]"):
        r = client(db).post("/api/exclude", headers=POST, json={"key": key})
        assert r.status_code == 400 and "Retire ce nom de la liste" in r.json()["detail"], key


# -- ce qui a déjà été noté -------------------------------------------------------------------------
def test_adding_a_name_masks_what_was_already_recorded(tmp_path):
    db = make_db(tmp_path)
    db.record(events())
    db.record(
        [  # deux hôtes qui deviennent identiques une fois masqués, et un nom tapé en deux fois
            {"type": "net", "start": T0, "end": T0 + 9, "app": "chrome.exe", "host": h, "port": 443}
            for h in ("cote.test", "anne.test")
        ]
        + [
            {"type": "typing", "start": T0 + 99 + i, "end": T0 + 99 + i, "app": "a.exe", "keys": 3, "text": text}
            for i, text in enumerate(("Tremb", "lay"))
        ]
    )
    db.add_names(["Anne Côté", "Côté", "Anne", "Tremblay"])
    assert stored(db) == MASKED_ROWS
    assert sorted(r["host"] for r in db.query("SELECT host FROM net")) == [
        "client-masque.exemple.test",
        "client-masque.test",
    ]
    assert [r["text"] for r in db.query("SELECT text FROM typing WHERE app='a.exe'")] == ["[CLIENT]", ""]
    assert b"T1.pdf" in files(tmp_path)
    assert "Côté, Anne - T1".encode() not in files(tmp_path)  # effacé pour de bon, journal compris


def test_removing_a_name_stops_masking_but_restores_nothing(tmp_path):
    db = make_db(tmp_path, names=["Anne Côté", "Tremblay"])
    db.record(events())
    db.remove_names(["Anne Côté"])
    assert db.names() == ["Tremblay"] and stored(db) == MASKED_ROWS
    ev = {"type": "focus", "start": T0 + 100, "end": T0 + 109, "app": "a.exe", "title": "Anne Côté"}
    db.record([ev])
    assert db.query("SELECT title FROM focus WHERE app='a.exe'")[0]["title"] == "Anne Côté"
    db.remove_names()
    assert db.names() == []


def test_a_base_from_the_previous_version_opens_and_can_be_masked(tmp_path):
    old = make_db(tmp_path)
    old.record(events())
    with old.conn() as c:
        c.execute("DROP TABLE names")  # la 2.0.0 n'avait pas cette table
    old.conn().close()
    db = Database(tmp_path / "w.sqlite")
    assert db.names() == [] and stored(db)["title"] == "Côté, Anne - T1.pdf"
    db.add_names(["Anne Côté"])
    assert stored(db) == MASKED_ROWS


# -- la liste reste secrète -------------------------------------------------------------------------
SECRET = "Zéphirin Quatrebarbes"


def test_the_list_never_leaves_the_base(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    db = make_db(tmp_path)
    c = client(db)
    r = c.post("/api/names", headers=POST, json={"text": SECRET})
    assert r.status_code == 200 and r.json()["added"] == 1 and r.json()["total"] == 1
    db.record(events(SECRET))
    for path in ("/", "/parametres", "/donnees", "/export.csv", "/export.json", "/rapport/complet"):
        assert "Quatrebarbes" not in c.get(path).text, path  # même Paramètres n'affiche que le nombre
    assert "names" not in db.settings() and "Quatrebarbes" not in str(db.settings())
    assert c.get("/api/names").json() == {"names": [SECRET]}  # sur demande, avec la session
    assert c.get("/api/names").headers["cache-control"] == "no-store"
    anonymous = TestClient(create_app(db, KEY, now=NOW), base_url="http://127.0.0.1:8765")
    assert anonymous.get("/api/names").status_code == 401
    assert anonymous.post("/api/names", headers=POST, json={"text": "x"}).status_code == 401
    evil = {**POST, "origin": "http://evil.example"}
    assert c.post("/api/names", headers=evil, json={"text": "Roy"}).status_code == 403
    assert "Quatrebarbes" not in caplog.text


def test_erase_removes_the_list_and_lowering_the_level_keeps_it(tmp_path):
    db = make_db(tmp_path, names=[SECRET])
    db.drop_above_level("essential")
    assert db.names() == [SECRET]  # une protection, à tous les niveaux
    assert client(db).post("/api/erase", headers=POST, json={}).status_code == 200
    assert db.names() == []
    assert b"Quatrebarbes" not in files(tmp_path)


# -- noms trop courts ou trop courants ----------------------------------------------------------------
def test_short_and_common_names_wait_for_a_confirmation(tmp_path):
    db = make_db(tmp_path)
    c = client(db)
    r = c.post("/api/names", headers=POST, json={"text": "Li\nExcel\nClient\nMars\nRoy\nAnne Li"}).json()
    assert r["added"] == 2 and {a["name"] for a in r["aside"]} == {"Li", "Excel", "Client", "Mars"}
    assert db.names() == ["Anne Li", "Roy"]
    r = c.post("/api/names", headers=POST, json={"text": "Li\nClient", "force": True}).json()
    assert r["added"] == 2 and not r["aside"] and "Li" in db.names()


def test_a_name_seen_in_many_titles_is_doubtful():
    titles = [f"Nordet - fichier {i}" for i in range(30)] + [f"Autre {i}" for i in range(30)] + ["Roy.pdf"]
    assert list(doubts(["Nordet", "Roy"], titles)) == ["Nordet"]
    assert doubts(["Nordet"], titles[:5]) == {}  # trop peu de titres pour en juger


def test_bad_lists_are_refused(tmp_path):
    db = make_db(tmp_path)
    c = client(db)
    for text in ("", "123\n456", "a;b;c;d", "x" * 500):
        r = c.post("/api/names", headers=POST, json={"text": text})
        assert r.status_code == 400 and r.json()["detail"], text
    assert c.post("/api/names", headers=POST, json={"text": ["Roy"]}).status_code == 400
    assert db.names() == []


# -- pages ---------------------------------------------------------------------------------------------
def test_the_list_can_be_given_before_the_audit_starts(tmp_path):
    db = Database(tmp_path / "w.sqlite")
    c = client(db)
    assert c.post("/api/names", headers=POST, json={"text": SECRET}).status_code == 200
    page = c.get("/demarrage").text
    assert "1 nom dans la liste" in page and "Quatrebarbes" not in page
    c.post("/api/start", headers=POST, json={"level": "complete"})
    assert db.names() == [SECRET]


def test_the_interface_says_what_is_not_masked(tmp_path):
    db = make_db(tmp_path)
    for page in (client(db).get("/parametres").text, client(Database(tmp_path / "b.sqlite")).get("/demarrage").text):
        assert "Un nom qui n’est pas dans la liste n’est pas masqué" in page
        assert "capture" in page and "déjà été noté" in page
        box = page[page.index("<textarea") :].split(">", 1)[0]
        assert (
            'spellcheck="false"' in box and 'autocomplete="off"' in box
        )  # le correcteur du navigateur peut être en ligne


# -- vitesse --------------------------------------------------------------------------------------------
def big_list(n: int) -> list[str]:
    rnd = random.Random(1)
    syllables = ["ba", "co", "du", "fi", "lo", "mi", "nu", "pe", "ra", "sy", "vé", "zô", "chan", "bert", "lin", "tel"]
    word = lambda: "".join(rnd.choice(syllables) for _ in range(rnd.randint(2, 4))).capitalize()  # noqa: E731
    return [f"{word()}, {word()}" for _ in range(n)]


def test_five_thousand_names_do_not_slow_recording(tmp_path):
    names = big_list(5000)
    compiled = Names(names)
    title = "Déclaration 2024 - %s - version finale (3).xlsx - Excel"
    t0 = time.perf_counter()
    for i in range(500):
        assert "[CLIENT]" in compiled.mask(title % names[i])
    assert (time.perf_counter() - t0) / 500 < 0.002  # une fenêtre par seconde au plus : loin d'être gênant
    db = make_db(tmp_path, names=names)
    evs = [
        {"type": "focus", "start": T0 + i, "end": T0 + i + 1, "app": "a.exe", "title": title % n}
        for i, n in enumerate(names[:200])
    ]
    db.record(evs[:1])
    t0 = time.perf_counter()
    db.record(evs)
    assert time.perf_counter() - t0 < 1.0


def test_a_long_copy_is_masked_quickly():
    text = unicodedata.normalize("NFD", "Écheance à vérifier pour Côté, Anne ; 12 345,67 $\n") * 400
    t0 = time.perf_counter()
    out = Names([*big_list(5000), "Anne Côté"]).mask(text[:20000])
    assert "Anne" not in out and time.perf_counter() - t0 < 2.0


def test_months_of_typing_are_masked_quickly(tmp_path):
    """La frappe déjà notée est relue d'un bloc quand elle s'enchaîne : le temps doit rester proportionnel."""
    db, names = make_db(tmp_path), big_list(5000)
    rows = [
        (T0 + i * 60, T0 + i * 60 + 30, "a.exe", 50, 0, "voici le dossier de %s " % n) for i, n in enumerate(names * 2)
    ]
    with db.conn() as c:
        c.executemany("INSERT INTO typing VALUES (?,?,?,?,?,?)", rows)
    t0 = time.perf_counter()
    db.add_names(names)
    assert time.perf_counter() - t0 < 5.0
    assert {r["text"] for r in db.query("SELECT text FROM typing")} == {"voici le dossier de [CLIENT] "}
