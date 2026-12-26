"""Noms à masquer (clients, patients, élèves…) : chaque nom de la liste devient [CLIENT] avant d'être écrit.

La liste est donnée par la personne qui utilise le PC, ou par celle qui le prépare. Elle est gardée dans
la base locale (table `names`) et n'en sort pas : ni export, ni journal, ni réseau. Un nom est reconnu :

- sans tenir compte des accents, des majuscules ni de ce qui sépare ses mots : « Côté Jean-Marc »,
  « COTE_Jean.Marc », « jeanmarccote@… » ;
- dans les deux ordres : « Jean-Marc Côté » et « Côté, Jean-Marc » ;
- en entier seulement : « Martin » ne touche ni « Martinique » ni « Martins ». Un chiffre ou une majuscule
  au milieu d'un mot le coupe : « Martin2024.pdf » et « FactureMartin » sont masqués.

Un nom absent de la liste, abrégé ou mal orthographié n'est pas masqué.
"""

from __future__ import annotations

import csv
import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter
from functools import lru_cache

from .config import INVISIBLE

MARK = "[CLIENT]"
HOST_MARK = "client-masque"  # dans un nom de domaine, les crochets rendraient l'adresse illisible
MARKS = re.compile(r"(\[(?:IBAN|CARTE|N° SÉCU|CLIENT)\]|client-masque)")  # déjà masqué : jamais relu
MAX_NAMES = 20_000
MAX_LENGTH = 120
SHORT = 3  # moins de 3 lettres : à confirmer
COMMON_SHARE, COMMON_MIN_TITLES = 4, 40  # un nom vu dans plus d'un titre sur 4 (sur 40 titres au moins) : à confirmer
LETTERS = str.maketrans({"œ": "oe", "æ": "ae", "ø": "o", "ł": "l", "đ": "d"})
# Facultatives dans un nom de la liste : « Mme Anne Roy » masque aussi « Roy, Anne », « Nordet inc. » aussi « Nordet ».
TITLES = {"m", "mr", "mrs", "ms", "mme", "mlle", "dr", "me"}
LEGAL = {
    "inc", "ltd", "ltee", "limited", "limitee", "llc", "llp", "corp", "senc", "sencrl",
    "sarl", "sas", "sasu", "eurl", "sci", "scp", "selarl", "snc", "gmbh",
}  # fmt: skip
# Mots si fréquents dans les titres qu'un nom fait de ces seuls mots est à confirmer (avec ceux du catalogue).
COMMON = """
    le la les un une des du de et ou en au aux par pour sur avec sans mon ma mes ton ta tes son sa ses nos vos
    notre votre tout tous bon bonne bonjour merci nouveau nouvelle nouvel dossier dossiers document documents
    fichier fichiers facture factures devis commande commandes contrat contrats rapport rapports compte comptes
    client clients nom noms fournisseur fournisseurs banque budget impot impots taxe taxes paie bilan courriel
    courriels message messages mail boite reception envoi accueil page feuille classeur liste tableau note notes
    suivi projet projets service services societe entreprise cabinet bureau maison ville rue paris montreal
    quebec canada france carte iban janvier fevrier mars avril mai juin juillet aout septembre octobre novembre
    decembre lundi mardi mercredi jeudi vendredi samedi dimanche jour mois annee copie version final finale the
    a an of and or to in on for with by new file files folder home inbox sent draft invoice invoices order
    orders tax return returns report account accounts bank customer statement letter payroll summary list sheet
    book copy january february march april may june july august october december monday tuesday wednesday
    thursday friday saturday sunday pdf doc docx xls xlsx csv txt zip www com net org http https web app
"""
# En-têtes reconnus dans un fichier CSV.
FAMILY = {"nom", "nom de famille", "last name", "lastname", "surname", "family name"}
GIVEN = {"prenom", "prenoms", "first name", "firstname", "given name"}
WHOLE = {
    "client", "clients", "nom client", "nom du client", "nom complet", "noms", "raison sociale", "societe", "entreprise",
    "name", "names", "full name", "client name", "customer", "customer name", "company", "company name", "organization",
}  # fmt: skip


# -- lecture d'un texte ----------------------------------------------------------------------------
@lru_cache(maxsize=4096)
def _fold(ch: str) -> str:
    """« É » → « e », « Œ » → « oe » ; un accent seul ou un caractère invisible → rien ; un séparateur → une espace."""
    if unicodedata.combining(ch) or INVISIBLE.match(ch):
        return ""
    plain = unicodedata.normalize("NFKD", ch).casefold().translate(LETTERS)
    return "".join(c for c in plain if c.isalnum()) or " "


class _Letters:
    """Les lettres et chiffres d'un texte, sans accents ni séparateurs, et l'endroit où il peut être coupé."""

    def __init__(self, text: str):
        out: list[str] = []
        self.at: list[list[int]] = []  # début et fin de chaque lettre dans le texte
        self.cuts: list[int] = []  # débuts de mot, y compris après un chiffre ou à une majuscule
        self.gaps: list[int] = []  # débuts de mot après un vrai séparateur
        gap, prev = True, ""
        for i, ch in enumerate(text):
            fold = _fold(ch)
            if not fold:
                if self.at and self.at[-1][1] == i:
                    self.at[-1][1] = i + 1  # l'accent part avec sa lettre
                continue
            if fold == " ":
                gap = True
                continue
            if gap:
                self.gaps.append(len(out))
            if (
                gap
                or ch.isdigit() != prev.isdigit()
                or (ch.isupper() and (prev.islower() or text[i + 1 : i + 2].islower()))
            ):
                self.cuts.append(len(out))
            out += fold
            self.at += [[i, i + 1] for _ in fold]
            gap, prev = False, ch
        self.text = "".join(out)
        self.cuts.append(len(out))


def _words(name: str) -> list[str]:
    letters = _Letters(name)
    return [letters.text[a:b] for a, b in zip(letters.gaps, [*letters.gaps[1:], len(letters.text)], strict=True)]


def _core(words: list[str]) -> list[str]:
    """Le nom sans forme juridique, ni civilité s'il reste alors un prénom et un nom."""
    end = len(words)
    while end > 1 and words[end - 1] in LEGAL:
        end -= 1
    return words[1 if end > 2 and words[0] in TITLES else 0 : end]


class Names:
    """Liste prête à l'emploi : le temps de recherche dépend du texte, pas du nombre de noms."""

    def __init__(self, names=()):
        self.names = tuple(names)
        # nom collé, dans chaque ordre possible -> (endroits où un séparateur est permis, nom de la liste)
        self._keys: dict[str, list[tuple[frozenset[int], str]]] = {}
        for name in self.names:
            full = _words(name)
            for words in {tuple(full), tuple(_core(full))}:
                for i in range(len(words)):  # « Jean Marc Côté », « Marc Côté Jean », « Côté Jean Marc »
                    order = words[i:] + words[:i]
                    ends = [len("".join(order[:n])) for n in range(1, len(order))]
                    self._keys.setdefault("".join(order), []).append((frozenset(ends), name))
        self._longest = max(map(len, self._keys), default=0)

    def _find(self, text: str) -> list[tuple[int, int, str]]:
        """(début, fin, nom de la liste) ; le nom le plus long l'emporte."""
        found: list[tuple[int, int, str]] = []
        letters = _Letters(text)
        done = 0
        for i, a in enumerate(letters.cuts):
            if a < done:
                continue
            best = None
            for b in letters.cuts[i + 1 : i + 1 + self._longest]:
                if b - a > self._longest:
                    break
                for allowed, name in self._keys.get(letters.text[a:b], ()):
                    inside = letters.gaps[bisect_right(letters.gaps, a) : bisect_left(letters.gaps, b)]
                    if all(gap - a in allowed for gap in inside):
                        best = (b, name)
                        break
            if best:
                done, name = best
                found.append((letters.at[a][0], letters.at[done - 1][1], name))
        return found

    def find(self, text: str) -> list[tuple[int, int, str]]:
        if not self._keys or not text:
            return []
        found, base = [], 0
        for i, part in enumerate(MARKS.split(text)):
            if i % 2 == 0:
                found += [(base + a, base + b, name) for a, b, name in self._find(part)]
            base += len(part)
        return found

    def mask(self, text: str, mark: str = MARK) -> str:
        return self.mask_pieces([text], mark)[0]

    def mask_pieces(self, pieces: list[str], mark: str = MARK) -> list[str]:
        """Textes qui se suivent (frappe coupée par une pause) : un nom à cheval sur plusieurs est masqué dans
        le premier et ôté des suivants."""
        whole = "".join(pieces)
        found = self.find(whole)
        out: list[str] = []
        base = k = 0
        for piece in pieces:
            end, last, text = base + len(piece), base, ""
            while k < len(found) and found[k][0] < end:
                a, b, _ = found[k]
                if a >= base:
                    text += whole[last:a] + mark
                last = min(b, end)
                if b > end:
                    break
                k += 1
            text += whole[last:end]
            out.append(self.mask(text, mark) if len(pieces) > 1 else text)  # un nom que la jonction aurait caché
            base = end
        return out


# -- liste collée ou fichier ------------------------------------------------------------------------
def _is_name(cell: str) -> bool:
    return "@" not in cell and any(ch.isalpha() for ch in cell) and len("".join(_words(cell))) > 1


def parse_names(text: str) -> tuple[list[str], int]:
    """(noms, lignes ignorées) d'une liste collée, d'un fichier texte ou CSV.

    Un nom par ligne, ou deux colonnes « nom ; prénom ». Avec plus de colonnes, il faut une ligne d'en-tête
    (« Nom ; Prénom ; Ville ») : deviner la mauvaise colonne laisserait des noms en clair sans le dire.
    """
    text = text.lstrip("\ufeff")
    delimiter = "\t" if "\t" in text else ";" if ";" in text else ","
    names: dict[str, None] = {}
    ignored = 0
    columns: list[tuple[int, ...]] | None = None
    first = True
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            cells = [" ".join(INVISIBLE.sub("", c).split()) for c in next(csv.reader([line], delimiter=delimiter))]
        except (csv.Error, StopIteration) as exc:
            raise ValueError("Ligne %d illisible." % number) from exc
        if first:
            first = False
            heads = [" ".join(_words(c)) for c in cells]
            family, given, whole = ([i for i, h in enumerate(heads) if h in g] for g in (FAMILY, GIVEN, WHOLE))
            if family or whole:
                columns = [tuple(family[:1] + given[:1])] if family else []
                columns += [(i,) for i in whole]
                continue
        if columns is not None:
            found = [", ".join(cells[i] for i in cols if i < len(cells) and _is_name(cells[i])) for cols in columns]
            found = [name for name in found if name]
        else:
            cells = [c for c in cells if _is_name(c)]
            if len(cells) > 2:
                raise ValueError(
                    "Ligne %d\u202f: trop de colonnes. Garde le nom, ou le nom et le prénom, ou ajoute une première ligne "
                    "avec le titre des colonnes (Nom, Prénom…). Un nom qui contient des virgules s’écrit entre guillemets."
                    % number
                )
            found = [", ".join(cells)] if cells else []
        if any(len(name) > MAX_LENGTH for name in found):
            raise ValueError("Ligne %d\u202f: plus de %d caractères, ce n’est pas un nom." % (number, MAX_LENGTH))
        ignored += not found
        names.update(dict.fromkeys(found))
    return list(names), ignored


@lru_cache(maxsize=1)
def _common() -> set[str]:
    from .labeling import load_catalog

    catalog = load_catalog()
    labels = [v[0] for kind in ("apps", "domains", "title_keywords") for v in catalog.get(kind, {}).values()]
    return set(COMMON.split()).union(*(_words(label) for label in labels))


def doubts(names: list[str], titles: list[str]) -> dict[str, str]:
    """Noms à confirmer, et pourquoi : ils masqueraient des mots ordinaires ou presque tous les titres."""
    out: dict[str, str] = {}
    for name in names:
        words = _core(_words(name))
        if len("".join(words)) < SHORT:
            out[name] = "trop court"
        elif all(word in _common() for word in words):
            out[name] = "mot courant"
    if len(titles) >= COMMON_MIN_TITLES:
        listed = Names(names)
        seen = Counter(name for title in titles for name in {f[2] for f in listed.find(title)})
        for name, n in seen.items():
            if n * COMMON_SHARE > len(titles):
                out.setdefault(name, "dans %d titres sur %d" % (n, len(titles)))
    return out
