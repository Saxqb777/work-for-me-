"""Runs due schedules (schedules.py) in the connected app session.

Only while the feature is on, only in the one app session (the owner's when
the app started this brain), and only when that session is idle and the user
has not touched the mouse or keyboard for a while. A due run that cannot
start waits (DEFER_S at a time) for up to MAX_DEFER_S, then counts as missed.
A run starts as an ordinary task: the gate, confirmations and the session's
mode apply as to a typed request, and a run that needs an OK asks the user
and waits like any other task. Nothing here ever confirms.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from ..schedules import Schedules
from ..jsonstore import StoreError

log = logging.getLogger("workforme.scheduler")

TICK_S = 15.0
POLL_S = 1.0  # how often the file is checked for changes (a stat, no read)
DEFER_S = 60.0
MAX_DEFER_S = 30 * 60
USER_IDLE_S = 30.0  # no mouse or keyboard report for this long counts as idle
DRIVE_IDLE_S = 120.0  # Drive mode uses the real pointer and keys: wait longer
MAX_NOTICES = 5


def pick_session(sessions) -> object | None:
    """The app session a schedule runs in: the only one, else the owner's."""
    sessions = [s for s in sessions if not getattr(s, "local", False)]
    if len(sessions) == 1:
        return sessions[0]
    owners = [s for s in sessions if getattr(s, "owner", False)]
    return owners[0] if len(owners) == 1 else None


def busy_reason(s, now_mono: float | None = None) -> str | None:
    """Why `s` cannot take a scheduled run right now, or None."""
    if s is None:
        return "Work For Me is not connected"
    now_mono = time.monotonic() if now_mono is None else now_mono
    if s.turn_busy() or (s.transcription is not None and not s.transcription.done()):
        return "another task is running"
    if s.status == "Waiting for you" or s.pending:
        return "a question is waiting for you"
    if s.live is not None:
        return "Live mode is on"
    if s.frames_held is not None:
        return "the screen is held"
    if s.state.get("held"):
        return "keys or the mouse button are down"
    # client.state comes on change only: a pointer move, another app or
    # field in front, or `user_input` turning on or off (the app sets it while
    # a key, click or mouse move happened in the last few seconds). Typing
    # keeps it on; the change back to off starts the quiet time.
    if s.state.get("user_input") is True:
        return "you are using the mouse or keyboard"
    idle = DRIVE_IDLE_S if s.mode == "drive" else USER_IDLE_S
    if s.state_t and now_mono - s.state_t < idle:
        return "you are using the mouse or keyboard"
    return None


class Scheduler:
    def __init__(self, hub, store: Schedules, *, now=None, monotonic=None):
        self.hub = hub
        self.store = store
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._mono = monotonic or time.monotonic
        # Due runs that could not start yet (the user is busy), by schedule id:
        # {"item", "since", "retry", "reason"}. In memory only: the stored
        # `next` already points at the following regular run.
        self.waiting: dict[str, dict] = {}
        self.notices: list[str] = []  # missed-run reports waiting for a session
        self.wake = asyncio.Event()

    def poke(self) -> None:
        self.wake.set()

    def soonest(self) -> datetime | None:
        times = [w["retry"] for w in self.waiting.values()]
        if (t := self.store.due_soonest()) is not None:
            times.append(t)
        return min(times) if times else None

    async def run(self) -> None:
        """Tick when something is due, every TICK_S, and soon after the file
        changes (the CLI or the app added a schedule or asked for run-now)."""
        seen = object()
        next_tick = 0.0
        while True:
            stamp = self.store.stamp()
            if stamp != seen or self.wake.is_set() or self._mono() >= next_tick:
                self.wake.clear()
                try:
                    await self.tick()
                except asyncio.CancelledError:
                    raise
                except Exception:  # never take the brain down
                    log.exception("scheduler tick failed")
                seen = self.store.stamp()  # ticks write the file too
                delay = TICK_S
                soonest = self.soonest()
                if soonest is not None:
                    delay = max(0.5, min(TICK_S, (soonest - self._now()).total_seconds()))
                next_tick = self._mono() + delay
            try:
                async with asyncio.timeout(min(POLL_S, max(0.05, next_tick - self._mono()))):
                    await self.wake.wait()
            except TimeoutError:
                pass

    async def tick(self) -> list[dict]:
        """One pass: returns what happened, for tests and logs."""
        now = self._now()
        events: list[dict] = []
        try:
            if not self.store.enabled():
                self.waiting.clear()
                self.notices.clear()
                return events
            due, missed = self.store.take_due(now)
            current = {it["id"]: it for it in self.store.state()["items"]}
        except StoreError as exc:
            log.warning("schedules unreadable: %s", exc)
            return events
        s = pick_session(self.hub.sessions)
        for it in missed:
            n = it["count"]
            self.notices.append(
                f"Missed: “{it['task'][:120]}” ({n} scheduled run{'s' if n != 1 else ''}) while the Mac was asleep "
                "or Work For Me was closed. It was not run late."
            )
            events.append({"id": it["id"], "outcome": "missed", "count": n})
        del self.notices[:-MAX_NOTICES]
        if s is not None and self.notices and busy_reason(s, self._mono()) is None:
            for text in self.notices:
                await s.emit("say", text=text)
            self.notices.clear()
        # A waiting run whose schedule was removed, or paused (unless the user
        # asked to run it now), is dropped.
        for sid, w in list(self.waiting.items()):
            it = current.get(sid)
            if it is None or (it["paused"] and w["item"].get("why") != "run now"):
                del self.waiting[sid]
        # A new due run of a schedule that is still waiting replaces it and
        # keeps waiting from the first one's time: one run, never a pile-up.
        runs = [(it, self.waiting.pop(it["id"])["since"] if it["id"] in self.waiting else now) for it in due]
        runs += [(w["item"], w["since"]) for w in list(self.waiting.values()) if w["retry"] <= now]
        for it, since in runs:
            events.append(await self._run(it, s, now, since))
        return events

    async def _run(self, it: dict, s, now: datetime, since: datetime) -> dict:
        sid = it["id"]
        reason = busy_reason(s, self._mono())
        if reason is not None:
            if (now - since).total_seconds() >= MAX_DEFER_S:
                self.waiting.pop(sid, None)
                self.store.record(sid, "missed", f"not run: {reason} for {MAX_DEFER_S // 60} minutes", now)
                return {"id": sid, "outcome": "missed", "reason": reason}
            first = sid not in self.waiting
            self.waiting[sid] = {
                "item": it,
                "since": since,
                "retry": now + timedelta(seconds=DEFER_S),
                "reason": reason,
            }
            if first:
                self.store.record(sid, "waiting", f"waiting: {reason}", now)
            return {"id": sid, "outcome": "waiting", "reason": reason}
        self.waiting.pop(sid, None)
        task = it["task"]
        try:
            await s.emit("say", text=f"Scheduled: {task}")
            started = await s.start(task, user=True)
        except Exception as exc:  # MissingKey, DryRunOnly, a refused routine...
            self.store.record(sid, "failed", str(exc)[:200] or type(exc).__name__, now)
            return {"id": sid, "outcome": "failed", "reason": str(exc)}
        task_id = started.get("task_id") if isinstance(started, dict) else None
        self.store.record(sid, "started", f"task {task_id}" if task_id is not None else "", now)
        job = getattr(s, "job", None)
        if isinstance(job, asyncio.Task) and task_id is not None:
            job.add_done_callback(lambda _j: self._finished(s, sid, task_id))
        return {"id": sid, "outcome": "started", "task_id": task_id}

    def _finished(self, s, sid: str, task_id: int) -> None:
        try:
            state = s.describe(s.tasks.get(task_id))["state"]
        except Exception:
            state = "ended"
        self.store.record(sid, state, f"task {task_id}", self._now())
