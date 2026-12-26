"""One look at one control: what the program told Windows about it, and whether that is enough to know it again.

`Element` holds what Windows answered. It stays in the memory of the thread that asked. `Look` is what is kept.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

from .names import class_name, identifier, label

CLEAR = "clear"  # a label or an identifier: we could say which control it was, unless others have the same (report.py)
ROW = "row"  # only which list or grid, not which line or cell
KIND = "kind"  # only what sort of control: a button, a field...
NOTHING = "nothing"  # only the window, or a big part of it
NO_ANSWER = "no_answer"  # too slow, or an error

# Types that hold other controls, or say nothing. A small one can still be a control: many toolkits do that.
VAGUE = frozenset(
    (
        "app_bar", "custom", "data_grid", "document", "group", "header", "image", "list", "menu", "menu_bar", "other",
        "pane", "semantic_zoom", "separator", "status_bar", "tab", "table", "title_bar", "tool_bar", "tree", "window",
    )
)  # fmt: skip
LISTS = frozenset(("data_grid", "list", "table", "tree"))
# Drawn by Windows around every window, even one that shows none of its own controls: it proves nothing
FRAME = frozenset(("scroll_bar", "title_bar"))
# WPF answers with the text or the picture inside a button. What was clicked is the button.
INSIDE = frozenset(("image", "text"))
COMMANDS = frozenset(
    (
        "button", "check_box", "combo_box", "data_item", "edit", "header_item", "hyperlink", "list_item", "menu_item",
        "radio_button", "split_button", "tab_item", "tree_item",
    )
)  # fmt: skip
# The biggest size of a single field or button, on a screen without scaling
MAX_SIZE = (600, 80)


@dataclass(frozen=True, slots=True)
class Element:
    """What Windows answered. Can hold content: never kept, written or shown."""

    type: str
    name: str = field(default="", repr=False)
    automation_id: str = field(default="", repr=False)
    class_name: str = field(default="", repr=False)
    framework: str = ""
    hwnd: int = 0
    size: tuple[int, int] = (0, 0)
    password: bool = False


@dataclass(frozen=True, slots=True)
class Look:
    outcome: str
    type: str = "other"
    name: str | None = None  # the label. report.py replaces it by its shape if it looks like data
    name_is_shape: bool = False
    automation_id: str | None = None
    parent: str | None = None  # identifier of the list or panel that holds it
    area: str | None = None  # identifier of the big part of the window that answered instead of a control
    class_name: str | None = None
    framework: str | None = None
    why_no_name: str | None = None
    up: int = 0  # how many steps above what Windows gave
    has_name: bool = False
    has_id: bool = False
    has_type: bool = False
    otherwise: str = KIND  # the outcome without its label and identifier
    shared: bool = False  # several controls had this label or identifier, so that is all we have (report.py)


def pick(chain: Sequence[Element]) -> int:
    """Which one of the chain was used: 0, or the control one or two steps above the text that Windows gave."""
    if chain and chain[0].type in INSIDE:
        return next((i for i, e in enumerate(chain[:3]) if e.type in COMMANDS), 0)
    return 0


def describe(
    chain: Sequence[Element], windows: Collection[int], *, value: str | None = "", scale: float = 1.0
) -> Look | None:
    """Judges a control. `chain`: what Windows answered, then what holds it, up to its window.
    `windows`: the numbers of that window, and of the small one that a menu or a list opened.
    `value`: what the field holds; None if that could not be read.

    None when it must not be counted: a password field, or the frame of the window.
    """
    if any(e.type in FRAME for e in chain) or any(e.password for e in chain[:3]):
        return None
    if not chain:
        return Look(NOTHING)
    up = pick(chain)
    own = chain[up]
    seen = {"type": own.type, "class_name": class_name(own.class_name), "framework": own.framework or None, "up": up}
    holders = ((e.type, identifier(e.automation_id, e.hwnd)) for e in chain[up + 1 :] if not _is_window(e, windows))
    parent_type, parent = next((h for h in holders if h[1]), (None, None))

    own_id = identifier(own.automation_id, own.hwnd)
    wide, high = own.size
    big = own.type in VAGUE and (wide > MAX_SIZE[0] * scale or high > MAX_SIZE[1] * scale)
    if _is_window(own, windows) or big:
        return Look(NOTHING, **seen, parent=parent, area=own_id)

    # A box to tick in a list is a line of that list: it is named after its text
    line = own.type in ("check_box", "radio_button") and any(e.type in LISTS for e in chain[up + 1 :])
    name, why = label("list_item" if line else own.type, own.name, value)
    otherwise = ROW if parent_type in LISTS else NOTHING if own.type in VAGUE else KIND
    return Look(
        CLEAR if name or own_id or parent_type == "combo_box" else otherwise,
        **seen,
        otherwise=otherwise,
        parent=parent,
        name=name,
        automation_id=own_id,
        why_no_name=why,
        has_name=name is not None,
        has_id=own_id is not None,
        has_type=own.type not in VAGUE,
    )


def _is_window(element: Element, windows: Collection[int]) -> bool:
    return element.type == "window" or (element.hwnd != 0 and element.hwnd in windows)
