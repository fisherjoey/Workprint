"""Notices clicks, Tab and Enter in one program, and has the control looked up each time.

Two threads. `Watch` checks the mouse button and the two keys 200 times a second; it never waits for the program.
`Asker` owns the thread that asks Windows. If an answer takes too long it is given up, and the watch goes on.
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .look import NO_ANSWER, NOTHING, Look

STEP_S = 0.005
LIMIT_S = 1.0  # one lookup
WAIT_S = 15.0  # for the first answer of the program, before anything is counted
GIVE_UP_S = 5.0  # then the thread is left behind and a new one takes over
STALE_S = 0.2  # a question that waited longer (for a new thread) is about a screen that may have changed
SPARES = 2  # how often: a program that hangs that much is better left alone
AFTER_KEY_S = 0.12  # the time a program needs to move the focus
AFTER_CLICK_S = 0.25
AFTER_CLICK = "after_click"  # looks that are told apart and never count in the result


@dataclass(frozen=True, slots=True)
class Window:
    """A window of the desktop. `app` is the file name of its program, in lower case.

    A menu has no title of its own: `title`, `class_name` and `screen` (a number too) are those of the window it is for.
    """

    hwnd: int
    app: str
    title: str = field(repr=False)
    class_name: str = ""
    screen: int = 0


@dataclass(frozen=True, slots=True)
class Job:
    kind: str  # "click": the control under the mouse; "focus": the control that has the keyboard
    window: Window
    reason: str  # "click" or "key"
    x: int = 0
    y: int = 0


@dataclass(frozen=True, slots=True)
class Answer:
    job: Job
    look: Look | None  # None: must not be counted
    token: object = field(default=None, repr=False)  # tells two controls apart, in memory only
    screen: tuple | None = field(default=None, repr=False)  # (class, identifier, title) of the window, in memory only
    ms: float | None = None  # finding the control
    holder_ms: float | None = None  # then finding what holds it
    problem: str | None = None  # "time", "error", "busy", or "gone": the window had closed in the meantime
    place: tuple[int, int, int, int] | None = field(default=None, repr=False)  # in its window, in memory only


def failed(job: Job, problem: str) -> Answer:
    return Answer(job, Look(NO_ANSWER), problem=problem)


class Asker:
    """Runs one lookup at a time in a thread of its own. `make_reader` is called in that thread: Windows requires it."""

    def __init__(self, make_reader: Callable, limit: float = LIMIT_S, give_up: float = GIVE_UP_S, spares: int = SPARES):
        self.make_reader, self.limit, self.give_up, self.spares = make_reader, limit, give_up, spares
        self.broken = False
        self.ready = threading.Event()  # the program has answered once, or never will
        self.first_ms: float | None = None  # how long that took
        self._job: Job | None = None
        self._sent = 0.0
        self._late = False
        self._start()

    def _start(self) -> None:
        self._inbox, self._outbox = queue.SimpleQueue(), queue.SimpleQueue()
        work = threading.Thread(
            target=_work,
            args=(self.make_reader, self._inbox, self._outbox, self._is_ready),
            daemon=True,
            name="asker",
        )
        work.start()

    def _is_ready(self, ms: float) -> None:
        if not self.ready.is_set():
            self.first_ms = ms
            self.ready.set()

    @property
    def free(self) -> bool:
        return self._job is None and not self.broken

    def ask(self, job: Job) -> bool:
        """False if the last lookup is still running."""
        if not self.free:
            return False
        self._job, self._sent, self._late = job, time.monotonic(), False
        self._inbox.put((job, self._sent))
        return True

    def answer(self) -> Answer | None:
        """What came back since last time, if anything. Never waits."""
        if self._job is None:
            return None
        try:
            found, usable = self._outbox.get_nowait()
        except queue.Empty:
            return self._waited(time.monotonic() - self._sent)
        self._job, self.broken = None, not usable
        return None if self._late else found

    def _waited(self, seconds: float) -> Answer | None:
        if seconds > self.limit and not self._late:
            self._late = True
            return failed(self._job, "time")
        if seconds > self.give_up:
            self._job = None
            if self.spares:
                self.spares -= 1
                self._start()
            else:
                self.broken = True
        return None

    def close(self) -> None:
        self._inbox.put(None)


def _work(make_reader: Callable, inbox: queue.SimpleQueue, outbox: queue.SimpleQueue, is_ready: Callable) -> None:
    start = time.perf_counter()
    try:
        reader = make_reader()
    except Exception:
        reader = None  # Windows cannot be asked at all: say so at the first question
    is_ready((time.perf_counter() - start) * 1000)
    while (asked := inbox.get()) is not None:
        job, since = asked
        try:
            answer = failed(job, "time") if time.monotonic() - since > STALE_S else reader.read(job)
        except Exception as error:  # the control is gone, access refused... The text of an error can hold content
            answer = failed(job, "time" if getattr(error, "hresult", 0) == UIA_TIMEOUT else "error")
        outbox.put((answer, reader is not None))


UIA_TIMEOUT = -2146233083  # 0x80131505: Windows itself gave up


class Watch(threading.Thread):
    """`desktop` gives pressed(key), held(key), cursor(), at(x, y, app) and front(app): see desktop.py."""

    def __init__(self, app: str, desktop, asker: Asker, tally, wait_s: float = WAIT_S):
        super().__init__(name="watch", daemon=True)
        self.app, self.desktop, self.asker, self.tally = app, desktop, asker, tally
        self.wait_s = wait_s
        self.ready = threading.Event()  # from now on, clicks count
        self.gave_up = False
        self._over = threading.Event()
        self._due: tuple[float, str] | None = None  # when to look at the focus, and why
        self._last: object = None  # the last control looked at, and where it was
        self._focus: object = None  # the last one that had the keyboard

    def run(self) -> None:
        end = time.monotonic() + self.wait_s
        while not self.asker.ready.is_set() and time.monotonic() < end and not self._over.wait(STEP_S):
            pass
        for key in ("click", "tab", "enter"):
            self.desktop.pressed(key)  # forget what was pressed before
        self.ready.set()
        while not self._over.is_set() and not self.gave_up:
            time.sleep(STEP_S)  # not `_over.wait`: on Windows it only looks 64 times a second
            try:
                self.step(time.monotonic())
            except Exception:  # better an early end that the report tells than a count that no longer moves
                self.gave_up = True
        self.asker.close()

    def stop(self) -> None:
        self._over.set()

    def step(self, now: float) -> None:
        if answer := self.asker.answer():
            self._note(answer)
        self.gave_up = self.asker.broken
        clicked, tab, enter = (self.desktop.pressed(key) for key in ("click", "tab", "enter"))
        if clicked:
            self._click(now)
        elif (tab or enter) and self.desktop.front(self.app):
            self._due = (now + AFTER_KEY_S, "key")
        if self._due and now >= self._due[0] and self.asker.free:
            reason, self._due = self._due[1], None
            if window := self.desktop.front(self.app):
                self.asker.ask(Job("focus", window, reason))

    def _click(self, now: float) -> None:
        self._due = None
        position = self.desktop.cursor()
        window = self.desktop.at(*position, self.app) if position else None
        if not window:
            return
        self._due = (now + AFTER_CLICK_S, "click")
        if not self.desktop.held("click"):
            # A tap: the menu or the window it was on may have closed already. Leaving out only the ones that say
            # nothing would make every program look good.
            self.tally.miss()
            return
        job = Job("click", window, "click", *position)
        if not self.asker.ask(job):
            self.tally.add("clicked", failed(job, "busy"))

    def _note(self, answer: Answer) -> None:
        look, job = answer.look, answer.job
        # With its place: some programs have a single field, that they move to where the person goes
        which = None if answer.token is None else (answer.token, answer.place)
        same = which is not None and which == self._last
        self._last = which
        if job.kind == "click":
            if look:
                self.tally.add("clicked", answer)
            elif answer.problem:
                self.tally.miss()
            return
        moved, self._focus = which != self._focus, which or self._focus
        if look is None:
            return
        told = look.outcome not in (NOTHING, NO_ANSWER)
        if job.reason == "click":
            # The click itself was counted. Where it sent the keyboard is told apart: it must not make up for a click
            # that said nothing.
            if moved and told and not same:
                self.tally.add(AFTER_CLICK, answer)
        elif not (same and told):
            # Tab in a window that shows no field gives the same nothing each time. Each time a field was used.
            self.tally.add("focused", answer)
