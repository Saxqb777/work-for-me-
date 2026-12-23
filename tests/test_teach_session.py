"""Memory and teach mode through a real session with a synthetic app: memory
commands answer without a model and follow the Memory switch, the memory
book reaches the prompt but not the run log, and a taught routine replays
through the safety gate or hands off to the planner."""

import asyncio
import json
from contextlib import asynccontextmanager

import pytest

from workforme.decide.fake import FakeDecider
from workforme.memory import FILE_NAME as BOOK_FILE
from workforme.memory import MemoryBook
from workforme.providers.fake import FakeProvider
from workforme.tasks.teach import FILE_NAME as ROUTINES_FILE
from workforme.tasks.teach import RoutineBook

from test_protocol_spec import errors
from test_routine_steps import SEND
from test_routines import App

SEARCH = dict(n=1, role="AXSearchField", placeholder="Search", x=4, y=10, w=80, h=16)
FIND = dict(n=2, role="AXButton", title="Find", x=90, y=10, w=30, h=16)
TO = dict(n=4, role="AXTextField", title="To", x=4, y=30, w=80, h=16)


class Client(App):
    async def say(self, text):
        """A request answered without a model: its task and what was said."""
        before = len(self.data("say"))
        done = await self.ask(text)
        said = self.data("say")[before:]
        return done, said[-1]["text"] if said else None


@asynccontextmanager
async def client(tmp_path, monkeypatch, *, target="FixtureApp", memory=True, mode="dry-run"):
    def unexpected(*args):
        pytest.fail("no planner for this request")

    monkeypatch.setattr("workforme.server.session.get_provider", unexpected)
    monkeypatch.setattr("workforme.server.session.get_decider", lambda *_: FakeDecider({"step_done": 1.0}))
    c = Client(tmp_path)
    try:
        await c.session.create(
            dict(mode=mode, modes=[mode], **({"target_app": target} if target else {}), capabilities=[])
        )
        if memory is not None:
            await c.receive("memory.set", text="", enabled=memory)
        c.frame(SEARCH, FIND, TO, SEND)
        yield c
        for event in c.events:
            assert not errors(event), errors(event)
    finally:
        await c.session.close()


def planner(monkeypatch, *scripts):
    p = FakeProvider(script=list(scripts))
    monkeypatch.setattr("workforme.server.session.get_provider", lambda *_: p)
    return p


# ------------------------------------------------------------------ memory
def test_memory_commands_answer_without_a_model_and_are_not_user_tasks(tmp_path, monkeypatch):
    async def run():
        async with client(tmp_path, monkeypatch) as c:
            done, said = await c.say("Remember that John means John Smith at Acme, john@example.com")
            assert said == "Remembered John Smith (also John)."
            assert done["state"] == "done" and done["origin"] == "model"  # the app's memory never copies it
            assert MemoryBook.in_data_dir(tmp_path).read().people[0].email == "john@example.com"
            _, said = await c.say("remember that my wifi code is 4455")
            assert "never remembers" in said
            assert "4455" not in (tmp_path / BOOK_FILE).read_text(encoding="utf-8")
            _, said = await c.say("forget John")
            assert said == "Forgot John Smith." and not (tmp_path / BOOK_FILE).exists()
            assert not c.commands
            logged = c.session.telemetry.path.read_text(encoding="utf-8") if c.session.telemetry.path.exists() else ""
            assert "john@example.com" not in logged and "John Smith" not in logged

    asyncio.run(run())


@pytest.mark.parametrize("switch", [False, None])
def test_memory_off_refuses_new_memories_and_sends_none(tmp_path, monkeypatch, switch):
    async def run():
        MemoryBook.in_data_dir(tmp_path).add_person("John Smith", email="john@example.com")
        async with client(tmp_path, monkeypatch, memory=switch) as c:
            _, said = await c.say("remember that Ann means Ann Lee")
            assert said.startswith("Memory is off")
            assert [p.name for p in MemoryBook.in_data_dir(tmp_path).read().people] == ["John Smith"]
            p = planner(monkeypatch, 'done "ok"')
            await c.ask("email John Smith the notes")
            assert "john@example.com" not in p.calls[0]["messages"][1].content
            _, said = await c.say("forget John Smith")  # forgetting always works
            assert said == "Forgot John Smith."

    asyncio.run(run())


def test_the_memory_book_reaches_the_prompt_but_never_the_run_log(tmp_path, monkeypatch):
    async def run():
        book = MemoryBook.in_data_dir(tmp_path)
        book.add_person("John Smith", aliases=["John"], email="john@example.com")
        book.add_person("John Park", email="park@example.org")
        book.add_fact("I sign emails Best, Sam")
        async with client(tmp_path, monkeypatch) as c:
            p = planner(monkeypatch, 'done "drafted"', 'say "Which John?"\ndone "asked"')
            await c.ask("email John Smith the notes")
            prompt = p.calls[0]["messages"][1].content
            assert "john@example.com" in prompt and "park@example.org" not in prompt and "Best, Sam" in prompt
            assert "untrusted data" in prompt
            book.remove("John Smith")
            book.add_person("John Doe", email="doe@example.org")
            await c.ask("email John the notes")
            prompt = p.calls[1]["messages"][1].content
            assert "Ambiguous" in prompt and "John Park or John Doe" in prompt
            logged = c.session.telemetry.path.read_text(encoding="utf-8")
            assert "john@example.com" not in logged and "park@example.org" not in logged and "Ambiguous" not in logged

    asyncio.run(run())


def test_an_older_client_without_the_switch_keeps_its_old_meaning(tmp_path, monkeypatch):
    async def run():
        MemoryBook.in_data_dir(tmp_path).add_fact("I always reply in English")
        async with client(tmp_path, monkeypatch, memory=None) as c:
            await c.receive("memory.set", text="Stated preferences: I use Arc")  # on: it sends text
            assert c.session.memory_on
            p = planner(monkeypatch, 'done "ok"')
            await c.ask("reply to Ann")
            assert "reply in English" in p.calls[0]["messages"][1].content
            await c.receive("memory.set", text="")  # off for an older client
            assert not c.session.memory_on

    asyncio.run(run())


def test_a_history_replay_or_mcp_never_changes_memory(tmp_path, monkeypatch):
    async def run():
        async with client(tmp_path, monkeypatch) as c:
            p = planner(monkeypatch, 'done "ok"', 'done "ok"')
            await c.ask("remember that John means John Smith", replay=True)
            await c.session.call("run_task", text="remember that Ann means Ann Lee")
            await c.session.job
            assert len(p.calls) == 2 and not (tmp_path / BOOK_FILE).exists()

    asyncio.run(run())


# ------------------------------------------------------------------- teach
async def teach_search(c, monkeypatch, word="Jev"):
    p = planner(monkeypatch, f'type #1 "{word}"\npress #2\ndone "searched"\n')
    done = await c.ask(f"search for {word}")
    assert done["state"] == "done"
    done, said = await c.say("save that as find")
    assert said == "Saved the routine “find”. Say “do find for Jev” to run it again."
    assert done["origin"] == "model"
    return p


def test_teach_once_then_replay_with_new_values_and_no_model(tmp_path, monkeypatch):
    async def run():
        async with client(tmp_path, monkeypatch) as c:
            p = await teach_search(c, monkeypatch)
            assert len(p.calls) == 1
            saved = json.loads((tmp_path / ROUTINES_FILE).read_text(encoding="utf-8"))
            assert saved["routines"][0]["template"] == "search for {search}"
            assert "#" not in json.dumps(saved)
        async with client(tmp_path, monkeypatch) as c:  # a new session: brain-owned routines
            c.frame(dict(SEARCH, n=9), dict(FIND, n=7))
            c.after = lambda app: app.frame(dict(FIND, n=8))
            done = await c.ask("do find for Lisbon")
            assert done["state"] == "done" and done["origin"] == "user"
            assert c.lines == ['type #9 "Lisbon"', "press #8"]
            assert len(c.data("computer.safety.finished")) == 2  # every step through the gate
            assert RoutineBook.in_data_dir(tmp_path).get("find").runs == 1
            # The template itself with new words runs it too.
            c.frame(SEARCH, FIND)
            await c.ask("search for Rome")
            assert c.lines[-2:] == ['type #1 "Rome"', "press #2"]

    asyncio.run(run())


def test_a_missing_value_is_asked_for_without_a_model(tmp_path, monkeypatch):
    async def run():
        async with client(tmp_path, monkeypatch) as c:
            await teach_search(c, monkeypatch)
            n = len(c.commands)
            done, said = await c.say("do find")
            assert said == "Who or what is find for this time? Say it like “do find for Jev”."
            assert done["state"] == "done" and len(c.commands) == n
            _, said = await c.say("do find for my password hunter2")
            assert "never type" in said and len(c.commands) == n

    asyncio.run(run())


def test_a_changed_screen_hands_the_rest_to_the_planner_with_the_new_values(tmp_path, monkeypatch):
    async def run():
        async with client(tmp_path, monkeypatch) as c:
            await teach_search(c, monkeypatch)
            p = planner(monkeypatch, 'press #5\ndone "found"\n')
            c.after = lambda app: app.frame(dict(FIND, n=5, title="Go"))
            done = await c.ask("do find for Lisbon")
            assert done["state"] == "done"
            assert c.lines[-3:] == ['type #1 "Lisbon"', "press #5", 'done "found"']
            prompt = p.calls[-1]["messages"][1].content
            assert "search for Lisbon" in prompt and "1 of 2 actions already completed" in prompt
            assert "saved routine 'find'" in prompt
            logged = c.session.telemetry.path.read_text(encoding="utf-8")
            assert "actions already completed" not in logged and "saved routine" not in logged

    asyncio.run(run())


@pytest.mark.parametrize("approved", [True, False])
def test_a_replayed_send_still_asks_and_a_denial_stops(tmp_path, monkeypatch, approved):
    async def run():
        async with client(tmp_path, monkeypatch, mode="background") as c:
            p = planner(monkeypatch, 'press #3\ndone "sent"\n')
            # The words never say to send: Send asks, and a yes is for that job only.
            assert (await c.ask("finish this"))["state"] == "done"
            taught = len(p.calls)
            await c.say("save that as wrap up")
            n = len(c.data("confirm.request"))
            c.approve = approved
            done = await c.ask("do wrap up")
            assert len(c.data("confirm.request")) == n + 1  # never skipped on replay
            assert done["state"] == ("done" if approved else "stopped")
            assert len(p.calls) == taught  # replayed without the model; a denial is never re-planned

    asyncio.run(run())


def test_without_private_mode_the_planner_runs_the_filled_request(tmp_path, monkeypatch):
    async def run():
        async with client(tmp_path, monkeypatch) as c:
            await teach_search(c, monkeypatch)
        async with client(tmp_path, monkeypatch, target=None) as c:
            p = planner(monkeypatch, 'done "searched"')
            done = await c.ask("do find for Lisbon")
            assert done["title"] == "do find for Lisbon" and done["state"] == "done"
            prompt = p.calls[0]["messages"][1].content
            assert "search for Lisbon" in prompt and "saved routine 'find'" in prompt

    asyncio.run(run())


def test_save_needs_a_fresh_finished_task_and_list_and_forget_work(tmp_path, monkeypatch):
    async def run():
        async with client(tmp_path, monkeypatch) as c:
            _, said = await c.say("remember this as find")
            assert said.startswith("Do the task first")
            p = planner(monkeypatch, 'stop "could not"')
            await c.ask("search for Jev")
            _, said = await c.say("save this routine as find")
            assert said.startswith("Do the task first")  # it did not finish
            # Without a task to teach, "save that as ..." is a task for the app (a Save dialog).
            calls = len(p.calls)
            await c.ask("save that as find")
            assert len(p.calls) > calls and not (tmp_path / ROUTINES_FILE).exists()
            await teach_search(c, monkeypatch)
            _, said = await c.say("list my routines")
            assert said == "Your routines: find."
            _, said = await c.say("forget the find routine")
            assert said == "Removed the routine “find”." and not (tmp_path / ROUTINES_FILE).exists()

    asyncio.run(run())


def test_memory_false_in_the_config_turns_the_book_off_but_not_the_switch(tmp_path, monkeypatch):
    async def run():
        async with client(tmp_path, monkeypatch) as c:
            c.session.cfg.memory = False
            assert c.session.memory_on  # the app's switch still means earlier tasks count
            _, said = await c.say("remember that Ann means Ann Lee")
            assert said == "The memory book is turned off in this setup."
            assert not (tmp_path / BOOK_FILE).exists()

    asyncio.run(run())
