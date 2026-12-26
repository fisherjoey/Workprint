"""Réglages de l'audit et dossier des données.

Tout est local : les données vont dans %LOCALAPPDATA%\\Workprint (ou WORKPRINT_DATA), les réglages
dans la table `settings` de la base. Il n'y a ni compte, ni mot de passe, ni serveur distant :
le tableau de bord n'écoute que sur 127.0.0.1 et demande une clé locale tirée au hasard.
"""

from __future__ import annotations

import calendar
import copy
import os
import re
import secrets
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import cached_property, lru_cache
from pathlib import Path

DEFAULTS = {
    "status": "setup",  # setup -> running -> finished (ou stopped)
    "level": "detailed",  # essential | detailed | complete
    "duration": "10d",  # 5d | 10d | 1m | 6m
    "start": "",  # premier jour de l'audit (ISO)
    "region": "FR",  # jours fériés appliqués : une clé de REGIONS
    "past_regions": [],  # [["2026-07-15", "FR"]] : région appliquée avant ce jour, si elle a changé pendant l'audit
    "hourly_cost": 35,
    "show_euros": True,
    "erase_at_end": True,
    "erase_after_days": 30,
    "excluded": [],  # [{"key": "whatsapp.exe", "label": "WhatsApp"}] ; une clé sans .exe vise un site
    "paused_until": 0,
    "idle_threshold_s": 120,
    "day_start_hour": 0,  # des journées de 24 h : tout ce qui se passe dans la journée compte
    "day_end_hour": 24,
}

DURATIONS = {"5d": "5 jours", "10d": "10 jours", "1m": "1 mois", "6m": "6 mois"}
LEVELS_ORDER = ("essential", "detailed", "complete")
# Canada : jours fériés de chaque province, en plus de ceux que toutes partagent (CANADA_COMMON).
CANADA_COMMON = ("nouvel-an", "vendredi-saint", "canada", "travail", "noël")
CANADA = {
    "CA-AB": ("Alberta", ("famille", "victoria", "grâces", "souvenir")),
    "CA-BC": ("Colombie-Britannique", ("famille", "victoria", "août", "réconciliation", "grâces", "souvenir")),
    "CA-PE": ("Île-du-Prince-Édouard", ("famille", "réconciliation", "souvenir")),
    "CA-MB": ("Manitoba", ("famille", "victoria", "réconciliation", "grâces", "souvenir")),
    "CA-NB": ("Nouveau-Brunswick", ("famille", "août", "souvenir")),
    "CA-NS": ("Nouvelle-Écosse", ("famille", "souvenir")),
    "CA-NU": ("Nunavut", ("victoria", "nunavut", "août", "réconciliation", "grâces", "souvenir")),
    "CA-ON": ("Ontario", ("famille", "victoria", "grâces", "lendemain-noël")),
    "CA-QC": ("Québec", ("victoria", "saint-jean", "grâces")),
    "CA-SK": ("Saskatchewan", ("famille", "victoria", "août", "grâces", "souvenir")),
    "CA-NL": ("Terre-Neuve-et-Labrador", ("souvenir",)),
    "CA-NT": ("Territoires du Nord-Ouest", ("victoria", "autochtones", "août", "réconciliation", "grâces", "souvenir")),
    "CA-YT": ("Yukon", ("victoria", "autochtones", "découverte", "réconciliation", "grâces", "souvenir")),
}
REGIONS = {"FR": "France", **{key: name for key, (name, _) in CANADA.items()}}
# Caractères invisibles que certains titres contiennent (« Microsoft\u200b Edge »).
INVISIBLE = re.compile("[\u200b-\u200f\u2060\ufeff\u00ad]")


def data_dir() -> Path:
    env = os.environ.get("WORKPRINT_DATA")
    if env:
        path = Path(env)
    elif sys.platform == "win32":
        path = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Workprint"
    else:
        path = Path.home() / ".workprint"
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_path() -> Path:
    return data_dir() / "workprint.sqlite"


def local_key() -> str:
    """Clé locale qui ouvre le tableau de bord (créée au premier lancement)."""
    path = data_dir() / "cle-locale.txt"
    try:
        key = path.read_text(encoding="utf-8").strip()
        if len(key) >= 32:
            return key
    except FileNotFoundError:
        pass
    key = secrets.token_urlsafe(32)
    path.write_text(key, encoding="utf-8")
    return key


# -- jours ouvrés -----------------------------------------------------------------


def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month = (h + m - 7 * n + 114) // 31
    day = (h + m - 7 * n + 114) % 31 + 1
    return date(year, month, day)


@lru_cache(maxsize=32)
def french_holidays(year: int) -> frozenset[date]:
    easter = _easter(year)
    fixed = [(1, 1), (5, 1), (5, 8), (7, 14), (8, 15), (11, 1), (11, 11), (12, 25)]
    return frozenset({date(year, m, d) for m, d in fixed}) | {
        easter + timedelta(1),
        easter + timedelta(39),
        easter + timedelta(50),
    }


def _monday(year: int, month: int, day: int) -> date:
    """Le premier lundi à partir de cette date."""
    d = date(year, month, day)
    return d + timedelta(-d.weekday() % 7)


def _moved(region: str, d: date) -> bool:
    """Vrai si un férié tombé un week-end donne congé le jour ouvré suivant : la règle, sauf dans quatre provinces."""
    if region == "CA-AB":  # seulement la fête du Canada, du dimanche au lundi
        return d.month == 7 and d.weekday() == 6
    if region == "CA-SK":  # seulement du dimanche au lundi
        return d.weekday() == 6
    return not (region in ("CA-MB", "CA-NS") and d.month == 11)  # le 11 novembre y dépend d'une loi à part


@lru_cache(maxsize=32)
def canadian_holidays(year: int, region: str) -> frozenset[date]:
    """Jours où un bureau est fermé (au Québec, le Vendredi saint plutôt que le lundi de Pâques)."""
    dates = {
        "nouvel-an": date(year, 1, 1),
        "famille": _monday(year, 2, 15),  # aussi Louis-Riel, Patrimoine, Insulaires
        "vendredi-saint": _easter(year) - timedelta(2),
        "victoria": _monday(year, 5, 18),  # au Québec, Journée nationale des patriotes
        "autochtones": date(year, 6, 21),
        "saint-jean": date(year, 6, 24),
        "canada": date(year, 7, 1),  # aussi le jour commémoratif de Terre-Neuve
        "nunavut": date(year, 7, 9),
        "août": _monday(year, 8, 1),  # fête de la province
        "découverte": _monday(year, 8, 15),
        "travail": _monday(year, 9, 1),
        "réconciliation": date(year, 9, 30),
        "grâces": _monday(year, 10, 8),
        "souvenir": date(year, 11, 11),
        "noël": date(year, 12, 25),
        "lendemain-noël": date(year, 12, 26),
    }
    closed: set[date] = set()
    for name, d in dates.items():
        if name not in CANADA_COMMON + CANADA[region][1] or (d.weekday() > 4 and not _moved(region, d)):
            continue
        while d.weekday() > 4 or d in closed:  # Noël un samedi : le lundi, et le 26 passe au mardi
            d += timedelta(1)
        closed.add(d)
    return frozenset(closed)


def is_workday(d: date, region: str = "FR") -> bool:
    holidays = canadian_holidays(d.year, region) if region in CANADA else french_holidays(d.year)
    return d.weekday() < 5 and d not in holidays


def next_workday(d: date, region: str = "FR") -> date:
    while not is_workday(d, region):
        d += timedelta(1)
    return d


PAUSE_FOREVER = datetime(2999, 1, 1)  # pause sans fin : jusqu'à « Reprendre »


def pause_end(now: datetime, minutes: int, day_start_hour: int = 8, region: str = "FR") -> datetime:
    """Fin d'une pause. `minutes == 0` : jusqu'au début de la prochaine journée de travail ;
    `minutes < 0` : sans fin, jusqu'à ce que la personne reprenne."""
    if minutes < 0:
        return PAUSE_FOREVER
    if minutes == 0:
        day = next_workday(now.date() + timedelta(1), region)
        return datetime.combine(day, datetime.min.time()) + timedelta(hours=int(day_start_hour))
    return now + timedelta(minutes=min(minutes, 24 * 60))


def pause_label(today: date, region: str = "FR") -> str:
    """« Jusqu’à demain » ou « Jusqu’à lundi » : la pause longue reprend au prochain jour ouvré."""
    nxt = next_workday(today + timedelta(1), region)
    jours = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
    return "Jusqu’à demain" if nxt == today + timedelta(1) else "Jusqu’à %s" % jours[nxt.weekday()]


def _months_end(d: date, months: int) -> date:
    """Dernier jour d'une période de `months` mois commencée le jour `d`.

    Du 15 mars : 14 avril. Du 31 mars : 30 avril (avril n'a pas de 31, le dernier jour d'avril est gardé).
    """
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    last = calendar.monthrange(y, m)[1]
    if d.day > last:
        return date(y, m, last)
    return date(y, m, d.day) - timedelta(1)


def audit_days(start: date, duration: str, workday: Callable[[date], bool] = is_workday) -> list[date]:
    """Jours couverts par l'audit : le jour du lancement (Jour 1, même un week-end ou un jour férié),
    puis les jours ouvrés, d'après `workday`."""
    days: list[date] = [start]
    if duration in ("5d", "10d"):
        want = int(duration[:-1])
        d = start + timedelta(1)
        while len(days) < want:
            if workday(d):
                days.append(d)
            d += timedelta(1)
        return days
    months = 6 if duration == "6m" else 1
    end = _months_end(start, months)
    d = start + timedelta(1)
    while d <= end:
        if workday(d):
            days.append(d)
        d += timedelta(1)
    return days


@dataclass
class Audit:
    """État de l'audit, calculé à partir des réglages."""

    settings: dict
    today: date
    now: datetime

    @classmethod
    def load(cls, settings: dict, now: datetime | None = None) -> Audit:
        merged = copy.deepcopy(DEFAULTS)  # une liste par défaut ne doit jamais être partagée
        merged.update(settings)
        now = now or datetime.now()
        return cls(merged, now.date(), now)

    def __getitem__(self, key):
        return self.settings[key]

    @property
    def status(self) -> str:
        status = self.settings["status"]
        if status == "stopped":
            return "finished"
        last = self.end
        ended = last is not None and (
            self.today > last or (self.today == last and self.now.hour >= self.settings["day_end_hour"])
        )
        if status == "running" and ended:
            return "finished"
        return status

    @property
    def level(self) -> str:
        return self.settings["level"]

    @property
    def start(self) -> date | None:
        value = self.settings.get("start")
        return date.fromisoformat(value) if value else None

    def _is_workday(self, d: date) -> bool:
        """Jour ouvré dans la région appliquée ce jour-là : elle a pu changer pendant l'audit."""
        past = (region for until, region in self.settings["past_regions"] if d.isoformat() < until)
        return is_workday(d, next(past, self.settings["region"]))

    def days_for(self, duration: str) -> list[date]:
        """Jours de l'audit s'il durait `duration`."""
        return audit_days(self.start, duration, self._is_workday) if self.start else []

    def change_region(self, region: str) -> dict:
        """Réglages à écrire pour changer de région. Les jours passés gardent la leur : aucun jour mesuré ne
        disparaît, aucun jour vide n'apparaît. Aujourd'hui aussi, s'il est déjà dans l'audit."""
        since = (self.today + timedelta(1 if self.today in self._days else 0)).isoformat()
        past = list(self.settings["past_regions"])
        if not past or past[-1][0] < since:  # rechangée le même jour : seule la dernière compte
            past.append([since, self.settings["region"]])
        return {"region": region, "past_regions": past}

    @cached_property
    def _days(self) -> tuple[date, ...]:
        days = self.days_for(self.settings["duration"])
        stopped = self.settings.get("stopped_on")
        return tuple(d for d in days if d <= date.fromisoformat(stopped)) if stopped else tuple(days)

    @property
    def days(self) -> list[date]:
        """Jours ouvrés de l'audit (calculés une fois par objet : un Audit est relu à chaque requête)."""
        return list(self._days)

    @property
    def end(self) -> date | None:
        days = self._days
        return days[-1] if days else None

    @property
    def erase_on(self) -> date | None:
        end = self.end
        return end + timedelta(int(self.settings["erase_after_days"])) if end else None

    @property
    def measured_days(self) -> list[date]:
        """Jours de l'audit déjà commencés (aujourd'hui compris)."""
        return [d for d in self._days if d <= self.today]

    @property
    def day_index(self) -> int:
        """Numéro du jour en cours (1 = premier jour)."""
        return len(self.measured_days)

    def paused(self) -> bool:
        return float(self.settings.get("paused_until") or 0) > self.now.timestamp()

    def collecting(self) -> bool:
        """Vrai si l'agent doit enregistrer maintenant."""
        if self.status != "running" or self.paused():
            return False
        return self.today in self._days

    def record_window(self) -> tuple[float, float] | None:
        """Période (secondes epoch) où un événement peut être écrit ; None si l'audit n'a pas commencé.

        Du lancement (ou du premier jour à 0 h) jusqu'à la fin prévue (dernier jour, heure de fin de journée) ou jusqu'à
        l'arrêt. Sert de garde-fou dans db.record : un envoi tardif de l'agent, après « Tout effacer »,
        après l'arrêt ou avant le début, n'écrit rien.
        """
        if self.settings.get("status") not in ("running", "stopped") or not self._days:
            return None
        lo = max(datetime.combine(self._days[0], time()).timestamp(), float(self.settings.get("started_at") or 0))
        if self.settings.get("status") == "stopped":
            hi = datetime.combine(self._days[-1] + timedelta(1), time()).timestamp()
            stopped_at = float(self.settings.get("stopped_at") or 0)
            if stopped_at:
                hi = min(hi, stopped_at)
        else:
            hour = max(0, min(24, int(self.settings["day_end_hour"])))
            hi = (datetime.combine(self._days[-1], time()) + timedelta(hours=hour)).timestamp()
        return lo, hi

    @cached_property
    def exclusions(self) -> tuple[frozenset[str], tuple[tuple[str, re.Pattern], ...]]:
        """(exécutables exclus, sites exclus) ; un site est un mot (ou une expression) et son motif « mot entier »."""
        exes: set[str] = set()
        words: list[tuple[str, re.Pattern]] = []
        for item in self.settings.get("excluded") or []:
            key = normalize(str(item.get("key", ""))) if isinstance(item, dict) else ""
            if len(key) < 3:  # un mot trop court bloquerait presque tout
                continue
            if key.endswith(".exe"):
                exes.add(key)
            else:
                words.append((key, re.compile(r"(?<!\w)%s(?!\w)" % re.escape(key))))
        return frozenset(exes), tuple(words)

    def is_excluded(self, app: str, title: str = "", url: str = "") -> bool:
        """Logiciel exclu (clé .exe), ou site exclu : mot entier du titre, ou morceau de l'adresse.

        « edge » n'exclut pas « Knowledge base » ; « banque » exclut aussi « labanquepostale.fr ».
        """
        exes, words = self.exclusions
        if (app or "").lower() in exes:
            return True
        if not words:
            return False
        title, url = normalize(title), normalize(url)
        return any(pattern.search(title) or (url and key in url) for key, pattern in words)


def normalize(text: str | None) -> str:
    """Minuscules, sans caractères invisibles, espaces simples : pour comparer titres et mots exclus."""
    return " ".join(INVISIBLE.sub("", text or "").lower().split())
