"""Simple jobs without a model (src/workforme/quick.py) and how a session runs
them: apps, pages, web searches and sums, done one after the other, each
finished only when it can be seen. Real socket; no model, network or OS input."""

import asyncio
from fractions import Fraction

import pytest

from workforme import quick
from workforme.providers.fake import FakeProvider
from workforme.server import session as session_module

from brain_host import as_brain_host
from test_server import client, send, until

GOOGLE = "https://www.google.com/search?q="


def did(text, **kw):
    """The steps as short tuples, or None when a model must do it."""
    steps = quick.steps(text, platform="macos", **kw)
    if steps is None:
        return None
    out = []
    for s in steps:
        if s.kind == "sum":
            out.append(("sum", s.sum.keys))
        elif s.kind == "web":
            out.append(("web", s.url, s.browser))
        elif s.kind == "open":
            out.append(("open", s.name))
        else:
            out.append(("keys", s.intent.kind))
    return out


@pytest.mark.parametrize(
    "text, steps",
    [
        ("Open Chrome.", [("open", "Chrome")]),
        ("Can you open Calculator?", [("open", "Calculator")]),
        ("launch Notes please", [("open", "Notes")]),
        ("Open Claude", [("open", "Claude")]),
        ("open YouTube", [("web", "https://www.youtube.com", "")]),
        ("Open Gmail in Safari", [("web", "https://mail.google.com", "safari")]),
        ("go to bbc dot com", [("web", "https://bbc.com", "")]),
        ("open Chrome and search for Anthropic", [("web", GOOGLE + "Anthropic", "chrome")]),
        ("Open Google Chrome, then search for cats and dogs.", [("web", GOOGLE + "cats+and+dogs", "chrome")]),
        ("Open Chrome and go to youtube.com", [("web", "https://youtube.com", "chrome")]),
        ("google best pizza in Abu Dhabi", [("web", GOOGLE + "best+pizza+in+Abu+Dhabi", "")]),
        (
            "search YouTube for lo-fi beats",
            [("web", "https://www.youtube.com/results?search_query=lo-fi+beats", "")],
        ),
        ("100 plus 100", [("sum", "100+100=")]),
        ("open calculator and do 100 plus 100", [("sum", "100+100=")]),
        ("open notes and type hello", [("open", "notes"), ("keys", "type")]),
        ("what is 5 times 5 and open notes", [("sum", "5*5="), ("open", "notes")]),
        ("5 plus 3, then times 2, then minus 1", [("sum", "5+3="), ("sum", "8*2="), ("sum", "16-1=")]),
    ],
)
def test_simple_jobs(text, steps):
    assert did(text) == steps


@pytest.mark.parametrize(
    "text",
    [
        "open Teams and download the last file",
        "search for the report",  # where? No browser was named and none is in front
        "search my mail for invoices",
        "search for Adele and play the first song",
        "open this",
        "open black and white",
        "google it",
        "stop",
        "24/7",
        "dinner at eight then",
    ],
)
def test_the_rest_is_for_the_model(text):
    assert did(text) is None


def test_a_browser_in_front_makes_a_bare_search_clear():
    assert did("search for Anthropic", app="Google Chrome") == [("web", GOOGLE + "Anthropic", "chrome")]
    assert did("open a new tab and search for shoes", app="Google Chrome") == [("web", GOOGLE + "shoes", "chrome")]
    for text in ("search this page for cats", "search for a word on this page", "search for the menu in Teams"):
        assert did(text, app="Google Chrome") is None


def test_the_last_sum_and_the_last_site_are_remembered_for_a_while():
    past = quick.Past()
    past.total, past.total_t, past.site, past.site_t = Fraction(200), 5, "youtube", 5
    assert did("plus 50", past=past, now=10) == [("sum", "200+50=")]
    adele = did("search for Adele", app="Google Chrome", past=past, now=10)
    assert adele == [("web", "https://www.youtube.com/results?search_query=Adele", "chrome")]
    late = 5 + quick.TOTAL_S + 1
    assert did("plus 50", past=past, now=late) is None
    assert did("search for Adele", app="Google Chrome", past=past, now=late) == [("web", GOOGLE + "Adele", "chrome")]


def test_a_page_goes_to_the_browser_that_was_named():
    (step,) = quick.steps("open Chrome and search for two words", platform="macos")
    (line,) = quick.web_lines(step, True)
    assert line.startswith("action url.open") and 'browser="chrome"' in line and GOOGLE + "two+words" in line
    (plain,) = quick.web_lines(step, False)
    assert plain == f'open "{GOOGLE}two+words"'


# ------------------------------------------------------------------ in a session
@pytest.fixture
def no_model(monkeypatch):
    planner = FakeProvider(script=['done "by the model"\n'])
    monkeypatch.setattr("workforme.server.session.get_provider", lambda *_: planner)
    monkeypatch.setattr("workforme.server.dispatch.SCRIPTED_VENDORS", set())
    monkeypatch.setattr(session_module, "IN_FRONT_S", 0.2)
    as_brain_host(monkeypatch, "macos")
    return planner


def start(mode="drive"):
    return client(mode, platform="macos", drive_consent=True, capabilities=["actions"])


async def step(ws, front=None, error="", told=True, **observed):
    """The next line; answered like the app: it ran, with `front` in front.
    told=False: its report of what is in front is not here yet."""
    c = (await until(ws, "computer.commands"))["cmds"][0]
    r = dict(cmd_id=c["cmd_id"], at=1, ok=not error, error=error, observed=observed)
    if front:
        r["observed"]["opened_app"] = front
        if told:
            await send(ws, "client.state", held=[], frontmost_app=front)
    await send(ws, "computer.command.results", results=[r])
    return c["line"]


def test_a_sum_is_done_in_calculator_and_said(no_model):
    async def run():
        async with start() as (ws, s):
            await send(ws, "input.text.append", text="open calculator and do 100 plus 100")
            lines = [await step(ws, "Calculator"), await step(ws), await step(ws)]
            assert lines == ['open "Calculator"', "press escape", 'type "100+100="']
            assert (await until(ws, "say"))["text"] == "100 + 100 = 200"
            await until(ws, "task.updated", state="done")
            await asyncio.wait_for(s.job, 1)
            # The next one goes on from there, in the Calculator that is open.
            await send(ws, "input.text.append", text="plus 50")
            assert [await step(ws), await step(ws)] == ["press escape", 'type "200+50="']
            assert (await until(ws, "say"))["text"] == "200 + 50 = 250"

    asyncio.run(run())
    assert no_model.calls == []


def test_a_sum_goes_to_calculator_also_right_after_another_app(no_model):
    # On a real Mac "open Chrome, then 12*12" typed 12*12= into Chrome: the
    # report that Chrome was in front came after the sum had begun.
    async def run():
        async with start() as (ws, s):
            await send(ws, "client.state", held=[], frontmost_app="Calculator")
            await send(ws, "input.text.append", text="open Chrome, then 12*12")
            assert await step(ws, "Google Chrome", told=False) == 'open "Chrome"'
            assert await step(ws, "Calculator", told=False) == 'open "Calculator"'
            await step(ws, keys_app="Calculator")
            await step(ws, keys_app="Calculator")
            await until(ws, "task.updated", state="done")

    asyncio.run(run())


@pytest.mark.parametrize("went", [dict(keys_app="Google Chrome"), dict(keys_app="Calculator", keys_app_after="Finder")])
def test_keys_that_went_to_another_app_are_no_tick(no_model, went):
    async def run():
        async with start() as (ws, s):
            await send(ws, "input.text.append", text="100 plus 100")
            await step(ws, "Calculator")
            await step(ws)
            await step(ws, **went)
            err = await until(ws, "error", code="instant")
            assert err["message"].startswith("100 + 100 = 200, but not in Calculator: another app was in front")
            await until(ws, "task.updated", state="stopped")

    asyncio.run(run())


def test_text_goes_to_the_app_that_was_just_opened(no_model):
    async def run(went, state):
        async with start() as (ws, s):
            await send(ws, "input.text.append", text="open Notes and type hello")
            await step(ws, "Notes")
            assert await step(ws, keys_app=went) == 'type "hello"'
            await until(ws, "task.updated", state=state)

    asyncio.run(run("Notes", "done"))
    asyncio.run(run("Mail", "stopped"))


def test_a_hand_on_the_mouse_stops_the_rest_of_a_chain(no_model):
    async def run():
        async with start() as (ws, s):
            await send(ws, "input.text.append", text=", then ".join(f"{n}*{n}" for n in range(11, 20)))
            assert [await step(ws, "Calculator"), await step(ws), await step(ws)][-1] == 'type "11*11="'
            # Between two commands: the app has none in hand to name.
            await send(ws, "computer.input.nack", scope="user-input", cmd_ids=[], released=[])
            await until(ws, "task.updated", state="stopped")
            await asyncio.sleep(0.05)
            assert s.job.done() and s.current is None

    asyncio.run(run())


def test_a_search_opens_the_results_in_the_named_browser(no_model):
    async def run():
        async with start() as (ws, s):
            await send(ws, "input.text.append", text="open Chrome and search for Anthropic")
            line = await step(ws, "Google Chrome")
            assert GOOGLE + "Anthropic" in line and "browser=chrome" in line
            done = await until(ws, "task.updated", state="done")
            assert "Anthropic" in done["notes"][-1]

    asyncio.run(run())
    assert no_model.calls == []


def test_an_app_that_never_comes_to_the_front_is_not_done(no_model):
    async def run():
        async with start() as (ws, s):
            await send(ws, "client.state", held=[], frontmost_app="Finder")
            await send(ws, "input.text.append", text="open Chrome")
            await step(ws)
            err = await until(ws, "error", code="instant")
            assert "did not come to the front" in err["message"]
            await until(ws, "task.updated", state="stopped")

    asyncio.run(run())


def test_opening_waits_for_no_picture_of_the_screen(no_model):
    async def run():
        async with start() as (ws, s):
            await send(ws, "client.state", held=[], frames_held="secure_input")
            await send(ws, "input.text.append", text="open Chrome")
            async with asyncio.timeout(1):
                assert await step(ws, "Google Chrome") == 'open "Chrome"'
            await until(ws, "task.updated", state="done")

    asyncio.run(run())


def test_a_name_that_is_no_app_opens_its_website(no_model):
    async def run():
        async with start() as (ws, s):
            await send(ws, "input.text.append", text="open Spotify")
            assert await step(ws, error="open_not_found") == 'open "Spotify"'
            assert "https://open.spotify.com" in await step(ws, "Safari")
            await until(ws, "task.updated", state="done")

    asyncio.run(run())


def test_a_chain_that_breaks_says_how_far_it_got(no_model):
    async def run():
        async with start() as (ws, s):
            await send(ws, "input.text.append", text="open notes and type hello")
            await step(ws, "Notes")
            await step(ws, error="secure_input")
            err = await until(ws, "error", code="instant")
            assert err["message"].startswith("I opened notes, then stopped: ")
            await until(ws, "task.updated", state="stopped")

    asyncio.run(run())


def test_a_sum_without_a_calculator_is_still_answered(no_model):
    async def run():
        async with start() as (ws, s):
            await send(ws, "input.text.append", text="100 plus 100")
            await step(ws, error="open_not_found")
            assert (await until(ws, "say"))["text"] == "100 + 100 = 200"
            await until(ws, "task.updated", state="done")

    asyncio.run(run())


def test_show_me_answers_a_sum_and_opens_nothing(no_model):
    async def run():
        async with start("background") as (ws, s):
            s.modes.add("guide")
            s.mode = "guide"
            await send(ws, "input.text.append", text="100 plus 100")
            assert (await until(ws, "say"))["text"] == "100 + 100 = 200"

    asyncio.run(run())
