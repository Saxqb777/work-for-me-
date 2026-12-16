"""App actions: one line runs a fixed job in a Mac app.

    action mail.compose to="ana@example.com" subject="Notes" body="Hi Ana"
    action music.pause
    action calendar.new_event title="Dentist" start="2027-01-05 09:30" minutes=45

The model picks an action from the catalog below and fills its typed
parameters. It never writes script source: the Work For Me app runs its own
fixed implementation of each action (AppleScript handlers that get the values
as arguments, NSWorkspace, `shortcuts run`), so a value can never become code.
Only clients that advertise the `actions` capability in session.create get
these lines, and only on macOS.

Every value is checked here, in the brain, and again in the client
(app/Sources/WorkForMeClient/AppActions.swift). Nothing in the catalog sends,
deletes or pays: Mail and Teams get drafts, the user sends them. A Shortcut
is a program the gate cannot read, so it asks first unless the user listed
its exact name in `allowed_shortcuts`; joining a meeting asks first too.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

# Gate classes. "allow": no risk check (media keys, volume: nothing kept,
# nothing sent). "check": the usual risk check, like `open`. "confirm":
# always asks the user.
ALLOW, CHECK, CONFIRM = "allow", "check", "confirm"

MAX_TEXT = 200
MAX_BODY = 2_000
MAX_URL = 2_000
MAX_PATH = 400
MAX_ADDRESSES = 20
MAX_LINE = 6_000  # a whole action line, before parsing

BROWSERS = ("safari", "chrome", "firefox", "edge", "brave", "arc")


@dataclass(frozen=True)
class Param:
    name: str
    # text: one printable line. body: printable lines (\n allowed).
    # emails: comma-separated addresses. url: http or https. choice: one of
    # `choices`. int: lo..hi. datetime: "YYYY-MM-DD HH:MM" (local time).
    # path: a file or folder under the home folder, written ~/...
    # digits: a meeting number (spaces and dashes dropped).
    kind: str
    required: bool = False
    max_len: int = MAX_TEXT
    choices: tuple[str, ...] = ()
    lo: int = 0
    hi: int = 0
    # Free text that can carry words (subject, body, title): the gate runs its
    # deny rules on it like on typed text.
    words: bool = False


@dataclass(frozen=True)
class ActionSpec:
    name: str
    app: str  # shown to the user and the model
    summary: str  # one short line for the prompt
    params: tuple[Param, ...] = ()
    gate: str = CHECK
    reason: str = ""  # why it always asks (gate "confirm")

    def param(self, name: str) -> Param | None:
        return next((p for p in self.params if p.name == name), None)


def _text(name: str, required: bool = False, max_len: int = MAX_TEXT) -> Param:
    return Param(name, "text", required, max_len, words=True)


def _body(name: str, max_len: int = MAX_BODY) -> Param:
    return Param(name, "body", False, max_len, words=True)


CATALOG: tuple[ActionSpec, ...] = (
    ActionSpec(
        "url.open",
        "Browser",
        "open a web page, in the default browser or the one named",
        (Param("url", "url", True, MAX_URL), Param("browser", "choice", choices=BROWSERS)),
    ),
    ActionSpec(
        "mail.compose",
        "Mail",
        "a new Mail draft; never sent, the user sends it",
        (
            Param("to", "emails"),
            Param("cc", "emails"),
            Param("bcc", "emails"),
            _text("subject"),
            _body("body"),
        ),
    ),
    ActionSpec("music.play", "Music", "play or resume Music", gate=ALLOW),
    ActionSpec("music.pause", "Music", "pause Music", gate=ALLOW),
    ActionSpec("music.next", "Music", "next track in Music", gate=ALLOW),
    ActionSpec("music.previous", "Music", "previous track in Music", gate=ALLOW),
    ActionSpec(
        "music.play_song",
        "Music",
        "play the first song in the Music library whose name contains the query",
        (_text("query", True, 100),),
        gate=ALLOW,
    ),
    ActionSpec("spotify.play", "Spotify", "play or resume Spotify", gate=ALLOW),
    ActionSpec("spotify.pause", "Spotify", "pause Spotify", gate=ALLOW),
    ActionSpec("spotify.next", "Spotify", "next track in Spotify", gate=ALLOW),
    ActionSpec("spotify.previous", "Spotify", "previous track in Spotify", gate=ALLOW),
    ActionSpec(
        "spotify.search",
        "Spotify",
        "show Spotify's search results for the query",
        (_text("query", True, 100),),
        gate=ALLOW,
    ),
    ActionSpec(
        "finder.reveal",
        "Finder",
        "show a file or folder, selected, in Finder",
        (Param("path", "path", True, MAX_PATH),),
        gate=ALLOW,
    ),
    ActionSpec(
        "finder.open_folder",
        "Finder",
        "open a folder in Finder; folders only, never files",
        (Param("path", "path", True, MAX_PATH),),
    ),
    ActionSpec(
        "calendar.new_event",
        "Calendar",
        "add an event to Calendar; no invitees",
        (
            _text("title", True),
            Param("start", "datetime", True),
            Param("minutes", "int", lo=5, hi=1440),
            _text("calendar", max_len=100),
            _text("location"),
            _body("notes"),
        ),
    ),
    ActionSpec(
        "reminders.add",
        "Reminders",
        "add a reminder",
        (_text("title", True), Param("due", "datetime"), _text("list", max_len=100), _body("notes")),
    ),
    ActionSpec("notes.new", "Notes", "create a note", (_text("title", True), _body("body"))),
    ActionSpec(
        "shortcut.run",
        "Shortcuts",
        "run the user's Shortcut with this exact name",
        (Param("name", "text", True, 100),),
        gate=CONFIRM,
        reason="runs a Shortcut",
    ),
    ActionSpec(
        "system.volume",
        "System",
        "set the output volume",
        (Param("level", "int", True, lo=0, hi=100),),
        gate=ALLOW,
    ),
    ActionSpec("system.mute", "System", "mute the sound", gate=ALLOW),
    ActionSpec("system.unmute", "System", "unmute the sound", gate=ALLOW),
    ActionSpec(
        "system.dark_mode",
        "System",
        "turn Dark Mode on, off, or toggle it",
        (Param("mode", "choice", True, choices=("on", "off", "toggle")),),
        gate=ALLOW,
    ),
    ActionSpec(
        "maps.directions",
        "Maps",
        "directions in Maps, from the current location unless from is given",
        (_text("to", True), _text("from")),
    ),
    ActionSpec("slack.open", "Slack", "open Slack"),
    ActionSpec(
        "teams.chat",
        "Microsoft Teams",
        "a Teams chat with the message filled in; never sent, the user sends it",
        (Param("to", "emails", True), _body("message", 1_000)),
    ),
    ActionSpec(
        "zoom.join",
        "zoom.us",
        "join a Zoom meeting by its number",
        (Param("meeting", "digits", True),),
        gate=CONFIRM,
        reason="joins a meeting",
    ),
)

BY_NAME = {a.name: a for a in CATALOG}
NAME_RE = re.compile(r"[a-z]+(?:\.[a-z_]+)+")
_DOTTED = re.compile(r"[A-Za-z]+(?:\.[A-Za-z_]+)+")
_KEY = re.compile(r"([A-Za-z_]+)\s*=\s*")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})+")
_DATETIME = re.compile(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})")


class ActionError(ValueError):
    pass


def spec(name: str) -> ActionSpec | None:
    return BY_NAME.get(name)


def _printable_line(text: str) -> bool:
    return text.isprintable()


def _printable_lines(text: str) -> bool:
    return all(line.isprintable() for line in text.split("\n"))


def _path(value: str) -> str:
    """~/Documents/Report.pdf, Downloads, ~ -> the canonical ~/... form.
    Only under the home folder; no `..`, no hidden files or folders."""
    v = value.strip()
    if v in ("~", "~/"):
        return "~"
    if v.startswith("~/"):
        v = v[2:]
    elif v.startswith("/") or v.startswith("~"):
        raise ActionError("path must be under the home folder, written ~/Folder/Name")
    parts = [p for p in v.split("/") if p != ""]
    if not parts:
        return "~"
    for p in parts:
        if p in (".", ".."):
            raise ActionError("path may not contain . or ..")
        if p.startswith("."):
            raise ActionError("hidden files and folders are not opened")
    return "~/" + "/".join(parts)


def check_value(p: Param, value: str) -> str:
    """The canonical value, or ActionError. Never trims inside a value."""
    if "\x00" in value:
        raise ActionError(f"{p.name} has a NUL character")
    if p.kind == "text":
        v = value.strip()
        if not v:
            raise ActionError(f"{p.name} is empty")
        if len(v) > p.max_len or not _printable_line(v):
            raise ActionError(f"{p.name} must be one line of 1-{p.max_len} printable characters")
        return v
    if p.kind == "body":
        v = value.strip("\n ")
        if not v:
            raise ActionError(f"{p.name} is empty")
        if len(v) > p.max_len or not _printable_lines(v):
            raise ActionError(f"{p.name} must be 1-{p.max_len} printable characters (\\n for new lines)")
        return v
    if p.kind == "emails":
        parts = [a.strip() for a in value.replace(";", ",").split(",") if a.strip()]
        if not parts:
            raise ActionError(f"{p.name} needs an email address")
        if len(parts) > MAX_ADDRESSES:
            raise ActionError(f"{p.name} takes at most {MAX_ADDRESSES} addresses")
        for a in parts:
            if not _EMAIL.fullmatch(a):
                raise ActionError(f"{p.name}: {a!r} is not an email address")
        return ",".join(parts)
    if p.kind == "url":
        v = value.strip()
        if not v or len(v) > p.max_len or not v.isprintable() or any(ch.isspace() for ch in v):
            raise ActionError(f"{p.name} must be one web address without spaces (encode them as %20)")
        try:
            u = urlsplit(v)
        except ValueError as exc:
            raise ActionError(f"{p.name} is not a valid web address") from exc
        if u.scheme.lower() not in ("http", "https") or not u.hostname:
            raise ActionError(f"{p.name} must start with https:// or http://")
        if "@" in u.netloc:
            raise ActionError(f"{p.name} may not carry a user name or password")
        return v
    if p.kind == "choice":
        v = value.strip().lower()
        if v not in p.choices:
            raise ActionError(f"{p.name} must be one of {', '.join(p.choices)}")
        return v
    if p.kind == "int":
        v = value.strip()
        if not re.fullmatch(r"-?\d{1,6}", v) or not p.lo <= int(v) <= p.hi:
            raise ActionError(f"{p.name} must be a whole number {p.lo}-{p.hi}")
        return str(int(v))
    if p.kind == "datetime":
        m = _DATETIME.fullmatch(value.strip())
        if not m:
            raise ActionError(f'{p.name} must be "YYYY-MM-DD HH:MM" (local time, 24-hour)')
        try:
            d = datetime(*(int(g) for g in m.groups()))
        except ValueError as exc:
            raise ActionError(f"{p.name} is not a real date and time") from exc
        if not 2000 <= d.year <= 2100:
            raise ActionError(f"{p.name} year must be 2000-2100")
        return d.strftime("%Y-%m-%d %H:%M")
    if p.kind == "path":
        if len(value) > p.max_len or not _printable_line(value):
            raise ActionError(f"{p.name} must be one line of at most {p.max_len} characters")
        return _path(value)
    if p.kind == "digits":
        v = re.sub(r"[\s-]", "", value)
        if not re.fullmatch(r"\d{9,11}", v):
            raise ActionError(f"{p.name} must be the 9-11 digit meeting number")
        return v
    raise ActionError(f"unknown parameter kind {p.kind!r}")  # pragma: no cover


def _read_value(s: str, i: int) -> tuple[str, int]:
    """A quoted ("..." or '...', backslash escapes as in `type`) or bare
    value starting at s[i]. Returns (value, index after it)."""
    if i >= len(s):
        raise ActionError("missing value")
    q = s[i]
    if q in "\"'":
        out, j = [], i + 1
        while j < len(s):
            ch = s[j]
            if ch == "\\" and j + 1 < len(s):
                nxt = s[j + 1]
                out.append({"n": "\n", "t": "\t", '"': '"', "'": "'", "\\": "\\"}.get(nxt, "\\" + nxt))
                j += 2
                continue
            if ch == q:
                return "".join(out), j + 1
            out.append(ch)
            j += 1
        raise ActionError("unterminated quoted string")
    m = re.match(r"[^\s\"']+", s[i:])
    if not m:
        raise ActionError("missing value")
    return m.group(0), i + m.end()


def parse_params(rest: str) -> dict[str, str]:
    """`key="value" key=bare ...` -> {key: raw value}."""
    out: dict[str, str] = {}
    i = 0
    while True:
        while i < len(rest) and rest[i].isspace():
            i += 1
        if i >= len(rest):
            return out
        m = _KEY.match(rest, i)
        if not m:
            raise ActionError('parameters are written key="value"')
        key = m.group(1).lower()
        if key in out:
            raise ActionError(f"{key} is given twice")
        value, i = _read_value(rest, m.end())
        if i < len(rest) and not rest[i].isspace():
            raise ActionError(f"put a space after {key}=...")
        out[key] = value


def _signature(a: ActionSpec) -> str:
    def one(p: Param) -> str:
        if p.kind == "choice":
            v = "|".join(p.choices)
        elif p.kind == "int":
            v = f"{p.lo}-{p.hi}"
        else:
            v = '"..."'
        return f"{p.name}={v}" if p.required else f"[{p.name}={v}]"

    return " ".join([a.name, *map(one, a.params)])


def parse(rest: str) -> tuple[ActionSpec, dict[str, str]]:
    """`mail.compose to="..." subject="..."` -> (spec, canonical params).
    ActionError with a reason the model can act on."""
    if len(rest) > MAX_LINE:
        raise ActionError(f"action line longer than {MAX_LINE} characters")
    m = _DOTTED.match(rest)
    if not m:
        raise ActionError("action needs a name: action mail.compose ...")
    name = m.group(0).lower()
    a = BY_NAME.get(name)
    if a is None:
        raise ActionError(f"unknown action {name!r}")
    tail = rest[m.end() :]
    if tail and not tail[0].isspace():
        raise ActionError(f"unknown action {rest.split()[0]!r}")
    given = parse_params(tail)
    params: dict[str, str] = {}
    for key, value in given.items():
        p = a.param(key)
        if p is None:
            known = ", ".join(q.name for q in a.params) or "none"
            raise ActionError(f"{name} has no parameter {key!r} (parameters: {known})")
        params[key] = check_value(p, value)
    missing = [p.name for p in a.params if p.required and p.name not in params]
    if missing:
        raise ActionError(f"{name} needs {', '.join(missing)}: action {_signature(a)}")
    # Spec order, so the same action always reads the same.
    return a, {p.name: params[p.name] for p in a.params if p.name in params}


def format_line(name: str, params: dict[str, str]) -> str:
    """The canonical line: quoted text, bare numbers and choices."""
    from .commands import quote

    a = BY_NAME[name]
    parts = ["action", name]
    for p in a.params:
        if p.name not in params:
            continue
        v = params[p.name]
        parts.append(f"{p.name}={v}" if p.kind in ("int", "choice") else f"{p.name}={quote(v)}")
    return " ".join(parts)


def word_values(name: str, params: dict[str, str]) -> list[str]:
    """The free-text values the gate's deny rules read (subject, body,
    title, query, ...)."""
    a = BY_NAME.get(name)
    if a is None:
        return []
    return [params[p.name] for p in a.params if p.words and p.name in params]


def shortcut_allowed(name: str, allowed) -> bool:
    """The user listed this Shortcut by its exact name (case and spacing as
    written, compared casefolded)."""
    want = name.strip().casefold()
    return any(isinstance(s, str) and s.strip().casefold() == want for s in allowed or ())


def prompt_section() -> str:
    """The planner prompt's list of actions (macOS app client only). Actions
    without parameters of one app share a line."""
    lines = [
        "",
        "APP ACTIONS (one line does a whole job in that app, faster and steadier than clicking):",
        'action NAME key="value" ...   (values in double quotes, \\n for a new line; times are local "YYYY-MM-DD HH:MM")',
    ]
    bare: dict[str, list[str]] = {}
    for a in CATALOG:
        if not a.params and a.app in ("Music", "Spotify", "System"):
            if a.app not in bare:
                lines.append(f"  {{{a.app}}}")
            bare.setdefault(a.app, []).append(a.name)
        else:
            lines.append(f"  {_signature(a)}: {a.summary}")
    out = []
    for line in lines:
        app = line.strip()[1:-1] if line.strip().startswith("{") else None
        out.append(f"  {' | '.join(bare[app])}" if app in bare else line)
    out += [
        "- Use an action when one does the step; otherwise click and type as usual. Never invent action names or parameters.",
        "- Paths are under the home folder: ~/Documents/Report.pdf. Mail and Teams get drafts; the user sends them.",
        "- shortcut.run and zoom.join ask the user first. A failed action comes back as feedback: fix it or do the step by hand.",
        "",
    ]
    return "\n".join(out)
