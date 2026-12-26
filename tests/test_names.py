"""Noms à masquer : reconnaissance, écriture, rappel sur le déjà noté, secret de la liste."""

import logging
import random
import sqlite3
import sys
import time
import unicodedata
from datetime import datetime
from functools import partial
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
        ("Toitures Nordet S.E.N.C.R.L., s.r.l.", "Toitures Nordet - T2.pdf", "[CLIENT] - T2.pdf"),
        ("Nordet S.A.R.L.", "Nordet, NORDET SARL, Nordet S.A.R.L", "[CLIENT], [CLIENT], [CLIENT]"),
        ("SARL Nordet", "Nordet - bilan.pdf", "[CLIENT] - bilan.pdf"),
        ("S.C.I. Les Tilleuls", "Les Tilleuls - bail.pdf", "[CLIENT] - bail.pdf"),
        ("Bois & Fils inc.", "Bois et Fils, Bois and Fils, BOIS&FILS, Bois", "[CLIENT], [CLIENT], [CLIENT], Bois"),
        ("Bois et Fils", "Bois & Fils - T2.pdf", "[CLIENT] - T2.pdf"),
        ("Jean Roy", "Jean A. Roy, Roy_Jean_A.pdf, Jean Abel Roy", "[CLIENT], [CLIENT]_A.pdf, Jean Abel Roy"),
        ("Roy, Jean A.", "Jean Roy et Jean A. Roy", "[CLIENT] et [CLIENT]"),
        ("J. Roy", "J. Roy, Roy", "[CLIENT], Roy"),  # une initiale ne suffit pas à faire du nom seul un nom de la liste
        ("Dechamps", "Remise 10%Dechamps, 50%de Dechamps", "Remise 10%[CLIENT], 50%de [CLIENT]"),
    ],
)
def test_names_and_their_neighbours(listed, text, expected):
    masked = Names([listed]).mask(text)
    assert masked == expected
    assert Names([listed]).mask(masked) == expected  # masquer deux fois ne change rien


@pytest.mark.parametrize(
    ("listed", "text"),
    [
        ("Gestion R & L inc.", "Comptabilité et gestion - Excel"),
        ("Gestion R & L inc.", "Gestion et paie.xlsx, vente et gestion"),
        ("J. & M. Roy", "Jean Roy et Anne - T1.pdf"),
        ("H & M Canada", "Québec et Canada.xlsx"),
        ("R & D Conseil inc.", "Audit et conseil - Word"),
        ("R. D. Plan Conseil inc.", "Plan conseil 2026"),
        ("Plan B Conseil", "Plan conseil 2026"),
        ("Placements J et M", "Placements et dépôts, M. Placements"),
        ("M. et Mme Roy", "Paul Roy et Mme Côté, Anne et Mme Roy, Roy"),
        ("Et Vous", "chez vous et moi"),
        ("L'Heureux, Anne", "Je suis heureux. Anne aussi"),
        ("Côté", "https://xn--caf-dma.ca/xn--cafe et xn--99999999 xn--"),  # « café », et des codes sans accent ou faux
    ],
)
def test_ordinary_words_near_a_listed_name_stay_readable(listed, text):
    """Masquer est définitif : les lettres et le « et » d'une raison sociale ne sont pas des initiales."""
    assert Names([listed]).mask(text) == text


@pytest.mark.parametrize(
    ("listed", "text", "expected"),
    [
        ("Gestion R & L inc.", "GESTION R&L - T2.pdf, Gestion R et L, gestion_rl", "[CLIENT] - T2.pdf, [CLIENT], [CLIENT]"),
        ("J. & M. Roy", "J. et M. Roy, Roy J&M, J & M ROY", "[CLIENT], [CLIENT], [CLIENT]"),
        ("Plan B Conseil", "Plan B Conseil, plan_b_conseil.pdf", "[CLIENT], [CLIENT].pdf"),
        ("M. et Mme Roy", "M. & Mme Roy, Roy, M. et Mme", "[CLIENT], [CLIENT]"),
        ("M. et Mme Jean Roy", "Roy_Jean.pdf, Mme Jean Roy", "[CLIENT].pdf, Mme [CLIENT]"),
        ("Jean et Marie Roy", "Roy, Jean & Marie", "[CLIENT]"),
        ("Roy, Jean A", "Jean Roy, Jean A. Roy", "[CLIENT], [CLIENT]"),
        ("E\u0301ric A. Roy", "Éric Roy", "[CLIENT]"),
        ("Louise L'Heureux", "Louise É. L'Heureux, L’Heureux, Louise A", "[CLIENT], [CLIENT] A"),  # « L' » n'est pas une initiale
        ("Zoé D’Amours", "Zo%C3%A9%20A.%20D%27Amours", "[CLIENT]"),
    ],
)  # fmt: skip
def test_company_letters_and_couples_are_still_found(listed, text, expected):
    assert Names([listed]).mask(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Éric A. Roy",
        "E\u0301ric A. Roy",  # accent écrit à part
        "%C3%89ric%20A.%20Roy",
        "E%CC%81ric%20A.%20Roy",
        "%C9ric%20A.%20Roy",
        "Roy, E\u0301. Éric",
        "É\u200bric\u200b A\u200b. Roy",
    ],
)
def test_an_initial_is_skipped_however_the_accents_are_written(text):
    assert Names(["Éric Roy"]).mask(f"Dossier {text} - T1.pdf") == "Dossier [CLIENT] - T1.pdf"


@pytest.mark.parametrize(
    ("listed", "text", "expected"),
    [
        ("Côté", "https://xn--ct-cja6b.ca/x", "https://[CLIENT].ca/x"),
        ("Côté", "WWW.XN--CT-CJA6B.CA", "WWW.[CLIENT].CA"),
        ("Côté", "x.test/?r=https%3A%2F%2Fxn--ct-cja6b.ca", "x.test/?r=https%3A%2F%2F[CLIENT].ca"),
        ("Côté", "xn--cabinet-ct-k7a4k.ca", "[CLIENT].ca"),  # « cabinet-côté » : tout le mot codé, sinon le reste le trahit
        ("Anne Côté", "anne@xn--ct-cja6b.ca, anne.xn--ct-cja6b.ca", "[CLIENT].ca, [CLIENT].ca"),
        ("Straße", "xn--strae-oqa.de", "[CLIENT].de"),
    ],
)  # fmt: skip
def test_a_name_in_an_accented_domain_is_masked(listed, text, expected):
    names = Names([listed])
    assert names.mask(text) == expected == names.mask(expected)


def test_the_longest_name_wins():
    assert Names(["Roy", "Roy Tremblay", "Anne Roy Tremblay"]).mask("Anne Roy Tremblay") == "[CLIENT]"


@pytest.mark.parametrize(
    ("listed", "text", "expected"),
    [
        (["Marc Roy", "Roy Tremblay inc."], "Marc Roy Tremblay.pdf", "[CLIENT].pdf"),
        (["Jean Roy", "Paul Roy"], "Paul Roy, Jean Roy, Jean Côté", "[CLIENT], [CLIENT], Jean Côté"),
        (["Jean Roy", "Marie Roy"], "Jean Roy\nMarie Roy\nJean Roy", "[CLIENT]\n[CLIENT]\n[CLIENT]"),
        (["Jean Roy", "Paul Roy"], "Lavoie\tPaul\nRoy\tJean\nNordet", "Lavoie\t[CLIENT]\nNordet"),
    ],
)
def test_two_names_that_share_a_word_are_both_masked(listed, text, expected):
    assert Names(listed).mask(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("https://x.test/Clients/Anne%20C%C3%B4t%C3%A9/T1.pdf", "https://x.test/Clients/[CLIENT]/T1.pdf"),
        ("file:///C:/Clients/C%C3%B4t%C3%A9,%20Anne.pdf - Edge", "file:///C:/Clients/[CLIENT].pdf - Edge"),
        ("x.test/C%F4t%E9%2C%20Anne", "x.test/[CLIENT]"),  # ancien codage (Windows-1252)
        (
            "x.test/?r=https%3A%2F%2Fy.test%2FAnne%2520C%25C3%25B4t%25C3%25A9%2F1",
            "x.test/?r=https%3A%2F%2Fy.test%2F[CLIENT]%2F1",
        ),
        ("x.test/Anne%20B.%20Co%CC%82te%CC%81%20", "x.test/[CLIENT]%20"),  # accents décomposés, initiale
        ("x.test/a%20b/%C3%A9t%C3%A9?q=100%25", "x.test/a%20b/%C3%A9t%C3%A9?q=100%25"),  # rien à masquer : inchangé
    ],
)
def test_a_name_in_a_coded_address_is_masked_in_any_text(text, expected):
    """Un lien copié ou un titre qui est une adresse : « Anne%20C%C3%B4t%C3%A9 »."""
    names = Names(["Anne Côté"])
    assert names.mask(text) == expected == names.mask(expected)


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
        ("Nom\nCôté, Anne", ["Côté, Anne"]),
        ("Nom;Prénom;Nom;Prénom\nRoy;Jean;Côté;Anne", ["Roy, Jean", "Côté, Anne"]),
        ("Dénomination sociale;Ville\nToitures Nordet;Laval", ["Toitures Nordet"]),
        ("Nom de l’entreprise\tVille\nToitures Nordet\tLaval", ["Toitures Nordet"]),
        ("Nom,Prénom,Notes\nRoy,Jean,ok\nCôté,Anne,rappeler; urgent", ["Roy, Jean", "Côté, Anne"]),
        ('Nom,Ville\n"Roy, Jean",Laval,,', ["Roy, Jean"]),
    ],
)
def test_lists_are_read_from_text_and_csv(text, expected):
    assert parse_names(text).names == expected


@pytest.mark.parametrize("text", ["Roy;Jean\nCôté;Anne;Laval", "Nom,Ville\nRoy,Laval\nCôté,Laval,QC,Canada"])
def test_unclear_columns_are_refused_not_guessed(text):
    with pytest.raises(ValueError, match="Ligne [23]") as error:
        parse_names(text)
    assert "Côté" not in str(error.value)  # le message ne cite jamais un nom


def test_lines_without_a_name_are_counted():
    found = parse_names("Roy\n12345\nx\n")
    assert found.names == ["Roy"] and found.ignored == 2


def test_two_columns_without_titles_wait_for_a_confirmation(tmp_path):
    """« Nordet ; Laval » n'est pas un nom et un prénom : gardé tel quel, il ne masquerait jamais « Nordet »."""
    db = make_db(tmp_path)
    c = client(db)
    text = "Roy, Jean\nToitures Nordet;Laval\nTremblay"
    r = c.post("/api/names", headers=POST, json={"text": text}).json()
    assert r["pairs"] == ["Toitures Nordet, Laval", "Roy, Jean"]  # les plus douteux d'abord
    assert r["added"] == r["total"] == 0 and db.names() == []  # rien n'est ajouté avant la réponse
    r = c.post("/api/names", headers=POST, json={"text": "Roy, Jean\nTremblay", "pairs": True}).json()
    assert r["pairs"] == [] and r["added"] == 2 and db.names() == ["Roy, Jean", "Tremblay"]
    for alone in ('"Côté, Anne"', "Toitures Nordet, inc."):  # une seule colonne, ou un seul nom : pas de question
        assert parse_names(alone).pairs == []


def test_columns_left_out_are_named(tmp_path):
    c = client(make_db(tmp_path))
    text = "No;Nom du client;Nom du conjoint;\n1;Jean Roy;Anne Côté;\n"
    r = c.post("/api/names", headers=POST, json={"text": text}).json()
    assert r["added"] == 1 and r["read"] == ["Nom du client"] and r["left"] == ["No", "Nom du conjoint"]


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


@pytest.mark.parametrize("late", [False, True])
def test_an_accented_domain_is_masked_in_addresses_and_contacted_sites(tmp_path, late):
    db = make_db(tmp_path, names=() if late else ["Côté"])
    db.record(
        [
            {"type": "focus", "start": T0, "end": T0 + 9, "app": "chrome.exe", "title": "x", "url": "https://xn--ct-cja6b.ca/x"},
            {"type": "net", "start": T0, "end": T0 + 9, "app": "chrome.exe", "host": "www.xn--ct-cja6b.ca", "port": 443},
        ]
    )  # fmt: skip
    if late:
        db.add_names(["Côté"])
    assert db.query("SELECT url FROM focus")[0]["url"] == "https://client-masque.ca/x"
    assert db.query("SELECT host FROM net")[0]["host"] == "www.client-masque.ca"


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


@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        (["laval", "dupont", "marie"], ["laval", "[CLIENT]", ""]),  # un formulaire : un clic par champ, sans espace
        (["LAVAL", "DUPONT", "MARIE", "1 RUE X"], ["LAVAL", "[CLIENT]", "", "1 RUE X"]),
        (["12 rue du lac", "marie ", "dupont", "laval"], ["12 rue du lac", "[CLIENT]", "", "laval"]),
        (["facture payée", "tremb", "lay", "merci"], ["facture payée", "[CLIENT]", "", "merci"]),
        (["bonjour", "tremblay", "merci"], ["bonjour", "[CLIENT]", "merci"]),
        (["cher tremblay", "laval", "dupont", "marie"], ["cher [CLIENT]", "laval", "[CLIENT]", ""]),
        (["tremb", " lay"], ["tremb", " lay"]),  # deux mots
    ],
)
def test_a_name_typed_between_other_fields_is_masked(tmp_path, typed, expected, late):
    names = ["Marie Dupont", "Tremblay"]
    db = make_db(tmp_path, names=() if late else names)
    for i, text in enumerate(typed):
        db.record([{"type": "typing", "start": T0 + 20 * i, "end": T0 + 20 * i + 3, "app": "a.exe", "keys": 3, "text": text}])  # fmt: skip
    if late:
        db.add_names(names)
    assert [r["text"] for r in db.query("SELECT text FROM typing ORDER BY t0")] == expected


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


def test_the_person_is_told_that_masked_moments_of_a_site_remain(tmp_path):
    """« dupont.ca » et « tremblay.ca » deviennent la même adresse : rien ne dit laquelle effacer."""
    db = make_db(tmp_path)
    c = client(db)
    note = "Ce qui a été noté sur un site dont le nom est masqué"
    visit = lambda i, host: {"type": "focus", "start": T0 + 9 * i, "end": T0 + 9 * i + 5, "app": "chrome.exe", "title": "Accueil", "url": f"https://{host}/x"}  # noqa: E731, E501  # fmt: skip
    db.record([visit(0, "dupont.ca"), visit(1, "tremblay.ca"), visit(2, "autre.ca")])
    assert note not in c.get("/parametres").text
    db.add_names(["Dupont", "Tremblay"])
    r = c.post("/api/exclude", headers=POST, json={"key": "dupont.ca"})
    assert r.status_code == 400 and "Retire ce nom de la liste" in r.json()["detail"] and "reste" in r.json()["detail"]
    db.remove_names(["Dupont"])
    db.record([visit(3, "dupont.ca")])
    assert note in c.get("/parametres").text  # dit avant d'exclure
    assert c.post("/api/exclude", headers=POST, json={"key": "dupont.ca"}).status_code == 200
    urls = [r["url"] for r in db.query("SELECT url FROM focus ORDER BY t0")]
    assert urls == ["https://client-masque.ca/x", "https://client-masque.ca/x", "https://autre.ca/x"]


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


def test_a_name_cut_at_the_end_of_an_old_text_is_masked(tmp_path):
    """La liste copiée depuis Excel est notée, et coupée à 2000 caractères, avant d'être collée dans Workprint."""
    db = make_db(tmp_path)
    label = "x" * 66 + " Marie Dupont-Lajoie"
    db.record(
        [
            {"type": "copy", "ts": T0, "app": "excel.exe", "text": "x" * 12 + "\r\nLouise Lapointe" * 200},
            {"type": "copy", "ts": T0 + 1, "app": "a.exe", "text": "Dossier Marie"},  # pas coupé : pas un début de nom
            {"type": "focus", "start": T0, "end": T0 + 9, "app": "a.exe", "title": "x" * 286 + " Marie Dupont-Lajoie"},
            {"type": "click", "ts": T0, "app": "a.exe", "control": "Bouton", "name": label},
        ]
    )
    assert db.query("SELECT text FROM copies")[0]["text"].endswith("\nLouise Lapoint")
    db.add_names(["Louise Lapointe", "Marie Dupont-Lajoie"])
    long, short = (r["text"] for r in db.query("SELECT text FROM copies ORDER BY ts"))
    assert long == "x" * 12 + "\r\n[CLIENT]" * 117 + "[…]" and short == "Dossier Marie"
    assert db.query("SELECT title FROM focus")[0]["title"] == "x" * 286 + " [CLIENT][…]"
    assert db.query("SELECT name FROM clicks")[0]["name"] == "x" * 66 + " [CLIENT][…]"


def test_a_company_name_leaves_ordinary_titles_alone(tmp_path):
    db = make_db(tmp_path)
    titles = ["Comptabilité et gestion - Excel", "Gestion et paie.xlsx", "Gestion R & L - T2.pdf"]
    db.record([{"type": "focus", "start": T0 + i, "end": T0 + i + 1, "app": "a.exe", "title": t} for i, t in enumerate(titles)])  # fmt: skip
    r = client(db).post("/api/names", headers=POST, json={"text": "Gestion R & L inc."}).json()
    assert r["added"] == 1 and not r["aside"]
    assert [r["title"] for r in db.query("SELECT title FROM focus ORDER BY t0")] == [*titles[:2], "[CLIENT] - T2.pdf"]


def test_a_cut_name_is_masked_even_when_it_is_added_last(tmp_path):
    """Masquer un premier nom raccourcit le texte : « […] » garde la trace de la coupure pour les noms suivants."""
    db = make_db(tmp_path)
    copy, title = "Paul Gagnon, " * 152 + "Louise Lapointe", ("Paul Gagnon " * 30)[:287] + " Louise Lapointe"
    url = "https://x.test/Paul%20Gagnon/" + "a/" * 230 + "Louise%20Lapointe"
    db.record(
        [
            {"type": "copy", "ts": T0, "app": "excel.exe", "text": copy[: 2000 - 7] + " Louise Lapointe"},
            {"type": "focus", "start": T0, "end": T0 + 9, "app": "a.exe", "title": title, "url": url},
        ]
    )
    db.add_names(["Paul Gagnon"])
    texts = lambda: [db.query("SELECT text FROM copies")[0][0], *db.query("SELECT title, url FROM focus")[0]]  # noqa: E731
    assert all(t.endswith("[…]") for t in texts())
    db.add_names(["Marie Dupont"])  # un nom sans rapport entre les deux
    db.add_names(["Louise Lapointe"])
    assert not any("Loui" in t for t in texts()) and all(t.endswith("[CLIENT][…]") for t in texts())
    masked = texts()
    db.add_names(["Tremblay"])
    assert texts() == masked


def test_the_end_of_a_whole_text_is_not_taken_for_a_cut_name(tmp_path):
    db = make_db(tmp_path)
    titles = ["Paul Gagnon - Mise en page", "Paul Gagnon - Mise en page…", "Paul Gagnon, à"]
    db.record([{"type": "focus", "start": T0 + i, "end": T0 + i + 1, "app": "a.exe", "title": t} for i, t in enumerate(titles)])  # fmt: skip
    for name in ("Paul Gagnon", "Pageau", "Alarie"):
        db.add_names([name])
    assert [r["title"] for r in db.query("SELECT title FROM focus ORDER BY t0")] == [
        "[CLIENT] - Mise en page", "[CLIENT] - Mise en page…", "[CLIENT], à"
    ]  # fmt: skip


def test_one_or_two_letters_at_a_cut_are_not_taken_for_a_name(tmp_path):
    db = make_db(tmp_path)
    title = "Paul Gagnon " + "x" * 285 + " de Laval"
    db.record([{"type": "focus", "start": T0, "end": T0 + 9, "app": "a.exe", "title": title}])
    db.add_names(["Paul Gagnon", "Desjardins"])
    assert db.query("SELECT title FROM focus")[0]["title"] == "[CLIENT] " + "x" * 285 + " de[…]"


class FullDisk(sqlite3.Connection):
    """Une base dont le disque est plein : elle ne peut plus être réécrite."""

    full = False

    def execute(self, sql, *args):
        if self.full and sql == "VACUUM":
            raise sqlite3.OperationalError("database or disk is full")
        return super().execute(sql, *args)


@pytest.mark.parametrize("again", ["ajouter", "retirer", "relancer"])
def test_a_base_that_could_not_be_rewritten_is_cleaned_later(tmp_path, monkeypatch, again):
    monkeypatch.setattr(sqlite3, "connect", partial(sqlite3.connect, factory=FullDisk))
    monkeypatch.setattr(FullDisk, "full", False)
    db = make_db(tmp_path)
    db.record([{"type": "copy", "ts": T0 + i, "app": "a.exe", "text": f"{SECRET} {i}"} for i in range(50)])
    c = client(db)
    FullDisk.full = True
    r = c.post("/api/names", headers=POST, json={"text": SECRET})
    assert r.status_code == 500 and "réécrite" in r.json()["detail"] and "Quatrebarbes" not in r.text
    assert db.names() == [SECRET]  # masqué quand même, et le journal est vidé
    assert {r["text"] for r in db.query("SELECT text FROM copies WHERE ts < ?", (T0 + 1,))} == {"[CLIENT] 0"}
    assert (tmp_path / "w.sqlite-wal").stat().st_size == 0
    assert Database(tmp_path / "w.sqlite").names() == [SECRET]  # toujours plein : Workprint démarre quand même
    FullDisk.full = False
    rebuilt = []
    monkeypatch.setattr(Database, "_wipe", lambda self, wipe=Database._wipe: (rebuilt.append(1), wipe(self))[1])
    if again == "ajouter":
        assert c.post("/api/names", headers=POST, json={"text": SECRET}).json()["added"] == 0
    elif again == "retirer":
        assert c.post("/api/names/remove", headers=POST, json={"all": True}).json()["total"] == 0
    else:
        Database(tmp_path / "w.sqlite")
    assert rebuilt == [1]
    assert files(tmp_path).count(b"Quatrebarbes") == (0 if again == "retirer" else 2)  # la liste seule, et son index
    Database(tmp_path / "w.sqlite")
    assert rebuilt == [1]  # une seule fois


def test_a_masked_name_leaves_nothing_in_the_file(tmp_path):
    """SQLite laisse parfois un morceau de l'ancien texte entre deux lignes d'une page : la base est réécrite."""
    db = make_db(tmp_path)
    pad = random.Random(2)
    db.record(
        [
            {"type": "net", "start": T0 + 10 * i, "end": T0 + 10 * i + 5, "app": "a.exe", "port": 443,
             "host": "quatrebarbes-zephirin%s.test" % ("-x" * pad.randint(0, 2))}
            for i in range(500)
        ]
    )  # fmt: skip
    db.add_names([SECRET])
    assert b"quatrebarbes" not in files(tmp_path)
    db.remove_names([SECRET])
    assert db.names() == [] and b"Quatrebarbes" not in files(tmp_path)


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


@pytest.mark.parametrize("forget", [Database.erase_all, Database.remove_names])
def test_a_list_that_is_gone_is_not_kept_in_memory(tmp_path, forget):
    db = make_db(tmp_path, names=[SECRET])
    assert db._listed.names == (SECRET,)
    forget(db)
    assert db._listed.names == ()


# -- noms trop courts ou trop courants ----------------------------------------------------------------
def test_short_and_common_names_wait_for_a_confirmation(tmp_path):
    db = make_db(tmp_path)
    c = client(db)
    r = c.post("/api/names", headers=POST, json={"text": "Li\nExcel\nClient\nMars\nRoy\nAnne Li"}).json()
    assert r["added"] == 2 and {a["name"] for a in r["aside"]} == {"Li", "Excel", "Client", "Mars"}
    assert db.names() == ["Anne Li", "Roy"]
    r = c.post("/api/names", headers=POST, json={"text": "Li\nClient", "force": True}).json()
    assert r["added"] == 2 and not r["aside"] and "Li" in db.names()


def test_every_way_of_writing_a_name_is_checked():
    """« H et M » masque aussi « HM », et « Mars, Avril B. » masque « avril mars » : à confirmer."""
    names = ["H et M", "A & B inc.", "Mars, Avril B.", "Plan B Conseil", "Gestion R & L inc.", "Roy, Li A."]
    assert doubts(names, []) == {"H et M": "trop court", "A & B inc.": "trop court", "Mars, Avril B.": "mot courant"}


def test_a_name_seen_in_many_titles_is_doubtful():
    titles = [f"Nordet - fichier {i}" for i in range(30)] + [f"Autre {i}" for i in range(30)] + ["Roy.pdf"]
    assert list(doubts(["Nordet", "Roy"], titles)) == ["Nordet"]
    assert doubts(["Nordet"], titles[:5]) == {}  # trop peu de titres pour en juger


def test_the_recorded_titles_decide_which_names_are_doubtful(tmp_path):
    db = make_db(tmp_path)
    titles = ["Nordet - fichier %d" % i for i in range(20)] + ["Autre %d" % i for i in range(25)] + ["Roy.pdf"]
    db.record(
        [
            {"type": "focus", "start": T0 + i, "end": T0 + i + 1, "app": "a.exe", "title": t}
            for i, t in enumerate(titles)
        ]
    )
    r = client(db).post("/api/names", headers=POST, json={"text": "Nordet\nRoy"}).json()
    assert r["aside"] == [{"name": "Nordet", "why": "dans 20 titres sur 46"}] and db.names() == ["Roy"]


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
