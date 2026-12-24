"""Claude (Auto): the first model comes from the request, trouble moves a job
up one, every call is priced, and the daily cap asks before the next step."""

import asyncio
import json
from datetime import date

import httpx
import pytest

from workforme.brain.route import is_chain
from workforme.cli import CLAUDE_DECIDER, serve_notes
from workforme.config import ACTING_MAX_SECONDS, CHAIN_MAX_SECONDS, CHAIN_MAX_TURNS, Config
from workforme.decide import get_decider
from workforme.decide.base import risk, step_done
from workforme.decide.fake import FakeDecider
from workforme.providers import _http, get_provider
from workforme.providers.anthropic import AUTO_MODELS, THINKING_ROOM, build_payload
from workforme.providers.base import Message, ProviderError, StreamTiming
from workforme.providers.fake import FakeProvider
from workforme.server.session import Session
from workforme.spend import SpendLog, call_cost, model_label, money
from workforme.types import Frame
from test_brain import _live

HAIKU, SONNET, OPUS = AUTO_MODELS


# --------------------------------------------------------------- the first model
@pytest.mark.parametrize(
    "request_text",
    [
        "open teams",
        "open teams and download this",
        "search for pink floyd in spotify",
        "open youtube in chrome",
        "rename this file to budget",
        "reply to this email",
        "open chrome and tell me the weather",
        'type "first open the door, then close it, and send it to Sam; done"',
        "",
    ],
)
def test_a_small_job_starts_on_haiku(request_text):
    assert not is_chain(request_text)


@pytest.mark.parametrize(
    "request_text",
    [
        "open teams and download this and open claude and give it to this chat and tell it to do this and that",
        "download the deck then rename it",
        "get the Q3 deck and send it to Sam",
        "find the invoice in mail, save it to downloads, rename it",
        "copy the numbers from excel into slack",
        "1. open notes\n2. make a list\n3. print it",
        "archive these one by one",
        "abre el correo, luego descarga el archivo",
        "打开邮件然后下载附件",
        "write a note " + "about the plan " * 20,
    ],
)
def test_a_chain_starts_on_sonnet(request_text):
    assert is_chain(request_text)


def test_a_chain_that_acts_gets_more_turns_and_time():
    chain, small = "open teams, then download this", "open teams"
    cfg = Config()
    for mode in ("background", "drive"):
        assert cfg.limits_for(mode, chain) == (CHAIN_MAX_TURNS, CHAIN_MAX_SECONDS)
        assert cfg.limits_for(mode, small) == (cfg.turns_for(mode), ACTING_MAX_SECONDS)
    for mode in ("dry-run", "guide"):
        assert cfg.limits_for(mode, chain) == (cfg.turns_for(mode), 120.0)
    # The user's own limits win.
    assert Config(max_turns=4, max_seconds=60).limits_for("drive", chain) == (4, 60)


# ------------------------------------------------------------------ the provider
def sse(text="click 1 2\n", stop=True, usage=None):
    usage = usage or {"input_tokens": 1000, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 0}
    events = [
        {"type": "message_start", "message": {"usage": usage}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}},
    ]
    if stop:
        events += [{"type": "message_delta", "usage": {"output_tokens": 100}}, {"type": "message_stop"}]
    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events)
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-test-key")

    def install(answer=lambda model: sse()):
        seen = []

        def handle(request):
            seen.append(json.loads(request.content))
            return answer(seen[-1]["model"])

        c = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        monkeypatch.setattr(_http, "client", lambda base_url="": c)
        return seen

    return install


def ask(p):
    async def go():
        return "".join([c async for c in p.stream([Message("user", "Task: x")], max_tokens=600)])

    return asyncio.run(go())


def test_auto_is_the_default_and_moves_through_the_three_models(api):
    seen = api()
    assert Config().provider == "anthropic:auto"
    p = get_provider(Config().provider, Config())
    assert p.model == HAIKU and p.name == f"anthropic:{HAIKU}"
    p.choose(True)
    assert p.model == SONNET
    assert p.step_up() and p.model == OPUS and not p.step_up()
    assert ask(p) == "click 1 2\n" and p.timing.input_tokens == 2000
    p.choose(False)
    ask(p)
    assert [b["model"] for b in seen] == [OPUS, HAIKU]


def test_a_locked_model_never_moves(api):
    p = get_provider("anthropic:claude-sonnet-5-6", Config())
    assert not hasattr(p, "step_up") and not hasattr(p, "choose")


def test_models_that_always_think_get_low_effort_and_room_to_think():
    for model in (SONNET, OPUS):
        body = build_payload(model, [Message("user", "x")], [], 600)
        assert body["output_config"] == {"effort": "low"} and "thinking" not in body
        assert body["max_tokens"] == 600 + THINKING_ROOM
        # The plain request a 400 falls back to still thinks.
        assert build_payload(model, [Message("user", "x")], [], 600, fast=False)["max_tokens"] == 600 + THINKING_ROOM
    assert build_payload(HAIKU, [Message("user", "x")], [], 600)["max_tokens"] == 600


@pytest.mark.parametrize("status", [400, 403, 404])
def test_a_model_the_account_cannot_use_falls_back_to_the_one_below(api, status):
    seen = api(lambda model: sse() if model == HAIKU else httpx.Response(status, json={"error": {"message": "no"}}))
    p = get_provider("anthropic:auto", Config())
    p.choose(True)
    assert ask(p) == "click 1 2\n" and p.model == HAIKU
    assert not p.step_up()  # it is not tried again in this job
    ask(p)
    assert [b["model"] for b in seen].count(HAIKU) == 2


@pytest.mark.parametrize("status", [401, 429, 529])
def test_a_bad_key_or_a_busy_api_is_not_answered_by_another_model(api, status):
    seen = api(lambda model: httpx.Response(status, json={"error": {"message": "no"}}))
    p = get_provider("anthropic:auto", Config())
    p.choose(True)
    with pytest.raises(ProviderError, match=f"HTTP {status}"):
        ask(p)
    assert {b["model"] for b in seen} == {SONNET}


# -------------------------------------------------------------------- the price
def timing(total, read=0, written=0, out=0):
    return StreamTiming(input_tokens=total, cached_input_tokens=read, cache_write_tokens=written, output_tokens=out)


def test_a_call_costs_what_the_price_list_says():
    # 1,000 new + 1,000 from the cache + 500 written to it, 200 out.
    assert call_cost(SONNET, timing(2500, 1000, 500, 200)) == pytest.approx(
        (1000 * 2 + 1000 * 0.10 + 500 * 2.50 + 200 * 10) / 1e6
    )
    assert call_cost(OPUS, timing(1000, out=100)) == pytest.approx((1000 * 4 + 100 * 20) / 1e6)
    assert call_cost(HAIKU, timing(100_000)) == pytest.approx(0.01)
    assert call_cost(HAIKU, timing(100_001)) == pytest.approx(0.0500005)  # long prompts cost more
    assert call_cost("gpt-6-luna", timing(1000)) is None
    assert call_cost("claude-opus-4-8", timing(1000)) is None  # no price here: no guess
    assert call_cost(SONNET, StreamTiming()) is None


def test_every_auto_model_has_a_price_and_a_name():
    assert [model_label(m) for m in AUTO_MODELS] == ["Claude Haiku", "Claude Sonnet", "Claude Opus"]
    assert all(call_cost(m, timing(10)) for m in AUTO_MODELS)
    assert model_label("anthropic:claude-sonnet-5-6") == "Claude Sonnet" and model_label("gpt-6-luna") is None


@pytest.mark.parametrize(
    "usd, text", [(0, "under 1¢"), (0.004, "under 1¢"), (0.038, "4¢"), (0.997, "$1.00"), (5, "$5.00")]
)
def test_money(usd, text):
    assert money(usd) == text


def test_each_counted_request_is_metered_once(api):
    calls = []
    api()
    p = get_provider("anthropic:auto", Config())
    p.meter = lambda model, t: calls.append((model, t.input_tokens, t.output_tokens))
    ask(p)
    assert calls == [(HAIKU, 2000, 100)]
    api(lambda model: httpx.Response(500, json={"error": {"message": "no"}}))
    with pytest.raises(ProviderError):
        ask(p)
    assert len(calls) == 1  # nothing counted, nothing billed


def test_a_reply_cut_short_is_still_metered(api):
    calls = []
    api(lambda model: sse("click 1 2\n" * 30, stop=False))
    p = get_provider("anthropic:auto", Config())
    p.meter = lambda model, t: calls.append((t.input_tokens, t.output_tokens))

    async def stop_early():
        stream = p.stream([Message("user", "x")])
        await anext(stream)
        await stream.aclose()

    asyncio.run(stop_early())
    assert calls == [(2000, 100)]  # 300 characters, about 100 tokens


# --------------------------------------------------------------------- the day
def test_the_total_is_kept_and_starts_over_each_day(tmp_path):
    day = [date(2026, 12, 22)]
    log = SpendLog(tmp_path / "spend.json", today=lambda: day[0])
    assert log.today() == 0
    log.add(0.25)
    assert log.add(0.5) == pytest.approx(0.75)
    assert SpendLog(tmp_path / "spend.json", today=lambda: day[0]).today() == pytest.approx(0.75)
    day[0] = date(2026, 12, 23)
    assert log.today() == 0 and log.add(1) == 1
    assert json.loads((tmp_path / "spend.json").read_text())["days"] == {"2026-12-22": 0.75, "2026-12-23": 1}


def test_a_broken_or_unwritable_file_never_loses_the_running_total(tmp_path, monkeypatch):
    path = tmp_path / "spend.json"
    path.write_text("not json")
    log = SpendLog(path)
    assert log.today() == 0 and log.add(0.5) == 0.5
    monkeypatch.setattr(log, "write_raw", lambda data: (_ for _ in ()).throw(OSError("disk full")))
    log.add(0.25)
    assert log.add(0.25) == pytest.approx(1.0) and log.today() == pytest.approx(1.0)
    monkeypatch.undo()
    assert log.add(0) == pytest.approx(1.0) and SpendLog(path).today() == pytest.approx(1.0)


# ------------------------------------------------------------------ moving up
class AutoFake(FakeProvider):
    """A scripted model with Claude (Auto)'s two calls."""

    def __init__(self, script, tiers=3):
        super().__init__(script=script)
        self.tier, self.tiers, self.used = 0, tiers, []

    def choose(self, chain):
        self.tier = 1 if chain else 0

    def step_up(self):
        if self.tier + 1 >= self.tiers:
            return False
        self.tier += 1
        return True

    def stream(self, *a, **kw):
        self.used.append(self.tier)
        return super().stream(*a, **kw)


def run_live(script, task="open the video", decider=None, tiers=3, **cfg):
    brain, _, backend, _ = _live(script, decider=decider, **cfg)
    brain.provider = AutoFake(script, tiers)
    return asyncio.run(brain.run(task)), brain.provider.used


def test_two_bad_turns_in_a_row_move_up_and_the_job_goes_on():
    # Each click changes nothing on screen.
    scripts = ["click 1 1\n", "click 2 2\n", "click 3 3\n", "click 4 4\n", "click 5 5\n", "click 6 6\n"]
    result, used = run_live(scripts)
    assert result.status == "max_turns" and used == [0, 0, 1, 1, 2, 2]


def test_a_good_turn_in_between_starts_the_count_again():
    scripts = ["click 1 1\n", 'type "a"\n', "click 2 2\n", 'type "b"\n', "click 3 3\n", 'type "c"\n']
    _, used = run_live(scripts, early_done_threshold=None)
    assert used == [0] * 6


def test_replies_without_commands_move_up():
    _, used = run_live(["Sure, I can help.\n"], max_turns=3)
    assert used == [0, 0, 1]


def test_a_done_the_check_refuses_twice_moves_up():
    scripts = [f'type "{i}"\ndone "ok"\n' for i in range(4)]
    _, used = run_live(scripts, max_turns=4, early_done_threshold=None)
    assert used == [0, 0, 1, 1]


def test_a_chain_starts_one_up():
    _, used = run_live(['done "ok"\n'], task="open teams, then download this", decider=FakeDecider({"step_done": 1.0}))
    assert used == [1]


def test_a_stuck_job_moves_up_before_it_gives_up():
    result, used = run_live("click 746 519\n", max_turns=12, tiers=2)
    assert result.status == "stuck" and used[0] == 0 and used[-1] == 1


def test_a_locked_model_gives_up_as_before():
    brain, provider, _, _ = _live("click 746 519\n")
    assert asyncio.run(brain.run("open the video")).status == "stuck" and len(provider.calls) == 3


# ----------------------------------------------------------- the app's session
class Priced(FakeProvider):
    """A scripted Claude: every reply is metered as 2,000 tokens in, 100 out."""

    def __init__(self, script, model=SONNET):
        super().__init__(script=script)
        self.model, self.meter = model, None

    async def stream(self, *a, **kw):
        async for c in super().stream(*a, **kw):
            yield c
        self.meter(self.model, timing(2000, out=100))


CALL = (2000 * 2 + 100 * 10) / 1e6


def session(monkeypatch, tmp_path, script, answer=True, cap=5.0, owner=True, spent=0.0):
    provider = Priced(script)
    monkeypatch.setattr("workforme.server.session.get_provider", lambda *_: provider)
    s = Session(Config(provider="fake", decider="fake", data_dir=str(tmp_path), daily_cap_usd=cap))
    s.owner = owner
    s.ring.push(Frame(b"test", 80, 60, 0))
    s.spend.add(spent)
    events, asked = [], []

    async def emit(kind, **data):
        events.append((kind, data))

    async def request(key, kind, timeout, **data):
        if kind == "confirm.request":
            asked.append(data["summary"])
            return answer
        return {"ok": True}

    s.emit, s.request = emit, request
    return s, events, asked


async def finish(s, text):
    await s.start(text)
    await s.job
    await asyncio.sleep(0)  # the last spend.updated goes out on its own


def spends(events):
    return [d for k, d in events if k == "spend.updated"]


def test_each_job_reports_its_model_and_cost(monkeypatch, tmp_path):
    async def run():
        s, events, asked = session(monkeypatch, tmp_path, ['note "a"\n', 'done "ok"\n'], spent=0.10)
        await finish(s, "look at this")
        first = spends(events)[-1]
        assert first == dict(
            task_id=1, model="Claude Sonnet", job_usd=2 * CALL, today_usd=pytest.approx(0.10 + 2 * CALL), cap_usd=5.0
        )
        s.fresh_after = None
        await finish(s, "look again")
        assert spends(events)[-1]["task_id"] == 2 and spends(events)[-1]["job_usd"] < first["job_usd"] + CALL
        assert not asked
        await s.close()

    asyncio.run(run())


def test_past_the_cap_a_yes_lets_this_job_finish_and_the_next_one_asks_again(monkeypatch, tmp_path):
    async def run():
        s, events, asked = session(monkeypatch, tmp_path, ['note "a"\n', 'done "ok"\n'], cap=0.5, spent=0.6)
        await finish(s, "look at this")
        assert asked == ["Today's 50¢ cap is reached. Keep going with this job?"]
        assert not [d for k, d in events if k == "error"]
        await finish(s, "look again")
        assert len(asked) == 2
        await s.close()

    asyncio.run(run())


@pytest.mark.parametrize("answer", [False, None])
def test_past_the_cap_a_no_or_no_answer_stops_before_the_model_is_called(monkeypatch, tmp_path, answer):
    async def run():
        s, events, asked = session(monkeypatch, tmp_path, ['done "ok"\n'], answer=answer, cap=0.5, spent=0.6)
        await finish(s, "look at this")
        assert len(asked) == 1 and not spends(events)
        errors = [d for k, d in events if k == "error"]
        assert errors == [dict(code="budget", message="Stopped at today's spending cap. Raise it in Settings > Models")]
        await s.close()

    asyncio.run(run())


def test_the_cap_is_checked_between_steps(monkeypatch, tmp_path):
    async def run():
        s, events, asked = session(monkeypatch, tmp_path, ['note "a"\n'], answer=False, cap=0.5, spent=0.5 - CALL)
        await finish(s, "look at this")
        assert len(spends(events)) == 1 and len(asked) == 1  # one step fits, the next one asks
        await s.close()

    asyncio.run(run())


def test_no_cap_never_asks(monkeypatch, tmp_path):
    async def run():
        s, _, asked = session(monkeypatch, tmp_path, ['done "ok"\n'], cap=0, spent=900)
        await finish(s, "look at this")
        assert not asked
        await s.close()

    asyncio.run(run())


@pytest.mark.parametrize(
    "owner, sent, kept",
    [(True, 20, 20.0), (True, 0, 0.0), (True, 2, 2.0), (False, 20, 5.0), (False, 0, 5.0), (False, 2, 2.0)],
)
def test_only_the_app_that_started_the_brain_raises_the_cap(monkeypatch, tmp_path, owner, sent, kept):
    async def run():
        s, _, _ = session(monkeypatch, tmp_path, ['done "ok"\n'], owner=owner)
        await s.create({"modes": ["dry-run"], "daily_cap_usd": sent})
        assert s.daily_cap == kept
        await s.close()

    asyncio.run(run())


@pytest.mark.parametrize("bad", [-1, True, "5", float("nan"), 1e9])
def test_a_cap_that_is_not_an_amount_is_refused(monkeypatch, tmp_path, bad):
    async def run():
        s, _, _ = session(monkeypatch, tmp_path, ['done "ok"\n'])
        with pytest.raises(ValueError):
            await s.create({"modes": ["dry-run"], "daily_cap_usd": bad})
        await s.close()

    asyncio.run(run())


def test_a_claude_session_opens_with_todays_total(monkeypatch, tmp_path):
    async def run():
        s, events, _ = session(monkeypatch, tmp_path, ['done "ok"\n'], spent=0.42)
        s.cfg.provider = "anthropic:auto"
        await s.create({"modes": ["dry-run"]})
        assert spends(events) == [dict(task_id=None, model=None, job_usd=None, today_usd=0.42, cap_usd=5.0)]
        await s.close()

    asyncio.run(run())


# -------------------------------------------------------- the checker, one key
def test_with_only_a_claude_key_claude_checks_the_screen_and_the_rules_judge_the_risk(api, monkeypatch):
    seen = api(lambda model: sse('{"answers":[{"name":"step_done","type":"predicate","probability":0.9}]}'))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    cfg = Config()
    assert any("offline rules" in n for n in serve_notes(cfg)) and cfg.decider == CLAUDE_DECIDER
    d = get_decider(cfg.decider, cfg)
    answers = asyncio.run(d.decide([risk(), step_done()], text="Proposed action: press return\nTask: send Bob a note"))
    assert [a.name for a in answers] == ["risk", "step_done"]
    assert answers[1].probability == 0.9
    assert (
        answers[0].score
        == asyncio.run(get_decider("local").decide([risk()], text="press return\nTask: send Bob a note"))[0].score
    )
    assert [b["model"] for b in seen] == [HAIKU]
    assert "risk" not in json.loads(seen[0]["messages"][0]["content"][-1]["text"])["questions"][0]["name"]


def test_risk_never_calls_claude(api):
    seen = api()
    asyncio.run(get_decider(CLAUDE_DECIDER, Config()).decide([risk()], text="Proposed action: click 1 2"))
    assert not seen


def test_another_planner_without_a_checker_key_stays_offline(monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-test-key")
    cfg = Config(provider="ollama:llama3")
    serve_notes(cfg)
    assert cfg.decider == "local"
