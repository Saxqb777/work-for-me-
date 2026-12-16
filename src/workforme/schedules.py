"""Scheduled tasks: "every weekday at 9, clear my inbox", "in 20 minutes, ...".

Off by default. The user turns the feature on (`workforme schedules enable`,
or the app's Settings), then each schedule starts an ordinary task in the
connected app session when it is due (server/scheduler.py). The safety gate,
confirmations and the session's mode apply exactly as for a typed request: a
scheduled run that needs an OK asks and waits, and is never confirmed by
itself.

A schedule is a strict spec parsed from the user's phrase, never free text
the brain re-reads later:

    {"type": "once",     "at": "2026-12-17T09:00", "tz": "Europe/Paris"}
    {"type": "weekly",   "time": "09:00", "days": [0, 1, 2, 3, 4], "tz": ...}
    {"type": "interval", "minutes": 30, "start": "2026-12-16T10:00:00+00:00"}

Wall-clock times are kept with the Mac's IANA time zone, so "every day at 9"
stays 9:00 across daylight saving time. A time that does not exist on a
spring-forward day (2:30 when clocks jump from 2:00 to 3:00) runs at the
matching time after the jump (3:30); a time that happens twice on a
fall-back day runs once, at the first.

Runs missed while the Mac slept or the app was closed are counted and
reported, never replayed in bulk: a run that is more than MISSED_GRACE_S
late is skipped, and the next one is planned from now.
"""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .jsonstore import JsonStore, StoreError

FILE_NAME = "schedules.json"
MAX_SCHEDULES = 20
MAX_TASK_CHARS = 500
MIN_INTERVAL_MIN = 10
MAX_INTERVAL_MIN = 7 * 24 * 60
MAX_DELAY_MIN = 366 * 24 * 60
MISSED_GRACE_S = 10 * 60  # a run this late or later is missed, not run
HISTORY_KEPT = 10
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class ScheduleError(StoreError):
    """A phrase or schedule the store refuses; the message is for the user."""


# ------------------------------------------------------------------ zone
def local_zone_name() -> str | None:
    """The Mac's IANA zone name ("Europe/Paris"), or None when it cannot be
    told (then times use the current UTC offset, without DST changes)."""
    tz = os.environ.get("TZ", "").lstrip(":")
    if tz and _zone(tz) is not None:
        return tz
    try:
        target = os.path.realpath("/etc/localtime")
    except OSError:
        return None
    marker = "zoneinfo/"
    if marker in target:
        name = target.split(marker, 1)[1]
        if _zone(name) is not None:
            return name
    return None


def _zone(name: str | None):
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


def zone_for(name: str | None):
    """tzinfo for a stored zone name; the current local offset when unknown."""
    return _zone(name) or datetime.now().astimezone().tzinfo or timezone.utc


def _wall(d: date, hh: int, mm: int, tz) -> datetime:
    """The instant `d hh:mm` names in `tz`, as UTC. Nonexistent times (a
    spring-forward gap) move forward by the gap; ambiguous ones (fall back)
    are the first of the two."""
    naive = datetime(d.year, d.month, d.day, hh, mm)
    local = naive.replace(tzinfo=tz, fold=0)
    utc = local.astimezone(timezone.utc)
    back = utc.astimezone(tz)
    if (back.replace(tzinfo=None) - naive) != timedelta(0) and back.replace(tzinfo=None) < naive:
        # fold=0 in a gap can map backwards on some zones: take the later side.
        utc = naive.replace(tzinfo=tz, fold=1).astimezone(timezone.utc)
    return utc


# ------------------------------------------------------------------ parse
_TIME = re.compile(
    r"(?P<noon>noon|midday)|(?P<midnight>midnight)"
    r"|(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?\s*(?P<ampm>a\.?m\.?|p\.?m\.?)?(?:\s*o'?clock)?",
    re.I,
)
_DAY_WORDS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5, "sunday": 6, "sun": 6,
}  # fmt: skip
_DAY = "|".join(sorted(_DAY_WORDS, key=len, reverse=True))
_DAYS_LIST = rf"(?:{_DAY})s?(?:\s*(?:,|and|&)\s*(?:{_DAY})s?)*"
_TIME_ONLY = r"(?P<time>noon|midday|midnight|\d{1,2}(?:[:.]\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?(?:\s*o'?clock)?)"
_AT_TIME = r"(?:at\s+)?" + _TIME_ONLY
_UNIT = r"(?P<unit>minutes?|mins?|hours?|hrs?)"
_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10,
                 "fifteen": 15, "twenty": 20, "thirty": 30, "forty-five": 45, "half an": 0.5, "half a": 0.5}  # fmt: skip
_NUM = r"(?P<n>\d{1,4}|half an|half a|an|a|one|two|three|four|five|six|ten|fifteen|twenty|thirty|forty-five)"

# Each pattern is the schedule part; the task is what is left (before or after).
_PATTERNS = [
    ("weekly", re.compile(rf"(?:every|each)\s+(?P<which>day|weekday|weekend)s?\s+{_AT_TIME}", re.I)),
    ("weekly", re.compile(rf"(?P<which>daily|weekdays|weekends)\s+{_AT_TIME}", re.I)),
    ("weekly", re.compile(rf"(?:every|each)\s+(?P<days>{_DAYS_LIST})\s+{_AT_TIME}", re.I)),
    ("weekly", re.compile(r"(?:every|each)\s+(?P<which>day|weekday|weekend|morning)\b(?!\s+at)", re.I)),
    ("interval", re.compile(rf"every\s+(?:{_NUM}\s+)?{_UNIT}", re.I)),
    ("interval", re.compile(r"(?P<which>hourly)", re.I)),
    ("delay", re.compile(rf"in\s+{_NUM}\s+{_UNIT}", re.I)),
    ("once", re.compile(rf"on\s+(?P<oneday>{_DAY})\s+{_AT_TIME}", re.I)),
    (
        "once",
        re.compile(
            rf"(?:(?P<day>today|tonight|tomorrow)\s+)?at\s+{_TIME_ONLY}(?:\s+(?P<day2>today|tonight|tomorrow))?", re.I
        ),
    ),
    ("once", re.compile(r"(?P<day>tomorrow)\s+(?:morning)", re.I)),
]
_JOIN = re.compile(r"^[\s,;:.-]*(?:then\s+|to\s+)?|[\s,;:.-]+$", re.I)


@dataclass(frozen=True)
class Parsed:
    task: str
    spec: dict[str, Any]


def _parse_time(text: str) -> tuple[int, int]:
    m = _TIME.fullmatch(text.strip())
    if not m:
        raise ScheduleError(f"I could not read the time {text!r}; say it like 9am, 14:30 or noon")
    if m["noon"]:
        return 12, 0
    if m["midnight"]:
        return 0, 0
    h, mm = int(m["h"]), int(m["m"] or 0)
    ampm = (m["ampm"] or "").replace(".", "").lower()
    if mm > 59:
        raise ScheduleError(f"{text!r} is not a time")
    if ampm:
        if not 1 <= h <= 12:
            raise ScheduleError(f"{text!r} is not a time")
        h = (h % 12) + (12 if ampm == "pm" else 0)
    else:
        if h > 23:
            raise ScheduleError(f"{text!r} is not a time")
        if 1 <= h <= 7 and m["m"] is None:
            # "at 5" could be morning or evening: never guess.
            raise ScheduleError(f"Say {h}am or {h}pm")
    return h, mm


def _number(word: str | None) -> float:
    if word is None:
        return 1
    word = word.lower()
    return float(word) if word.isdigit() else _NUMBER_WORDS[word]


def _minutes(n: str | None, unit: str) -> float:
    return _number(n) * (60 if unit.lower().startswith("h") else 1)


def _days(text: str) -> list[int]:
    found = []
    for w in re.findall(_DAY, text, re.I):
        d = _DAY_WORDS[w.lower()]
        if d not in found:
            found.append(d)
    return sorted(found)


def _clean_task(task: str) -> str:
    task = _JOIN.sub("", task.strip())
    return " ".join(task.split())


def check_task(task: str) -> str:
    if not isinstance(task, str) or not task.strip():
        raise ScheduleError("say what to do, like: every weekday at 9, clear my inbox")
    task = " ".join(task.split())
    if len(task) > MAX_TASK_CHARS or not task.isprintable():
        raise ScheduleError(f"a scheduled task is one line of plain text, at most {MAX_TASK_CHARS} characters")
    return task


def parse(phrase: str, now: datetime | None = None, tz_name: str | None = None) -> Parsed:
    """The task and schedule spec in `phrase`. `now` (aware) is when it was said."""
    if not isinstance(phrase, str) or not phrase.strip():
        raise ScheduleError("say when and what, like: every weekday at 9, clear my inbox")
    text = " ".join(phrase.split())
    if len(text) > MAX_TASK_CHARS + 80 or not text.isprintable():
        raise ScheduleError("a schedule is one line of plain text")
    now = now or datetime.now(timezone.utc)
    tz_name = tz_name if tz_name is not None else local_zone_name()
    tz = zone_for(tz_name)
    for kind, rx in _PATTERNS:
        for m in rx.finditer(text):
            # The schedule must be at the start or the end of the phrase.
            before, after = text[: m.start()], text[m.end() :]
            if before.strip(" ,;:") and after.strip(" ,;:.!"):
                # Only "remind me every 2 hours to drink water" may wrap the
                # schedule; anything else in the middle is part of the task.
                if not re.fullmatch(r"\s*(?:please\s+)?remind\s+me\s*", before, re.I):
                    continue
                task = _clean_task("remind me " + _JOIN.sub("", after.strip()).removeprefix("to ").strip())
                task = "remind me to " + task.removeprefix("remind me ").strip()
            else:
                task = _clean_task(after if not before.strip(" ,;:") else before)
            if not task:
                # The whole phrase is a time: never read part of it as the task.
                raise ScheduleError("say what to do too, like: every weekday at 9, clear my inbox")
            spec = _spec(kind, m, now, tz, tz_name)
            return Parsed(check_task(task), spec)
    raise ScheduleError(
        "I could not tell when. Try: every weekday at 9, ... / every day at 8:30am, ... / "
        "every monday at 10, ... / every 2 hours, ... / in 20 minutes, ... / tomorrow at 9am, ..."
    )


def _spec(kind: str, m: re.Match, now: datetime, tz, tz_name: str | None) -> dict[str, Any]:
    g = m.groupdict()
    if kind == "weekly":
        which = (g.get("which") or "").lower()
        days = {
            "day": list(range(7)), "daily": list(range(7)), "morning": list(range(7)),
            "weekday": [0, 1, 2, 3, 4], "weekdays": [0, 1, 2, 3, 4],
            "weekend": [5, 6], "weekends": [5, 6],
        }.get(which) or _days(g.get("days") or "")  # fmt: skip
        if not days:
            raise ScheduleError("which days?")
        if g.get("time") is None:
            if which == "morning":
                hh, mm = 9, 0
            else:
                raise ScheduleError("say a time too, like: every day at 9am")
        else:
            hh, mm = _parse_time(g["time"])
        return {"type": "weekly", "time": f"{hh:02d}:{mm:02d}", "days": days, "tz": tz_name}
    if kind == "interval":
        if (g.get("which") or "").lower() == "hourly":
            minutes = 60.0
        else:
            minutes = _minutes(g.get("n"), g["unit"])
        if minutes < MIN_INTERVAL_MIN:
            raise ScheduleError(f"the shortest repeat is every {MIN_INTERVAL_MIN} minutes")
        if minutes > MAX_INTERVAL_MIN:
            raise ScheduleError("the longest repeat is once a week: say a day and time instead")
        if minutes != int(minutes):
            raise ScheduleError("say a whole number of minutes")
        start = now.astimezone(timezone.utc).replace(second=0, microsecond=0)
        return {"type": "interval", "minutes": int(minutes), "start": start.isoformat()}
    if kind == "delay":
        minutes = _minutes(g.get("n"), g["unit"])
        if not 1 <= minutes <= MAX_DELAY_MIN:
            raise ScheduleError("say a delay between 1 minute and a year")
        at = (now + timedelta(minutes=minutes)).astimezone(tz)
        return {"type": "once", "at": at.strftime("%Y-%m-%dT%H:%M"), "tz": tz_name}
    # once
    local_now = now.astimezone(tz)
    day_word = (g.get("day") or g.get("day2") or "").lower()
    if g.get("oneday"):
        target = _DAY_WORDS[g["oneday"].lower()]
        d = local_now.date() + timedelta(days=(target - local_now.weekday()) % 7)
        hh, mm = _parse_time(g["time"])
        if _wall(d, hh, mm, tz) <= now:
            d += timedelta(days=7)
    else:
        hh, mm = (9, 0) if g.get("time") is None else _parse_time(g["time"])
        if day_word == "tonight" and hh < 12:
            hh += 12
        d = local_now.date() + timedelta(days=1 if day_word == "tomorrow" else 0)
        if _wall(d, hh, mm, tz) <= now:
            if day_word in ("today", "tonight"):
                raise ScheduleError("that time has already passed today")
            if not day_word:
                d += timedelta(days=1)  # "at 9am" said at 10am: tomorrow
            else:
                raise ScheduleError("that time has already passed")
    return {"type": "once", "at": f"{d.isoformat()}T{hh:02d}:{mm:02d}", "tz": tz_name}


# ------------------------------------------------------------------ math
def check_spec(spec: Any) -> dict[str, Any]:
    """The spec as stored, validated; ScheduleError when malformed."""
    if not isinstance(spec, dict):
        raise ScheduleError("invalid schedule")
    kind = spec.get("type")
    tz = spec.get("tz")
    if tz is not None and (not isinstance(tz, str) or _zone(tz) is None):
        raise ScheduleError("invalid time zone")
    if kind == "once":
        at = spec.get("at")
        if not isinstance(at, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", at):
            raise ScheduleError("invalid time")
        try:
            datetime.fromisoformat(at)
        except ValueError:
            raise ScheduleError("invalid time") from None
        return {"type": "once", "at": at, "tz": tz}
    if kind == "weekly":
        t, days = spec.get("time"), spec.get("days")
        if not isinstance(t, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t):
            raise ScheduleError("invalid time")
        if (
            not isinstance(days, list)
            or not days
            or not all(type(d) is int and 0 <= d <= 6 for d in days)
            or len(set(days)) != len(days)
        ):
            raise ScheduleError("invalid days")
        return {"type": "weekly", "time": t, "days": sorted(days), "tz": tz}
    if kind == "interval":
        minutes, start = spec.get("minutes"), spec.get("start")
        if type(minutes) is not int or not MIN_INTERVAL_MIN <= minutes <= MAX_INTERVAL_MIN:
            raise ScheduleError("invalid interval")
        try:
            s = datetime.fromisoformat(start)
        except (TypeError, ValueError):
            raise ScheduleError("invalid start") from None
        if s.tzinfo is None:
            raise ScheduleError("invalid start")
        return {"type": "interval", "minutes": minutes, "start": s.astimezone(timezone.utc).isoformat()}
    raise ScheduleError("invalid schedule type")


def next_run(spec: dict[str, Any], after: datetime) -> datetime | None:
    """The first run strictly after `after` (aware), in UTC; None when a
    one-time schedule is already past."""
    after = after.astimezone(timezone.utc)
    kind = spec["type"]
    tz = zone_for(spec.get("tz"))
    if kind == "once":
        d = datetime.fromisoformat(spec["at"])
        when = _wall(d.date(), d.hour, d.minute, tz)
        return when if when > after else None
    if kind == "interval":
        start = datetime.fromisoformat(spec["start"]).astimezone(timezone.utc)
        step = timedelta(minutes=spec["minutes"])
        if after < start:
            return start + step
        k = (after - start) // step + 1
        return start + k * step
    hh, mm = (int(x) for x in spec["time"].split(":"))
    d = after.astimezone(tz).date() - timedelta(days=1)
    for _ in range(9):
        if d.weekday() in spec["days"]:
            when = _wall(d, hh, mm, tz)
            if when > after:
                return when
        d += timedelta(days=1)
    return None  # unreachable with at least one day


def count_between(spec: dict[str, Any], start: datetime, end: datetime, cap: int = 1000) -> int:
    """How many runs fall in [start, end) (start itself counts)."""
    n, t = 0, start - timedelta(microseconds=1)
    while n < cap:
        t = next_run(spec, t)
        if t is None or t >= end:
            break
        n += 1
    return n


def describe(spec: dict[str, Any]) -> str:
    """Plain words for the app and the CLI: "Weekdays at 9:00"."""
    kind = spec["type"]
    if kind == "interval":
        m = spec["minutes"]
        if m % 60 == 0:
            h = m // 60
            return "Every hour" if h == 1 else f"Every {h} hours"
        return f"Every {m} minutes"
    if kind == "once":
        d = datetime.fromisoformat(spec["at"])
        return f"Once, {DAY_NAMES[d.weekday()]} {d.day} {d.strftime('%b')} at {d.hour}:{d.minute:02d}"
    days = spec["days"]
    t = spec["time"].lstrip("0") if not spec["time"].startswith("00") else "0" + spec["time"][2:]
    if days == list(range(7)):
        which = "Every day"
    elif days == [0, 1, 2, 3, 4]:
        which = "Weekdays"
    elif days == [5, 6]:
        which = "Weekends"
    else:
        which = "Every " + ", ".join(DAY_NAMES[d] for d in days)
    return f"{which} at {t}"


# ------------------------------------------------------------------ store
def _iso(t: datetime | None) -> str | None:
    # Whole seconds: what the app's ISO 8601 parser reads.
    return None if t is None else t.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _when(s: Any) -> datetime | None:
    if not isinstance(s, str):
        return None
    try:
        t = datetime.fromisoformat(s)
    except ValueError:
        return None
    return t if t.tzinfo is not None else None


class Schedules(JsonStore):
    """data_dir/schedules.json: {"version": 1, "enabled": bool, "items": [...]}."""

    LABEL = "schedules"

    @classmethod
    def in_data_dir(cls, data_dir: str | Path) -> Schedules:
        return cls(Path(data_dir).expanduser() / FILE_NAME)

    # The file can be edited by hand: keep only valid items.
    def _load(self) -> dict[str, Any]:
        raw = self.read_raw()
        items = []
        for it in raw.get("items", []) if isinstance(raw.get("items", []), list) else []:
            if not isinstance(it, dict) or len(items) >= MAX_SCHEDULES:
                continue
            try:
                sid = it["id"]
                if not isinstance(sid, str) or not re.fullmatch(r"[a-z0-9]{4,16}", sid):
                    continue
                items.append(
                    {
                        "id": sid,
                        "task": check_task(it["task"]),
                        "spec": check_spec(it["spec"]),
                        "paused": it.get("paused") is True,
                        "created": _iso(_when(it.get("created"))),
                        "next": _iso(_when(it.get("next"))),
                        "run_now": it.get("run_now") is True,
                        "history": [
                            h
                            for h in it.get("history", [])[-HISTORY_KEPT:]
                            if isinstance(h, dict) and isinstance(h.get("outcome"), str) and _when(h.get("at"))
                        ]
                        if isinstance(it.get("history"), list)
                        else [],
                    }
                )
            except (KeyError, StoreError, TypeError):
                continue
        return {"enabled": raw.get("enabled") is True, "items": items}

    def state(self) -> dict[str, Any]:
        return self._load()

    def enabled(self) -> bool:
        try:
            return self._load()["enabled"]
        except StoreError:
            return False

    def _save(self, data: dict[str, Any]) -> None:
        if not data["items"] and not data["enabled"]:
            self.unlink()
        else:
            self.write_raw(data)

    def set_enabled(self, on: bool, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        with self.locked():
            data = self._load()
            if on and not data["enabled"]:
                # Turning it on plans from now: nothing from the off time is
                # "missed" or run.
                for it in data["items"]:
                    it["next"] = _iso(next_run(it["spec"], now))
            data["enabled"] = bool(on)
            self._save(data)

    def add(self, phrase: str, now: datetime | None = None, tz_name: str | None = None) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        parsed = parse(phrase, now, tz_name)
        return self.add_spec(parsed.task, parsed.spec, now)

    def add_spec(self, task: str, spec: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        task, spec = check_task(task), check_spec(spec)
        nxt = next_run(spec, now)
        if nxt is None:
            raise ScheduleError("that time has already passed")
        with self.locked():
            data = self._load()
            if len(data["items"]) >= MAX_SCHEDULES:
                raise ScheduleError(f"at most {MAX_SCHEDULES} schedules; remove one first")
            if any(it["task"] == task and it["spec"] == spec for it in data["items"]):
                raise ScheduleError("that schedule already exists")
            ids = {it["id"] for it in data["items"]}
            sid = secrets.token_hex(3)
            while sid in ids:
                sid = secrets.token_hex(3)
            item = {
                "id": sid, "task": task, "spec": spec, "paused": False, "created": _iso(now),
                "next": _iso(nxt), "run_now": False, "history": [],
            }  # fmt: skip
            data["items"].append(item)
            self._save(data)
        return item

    def _change(self, sid: str, fn) -> dict[str, Any]:
        with self.locked():
            data = self._load()
            for it in data["items"]:
                if it["id"] == sid:
                    out = fn(data, it)
                    self._save(data)
                    return out if out is not None else it
        raise ScheduleError(f"no schedule {sid!r}")

    def remove(self, sid: str) -> dict[str, Any]:
        def drop(data, it):
            data["items"].remove(it)
            return it

        return self._change(sid, drop)

    def pause(self, sid: str, paused: bool = True, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)

        def set_paused(data, it):
            it["paused"] = paused
            if not paused:
                it["next"] = _iso(next_run(it["spec"], now))

        return self._change(sid, set_paused)

    def request_run(self, sid: str) -> dict[str, Any]:
        def flag(data, it):
            it["run_now"] = True

        return self._change(sid, flag)

    def clear(self) -> None:
        with self.locked():
            self.unlink()

    # ------------------------------------------------------------ the brain
    def take_due(self, now: datetime) -> tuple[list[dict], list[dict]]:
        """(items to run now, items whose runs were missed) and advance them.

        Called by the brain's scheduler only while the feature is on. A run
        requested with run-now counts as due even when paused. A due run more
        than MISSED_GRACE_S late is missed: counted, recorded, never run.
        `run` items are returned before they start; the caller records the
        outcome with record()."""
        due, missed = [], []
        with self.locked():
            data = self._load()
            if not data["enabled"]:
                return [], []
            changed = False
            for it in data["items"]:
                nxt = _when(it["next"])
                if it.pop("run_now", False):
                    it["run_now"] = False
                    due.append({**it, "why": "run now"})
                    changed = True
                    continue
                if it["paused"]:
                    continue
                if nxt is None:
                    if it["spec"]["type"] != "once":
                        it["next"] = _iso(next_run(it["spec"], now))
                        changed = True
                    continue
                if nxt > now:
                    continue
                late = (now - nxt).total_seconds()
                if late > MISSED_GRACE_S:
                    n = count_between(it["spec"], nxt, now - timedelta(seconds=MISSED_GRACE_S)) or 1
                    _history(
                        it,
                        now,
                        "missed",
                        f"{n} run{'s' if n != 1 else ''} missed while the Mac was asleep or Work For Me was closed",
                    )
                    missed.append({**it, "count": n})
                else:
                    due.append({**it, "why": "due"})
                it["next"] = _iso(next_run(it["spec"], now))
                changed = True
            if changed:
                self._save(data)
        return due, missed

    def record(self, sid: str, outcome: str, detail: str = "", now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        try:
            self._change(sid, lambda data, it: _history(it, now, outcome, detail) or None)
        except ScheduleError:
            pass  # removed meanwhile

    def due_soonest(self) -> datetime | None:
        try:
            data = self._load()
        except StoreError:
            return None
        if not data["enabled"]:
            return None
        if any(it["run_now"] for it in data["items"]):
            return datetime.now(timezone.utc)
        times = [t for it in data["items"] if not it["paused"] and (t := _when(it["next"])) is not None]
        return min(times) if times else None


def _history(it: dict, now: datetime, outcome: str, detail: str) -> None:
    it.setdefault("history", []).append({"at": _iso(now), "outcome": outcome, "detail": detail[:300]})
    del it["history"][:-HISTORY_KEPT]


def public(it: dict[str, Any]) -> dict[str, Any]:
    """One schedule as `schedules --json` shows it (the app reads this)."""
    last = it["history"][-1] if it.get("history") else None
    return {
        "id": it["id"],
        "task": it["task"],
        "when": describe(it["spec"]),
        "spec": it["spec"],
        "paused": it["paused"],
        "next": None if it["paused"] else it["next"],
        "last": last,
        "history": it.get("history", []),
    }
