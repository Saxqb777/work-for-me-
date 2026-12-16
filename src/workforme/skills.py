"""Skill packs: short built-in notes about one app, for the planner.

A pack holds a few lines about an app the user works in (Gmail, Slack,
Excel, Figma, VS Code, Finder ...): its real keyboard shortcuts and the app
actions (actions.py) that do a job there. It reaches the model only while
that app is the session's target app or the app in front, the same rule as
the user's per-app notes (app_notes.py), and never for any other app. A web
app's pack (Gmail, Google Sheets) applies only while a browser is that app
and the task names the web app.

The packs ship with Work For Me (package data, skill_packs/*.json). The user
can turn each one off (`workforme skills disable gmail`, Settings); the
choice is kept in one owner-only JSON file in the data folder
(~/.workforme/skills.json). Packs never change the safety rules: the prompt
says so, and the gate, confirmations and modes do not read them at all.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import actions as app_actions
from .app_notes import AppNotesError, _lock_windows, _while_shared, app_key, fcntl, msvcrt

FILE_NAME = "skills.json"
PACK_DIR = Path(__file__).with_name("skill_packs")
MAX_PACKS_PER_TURN = 2
MAX_LINES = 8
MAX_CHARS = 240
BROWSERS = ("safari", "google chrome", "chrome", "firefox", "microsoft edge", "brave browser", "arc")


class SkillsError(ValueError):
    """An unknown pack id, or a state file the store will not overwrite."""


@dataclass(frozen=True)
class Pack:
    id: str
    name: str
    apps: tuple[str, ...]  # app names as the client reports them (app_key match)
    web: tuple[str, ...]  # words in the task that name the web app (in a browser)
    lines: tuple[str, ...]
    action_lines: tuple[str, ...]  # only when the client runs app actions

    def matches(self, app: str | None, task: str) -> bool:
        if not app or not app_key(app):
            return False
        key = app_key(app)
        if key in {app_key(a) for a in self.apps}:
            return True
        if self.web and key in BROWSERS:
            words = task.lower()
            return any(re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", words) for w in self.web)
        return False

    def text(self, actions: bool) -> list[str]:
        return list(self.lines) + (list(self.action_lines) if actions else [])


def _line(line: object) -> str:
    if not isinstance(line, str) or not line.strip() or not line.strip().isprintable() or len(line) > MAX_CHARS:
        raise SkillsError(f"a pack line is one printable line of at most {MAX_CHARS} characters: {line!r}")
    return line.strip()


def _pack(raw: dict) -> Pack:
    pid = raw.get("id")
    if not isinstance(pid, str) or not re.fullmatch(r"[a-z0-9_-]{1,32}", pid):
        raise SkillsError(f"bad pack id {pid!r}")
    lines = tuple(_line(x) for x in raw.get("lines", []))
    action_lines = tuple(_line(x) for x in raw.get("action_lines", []))
    if not lines or len(lines) + len(action_lines) > MAX_LINES:
        raise SkillsError(f"pack {pid} needs 1-{MAX_LINES} lines")
    for line in action_lines:
        for name in re.findall(r"\baction ([a-z]+(?:\.[a-z_]+)+)", line):
            if app_actions.spec(name) is None:
                raise SkillsError(f"pack {pid} names an unknown action {name}")
    return Pack(
        pid,
        str(raw.get("name") or pid),
        tuple(str(a) for a in raw.get("apps", [])),
        tuple(str(w).lower() for w in raw.get("web", [])),
        lines,
        action_lines,
    )


@lru_cache(maxsize=1)
def builtin() -> tuple[Pack, ...]:
    """Every pack that ships with Work For Me, by id."""
    packs = [_pack(json.loads(p.read_text(encoding="utf-8"))) for p in sorted(PACK_DIR.glob("*.json"))]
    ids = [p.id for p in packs]
    if len(ids) != len(set(ids)):
        raise SkillsError("two skill packs share an id")
    return tuple(packs)


def pack(pid: str) -> Pack | None:
    return next((p for p in builtin() if p.id == pid), None)


class SkillPacks:
    """Which packs are on (all, unless the user turned some off), and the
    packs for the app in use."""

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()

    @classmethod
    def in_data_dir(cls, data_dir: str | Path) -> SkillPacks:
        return cls(Path(data_dir).expanduser() / FILE_NAME)

    def disabled(self) -> set[str]:
        """The ids the user turned off; raises SkillsError when the file is unreadable."""
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return set()
        except (OSError, ValueError) as exc:
            raise SkillsError(f"cannot read {self.path}: {exc}") from exc
        if not isinstance(raw, dict) or raw.get("version", 1) != 1 or not isinstance(raw.get("disabled", []), list):
            raise SkillsError(f"cannot read {self.path}: not a skills file")
        return {d for d in raw.get("disabled", []) if isinstance(d, str)}

    def listing(self) -> list[dict]:
        off = self.disabled()
        return [
            {"id": p.id, "name": p.name, "apps": list(p.apps), "web": bool(p.web), "enabled": p.id not in off}
            for p in builtin()
        ]

    def matching(self, app: str | None, task: str = "") -> list[Pack]:
        """The packs that are on and apply to `app` (and, for a web app, the
        task), at most MAX_PACKS_PER_TURN. Never raises: an unreadable state
        file means no packs, like broken per-app notes."""
        try:
            off = self.disabled()
        except SkillsError:
            return []
        found = [p for p in builtin() if p.id not in off and p.matches(app, task or "")]
        # A web app's pack (Gmail) before the browser's own (Safari).
        return sorted(found, key=lambda p: not (p.web and app_key(app or "") in BROWSERS))[:MAX_PACKS_PER_TURN]

    def for_app(self, app: str | None, task: str = "", actions: bool = False) -> list[tuple[str, list[str]]]:
        """[(pack name, lines)] for the prompt; action lines only when the
        client runs app actions."""
        return [(p.name, p.text(actions)) for p in self.matching(app, task)]

    # ----------------------------------------------------------------- write
    @contextmanager
    def _locked(self):
        """One writer at a time, like the per-app notes (app_notes.py)."""
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.path.with_name(self.path.name + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            elif msvcrt is not None:
                try:
                    _lock_windows(fd)
                except AppNotesError as exc:
                    raise SkillsError("another program kept the skills file locked; try again") from exc
                try:
                    yield
                finally:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                yield
        finally:
            os.close(fd)

    def _write(self, disabled: set[str]) -> None:
        if not disabled:
            try:
                _while_shared(self.path.unlink)
            except FileNotFoundError:
                pass
            return
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, "disabled": sorted(disabled)}, fh, indent=2)
            _while_shared(lambda: os.replace(tmp, self.path))
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def set_enabled(self, pid: str, enabled: bool) -> None:
        if pack(pid) is None:
            known = ", ".join(p.id for p in builtin())
            raise SkillsError(f"no skill pack {pid!r} (packs: {known})")
        with self._locked():
            off = self.disabled()
            (off.discard if enabled else off.add)(pid)
            # Ids of packs that no longer ship are dropped on the next write.
            self._write({d for d in off if pack(d) is not None})
