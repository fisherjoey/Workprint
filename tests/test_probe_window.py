"""The window a tester sees, with an invented desktop behind it.

Opens real windows, so it only runs on Windows, or where PROBE_WINDOW_TESTS says so:
PROBE_WINDOW_TESTS=1 xvfb-run -a python -m pytest tests/test_probe_window.py
"""

import gc
import json
import os
import sys
import threading
import time
import tkinter

import pytest

from probe.desktop import Program
from probe.look import CLEAR, Look
from probe.watch import Answer, Job, Window
from probe.window import App

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" and not os.environ.get("PROBE_WINDOW_TESTS"), reason="opens windows on the screen"
)
SAVE = Look(CLEAR, "button", name="Save order", has_name=True, has_type=True)


class Desktop:
    def __init__(self):
        self.found = [Program("demo.exe", "Demo orders"), Program("mail.exe", "Mail")]
        self.is_blocked = False

    def programs(self):
        return self.found

    def blocked(self, app):
        return self.is_blocked

    def pressed(self, key):
        return False


class Reader:
    def read(self, job):
        raise AssertionError("nobody clicked")


@pytest.fixture
def app(tmp_path):
    for attempt in range(3):
        try:
            made = App(Desktop(), lambda desktop, app: Reader(), tmp_path / "reports", seconds=60)
            break
        except tkinter.TclError:  # on test machines, Tk sometimes fails to read its own files when opened many times
            if attempt == 2:
                raise
            time.sleep(1)
    yield made
    made.close()
    del made
    gc.collect()  # as in __main__.py: another thread must not free the window


def turn(app, until, seconds=3.0):
    """Lets the window work until something is true."""
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "nothing happened"
        app.root.update()
        time.sleep(0.01)


def click_for_them(app, times):
    window = Window(1, "demo.exe", "Order 1001 - Juniper Example", "Demo")
    for i in range(times):
        app.tally.add(
            "clicked", Answer(Job("click", window, "click"), SAVE, i, ("Demo", "frmOrder", window.title), 4.0, 3.0)
        )


def words(app):
    """Everything written in the window."""
    found = []

    def visit(widget):
        for option in ("text",):
            try:
                found.append(str(widget.cget(option)))
            except Exception:
                pass
        if widget.winfo_class() == "Text":
            found.append(widget.get("1.0", "end"))
        if widget.winfo_class() == "Listbox":
            found.extend(widget.get(0, "end"))
        for child in widget.winfo_children():
            visit(child)

    visit(app.root)
    return "\n".join(found)


def test_it_says_what_it_does_and_lists_the_open_programs(app):
    app.root.update()
    text = words(app)
    assert "Demo orders" in text and "Mail" in text
    assert "never" in text and "sends nothing" in text
    assert app.page == "choose" and app.watch is None  # nothing is looked at before Start


def test_while_it_watches_it_stays_in_sight_with_a_stop_button(app):
    app.start()
    app.root.update()
    click_for_them(app, 3)
    turn(app, lambda: "3" in str(app.count.cget("text")))
    assert app.page == "watch" and app.watch.is_alive()
    assert "Demo orders" in words(app)
    if sys.platform == "win32":  # elsewhere it depends on the window manager
        assert app.root.attributes("-topmost")
    assert app.stop_button.winfo_viewable() and app.stop_button.cget("text").startswith("Stop")


def edges(app):
    """How far the window is from the four sides of the screen: left, top, right, bottom."""
    app.root.update()
    x, y = app.root.winfo_rootx(), app.root.winfo_rooty()
    wide, high = app.root.winfo_screenwidth(), app.root.winfo_screenheight()
    return x, y, wide - x - app.root.winfo_width(), high - y - app.root.winfo_height()


def test_the_window_goes_to_the_corner_so_as_not_to_hide_the_program(app):
    left, _, right, _ = edges(app)
    assert abs(left - right) < 40  # in the middle to begin with
    app.start()
    left, top, right, bottom = edges(app)
    assert 0 <= right < 40 < left and 0 <= bottom < 120 < top
    app.stop()
    turn(app, lambda: app.page == "report")
    assert min(edges(app)) >= 0  # all of the report is on the screen


def test_stop_ends_the_watch_and_shows_the_report(app, tmp_path):
    app.start()
    watch = app.watch
    click_for_them(app, 25)
    app.stop_button.invoke()
    turn(app, lambda: app.page == "report")
    assert not watch.is_alive()
    text = words(app)
    assert "RESULT:   GOOD" in text and "Juniper" not in text
    files = sorted((tmp_path / "reports").iterdir())
    assert [f.suffix for f in files] == [".json", ".txt"]
    assert json.loads(files[0].read_text(encoding="utf-8"))["verdict"] == "good"


def test_it_stops_by_itself_at_the_end_of_the_time(app):
    app.seconds = 0.2
    app.start()
    turn(app, lambda: app.page == "report")
    assert "NOT ENOUGH TO SAY" in words(app)


def test_closing_the_window_while_it_watches_keeps_nothing(app, tmp_path):
    app.start()
    watch = app.watch
    click_for_them(app, 25)
    app.close()
    watch.join(1)
    assert not watch.is_alive() and not (tmp_path / "reports").exists()


def test_one_can_test_again_from_the_report(app):
    app.start()
    app.stop()
    turn(app, lambda: app.page == "report")
    app.again_button.invoke()
    assert app.page == "choose"
    app.start()
    app.root.update()
    assert app.page == "watch" and app.watch.is_alive() and app.tally.looks() == []


def test_it_says_when_to_begin(app):
    begin = threading.Event()

    def slow(desktop, app):
        begin.wait(5)
        return Reader()

    app.make_reader = slow
    app.start()
    app.root.update()
    assert "wait" in words(app) and "Watching" not in words(app)
    app.started -= 30  # the wait is not taken from the five minutes
    begin.set()
    turn(app, lambda: "Watching" in words(app))
    assert "wait" not in words(app) and "1:00" in words(app)


def test_the_report_can_be_deleted_from_the_window(app, tmp_path):
    app.start()
    click_for_them(app, 25)
    app.stop()
    turn(app, lambda: app.page == "report")
    app.delete_report()
    app.root.update()
    assert list((tmp_path / "reports").iterdir()) == []
    assert "deleted" in words(app)


def test_a_program_run_as_administrator_is_refused_before_five_minutes_are_lost(app):
    app.desktop.is_blocked = True
    app.start()
    app.root.update()
    assert app.page == "choose" and app.watch is None
    assert "administrator" in words(app)


def test_no_program_open(app):
    app.desktop.found = []
    app.refresh()
    app.start()
    app.root.update()
    assert app.page == "choose" and "Open the program" in words(app)


def test_a_report_that_cannot_be_saved_is_still_shown(app, tmp_path):
    (tmp_path / "reports").write_text("a file where the folder should be", encoding="utf-8")
    app.start()
    app.stop()
    turn(app, lambda: app.page == "report")
    assert "could not be saved" in words(app) and "RESULT:" in words(app)
