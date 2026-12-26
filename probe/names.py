"""What may be kept of the texts a program gives for a control: its label, its identifier, its class.

A label is what is written on a button or beside a field. The name Windows gives is often something else: the text
of a row, a client, a file. Such a name is never kept. At most its shape is: "Aa, Aa" for "Juniper, Ann".
"""

from __future__ import annotations

import re
from collections.abc import Iterable

# The control types of Windows, in words
TYPES = {
    50000 + i: word
    for i, word in enumerate(
        (
            "button", "calendar", "check_box", "combo_box", "edit", "hyperlink", "image", "list_item", "list", "menu",
            "menu_bar", "menu_item", "progress_bar", "radio_button", "scroll_bar", "slider", "spinner", "status_bar",
            "tab", "tab_item", "text", "tool_bar", "tool_tip", "tree", "tree_item", "custom", "group", "thumb",
            "data_grid", "data_item", "document", "split_button", "window", "pane", "header", "header_item", "table",
            "title_bar", "separator", "semantic_zoom", "app_bar",
        )
    )
}  # fmt: skip
# Types whose name is a label. For the others (rows, cells, links, texts) it is content.
NAMED = frozenset(
    ("button", "check_box", "combo_box", "edit", "header_item", "menu_item", "radio_button", "split_button", "tab_item")
)
MAX_LENGTH = 80

INVISIBLE = re.compile(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ud800-\udfff]+")
CONTROL_CHARACTER = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")
LONG_NUMBER = re.compile(r"[0-9](?:[^0-9A-Za-z]{0,2}[0-9]){8,}")
# An address, a folder, a file: never the label of a control
DATA = re.compile(r"@|%40|(?<![A-Za-z])[A-Za-z]:[\\/]|\\\\|/(?:home|Users)/|\.[A-Za-z0-9]{2,5}(?![A-Za-z0-9])")
# "MyProgram.Views.OrderLine": a programmer forgot to give a label, and the program answers with the name of its part
PART_OF_A_PROGRAM = re.compile(r"\w+(?:[.+]\w+){2,}")
# What toolkits call a field that got no label: it says what the field is, not which one
UNNAMED_FIELD = frozenset(("control", "dropdown", "editingcontrol", "editor", "field", "textbox", "textfield"))
# Could be a client, a person, a file number. It may be a good label all the same: it counts, but is not shown.
LOOKS_LIKE_DATA = re.compile(
    r"[0-9]{3}|\w, ?\w|\b[A-Z]\. ?[A-Z]"
    r"|\b(?:Mr|Mrs|Ms|Miss|Dr|Mme|Mlle|Inc|Ltd|Lt[ée]e|LLC|LLP|Corp|Holdings)\b"
)
PARTS_OF_A_TITLE = re.compile(r" [-–—|] |[,:*()\[\]{}<>\"«»]")
IDENTIFIER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]*")
DRAWN_AT_RANDOM = re.compile(r"[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}")
NOT_AN_IDENTIFIER = frozenset(("0", "65535", "4294967295"))  # what Windows gives when there is none


def _tidy(text: str | None) -> str:
    return " ".join(CONTROL_CHARACTER.sub(" ", INVISIBLE.sub("", text or "")).split())


def shape(text: str) -> str:
    """What a text looks like, without its letters or how many there are: "Order 1001, Ann" gives "Aa 0, Aa"."""
    signs = ("0" if c.isdigit() else "A" if c.isupper() else "a" if c.isalpha() else c for c in _tidy(text))
    return re.sub(r"([0Aa])\1+", r"\1", "".join(signs))[:40].strip()


def label(kind: str, name: str | None, value: str | None = "") -> tuple[str | None, str | None]:
    """(the label, None), or (None, why there is none): none, content, not_checked, generic or data.
    `value`: what the field holds. None if that could not be read: then its name may be its content.
    """
    text = _tidy(name)
    if not text:
        return None, "none"
    if kind not in NAMED or (value and text == _tidy(value)):
        return None, "content"
    if value is None and kind in ("edit", "combo_box"):
        return None, "not_checked"
    if not re.search(r"\w", text) or _generic(kind, text) or PART_OF_A_PROGRAM.fullmatch(text):
        return None, "generic"
    if len(text) > MAX_LENGTH or DATA.search(text) or LONG_NUMBER.search(text):
        return None, "data"
    return text, None


def _generic(kind: str, text: str) -> bool:
    """A button called "Button". The same word can be a real label elsewhere: the menu "Edit", the button "Calendar"."""
    word = text.lower().replace(" ", "")
    return word == kind.replace("_", "") or (kind in ("edit", "combo_box") and word in UNNAMED_FIELD)


def shown(kind: str, text: str, titles: Iterable[str]) -> str:
    """A label (or an "identifier") as the report shows it: only its shape if it looks like data.
    `titles`: every title the program had during the test. They often name the client.
    """
    if any(_from_title(kind, text.lower(), _tidy(title).lower()) for title in titles):
        return shape(text)
    if kind == "identifier":
        return text
    last_files = kind == "menu_item" and re.match(r"\W*[0-9]", text)  # "1 Return of Ann"
    return shape(text) if kind == "tab_item" or last_files or LOOKS_LIKE_DATA.search(text) else text


def _from_title(kind: str, name: str, title: str) -> bool:
    if len(_words(name) & _words(title)) >= 2:  # in any order: "Ann Juniper" for "Juniper, Ann"
        return True
    if kind == "identifier":  # "frmOptions" and the title "Options": a programmer wrote both
        return False
    parts = (part.strip() for part in PARTS_OF_A_TITLE.split(title))
    return (len(name) >= 4 and name in title) or any(len(part) >= 4 and part in name for part in parts)


def _words(text: str) -> set[str]:
    return {word for word in re.split(r"[\W_]+", text) if len(word) >= 3}


def identifier(text: str | None, hwnd: int) -> str | None:
    """The identifier a program gives a control, if it will be the same tomorrow. `hwnd`: the number of its window."""
    text = (text or "").strip()
    if len(text) > MAX_LENGTH or not IDENTIFIER.fullmatch(text) or text in NOT_AN_IDENTIFIER:
        return None
    if hwnd and text.lower().lstrip("0") in (str(hwnd), f"{hwnd:x}"):
        return None
    return None if DRAWN_AT_RANDOM.search(text) or LONG_NUMBER.search(text) else text


def class_name(text: str | None) -> str | None:
    """The kind of window, which tells the toolkit. What comes after it can hold the name of a program or a thread."""
    found = re.match(r"[#A-Za-z_][\w.#-]{0,59}", (text or "").partition(".app.")[0], re.ASCII)
    return found[0] if found else None
