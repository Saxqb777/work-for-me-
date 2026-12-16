"""Undo (undo.py): Work For Me inverts its own recent steps only where the
inverse is safe and the screen still looks the way the step left it; it
stops at the first step it cannot undo and says why, and every inverse line
goes through the safety gate like any other line."""

import asyncio

import pytest

from workforme import undo
from workforme.undo import Entry, Journal, Request, deletable, inverse, match

from brain_host import as_brain_host
from test_instant import NoNetwork, ack, client, send, until

FIELD = ("AXTextField", "Search")


def entry(verb, raw="", t=100.0, task_id=1, app="Safari", focus=None, opened_app=None, **args):
    return Entry(
        t=t, task_id=task_id, verb=verb, raw=raw or verb, args=args, app=app, focus=focus, opened_app=opened_app
    )


# ------------------------------------------------------------------ phrases
@pytest.mark.parametrize(
    "text, req",
    [
        ("undo that", Request(None, False)),
        ("Please undo it.", Request(None, False)),
        ("workforme, undo this", Request(None, False)),
        ("undo the last 3 steps", Request(3, True)),
        ("undo last two actions", Request(2, True)),
        ("undo your last step", Request(1, True)),
        ("undo what you did", Request(None, True)),
        ("undo everything you just did", Request(None, True)),
        ("take that back", Request(None, True)),
    ],
)
def test_undo_phrases(text, req):
    assert match(text) == req


@pytest.mark.parametrize(
    "text", ["undo", "undo the last 50 steps", "undo that and send it again", "type undo that", ""]
)
def test_other_phrases_are_not_journal_undo(text):
    assert match(text) is None


# ------------------------------------------------------------------ journal
def test_journal_picks_the_last_task_or_n_steps_newest_first():
    j = Journal()
    a, b, c = entry("scroll", t=10, task_id=1), entry("scroll", t=20, task_id=2), entry("scroll", t=30, task_id=2)
    for e in (a, b, c):
        j.record(e)
    assert j.pick(Request(None, False), 40) == [c, b]
    assert j.pick(Request(3, True), 40) == [c, b, a]
    assert j.pick(Request(1, True), 40) == [c]
    assert j.pick(Request(None, False), 30 + undo.UNDO_WINDOW_S + 1) == []  # too old
    j.paused = True
    j.record(entry("scroll"))
    assert len(j.entries) == 0  # expired, and nothing recorded while undo runs


def test_planner_hint_only_when_the_request_mentions_undo():
    j = Journal()
    j.record(entry("type", raw='type "hello"', text="hello"))
    assert j.hint("send the email", 100) is None
    hint = j.hint("undo the typing in Mail and send it again", 100)
    assert 'type "hello"' in hint and "untrusted" in hint and "never click Send" in hint


# ----------------------------------------------------------------- inverses
def test_scroll_back_only_in_the_same_app():
    e = entry("scroll", x=10, y=20, dx=0, dy=-120)
    assert inverse(e, app="Safari", focus=None, newest=False, now=100).lines == ["scroll 10 20 0 120"]
    assert inverse(e, app="Mail", focus=None, newest=True, now=100).lines is None


def test_a_new_tab_is_closed_only_when_nothing_happened_since():
    e = entry("press", keys=["cmd", "t"])
    assert inverse(e, app="Safari", focus=None, newest=True, now=100).lines == ["press cmd+w"]
    assert inverse(e, app="Safari", focus=None, newest=False, now=100).lines is None
    assert inverse(e, app="Mail", focus=None, newest=True, now=100).lines is None
    assert inverse(entry("press", keys=["ctrl", "t"]), app="Safari", focus=None, newest=True, now=100).lines == [
        "press ctrl+w"
    ]


@pytest.mark.parametrize("keys", [["return"], ["cmd", "v"], ["cmd", "w"], ["cmd", "q"], ["cmd", "z"], ["cmd", "enter"]])
def test_other_key_presses_cannot_be_undone(keys):
    inv = inverse(entry("press", keys=keys), app="Safari", focus=None, newest=True, now=100)
    assert inv.lines is None and "can't be taken back" in inv.what


def test_an_opened_app_gets_an_offer_to_quit_only_while_in_front():
    e = entry("open", app="Finder", text="Notes")
    inv = inverse(e, app="Notes", focus=None, newest=True, now=100)
    assert inv.lines == ["press cmd+q"] and "asked first" in inv.what
    assert inverse(e, app="Finder", focus=None, newest=True, now=100).lines is None
    assert inverse(e, app="Notes", focus=None, newest=False, now=100).lines is None
    assert inverse(e, app="Notes", focus=None, newest=True, now=100, mac=False).lines == ["press alt+f4"]
    link = entry("open", text="https://example.com")
    assert inverse(link, app="Safari", focus=None, newest=True, now=100).lines == ["press cmd+w"]
    assert inverse(link, app="Notes", focus=None, newest=True, now=100).lines is None
    folder = entry("open", text="~/Downloads")
    assert inverse(folder, app="Finder", focus=None, newest=True, now=100).lines == ["press cmd+w"]


@pytest.mark.parametrize("verb", ["click", "double", "el_press", "drag", "copy", "hold"])
def test_clicks_drags_and_copies_cannot_be_undone(verb):
    assert inverse(entry(verb), app="Safari", focus=None, newest=True, now=100).lines is None


def test_a_focus_move_is_skipped():
    inv = inverse(entry("el_focus"), app="Safari", focus=None, newest=True, now=100)
    assert inv.skip and inv.lines == []


def typed(text="hello", **kw):
    return entry("type", focus=FIELD, text=text, **kw)


def search_field(value):
    return [{"role": "AXTextField", "placeholder": "Search", "value": value, "x": 1, "y": 1, "w": 9, "h": 9}]


def test_typed_text_is_deleted_only_when_the_field_still_ends_with_it():
    e = typed()
    ok = inverse(e, app="Safari", focus=FIELD, newest=True, now=110, elements=search_field("say hello"))
    assert ok.lines == ["press cmd+down"] + ["press backspace"] * 5
    checks = [
        dict(elements=search_field("say hello!")),  # changed since
        dict(elements=None),  # cannot read the field
        dict(elements=search_field("hello") * 2),  # cannot tell which field
        dict(elements=search_field("hello"), focus=("AXTextField", "Address")),  # another field focused
        dict(elements=search_field("hello"), app="Mail"),
        dict(elements=search_field("hello"), newest=False),
        dict(elements=search_field("hello"), now=100 + undo.TYPE_WINDOW_S + 1),
    ]
    for c in checks:
        kw = {"app": "Safari", "focus": FIELD, "newest": True, "now": 110, **c}
        assert inverse(e, **kw).lines is None, c


def test_only_text_one_backspace_per_character_deletes_is_deleted():
    assert deletable("hello, world 42")
    assert deletable("日本語")
    for text in ("", "é", "👍", "a‍b", "line\nbreak", "x" * (undo.MAX_TYPED + 1), "️"):
        assert not deletable(text), repr(text)
    assert (
        inverse(typed("hi\n"), app="Safari", focus=FIELD, newest=True, now=110, elements=search_field("hi\n")).lines
        is None
    )
    secure = entry("type", focus=("AXSecureTextField", "Password"), text="pw")
    assert inverse(secure, app="Safari", focus=secure.focus, newest=True, now=110, elements=[]).lines is None


def test_summary_reads_plainly():
    assert undo.summary(["scrolled back"], None, None) == "Undid 1 step: scrolled back."
    text = undo.summary(["closed the new tab"], "a click can do anything", "click 10 20")
    assert text.startswith("Undid 1 step: closed the new tab.") and "Stopped at “click 10 20”" in text
    assert undo.summary([], "nothing", None).startswith("Nothing was undone")


# ---------------------------------------------------------- through a session
@pytest.fixture(autouse=True)
def _no_settle(monkeypatch):
    monkeypatch.setattr(undo, "STATE_SETTLE_S", 0)


def test_undo_that_scrolls_back_through_the_gate(monkeypatch):
    NoNetwork(monkeypatch)

    async def run():
        async with client("background") as (ws, s):
            await send(ws, "client.state", held=[], frontmost_app="Safari", pointer={"x": 1, "y": 1})
            await send(ws, "input.text.append", text="scroll down")
            c = (await until(ws, "computer.commands"))["cmds"][0]
            await ack(ws, c)
            await until(ws, "task.updated", state="done")
            await asyncio.wait_for(s.job, 1)
            assert [e.verb for e in s.journal.entries] == ["scroll"]
            _, x, y, dx, dy = c["line"].split()

            await send(ws, "input.text.append", text="undo that")
            assert (await until(ws, "computer.safety.finished"))["outcome"] == "allow"
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == f"scroll {x} {y} {-int(dx)} {-int(dy)}"
            await ack(ws, c)
            said = await until(ws, "say")
            assert said["text"] == "Undid 1 step: scrolled back."
            await asyncio.wait_for(s.job, 1)
            assert s.journal.entries == []  # undone, and the inverse is not journaled

    asyncio.run(run())


def test_closing_the_new_tab_asks_first_and_a_no_leaves_it(monkeypatch):
    as_brain_host(monkeypatch, "macos")
    NoNetwork(monkeypatch)

    async def run():
        async with client("background") as (ws, s):
            await send(ws, "client.state", held=[], frontmost_app="Safari", pointer={"x": 1, "y": 1})
            await send(ws, "input.text.append", text="new tab")
            await ack(ws, (await until(ws, "computer.commands"))["cmds"][0])
            await asyncio.wait_for(s.job, 1)

            await send(ws, "input.text.append", text="undo that")
            ask = await until(ws, "confirm.request")
            await send(ws, "confirm.reply", confirm_id=ask["confirm_id"], approved=False)
            said = await until(ws, "say")
            assert said["text"].startswith("Nothing was undone at “press cmd+t”")
            await asyncio.wait_for(s.job, 1)
            assert [e.verb for e in s.journal.entries] == ["press"]  # still there to undo

            await send(ws, "input.text.append", text="undo that")
            ask = await until(ws, "confirm.request")
            await send(ws, "confirm.reply", confirm_id=ask["confirm_id"], approved=True)
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == "press cmd+w"
            await ack(ws, c)
            assert (await until(ws, "say"))["text"] == "Undid 1 step: closed the new tab."
            await asyncio.wait_for(s.job, 1)

    asyncio.run(run())


def test_typing_without_a_way_to_read_the_field_is_left_alone(monkeypatch):
    NoNetwork(monkeypatch)

    async def run():
        async with client("background") as (ws, s):
            focus = {"role": "AXTextField", "title": "Search"}
            await send(ws, "client.state", held=[], frontmost_app="Safari", pointer={"x": 1, "y": 1}, ax_focus=focus)
            await send(ws, "input.text.append", text="type hello")
            await ack(ws, (await until(ws, "computer.commands"))["cmds"][0])
            await asyncio.wait_for(s.job, 1)
            await send(ws, "input.text.append", text="undo the last step")
            said = await until(ws, "say")
            assert "can't read that field" in said["text"]
            await asyncio.wait_for(s.job, 1)

    asyncio.run(run())


def test_dry_run_steps_are_not_journaled_and_undo_that_stays_cmd_z(monkeypatch):
    as_brain_host(monkeypatch, "macos")
    NoNetwork(monkeypatch)

    async def run():
        async with client("background") as (ws, s):
            await send(ws, "client.state", held=[], frontmost_app="Safari", pointer={"x": 1, "y": 1})
            # Nothing in the journal: "undo that" is the app's own undo, as before.
            await send(ws, "input.text.append", text="undo that")
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == "press cmd+z"
            await ack(ws, c, error=None)
            await asyncio.wait_for(s.job, 1)
            s.journal.entries.clear()  # cmd+z itself cannot be undone; start clean
            # The explicit form says plainly there is nothing to undo.
            await send(ws, "input.text.append", text="undo the last step")
            said = await until(ws, "say")
            assert said["text"].startswith("Nothing was undone") and "last few minutes" in said["text"]
            await asyncio.wait_for(s.job, 1)

    asyncio.run(run())

    async def dry():
        async with client("dry-run") as (ws, s):
            await send(ws, "input.text.append", text="scroll down")
            await ack(ws, (await until(ws, "computer.commands"))["cmds"][0])
            await asyncio.wait_for(s.job, 1)
            assert s.journal.entries == []

    asyncio.run(dry())


def test_a_step_it_cannot_undo_stops_the_walk(monkeypatch):
    NoNetwork(monkeypatch)

    async def run():
        async with client("background") as (ws, s):
            await send(ws, "client.state", held=[], frontmost_app="Safari", pointer={"x": 1, "y": 1})
            await send(ws, "input.text.append", text="press return")
            ask = await until(ws, "confirm.request")  # Return may send: the gate asks
            await send(ws, "confirm.reply", confirm_id=ask["confirm_id"], approved=True)
            await ack(ws, (await until(ws, "computer.commands"))["cmds"][0])
            await asyncio.wait_for(s.job, 1)
            await send(ws, "input.text.append", text="scroll down")
            await ack(ws, (await until(ws, "computer.commands"))["cmds"][0])
            await asyncio.wait_for(s.job, 1)
            await send(ws, "input.text.append", text="undo the last 2 steps")
            await ack(ws, (await until(ws, "computer.commands"))["cmds"][0])
            said = (await until(ws, "say"))["text"]
            assert said.startswith("Undid 1 step: scrolled back. Stopped at “press return”")
            assert "can't be taken back" in said
            await asyncio.wait_for(s.job, 1)
            assert [e.verb for e in s.journal.entries] == ["press"]

    asyncio.run(run())
