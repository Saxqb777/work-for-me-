"""The click tier of the gate's fast path.

A single left click (`press #N`, or `click X Y` the brain's hit test is sure
of) on a plain button whose name only finds, shows or moves around, a tab or
a disclosure triangle skips the decider call, but only when the caller
vouches for the target (`sure_target`): a known app that is not a web
browser, the turn's first acting line (the table still shows the screen), and
for a pixel click a complete table with one innermost element under the point
and no menu, popover, sheet or dialog open. Every adversarial
name below still asks the decider. No model calls, no network, no OS input.
"""

import asyncio

import pytest

from workforme.commands import parse_line
from workforme.decide.fake import FakeDecider
from workforme.elements import parse_table
from workforme.safety.gate import SafetyGate, fast_click_name

from test_brain import make
from test_elements import FIELD, SEARCH, SEND, payload
from test_gate_fast_path import run_task


def risk_calls(d: FakeDecider) -> int:
    return sum("risk" in c["questions"] for c in d.calls)


def button(title="Search", role="AXButton", **kw):
    return dict(n=5, role=role, title=title, x=40, y=40, w=40, h=20, **kw)


def verdict(line, element, *, sure=True, pixel=False, gate=None, **kw):
    d = FakeDecider({"risk": 0})
    g = gate or SafetyGate(d, platform="macos")
    t = parse_table(payload(element))
    cmd = parse_line(line, elements=t)
    targets = [t.get(element["n"])] if pixel else []
    v = asyncio.run(g.assess(cmd, None, "Task: x", targets=targets, sure_target=sure, **kw))
    return v, risk_calls(d)


# ------------------------------------------------------------- the names
@pytest.mark.parametrize(
    "name",
    [
        "Search",
        "search",
        "SEARCH",
        "Find",
        "Back",
        "Go back",
        "Back to top",
        "Zoom in",
        "Show more",
        "See all results",
        "Settings",
        "Search…",
        "Rechercher",
        "Suchen",
        "Buscar",
        "Поиск",
        "検索",
        "搜索",
        "검색",
    ],
)
def test_names_that_only_find_show_or_move_around(name):
    assert fast_click_name(name)


ADVERSARIAL = [
    # risk words, also disguised
    "Send",
    "Sеnd",  # Cyrillic е
    "S\u200bend",  # zero-width space
    "ＳＥＮＤ",  # fullwidth
    "Search and send",
    "Search & Pay",
    "Pay",
    "Buy now",
    "Checkout",
    "Place order",
    "Delete",
    "Remove",
    "Empty Trash",
    "Unsubscribe",
    "Sign in",
    "Log in",
    "Submit",
    "Reply",
    "Forward",
    "Post",
    "Publish",
    "Transfer",
    # confirms, commits or changes something
    "OK",
    "Yes",
    "Continue",
    "Next",
    "Done",
    "Apply",
    "Confirm",
    "Allow",
    "Accept",
    "Agree",
    "Install",
    "Update",
    "Actualizar",
    "Aktualisieren",
    "Обновить",
    "Save",
    "Share",
    "Close",
    "Quit",
    "Open",
    "New",
    "Upload",
    "Join",
    "Call",
    "Back up",
    "In",
    "Learn more",
    "Search flights",
    # credentials, payment, identity
    "Show password",
    "Search accounts",
    "Card",
    # fails closed
    "Search 2",
    "Sеarch",  # Cyrillic е: Latin mixed with Cyrillic
    "Ѕearch",  # Cyrillic Ѕ
    "Search!",
    "S",
    "",
    "Αναζήτηση",  # Greek: a script the lists do not cover
]


@pytest.mark.parametrize("name", ADVERSARIAL)
def test_every_other_name_is_not_a_fast_click(name):
    assert not fast_click_name(name)


# --------------------------------------------------------------- the gate
def test_press_on_a_search_button_skips_the_decider_when_the_target_is_vouched_for():
    v, calls = verdict("press #5", button())
    assert v.action == "allow" and v.fast and calls == 0
    assert v.reason == 'fast path: clicks button "Search"'


def test_without_sure_target_buttons_still_ask_the_decider():
    v, calls = verdict("press #5", button(), sure=False)
    assert not v.fast and calls == 1
    v, calls = verdict("click 60 50", button(), sure=False, pixel=True)
    assert not v.fast and calls == 1


def test_a_sure_pixel_click_on_a_search_button_skips_the_decider():
    v, calls = verdict("click 60 50", button(), pixel=True)
    assert v.action == "allow" and v.fast and calls == 0


@pytest.mark.parametrize("line", ["click 60 50 right", "click 60 50 x2", "click 60 50 middle", "double 60 50"])
def test_only_a_single_left_click_takes_it(line):
    v, calls = verdict(line, button(), pixel=True)
    assert not v.fast and calls == 1


def test_a_pixel_click_needs_exactly_one_target():
    d = FakeDecider({"risk": 0})
    t = parse_table(payload(button()))
    cmd = parse_line("click 60 50", elements=t)
    v = asyncio.run(SafetyGate(d, platform="macos").assess(cmd, None, "Task: x", targets=[], sure_target=True))
    assert not v.fast and risk_calls(d) == 1


@pytest.mark.parametrize("name", ADVERSARIAL)
def test_adversarial_button_names_ask_the_decider(name):
    for line, pixel in (("press #5", False), ("click 60 50", True)):
        v, calls = verdict(line, button(name), pixel=pixel)
        assert not v.fast and calls == 1, (name, line)


@pytest.mark.parametrize(
    "element",
    [
        button(help="Delete all"),
        button(id="send-button"),
        button(label="Pay now"),
        button(placeholder="Password"),
        button(id="search-2"),
        button(enabled=False),
        button(dialog="Delete “Report 12”? This cannot be undone."),
        button(dialog="Search the archive"),  # any dialog: the screen decides
        button(layer="sheet"),
        button(layer="menu"),
        button(""),  # unnamed
        dict(button(""), ancestor="Search"),
        button(role="AXLink"),  # page content
        button(role="AXMenuItem"),
        button(role="AXCheckBox"),
        button(role="AXRadioButton"),
        button(role="AXPopUpButton"),
        button(role="AXMenuButton"),
        button(role="AXTab", title="Delete"),
        button(role="AXTab", title="Payments"),
        button(role="AXTab", title="Account"),
        button(role="AXDisclosureTriangle", title="Remove"),
    ],
)
def test_other_names_roles_and_places_ask_the_decider(element):
    for line, pixel in (("press #5", False), ("click 60 50", True)):
        p = parse_line(line, elements=parse_table(payload(element)))
        if not hasattr(p, "verb"):
            continue  # a role that takes no press
        v, calls = verdict(line, element, pixel=pixel)
        assert not v.fast and calls == 1, (element, line)


@pytest.mark.parametrize("title", ["Inbox", "Drafts", "Details"])
def test_tabs_and_disclosure_triangles_with_clean_names_take_it(title):
    for role in ("AXTab", "AXDisclosureTriangle"):
        v, calls = verdict("press #5", button(title, role=role))
        assert v.fast and calls == 0, (role, title)


def test_a_send_button_still_confirms():
    v, calls = verdict("press #3", SEND)
    assert v.action == "confirm" and calls == 1


@pytest.mark.parametrize("held", [["cmd"], ["shift"], ["mouse"]])
def test_never_with_a_key_or_the_mouse_held(held):
    v, calls = verdict("press #5", button(), held=held)
    assert not v.fast


def test_off_when_the_fast_path_or_the_risk_check_is_off():
    v, calls = verdict(
        "press #5", button(), gate=SafetyGate(FakeDecider({"risk": 0}), fast_path=False, platform="macos")
    )
    assert not v.fast
    v, _ = verdict("press #5", button(), gate=SafetyGate(FakeDecider({"risk": 0}), mode="off", platform="macos"))
    assert not v.fast and v.action == "allow"


def test_a_failed_ax_press_is_checked_the_normal_way():
    v, calls = verdict("press #5", button(), allow_fast=False)
    assert not v.fast and calls == 1


# ------------------------------------------------------ the brain's part
def brain_with(*els, app="Notes", truncated=False):
    brain, _, _, _ = make('done "x"\n', platform="macos")
    brain.table = parse_table(dict(payload(*els), truncated=truncated))
    brain.notes_app = lambda: app
    return brain


def plan(brain, line, fresh=True):
    """The brain's `_plan` keywords for `line`; `fresh` plans it as the
    turn's first line (as a new turn would)."""
    if fresh:
        brain._acted_this_turn = False
    out = brain._plan(parse_line(line, elements=brain.table))
    return dict({"sure_target": False}, **out)


def test_the_brain_vouches_for_a_sure_click_in_a_native_app():
    brain = brain_with(FIELD, SEARCH)
    assert plan(brain, "click 105 18")["sure_target"]  # inside button "Search"
    assert plan(brain, "press #2")["sure_target"]


def test_the_keyword_is_left_out_when_not_sure():
    # Callers (and their stand-ins) that know only targets and held keep working.
    brain = brain_with(FIELD, SEARCH, app="Safari")
    assert set(brain._plan(parse_line("click 105 18", elements=brain.table))) == {"targets", "held"}


@pytest.mark.parametrize(
    "before",
    [
        'type #1 "Jev"',
        'type "Jev"',
        "click 44 18",
        "press tab",
        "scroll 60 60 0 3",
        "move 60 60",
        "wait 200",
        "drag 1 1 9 9",
    ],
)
def test_only_the_turns_first_acting_line_is_vouched_for(before):
    # The table was read before the turn's lines ran: typing can open a
    # suggestions list over the button, a click a sheet, a scroll moves it.
    brain = brain_with(FIELD, SEARCH)
    plan(brain, before)
    assert not plan(brain, "click 105 18", fresh=False)["sure_target"]
    assert not plan(brain, "press #2", fresh=False)["sure_target"]


@pytest.mark.parametrize("before", ['say "On it"', 'note "x"', "point 105 18", "point #2", "inspect 0 0 64 48"])
def test_lines_that_change_nothing_on_screen_keep_the_table_fresh(before):
    brain = brain_with(FIELD, SEARCH)
    plan(brain, before)
    assert plan(brain, "click 105 18", fresh=False)["sure_target"]


def test_a_new_turn_reads_a_new_table():
    brain = brain_with(FIELD, SEARCH)
    plan(brain, 'type #1 "Jev"')
    assert not plan(brain, "press #2", fresh=False)["sure_target"]
    assert plan(brain, "press #2", fresh=True)["sure_target"]


@pytest.mark.parametrize("app", ["Safari", "Google Chrome", "Arc", "Firefox", "Microsoft Edge", None, ""])
def test_never_in_a_browser_or_an_unknown_app(app):
    brain = brain_with(FIELD, SEARCH, app=app)
    assert not plan(brain, "click 105 18")["sure_target"]
    assert not plan(brain, "press #2")["sure_target"]


def test_a_truncated_table_is_not_sure():
    brain = brain_with(FIELD, SEARCH, truncated=True)
    assert not plan(brain, "click 105 18")["sure_target"]


def test_a_point_on_the_edge_is_not_sure():
    brain = brain_with(FIELD, SEARCH)  # SEARCH spans x 90..119, y 10..25
    assert not plan(brain, "click 90 18")["sure_target"]
    assert not plan(brain, "click 105 25")["sure_target"]
    assert plan(brain, "click 92 18")["sure_target"]


def test_an_overlapping_element_makes_the_hit_unsure():
    overlap = dict(n=7, role="AXButton", title="Send", x=100, y=12, w=40, h=16)
    brain = brain_with(FIELD, SEARCH, overlap)
    assert not plan(brain, "click 105 18")["sure_target"]


def test_an_element_with_the_same_rect_makes_the_hit_unsure():
    twin = dict(SEARCH, n=7, title="Send")
    brain = brain_with(FIELD, SEARCH, twin)
    assert not plan(brain, "click 105 18")["sure_target"]


def test_a_container_around_the_button_is_fine():
    toolbar = dict(n=8, role="AXGroup", title="Toolbar", x=0, y=0, w=128, h=40)
    brain = brain_with(FIELD, SEARCH, toolbar)
    assert plan(brain, "click 105 18")["sure_target"]


def test_any_open_menu_popover_sheet_or_dialog_makes_the_hit_unsure():
    menu = dict(n=9, role="AXMenuItem", title="Delete", x=0, y=70, w=60, h=16, layer="menu")
    brain = brain_with(FIELD, SEARCH, menu)
    assert not plan(brain, "click 105 18")["sure_target"]


def test_a_click_with_no_element_under_it_is_not_sure():
    brain = brain_with(FIELD, SEARCH)
    assert not plan(brain, "click 125 90")["sure_target"]


def test_end_to_end_a_sure_click_runs_without_a_decider_call_and_send_still_asks():
    async def go(line, *els):
        brain = brain_with(*els)
        cmd = parse_line(line, elements=brain.table)
        decider = FakeDecider({"risk": 0})
        brain.gate = SafetyGate(decider, platform="macos")
        v = await brain.gate.assess(cmd, None, "Task: x", **brain._plan(cmd))
        return v, risk_calls(decider)

    v, calls = asyncio.run(go("click 105 18", FIELD, SEARCH, SEND))
    assert v.fast and calls == 0
    v, calls = asyncio.run(go("click 19 68", FIELD, SEARCH, SEND))  # inside button "Send"
    assert not v.fast and v.action == "confirm" and calls == 1


# ------------------------------------------ server end to end, no model
def test_a_turns_first_press_on_search_skips_the_decider_and_goes_ax_only(monkeypatch):
    sent = []
    ran, risk = asyncio.run(run_task(monkeypatch, 'press #2\ndone "searched"\n', sent=sent))
    assert ran[0] == "press #2" and risk == []
    assert [c.get("ax_only") for c in sent if c["line"] == "press #2"] == [True]


def test_a_turns_first_press_on_send_still_asks(monkeypatch, not_the_users_job):
    ran, risk = asyncio.run(run_task(monkeypatch, 'press #3\ndone "sent"\n'))
    assert risk == ["Proposed action: press #3"] and "press #3" not in ran
