"""No time lost while the switch is on (server/listening.py): the words so far
are shown while they are spoken, a clear request is planned in the pause after
it, and "Open Teams and ..." opens Teams before the planner is asked. Nothing
is shown, asked or done from a pause until the speaker is finished. Real
socket, real VAD on made-up sound, a scripted speech model and planner. No
model calls, no network, no OS input."""

import asyncio

import pytest

from workforme.audio import endpoint
from workforme.server import listening

from test_early_stt import quiet
from test_listening import Says, acted_on, events, kinds, loud, setup, shown, states, switched_on, until  # noqa: F401
from test_server import ack, send

VISIBLE = {"task.updated", "computer.commands", "confirm.request", "computer.label.updated", "say", "error"}


class Grows(Says):
    """Hears more words the longer the sound is: (ms of sound, words)."""

    def __init__(self, *so_far):
        super().__init__()
        self.so_far, self.asked = so_far, 0

    async def transcribe(self, pcm, rate):
        await asyncio.sleep(0)
        self.asked += 1
        ms = len(pcm) / 2 / rate * 1000
        return [text for at, text in self.so_far if ms >= at][-1]


def hears(monkeypatch, *so_far):
    stt = Grows(*so_far)
    monkeypatch.setattr(listening, "make_stt", lambda *a, **kw: stt)
    return stt


def asked(planner, n=-1):
    return "\n".join(str(m.content) for m in planner.calls[n]["messages"])


# ---------------------------------------------------------- the words so far
def test_the_words_show_while_they_are_spoken(setup, monkeypatch):  # noqa: F811
    _, planner = setup()
    stt = hears(monkeypatch, (0, "Read"))
    monkeypatch.setattr(listening, "WORDS_EVERY_S", 0.0)

    async def run():
        async with switched_on() as (ws, s, mic):

            async def talk_until(words):
                """Goes on talking, however slow this computer is."""

                async def talk():
                    while True:
                        await mic.play(loud(40, 5000))
                        await asyncio.sleep(0.02)

                talking = asyncio.create_task(talk())
                try:
                    await until(ws, "listen.state", words=words)
                finally:
                    talking.cancel()

            await mic.play(quiet(200) + loud(200, 5000))
            assert (await until(ws, "listen.state"))["speaking"] is True
            await talk_until("Read")
            stt.so_far = [(0, "Read the")]
            await talk_until("Read the")
            assert s.job is None and not planner.calls  # shown, and nothing else
            stt.so_far = [(0, "Read the chat.")]
            await mic.play(loud(300, 5000) + quiet(700))
            await until(ws, "listen.state", heard="Read the chat.")
            await until(ws, "task.updated", title="Read the chat.", state="done")

    asyncio.run(run())


def test_no_words_are_worked_out_while_the_speaker_pauses(setup, monkeypatch):  # noqa: F811
    """The words that count are due then, and the model does one at a time."""
    setup()
    stt = hears(monkeypatch, (0, "Read the"))
    monkeypatch.setattr(listening, "WORDS_EVERY_S", 0.0)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.play(quiet(200) + loud(500, 5000) + quiet(80))
            await until(ws, "listen.state", words="Read the")
            await events(ws, 0.1)
            before = stt.asked
            await mic.play(quiet(40))  # 120 ms: not yet a pause that is transcribed
            await events(ws, 0.1)
            assert stt.asked == before

    asyncio.run(run())


def test_um_is_not_shown(setup, monkeypatch):  # noqa: F811
    setup()
    hears(monkeypatch, (0, "Um."))
    monkeypatch.setattr(listening, "WORDS_EVERY_S", 0.0)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.play(quiet(200) + loud(600, 5000) + quiet(700))
            seen = await events(ws, 0.4)
            assert not shown(seen) and [d.get("speaking") for d in states(seen)] == [True, False]

    asyncio.run(run())


def test_half_a_sentence_stays_on_show_until_the_rest_comes(setup, monkeypatch):  # noqa: F811
    setup("Read the chat and", "download the file.")

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "listen.state", speaking=False, words="Read the chat and")
            await mic.say()
            await until(ws, "listen.state", heard="Read the chat and download the file.")
            assert "words" not in await until(ws, "listen.state", speaking=False)

    asyncio.run(run())


# ------------------------------------------------------- planned in the pause
def test_a_request_is_planned_in_the_pause_and_shows_nothing_until_it_is_over(setup):  # noqa: F811
    _, planner = setup("Write hello to Sam.")  # words to type: waits for the whole pause
    assert not endpoint.complete_request("Write hello to Sam.")

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say(pause_ms=300)
            seen = await events(ws, 0.4)
            assert len(planner.calls) == 1 and s.early_plan is not None
            assert not VISIBLE & set(kinds(seen)) and not acted_on(seen)
            await mic.play(quiet(400))
            await until(ws, "listen.state", heard="Write hello to Sam.")
            await until(ws, "task.updated", title="Write hello to Sam.", state="done")
            assert len(planner.calls) == 1  # that plan went on: not asked twice

    asyncio.run(run())


def test_going_on_after_a_pause_plans_all_of_it_and_does_nothing_twice(setup, monkeypatch):  # noqa: F811
    _, planner = setup(script=['click 4 6\ndone "ok"\n'] * 2)
    hears(monkeypatch, (0, "Write hello to Sam."), (1200, "Write hello to Sam about lunch."))

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.play(quiet(200) + loud(500, 5000) + quiet(300))
            assert not VISIBLE & set(kinds(await events(ws, 0.3)))
            assert len(planner.calls) == 1
            await mic.play(loud(500, 5000) + quiet(300))
            seen = await events(ws, 0.3)
            assert not VISIBLE & set(kinds(seen)) and not acted_on(seen)
            assert len(planner.calls) == 2 and "about lunch" in asked(planner)
            await mic.play(quiet(400))
            await until(ws, "listen.state", heard="Write hello to Sam about lunch.")
            cmd = (await until(ws, "computer.commands"))["cmds"][0]
            await ack(ws, cmd)
            await until(ws, "task.updated", title="Write hello to Sam about lunch.", state="done")
            assert [t.title for t in s.tasks.list()] == ["Write hello to Sam about lunch."]
            assert [verb for _, verb, _ in s.acted] == ["click"]

    asyncio.run(run())


def test_a_cough_does_not_throw_the_plan_away(setup, monkeypatch):  # noqa: F811
    _, planner = setup()
    hears(monkeypatch, (0, "Write hello to Sam."))

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.play(quiet(200) + loud(500, 5000) + quiet(300))
            await events(ws, 0.2)
            await mic.play(loud(120, 5000) + quiet(700))
            await until(ws, "task.updated", title="Write hello to Sam.", state="done")
            assert len(planner.calls) == 1

    asyncio.run(run())


def test_many_pauses_cost_two_requests_at_most(setup, monkeypatch):  # noqa: F811
    _, planner = setup()
    hears(monkeypatch, *((n * 700, f"Write hello to Sam number {n}.") for n in range(6)))

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.play(quiet(200))
            for _ in range(5):
                await mic.play(loud(450, 5000) + quiet(300))
                await events(ws, 0.15)
            assert len(planner.calls) == listening.MAX_AHEAD == 2
            await mic.play(quiet(400))
            await until(ws, "task.updated", state="done")
            assert len(planner.calls) == 3

    asyncio.run(run())


@pytest.mark.parametrize("said", ["Write the letter and", "Stop.", "Go to sleep.", "Um.", "Wait."])
def test_these_are_never_planned_ahead(setup, said):  # noqa: F811
    _, planner = setup(said)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say(pause_ms=300)
            await events(ws, 0.2)
            assert s.early_plan is None and not planner.calls

    asyncio.run(run())


def test_planning_ahead_can_be_switched_off(setup):  # noqa: F811
    _, planner = setup("Write hello to Sam.")

    async def run():
        async with switched_on() as (ws, s, mic):
            s.cfg.plan_early = False
            await mic.say(pause_ms=300)
            await events(ws, 0.2)
            assert not planner.calls
            await mic.play(quiet(400))
            await until(ws, "task.updated", title="Write hello to Sam.", state="done")

    asyncio.run(run())


def test_switching_off_in_the_pause_leaves_nothing_behind(setup):  # noqa: F811
    _, planner = setup("Write hello to Sam.")

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say(pause_ms=300)
            await events(ws, 0.2)
            assert s.early_plan is not None
            await s.listening.turn_off()
            seen = await events(ws, 0.3)
            assert not VISIBLE & set(kinds(seen)) and not s.tasks.list() and not s.turn_busy()

    asyncio.run(run())


def test_unclear_words_are_checked_in_the_pause_once(setup, monkeypatch):  # noqa: F811
    setup("The game was so good.", addressed=0.05)
    checks = []
    real = listening.Listening._ask_checker

    async def counted(self, text):
        checks.append(text)
        return await real(self, text)

    monkeypatch.setattr(listening.Listening, "_ask_checker", counted)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say(pause_ms=300)
            seen = await events(ws, 0.2)
            assert checks == ["The game was so good."]
            await mic.play(quiet(400))
            seen += await events(ws, 0.3)
            assert len(checks) == 1 and not VISIBLE & set(kinds(seen)) and not acted_on(seen)

    asyncio.run(run())


def test_while_a_job_runs_nothing_is_planned_ahead(setup):  # noqa: F811
    _, planner = setup("Read the chat.", "Write hello to Sam.", script=["click 4 6\n", 'done "ok"\n'])

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            cmd = (await until(ws, "computer.commands"))["cmds"][0]  # not acknowledged: it runs
            await mic.say(pause_ms=300)
            await events(ws, 0.2)
            assert s.early_plan is None and len(planner.calls) == 1
            await ack(ws, cmd)

    asyncio.run(run())


# ---------------------------------------------------- "Open Teams and ..."
LONG = "Open Teams and download the last file."


def test_the_app_opens_before_the_planner_is_asked(setup):  # noqa: F811
    _, planner = setup(LONG)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            cmd = (await until(ws, "computer.commands"))["cmds"][0]
            assert cmd["line"] == 'open "Teams"' and not planner.calls
            await ack(ws, cmd)
            t = await until(ws, "task.updated", state="done")
            assert t["title"] == LONG
            assert [t.title for t in s.tasks.list()] == [LONG]  # one job, not two

    asyncio.run(run())
    assert len(planner.calls) == 1
    assert 'open "Teams"' in asked(planner) and LONG in asked(planner)


@pytest.mark.parametrize("mode", ["background", "drive"])
def test_a_name_that_is_no_app_is_left_to_the_planner(setup, mode):  # noqa: F811
    _, planner = setup("Open Jimin and write hello.")

    async def run():
        async with switched_on(mode, drive_consent=True) as (ws, s, mic):
            await mic.say()
            cmd = (await until(ws, "computer.commands"))["cmds"][0]
            await send(
                ws,
                "computer.command.results",
                results=[dict(cmd_id=cmd["cmd_id"], at=1, ok=False, error="open_not_found")],
            )
            seen = []
            async with asyncio.timeout(4):
                while not planner.calls:
                    seen += await events(ws, 0.05)
            assert "error" not in kinds(seen)

    asyncio.run(run())
    assert "did not run (open_not_found)" in asked(planner) and "if it is a website" in asked(planner)


@pytest.mark.parametrize("error", ["target_changed", "something new"])
def test_any_other_refusal_ends_the_job_as_for_the_planners_lines(setup, error):  # noqa: F811
    _, planner = setup(LONG)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            cmd = (await until(ws, "computer.commands"))["cmds"][0]
            await send(
                ws, "computer.command.results", results=[dict(cmd_id=cmd["cmd_id"], at=1, ok=False, error=error)]
            )
            await until(ws, "task.updated", state="stopped")

    asyncio.run(run())
    assert not planner.calls


def test_stop_while_the_app_opens_ends_the_whole_job(setup):  # noqa: F811
    _, planner = setup(LONG, "Stop.")

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "computer.commands")
            await mic.say()
            await until(ws, "computer.label.updated", label="Listening")
            await events(ws, 0.2)
            assert not planner.calls and not s.turn_busy()

    asyncio.run(run())


@pytest.mark.parametrize(
    "said",
    [
        "Open Teams.",
        "Open Black and White.",
        "Open the report and send it to Sam.",
        "Open Gmail and read the first mail.",
    ],
)
def test_only_an_app_with_more_to_do_after_it(said):
    from workforme import instant

    assert instant.first_open(said, "macos") is None


@pytest.mark.parametrize(
    "said, app",
    [
        ("Open Teams, then open Claude", "Teams"),
        ("Can you open Microsoft Teams and give it to Claude?", "Microsoft Teams"),
        ("So open Notes. Write down the numbers.", "Notes"),
        ("Open teams and then search for cats", "teams"),
    ],
)
def test_the_first_step_of_a_chain(said, app):
    from workforme import instant

    assert instant.first_open(said, "macos").text == app
