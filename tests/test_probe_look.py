"""What the probe keeps of one control, and how it judges it. Invented windows only."""

import pytest

from probe.look import CLEAR, KIND, NOTHING, ROW, Element, describe
from probe.names import class_name, identifier, label, shape, shown

ROOT, POPUP = 900, 901  # the numbers of the window, and of the small one that a list or a menu opens
TITLE = "Order 1001 - Juniper Example"


def el(type, name="", id="", cls="", hwnd=0, size=(150, 28), **more) -> Element:
    return Element(type=type, name=name, automation_id=id, class_name=cls, hwnd=hwnd, size=size, **more)


WINDOW = el("window", TITLE, "frmOrder", hwnd=ROOT, size=(1200, 800))


def look(*chain, **more):
    return describe([*chain, WINDOW], {ROOT, POPUP}, **more)


# -- one control ------------------------------------------------------------------------------------------


def test_a_button_with_a_label_and_an_identifier():
    got = look(el("button", "Save order", "btnSave"))
    assert (got.outcome, got.type, got.name, got.automation_id) == (CLEAR, "button", "Save order", "btnSave")
    assert (got.has_name, got.has_id, got.has_type) == (True, True, True)


def test_a_field_with_an_identifier_only():
    got = look(el("edit", "", "txtItem"))
    assert (got.outcome, got.has_name, got.has_id, got.has_type) == (CLEAR, False, True, True)


def test_a_field_with_neither_only_tells_its_kind():
    got = look(el("edit"))
    assert (got.outcome, got.has_name, got.has_id, got.has_type) == (KIND, False, False, True)


def test_the_window_itself_is_nothing_even_with_a_title_and_an_identifier():
    got = look()
    assert (got.outcome, got.has_name, got.has_id, got.has_type) == (NOTHING, False, False, False)


def test_a_big_named_panel_is_nothing_because_every_click_gives_the_same_answer():
    got = look(el("pane", "", "formView", size=(580, 440)))
    assert (got.outcome, got.has_id) == (NOTHING, False)
    assert got.area == "formView"  # still worth telling: this is where the program paints its own controls


def test_a_small_panel_with_an_identifier_is_a_control():
    # toolkits often show their own fields and buttons as panels
    got = look(el("pane", "", "txtAmount", size=(200, 24)))
    assert (got.outcome, got.has_id, got.has_type) == (CLEAR, True, False)


def test_the_size_of_a_control_follows_the_scale_of_the_screen():
    chain = el("pane", "", "txtAmount", size=(800, 100))
    assert look(chain).outcome == NOTHING
    assert look(chain, scale=2.0).outcome == CLEAR


def test_a_click_on_the_text_inside_a_button_is_a_click_on_the_button():
    # what WPF programs answer (seen on Windows on 2026-12-26)
    got = look(el("text", "Save order"), el("button", "Save order"))
    assert (got.outcome, got.type, got.name, got.up) == (CLEAR, "button", "Save order", 1)


def test_a_text_on_its_own_stays_a_text():
    got = look(el("text", "Item"))
    assert (got.outcome, got.type, got.name, got.up) == (KIND, "text", None, 0)


def test_only_the_list_of_a_row_is_known_and_its_name_is_not_kept():
    got = look(
        el("text", "Juniper Example"), el("list_item", "Juniper Example"), el("list", "", "lstClients", size=(500, 400))
    )
    assert (got.outcome, got.type, got.parent, got.has_name) == (ROW, "list_item", "lstClients", False)
    assert "Juniper" not in repr(got)


@pytest.mark.parametrize("kind", ["check_box", "radio_button"])
def test_a_box_that_is_a_line_of_a_list_is_named_after_its_content(kind):
    # what Windows Forms answers for a list of boxes to tick, such as "which clients to print"
    lines = el("list", "", "lstPrint", size=(500, 400))
    got = look(el(kind, "Van Dyke"), lines)
    assert (got.outcome, got.has_name, got.why_no_name, got.parent) == (ROW, False, "content", "lstPrint")
    assert look(el(kind, "Gift wrap"), el("group", "", "grpOptions")).name == "Gift wrap"


def test_what_holds_a_control_is_never_its_own_window():
    # the number of a small window without a title that a menu or a list opened
    assert look(el("edit"), el("pane", "", "popup", hwnd=POPUP)).parent is None


def test_a_line_of_a_list_that_drops_down_is_known_by_its_field():
    # what Windows Forms answers: the list is a window of its own, without a title
    got = look(
        el("list_item", "Juniper Example, 12 lamps"),
        el("list", "Customer", "", "ComboLBox", hwnd=POPUP),
        el("combo_box", "Customer", "cmbCustomer"),
    )
    assert (got.outcome, got.type, got.parent, got.has_name) == (CLEAR, "list_item", "cmbCustomer", False)


def test_a_menu_that_only_answers_as_a_whole_tells_nothing():
    # what Windows Forms answers for a line of a menu
    assert look(el("menu", "OrdersDropDown", "", hwnd=POPUP, size=(156, 48))).outcome == NOTHING


def test_a_row_of_an_unknown_list_only_tells_its_kind():
    assert look(el("list_item", "Juniper Example"), el("list"), el("pane", "", "panel3")).outcome == KIND


def test_only_the_grid_of_the_editor_of_a_cell_is_known():
    # what Windows Forms answers: an identifier that is only the number of the window
    chain = (
        el("edit", "Editing Control", "66100", hwnd=66100),
        el("pane", "Editing Panel", "66098", hwnd=66098),
        el("table", "", "gridLines"),
    )
    got = look(*chain)
    assert (got.outcome, got.parent, got.has_name, got.has_id) == (ROW, "gridLines", False, False)


def test_title_bars_and_scroll_bars_say_nothing_about_the_program():
    # Windows draws them for every program, even one that shows none of its own controls
    assert look(el("button", "Close", "Close"), el("title_bar", "", "TitleBar")) is None
    assert look(el("thumb"), el("scroll_bar")) is None


def test_nothing_at_all_about_a_password_field():
    assert look(el("edit", "Password", "txtPassword", password=True)) is None
    assert look(el("text", "x"), el("edit", "Password", password=True)) is None


def test_a_field_named_after_its_content_has_no_name():
    got = look(el("edit", "Juniper Example", "txtClient"), value="Juniper Example ")
    assert (got.has_name, got.name) == (False, None)
    assert "Juniper" not in repr(got)


@pytest.mark.parametrize("kind", ["edit", "combo_box"])
def test_a_field_whose_content_could_not_be_read_has_no_name_either(kind):
    # its name may well be its content
    got = look(el(kind, "Juniper Example", "txtClient"), value=None)
    assert (got.has_name, got.name, got.why_no_name) == (False, None, "not_checked")
    assert look(el("button", "Save order"), value=None).name == "Save order"  # a button has no content


def test_no_answer_at_all_is_nothing():
    assert describe([], {ROOT}).outcome == NOTHING


# -- names ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["Save order", "Print\tCtrl+P", "T2125", "Quantité", "Delete 3 lines", "OK", "Add…"])
def test_usable_labels(name):
    assert label("button", name) == (" ".join(name.split()), None)


@pytest.mark.parametrize("name", ["Edit", "View", "Window", "Table", "Calendar", "Image", "List", "Menu", "Form"])
def test_the_word_for_a_type_of_control_is_a_label_like_any_other_on_a_menu_or_a_button(name):
    for kind in ("menu_item", "button", "split_button", "header_item", "tab_item", "check_box"):
        assert label(kind, name) == (name, None)


@pytest.mark.parametrize(
    ("kind", "name", "why"),
    [
        ("button", "", "none"),
        ("button", "  \u200b ", "none"),
        ("list_item", "Juniper Example", "content"),
        ("data_item", "Total Row 4", "content"),
        ("hyperlink", "Juniper Example", "content"),
        ("button", "juniper@example.com", "data"),
        ("button", r"C:\Clients\Juniper", "data"),
        ("button", "Juniper 2025.xlsx", "data"),
        ("button", "123-456-789", "data"),
        ("button", "x" * 81, "data"),
        ("edit", "Editing Control", "generic"),
        ("edit", "Edit", "generic"),
        ("edit", "Text Box", "generic"),
        ("combo_box", "ComboBox", "generic"),
        ("button", "Button", "generic"),
        ("check_box", "CheckBox", "generic"),
        ("button", "...", "generic"),
        ("button", "MyProgram.Views.OrderLine", "generic"),
        ("button", "System.Windows.Controls.StackPanel", "generic"),
    ],
)
def test_names_that_are_no_use(kind, name, why):
    assert label(kind, name) == (None, why)


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("T2125", "button"),  # a form, or a number that belongs to a client: we cannot tell
        ("Juniper, Ann", "button"),
        ("Juniper Example", "button"),  # it is in the title of the window
        ("Close Juniper Example", "button"),
        ("Summary", "tab_item"),  # tabs are often named after what is open
        ("Open J. Maple", "button"),
        ("Maple Ltd", "button"),
        ("1 Juniper, Ann", "menu_item"),  # the last files opened
        ("2 Birch", "menu_item"),
        ("Open Juniper, Ann", "menu_item"),
        ("Van Dyke, Ann", "check_box"),
        ("De La Cruz, Maria", "check_box"),
        ("Juniper,Ann", "button"),
    ],
)
def test_labels_that_look_like_data_are_only_shown_by_their_shape(name, kind):
    assert shown(kind, name, [TITLE]) == shape(name)


@pytest.mark.parametrize(
    ("name", "title"),
    [
        ("Close Ann Juniper", "Orders - [Ann Juniper]"),
        ("Ann Juniper", "Ann Juniper (2025)"),
        ("Close Ann Juniper", "Orders: Juniper, Ann"),
        ("Open Juniper", "Juniper, Ann - Orders"),
        ("Close Ann Juniper", "Ann Juniper* - Orders"),
    ],
)
def test_a_client_in_any_title_of_the_program_is_not_shown(name, title):
    assert shown("button", name, ["Main window", title]) == shape(name)
    assert shown("button", name, ["Main window"]) == name


def test_an_identifier_made_of_the_words_of_a_title_is_not_shown():
    assert shown("identifier", "Juniper-Ann-2025", ["Juniper, Ann - Orders"]) == "Aa-Aa-0"
    for name in ("frmOrder", "txtItem", "1001", "OrderForm"):
        assert shown("identifier", name, [TITLE, "Options"]) == name


@pytest.mark.parametrize("name", ["Save order", "New order", "Print...", "OK", "Delete 3 lines"])
def test_plain_labels_are_shown(name):
    assert shown("button", name, [TITLE]) == name


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Juniper Example", "Aa Aa"),
        ("Order 1001 - Juniper, Ann", "Aa 0 - Aa, Aa"),
        ("jean@example.com", "a@a.a"),
        ("123-456-789", "0-0-0"),
        ("ÉCOLE d'été", "A a'a"),
        ("山田", "a"),
        ("a\u200bb\nc", "a a"),
        ("", ""),
    ],
)
def test_a_shape_tells_neither_the_letters_nor_how_many(text, expected):
    assert shape(text) == expected


def test_a_shape_is_short():
    assert len(shape("a1" * 400)) <= 40


@pytest.mark.parametrize("text", ["txtItem", "1001", "Order_Form.v2", "frm:order-1", "_x"])
def test_usable_identifiers(text):
    assert identifier(text, 66100) == text


@pytest.mark.parametrize(
    "text",
    [
        "", "66100", "0001023C", "65535", "0", "Item 57632", "Juniper Example", "ann@example.com", "x" * 81, "123456789",
        "b1946ac9-2492-4d23-8a77-0123456789ab", "pane_b1946ac9-2492-4d23-8a77-0123456789ab", "$Item",
    ],
)  # fmt: skip
def test_identifiers_that_are_no_use(text):
    assert identifier(text, 66100 if text != "0001023C" else 0x1023C) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("WindowsForms10.EDIT.app.0.1ca0192_r6_ad1", "WindowsForms10.EDIT"),
        ("HwndWrapper[Demo.exe;Ann Juniper;b1946ac9-2492-4d23-8a77-0123456789ab]", "HwndWrapper"),
        ("#32770", "#32770"),
        ("Afx:00400000:8:00010003", "Afx"),
        ("Qt5152QWindowIcon", "Qt5152QWindowIcon"),
        ("", None),
    ],
)
def test_class_names_keep_the_toolkit_and_drop_the_rest(text, expected):
    assert class_name(text) == expected
