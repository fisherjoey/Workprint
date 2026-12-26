"""Export des événements bruts, pour un outil d'analyse (le format est décrit dans docs/EVENEMENTS.md).

Les exports CSV et JSON sont faits pour être lus : heures arrondies, libellés français, colonnes réunies.
Ici, chaque relevé sort tel qu'il a été noté, avec son heure exacte et un type stable. Seul ce que le niveau
ACTUEL autorise en sort, même si la base garde plus (niveau baissé sans effacer), et jamais le texte copié
ou tapé, qui n'est même pas lu.

La base est lue jour par jour, au fil de l'écriture : un audit de 6 mois ne tient jamais en entier en mémoire,
et un téléchargement en pause ne retient pas la base (« Tout effacer » doit pouvoir la vider).
"""

from __future__ import annotations

import bisect
import ctypes
import ipaddress
import json
import re
import secrets
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from datetime import time as dtime
from functools import lru_cache
from sqlite3 import Row
from typing import NamedTuple
from urllib.parse import urlsplit

from . import __version__
from .config import LEVELS_ORDER, Audit
from .db import Database
from .labeling import load_catalog

FORMAT, FORMAT_VERSION = "taskmining.recording", 1
MASKED = ("iban", "card", "fr_nir", "email", "long_number", "path")  # les trois premiers par mask.py, à l'écriture
CHUNK = 500  # événements écrits à la fois
DAY_S = 86400

# type d'événement : table, début, fin, colonnes lues
TABLES = {
    "focus": ("focus", "t0", "t1", ("app", "app_name", "title", "doc_ext", "url")),
    "idle": ("idle", "t0", "t1", ()),
    "session": ("sessions", "ts", "ts", ("kind",)),
    "copy": ("copies", "ts", "ts", ("app",)),
    "paste": ("pastes", "ts", "ts", ("app",)),
    "typing": ("typing", "t0", "t1", ("app", "keys", "deletes")),
    "click": ("clicks", "ts", "ts", ("app",)),
    "site": ("net", "t0", "t1", ("app", "host", "lan")),
}
LASTING = ("focus", "idle", "typing", "site")
DETAILED = ("click", "site")  # dès le niveau Détaillé
ON_CONTROL = ("copy", "paste", "typing", "click")
CONTROL_COLS = ("control", "name", "automation_id", "parent")  # lues dans les tables qui les ont

# Types d'éléments notés par l'agent (clicks.CONTROL_TYPES) : le nom que leur donne Windows UI Automation.
CONTROLS = {
    "Bouton": "button",
    "Calendrier": "calendar",
    "Case à cocher": "check_box",
    "Liste déroulante": "combo_box",
    "Champ": "edit",
    "Lien": "hyperlink",
    "Image": "image",
    "Élément de liste": "list_item",
    "Liste": "list",
    "Menu": "menu",
    "Barre de menus": "menu_bar",
    "Élément de menu": "menu_item",
    "Bouton radio": "radio_button",
    "Barre de défilement": "scroll_bar",
    "Onglets": "tab",
    "Onglet": "tab_item",
    "Texte": "text",
    "Barre d'outils": "tool_bar",
    "Arborescence": "tree",
    "Nœud": "tree_item",
    "Personnalisé": "custom",
    "Groupe": "group",
    "Grille": "data_grid",
    "Cellule / ligne": "data_item",
    "Document": "document",
    "Bouton partagé": "split_button",
    "Fenêtre": "window",
    "Volet": "pane",
    "En-tête": "header",
    "Colonne": "header_item",
    "Tableau": "table",
    "Barre de titre": "title_bar",
}
# Types dont le nom est un libellé. Pour les autres (ligne d'une liste, cellule, lien…), c'est du contenu.
NAMED = {"button", "check_box", "combo_box", "edit", "header_item", "menu_item", "radio_button", "split_button"}
# Logiciels dont les onglets portent le nom d'une page, d'une feuille, d'un fichier ou d'un dossier.
CONTENT_TABS = {"excel.exe", "soffice.bin", "notepad.exe", "explorer.exe", *load_catalog()["browsers"]}

# -- textes : ce que le format refuse -------------------------------------------------------------------

INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ud800-\udfff]+")
CONTROL_CHARS = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]+")
EMAIL = re.compile(r"(?<![^\s@])[^\s@]+@[^\s@]+\.[^\s@]+")
# Jusqu'au dernier séparateur ; ce qui suit C:\Users\ ou /home/ est le nom d'une personne et part avec.
FOLDER = re.compile(
    r"(?<![A-Za-z])[A-Za-z]:[\\/](?:[Uu]sers[\\/][^\\/]*[\\/]?)?(?:[^\\/]*[\\/])*"
    r"|\\\\(?:[^\\/]*[\\/])*|/(?:home|Users)/[^/]*/?(?:[^/]*/)*"
)
# 9 chiffres ou plus, même séparés par un ou deux signes : numéro de compte, de téléphone, d'identité.
LONG_NUMBER = re.compile(r"[0-9](?:[^0-9A-Za-z]{0,2}[0-9]){8,}")
RULES = (
    (INVISIBLE, ""),
    (re.compile("%40"), "@"),
    (EMAIL, "[E-MAIL]"),
    (FOLDER, "[DOSSIER]"),
    (LONG_NUMBER, "[NUMÉRO]"),
    (CONTROL_CHARS, " "),
)
PLACEHOLDER = re.compile(r"\[[^\]a-z]+\]")  # [CARTE], [E-MAIL]…
FILE_NAME = re.compile(r"\.[A-Za-z0-9]{2,5}(?![A-Za-z0-9])")
IDENTIFIER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,79}")
DOC_EXT = re.compile(r"(?=[0-9]*[a-z])[a-z0-9]{1,8}")
# Morceau d'adresse gardé : des lettres, des chiffres, et pas de code (lien de réinitialisation, document partagé…).
PLAIN = re.compile(r"[A-Za-z0-9._~\[\]-]*")
CODE = re.compile(
    r"(?<![A-Za-z0-9_-])(?=[A-Za-z_-]*[0-9])[A-Za-z0-9_-]{20,}|[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}"
)
HOST_PORT = re.compile(r"(\[[0-9a-f:.]+\]|[a-z0-9._-]+)(?::[0-9]{1,5})?")
# Un nom sans point, ou avec l'une de ces fins, est celui d'un ordinateur du réseau : souvent celui d'une personne.
SITE = re.compile(
    r"(?!.*[0-9]{9})(?!.*\.(?:local|localdomain|lan|home|internal|intranet|corp|arpa)$)"
    r"(?:[a-z0-9_-]{1,63}\.)+(?=[0-9-]*[a-z])[a-z0-9-]{2,63}"
)


def clean(text: str | None, size: int) -> str:
    """Titre ou nom de logiciel tel que le format l'accepte : masqué PUIS coupé. Vide s'il n'en reste rien."""
    text = text or ""
    while any(pattern.search(text) for pattern, _ in RULES):  # deux morceaux rapprochés peuvent en former un autre
        for pattern, new in RULES:
            text = pattern.sub(new, text)
    return text[:size].strip()


def _is_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def clean_host(host: str | None) -> str:
    host = (host or "").lower().rstrip(".")
    return host if len(host) <= 253 and SITE.fullmatch(host) or _is_address(host) else ""


def clean_url(url: str | None) -> str:
    """Adresse d'une page, sans identifiants. Un morceau qui n'est pas un simple mot devient [CODE] : une
    adresse e-mail, un nom écrit avec des %20, un lien de réinitialisation…"""
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return ""
    netloc = parts.netloc.rpartition("@")[2].lower()
    host = HOST_PORT.fullmatch(netloc)
    if parts.scheme not in ("http", "https") or not host or not clean_host(host[1].strip("[]")):
        return ""
    names = [name.split(";")[0] for name in parts.path.split("/")]
    path = "/".join(name if PLAIN.fullmatch(name) and not CODE.search(name) else "[CODE]" for name in names)
    return f"{parts.scheme}://{netloc}{LONG_NUMBER.sub('[NUMÉRO]', path)}"[:500]


def program(app: str | None) -> str:
    """Nom du fichier du programme, en minuscules ; « unknown » si Windows ne l'a pas donné."""
    app = clean(re.sub(r'[\\/:*?"<>|]', "", clean(app, 120)), 120).lower()
    return "unknown" if app in ("", "inconnu") else app


def control(kind, name, automation_id, parent, app: str) -> dict | None:
    """Bouton ou champ concerné, ou None si rien n'a pu être lu."""
    if not kind:
        return None
    kind = CONTROLS.get(kind, "other")
    out = {"type": kind}
    label = clean(name, 80)
    named = kind in NAMED or (kind == "tab_item" and app not in CONTENT_TABS)
    if named and label and not PLACEHOLDER.search(label) and not FILE_NAME.search(label):
        out["name"] = label
    for key, value in (("automation_id", automation_id), ("parent", parent)):
        if value and IDENTIFIER.fullmatch(value) and clean(value, 80) == value:
            out[key] = value
    return out


# -- choix de la personne -----------------------------------------------------------------------------------


class Choice(NamedTuple):
    """Ce qui a été coché. Un jour ou un logiciel absent de la liste reste en dehors du fichier : ce qui a été
    noté depuis l'ouverture de la page ne peut donc pas s'y glisser."""

    until: float  # rien de ce qui a fini après cet instant
    days: frozenset[date]
    apps: frozenset[str]  # clés de `app_key`


def app_key(app: str | None) -> str:
    return (app or "inconnu").lower()


def spans(audit: Audit, choice: Choice) -> list[tuple[float, float]]:
    """Périodes [début, fin) couvertes par les jours cochés ; deux jours qui se suivent n'en font qu'une."""
    window = audit.record_window()
    if window is None:
        return []
    lo, hi = window[0], min(window[1], choice.until, audit.now.timestamp())
    if hi <= lo:
        return []
    first, last = date.fromtimestamp(lo), date.fromtimestamp(hi)
    out: list[tuple[float, float]] = []
    for d in sorted(d for d in choice.days if first <= d <= last):
        a = max(lo, datetime.combine(d, dtime()).timestamp())
        b = min(hi, datetime.combine(d + timedelta(1), dtime()).timestamp())
        if a < b:
            out.append((out.pop()[0], b) if out and out[-1][1] == a else (a, b))
    return out


def span_at(periods: list[tuple[float, float]], t: float) -> tuple[float, float] | None:
    i = bisect.bisect_right(periods, (t, float("inf"))) - 1
    return periods[i] if i >= 0 and t < periods[i][1] else None


# -- lecture de la base ---------------------------------------------------------------------------------------


def _level(audit: Audit) -> str:
    return audit.level if audit.level in LEVELS_ORDER else "essential"


def _read(db: Database, kinds: list[str], lo: float, hi: float) -> Iterator[tuple[str, tuple, Row]]:
    """(type, colonnes, relevé) dans l'ordre du temps, un jour à la fois."""
    queries = []
    for kind in kinds:
        table, t0, t1, cols = TABLES[kind]
        if kind in ON_CONTROL:
            have = {r["name"] for r in db.query(f"PRAGMA table_info({table})")}
            cols += tuple(col for col in CONTROL_COLS if col in have)
        names = ", ".join((f"{t0} AS start", f"{t1} AS stop", *cols))
        queries.append((kind, cols, f"SELECT {names} FROM {table} WHERE {t0} >= ? AND {t0} < ?"))
    while lo < hi:
        end = min(lo + DAY_S, hi)
        rows = [(kind, cols, r) for kind, cols, sql in queries for r in db.query(sql, (lo, end))]
        yield from sorted(rows, key=lambda x: x[2]["start"])
        lo = end


def scan(db: Database, audit: Audit, lo: float, hi: float, until: float) -> Iterator[tuple[str, float, dict]]:
    """(clé du logiciel, instant, événement) dans l'ordre du temps : tout ce qui peut sortir, à ce niveau et
    sans ce qui est exclu dans Paramètres."""
    level = LEVELS_ORDER.index(_level(audit))
    kinds = [kind for kind in TABLES if level or kind not in DETAILED]
    # le temps de cet export seulement : ce sont des titres et des adresses
    tidy, name_of, page_of, control_of = (lru_cache(4096)(f) for f in (clean, program, clean_url, control))
    hidden: dict[str, float] = {}  # logiciel -> fin de sa dernière fenêtre sur un site exclu
    for kind, cols, r in _read(db, kinds, lo, hi):
        start = r["start"]
        ev: dict = {"type": kind, "start": round(start, 3)}
        if kind in LASTING:
            if r["stop"] < start:  # horloge du PC reculée
                continue
            ev["end"] = round(r["stop"], 3)
        if kind == "session":
            ev["kind"] = r["kind"]
        if kind in ("idle", "session"):
            if r["stop"] <= until:
                yield "", start, ev
            continue

        key = app_key(r["app"])
        title, url = (r["title"], r["url"]) if kind == "focus" else ("", r["host"] if kind == "site" else "")
        if audit.is_excluded(key, title or "", url or ""):
            if kind in ("focus", "site"):
                hidden[key] = max(hidden.get(key, 0.0), r["stop"])
            continue
        if r["stop"] > until or (kind in ON_CONTROL and start <= hidden.get(key, 0.0)):
            continue
        ev["app"] = name_of(key)
        if kind == "focus":
            texts = {"app_name": tidy(r["app_name"], 120)}
            if level >= 1:
                ext = (r["doc_ext"] or "").lower()
                texts |= {"title": tidy(title, 300), "doc_ext": ext if DOC_EXT.fullmatch(ext) else ""}
            if level == 2:
                texts["url"] = page_of(url)
            ev |= {field: text for field, text in texts.items() if text}
        elif kind == "site":
            host = clean_host(url)
            if not host or (r["lan"] and not _is_address(host)):  # nom d'un ordinateur du bureau
                continue
            ev |= {"host": host, "source": "connection"}
        elif kind == "typing" and (r["keys"] or 0) > 0:
            ev["keys"] = r["keys"]
            if 0 <= (r["deletes"] or 0) <= r["keys"]:
                ev["deletes"] = r["deletes"] or 0
        if level and "control" in cols:
            on = control_of(*(r[col] if col in cols else "" for col in CONTROL_COLS), key)
            if on:
                ev["control"] = on
        yield key, start, ev


# -- le fichier ---------------------------------------------------------------------------------------------------


def _offset(t: float) -> int:
    """Décalage de ce PC avec l'heure UTC à cet instant, en minutes."""
    return int(datetime.fromtimestamp(t, UTC).astimezone().utcoffset().total_seconds() // 60)


def _windows_zone() -> str:
    """Nom du fuseau réglé dans Windows (« Europe/Paris »), par la bibliothèque ICU livrée avec lui ; sinon vide."""
    try:
        read = ctypes.WinDLL("icu").ucal_getDefaultTimeZone
    except (AttributeError, OSError):  # pas sous Windows, ou Windows 10 d'avant 2019
        return ""
    name, error = ctypes.create_unicode_buffer(64), ctypes.c_int(0)
    read(name, len(name), ctypes.byref(error))
    return name.value if error.value <= 0 else ""


def _place() -> str:
    name = _windows_zone()
    areas = "Africa|America|Antarctica|Arctic|Asia|Atlantic|Australia|Europe|Indian|Pacific"
    return name if re.fullmatch(rf"(?:{areas})(?:/[A-Za-z0-9_+-]+){{1,2}}", name) else ""


def time_zone(periods: list[tuple[float, float]]) -> str:
    """Le décalage de ce PC (« UTC+02:00 »), exact si l'heure n'a pas changé pendant ces périodes. Sinon le nom
    du lieu, et à défaut le décalage du début."""
    offsets = [_offset(t) for span in periods for t in span]
    place = _place() if len(set(offsets)) > 1 else ""
    h, m = divmod(abs(offsets[0]), 60)
    return place or "UTC%s%02d:%02d" % ("-" if offsets[0] < 0 else "+", h, m)


def _left_out(db: Database, audit: Audit, choice: Choice) -> dict[str, int]:
    """Combien de logiciels et de sites la personne a retirés, ici ou dans Paramètres. Jamais lesquels."""
    exes, sites = audit.exclusions
    seen: set[str] = set()
    for kind, (table, _, end, cols) in TABLES.items():
        if "app" in cols and (kind not in DETAILED or _level(audit) != "essential"):
            seen |= {
                app_key(r[0]) for r in db.query(f"SELECT DISTINCT app FROM {table} WHERE {end} <= ?", (choice.until,))
            }
    return {"apps": len(exes | (seen - choice.apps)), "sites": len(sites)}


def recording(db: Database, audit: Audit, choice: Choice) -> Iterator[bytes]:
    """Le fichier, morceau par morceau : un événement par ligne. `spans(audit, choice)` ne doit pas être vide."""
    periods = spans(audit, choice)
    start, end = periods[0][0], periods[-1][1]
    head = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "id": "r-" + secrets.token_hex(4),
        "person": "p-" + secrets.token_hex(4),  # tirée au hasard, jamais calculée à partir d'un nom
        "recorder": {"name": "Workprint", "version": __version__},
        "level": _level(audit),
        "time_zone": time_zone(periods),
        "start": round(start, 3),
        "end": round(end, 3),
        "masked": MASKED,
        "excluded": _left_out(db, audit, choice),
    }
    lines = [json.dumps(head, ensure_ascii=False)[:-1] + ', "events": [']
    n = 0
    # depuis la veille : une fenêtre ouverte avant minuit sur un site exclu cache encore ce qui la suit
    for key, t, ev in scan(db, audit, start - DAY_S, end, choice.until):
        span = span_at(periods, t)
        if span is None or (key and key not in choice.apps):
            continue
        if "end" in ev:  # ce qui déborde sur un jour retiré s'arrête à minuit
            ev["end"] = min(ev["end"], round(span[1], 3))
        n += 1
        lines.append("%s\n%s" % ("," if n > 1 else "", json.dumps({"id": "e%d" % n, **ev}, ensure_ascii=False)))
        if len(lines) >= CHUNK:
            yield "".join(lines).encode("utf-8")
            lines = []
    yield ("".join(lines) + "\n]}\n").encode("utf-8")
