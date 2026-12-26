"""Asks Windows about one control, with UI Automation (the same package as Workprint: comtypes).

One control at a time, then the few that hold it, one by one. Never the whole window: that is slow on large ones.
Everything here runs in the thread of `watch.Asker`.
"""

from __future__ import annotations

import os
import sys
import time

from .look import Element, describe, pick
from .names import TYPES, class_name, identifier
from .watch import UIA_TIMEOUT, Answer, Job

# Properties asked for in one go. Not the value of a field.
NAME, IDENTIFIER, TYPE, CLASS, FRAMEWORK = 30005, 30011, 30003, 30012, 30024
RECTANGLE, PROCESS, PASSWORD, HWND = 30001, 30002, 30019, 30020
HAS_VALUE, VALUE = 30043, 30045
STEPS = 6  # how far up we look for the list or the panel that holds a control
UIA_LIMIT_MS = 1000
WAKE_S = 12


class Reader:
    def __init__(self, desktop, app: str):
        sys.coinit_flags = 0  # read by comtypes when it is first imported: this thread needs no message loop
        import comtypes
        import comtypes.client

        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        self.desktop = desktop
        self.mod = mod = comtypes.client.GetModule("UIAutomationCore.dll")
        try:  # Windows 8 and later: Windows itself then gives up on a program that does not answer
            self.uia = comtypes.client.CreateObject(mod.CUIAutomation8, interface=mod.IUIAutomation2)
            self.uia.ConnectionTimeout = self.uia.TransactionTimeout = UIA_LIMIT_MS
        except (comtypes.COMError, OSError, AttributeError):
            self.uia = comtypes.client.CreateObject(mod.CUIAutomation, interface=mod.IUIAutomation)
        self.wanted = self.uia.CreateCacheRequest()
        for what in (NAME, IDENTIFIER, TYPE, CLASS, FRAMEWORK, RECTANGLE, PROCESS, PASSWORD, HWND):
            self.wanted.AddProperty(what)
        self.walker = self.uia.ControlViewWalker
        self._identifiers: dict[int, str | None] = {}  # of windows
        for hwnd in desktop.windows_of(app)[:1]:
            self._wake(hwnd)

    def _wake(self, hwnd: int) -> None:
        """Asks for the window and the first thing in it until they answer.

        Many programs only build what they tell Windows once somebody asks. That can take seconds, the first time.
        """
        end = time.monotonic() + WAKE_S
        while time.monotonic() < end:
            try:
                window = self.uia.ElementFromHandleBuildCache(hwnd, self.wanted)
                self.walker.GetFirstChildElementBuildCache(window, self.wanted)
                return
            except Exception as error:
                if getattr(error, "hresult", 0) != UIA_TIMEOUT:
                    return
                time.sleep(0.1)

    def read(self, job: Job) -> Answer:
        start = time.perf_counter()
        if job.kind == "click":
            found = self.uia.ElementFromPointBuildCache(self.mod.tagPOINT(job.x, job.y), self.wanted)
        else:
            found = self.uia.GetFocusedElementBuildCache(self.wanted)
        between = time.perf_counter()
        window = job.window
        if job.kind == "click":
            now = self.desktop.at(job.x, job.y, window.app)
            if not now or now.hwnd != window.hwnd:
                return Answer(job, None, problem="gone")  # the answer is about what was behind it
        elif found.CachedProcessId == os.getpid() or not self.desktop.front(window.app):
            return Answer(job, None)  # the person went to another program in the meantime
        screen_hwnd = window.screen or window.hwnd
        raw = self._chain(found, screen_hwnd)
        chain = [_element(e) for e in raw]
        up = pick(chain)
        value = self._value(raw[up], chain[up])
        end = time.perf_counter()

        look = describe(chain, {window.hwnd, screen_hwnd}, value=value, scale=self.desktop.scale(window.hwnd))
        place = _place(raw[up], self.desktop.corner(window.hwnd))
        screen = (window.class_name, self._window_identifier(screen_hwnd), window.title)
        times = (between - start) * 1000, (end - between) * 1000
        return Answer(job, look, _token(raw[up], chain[up], place), screen, *times, place=place)

    def _chain(self, found, root: int) -> list:
        """The control and what holds it, from the inside out, up to its window."""
        chain = [found]
        while len(chain) <= STEPS and TYPES.get(chain[-1].CachedControlType) != "window":
            if root and chain[-1].CachedNativeWindowHandle == root:
                break
            above = self.walker.GetParentElementBuildCache(chain[-1], self.wanted)
            if not above:
                break
            chain.append(above)
        return chain

    @staticmethod
    def _value(raw, element: Element) -> str | None:
        """What a field holds, only to check that its name is not the same thing. Compared, then forgotten.
        None: the program did not say.
        """
        if element.type not in ("edit", "combo_box") or not element.name or element.password:
            return ""
        try:
            return str(raw.GetCurrentPropertyValue(VALUE) or "") if raw.GetCurrentPropertyValue(HAS_VALUE) else None
        except Exception:
            return None

    def _window_identifier(self, hwnd: int) -> str | None:
        if hwnd not in self._identifiers:
            try:
                window = self.uia.ElementFromHandleBuildCache(hwnd, self.wanted)
                self._identifiers[hwnd] = identifier(window.CachedAutomationId, hwnd)
            except Exception:
                return None
        return self._identifiers[hwnd]


def _element(raw) -> Element:
    rectangle = raw.CachedBoundingRectangle
    return Element(
        type=TYPES.get(raw.CachedControlType, "other"),
        name=raw.CachedName or "",
        automation_id=raw.CachedAutomationId or "",
        class_name=raw.CachedClassName or "",
        framework=class_name(raw.CachedFrameworkId) or "",
        hwnd=raw.CachedNativeWindowHandle or 0,
        size=(rectangle.right - rectangle.left, rectangle.bottom - rectangle.top),
        password=bool(raw.CachedIsPassword),
    )


def _place(raw, corner: tuple[int, int]) -> tuple[int, int, int, int]:
    """Its four sides, counted from the corner of its window: the window itself can be moved."""
    (x, y), sides = corner, raw.CachedBoundingRectangle
    return sides.left - x, sides.top - y, sides.right - x, sides.bottom - y


def _token(raw, element: Element, place: tuple) -> tuple:
    """Tells this control from the others while it is on the screen."""
    try:
        number = tuple(raw.GetRuntimeId() or ())
    except Exception:
        number = ()
    return number or (element.type, element.automation_id, *place)  # the cells of some grids have no number
