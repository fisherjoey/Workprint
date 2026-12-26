"""The windows, the mouse button and two keys, through Windows itself (ctypes).

Reads no text but the titles of the program being tested.
"""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes
from dataclasses import dataclass

from .watch import Window

TAB, ENTER, ALT = 0x09, 0x0D, 0x12
LEFT_BUTTON, RIGHT_BUTTON, SWAPPED = 0x01, 0x02, 23
ROOT, ROOT_OWNER = 2, 3
NEAREST = 2  # the screen a window is on, or the nearest one
CLOAKED = 14
ASK_LITTLE = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
TOKEN_QUERY, INTEGRITY = 0x0008, 25
ABOVE_ALL = 0xFFFFFFFF


@dataclass(frozen=True, slots=True)
class Program:
    app: str  # file name, in lower case
    name: str  # as its maker calls it


def dpi_aware() -> None:
    """Asks for real pixels: without this, clicks land elsewhere on a screen that is scaled."""
    try:
        if ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except AttributeError:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass


class Desktop:
    def __init__(self):
        self.user, self.kernel, self.security = (
            ctypes.WinDLL(n, use_last_error=True) for n in ("user32", "kernel32", "advapi32")
        )
        self.version, self.dwm = ctypes.WinDLL("version"), ctypes.WinDLL("dwmapi")
        self._down: set[str] = set()
        user, kernel, security = self.user, self.kernel, self.security
        handle, number = wintypes.HANDLE, wintypes.DWORD
        for function, result, *arguments in (
            (user.GetAsyncKeyState, ctypes.c_short, ctypes.c_int),
            (user.GetCursorPos, wintypes.BOOL, ctypes.POINTER(wintypes.POINT)),
            (user.WindowFromPoint, wintypes.HWND, wintypes.POINT),
            (user.GetAncestor, wintypes.HWND, wintypes.HWND, wintypes.UINT),
            (user.GetForegroundWindow, wintypes.HWND),
            (user.GetWindowThreadProcessId, number, wintypes.HWND, ctypes.POINTER(number)),
            (user.GetWindowTextW, ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int),
            (user.GetClassNameW, ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int),
            (user.GetWindowTextLengthW, ctypes.c_int, wintypes.HWND),
            (user.GetWindowRect, wintypes.BOOL, wintypes.HWND, ctypes.POINTER(wintypes.RECT)),
            (user.MonitorFromWindow, wintypes.HMONITOR, wintypes.HWND, number),
            (user.IsWindowVisible, wintypes.BOOL, wintypes.HWND),
            (kernel.OpenProcess, handle, number, wintypes.BOOL, number),
            (kernel.CloseHandle, wintypes.BOOL, handle),
            (kernel.QueryFullProcessImageNameW, wintypes.BOOL, handle, number, wintypes.LPWSTR, ctypes.POINTER(number)),
            (security.OpenProcessToken, wintypes.BOOL, handle, number, ctypes.POINTER(handle)),
            (security.GetTokenInformation, wintypes.BOOL, handle, ctypes.c_int, ctypes.c_void_p, number, ctypes.POINTER(number)),
            (security.GetSidSubAuthorityCount, ctypes.POINTER(ctypes.c_ubyte), ctypes.c_void_p),
            (security.GetSidSubAuthority, ctypes.POINTER(number), ctypes.c_void_p, number),
            (self.version.GetFileVersionInfoSizeW, number, wintypes.LPCWSTR, ctypes.c_void_p),
            (self.version.GetFileVersionInfoW, wintypes.BOOL, wintypes.LPCWSTR, number, number, ctypes.c_void_p),
            (self.version.VerQueryValueW, wintypes.BOOL, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p),
        ):  # fmt: skip
            function.restype, function.argtypes = result, arguments

    # -- the mouse and the two keys -----------------------------------------------------------------------

    def pressed(self, key: str) -> bool:
        """Was it pressed since the last call? key: "click", "tab" or "enter". No other key is ever read."""
        code = {"tab": TAB, "enter": ENTER}.get(key) or self._button()
        state = self.user.GetAsyncKeyState(code)
        down = bool(state & 0x8000)
        new = bool(state & 1) or (down and key not in self._down)  # the last bit catches a tap between two calls
        (self._down.add if down else self._down.discard)(key)
        if key == "tab" and self.user.GetAsyncKeyState(ALT) & 0x8000:
            return False  # Alt+Tab goes to another window
        return new

    def held(self, key: str) -> bool:
        """Was it still down when `pressed` looked?"""
        return key in self._down

    def _button(self) -> int:
        return RIGHT_BUTTON if self.user.GetSystemMetrics(SWAPPED) else LEFT_BUTTON

    def cursor(self) -> tuple[int, int] | None:
        point = wintypes.POINT()
        return (point.x, point.y) if self.user.GetCursorPos(ctypes.byref(point)) else None

    # -- windows ------------------------------------------------------------------------------------------

    def at(self, x: int, y: int, app: str) -> Window | None:
        """The window under a point. None if it belongs to another program than `app`: then its title is not read."""
        return self._window(self.user.GetAncestor(self.user.WindowFromPoint(wintypes.POINT(x, y)), ROOT), app)

    def front(self, app: str) -> Window | None:
        return self._window(self.user.GetForegroundWindow(), app)

    def _window(self, hwnd: int | None, app: str) -> Window | None:
        if not hwnd or self._app(self._pid(hwnd)) != app:
            return None
        screen, title = hwnd, self._title(hwnd)
        if not title:  # a menu or a drop-down list: it belongs to the screen that opened it
            # The lists of Windows itself have no owner, but the window they belong to stays in front
            for owner in (self.user.GetAncestor(hwnd, ROOT_OWNER), self.user.GetForegroundWindow()):
                if owner and self._pid(owner) == self._pid(hwnd) and self._title(owner):
                    screen, title = owner, self._title(owner)
                    break
        return Window(hwnd, app, title, self._class(screen), screen)

    def _pid(self, hwnd: int) -> int:
        pid = wintypes.DWORD()
        self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def _title(self, hwnd: int) -> str:
        text = ctypes.create_unicode_buffer(1024)
        self.user.GetWindowTextW(hwnd, text, 1024)
        return text.value

    def _class(self, hwnd: int) -> str:
        text = ctypes.create_unicode_buffer(256)
        self.user.GetClassNameW(hwnd, text, 256)
        return text.value

    def corner(self, hwnd: int) -> tuple[int, int]:
        place = wintypes.RECT()
        self.user.GetWindowRect(hwnd, ctypes.byref(place))
        return place.left, place.top

    def scale(self, hwnd: int) -> float:
        """1.5 for a window on a screen at 150%.

        Asked of the screen. GetDpiForWindow says 100% for an old program that Windows enlarges.
        """
        across, down = wintypes.UINT(), wintypes.UINT()
        try:
            screen = wintypes.HMONITOR(self.user.MonitorFromWindow(hwnd, NEAREST))
            ctypes.WinDLL("shcore").GetDpiForMonitor(screen, 0, ctypes.byref(across), ctypes.byref(down))
        except (AttributeError, OSError):  # before Windows 8.1
            return 1.0
        return (across.value or 96) / 96

    def _open_windows(self) -> list[tuple[int, int]]:
        """(window, process) of every window a person can see, but our own."""
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            cloaked = wintypes.DWORD()
            self.dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), CLOAKED, ctypes.byref(cloaked), 4)
            if self.user.IsWindowVisible(hwnd) and not cloaked.value and self.user.GetWindowTextLengthW(hwnd):
                pid = self._pid(hwnd)
                if pid != os.getpid():
                    found.append((hwnd, pid))
            return True

        self.user.EnumWindows(visit, 0)
        return found

    def windows_of(self, app: str) -> list[int]:
        return [hwnd for hwnd, pid in self._open_windows() if self._app(pid) == app]

    # -- programs -----------------------------------------------------------------------------------------

    def programs(self) -> list[Program]:
        """The programs with a window open, by name."""
        paths = {self._path(pid) for _, pid in self._open_windows()} - {""}
        found = {os.path.basename(path).lower(): self._description(path) for path in sorted(paths)}
        return sorted((Program(app, name or app) for app, name in found.items()), key=lambda p: (p.name.lower(), p.app))

    def _app(self, pid: int) -> str:
        return os.path.basename(self._path(pid)).lower()

    def _path(self, pid: int) -> str:
        process = self.kernel.OpenProcess(ASK_LITTLE, False, pid)
        if not process:
            return ""
        try:
            size, text = wintypes.DWORD(1024), ctypes.create_unicode_buffer(1024)
            return text.value if self.kernel.QueryFullProcessImageNameW(process, 0, text, ctypes.byref(size)) else ""
        finally:
            self.kernel.CloseHandle(process)

    def _description(self, path: str) -> str:
        """What the maker wrote in the file, such as "Microsoft Excel"."""
        size = self.version.GetFileVersionInfoSizeW(path, None)
        data = ctypes.create_string_buffer(size or 1)
        where, length = ctypes.c_void_p(), wintypes.UINT()

        def ask(what: str) -> bool:
            return bool(
                self.version.VerQueryValueW(data, what, ctypes.byref(where), ctypes.byref(length)) and length.value
            )

        if (
            not size
            or not self.version.GetFileVersionInfoW(path, 0, size, data)
            or not ask(r"\VarFileInfo\Translation")
        ):
            return ""
        language, codepage = ctypes.cast(where, ctypes.POINTER(wintypes.WORD * 2)).contents
        if not ask(rf"\StringFileInfo\{language:04x}{codepage:04x}\FileDescription"):
            return ""
        return " ".join(ctypes.wstring_at(where, length.value).split("\0")[0].split())[:60]

    def blocked(self, app: str) -> bool | None:
        """Does it run with more rights than we do? Then Windows hides its controls from us. None: we cannot tell."""
        pids = {pid for _, pid in self._open_windows() if self._app(pid) == app}
        ours, theirs = self._rights(os.getpid()), [self._rights(pid) for pid in pids]
        if ours is None or not theirs or None in theirs:
            return None
        return max(theirs) > ours

    def _rights(self, pid: int) -> int | None:
        """The integrity level of a process. A refusal is an answer too: only a stronger process refuses."""
        process, token = self.kernel.OpenProcess(ASK_LITTLE, False, pid), wintypes.HANDLE()
        if not process:
            return None
        try:
            if not self.security.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
                return ABOVE_ALL if ctypes.get_last_error() == 5 else None
            data, size = ctypes.create_string_buffer(256), wintypes.DWORD()
            if not self.security.GetTokenInformation(token, INTEGRITY, data, 256, ctypes.byref(size)):
                return None
            sid = ctypes.cast(data, ctypes.POINTER(ctypes.c_void_p))[0]
            return self.security.GetSidSubAuthority(sid, self.security.GetSidSubAuthorityCount(sid)[0] - 1)[0]
        finally:
            if token:
                self.kernel.CloseHandle(token)
            self.kernel.CloseHandle(process)


def windows_version() -> str:
    version = sys.getwindowsversion()
    return f"{version.major}.{version.minor}.{version.build}"
