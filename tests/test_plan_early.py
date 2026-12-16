"""Planning on the early transcript (server/session.py EarlyPlan): when the
transcript of the pause before the end of a recording is a whole request,
planning starts then, but nothing reaches the client or the computer until
the recording ends with the same words. If it does not, the plan is dropped
without a trace. No model calls, no network, no OS input."""

import asyncio
import json

from workforme.decide.fake import FakeDecider
from workforme.providers.fake import FakeProvider

from brain_host import as_brain_host
from test_early_stt import CountingSTT, quiet, voiced
from test_server import HEADER, client, send, until

VISIBLE = {
    "task.updated",
    "computer.commands",
    "confirm.request",
    "computer.label.updated",
    "computer.safety.started",
    "ink.draw",
    "say",
}


class CountingPlanner(FakeProvider):
    def __init__(self, script):
        super().__init__(script=script)
        self.streams = 0

    def stream(self, *a, **kw):
        self.streams += 1
        return super().stream(*a, **kw)


def setup(monkeypatch, text, script='click 4 6\ndone "ok"\n'):
    stt = CountingSTT(text=text)
    monkeypatch.setattr("workforme.server.session.make_stt", lambda *a, **kw: stt)
    planner = CountingPlanner([script, 'done "stopped"\n'])
    monkeypatch.setattr("workforme.server.session.get_provider", lambda *_: planner)
    decider = FakeDecider({"risk": 0, "step_done": 1.0})
    monkeypatch.setattr("workforme.decide.fake.create", lambda *_: decider)
    from workforme.server import dispatch

    monkeypatch.setattr(dispatch, "SCRIPTED_VENDORS", set())  # the stand-in planner may act in background
    as_brain_host(monkeypatch, "macos")
    return stt, planner


async def speak(ws, *chunks, seq=1):
    for chunk in chunks:
        for i in range(0, len(chunk), 960):
            await ws.send(HEADER.pack(2, 0, seq) + chunk[i : i + 960])
            seq += 1
    return seq


async def drain(ws, seconds=0.3):
    seen = []
    while True:
        try:
            seen.append(json.loads(await asyncio.wait_for(ws.recv(), seconds)))
        except TimeoutError:
            return seen


def test_a_whole_request_starts_planning_before_the_release_but_shows_and_runs_nothing(monkeypatch):
    stt, planner = setup(monkeypatch, "Click the search button.")

    async def run():
        async with client(mode="background", decider="fake", platform="macos") as (ws, s):
            s.cfg.stt_early = "on"
            await speak(ws, voiced(600), quiet(400))
            seen = await drain(ws)
            assert not VISIBLE & {e["type"] for e in seen}, [e["type"] for e in seen]
            plan = s.early_plan
            assert plan is not None and plan.job is not None and planner.streams == 1
            assert plan.outbox  # what it would have shown waits for the release
            assert not s.acted
            await send(ws, "input.audio.end")
            first = await until(ws, "task.updated", title="Click the search button.")
            cmds = await until(ws, "computer.commands")
            return first, cmds, s

    first, cmds, s = asyncio.run(run())
    assert cmds["cmds"][0]["line"] == "click 4 6"
    assert len(stt.calls) == 1 and planner.streams == 1  # transcribed and planned once


def test_speaking_again_drops_the_early_plan_without_a_trace(monkeypatch):
    stt, planner = setup(monkeypatch, "Click the search button.")

    async def run():
        async with client(mode="background", decider="fake", platform="macos") as (ws, s):
            s.cfg.stt_early = "on"
            seq = await speak(ws, voiced(600), quiet(400))
            await drain(ws, 0.2)
            plan = s.early_plan
            assert plan is not None and plan.job is not None
            await speak(ws, voiced(300), seq=seq)  # "... no, the other one"
            await asyncio.sleep(0.05)
            assert s.early_plan is None and plan.job.done()
            assert not s.tasks.list() and s.current is None
            stt.text = "Click the search button, no, the cancel one"
            await speak(ws, quiet(100), seq=seq + 100)
            await send(ws, "input.audio.end")
            data = await until(ws, "task.updated")
            return data, [t.title for t in s.tasks.list()]

    data, titles = asyncio.run(run())
    assert data.get("title") == "Click the search button, no, the cancel one"
    assert titles == ["Click the search button, no, the cancel one"]  # the dropped plan's task is gone


def test_a_stop_while_talking_drops_the_early_plan(monkeypatch):
    setup(monkeypatch, "Click the search button.")

    async def run():
        async with client(mode="background", decider="fake", platform="macos") as (ws, s):
            s.cfg.stt_early = "on"
            await speak(ws, voiced(600), quiet(400))
            await drain(ws, 0.2)
            plan = s.early_plan
            assert plan is not None
            await s.stop()
            seen = await drain(ws, 0.2)
            assert not ({"task.updated", "computer.commands", "confirm.request"} & {e["type"] for e in seen})
            assert s.early_plan is None and not s.tasks.list() and not s.acted

    asyncio.run(run())


def test_open_ended_requests_and_instant_commands_wait_for_the_release(monkeypatch):
    # Text to put somewhere, no sentence end, adjusting, an instant command.
    for text in ("Search for Jeff.", "Click the search button", "Scroll down.", "Next tab."):
        setup(monkeypatch, text)

        async def run():
            async with client(mode="background", decider="fake", platform="macos") as (ws, s):
                s.cfg.stt_early = "on"
                await speak(ws, voiced(600), quiet(400))
                await drain(ws, 0.2)
                return s.early_plan, s.job

        plan, job = asyncio.run(run())
        assert job is None and (plan is None or plan.job is None), text


def test_plan_early_off(monkeypatch):
    _, planner = setup(monkeypatch, "Click the search button.")

    async def run():
        async with client(mode="background", decider="fake", platform="macos") as (ws, s):
            s.cfg.stt_early = "on"
            s.cfg.plan_early = False
            await speak(ws, voiced(600), quiet(400))
            await drain(ws, 0.2)
            assert s.early_plan is None and s.job is None and planner.streams == 0
            await send(ws, "input.audio.end")
            await until(ws, "task.updated", title="Click the search button.")

    asyncio.run(run())


def test_the_config_default_and_untrusted_cwd_config():
    from workforme.config import CWD_CONFIG_UNTRUSTED, Config

    assert Config().plan_early is True
    assert "plan_early" in CWD_CONFIG_UNTRUSTED


def test_a_held_brain_runs_nothing_until_released(monkeypatch):
    from test_brain import make

    as_brain_host(monkeypatch, "macos")

    async def run():
        brain, _, backend, _ = make('click 10 10\ndone "x"\n', platform="macos", verify_done=False)
        brain.hold = asyncio.Event()
        job = asyncio.create_task(brain.run("Click it."))
        await asyncio.sleep(0.3)
        before = len(backend.posted)
        brain.hold.set()
        await asyncio.wait_for(job, 5)
        return before, backend

    before, backend = asyncio.run(run())
    assert before == 0 and backend.posted  # nothing posted while held; the click once released


def test_memory_teach_and_undo_commands_wait_for_the_release(monkeypatch):
    # They change things without a model, so they never start early.
    for text in ("Undo that.", "Remember that John means John Smith.", "Save that as weekly report."):
        setup(monkeypatch, text)

        async def run():
            async with client(mode="background", decider="fake", platform="macos") as (ws, s):
                s.cfg.stt_early = "on"
                await speak(ws, voiced(600), quiet(400))
                await drain(ws, 0.2)
                return s.early_plan, s.job

        plan, job = asyncio.run(run())
        assert job is None and (plan is None or plan.job is None), text
