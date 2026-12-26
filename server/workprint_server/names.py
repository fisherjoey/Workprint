"""Noms à masquer (clients, patients, élèves…) : chaque nom de la liste devient [CLIENT] avant d'être écrit.

La liste est donnée par la personne qui utilise le PC, ou par celle qui le prépare. Elle est gardée dans
la base locale (table `names`) et n'en sort pas : ni export, ni journal, ni réseau. Un nom est reconnu :

- sans tenir compte des accents, des majuscules ni de ce qui sépare ses mots : « Côté Jean-Marc »,
  « COTE_Jean.Marc », « jeanmarccote@… », ni du codage d'une adresse (« C%C3%B4t%C3%A9 », « xn--ct-cja6b.ca ») ;
- dans les deux ordres : « Jean-Marc Côté » et « Côté, Jean-Marc » ;
- avec ou sans initiale (« Jean-Marc A. Côté ») ni forme juridique, « et » valant « & ». Les lettres d'une
  raison sociale (« Gestion R & L ») n'en sont pas : sans elles, « gestion et » deviendrait [CLIENT] ;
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
from functools import cached_property, lru_cache
from itertools import accumulate, dropwhile
from typing import NamedTuple

from .config import INVISIBLE

MARK = "[CLIENT]"
HOST_MARK = "client-masque"  # dans un nom de domaine, les crochets rendraient l'adresse illisible
MARKS = re.compile(r"(\[(?:IBAN|CARTE|N° SÉCU|CLIENT)\]|client-masque)")  # déjà masqué : jamais relu
MAX_NAMES = 20_000
MAX_LENGTH = 120
SHORT = 3  # moins de 3 lettres : à confirmer
COMMON_SHARE, COMMON_MIN_TITLES = 4, 40  # un nom vu dans plus d'un titre sur 4 (sur 40 titres au moins) : à confirmer
CODE = r"%(?:25)*[0-9A-Fa-f]{2}"  # « %20 » dans une adresse, « %2520 » si elle est codée deux fois
CODED = re.compile(f"(?:{CODE})+")
# Un mot d'un nom de domaine accentué, tel qu'il circule sur le réseau (63 caractères au plus) : « xn--ct-cja6b ».
PUNYCODE = re.compile(r"(?<![^\W_])xn--[a-z0-9-]{1,59}(?![^\W_]|-)", re.I)
ELISION = {"'", "’"}  # « L'Heureux », « D'Amours » : une lettre seule qui n'est pas une initiale
CUT = "[…]"  # à la fin d'un texte coupé puis raccourci par le masquage
LETTERS = str.maketrans({"œ": "oe", "æ": "ae", "ø": "o", "ł": "l", "đ": "d"})
# Facultatives dans un nom de la liste : « Mme Anne Roy » masque aussi « Roy, Anne », « Nordet inc. » aussi « Nordet ».
TITLES = {"m", "mr", "mrs", "ms", "mme", "mlle", "dr", "me"}
LEGAL = {
    "inc", "ltd", "ltee", "limited", "limitee", "llc", "llp", "corp", "senc", "sencrl",
    "sarl", "sas", "sasu", "eurl", "sci", "scp", "selarl", "snc", "srl", "gmbh",
}  # fmt: skip
LINKS = {"et", "and"}  # « Bois & Fils », « Bois et Fils », « Bois and Fils »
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
DELIMITERS = "\t;,"
# En-têtes reconnus dans un fichier CSV.
FAMILY = {"nom", "nom de famille", "last name", "lastname", "surname", "family name"}
GIVEN = {"prenom", "prenoms", "first name", "firstname", "given name"}
WHOLE = {
    "client", "clients", "nom client", "nom du client", "nom complet", "noms", "raison sociale", "societe", "entreprise",
    "nom et prenom", "prenom et nom", "denomination", "denomination sociale", "nom de l entreprise", "nom de la societe",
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


def _decode(m: re.Match) -> str:
    """« %C3%B4 » → « ô », suivi de caractères invisibles : les positions dans le texte ne changent pas."""
    codes = re.findall(CODE, m[0])
    raw = bytes(int(code[-2:], 16) for code in codes)
    try:
        text = raw.decode()
        sizes = [len(ch.encode()) for ch in text]
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
        sizes = [1] * len(text)
    ends = [0, *accumulate(sizes)]
    return "".join(
        ch + "\u200b" * (len("".join(codes[a:b])) - 1) for ch, a, b in zip(text, ends, ends[1:], strict=False)
    )


def _accents(m: re.Match) -> str:
    """« xn--ct-cja6b » → « côté », suivi de caractères invisibles : les positions ne changent pas."""
    try:
        text = m[0][4:].encode().decode("punycode")
    except UnicodeError:
        return m[0]
    return text + "\u200b" * (len(m[0]) - len(text))


class _Letters:
    """Les lettres et chiffres d'un texte, sans accents ni séparateurs, et l'endroit où il peut être coupé."""

    def __init__(self, text: str, base: int = 0, edges=()):
        self.source = text
        out: list[str] = []
        self.at: list[list[int]] = []  # début et fin de chaque lettre dans le texte
        self.cuts: list[int] = []  # débuts de mot, y compris après un chiffre ou à une majuscule
        self.gaps: list[int] = []  # débuts de mot après un vrai séparateur
        gap, edge, prev = True, False, ""
        for i, ch in enumerate(text):
            fold = _fold(ch)
            edge = edge or base + i in edges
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
                or edge
                or ch.isdigit() != prev.isdigit()
                or (ch.isupper() and (prev.islower() or text[i + 1 : i + 2].islower()))
            ):
                self.cuts.append(len(out))
            out += fold
            self.at += [[i, i + 1] for _ in fold]
            gap, edge, prev = False, False, ch
        self.text = "".join(out)
        self.cuts.append(len(out))

    def words(self) -> list[tuple[int, int]]:
        return list(zip(self.gaps, [*self.gaps[1:], len(self.text)], strict=False))

    def alone(self, a: int, b: int) -> str | None:
        """Ce qui suit une lettre seule (« . » pour « A. ») ; None pour un mot, un chiffre ou « L' »."""
        after = self.source[self.at[a][1] : self.at[a][1] + 1] if b - a == 1 and not self.text[a].isdigit() else "'"
        return None if after in ELISION else after

    def without_initials(self) -> _Letters | None:
        """Le même texte sans ses lettres seules : « Jean A. Roy » se lit aussi « Jean Roy ». None s'il n'en a pas."""
        words = [(a, b) for a, b in self.words() if self.alone(a, b) is None]
        if len(words) == len(self.gaps):
            return None
        out = _Letters("")
        out.cuts = []
        for a, b in words:
            shift = len(out.at) - a
            out.gaps.append(a + shift)
            out.cuts += [c + shift for c in self.cuts[bisect_left(self.cuts, a) : bisect_left(self.cuts, b)]]
            out.at += self.at[a:b]
        out.text = "".join(self.text[a:b] for a, b in words)
        out.cuts.append(len(out.text))
        return out


def _words(name: str) -> list[str]:
    letters = _Letters(name)
    return [letters.text[a:b] for a, b in letters.words()]


def _is_legal(words: list[str]) -> bool:
    """« SARL », ou « S.A.R.L. » lu lettre par lettre."""
    return "".join(words) in LEGAL and (len(words) == 1 or all(len(w) == 1 for w in words))


def _without_legal(words: list[str]) -> list[str]:
    while n := next((n for n in range(1, len(words)) if _is_legal(words[-n:])), 0):
        words = words[:-n]
    while n := next((n for n in range(1, len(words)) if _is_legal(words[:n])), 0):
        words = words[n:]
    return words


def _core(words: list[str]) -> list[str]:
    """Le nom sans forme juridique, ni civilité (« M. et Mme ») s'il reste alors un prénom et un nom."""
    words = _without_legal(words)
    rest = list(dropwhile(lambda w: w in TITLES or w in LINKS, words)) if words[:1] and words[0] in TITLES else words
    return rest if len(rest) > 1 else words


def _without_initials(name: str) -> list[str]:
    """« Roy, Jean A. » → « roy jean ». Une initiale a un point, ou suit une virgule : « Plan B Conseil » n'en a pas."""
    letters = _Letters(name)
    after = [(letters.text[a:b], letters.alone(a, b)) for a, b in letters.words()]
    return [word for word, ch in after if ch is None or (ch != "." and "," not in name)]


def _forms(name: str) -> set[tuple[str, ...]]:
    """Les façons d'écrire un nom de la liste, avant de changer l'ordre des mots."""
    words = _words(" et ".join(part for part in name.split("&") if _words(part)))
    forms = {tuple(words), tuple(_core(words))}
    if not LINKS.intersection(words) and _without_legal(words) == words:  # une personne, pas une raison sociale
        person = _without_initials(name)
        if len(person) > 1:  # « Roy, Jean A. » masque aussi « Jean Roy », mais « J. Roy » ne masque pas « Roy »
            forms |= {tuple(person), tuple(_core(person))}
    for form in list(forms):
        if LINKS.intersection(form[1:-1]):
            for link in ([], ["et"], ["and"]):
                inside = [w for word in form[1:-1] for w in (link if word in LINKS else [word])]
                forms.add((form[0], *inside, form[-1]))
    return forms


class Names:
    """Liste prête à l'emploi : le temps de recherche dépend du texte, pas du nombre de noms."""

    def __init__(self, names=()):
        self.names = tuple(names)
        # nom collé, dans chaque ordre possible -> (endroits où un séparateur est permis, nom de la liste)
        self._keys: dict[str, list[tuple[frozenset[int], str]]] = {}
        for name in self.names:
            for words in _forms(name):
                for i in range(len(words)):  # « Jean Marc Côté », « Marc Côté Jean », « Côté Jean Marc »
                    order = words[i:] + words[:i]
                    if i and (order[0] in LINKS or order[-1] in LINKS):  # « Fils, Bois et » ne s'écrit pas
                        continue
                    ends = [len("".join(order[:n])) for n in range(1, len(order))]
                    self._keys.setdefault("".join(order), []).append((frozenset(ends), name))
        self._longest = max(map(len, self._keys), default=0)

    def _find(self, letters: _Letters) -> list[tuple[int, int, str]]:
        found: list[tuple[int, int, str]] = []
        for i, a in enumerate(letters.cuts):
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
                b, name = best
                found.append((letters.at[a][0], letters.at[b - 1][1], name))
        return found

    def find(self, text: str, edges=()) -> list[tuple[int, int, str]]:
        """(début, fin, nom de la liste), dans l'ordre du texte : le nom le plus long à chaque début de mot.
        Un nom peut aussi commencer ou finir à un endroit de `edges`."""
        if not self._keys or not text:
            return []
        found, base = set(), 0
        for i, part in enumerate(MARKS.split(text)):
            if i % 2 == 0:
                plain = CODED.sub(_decode, part)
                domains = [m.span() for m in PUNYCODE.finditer(plain)]
                starts = [start for start, _ in domains]
                # le texte tel quel ou décodé, avec ou sans ses lettres seules : un nom est masqué si une lecture le montre
                for reading in {part, plain, PUNYCODE.sub(_accents, plain)}:
                    letters = _Letters(reading, base, edges)
                    short = letters.without_initials()
                    for a, b, name in self._find(letters) + (self._find(short) if short else []):
                        for k in {bisect_right(starts, a) - 1, bisect_left(starts, b) - 1} - {-1}:
                            start, end = domains[k]
                            if a < end:  # un mot codé est masqué en entier : le reste trahirait le nom
                                a, b = min(a, start), max(b, end)
                        found.add((base + a, base + b, name))
            base += len(part)
        return sorted(found)

    def _spans(self, text: str, edges) -> list[tuple[int, int]]:
        """Ce qui est à masquer, sans chevauchement."""
        spans: list[tuple[int, int]] = []
        shared = []
        last = ""
        for a, b, name in sorted(self.find(text, edges), key=lambda f: (f[0], -f[1])):
            if not spans or a >= spans[-1][1]:
                spans.append((a, b))
                last = name
            elif b > spans[-1][1] and name != last:
                shared.append((a, b))
        for a, b in shared:  # « Marc Roy Tremblay » : un autre nom commence dans le premier
            i, j = bisect_right(spans, (a, len(text))) - 1, bisect_left(spans, (b,))
            ends, starts = [s[1] for s in spans[i:j]], [s[0] for s in spans[i + 1 : j]] + [b]
            if any(ch.isalnum() for end, start in zip(ends, starts, strict=True) for ch in text[end:start]):
                spans[i:j] = [(spans[i][0], max(b, ends[-1]))]  # il en restait un morceau en clair : une seule marque
        return spans

    def mask(self, text: str, mark: str = MARK) -> str:
        return self.mask_pieces([text], mark)[0]

    def mask_pieces(self, pieces: list[str], mark: str = MARK) -> list[str]:
        """Textes qui se suivent (frappe coupée par une pause ou un clic) : un nom à cheval sur plusieurs est masqué
        dans le premier et ôté des suivants."""
        whole = "".join(pieces)
        found = self._spans(whole, set(accumulate(map(len, pieces))) if len(pieces) > 1 else ())
        out: list[str] = []
        base = k = 0
        for piece in pieces:
            end, last, text = base + len(piece), base, ""
            while k < len(found) and found[k][0] < end:
                a, b = found[k]
                if a >= base:
                    text += whole[last:a] + mark
                last = min(b, end)
                if b > end:
                    break
                k += 1
            out.append(text + whole[last:end])
            base = end
        return out

    @cached_property
    def _sorted(self) -> list[str]:
        return sorted(self._keys)

    def mask_end(self, text: str) -> str:
        """Texte coupé avant que la liste soit connue : le début d'un nom, resté tout à la fin, est masqué aussi."""
        end = MARKS.split(text)[-1]
        letters = _Letters(CODED.sub(_decode, end))
        for a in letters.cuts[:-1]:
            start = letters.text[a:]
            if len(start) < SHORT:  # une ou deux lettres : le début de presque n'importe quoi
                break
            i = bisect_left(self._sorted, start)
            if i < len(self._sorted) and self._sorted[i].startswith(start):
                return text[: len(text) - len(end) + letters.at[a][0]] + MARK
        return text


# -- liste collée ou fichier ------------------------------------------------------------------------
def _is_name(cell: str) -> bool:
    return "@" not in cell and any(ch.isalpha() for ch in cell) and len("".join(_words(cell))) > 1


class NameList(NamedTuple):
    names: list[str]
    pairs: list[str]  # faits de deux colonnes sans titre, les plus douteux d'abord : à confirmer
    ignored: int  # lignes sans nom
    read: list[str]  # titres des colonnes lues
    left: list[str]  # et de celles laissées de côté


def _cells(line: str, delimiter: str, number: int) -> list[str]:
    try:
        return [" ".join(INVISIBLE.sub("", c).split()) for c in next(csv.reader([line], delimiter=delimiter))]
    except (csv.Error, StopIteration) as exc:
        raise ValueError("Ligne %d illisible." % number) from exc


def _columns(titles: list[str]) -> list[tuple[int, ...]]:
    """Colonnes à lire : « Nom » avec « Prénom », ou « Client » ; aucune si ce ne sont pas des titres connus."""
    heads = [" ".join(_words(t)) for t in titles]
    family, given, whole = ([i for i, h in enumerate(heads) if h in g] for g in (FAMILY, GIVEN, WHOLE))
    return [(i, *given[k : k + 1]) for k, i in enumerate(family)] + [(i,) for i in whole]


def parse_names(text: str) -> NameList:
    """Lit une liste collée, un fichier texte ou CSV : un nom par ligne, ou un tableau avec ses titres de colonnes.

    Sans titres, « Roy ; Jean » est peut-être un nom et un prénom, mais « Nordet ; Laval » un client et sa ville :
    c'est à la personne de le dire (`pairs`). Au-delà de deux colonnes, la liste est refusée. Deviner la mauvaise
    colonne laisserait des noms en clair sans le dire.
    """
    lines = [(n, line) for n, line in enumerate(text.lstrip("\ufeff").splitlines(), 1) if line.strip()]
    if not lines:
        return NameList([], [], 0, [], [])
    for delimiter in [d for d in DELIMITERS if d in lines[0][1]] or [","]:
        titles = _cells(lines[0][1], delimiter, lines[0][0])
        columns = _columns(titles)
        if columns:
            del lines[0]
            break
    if not columns or len(titles) == 1:  # sans titres, ou une seule colonne : un nom par ligne
        titles, columns = [], []
    names: dict[str, None] = {}
    pairs: dict[str, None] = {}
    ignored = 0
    for number, line in lines:
        if columns:
            cells = _cells(line, delimiter, number)
            if any(cells[len(titles) :]):
                raise ValueError(
                    "Ligne %d\u202f: plus de colonnes que de titres. Un texte qui contient le séparateur s’écrit entre "
                    "guillemets." % number
                )
            found = [", ".join(cells[i] for i in cols if i < len(cells) and _is_name(cells[i])) for cols in columns]
            found = [name for name in found if name]
        else:
            split = next((d for d in DELIMITERS if d in line), ",")
            cells = [c for c in _cells(line, split, number) if _is_name(c)]
            if len(cells) > 2:
                raise ValueError(
                    "Ligne %d\u202f: trop de colonnes. Garde le nom, ou le nom et le prénom, ou ajoute une première ligne "
                    "avec le titre des colonnes (Nom, Prénom…). Un nom qui contient des virgules s’écrit entre guillemets."
                    % number
                )
            found = [", ".join(cells)] if cells else []
            if len(cells) == 2 and not _is_legal(_words(cells[1])):  # « Toitures Nordet, inc. » est un seul nom
                pairs[found[0]] = None
        if any(len(name) > MAX_LENGTH for name in found):
            raise ValueError("Ligne %d\u202f: plus de %d caractères, ce n’est pas un nom." % (number, MAX_LENGTH))
        ignored += not found
        names.update(dict.fromkeys(found))
    used = {i for cols in columns for i in cols}
    return NameList(
        list(names),
        sorted(pairs, key=lambda name: -len(_words(name))),
        ignored,
        [t for i, t in enumerate(titles) if i in used],
        [t for i, t in enumerate(titles) if t and i not in used],
    )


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
        forms = _forms(name)
        if any(len("".join(words)) < SHORT for words in forms):
            out[name] = "trop court"
        elif any(all(word in _common() for word in words) for words in forms):
            out[name] = "mot courant"
    if len(titles) >= COMMON_MIN_TITLES:
        listed = Names(names)
        seen = Counter(name for title in titles for name in {f[2] for f in listed.find(title)})
        for name, n in seen.items():
            if n * COMMON_SHARE > len(titles):
                out.setdefault(name, "dans %d titres sur %d" % (n, len(titles)))
    return out
