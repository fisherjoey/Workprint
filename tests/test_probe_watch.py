"""When the probe looks, what it counts, and how it survives a program that does not answer. No Windows needed."""

import threading
import time
from datetime import date

import pytest

from probe.look import CLEAR, KIND, NO_ANSWER, NOTHING, Look
from probe.report import Tally, build
from probe.watch import AFTER_CLICK, UIA_TIMEOUT, Answer, Asker, Job, Watch, Window

DEMO = Window(hwnd=900, app="demo.exe", title="Order 1001", class_name="Demo")
OTHER = Window(hwnd=901, app="mail.exe", title="Inbox", class_name="Mail")
SAVE = Look(CLEAR, "button", name="Save order", has_name=True, has_type=True)
ITEM = Look(CLEAR, "edit", name="Item", has_name=True, has_type=True)
FIELD = Look(KIND, "edit", has_type=True)
BLANK = Look(NOTHING, "window")


class Desktop:
    """A mouse, two keys and one window under the cursor and in front."""

    def __init__(self):
        self.down, self.window, self.asked, self.tap = set(), DEMO, [], False

    def pressed(self, key):
        self.asked.append(key)
        found = key in self.down
        self.down.discard(key)
        return found

    def held(self, key):
        return not self.tap

    def cursor(self):
        return 10, 20

    def at(self, x, y, app):
        return self.front(app)

    def front(self, app):
        return self.window if self.window.app == app else None


class Asked:
    """Stands for the thread that asks Windows: answers at once with what the test says."""

    def __init__(self):
        self.free, self.jobs, self.replies, self.waiting, self.broken = True, [], [], None, False

    def ask(self, job):
        if not self.free:
            return False
        self.jobs.append(job)
        look, token, *more = self.replies.pop(0)
        row, problem = more[0] if more else token, "gone" if look == "gone" else None
        look = None if look == "gone" else look
        place = (0, 30 * row, 200, 30 * row + 24)
        self.waiting = Answer(job, look, token, ("Demo", "frmOrder", "Order 1001"), 5.0, 3.0, problem, place)
        return True

    def answer(self):
        found, self.waiting = self.waiting, None
        return found


class Bench:
    def __init__(self):
        self.desktop, self.asked, self.tally, self.now = Desktop(), Asked(), Tally(), 0.0
        self.watch = Watch("demo.exe", self.desktop, self.asked, self.tally)

    def do(self, key, *replies):
        """Presses a key or the button, then lets a second go by. replies: (look, which control[, on which line])"""
        self.asked.replies += replies
        self.desktop.down.add(key)
        for _ in range(50):
            self.watch.step(self.now)
            self.now += 0.02

    def seen(self):
        return [(how, look.outcome, look.name) for how, look in self.tally.looks()]

    def report(self):
        return build(self.tally, "demo.exe", "", seconds=300, day=date(2026, 12, 26))


@pytest.fixture
def bench():
    return Bench()


def test_a_click_is_looked_up_where_the_mouse_is(bench):
    bench.do("click", (SAVE, 1), (SAVE, 1))
    assert bench.asked.jobs[0] == Job("click", DEMO, "click", 10, 20)
    assert bench.seen() == [("clicked", CLEAR, "Save order")]


def test_the_click_and_the_focus_on_the_same_control_count_once(bench):
    bench.do("click", (ITEM, 7), (ITEM, 7))
    assert len(bench.seen()) == 1


def test_a_click_that_moves_the_keyboard_to_another_field_is_told_apart(bench):
    for i in range(3):
        bench.do("click", (BLANK, 1), (ITEM, 7 + i))  # a painted form that opens a field where one clicks
    assert [how for how, _, _ in bench.seen()] == ["clicked", AFTER_CLICK] * 3
    assert bench.report()["all"]["looks"] == 3
    assert bench.report()["focus_moved_by_click"]["looks"] == 3
    assert bench.tally.progress() == (3, 1)


def test_a_field_that_keeps_the_keyboard_never_makes_up_for_clicks_that_say_nothing(bench):
    bench.do("click", (ITEM, 7), (ITEM, 7))
    for _ in range(30):
        bench.do("click", (BLANK, 1), (ITEM, 7))
    got = bench.report()
    assert (got["verdict"], got["all"]["looks"], got["all"]["clear"]) == ("poor", 31, 1)
    assert got["focus_moved_by_click"]["looks"] == 0  # it did not move


def test_a_tap_is_left_out_whatever_it_would_have_told_and_the_report_says_so(bench):
    # the menu it was on may have closed before we could look. Without the bad ones only, every program looks good
    bench.do("click", (SAVE, 1), (SAVE, 1))
    bench.desktop.tap = True
    for _ in range(3):
        bench.do("click", (SAVE, 1))  # the focus only
    assert len([how for how, _, _ in bench.seen() if how == "clicked"]) == 1
    assert bench.report()["clicks_missed"] == 3
    assert any("left out" in line and "3" in line for line in bench.report()["cautions"])


def test_a_click_whose_window_closed_during_the_look_is_left_out(bench):
    bench.do("click", ("gone", None, 0), (SAVE, 1))
    assert bench.report()["clicks_missed"] == 1 and bench.report()["all"]["looks"] == 0


def test_a_program_with_a_single_field_that_moves_shows_it_with_the_keyboard_too(bench):
    for line in range(24):
        bench.do("tab", (Look(CLEAR, "edit", automation_id="txtEditor", has_id=True, has_type=True), 7, line % 8))
    got = bench.report()
    assert (got["verdict"], got["all"]["looks"], got["all"]["clear"]) == ("poor", 24, 0)


def test_after_a_click_a_focus_that_says_nothing_is_not_held_against_the_program(bench):
    bench.do("click", (SAVE, 1), (BLANK, 2))
    assert len(bench.seen()) == 1


def test_tab_and_enter_look_at_the_field_that_has_the_focus(bench):
    bench.do("tab", (ITEM, 7))
    bench.do("enter", (SAVE, 1))
    assert bench.seen() == [("focused", CLEAR, "Item"), ("focused", CLEAR, "Save order")]
    assert [job.reason for job in bench.asked.jobs] == ["key", "key"]


def test_enter_in_the_same_field_counts_once(bench):
    for _ in range(3):
        bench.do("enter", (FIELD, 7))
    assert len(bench.seen()) == 1


def test_going_from_field_to_field_in_a_window_that_shows_none_counts_each_time(bench):
    # otherwise a program that paints its own form, filled with the keyboard, would look fine thanks to its menus
    for _ in range(3):
        bench.do("tab", (BLANK, 2))
    assert [outcome for _, outcome, _ in bench.seen()] == [NOTHING] * 3


def test_other_programs_are_never_looked_at(bench):
    bench.desktop.window = OTHER
    bench.do("click")
    bench.do("tab")
    assert bench.asked.jobs == [] and bench.seen() == []


def test_a_window_that_leaves_the_front_before_the_look_is_left_alone(bench):
    bench.asked.replies = [(ITEM, 7)]
    bench.desktop.down.add("tab")
    bench.watch.step(0.0)
    bench.desktop.window = OTHER
    bench.watch.step(1.0)
    assert bench.asked.jobs == []


def test_what_was_pressed_while_the_program_was_getting_ready_does_not_count():
    desktop, tally, ready = Desktop(), Tally(), threading.Event()
    watch = Watch("demo.exe", desktop, Asker(lambda: ready.wait(5) and Reader()), tally)
    watch.start()
    desktop.down |= {"click", "tab", "enter"}
    ready.set()
    assert watch.ready.wait(2)
    time.sleep(0.4)
    watch.stop()
    assert tally.looks() == []


def test_what_must_not_be_counted_is_not(bench):
    bench.do("click", (None, 3), (None, 3))  # a password field
    assert bench.seen() == []


def test_a_click_while_the_last_look_is_still_running_is_a_look_without_an_answer(bench):
    bench.asked.free = False
    bench.do("click")
    assert bench.seen() == [("clicked", NO_ANSWER, None)]
    assert bench.tally.problems() == {"busy": 1}


def test_only_the_button_tab_and_enter_are_read(bench):
    bench.do("click", (SAVE, 1), (SAVE, 1))
    assert set(bench.desktop.asked) == {"click", "tab", "enter"}


# -- the thread that asks Windows -------------------------------------------------------------------------

JOB = Job("click", DEMO, "click", 1, 2)


class Reader:
    """Answers after a while, or never."""

    def __init__(self, wait=0.0, error=None):
        self.wait, self.error, self.hold = wait, error, threading.Event()

    def __call__(self):  # what makes a reader, in the thread that will use it
        return self

    def read(self, job):
        self.hold.wait(self.wait)
        if self.error:
            raise self.error
        return Answer(job, SAVE, 1, None, 1.0, 1.0)


def wait_for(asker, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := asker.answer():
            return found
        time.sleep(0.005)
    raise AssertionError("no answer")


def test_an_answer_comes_back():
    asker = Asker(Reader())
    assert asker.ask(JOB)
    assert wait_for(asker).look == SAVE
    assert asker.free


def test_a_slow_answer_is_given_up_after_the_limit_and_dropped_when_it_comes():
    asker = Asker(Reader(wait=0.3), limit=0.05)
    asker.ask(JOB)
    start = time.monotonic()
    answer = wait_for(asker)
    assert time.monotonic() - start < 0.25
    assert (answer.look.outcome, answer.problem) == (NO_ANSWER, "time")
    assert not asker.free and not asker.ask(JOB)
    time.sleep(0.4)
    assert asker.answer() is None and asker.free


def test_an_error_is_a_look_without_an_answer_and_the_thread_goes_on():
    reader = Reader(error=OSError("Juniper Example"))
    asker = Asker(reader)
    asker.ask(JOB)
    answer = wait_for(asker)
    assert (answer.look.outcome, answer.problem) == (NO_ANSWER, "error")
    assert "Juniper" not in repr(answer)
    reader.error = None
    asker.ask(JOB)
    assert wait_for(asker).look == SAVE


def test_when_windows_itself_gives_up_it_is_a_matter_of_time():
    error = OSError()
    error.hresult = UIA_TIMEOUT
    asker = Asker(Reader(error=error))
    asker.ask(JOB)
    assert wait_for(asker).problem == "time"


def test_a_question_that_waited_for_a_new_thread_is_not_asked():
    # by then another program can be under the same point
    reader, begin = Reader(), threading.Event()
    asker = Asker(lambda: begin.wait(5) and reader)
    asker.ask(JOB)
    time.sleep(0.4)
    begin.set()
    answer = wait_for(asker)
    assert (answer.look.outcome, answer.problem) == (NO_ANSWER, "time")
    asker.ask(JOB)
    assert wait_for(asker).look == SAVE


def test_a_thread_that_never_comes_back_is_replaced_then_the_probe_stops_asking():
    reader = Reader(wait=60)
    asker = Asker(reader, limit=0.02, give_up=0.05, spares=1)
    asker.ask(JOB)
    wait_for(asker)
    time.sleep(0.1)
    assert asker.answer() is None and asker.free and not asker.broken  # a new thread took over
    asker.ask(JOB)
    wait_for(asker)
    time.sleep(0.1)
    asker.answer()
    assert asker.broken and not asker.ask(JOB)
    reader.hold.set()


def test_when_windows_cannot_be_asked_at_all():
    def broken():
        raise OSError("no UI Automation")

    asker = Asker(broken)
    asker.ask(JOB)
    assert wait_for(asker).problem == "error"
    assert asker.broken


def test_nothing_is_counted_until_the_program_has_answered_once():
    # its first answer can take seconds, and would then make a good program look bad
    start = threading.Event()

    def slow():
        start.wait(5)
        return Reader()

    desktop, tally = Desktop(), Tally()
    asker = Asker(slow)
    watch = Watch("demo.exe", desktop, asker, tally)
    watch.start()
    desktop.down.add("click")
    time.sleep(0.2)
    assert not watch.ready.is_set() and tally.looks() == []
    start.set()
    assert watch.ready.wait(2)
    assert 150 < asker.first_ms < 2000
    desktop.down.add("click")
    time.sleep(0.2)
    watch.stop()
    assert [look.outcome for _, look in tally.looks()] == [CLEAR]


def test_a_program_that_never_answers_does_not_block_the_test():
    desktop, hold = Desktop(), threading.Event()
    watch = Watch("demo.exe", desktop, Asker(lambda: hold.wait(5)), Tally(), wait_s=0.1)
    watch.start()
    assert watch.ready.wait(2)
    watch.stop()
    hold.set()


def test_a_watch_that_breaks_says_so_instead_of_counting_nothing_in_silence():
    desktop = Desktop()
    desktop.cursor = lambda: 1 / 0
    watch = Watch("demo.exe", desktop, Asker(Reader()), Tally())
    watch.start()
    time.sleep(0.1)
    desktop.down.add("click")
    watch.join(2)
    assert not watch.is_alive() and watch.gave_up


def test_the_watch_stops_at_once():
    desktop, tally = Desktop(), Tally()
    watch = Watch("demo.exe", desktop, Asker(Reader()), tally)
    watch.start()
    start = time.monotonic()
    watch.stop()
    watch.join(1)
    assert not watch.is_alive() and time.monotonic() - start < 0.5
