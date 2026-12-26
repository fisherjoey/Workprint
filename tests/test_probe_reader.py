"""What the probe asks Windows about one control, with an invented Windows behind it. Real ones: test_probe_windows.py."""

from types import SimpleNamespace

import pytest

from probe.desktop import Desktop
from probe.look import CLEAR, KIND, NOTHING
from probe.names import TYPES
from probe.reader import HAS_VALUE, VALUE, Reader
from probe.watch import Job, Window

NUMBERS = {word: number for number, word in TYPES.items()}
ORDERS = Window(900, "demo.exe", "Orders", "Demo", 900)
DIALOG = Window(901, "demo.exe", "Options", "Demo", 901)


class Raw:
    """A control as Windows gives it. `value`: what the field holds, None for "I have none", or an error."""

    CachedAutomationId, CachedClassName, CachedFrameworkId, CachedIsPassword = "", "Edit", "Win32", False
    CachedProcessId, CachedNativeWindowHandle = 777, 0

    def __init__(self, type, name="", value="", place=(150, 60, 350, 84), **more):
        self.CachedControlType, self.CachedName, self.value = NUMBERS[type], name, value
        self.CachedBoundingRectangle = SimpleNamespace(
            **dict(zip(("left", "top", "right", "bottom"), place, strict=True))
        )
        self.__dict__.update(more)

    def GetCurrentPropertyValue(self, what):
        if isinstance(self.value, Exception):
            raise self.value
        return {HAS_VALUE: self.value is not None, VALUE: self.value or ""}[what]

    def GetRuntimeId(self):
        return 42, 7


def read(raw, kind="click", then=ORDERS, scale=1.0):
    """`then`: the window that is under the mouse, or in front, when the answer has come."""
    reader = Reader.__new__(Reader)  # without Windows
    reader.wanted, reader._identifiers = None, {900: "frmOrder"}
    reader.mod = SimpleNamespace(tagPOINT=lambda x, y: (x, y))
    reader.uia = SimpleNamespace(
        ElementFromPointBuildCache=lambda point, wanted: raw, GetFocusedElementBuildCache=lambda wanted: raw
    )
    reader.walker = SimpleNamespace(GetParentElementBuildCache=lambda element, wanted: None)

    def now(*where):
        return then if then and then.app == where[-1] else None

    reader.desktop = SimpleNamespace(at=now, front=now, scale=lambda hwnd: scale, corner=lambda hwnd: (20, 30))
    return reader.read(Job(kind, ORDERS, kind, 200, 70))


@pytest.mark.parametrize("kind", ["edit", "combo_box"])
@pytest.mark.parametrize(
    ("value", "outcome", "why"),
    [
        ("Ann Juniper", KIND, "content"),
        (OSError("too slow"), KIND, "not_checked"),
        (None, KIND, "not_checked"),  # the program does not offer it
        ("", CLEAR, None),
        ("12 lamps", CLEAR, None),
    ],
)
def test_the_name_of_a_field_is_kept_only_when_we_know_it_is_not_what_it_holds(kind, value, outcome, why):
    look = read(Raw(kind, "Ann Juniper", value)).look
    assert (look.outcome, look.name, look.why_no_name) == (outcome, None if why else "Ann Juniper", why)


def test_the_content_of_a_password_field_is_never_asked_for():
    raw = Raw("edit", "Password", CachedIsPassword=True)
    raw.GetCurrentPropertyValue = lambda what: pytest.fail("asked")
    assert read(raw).look is None


def test_the_size_of_a_control_is_compared_with_the_scale_of_the_screen():
    field = Raw("pane", place=(0, 0, 630, 36), CachedAutomationId="txtClient")
    assert read(field).look.outcome == NOTHING
    assert read(field, scale=1.5).look.outcome == CLEAR


@pytest.mark.parametrize("then", [DIALOG, Window(5, "mail.exe", "Inbox"), None])
def test_an_answer_that_comes_after_the_window_has_gone_is_about_something_else(then):
    got = read(Raw("button", "Reply to Ann Juniper"), then=then)
    assert (got.look, got.problem) == (None, "gone")


def test_the_keyboard_of_another_program_is_not_looked_at():
    got = read(Raw("edit"), kind="focus", then=Window(5, "mail.exe", "Inbox"))
    assert (got.look, got.problem) == (None, None)
    assert read(Raw("edit"), kind="focus", then=DIALOG).look  # another window of the same program


def test_a_place_is_counted_from_the_corner_of_the_window():
    assert read(Raw("edit")).place == (130, 30, 330, 54)


def test_the_title_of_another_program_is_never_read():
    desktop = Desktop.__new__(Desktop)  # without Windows
    desktop._pid, desktop._class = lambda hwnd: hwnd, lambda hwnd: "Demo"
    desktop._app = {1: "demo.exe", 2: "mail.exe"}.get
    desktop._title = lambda hwnd: "Orders" if hwnd == 1 else pytest.fail("read")
    assert desktop._window(1, "demo.exe") == Window(1, "demo.exe", "Orders", "Demo", 1)
    assert desktop._window(2, "demo.exe") is None
