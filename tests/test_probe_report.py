"""The one-page report: figures, verdict, and what it must never hold."""

import json
from dataclasses import replace
from datetime import date

import pytest

from probe.look import CLEAR, KIND, NO_ANSWER, NOTHING, ROW, Look
from probe.report import Tally, build, save, to_text
from probe.watch import Answer, Job, Window

DEMO = Window(hwnd=900, app="demo.exe", title="", class_name="Demo")
SAVE = Look(
    CLEAR,
    "button",
    name="Save order",
    automation_id="btnSave",
    framework="WPF",
    up=1,
    has_name=True,
    has_id=True,
    has_type=True,
)
ITEM = Look(CLEAR, "edit", automation_id="txtItem", framework="WPF", why_no_name="none", has_id=True, has_type=True)
LINE = Look(ROW, "list_item", parent="lstOrders", framework="WPF", why_no_name="content", has_type=True, otherwise=ROW)
CELL = Look(ROW, "data_item", parent="gridForm", why_no_name="none", has_type=True, otherwise=ROW)
FIELD = Look(KIND, "edit", class_name="TEdit", parent="pnlLines", why_no_name="none", has_type=True)
PAINTED = Look(NOTHING, "pane", area="formView", class_name="WindowsForms10.Window.8", framework="WinForm")
SILENT = Look(NO_ANSWER)
MAIN = ("Demo", "frmMain", "Main - Juniper Example")
FORM = ("Demo", "frmReturn", "Return 2025 - Juniper Example")


def tally(*groups):
    """groups: (how many, look, clicked or focused, screen)"""
    made = Tally(clock=lambda: 0.0)
    for n, look, how, screen in groups:
        for i in range(n):
            job = Job("click", DEMO, "click", 1, 2)
            made.add(how, Answer(job, look, i, screen, 4.0 + i, 3.0, "time" if look is SILENT else None))
    return made


def at(*spots, look=ITEM, screen=MAIN):
    """The report on looks at (which control, on which line of the window)."""
    made = Tally(clock=lambda: 0.0)
    for token, line in spots:
        place = (150, 40 * line, 350, 40 * line + 24)
        made.add("clicked", Answer(Job("click", DEMO, "click"), look, token, screen, 4.0, 3.0, place=place))
    return build(made, "demo.exe", "Demo Orders", seconds=300, day=date(2026, 12, 26))


def report(*groups, **more):
    return build(tally(*groups), "demo.exe", "Demo Orders", seconds=300, day=date(2026, 12, 26), **more)


# -- verdict ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("clear", "nothing", "verdict"),
    [
        (20, 0, "good"),
        (80, 20, "good"),
        (79, 21, "partial"),
        (40, 60, "partial"),
        (39, 61, "poor"),
        (0, 20, "poor"),
        (19, 0, "not_enough"),
        (0, 0, "not_enough"),
    ],
)
def test_the_verdict_follows_the_share_of_controls_we_could_tell(clear, nothing, verdict):
    # many small screens, so that none of them is weak on its own
    groups = [(1, SAVE, "clicked", ("Demo", f"s{i % 20}", "")) for i in range(clear)]
    groups += [(1, PAINTED, "clicked", ("Demo", f"s{i % 20}", "")) for i in range(nothing)]
    assert report(*groups)["verdict"] == verdict


def test_one_screen_that_shows_nothing_is_enough_to_refuse_a_good_verdict():
    got = report((90, SAVE, "clicked", MAIN), (10, PAINTED, "clicked", FORM))
    assert got["all"]["clear"] == 90
    assert got["verdict"] == "partial"
    assert "screen 2" in " ".join(got["meaning"]).lower()


def test_a_program_that_often_does_not_answer_is_not_good():
    got = report((88, SAVE, "clicked", MAIN), (12, SILENT, "clicked", MAIN))
    assert got["verdict"] == "partial"
    assert "12 times" in " ".join(got["meaning"]) and "list below" not in " ".join(got["meaning"])


def test_one_field_that_moves_over_a_painted_form_does_not_tell_which_line_was_used():
    got = at(*[(1, i % 9) for i in range(27)])
    assert (got["verdict"], got["all"]["clear"], got["all"]["kind"]) == ("poor", 0, 27)
    assert "27 x  edit called txtItem, the same for several controls (screen 1)" in to_text(got)


def test_the_same_identifier_on_every_field_does_not_tell_which_one_was_used():
    # the inside of every drop-down field of WPF is called PART_EditableTextBox
    got = at(*[(i % 9, i % 9) for i in range(27)])
    assert (got["verdict"], got["all"]["clear"]) == ("poor", 0)
    assert any("several controls: 1" in line for line in got["cautions"])


def test_two_fields_with_the_same_label_on_the_screen_together_cannot_be_told_apart():
    assert at(*[(i % 2, i % 2) for i in range(20)])["all"]["clear"] == 0


def test_a_page_opened_again_makes_its_controls_anew_and_they_are_still_the_same():
    got = at(*[(i, 1) for i in range(20)])
    assert (got["verdict"], got["all"]["clear"], got["cautions"]) == ("good", 20, [])


def test_a_form_that_scrolls_or_a_window_that_grows_moves_controls_that_are_still_the_same():
    assert at(*[(1, i // 10) for i in range(20)])["all"]["clear"] == 20  # two places
    assert at(*[(1, i / 10) for i in range(5)] * 4)["all"]["clear"] == 20  # a little at a time


def test_the_lines_of_a_drop_down_field_are_known_by_their_field_wherever_they_are():
    line = Look(CLEAR, "list_item", parent="cmbCustomer", why_no_name="content", has_type=True)
    assert at(*[(i, i) for i in range(20)], look=line)["all"]["clear"] == 20
    named = replace(line, automation_id="line", has_id=True)
    assert at(*[(i, i) for i in range(20)], look=named)["all"]["clear"] == 0


def test_a_field_that_moves_over_a_grid_tells_at_least_the_grid():
    got = at(*[(1, i) for i in range(20)], look=replace(ITEM, parent="gridForm", otherwise=ROW))
    assert (got["verdict"], got["all"]["row"]) == ("partial", 20)
    assert "the same for several controls, in gridForm" in " ".join(to_text(got).split())


def test_a_form_that_is_one_big_grid_is_not_good():
    got = report((30, CELL, "clicked", MAIN))
    assert (got["verdict"], got["all"]["clear"], got["all"]["row"]) == ("partial", 0, 30)
    assert "0 times out of 30. For 30 more, it only said which list or grid" in " ".join(got["meaning"])
    assert report(*[(5, CELL, "clicked", ("Demo", f"s{i}", "")) for i in range(6)])["verdict"] == "partial"
    # one screen is enough
    got = report((60, SAVE, "clicked", MAIN), (9, CELL, "clicked", FORM), (3, SAVE, "clicked", FORM))
    assert got["verdict"] == "partial" and "screen 2" in " ".join(got["meaning"])


def test_a_few_lines_of_a_list_are_nothing_to_worry_about():
    assert report((20, SAVE, "clicked", MAIN), (10, LINE, "clicked", MAIN))["verdict"] == "good"


def test_a_painted_window_does_not_hide_behind_a_good_one():
    got = report((36, SAVE, "clicked", MAIN), (1, ITEM, "clicked", FORM), (8, PAINTED, "clicked", FORM))
    assert got["all"]["clear"] > 0.8 * got["all"]["looks"]
    assert got["verdict"] == "partial" and "screen 2" in " ".join(got["meaning"])


def test_a_screen_seen_too_little_is_not_called_weak():
    for looks, verdict in ((4, "good"), (5, "partial")):
        assert report((90, SAVE, "clicked", MAIN), (looks, PAINTED, "clicked", FORM))["verdict"] == verdict
    for looks, verdict in ((9, "good"), (10, "partial")):  # a few lines of a list are normal
        assert report((90, SAVE, "clicked", MAIN), (looks, LINE, "clicked", FORM))["verdict"] == verdict


def test_when_most_clicks_were_taps_there_is_nothing_to_say():
    for missed, verdict in ((30, "good"), (31, "not_enough")):
        made = tally((30, SAVE, "clicked", MAIN))
        for _ in range(missed):
            made.miss()
        got = build(made, "demo.exe", "", seconds=300, day=date(2026, 12, 26))
        assert got["verdict"] == verdict
    assert "too short" in " ".join(got["meaning"]) and "mouse" in " ".join(got["meaning"])


def test_a_program_run_as_administrator_was_not_measured():
    got = report((50, PAINTED, "clicked", MAIN), blocked=True)
    assert got["verdict"] == "not_measured"
    assert "administrator" in " ".join(got["meaning"])


def test_an_early_end_is_said():
    assert any("ended early" in line for line in report((30, SAVE, "clicked", MAIN), gave_up=True)["cautions"])


def test_every_verdict_says_what_it_means_for_recording():
    groups = {
        "good": [(30, SAVE, "clicked", MAIN)], "partial": [(30, SAVE, "clicked", MAIN), (30, PAINTED, "clicked", MAIN)],
        "poor": [(30, PAINTED, "clicked", MAIN)], "not_enough": [(3, SAVE, "clicked", MAIN)],
    }  # fmt: skip
    for verdict, looks in groups.items():
        got = report(*looks)
        assert got["verdict"] == verdict and got["meaning"]
        assert all(line in " ".join(to_text(got).split()) for line in got["meaning"])


# -- figures ----------------------------------------------------------------------------------------------


def test_the_shares_for_all_for_clicks_and_for_fields():
    got = report((6, SAVE, "clicked", MAIN), (3, ITEM, "focused", MAIN), (1, FIELD, "focused", MAIN))
    assert got["all"] == {
        "looks": 10,
        "name": 6,
        "identifier": 9,
        "type": 10,
        "clear": 9,
        "row": 0,
        "kind": 1,
        "nothing": 0,
        "no_answer": 0,
    }
    assert (got["clicked"]["looks"], got["focused"]["looks"], got["focused"]["identifier"]) == (6, 4, 3)


def test_screens_are_numbered_as_they_come_and_named_by_shape():
    got = report((2, SAVE, "clicked", MAIN), (3, PAINTED, "clicked", FORM), (1, SAVE, "clicked", MAIN))
    first, second = got["screens"]
    assert (first["number"], first["looks"], first["clear"], first["identifier_of_window"]) == (1, 3, 3, "frmMain")
    assert (second["number"], second["looks"], second["nothing"], second["title_shape"]) == (2, 3, 3, "Aa 0 - Aa Aa")


def test_the_same_window_with_another_title_is_another_screen():
    assert (
        len(
            report((1, SAVE, "clicked", ("Demo", None, "Page A")), (1, SAVE, "clicked", ("Demo", None, "Page B")))[
                "screens"
            ]
        )
        == 2
    )


def test_the_mark_of_unsaved_work_does_not_make_another_screen():
    saved, unsaved = ("Demo", None, "Return - Demo"), ("Demo", None, "Return* - Demo")
    assert len(report((1, SAVE, "clicked", saved), (1, SAVE, "clicked", unsaved))["screens"]) == 1


def test_a_window_first_seen_without_an_answer_is_still_one_screen():
    made = Tally(clock=lambda: 0.0)
    window = Window(hwnd=900, app="demo.exe", title="Order 1001*", class_name="Demo")
    for look, screen in ((SILENT, None), (SAVE, ("Demo", "frmOrder", "Order 1001*")), (SILENT, None)):
        made.add("clicked", Answer(Job("click", window, "click"), look, 1, screen, 4.0))
    screens = build(made, "demo.exe", "", seconds=9, day=date(2026, 12, 26))["screens"]
    assert [(s["identifier_of_window"], s["looks"]) for s in screens] == [("frmOrder", 3)]


def test_a_number_is_never_given_to_two_screens():
    options, unknown = ("Dlg", "frmOptions", "Options"), ("Dlg", None, "Options")  # it closed during the look
    one = [(1, SAVE, "clicked", options), (1, SAVE, "clicked", unknown), (1, SAVE, "clicked", options)]
    got = report(*one, (12, PAINTED, "clicked", FORM))
    assert [(s["number"], s["identifier_of_window"], s["looks"]) for s in got["screens"]] == [
        (1, "frmOptions", 3),
        (2, "frmReturn", 12),
    ]


def test_a_slow_first_answer_is_told():
    got = report((20, SAVE, "clicked", MAIN), first_ms=3210.0)
    assert got["speed"]["first_ms"] == 3210.0
    assert "The first answer took 3.2 s" in " ".join(to_text(got).split())
    assert "first answer" not in to_text(report((20, SAVE, "clicked", MAIN), first_ms=40.0))  # nothing to worry about


def test_the_time_of_the_lookups():
    got = report((10, SAVE, "clicked", MAIN), (2, SILENT, "clicked", MAIN))["speed"]
    assert got == {
        "first_ms": None,
        "measured": 10,
        "half_under_ms": 11.0,  # 3 of them to find what holds the control
        "nine_in_ten_under_ms": 15.0,
        "slowest_ms": 16.0,
        "holder_half_under_ms": 3.0,
        "no_answer": {"time": 2},
    }


def test_the_page_says_in_words_what_was_missing():
    page = to_text(
        report(
            (3, FIELD, "clicked", MAIN), (5, PAINTED, "clicked", FORM), (1, Look(NOTHING, "window"), "clicked", FORM)
        )
    )
    assert " 5 x  only a pane called formView (screen 2)" in page
    assert " 3 x  edit without label or identifier, in pnlLines, class TEdit (screen 1)" in page
    assert " 1 x  only the window (screen 2)" in page


def test_the_controls_that_told_nothing_are_grouped_and_say_where():
    got = report((3, FIELD, "clicked", MAIN), (5, PAINTED, "clicked", FORM), (30, SAVE, "clicked", MAIN))["weak"]
    assert [
        (w["times"], w["outcome"], w["type"], w["class_name"], w["parent"], w["area"], w["screens"]) for w in got
    ] == [
        (5, NOTHING, "pane", "WindowsForms10.Window.8", None, "formView", [2]),
        (3, KIND, "edit", "TEdit", "pnlLines", None, [1]),
    ]


def test_a_long_line_goes_on_below_and_loses_nothing():
    row = Look(KIND, "list_item", class_name="ListBoxItemContainer", parent="cmbCustomerOfTheOrder", has_type=True)
    page = to_text(report((20, row, "clicked", MAIN)))
    assert "class ListBoxItemContainer (screen 1)" in " ".join(page.split())


def test_slow_lookups_are_told_once_there_are_enough_to_judge():
    def slow(n, ms, holder_ms):
        made = Tally(clock=lambda: 0.0)
        for _ in range(n):
            made.add("clicked", Answer(Job("click", DEMO, "click"), SAVE, 1, MAIN, ms, holder_ms))
        return build(made, "demo.exe", "", seconds=9, day=date(2026, 12, 26))["cautions"]

    assert "300 ms" in " ".join(slow(20, 300.0, None)) and slow(19, 300.0, None) == []
    assert "654 ms" in " ".join(slow(20, 4.0, 650.0))  # quick to find, slow to say what holds it


def test_what_a_recorder_must_know_about_this_program():
    got = report((25, SAVE, "clicked", MAIN), (5, LINE, "clicked", MAIN))
    assert got["one_step_up"] == 25
    assert got["names_not_kept"] == {"content": 5}
    assert got["toolkits"] == {"WPF": 30}
    page = to_text(got)
    assert "inside the control: 25." in page and "not a label: 5." in page


def test_where_a_click_sends_the_keyboard_is_told_apart():
    got = report((20, PAINTED, "clicked", MAIN), (15, ITEM, "after_click", MAIN), (5, FIELD, "after_click", MAIN))
    assert (got["verdict"], got["all"]["looks"], got["focused"]["looks"]) == ("poor", 20, 0)
    page = " ".join(to_text(got).split())
    assert "under the mouse: 20. We could tell which field: 15. This is not in the result." in page
    assert "txtItem" not in page + json.dumps(got)


def test_a_name_that_was_left_out_unchecked_is_said():
    got = report((3, replace(FIELD, why_no_name="not_checked"), "clicked", MAIN))
    assert "could not be read to compare: 3." in " ".join(to_text(got).split())


# -- the page ---------------------------------------------------------------------------------------------


def test_the_report_fits_on_one_page_even_with_many_screens():
    looks = [
        (
            12,
            Look(NOTHING, "pane", class_name=f"Class{i}", area=f"area{i}"),
            "clicked",
            ("Demo", f"frm{i}", f"Title {i}"),
        )
        for i in range(40)
    ]
    page, names = to_text(report(*looks)).split("NAMES IN THIS REPORT")
    assert len(page.splitlines()) <= 66 and max(map(len, (page + names).splitlines())) <= 96
    assert "area39" in names  # the names come after the page, all of them


def test_no_figure_is_shown_for_nothing():
    page = to_text(report())
    assert "%" not in page and "NOT ENOUGH" in page and "Was it the right program?" in page


def test_the_report_never_holds_a_title_or_a_name_of_content():
    got = report((30, SAVE, "clicked", MAIN), (30, LINE, "clicked", FORM))
    both = json.dumps(got) + to_text(got)
    for secret in ("Juniper", "Example", "2025"):
        assert secret not in both


def test_a_client_in_the_title_of_another_window_is_only_shown_by_its_shape():
    close = replace(SAVE, name="Close Juniper", automation_id="Juniper-Example-1", parent="Example_Juniper")
    got = report((3, close, "clicked", ("Demo", "Juniper.Example", "Close")), (3, PAINTED, "clicked", MAIN))
    both = json.dumps(got) + to_text(got)
    assert "Juniper" not in both and "Example" not in both
    assert (got["controls"][0]["name"], got["controls"][0]["name_is_shape"]) == ("Aa Aa", True)
    assert got["controls"][0]["automation_id"] == "Aa-Aa-0" and got["all"]["identifier"] == 3


def test_the_person_who_reads_the_page_has_seen_every_name_of_the_other_file():
    got = report(
        (22, SAVE, "clicked", MAIN),
        (1, Look(CLEAR, "check_box", name="Van Dyke", has_name=True, has_type=True), "clicked", MAIN),
        (1, Look(CLEAR, "button", name="Ann Juniper", automation_id="ann-1", has_name=True), "clicked", ("X", "frmX", "")),
        *[(2, replace(PAINTED, area=f"area{i}", class_name=f"Class{i}"), "clicked", (f"W{i}", f"f{i}", "")) for i in range(30)],
        (1, LINE, "clicked", MAIN), (1, FIELD, "clicked", MAIN),
    )  # fmt: skip
    page = " ".join(to_text(got).split())
    keys = ("automation_id", "parent", "area", "class_name", "identifier_of_window")
    kept = [row["name"] for row in got["controls"] + got["weak"]]
    kept += [row.get(key) for row in got["controls"] + got["weak"] + got["screens"] for key in keys]
    assert {"Ann Juniper", "ann-1", "frmX", "area29", "f29"} <= set(kept)
    assert [name for name in kept if name and f"{name} (" not in page] == []
    assert "Save order (22)" in page and "Van Dyke (1)" in page


def test_the_two_files_are_saved_with_the_same_name(tmp_path):
    got = report((30, SAVE, "clicked", MAIN))
    page, data = save(got, tmp_path / "reports", "1432")
    assert (page.name, data.name) == ("probe-demo-2026-12-26-1432.txt", "probe-demo-2026-12-26-1432.json")
    assert json.loads(data.read_text(encoding="utf-8")) == got
    assert page.read_text(encoding="utf-8") == to_text(got)


def test_the_name_of_a_program_cannot_leave_the_folder(tmp_path):
    got = report((30, SAVE, "clicked", MAIN))
    got["program"]["file"] = r"..\..\a b/ç.exe"
    page, _ = save(got, tmp_path, "1432")
    assert page.parent == tmp_path and page.name == "probe-a-b-2026-12-26-1432.txt"
