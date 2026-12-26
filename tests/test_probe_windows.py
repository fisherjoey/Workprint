"""The probe on real windows, with a real mouse: Windows Forms, WPF, plain Win32, and windows that paint everything.

tests/probe_windows/demo.cs is compiled with the compiler that comes with Windows. PROBE_EXE: also try that build.
"""

import contextlib
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from ctypes import wintypes
from datetime import date
from pathlib import Path

import pytest

from probe.desktop import Desktop, dpi_aware
from probe.reader import Reader
from probe.report import Tally, build, to_text
from probe.watch import Asker, Job, Watch

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
ROOT = Path(__file__).parents[1]
NET = Path(os.environ.get("WINDIR", ""), "Microsoft.NET", "Framework64", "v4.0.30319")
TITLE = "Order 1001 - Juniper Example"
SECRETS = ("Juniper", "Maple", "Birch", "lamp", "1001 -")
if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32")
    dpi_aware()

# Where demo.cs puts things, inside its window
FIELDS = [(200, 32 + 40 * i) for i in range(6)]
BUTTONS = [(475, 34 + 40 * i) for i in range(6)]
CHECK, ROWS = (160, 274), [(100, 330), (100, 352), (400, 330)]


@pytest.fixture(scope="session")
def programs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("demo")
    wpf = [f"/r:{NET / 'WPF' / name}.dll" for name in ("PresentationFramework", "PresentationCore", "WindowsBase")]
    source = ROOT / "tests" / "probe_windows" / "demo.cs"
    subprocess.run(
        [NET / "csc.exe", "/nologo", "/target:winexe", f"/out:{folder / 'demo.exe'}", *wpf, "/r:System.Xaml.dll", source],
        check=True, timeout=60,
    )  # fmt: skip
    return folder


@contextlib.contextmanager
def opened(folder, kind, title=TITLE):
    """Runs one of the demo programs and gives the number of its window."""
    exe = folder / f"demo-{kind}.exe"
    shutil.copy(folder / "demo.exe", exe)
    process = subprocess.Popen([exe])
    try:
        hwnd = find(title)
        time.sleep(1)
        yield exe.name, hwnd
    finally:
        process.kill()
        process.wait(10)


def find(title, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if hwnd := user32.FindWindowW(None, title):
            return hwnd
        time.sleep(0.05)
    raise AssertionError(f"no window called {title}")


def click(hwnd, spot, wait=0.35, hold=0.05):
    point = wintypes.POINT(*spot)
    user32.ClientToScreen(hwnd, ctypes.byref(point))
    user32.SetCursorPos(point.x, point.y)
    time.sleep(0.05)
    user32.mouse_event(2, 0, 0, 0, 0)
    if hold:
        time.sleep(hold)
    user32.mouse_event(4, 0, 0, 0, 0)
    time.sleep(wait)


def press(key, wait=0.3):
    user32.keybd_event(key, 0, 0, 0)
    time.sleep(0.03)
    user32.keybd_event(key, 0, 2, 0)
    time.sleep(wait)


TAB, SPACE, DOWN, HOME, ESCAPE = 0x09, 0x20, 0x28, 0x24, 0x1B


def use(hwnd):
    """What a tester does: every field and button once, a box, a few rows, then the keyboard."""
    for spot in [*FIELDS, *BUTTONS, CHECK, *ROWS, FIELDS[0]]:
        click(hwnd, spot)
    for _ in range(6):
        press(TAB)


@contextlib.contextmanager
def watching(app):
    desktop, tally = Desktop(), Tally()
    asker = Asker(lambda: Reader(desktop, app))
    watch = Watch(app, desktop, asker, tally)
    watch.start()
    assert watch.ready.wait(20)
    result = {}
    start = time.monotonic()
    try:
        yield result
    finally:
        time.sleep(0.3)
        watch.stop()
        watch.join(5)
    assert not watch.is_alive()
    result["report"] = build(
        tally,
        app,
        "Demo orders",
        seconds=time.monotonic() - start,
        day=date.today(),
        gave_up=watch.gave_up,
        first_ms=asker.first_ms,
    )
    print(to_text(result["report"]))
    print(json.dumps(result["report"]["controls"], indent=0))


def measure(folder, kind):
    with opened(folder, kind) as (app, hwnd), watching(app) as result:
        use(hwnd)
    return result["report"]


def keeps_no_content(report):
    both = json.dumps(report, ensure_ascii=False) + to_text(report)
    return [secret for secret in SECRETS if secret in both]


def labels(report):
    return {c["name"] for c in report["controls"]}


# -- the verdicts -----------------------------------------------------------------------------------------


def test_windows_forms_is_good(programs):
    report = measure(programs, "winforms")
    assert report["verdict"] == "good", report["meaning"]
    assert {"Save order", "Item", "Gift wrap"} <= labels(report)
    assert "txtItem" in {c["automation_id"] for c in report["controls"]}
    assert "gridLines" in {c["parent"] for c in report["controls"]}
    assert report["screens"][0]["identifier_of_window"] == "frmOrder"
    assert list(report["toolkits"])[0] == "WinForm"
    assert keeps_no_content(report) == []


def test_wpf_is_good_one_step_above_what_windows_gives(programs):
    report = measure(programs, "wpf")
    assert report["verdict"] == "good", report["meaning"]
    assert {"Save order", "Gift wrap"} <= labels(report)
    assert report["one_step_up"] >= 6  # the text inside each button
    assert "lstLines" in {c["parent"] for c in report["controls"]}
    assert keeps_no_content(report) == []


def test_plain_win32_is_good(programs):
    report = measure(programs, "win32")
    assert report["verdict"] == "good", report["meaning"]
    assert {"Save order", "Item"} <= labels(report)
    assert keeps_no_content(report) == []


def test_a_window_that_paints_everything_is_poor(programs):
    report = measure(programs, "drawn")
    assert report["verdict"] == "poor", report["meaning"]
    assert report["all"]["clear"] == 0 and report["all"]["looks"] >= 20
    assert report["focused"]["nothing"] >= 5  # Tab from field to field, and never a field
    assert keeps_no_content(report) == []


def test_a_painted_panel_with_an_identifier_is_poor_too(programs):
    report = measure(programs, "panel")
    assert report["verdict"] == "poor", report["meaning"]
    assert {w["area"] for w in report["weak"]} == {"formView"}
    assert keeps_no_content(report) == []


def test_a_painted_form_beside_a_field_that_keeps_the_keyboard_is_poor(programs):
    with opened(programs, "search") as (app, hwnd), watching(app) as result:
        for spot in [*FIELDS, *BUTTONS] * 2:
            click(hwnd, spot)
    report = result["report"]
    assert (report["verdict"], report["all"]["looks"], report["all"]["clear"]) == ("poor", 24, 2), report["meaning"]
    assert report["focus_moved_by_click"]["looks"] <= 1  # it was there from the start


def test_one_field_that_moves_over_a_painted_form_is_poor(programs):
    with opened(programs, "inplace") as (app, hwnd), watching(app) as result:
        for spot in FIELDS * 2:
            click(hwnd, spot)
        for _ in range(12):
            press(TAB)
    report = result["report"]
    assert (report["verdict"], report["all"]["clear"]) == ("poor", 0), report["meaning"]
    assert report["focused"]["looks"] == 12
    assert "edit called txtEditor, the same for several controls" in " ".join(to_text(report).split())


def test_fields_that_all_have_the_same_identifier_are_poor(programs):
    with opened(programs, "combos") as (app, hwnd), watching(app) as result:
        for spot in FIELDS:
            click(hwnd, spot)
        for _ in range(18):
            press(TAB)
    report = result["report"]
    assert (report["verdict"], report["all"]["looks"], report["all"]["clear"]) == ("poor", 24, 0), report["meaning"]
    assert "PART_EditableTextBox" in {w["automation_id"] for w in report["weak"]}


def test_menus_and_buttons_called_edit_or_view_have_a_label(programs):
    with opened(programs, "words") as (app, hwnd), watching(app) as result:
        for x in (15, 45, 80):
            click(hwnd, (x, -10), wait=0.6)
            press(ESCAPE)
            press(ESCAPE)
        for spot in BUTTONS:
            click(hwnd, spot)
    report = result["report"]
    assert {"File", "Edit", "View", "Calendar", "Image", "List", "Menu", "Table"} <= labels(report)
    assert report["clicked"]["clear"] == 9


@pytest.mark.parametrize("hold", [0.05, 0])
def test_a_tap_that_closes_a_window_is_not_held_against_the_program(programs, hold):
    with opened(programs, "dialogs") as (app, hwnd), watching(app) as result:
        for _ in range(12):
            click(hwnd, BUTTONS[0], 0.6, hold)
            click(find("Options", 5), (100, 114), 0.6, hold)
    report = result["report"]
    assert (report["clicked"]["looks"] + report["clicks_missed"], report["clicked"]["nothing"]) == (24, 0)
    if hold:
        assert (report["verdict"], report["clicks_missed"]) == ("good", 0)
    else:
        assert (report["verdict"], report["clicks_missed"] > 12) == ("not_enough", True)


def test_names_that_are_content_are_not_kept(programs):
    with opened(programs, "content") as (app, hwnd), watching(app) as result:
        for spot in [*FIELDS[:3], (60, 310), (60, 326)]:
            click(hwnd, spot)
            press(ESCAPE)
    report = result["report"]
    assert keeps_no_content(report) == []
    assert "Item" in labels(report)
    assert ("check_box", "lstPrint", "row") in {(c["type"], c["parent"], c["outcome"]) for c in report["controls"]}
    assert report["names_not_kept"]["content"] >= 3


@contextlib.contextmanager
def scaled(steps):
    """Scales the screen up by so many steps (100%, 125%, 150%...), as the settings of Windows do, then puts it back."""
    assert user32.SystemParametersInfoW(0x9F, steps, None, 1)
    time.sleep(3)
    try:
        yield
    finally:
        user32.SystemParametersInfoW(0x9F, 0, None, 1)
        time.sleep(3)


@pytest.mark.skipif(not os.environ.get("PROBE_CHANGE_SCALE"), reason="PROBE_CHANGE_SCALE not given")
def test_an_old_program_on_a_scaled_screen(programs):
    with scaled(2), opened(programs, "old") as (app, hwnd), watching(app) as result:
        desktop = Desktop()
        enlarged, says = desktop.scale(hwnd), user32.GetDpiForWindow(hwnd) / 96
        asker, point = Asker(lambda: Reader(desktop, app)), wintypes.POINT(150, 48)
        user32.ClientToScreen(hwnd, ctypes.byref(point))
        assert asker.ready.wait(20)
        asker.ask(Job("click", desktop.at(point.x, point.y, app), "click", point.x, point.y))
        time.sleep(0.5)
        left, _, right, _ = asker.answer().place
        asker.close()
        print("scale of the screen", enlarged, "what the window says", says, "width of a field", right - left)
        for i in range(6):
            click(hwnd, (150, 48 + 60 * i))  # 1.5 times where the program thinks it put them
    report = result["report"]
    assert (enlarged, says) == (1.5, 1.0)
    assert right - left == 630  # 420 for the program: more than the biggest size of a field, without the scale
    assert (report["clicked"]["looks"], report["clicked"]["clear"]) == (6, 6)


def test_a_program_with_one_good_and_one_painted_window_is_partial(programs):
    with opened(programs, "mixed") as (app, hwnd), watching(app) as result:
        second = find("Summary - Juniper Example")
        for spot in [*FIELDS, *BUTTONS]:  # the second window covers the rest
            click(hwnd, spot)
        for spot in [*FIELDS, *BUTTONS]:
            click(second, spot)
    report = result["report"]
    assert report["verdict"] == "partial", report["meaning"]
    good, painted = report["screens"]
    assert good["clear"] == good["looks"] and painted["clear"] == 0
    assert "screen 2" in " ".join(report["meaning"])
    assert keeps_no_content(report) == []


@pytest.mark.parametrize(("kind", "window"), [("menus", "frmMenus"), ("wpfmenus", "MenuWindow")])
def test_menus_and_lists_belong_to_the_screen_that_opened_them(programs, kind, window):
    with opened(programs, kind) as (app, hwnd), watching(app) as result:
        for spot in [(30, 12), (60, 36), (340, 91), (200, 134)]:  # a menu, its first line, a list, one of its lines
            click(hwnd, spot, wait=0.8)
    report = result["report"]
    assert [s["identifier_of_window"] for s in report["screens"]] == [window]
    assert report["clicked"]["looks"] == 4
    assert "Orders" in labels(report)
    assert ("list_item", "cmbCustomer") in {(c["type"], c["parent"]) for c in report["controls"]}
    if kind == "wpfmenus":
        assert "Duplicate order" in labels(report)
    else:  # Windows Forms only says "a menu" for all the lines of a menu
        assert [(w["type"], w["times"]) for w in report["weak"]] == [("menu", 1)]
    assert keeps_no_content(report) == []


def test_a_program_that_is_slow_to_answer_first_is_not_judged_on_that(programs):
    report = measure(programs, "slowstart")
    assert (report["verdict"], report["all"]["no_answer"]) == ("good", 0), report["meaning"]
    assert 3000 < report["speed"]["first_ms"] < 12000


def test_a_program_that_hangs_costs_looks_but_never_the_probe(programs):
    with opened(programs, "frozen") as (app, hwnd), watching(app) as result:
        click(hwnd, FIELDS[0])
        click(hwnd, BUTTONS[0])  # stops answering for 6 seconds
        start = time.monotonic()
        for spot in FIELDS[1:5]:
            click(hwnd, spot, wait=1.2)
        assert time.monotonic() - start < 6  # the mouse was never held up
        time.sleep(3)
        click(hwnd, FIELDS[5])
    report = result["report"]
    assert sum(report["speed"]["no_answer"].values()) >= 3
    assert not any("ended early" in line for line in report["cautions"])
    assert "txtNotes" in {c["automation_id"] for c in report["controls"]}  # it answers again afterwards


# -- the desktop ------------------------------------------------------------------------------------------


def test_the_list_of_open_programs(programs):
    with opened(programs, "win32") as (app, hwnd):
        desktop = Desktop()
        found = {p.app: p.name for p in desktop.programs()}
        assert found[app] == "Demo orders"
        assert desktop.blocked(app) is False
        user32.SetForegroundWindow(hwnd)
        assert desktop.front("other.exe") is None
        window = desktop.front(app)
        assert (window.hwnd, window.app, window.title) == (hwnd, app, TITLE)


def run_with_fewer_rights(command):
    """Starts a program as Windows starts one for a person who is not administrator (medium integrity)."""
    security, kernel = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    ours, fewer, sid = wintypes.HANDLE(), wintypes.HANDLE(), ctypes.c_void_p()

    def must(done):
        if not done:
            raise ctypes.WinError(ctypes.get_last_error())

    class Label(ctypes.Structure):
        _fields_ = [("sid", ctypes.c_void_p), ("attributes", wintypes.DWORD)]

    must(security.OpenProcessToken(wintypes.HANDLE(kernel.GetCurrentProcess()), 0xF01FF, ctypes.byref(ours)))
    must(security.DuplicateTokenEx(ours, 0x2000000, None, 2, 1, ctypes.byref(fewer)))
    must(security.ConvertStringSidToSidW("S-1-16-8192", ctypes.byref(sid)))
    must(security.SetTokenInformation(fewer, 25, ctypes.byref(Label(sid, 0x20)), ctypes.sizeof(Label) + 12))
    startup, process = ctypes.create_string_buffer(104), (ctypes.c_void_p * 3)()
    ctypes.cast(startup, ctypes.POINTER(wintypes.DWORD))[0] = 104
    line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
    must(security.CreateProcessAsUserW(fewer, None, line, None, None, False, 0x08000000, None, None, startup, process))


ASK = """
import json, sys
root, app, result = sys.argv[1:]
sys.path.insert(0, root)
from probe.desktop import Desktop, dpi_aware
from probe.reader import Reader
from probe.watch import Job

dpi_aware()
desktop = Desktop()
found = {"blocked": desktop.blocked(app)}
try:
    found["look"] = str(Reader(desktop, app).read(Job("click", desktop.at(200, 90, app), "click", 200, 90)).look)
except Exception as error:
    found["look"] = repr(error)
open(result, "w").write(json.dumps(found))
"""


def test_a_program_with_more_rights_than_the_probe_is_noticed(programs, tmp_path):
    """The demo has the rights of an administrator here, and the one who asks does not."""
    script, result = tmp_path / "ask.py", tmp_path / "result.json"
    with opened(programs, "win32") as (app, hwnd):
        script.write_text(ASK, encoding="utf-8")
        run_with_fewer_rights([sys.executable, str(script), str(ROOT), app, str(result)])
        end = time.monotonic() + 25
        while not result.exists() and time.monotonic() < end:
            time.sleep(0.2)
        time.sleep(0.5)
    found = json.loads(result.read_text(encoding="utf-8"))
    print(found)
    assert found["blocked"] is True
    assert "denied" in found["look"]  # what every lookup would have answered


def test_a_quick_tap_between_two_checks_is_not_lost():
    desktop = Desktop()
    desktop.pressed("tab")
    press(TAB, wait=0)
    assert desktop.pressed("tab") is True
    assert desktop.pressed("tab") is False


def test_alt_tab_is_not_a_move_to_the_next_field():
    desktop = Desktop()
    desktop.pressed("tab")
    user32.keybd_event(0x12, 0, 0, 0)
    try:
        press(TAB, wait=0)
        assert desktop.pressed("tab") is False
    finally:
        user32.keybd_event(0x12, 0, 2, 0)
        press(ESCAPE)


# -- the whole tool, as a tester uses it -------------------------------------------------------------------


@pytest.mark.parametrize("built", [False, True], ids=["source", "exe"])
def test_from_the_list_of_programs_to_the_report(programs, tmp_path, built):
    if built and not os.environ.get("PROBE_EXE"):
        pytest.skip("PROBE_EXE not given")
    command = [os.environ["PROBE_EXE"]] if built else [sys.executable, "-m", "probe"]
    with opened(programs, "winforms") as (app, hwnd):
        process = subprocess.Popen(command, cwd=ROOT, env={**os.environ, "LOCALAPPDATA": str(tmp_path)})
        try:
            window = find("Control probe", 40)
            time.sleep(1.5)
            names = [p.app for p in Desktop().programs() if p.name != "Control probe" and p.app != "controlprobe.exe"]
            user32.SetForegroundWindow(window)
            time.sleep(0.3)
            press(HOME)
            for _ in range(names.index(app)):
                press(DOWN, wait=0.05)
            screenshot("1-choose", built)
            press(0x0D, wait=4)  # Enter starts. "Watching" comes up when the program has answered once
            use(hwnd)
            screenshot("2-watch", built)
            assert user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(300, 300)), 2) == hwnd  # not hidden by ours
            user32.SetForegroundWindow(window)
            time.sleep(0.3)
            press(SPACE, wait=2.5)  # the Stop button has the focus
            screenshot("3-report", built)
            files = sorted((tmp_path / "ControlProbe" / "reports").iterdir())
            user32.PostMessageW(window, 0x10, 0, 0)  # closed by its cross
            assert process.wait(15) == 0
        finally:
            subprocess.run(["taskkill", "/f", "/t", "/pid", str(process.pid)], capture_output=True, timeout=20)
    assert [f.suffix for f in files] == [".json", ".txt"]
    report = json.loads(files[0].read_text(encoding="utf-8"))
    assert (report["program"], report["verdict"]) == ({"file": app, "name": "Demo orders"}, "good")
    assert keeps_no_content(report) == []


def screenshot(name, built):
    folder = os.environ.get("PROBE_SCREENSHOTS")
    if folder:
        from PIL import ImageGrab

        Path(folder).mkdir(exist_ok=True)
        ImageGrab.grab().save(Path(folder, f"{'exe' if built else 'source'}-{name}.png"))
