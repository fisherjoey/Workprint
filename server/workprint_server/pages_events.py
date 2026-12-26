"""Événements bruts : tout ce que contient le fichier, montré avant de l'enregistrer, et le choix de ce qui sort."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import date

from . import events as E
from . import icons_svg as S
from .labeling import Labeler
from .pages import Ctx
from .ui import NB, day_long, esc, ic, num, page, plural

KINDS = {
    "focus": "Fenêtres au premier plan",
    "copy": "Copies",
    "paste": "Collages",
    "typing": "Saisies au clavier",
    "click": "Clics",
    "site": "Sites contactés",
    "idle": "Moments sans clavier ni souris",
    "session": "Démarrages et arrêts de Workprint, verrouillages de l’écran",
}
FIELDS = {
    "app": "logiciel",
    "app_name": "nom du logiciel",
    "title": "titre",
    "doc_ext": "type de fichier",
    "url": "adresse de la page",
    "control": "bouton ou champ",
    "host": "site",
    "keys": "nombre de touches",
    "deletes": "nombre d’effacements",
}
NEVER = [
    "Le texte copié ou tapé",
    "Les captures d’écran",
    "Le nom de ce que tu retires ou exclus, seulement le nombre",
]


def _box(kind: str, value: str, on: bool, label: str, note: str, icon: str = "") -> str:
    return (
        '<label class="wp-pi%s"><input type="checkbox" data-pick="%s" value="%s"%s>%s<span>%s</span><small>%s</small></label>'
        % ("" if icon else " wp-evd", kind, esc(value), " checked" if on else "", icon, esc(label), esc(note))
    )


def _texts(title: str, found: Counter) -> str:
    items = "".join(
        "<li><span>%s</span><em>%s</em></li>" % (esc(text), num(n))
        for text, n in sorted(found.items(), key=lambda x: (-x[1], x[0]))
    )
    return (
        '<details class="wp-evx" open><summary>%s <small>%s</small></summary><ul tabindex="0" aria-label="%s">%s</ul></details>'
        % (title, num(len(found)), title, items)
    )


def events_page(ctx: Ctx, picked: E.Choice | None, remember: Callable[[E.Choice], str], lost: bool = False) -> str:
    """`picked` : ce qui est coché, ou None à la première visite (tout l'est). `remember` garde ce que la page
    montre et rend son code ; `lost` : le choix demandé n'est plus gardé."""
    until, last, rules = ctx.now.timestamp(), E.last_rows(ctx.db), E.rules(ctx.audit)
    days: Counter[date] = Counter()
    apps: Counter[str] = Counter()
    kinds: Counter[str] = Counter()
    fields: dict[str, dict] = defaultdict(dict)
    texts: dict[str, Counter[str]] = defaultdict(Counter)
    names: dict[str, str] = {}  # nom du logiciel, pour l'afficher à côté de sa case
    programs: Counter[str] = Counter()
    described: dict[str, dict[str, None]] = defaultdict(dict)  # noms écrits dans le fichier, une fois chacun
    french = {v: k for k, v in E.CONTROLS.items()}
    lo, hi = ctx.audit.record_window() or (0, 0)
    for key, t, ev in E.scan(ctx.db, ctx.audit, lo, min(hi, until), last):
        day = date.fromtimestamp(t)
        days[day] += 1
        if key:
            apps[key] += 1
            if ev.get("app_name"):
                names.setdefault(key, ev["app_name"])
        if picked and (day not in picked.days or (key and key not in picked.apps)):
            continue
        kind = ev["type"]
        kinds[kind] += 1
        fields[kind].update(dict.fromkeys(ev))
        if "title" in ev:
            texts["Titres des fenêtres"][ev["title"]] += 1
        if "url" in ev:
            texts["Adresses des pages"][ev["url"]] += 1
        if "host" in ev:
            texts["Sites contactés"][ev["host"]] += 1
        if "control" in ev:
            what, *rest = ev["control"].values()
            texts["Boutons et champs"][" · ".join((french.get(what, "Autre"), *rest))] += 1
        if key:
            programs[ev["app"]] += 1
            if "app_name" in ev:
                described[ev["app"]][ev["app_name"]] = None
    texts["Logiciels"] = Counter({" · ".join((app, *described[app])): n for app, n in programs.items()})
    shown = frozenset(days), frozenset(apps)
    choice = E.Choice(until, last, rules, *shown, *((picked.days, picked.apps) if picked else shown))
    total = sum(kinds.values())

    lab = Labeler(ctx.db.labels())
    day_boxes = "".join(
        _box("jour", d.isoformat(), d in choice.days, day_long(d).capitalize(), plural(n, "événement"))
        for d, n in sorted(days.items())
    )
    app_boxes = "".join(
        _box("logiciel", k, k in choice.apps, name, "%s · %s" % (k, num(n)), ic(name, 18))
        for k, n in apps.most_common()
        for name in (lab.app(k, names.get(k, ""))[0],)
    )
    off = "" if total else " disabled"
    notes = [
        "Ton choix n’est plus en mémoire%s: tout est coché de nouveau." % NB if lost else "",
        "Le niveau ou les exclusions ont changé. Relis la page avant d’enregistrer."
        if picked and picked.rules != rules
        else "",
        "" if total else "Coche au moins un jour." if days else "Aucun relevé pour l’instant.",
    ]
    form = (
        '<div class="wp-ev" data-c="%s"><section class="sl"><div><h2>Jours <small>%s</small></h2><div class="wp-picks" role="group" aria-label="Jours à garder">%s</div></div>'
        '<div><h2>Logiciels <small>%s</small></h2><div class="wp-picks" role="group" aria-label="Logiciels à garder">%s</div></div></section>'
        '<div class="ca"><button type="button" class="bt" data-go="/evenements?c=">Mettre à jour l’aperçu</button>'
        '<button type="button" class="bt" data-tab data-go="/export-evenements.json?voir=1&amp;c="%s>Voir le fichier entier</button>'
        '<button type="button" class="bt p" data-go="/export-evenements.json?c="%s>Enregistrer le fichier</button></div>'
        '<p class="wp-evp wp-everr" role="alert" hidden>Workprint ne répond pas. Vérifie que son icône est toujours près de l’horloge.</p></div>'
    ) % (remember(choice), num(len(days)), day_boxes, num(len(apps)), app_boxes, off, off)
    body = (
        '<div class="cc"><h1 class="ld"><mark>%s</mark> %s.</h1><p class="wp-evp">Ce fichier est fait pour un outil d’analyse%s: '
        "tes relevés un par un, avec l’heure exacte. Décoche ce que tu veux en retirer. Workprint l’enregistre sur cet "
        "ordinateur et ne l’envoie à personne%s: c’est toi qui décides à qui le donner.</p>%s</div>"
    ) % (
        plural(total, "événement") if total else "Rien",
        "dans ce fichier" if total else "à enregistrer",
        NB,
        NB,
        "".join('<p class="wp-evp" role="status">%s</p>' % note for note in notes if note),
    )
    body += form if days else ""
    if total:
        rows = "".join(
            '<tr><th scope="row">%s</th><td>%s</td><td>%s</td></tr>'
            % (
                label,
                ", ".join(
                    ["début et fin" if "end" in fields[k] else "heure", *(FIELDS[f] for f in fields[k] if f in FIELDS)]
                ),
                num(kinds[k]),
            )
            for k, label in KINDS.items()
            if kinds[k]
        )
        order = ("Titres des fenêtres", "Adresses des pages", "Sites contactés", "Boutons et champs", "Logiciels")
        part = E.recording(ctx.db, ctx.audit, choice)
        first = next(part).decode("utf-8").split("\n")[:9]
        part.close()
        body += (
            '<section class="zq-sc"><div class="zq-sh"><h2>Tous les textes du fichier</h2></div><p class="wp-evp">Relis-les avant de '
            "donner le fichier%s: un titre peut contenir le nom d’un client ou d’une personne. Les adresses e-mail, les dossiers et "
            "les numéros de 9 chiffres ou plus y sont déjà remplacés par [E-MAIL], [DOSSIER] et [NUMÉRO].</p>"
            '<div class="wp-evg">%s</div></section>'
            '<section class="zq-sc"><div class="zq-sh"><h2>Ce qui est écrit pour chaque événement</h2></div><table class="wp-evt">'
            '<thead><tr><th scope="col">Événements</th><th scope="col">Ce qui est écrit</th><th scope="col">Nombre</th></tr></thead>'
            "<tbody>%s</tbody></table></section>"
            '<section class="zq-sc"><div class="zq-sh"><h2>Les premières lignes</h2></div>'
            '<pre class="wp-evc" tabindex="0" aria-label="Les premières lignes du fichier">%s</pre></section>'
            '<section class="zq-sc"><div class="zq-sh"><h2>Jamais dans ce fichier</h2></div><ul class="zq-nv">%s</ul></section>'
        ) % (
            NB,
            "".join(_texts(title, texts[title]) for title in order if texts[title]),
            rows,
            esc("\n".join(first)),
            "".join('<li class="zq-ni">%s<span>%s</span></li>' % (S.NV, n) for n in NEVER),
        )
    return page("Événements bruts", "data", "data", body, script="events", banner=ctx.banner(), footer=ctx.footer())
