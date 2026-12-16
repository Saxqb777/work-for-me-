"""Scheduled tasks: phrases become strict specs, next-run math holds across
DST, the store is capped and survives hand edits, and the brain's scheduler
starts a due run only in an idle app session, never confirms anything and
reports runs missed while the Mac slept instead of replaying them."""

import asyncio
import json
import os
import stat
import sys
from datetime import datetime, timedelta, timezone

import pytest

from workforme.cli import main
from workforme.config import Config
from workforme.jsonstore import StoreError
from workforme.schedules import (
    MAX_SCHEDULES,
    MISSED_GRACE_S,
    ScheduleError,
    Schedules,
    count_between,
    describe,
    next_run,
    parse,
)
from workforme.server import scheduler as sched
from workforme.server.scheduler import Scheduler, busy_reason, pick_session
from workforme.server.session import Session

PARIS = "Europe/Paris"
NY = "America/New_York"
# Wednesday 16 Dec 2026, 16:00 in Paris.
NOW = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


# ------------------------------------------------------------------ parsing
@pytest.mark.parametrize(
    "phrase, task, spec",
    [
        (
            "every weekday at 9, clear my inbox",
            "clear my inbox",
            {"type": "weekly", "time": "09:00", "days": [0, 1, 2, 3, 4]},
        ),
        (
            "clear my inbox every weekday at 9am",
            "clear my inbox",
            {"type": "weekly", "time": "09:00", "days": [0, 1, 2, 3, 4]},
        ),
        (
            "every day at 8:30am: water the plants",
            "water the plants",
            {"type": "weekly", "time": "08:30", "days": list(range(7))},
        ),
        (
            "every monday and friday at 5pm send the report",
            "send the report",
            {"type": "weekly", "time": "17:00", "days": [0, 4]},
        ),
        (
            "every weekend at 10:00, back up photos",
            "back up photos",
            {"type": "weekly", "time": "10:00", "days": [5, 6]},
        ),
        ("every morning check the news", "check the news", {"type": "weekly", "time": "09:00", "days": list(range(7))}),
        ("tomorrow at 9am call mom", "call mom", {"type": "once", "at": "2026-12-17T09:00"}),
        ("call mom tomorrow at 9am", "call mom", {"type": "once", "at": "2026-12-17T09:00"}),
        ("at 9am tomorrow call mom", "call mom", {"type": "once", "at": "2026-12-17T09:00"}),
        ("at 3pm, stretch", "stretch", {"type": "once", "at": "2026-12-17T15:00"}),  # 15:00 has passed today
        ("send timesheet on friday at 4pm", "send timesheet", {"type": "once", "at": "2026-12-18T16:00"}),
        ("in 20 minutes, check the build", "check the build", {"type": "once", "at": "2026-12-16T16:20"}),
        ("in an hour open Slack", "open Slack", {"type": "once", "at": "2026-12-16T17:00"}),
    ],
)
def test_phrases_become_strict_specs(phrase, task, spec):
    p = parse(phrase, NOW, PARIS)
    assert p.task == task
    assert p.spec == {**spec, "tz": PARIS}


def test_intervals_and_reminders():
    p = parse("every 2 hours, stand up", NOW, PARIS)
    assert (p.task, p.spec["type"], p.spec["minutes"]) == ("stand up", "interval", 120)
    p = parse("remind me every 2 hours to drink water", NOW, PARIS)
    assert (p.task, p.spec["minutes"]) == ("remind me to drink water", 120)
    assert parse("every half an hour: check mail", NOW, PARIS).spec["minutes"] == 30
    assert parse("hourly: check mail", NOW, PARIS).spec["minutes"] == 60


@pytest.mark.parametrize(
    "phrase, error",
    [
        ("every day at 5, x", "Say 5am or 5pm"),
        ("every day, x", "say a time too"),
        ("every 5 minutes, x", "shortest repeat is every 10 minutes"),
        ("at 25:00 do it", "not a time"),
        ("hello there", ""),
        ("every day at 9", ""),  # no task
    ],
)
def test_unclear_phrases_are_refused_with_a_plain_reason(phrase, error):
    with pytest.raises(ScheduleError) as exc:
        parse(phrase, NOW, PARIS)
    assert error in str(exc.value)


def test_descriptions_read_plainly():
    assert describe(parse("every weekday at 9, x", NOW, PARIS).spec) == "Weekdays at 9:00"
    assert describe(parse("every 2 hours, x", NOW, PARIS).spec) == "Every 2 hours"
    assert describe(parse("on friday at 4pm, x", NOW, PARIS).spec).startswith("Once, Friday 18 Dec at 16:00")


# ---------------------------------------------------------- next-run math
def test_weekly_runs_follow_the_wall_clock_across_dst():
    spec = {"type": "weekly", "time": "09:00", "days": list(range(7)), "tz": NY}
    # 9:00 EST is 14:00 UTC; after the March change 9:00 EDT is 13:00 UTC.
    assert next_run(spec, utc(2026, 3, 7, 12, 0)) == utc(2026, 3, 7, 14, 0)
    assert next_run(spec, utc(2026, 3, 7, 15, 0)) == utc(2026, 3, 8, 13, 0)
    assert next_run(spec, utc(2026, 10, 31, 14, 0)) == utc(2026, 11, 1, 14, 0)


def test_a_time_the_clock_skips_runs_just_after_and_a_repeated_one_runs_once():
    gap = {"type": "weekly", "time": "02:30", "days": list(range(7)), "tz": NY}
    # 8 March 2026: 2:00 jumps to 3:00. 2:30 does not exist: run at 3:30 EDT.
    assert next_run(gap, utc(2026, 3, 8, 0, 0)) == utc(2026, 3, 8, 7, 30)
    fold = {"type": "weekly", "time": "01:30", "days": list(range(7)), "tz": NY}
    # 1 November 2026: 1:30 happens twice. Only the first (EDT) counts.
    first = next_run(fold, utc(2026, 11, 1, 0, 0))
    assert first == utc(2026, 11, 1, 5, 30)
    assert next_run(fold, first) == utc(2026, 11, 2, 6, 30)


def test_interval_and_once_math():
    spec = {"type": "interval", "minutes": 30, "start": NOW.isoformat()}
    assert next_run(spec, NOW) == NOW + timedelta(minutes=30)
    assert next_run(spec, NOW + timedelta(minutes=31)) == NOW + timedelta(minutes=60)
    once = {"type": "once", "at": "2026-12-16T16:20", "tz": PARIS}
    assert next_run(once, NOW) == utc(2026, 12, 16, 15, 20)
    assert next_run(once, utc(2026, 12, 16, 15, 20)) is None
    hourly = {"type": "interval", "minutes": 60, "start": NOW.isoformat()}
    assert count_between(hourly, NOW + timedelta(hours=1), NOW + timedelta(hours=9)) == 8


# ------------------------------------------------------------------ store
@pytest.fixture
def store(tmp_path):
    return Schedules.in_data_dir(tmp_path / "data")


def test_off_by_default_and_nothing_runs_while_off(store):
    store.add("in 20 minutes, check the build", NOW, PARIS)
    assert store.enabled() is False
    assert store.take_due(NOW + timedelta(hours=1)) == ([], [])
    assert store.due_soonest() is None


def test_file_is_private_and_atomic(store):
    store.add("every day at 9am, x", NOW, PARIS)
    if sys.platform != "win32":  # POSIX modes; Windows reports 0o666
        assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(store.path.parent).st_mode) == 0o700
    assert not list(store.path.parent.glob("*.tmp"))
    assert json.loads(store.path.read_text())["version"] == 1


def test_add_dedupes_caps_and_refuses_the_past(store):
    store.add("every day at 9am, x", NOW, PARIS)
    with pytest.raises(ScheduleError, match="already exists"):
        store.add("every day at 9am, x", NOW, PARIS)
    for i in range(MAX_SCHEDULES - 1):
        store.add(f"every day at 9am, task {i}", NOW, PARIS)
    with pytest.raises(ScheduleError, match=f"at most {MAX_SCHEDULES}"):
        store.add("every day at 9am, one more", NOW, PARIS)
    with pytest.raises(ScheduleError, match="passed"):
        store.add_spec("y", {"type": "once", "at": "2020-01-01T09:00", "tz": PARIS}, NOW)


def test_hand_edits_keep_only_valid_items(store):
    good = store.add("every day at 9am, x", NOW, PARIS)
    data = json.loads(store.path.read_text())
    data["items"] += [
        {"id": "BAD!", "task": "y", "spec": good["spec"]},
        {"id": "abc123", "task": "y", "spec": {"type": "weekly", "time": "25:00", "days": [0]}},
        {"id": "abc124", "task": "", "spec": good["spec"]},
        "junk",
    ]
    store.path.write_text(json.dumps(data))
    assert [it["id"] for it in store.state()["items"]] == [good["id"]]
    store.path.write_text(json.dumps({"version": 9}))
    with pytest.raises(StoreError):
        store.state()


def test_pause_resume_remove_and_run_now(store):
    it = store.add("every day at 9am, x", NOW, PARIS)
    store.set_enabled(True, NOW)
    store.pause(it["id"], True, NOW)
    assert store.take_due(NOW + timedelta(days=2)) == ([], [])
    store.request_run(it["id"])  # run now works on a paused schedule
    due, missed = store.take_due(NOW)
    assert [d["id"] for d in due] == [it["id"]] and not missed
    assert store.take_due(NOW) == ([], [])  # once
    store.pause(it["id"], False, NOW)
    assert store.state()["items"][0]["next"] == utc(2026, 12, 17, 8, 0).isoformat()
    store.remove(it["id"])
    with pytest.raises(ScheduleError, match="no schedule"):
        store.remove(it["id"])


def test_a_run_is_due_on_time_and_missed_when_late(store):
    store.add("every 2 hours, stand up", NOW, PARIS)
    store.set_enabled(True, NOW)
    first = NOW + timedelta(hours=2)
    due, missed = store.take_due(first + timedelta(seconds=MISSED_GRACE_S - 1))
    assert len(due) == 1 and not missed
    # The Mac slept for a day: the 12 runs are reported, none is run.
    due, missed = store.take_due(first + timedelta(hours=26))
    assert not due and missed[0]["count"] == 12
    it = store.state()["items"][0]
    assert it["history"][-1]["outcome"] == "missed"
    assert datetime.fromisoformat(it["next"]) > first + timedelta(hours=26)


def test_turning_it_on_plans_from_now_and_misses_nothing(store):
    store.add("every 2 hours, stand up", NOW, PARIS)
    later = NOW + timedelta(days=3)
    store.set_enabled(True, later)
    assert store.take_due(later) == ([], [])
    assert store.due_soonest() == later + timedelta(minutes=(72 // 2 + 1) * 120 - 72 * 60)


# -------------------------------------------------------------- scheduler
class FakeTasks:
    def get(self, task_id):
        return task_id


class FakeSession:
    def __init__(self, **kw):
        self.local = False
        self.owner = True
        self.status = "Listening"
        self.pending = {}
        self.live = None
        self.frames_held = None
        self.transcription = None
        self.mode = "background"
        self.state = {"held": []}
        self.state_t = 0.0
        self.busy = False
        self.job = None
        self.said = []
        self.started = []
        self.fail = None
        self.tasks = FakeTasks()
        self.final = "done"
        self.__dict__.update(kw)

    def turn_busy(self):
        return self.busy

    async def emit(self, kind, **data):
        assert kind == "say"
        self.said.append(data["text"])

    async def start(self, text, user=False):
        if self.fail:
            raise self.fail
        self.started.append((text, user))

        async def job():
            await asyncio.sleep(0)

        self.job = asyncio.create_task(job())
        return {"task_id": len(self.started)}

    def describe(self, t):
        return {"state": self.final}


class Hub:
    def __init__(self, *sessions):
        self.sessions = set(sessions)


class Clock:
    def __init__(self, t):
        self.t = t
        self.mono = 1000.0

    def now(self):
        return self.t

    def monotonic(self):
        return self.mono

    def advance(self, seconds):
        self.t += timedelta(seconds=seconds)
        self.mono += seconds


def scheduler_with(store, *sessions, at=NOW):
    clock = Clock(at)
    return Scheduler(Hub(*sessions), store, now=clock.now, monotonic=clock.monotonic), clock


def due_soon(store, phrase="in 20 minutes, check the build"):
    it = store.add(phrase, NOW, PARIS)
    store.set_enabled(True, NOW)
    return it


def test_a_due_run_starts_as_an_ordinary_user_task(store):
    async def go():
        due_soon(store)
        s = FakeSession()
        sc, clock = scheduler_with(store, s)
        assert await sc.tick() == []
        clock.advance(20 * 60)
        events = await sc.tick()
        assert events == [{"id": events[0]["id"], "outcome": "started", "task_id": 1}]
        assert s.started == [("check the build", True)]
        assert s.said == ["Scheduled: check the build"]
        await s.job
        await asyncio.sleep(0)
        outcomes = [h["outcome"] for h in store.state()["items"][0]["history"]]
        assert outcomes == ["started", "done"]

    asyncio.run(go())


@pytest.mark.parametrize(
    "busy, reason",
    [
        ({"busy": True}, "another task"),
        ({"status": "Waiting for you"}, "question"),
        ({"pending": {"c1": object()}}, "question"),
        ({"live": object()}, "Live"),
        ({"frames_held": ("held", 1.0)}, "screen is held"),
        ({"state": {"held": ["shift"]}}, "keys"),
        ({"state": {"held": [], "user_input": True}}, "mouse or keyboard"),
        ({"state_t": 1000.0 - 5}, "mouse or keyboard"),
        ({"state_t": 1000.0 - 60, "mode": "drive"}, "mouse or keyboard"),
    ],
)
def test_never_starts_while_the_user_or_another_task_is_busy(store, busy, reason):
    s = FakeSession(**busy)
    assert reason in busy_reason(s, 1000.0)
    assert busy_reason(FakeSession(state_t=1000.0 - 60), 1000.0) is None


def test_busy_runs_wait_then_count_as_missed(store, monkeypatch):
    async def go():
        due_soon(store)
        s = FakeSession(busy=True)
        sc, clock = scheduler_with(store, s, at=NOW + timedelta(minutes=20))
        assert (await sc.tick())[0]["outcome"] == "waiting"
        clock.advance(10)
        assert await sc.tick() == []  # retried only after DEFER_S
        clock.advance(sched.DEFER_S)
        assert (await sc.tick())[0]["outcome"] == "waiting"
        s.busy = False
        clock.advance(sched.DEFER_S)
        assert (await sc.tick())[0]["outcome"] == "started"
        assert not sc.waiting
        outcomes = [h["outcome"] for h in store.state()["items"][0]["history"]]
        assert outcomes == ["waiting", "started"]  # one waiting note, not one per retry

        store.add("in 40 minutes, second", NOW, PARIS)
        s.busy = True
        clock.advance(20 * 60)
        await sc.tick()
        events = []
        for _ in range(int(sched.MAX_DEFER_S // sched.DEFER_S) + 1):
            clock.advance(sched.DEFER_S)
            events += await sc.tick()
        assert [e["outcome"] for e in events] == ["waiting"] * 29 + ["missed"]
        assert not sc.waiting and s.started == [("check the build", True)]

    asyncio.run(go())


def test_a_removed_or_paused_schedule_stops_waiting(store):
    async def go():
        it = due_soon(store)
        s = FakeSession(busy=True)
        sc, clock = scheduler_with(store, s, at=NOW + timedelta(minutes=20))
        await sc.tick()
        assert it["id"] in sc.waiting
        store.remove(it["id"])
        s.busy = False
        clock.advance(sched.DEFER_S)
        assert await sc.tick() == [] and s.started == []

    asyncio.run(go())


def test_missed_runs_are_reported_once_the_session_is_idle(store):
    async def go():
        store.add("every 2 hours, stand up", NOW, PARIS)
        store.set_enabled(True, NOW)
        s = FakeSession(busy=True)
        sc, clock = scheduler_with(store, s, at=NOW + timedelta(days=1))
        events = await sc.tick()
        assert events[0]["outcome"] == "missed" and s.started == [] and s.said == []
        s.busy = False
        clock.advance(1)
        await sc.tick()
        assert len(s.said) == 1 and "Missed" in s.said[0] and "not run late" in s.said[0]
        assert s.started == []

    asyncio.run(go())


def test_disabled_or_no_session_runs_nothing(store):
    async def go():
        due_soon(store)
        sc, clock = scheduler_with(store, at=NOW + timedelta(minutes=20))
        assert (await sc.tick())[0] == {
            "id": sc.store.state()["items"][0]["id"],
            "outcome": "waiting",
            "reason": "Work For Me is not connected",
        }
        store.set_enabled(False)
        clock.advance(sched.DEFER_S)
        assert await sc.tick() == [] and not sc.waiting

    asyncio.run(go())


def test_a_refused_start_is_recorded_not_retried(store):
    async def go():
        due_soon(store)
        s = FakeSession(fail=ValueError("share the routine's target app"))
        sc, clock = scheduler_with(store, s, at=NOW + timedelta(minutes=20))
        assert (await sc.tick())[0]["outcome"] == "failed"
        assert store.state()["items"][0]["history"][-1]["detail"].startswith("share the routine")
        clock.advance(sched.DEFER_S * 3)
        assert await sc.tick() == []

    asyncio.run(go())


def test_the_run_goes_to_the_one_app_session_or_the_owners():
    a, b = FakeSession(owner=False), FakeSession(owner=True)
    assert pick_session([a]) is a
    assert pick_session([a, b]) is b
    assert pick_session([FakeSession(owner=False), FakeSession(owner=False)]) is None
    assert pick_session([FakeSession(local=True)]) is None


def test_busy_reason_reads_a_real_session(tmp_path):
    s = Session(Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path / "data")))
    try:
        s.state_t = 0.0
        assert busy_reason(s, 1000.0) is None
        s.state["user_input"] = True
        assert "mouse or keyboard" in busy_reason(s, 1000.0)
    finally:
        s.tasks.close()


def test_client_state_without_user_input_forgets_an_old_true(tmp_path):
    async def go():
        s = Session(Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path / "data")))
        try:
            base = {"held": [], "frontmost_app": None, "pointer": {"x": 1, "y": 1}}
            await s.receive(json.dumps({"type": "client.state", "data": {**base, "user_input": True}}))
            assert s.state["user_input"] is True
            await s.receive(json.dumps({"type": "client.state", "data": base}))
            assert "user_input" not in s.state
        finally:
            s.tasks.close()

    asyncio.run(go())


def test_run_loop_notices_a_changed_file(store, monkeypatch):
    async def go():
        sc = Scheduler(Hub(), store)
        ticks = []

        async def tick():
            ticks.append(1)
            return []

        monkeypatch.setattr(sc, "tick", tick)
        monkeypatch.setattr(sched, "POLL_S", 0.01)
        task = asyncio.create_task(sc.run())
        await asyncio.sleep(0.05)
        n = len(ticks)
        store.add("every day at 9am, x", NOW, PARIS)
        await asyncio.sleep(0.1)
        task.cancel()
        assert n == 1 and len(ticks) >= 2

    asyncio.run(go())


# ------------------------------------------------------------------- CLI
@pytest.fixture
def cli(tmp_path, capsys):
    cfg = tmp_path / "config.toml"
    cfg.write_text(f"data_dir = '{tmp_path / 'data'}'\n", encoding="utf-8")

    def run(*argv):
        code = main(["schedules", "--config", str(cfg), *argv])
        out = capsys.readouterr()
        return code, out.out, out.err

    return run


def test_cli_json_for_the_app(cli):
    code, out, _ = cli("--json", "add", "every weekday at 9, clear my inbox")
    data = json.loads(out)
    assert code == 0 and data["ok"] and data["enabled"] is False
    item = data["item"]
    assert item["when"] == "Weekdays at 9:00" and item["task"] == "clear my inbox"
    assert data["items"] == [item]
    sid = item["id"]
    assert json.loads(cli("--json", "enable")[1])["enabled"] is True
    assert json.loads(cli("--json", "pause", sid)[1])["item"]["paused"] is True
    assert json.loads(cli("--json", "run-now", sid)[1])["ok"]
    code, out, _ = cli("--json", "add", "every 5 minutes, x")
    data = json.loads(out)
    assert code == 1 and not data["ok"] and "10 minutes" in data["error"] and len(data["items"]) == 1
    assert json.loads(cli("--json", "remove", sid)[1])["items"] == []
    assert out.isascii()


def test_cli_plain_lines(cli):
    code, out, _ = cli("add", "in 20 minutes, check the build")
    assert code == 0 and out.startswith("added ")
    code, out, _ = cli()
    assert "check the build" in out and "scheduled tasks are off" in out and "schedules enable" in out
    code, _, err = cli("remove", "nope")
    assert code == 2 and "no schedule" in err
    assert cli("clear")[0] == 0 and "no schedules yet" in cli("list")[1]


def test_cli_json_says_plainly_when_the_config_is_broken(tmp_path, capsys):
    broken = tmp_path / "config.toml"
    broken.write_text("data_dir = [\n", encoding="utf-8")
    assert main(["schedules", "--config", str(broken), "--json"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert not data["ok"] and "config file has an error" in data["error"]
