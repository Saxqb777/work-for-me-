"""The switch (server/listening.py): on, what is said is done with nothing held
down; off, it sleeps. Real socket, real VAD on made-up sound, a scripted
speech model and planner. No model calls, no network, no OS input."""

import array
import asyncio
import contextlib
import json

import pytest

from workforme.decide.fake import FakeDecider
from workforme.providers.fake import FakeProvider
from workforme.server import dispatch, listening

from brain_host import as_brain_host
from test_early_stt import RATE, quiet
from test_server import HEADER, ack, client, frame, send


async def next_event(ws):
    e = json.loads(await ws.recv())
    if e["type"] == "computer.commands" and e["data"]["cmds"][0]["line"].startswith(("done", "say")):
        await ack(ws, e["data"]["cmds"][0])
        return None
    return e


async def until(ws, kind, **fields):
    """The next `kind` event with these fields, whatever comes before it.
    Lines that touch nothing (done, say) are acknowledged on the way."""
    async with asyncio.timeout(4):
        while True:
            e = await next_event(ws)
            if e is None:
                continue
            if e["type"] == kind and fields.items() <= e["data"].items():
                return e["data"]


def loud(ms, level):
    # A square wave, like test_early_stt.voiced, at a level of its own.
    return array.array("h", [level, -level] * (RATE * ms // 1000 // 2)).tobytes()


class Says:
    """Speech to text that hears the next line of `lines` for each new thing said."""

    name = "scripted"

    def __init__(self, *lines):
        self.lines = list(lines)
        self.heard = {}

    async def transcribe(self, pcm, rate):
        await asyncio.sleep(0)
        # The early run and the final one hear the same words: every thing
        # said is a little louder than the last (Mic.say).
        key = max(array.array("h", pcm))
        if key not in self.heard:
            line = self.lines.pop(0) if self.lines else ""
            if isinstance(line, Exception):
                raise line
            self.heard[key] = line
        return self.heard[key]


class Mic:
    """Streams made-up sound: every `say` is a different sound, then a pause."""

    def __init__(self, ws):
        self.ws, self.seq, self.n = ws, 1, 0

    async def play(self, pcm):
        for i in range(0, len(pcm), 1920):  # 40 ms, as the app sends it
            await self.ws.send(HEADER.pack(2, 0, self.seq) + pcm[i : i + 1920])
            self.seq += 1

    async def say(self, pause_ms=700):
        self.n += 1
        await self.play(quiet(200) + loud(600, 4000 + 200 * self.n) + quiet(pause_ms))


@pytest.fixture
def setup(monkeypatch):
    def make(*lines, script=('done "ok"\n',), addressed=0.9, risk=0, step_done=1.0):
        stt = Says(*lines)
        monkeypatch.setattr(listening, "make_stt", lambda *a, **kw: stt)
        planner = FakeProvider(script=list(script))
        monkeypatch.setattr("workforme.server.session.get_provider", lambda *_: planner)
        decider = FakeDecider({"risk": risk, "step_done": step_done, "addressed_to_agent": addressed})
        monkeypatch.setattr("workforme.decide.fake.create", lambda *_: decider)
        monkeypatch.setattr(dispatch, "SCRIPTED_VENDORS", set())
        as_brain_host(monkeypatch, "macos")
        return stt, planner

    return make


@contextlib.asynccontextmanager
async def switched_on(mode="background", **create):
    async with client(mode, platform="macos", **create) as (ws, s):
        await send(ws, "listen.set", on=True)
        await until(ws, "listen.state", on=True)
        yield ws, s, Mic(ws)


async def events(ws, seconds):
    out = []
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(seconds):
            while True:
                if (e := await next_event(ws)) is not None:
                    out.append(e)
    return out


async def new_picture(ws):
    """After a stop the next job waits for a picture taken later. The app
    takes one at once when a job starts, also when nothing on the screen moves
    (StillScreenTests in the Mac app); here a tick of the coarsest clock
    (Windows: 16 ms) is enough."""
    await asyncio.sleep(0.05)
    await ws.send(frame(seq=18))


def kinds(evs):
    return [e["type"] for e in evs]


def states(evs):
    return [e["data"] for e in evs if e["type"] == "listen.state"]


def acted_on(evs):
    return [d["heard"] for d in states(evs) if "heard" in d]


def shown(evs):
    return [d["words"] for d in states(evs) if d.get("words")]


# ------------------------------------------------------------------ on
def test_what_is_said_becomes_a_job_with_nothing_held_down(setup):
    _, planner = setup("Read the chat.")

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "listen.state", heard="Read the chat.")
            t = await until(ws, "task.updated", title="Read the chat.", state="done")
            assert t["origin"] == "user"
            assert s.listening.on

    asyncio.run(run())
    assert planner.calls


def test_an_instant_command_runs_without_a_model(setup):
    _, planner = setup("Open Teams.")

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            cmd = (await until(ws, "computer.commands"))["cmds"][0]
            assert cmd["line"] == 'open "Teams"'
            await ack(ws, cmd)
            await until(ws, "task.updated", title="Open Teams.", state="done")

    asyncio.run(run())
    assert not planner.calls


def test_it_keeps_listening_for_the_next_thing(setup):
    setup("Read the chat.", "Find the invoice.")

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "task.updated", title="Read the chat.", state="done")
            await mic.say()
            await until(ws, "task.updated", title="Find the invoice.", state="done")

    asyncio.run(run())


def test_silence_and_noise_start_nothing_and_say_nothing(setup):
    setup("", "[BLANK_AUDIO]", "Um.", "Thank you.")

    async def run():
        async with switched_on() as (ws, s, mic):
            for _ in range(4):
                await mic.say()
            seen = await events(ws, 0.6)
            assert not {"error", "task.updated"} & set(kinds(seen))
            assert not acted_on(seen) and not shown(seen)
            assert s.listening.on

    asyncio.run(run())


def test_talk_that_is_not_for_it_starts_nothing(setup):
    setup("Dinner at eight then.", addressed=0.05)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            seen = await events(ws, 0.6)
            assert not {"error", "task.updated"} & set(kinds(seen)) and not acted_on(seen)

    asyncio.run(run())


def test_when_it_cannot_tell_the_planner_may_ignore_it(setup, monkeypatch):
    _, planner = setup("Dinner at eight then.", script=['done "Not for me"\n'], addressed=0.5)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "task.updated", title="Dinner at eight then.", state="done")

    asyncio.run(run())
    assert len(planner.calls) == 1
    assert "may not be meant for you" in str([m.content for m in planner.calls[0]["messages"]])


def test_half_a_sentence_is_joined_with_the_rest(setup):
    setup("Read the chat and", "download the file.")

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say(pause_ms=900)
            await mic.say()
            await until(ws, "task.updated", title="Read the chat and download the file.", state="done")

    asyncio.run(run())


def test_half_a_sentence_with_no_rest_is_done_as_it_is(setup, monkeypatch):
    monkeypatch.setattr(listening, "REST_S", 0.05)
    setup("Read the chat and")

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "task.updated", title="Read the chat and", state="done")

    asyncio.run(run())


# ----------------------------------------------------------------- off
def test_it_is_off_until_it_is_switched_on(setup):
    stt, _ = setup("Read the chat.")

    async def run():
        async with client("background", platform="macos") as (ws, s):
            await Mic(ws).say()
            assert "task.updated" not in kinds(await events(ws, 0.4))
            assert not s.listening.on

    asyncio.run(run())
    assert stt.heard == {}


@pytest.mark.parametrize("how", ["said", "switch", "escape"])
def test_off_closes_the_ears_and_stops_the_job(setup, how):
    stt, _ = setup("Read the chat.", "Go to sleep.", "Write a note.", script=['click 4 6\ndone "ok"\n'])

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "computer.commands")  # the job runs: its click waits for the app
            if how == "said":
                await mic.say()
            elif how == "switch":
                await send(ws, "listen.set", on=False)
            else:
                await send(ws, "computer.input.nack", scope="escape", cmd_ids=[], released=[])
            await until(ws, "listen.state", on=False)
            async with asyncio.timeout(2):
                while s.turn_busy():
                    await asyncio.sleep(0.01)
            assert s.current is None and not s.listening.on
            before = len(stt.heard)
            await mic.say()
            assert "task.updated" not in [
                e["type"] for e in await events(ws, 0.4) if e["data"].get("title") == "Write a note."
            ]
            assert len(stt.heard) == before

    asyncio.run(run())


def test_stop_ends_the_job_and_it_still_listens(setup):
    setup("Read the chat.", "Stop.", "Write a note.", script=['click 4 6\ndone "ok"\n', 'done "ok"\n'])

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "computer.commands")
            await mic.say()
            await until(ws, "task.updated", title="Read the chat.", state="stopped")
            await new_picture(ws)
            await mic.say()
            await until(ws, "task.updated", title="Write a note.", state="done")

    asyncio.run(run())


def test_the_receipts_stop_ends_the_job_and_it_still_listens(setup):
    setup("Read the chat.", "Write a note.", script=['click 4 6\ndone "ok"\n', 'done "ok"\n'])

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "computer.commands")
            await send(ws, "computer.input.nack", scope="user-input", cmd_ids=[], released=[])
            await until(ws, "computer.label.updated", label="Paused")
            await until(ws, "computer.label.updated", label="Listening")
            assert s.listening.on
            await new_picture(ws)
            await mic.say()
            await until(ws, "task.updated", title="Write a note.", state="done")

    asyncio.run(run())


def test_only_speech_to_text_on_this_computer(setup):
    setup("Read the chat.")

    async def run():
        async with client("background", platform="macos") as (ws, s):
            s.cfg.stt = "openai:gpt-4o-mini-transcribe"
            await send(ws, "listen.set", on=True)
            state = await until(ws, "listen.state")
            assert state["on"] is False and "Settings > Voice" in state["error"]
            assert not s.listening.on

    asyncio.run(run())


def test_a_speech_model_that_is_not_downloaded_says_so(setup, monkeypatch):
    setup("Read the chat.")
    monkeypatch.setattr("workforme.audio.local_speech.problem", lambda spec: "The speech model is not downloaded.")

    async def run():
        async with client("background", platform="macos") as (ws, s):
            s.cfg.stt = "parakeet:v3"
            await send(ws, "listen.set", on=True)
            assert await until(ws, "listen.state") == {"on": False, "error": "The speech model is not downloaded."}

    asyncio.run(run())


def test_a_speech_model_that_keeps_failing_switches_it_off(setup):
    setup(*[RuntimeError("model crashed")] * 6)

    async def run():
        async with switched_on() as (ws, s, mic):
            for _ in range(3):
                await mic.say()
            state = await until(ws, "listen.state", on=False)
            assert state["error"].startswith("I stopped listening because")
            assert "crashed" not in state["error"]

    asyncio.run(run())


# ----------------------------------------------------- a question is open
ASKS = 'press cmd+delete\ndone "ok"\n'


@pytest.mark.parametrize("said, ran", [("Yes.", True), ("Yeah, go ahead.", True), ("No.", False)])
def test_a_question_is_answered_by_voice(setup, said, ran):
    setup("Check the first file.", said, script=[ASKS])

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "confirm.request")
            await mic.say()
            if ran:
                cmds = (await until(ws, "computer.commands"))["cmds"]
                assert cmds[0]["line"] == "press cmd+delete"
                await ack(ws, cmds[0])
            await until(ws, "task.updated", title="Check the first file.", state="done" if ran else "stopped")

    asyncio.run(run())


def test_other_words_do_not_answer_a_question(setup):
    setup("Check the first file.", "What a nice day.", script=[ASKS])

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "confirm.request")
            await mic.say()
            seen = await events(ws, 0.6)
            assert not {"computer.commands", "task.updated"} & set(kinds(seen))
            assert s.confirms

    asyncio.run(run())


def test_no_and_something_else_does_that_next(setup):
    setup("Check the first file.", "No, write a note.", script=[ASKS, 'done "ok"\n'])

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "confirm.request")
            await mic.say()
            await until(ws, "task.updated", title="write a note", state="done")

    asyncio.run(run())


# -------------------------------------------------------- a job is running
def test_more_words_go_to_the_running_job(setup):
    _, planner = setup(
        "Read the chat.", "And answer the last one.", script=["click 4 6\n", 'done "ok"\n', 'done "ok"\n']
    )

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            first = (await until(ws, "computer.commands"))["cmds"][0]
            await mic.say()
            await until(ws, "listen.state", heard="And answer the last one.")
            await ack(ws, first)
            await until(ws, "task.updated", title="Read the chat.", state="done")
            assert "And answer the last one." not in [t.title for t in s.tasks.list()]

    asyncio.run(run())
    assert "And answer the last one." in str(planner.calls[-1]["messages"][-1].content)


def test_words_the_running_job_never_read_become_the_next_job(setup):
    setup("Read the chat.", "Write a note.", script=['click 4 6\ndone "ok"\n', 'done "ok"\n'])

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            first = (await until(ws, "computer.commands"))["cmds"][0]
            await mic.say()
            await until(ws, "listen.state", heard="Write a note.")
            s.planning.cfg.max_turns = 1  # no turn left to read it in
            await ack(ws, first)
            await until(ws, "task.updated", title="Write a note", state="done")

    asyncio.run(run())


def test_words_said_before_a_stop_are_dropped(setup):
    setup("Read the chat.", "And write a note.", script=['click 4 6\ndone "ok"\n', 'done "ok"\n'])

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "computer.commands")
            await mic.say()
            await until(ws, "listen.state", heard="And write a note.")
            await s.stop()
            seen = await events(ws, 0.4)
            assert not [e for e in seen if e["type"] == "task.updated" and e["data"].get("state") == "active"]

    asyncio.run(run())


def test_an_open_microphone_never_reaches_someone_elses_job(setup):
    """Words heard while an agent or an MCP client drives never steer it."""
    setup()

    async def run():
        async with switched_on() as (ws, s, mic):
            b = s.brain(planning=True)
            s.planning, s.acting = b, True
            assert s.add_to_job("send it") is None and b.unheard == []
            s.planning, s.acting = None, False

    asyncio.run(run())


# ------------------------------------------------- what the added words allow
def test_added_words_allow_and_take_back(monkeypatch):
    as_brain_host(monkeypatch, "macos")
    from workforme.safety.gate import SafetyGate
    from workforme.safety.trust import SEND

    gate = SafetyGate(None, platform="macos")
    gate.also("send it")
    assert gate.wants is None  # not the user's job: words change nothing
    gate.own_job("write an email to Bob")
    assert SEND not in gate.wants.may
    gate.also("and send it")
    assert SEND in gate.wants.may
    gate.approved = {SEND}
    gate.also("wait, don't send it yet")
    assert SEND not in gate.wants.may and not gate.approved


# ------------------------------------------------------- no picture, misheard
def test_without_a_picture_it_says_so_in_plain_words(setup, monkeypatch):
    """Off, on, and the screen never sends anything new: no Python error name."""
    from workforme.server import session as session_mod

    monkeypatch.setattr(session_mod, "FRESH_WAIT_S", 0.1)
    setup("Open the settings of Chrome and read them to me.")

    async def run():
        async with switched_on() as (ws, s, mic):
            await send(ws, "listen.set", on=False)
            await until(ws, "listen.state", on=False)
            await send(ws, "listen.set", on=True)
            await until(ws, "listen.state", on=True)
            await mic.say()
            error = await until(ws, "error")
            assert error["message"].startswith("I can't see your screen right now")
            assert "Error" not in error["message"] and "frame" not in error["message"]

    asyncio.run(run())


def test_the_planner_is_told_the_words_were_heard(setup):
    from workforme.server.session import HEARD

    setup("Read the chat.")

    async def run():
        async with switched_on() as (ws, s, mic):
            briefs = []
            made = s.brain
            s.brain = lambda *a, **kw: briefs.append(made(*a, **kw)) or briefs[-1]
            await mic.say()
            await until(ws, "task.updated", state="done")
            assert any(HEARD in b.hints for b in briefs)
            # Typed words are exact: no such note.
            briefs.clear()
            await send(ws, "input.text.append", text="Read the chat again.")
            await until(ws, "task.updated", state="done")
            assert briefs and not any(HEARD in b.hints for b in briefs)

    asyncio.run(run())


def test_a_misheard_app_name_goes_to_the_planner(setup):
    """ "Open Jimin": no such app, so the planner works out what was meant."""
    from workforme.server.session import HEARD, NO_SUCH_APP

    setup("Open Jimin.", script=['done "opened Gmail"\n'])

    async def run():
        async with switched_on() as (ws, s, mic):
            briefs = []
            made = s.brain
            s.brain = lambda *a, **kw: briefs.append(made(*a, **kw)) or briefs[-1]
            await mic.say()
            cmds = (await until(ws, "computer.commands"))["cmds"]
            assert cmds[0]["line"] == 'open "Jimin"'
            refused = dict(cmd_id=cmds[0]["cmd_id"], at=1, ok=False, error="open_not_found")
            await send(ws, "computer.command.results", results=[refused])
            seen = []
            async with asyncio.timeout(10):
                while not seen or seen[-1]["type"] != "task.updated" or seen[-1]["data"]["state"] != "done":
                    if (e := await next_event(ws)) is not None:
                        seen.append(e)
            assert "error" not in kinds(seen)
            assert HEARD in briefs[-1].hints and NO_SUCH_APP in briefs[-1].hints

    asyncio.run(run())


# ------------------------------------------------ one conversation
def test_words_it_takes_for_talk_are_named_not_dropped_in_silence(setup):
    setup("Dinner at eight then.", addressed=0.05)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "listen.state", ignored="Dinner at eight then.")
            assert "task.updated" not in kinds(await events(ws, 0.2))

    asyncio.run(run())


@pytest.mark.parametrize("said", ["That was for you.", "Yes.", "Do it."])
def test_what_was_ignored_is_done_when_they_say_it_was_meant(setup, said):
    setup("Dinner at eight then.", said, addressed=0.05)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "listen.state", ignored="Dinner at eight then.")
            await mic.say()
            await until(ws, "task.updated", title="Dinner at eight then.", state="done")

    asyncio.run(run())


def test_a_sum_needs_nobodys_judgement(setup):
    """The user said "100 plus 100" with the switch on and nothing happened:
    the checker took it for talk."""
    _, planner = setup("One hundred plus one hundred.", addressed=0.0)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            for _ in range(3):
                await ack(ws, (await until(ws, "computer.commands"))["cmds"][0])
            assert (await until(ws, "say"))["text"] == "100 + 100 = 200"
            await until(ws, "task.updated", state="done")

    asyncio.run(run())
    assert planner.calls == []


def test_the_checker_knows_what_was_going_on(setup):
    """Right after a job a follow-up counts, and the checker is told of it."""
    setup("Read the chat.", "The other one as well.", addressed=0.2)

    async def run():
        async with switched_on() as (ws, s, mic):
            await send(ws, "client.state", held=[], frontmost_app="Slack")
            await mic.say()
            await until(ws, "task.updated", title="Read the chat.", state="done")
            await mic.say()
            await until(ws, "task.updated", title="The other one as well.", state="done")
            asked = [c["text"] for c in s.checker().calls if "addressed_to_agent" in c["questions"]]
            assert len(asked) == 1 and asked[0].startswith("The other one as well.\n")
            assert "Read the chat." in asked[0] and "Slack" in asked[0]

    asyncio.run(run())


def test_an_answer_to_what_a_job_asked_goes_on_with_it(setup):
    _, planner = setup(
        "Write to John.", "The one from work.", script=['say "Which John?"\n', 'done "wrote it"\n'], addressed=0.0
    )

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            asked = await until(ws, "task.updated", title="Write to John.", state="done")
            assert asked["asks"] is True and asked["notes"] == ["Which John?"]
            await mic.say()
            told = await until(ws, "task.updated", title="The one from work.", state="done")
            assert "asks" not in told

    asyncio.run(run())
    assert "You ended the last job by asking the user 'Which John?'" in str(planner.calls[-1]["messages"][-1].content)


@pytest.mark.parametrize("said", ["Continue.", "Go on.", "Try again."])
def test_continue_goes_on_with_the_job_that_was_stopped(setup, said):
    script = ["click 4 6\n", "click 8 9\n", 'click 10 9\ndone "ok"\n']
    _, planner = setup("Read the chat.", said, script=script, addressed=0.0, step_done=0.75)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await ack(ws, (await until(ws, "computer.commands"))["cmds"][0])
            await until(ws, "computer.commands")
            await send(ws, "computer.input.nack", scope="user-input", cmd_ids=[], released=[])
            await until(ws, "task.updated", title="Read the chat.", state="stopped")
            await new_picture(ws)
            await mic.say()
            await until(ws, "task.updated", title="Read the chat.", state="active")
            last = (await until(ws, "computer.commands"))["cmds"][0]
            await ws.send(frame(seq=19, color="red"))
            await ack(ws, last)
            await until(ws, "task.updated", title="Read the chat.", state="done")

    asyncio.run(run())
    brief = str(planner.calls[-1]["messages"][-1].content)
    assert "now says to continue" in brief and "click 4 6 (ok)" in brief


def test_continue_with_nothing_stopped_is_a_job_like_any_other(setup):
    setup("Continue.", addressed=0.9)

    async def run():
        async with switched_on() as (ws, s, mic):
            await mic.say()
            await until(ws, "task.updated", title="Continue.", state="done")

    asyncio.run(run())
