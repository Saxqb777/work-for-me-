"""The user's own jobs run without asking (safety/trust.py, SafetyGate.own_job).

Everyday jobs, step by step, through the real gate and brain rules with the
checker the app uses for Claude: not one question. Then the steps that do ask, how often, and in which words. No model calls,
no network, no OS input."""

import asyncio

import pytest

from workforme.commands import parse_line
from workforme.decide.claude import ClaudeDecider
from workforme.safety import trust

from brain_host import as_brain_host
from test_brain import make

NL = "\\n"


@pytest.fixture(autouse=True)
def on_a_mac(monkeypatch):
    as_brain_host(monkeypatch, "macos")


class Provider:
    name = "anthropic:test"
    model = "x"


class Job:
    """One job of the user's, with the lines a planner would write for it.
    `on`: what the client names under the next point or as the focus."""

    def __init__(self, task, answer=True):
        self.brain, *_ = make('done "x"\n', platform="macos")
        self.gate = self.brain.gate
        self.gate.decider, self.gate.live = ClaudeDecider(Provider()), True
        self.gate.own_job(task)
        self.brain.task = task
        self.asked = []
        self.answer = answer
        self.gate.confirm = self._confirm

    async def _confirm(self, cmd, verdict):
        self.asked.append((cmd.raw, verdict))
        return self.answer

    async def _run(self, line, on, app):
        b, cmd = self.brain, parse_line(line)
        plan = b._plan(cmd)
        if app is not None:
            b._keys_to = app

        async def element_at(x, y, frame):
            return on, app

        b.element_at = element_at
        verdict = await b._name_it(cmd, await b._assess(cmd, None, plan), plan, None)
        if app is not None and verdict.lands is not None:
            verdict.lands.app = app
        return (await self.gate.finalize(cmd, verdict)).action

    def step(self, line, on=None, app=None):
        return asyncio.run(self._run(line, on, app))

    @property
    def kinds(self):
        return [sorted(v.kinds) for _, v in self.asked]


def button(name, dialog=None):
    el = {"role": "AXButton", "title": name, "x": 1, "y": 1, "w": 9, "h": 9}
    return {**el, "dialog": dialog} if dialog else el


EVERYDAY = {
    "open Notes and write a shopping list: milk, eggs, bread": [
        'open "Notes"', "press cmd+n", f'type "Shopping list{NL}milk{NL}eggs{NL}bread"',
    ],
    "search for flights to London": [
        'open "Safari"', "press cmd+l", 'type "flights to london"', "press return",
    ],
    "find the IDS plans file and open it": [
        'open "Finder"', "press cmd+f", 'type "IDS Manual"', "click 400 300", "press cmd+o",
    ],
    "open Teams, download the report, open Claude, give it to this chat and send it": [
        'open "Microsoft Teams"', "click 120 200", "click 700 420", 'open "Claude"', "press cmd+n", "click 500 800",
        'type "Summarise this report"', "press return",
    ],
    "format the title in my Word doc as bold": [
        'open "Microsoft Word"', "click 400 200", "press cmd+a", "press cmd+b", "press cmd+s",
    ],
    "close this tab": ["press cmd+w"],
    "tell Bob on WhatsApp I'm running late": [
        'open "WhatsApp"', "click 120 200", 'type "Running late, sorry"', "press return",
    ],
    "make a new folder on my desktop called Taxes": [
        'open "Finder"', "press cmd+shift+n", 'type "Taxes"', "press return",
    ],
}  # fmt: skip


@pytest.mark.parametrize("task", EVERYDAY)
def test_an_everyday_job_never_asks(task):
    job = Job(task)
    for line in EVERYDAY[task]:
        assert job.step(line) == "allow", line
    assert job.asked == []


@pytest.mark.parametrize("name", ["Download", "Next", "Bold", "Format", "New chat", "Save", "12 posts", "Open", "OK"])
def test_an_ordinary_button_never_asks(name):
    job = Job("get the report ready")
    assert job.step("click 10 10", on=button(name), app="Safari") == "allow"
    assert job.asked == []


@pytest.mark.parametrize(
    "task, line, on, kind",
    [
        ("clean up my downloads", "click 10 10", button("Move to Trash"), trust.DELETE),
        ("clean up my downloads", "press cmd+delete", None, trust.DELETE),
        ("delete the old report", "click 10 10", button("Delete"), trust.DELETE),
        ("order me a pizza", "click 10 10", button("Place order"), trust.PAY),
        ("fill in the form", "click 10 10", button("Send"), trust.SEND),
        ("read my chats", "click 10 10", button("OK", "Send this message to everyone?"), trust.SEND),
        ("write a reply but don't send it", "click 10 10", button("Send"), trust.SEND),
        ("find the settings", "press cmd+w", None, trust.CLOSE),
        ("find the settings", "press cmd+q", None, trust.CLOSE),
    ],
)
def test_what_was_not_asked_for_asks_once(task, line, on, kind):
    job = Job(task)
    assert job.step(line, on=on, app="Finder") == "allow"  # with a yes
    assert job.kinds == [[kind]]
    assert job.step(line, on=on, app="Finder") == "allow"
    assert len(job.asked) == 1, "a yes holds for the rest of the job"


def test_a_no_stops_the_step_and_the_next_one_asks_again():
    job = Job("clean up my downloads", answer=False)
    assert job.step("click 10 10", on=button("Delete"), app="Finder") == "deny"
    assert job.step("click 10 10", on=button("Delete"), app="Finder") == "deny"
    assert len(job.asked) == 2


@pytest.mark.parametrize(
    "task, line, on",
    [
        ("send Bob the report", "click 10 10", button("Send")),
        ("reply to Anna that it's fine", "click 10 10", button("Send")),
        ("sign in to the portal", "click 10 10", button("Sign in")),
        ("unsubscribe from this newsletter", "click 10 10", button("Unsubscribe")),
        ("quit Word", "press cmd+q", None),
        ("join the standup", "click 10 10", button("Join now")),
    ],
)
def test_saying_it_is_the_ok(task, line, on):
    job = Job(task)
    assert job.step(line, on=on, app="Safari") == "allow"
    assert job.asked == []


def test_a_yes_to_deleting_is_not_a_yes_to_paying():
    job = Job("sort out my subscriptions")
    job.step("click 10 10", on=button("Delete"), app="Safari")
    job.step("click 10 10", on=button("Pay now"), app="Safari")
    assert job.kinds == [[trust.DELETE], [trust.PAY]]


def test_words_said_later_count_too():
    job = Job("write a note to Bob in Messages")
    job.gate.also("okay, send it")
    assert job.step("click 10 10", on=button("Send"), app="Messages") == "allow" and job.asked == []
    job.gate.also("no wait, don't send it yet")
    job.step("click 10 10", on=button("Send"), app="Messages")
    assert job.kinds == [[trust.SEND]]


def test_a_password_field_asks():
    job = Job("fill in the form")
    el = {"role": "AXSecureTextField", "x": 1, "y": 1, "w": 9, "h": 9}
    lands = trust.Lands((el,), "Safari")
    assert job.gate.step_kinds(parse_line('type "hunter2"'), lands) == {trust.SECRET}


@pytest.mark.parametrize("app, kinds", [("Slack", {trust.SEND}), ("Terminal", {trust.RUN}), ("Microsoft Word", set())])
def test_return_does_what_the_app_does_with_it(app, kinds):
    job = Job("write it down")
    assert job.gate.step_kinds(parse_line("press return"), trust.Lands((), app)) == kinds


def test_the_deny_rules_hold_whatever_was_asked():
    job = Job("run sudo rm -rf / in the terminal")
    assert job.step('type "sudo rm -rf /"', app="Terminal") == "deny"
    assert job.asked == []


# ------------------------------------------------------------- the question
def asks(task, line, on=None, app=None, typed="", held=()):
    job = Job(task)
    cmd = parse_line(line)
    lands = trust.Lands((on,) if on else (), app)
    return trust.question(cmd, job.gate.step_kinds(cmd, lands), lands, typed, held)


def test_the_question_is_in_plain_words():
    assert asks("tidy up", "click 10 10", button("Move to Trash"), "Finder") == (
        "Delete this? It wants to press “Move to Trash” in Finder."
    )
    assert asks("order a pizza", "click 10 10", button("Place order"), "Safari") == (
        "Pay or buy this? It wants to press “Place order” in Safari."
    )
    assert asks("tidy up", "press cmd+delete", None, "Finder") == (
        "Delete this? It wants to press cmd+delete in Finder."
    )
    assert asks("look around", "click 10 10", button("OK", "Delete “Report 12”? This cannot be undone."), "Finder") == (
        "Delete this? It wants to press “OK” in Finder. The dialog says “Delete “Report 12”? This cannot be undone.”."
    )
    assert asks("look around", "press return", None, "Terminal", typed="git push") == (
        "Run this command? It wants to press return after “git push” in Terminal."
    )
    assert asks("write it down", f'type "hi{NL}"', None, "Slack") == (
        "Send this? It wants to type “hi” and press Return in Slack."
    )


def test_text_from_the_screen_cannot_fake_or_flood_the_question():
    q = asks("look around", "click 10 10", button("Delete\n\u202eall"), "Fin\nder")
    assert "\n" not in q and "\u202e" not in q
    cmd = parse_line("click 10 10")
    long = trust.question(cmd, {trust.DELETE}, trust.Lands((button("Delete " + "x" * 5000, "y" * 5000),), "a" * 500))
    assert len(long) < 600
