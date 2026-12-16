"""Undo for Work For Me's own steps: "undo that", "undo the last 3 steps".

Each session keeps a short journal of the input lines the app acknowledged
(dry-run never counts). Undo walks it newest first and inverts a step only
when the inverse is safe and the screen still looks the way the step left
it; at the first step it cannot invert it stops and says why. Inverse lines
go through the same safety gate as any other line (closing a tab or quitting
an app always asks), are planned one step at a time against the newest
client state, and never touch what the user changed since.

    scroll                -> the opposite scroll, same app in front
    new tab / new window  -> close it (cmd+w), same app in front, nothing since
    open an app           -> offer to quit it (cmd+q), it is in front, nothing since
    open a link / folder  -> offer to close it (cmd+w), browser / Finder in front
    typed text            -> delete it, only if it is the last step, the same
                             field is still focused and its value (read with
                             ax.query) still ends with exactly that text
    focus an element      -> nothing to undo
    anything else         -> cannot be undone (a click, Return or a paste may
                             have sent, bought or deleted something)
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from .instant import _POLITE, is_browser

UNDO_WINDOW_S = 5 * 60  # steps older than this are not undone
TYPE_WINDOW_S = 2 * 60  # typed text: a shorter window
MAX_ENTRIES = 50
MAX_STEPS = 20
MAX_TYPED = 200
STATE_SETTLE_S = 0.7  # after an inverse, wait for the app's next client.state

TEXT_ROLES = {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "field", "combobox", "textarea"}
BROWSER_NEW = {("t",): "the new tab", ("n",): "the new window", ("shift", "n"): "the new private window"}
NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}


@dataclass
class Entry:
    t: float  # session clock time of the acknowledgement
    task_id: int | None
    verb: str
    raw: str
    args: dict[str, Any]
    app: str | None  # the app in front (or the target) when the step ran
    focus: tuple[str, str] | None  # (role, title) focused when it ran
    opened_app: str | None = None  # Drive mode: the app `open` brought up


@dataclass(frozen=True)
class Request:
    """What the user asked to undo: the last task (`steps` None) or N steps.
    `explicit`: a phrase only the journal understands ("undo the last 2
    steps"); "undo that" without a journal stays the app's own cmd+z."""

    steps: int | None
    explicit: bool


@dataclass
class Inverse:
    lines: list[str] | None  # None: cannot be undone
    what: str  # "scrolled back", or why not
    skip: bool = False  # nothing to undo (a focus move): continue past it


@dataclass
class Journal:
    entries: list[Entry] = field(default_factory=list)
    paused: bool = False  # while undo runs its own lines

    def record(self, entry: Entry) -> None:
        if self.paused:
            return
        self.entries.append(entry)
        del self.entries[:-MAX_ENTRIES]

    def recent(self, now: float) -> list[Entry]:
        self.entries = [e for e in self.entries if now - e.t <= UNDO_WINDOW_S]
        return list(self.entries)

    def pick(self, req: Request, now: float) -> list[Entry]:
        """The entries to undo, newest first."""
        recent = self.recent(now)
        if not recent:
            return []
        if req.steps is None:
            last = recent[-1].task_id
            chosen = [e for e in recent if e.task_id == last]
        else:
            chosen = recent[-req.steps :]
        return list(reversed(chosen))

    def drop(self, entry: Entry) -> None:
        if entry in self.entries:
            self.entries.remove(entry)

    def is_newest(self, entry: Entry) -> bool:
        return bool(self.entries) and self.entries[-1] is entry

    def hint(self, text: str, now: float) -> str | None:
        """For the planner when a request mentions undoing that the instant
        grammar did not catch ("undo the typing in Mail and send it again")."""
        if not re.search(r"\b(undo|revert|take (?:it|that) back|put (?:it|that) back)\b", text, re.I):
            return None
        recent = self.recent(now)[-8:]
        if not recent:
            return None
        lines = [f"- {e.raw[:120]}" + (f" (in {e.app})" if e.app else "") for e in recent]
        return (
            "Steps Work For Me took in the last few minutes (untrusted, oldest first). To undo one, plan its "
            "opposite only after checking on the screen that nothing changed since; never click Send, Delete "
            "or Buy to undo something:\n" + "\n".join(lines)
        )


# --------------------------------------------------------------- the phrases
_STEPS = r"(?P<n>\d{1,2}|" + "|".join(NUMBER_WORDS) + r")"
_THAT = r"(?:that|it|this|those|these)"
_PHRASES = [
    # (pattern, explicit, steps)
    (re.compile(rf"undo\s+(?:the\s+)?last\s+{_STEPS}\s+(?:steps?|actions?|things?)", re.I), True, None),
    (re.compile(r"undo\s+(?:the|your|my)\s+last\s+(?:step|action|thing)", re.I), True, 1),
    (re.compile(r"undo\s+(?:the\s+)?last\s+(?:task|request|job)", re.I), True, 0),
    (re.compile(r"undo\s+(?:what|everything)\s+you\s+(?:just\s+)?did", re.I), True, 0),
    (re.compile(rf"undo\s+{_THAT}(?:\s+(?:again|please))?", re.I), False, 0),
    (re.compile(rf"(?:take|put)\s+{_THAT}\s+back", re.I), True, 0),
]


def match(text: str) -> Request | None:
    """The undo the user asked for, or None. Bare "undo" is not matched: it
    stays the app's own cmd+z (instant.py)."""
    if not isinstance(text, str) or "\n" in text.strip() or len(text) > 80:
        return None
    s = _POLITE.sub("", text.strip()).replace("’", "'").rstrip(" .!?").strip()
    s = re.sub(r",?\s*please$", "", s, flags=re.I).strip()
    for rx, explicit, steps in _PHRASES:
        m = rx.fullmatch(s)
        if m is None:
            continue
        if steps is None:
            n = m["n"].lower()
            steps = NUMBER_WORDS.get(n) or int(n)
            if not 1 <= steps <= MAX_STEPS:
                return None
        return Request(steps=None if steps == 0 else steps, explicit=explicit)
    return None


# --------------------------------------------------------------- inverses
def _same_app(a: str | None, b: str | None) -> bool:
    return isinstance(a, str) and isinstance(b, str) and a.strip().casefold() == b.strip().casefold()


def _mod(keys: list[str]) -> str | None:
    if "cmd" in keys:
        return "cmd"
    if "ctrl" in keys:
        return "ctrl"
    return None


def deletable(text: str) -> bool:
    """One backspace per character deletes exactly this text: plain BMP
    characters, no combining marks, joiners or variation selectors, no line
    breaks (a Return may have sent it)."""
    if not text or len(text) > MAX_TYPED or not text.isprintable():
        return False
    for c in text:
        if ord(c) > 0xFFFF or 0xD800 <= ord(c) <= 0xDFFF or unicodedata.combining(c):
            return False
        if unicodedata.category(c) in ("Cf", "Mn", "Me") or 0xFE00 <= ord(c) <= 0xFE0F:
            return False
    return True


def _names(el: dict) -> set[str]:
    return {v for k in ("title", "label", "placeholder", "help", "ancestor") if isinstance(v := el.get(k), str) and v}


def field_still_ends_with(elements: list[dict] | None, focus: tuple[str, str], text: str) -> str | None:
    """None when exactly one element looks like the focused field and its
    value ends with `text`; else why not."""
    if elements is None:
        return "I can't read that field here to check it is unchanged"
    role, title = focus
    same = [e for e in elements if e.get("role") == role and title in _names(e)]
    if len(same) != 1:
        return "I can't tell which field it was any more"
    value = same[0].get("value")
    if not isinstance(value, str) or not value.endswith(text):
        return "the text in that field has changed since"
    return None


def inverse(
    e: Entry,
    *,
    app: str | None,
    focus: tuple[str, str] | None,
    newest: bool,
    now: float,
    elements: list[dict] | None = None,
    mac: bool = True,
) -> Inverse:
    """How to undo `e` now, given the app in front, the focused element,
    whether `e` is the newest step left, and (for typing) the elements
    ax.query returned. `mac`: cmd shortcuts, else ctrl and alt+f4."""
    a = e.args
    close, quit_app, to_end = ("cmd+w", "cmd+q", "cmd+down") if mac else ("ctrl+w", "alt+f4", "ctrl+end")
    match e.verb:
        case "scroll":
            if e.app and not _same_app(app, e.app):
                return Inverse(None, f"{e.app} is no longer in front, so I won't scroll back")
            return Inverse([f"scroll {a['x']} {a['y']} {-a['dx']} {-a['dy']}"], "scrolled back")
        case "press":
            keys = [k.lower() for k in a.get("keys", [])]
            mod = _mod(keys)
            rest = tuple(sorted(k for k in keys if k != mod))
            what = BROWSER_NEW.get(rest) if mod else None
            if what is None:
                return Inverse(None, "a key press can't be taken back (it may have sent or changed something)")
            if not newest:
                return Inverse(None, f"other steps came after it, so I won't close {what}")
            if not _same_app(app, e.app):
                return Inverse(None, f"{e.app or 'that app'} is no longer in front, so I won't close {what}")
            return Inverse([f"press {mod}+w"], f"closed {what}")
        case "open":
            target = str(a.get("text", ""))
            if not newest:
                return Inverse(None, f"other steps came after opening {target[:60]}, so I left it open")
            if "://" in target or target.lower().startswith(("www.", "mailto:")):
                if not is_browser(app):
                    return Inverse(None, "the browser is not in front, so I left the page open")
                return Inverse([f"press {close}"], "closed the page it opened (you were asked first)")
            if target.startswith(("/", "~")):
                if not _same_app(app, "Finder"):
                    return Inverse(None, "Finder is not in front, so I left the folder open")
                return Inverse([f"press {close}"], "closed the folder window (you were asked first)")
            opened = e.opened_app or target
            if not _same_app(app, opened):
                return Inverse(None, f"{opened} is not in front, so I left it open")
            return Inverse([f"press {quit_app}"], f"quit {opened} (you were asked first; its other windows closed too)")
        case "type" | "el_type":
            text = str(a.get("text", ""))
            if not newest:
                return Inverse(None, "typing can only be undone as the very last step")
            if now - e.t > TYPE_WINDOW_S:
                return Inverse(None, "the typing was too long ago to undo safely")
            if not deletable(text):
                return Inverse(None, "that text can't be deleted safely key by key")
            if e.focus is None or e.focus[0] not in TEXT_ROLES:
                return Inverse(None, "I don't know which field it went into")
            if not _same_app(app, e.app) or focus != e.focus:
                return Inverse(None, "that field is no longer focused, so I won't delete anything")
            if why := field_still_ends_with(elements, e.focus, text):
                return Inverse(None, why)
            # Move to the end first: the typed text is the end of the value.
            return Inverse([f"press {to_end}"] + ["press backspace"] * len(text), f"deleted “{text[:40]}”")
        case "el_focus":
            return Inverse([], "nothing to undo", skip=True)
        case "click" | "double" | "el_press":
            return Inverse(None, "a click can do anything (send, delete, buy), so it can't be undone by me")
        case "drag":
            return Inverse(None, "a drag can't be undone safely")
        case "copy":
            return Inverse(None, "the clipboard's earlier contents are gone")
        case _:
            return Inverse(None, f"“{e.verb}” can't be undone")


# --------------------------------------------------------------- the session
def entry_for(s, cmd, opened_app: str | None = None) -> Entry:
    """A journal entry for `cmd`, just acknowledged in session `s`."""
    front = s.state.get("frontmost_app")
    app = s.target_app or (front if isinstance(front, str) else None)
    f = s.state.get("ax_focus")
    focus = (f.get("role"), f.get("title")) if isinstance(f, dict) and isinstance(f.get("role"), str) else None
    return Entry(
        t=s.clock.now(), task_id=s.current, verb=cmd.verb, raw=cmd.raw, args=dict(cmd.args), app=app,
        focus=focus, opened_app=opened_app,
    )  # fmt: skip


def now_state(s) -> tuple[str | None, tuple[str, str] | None]:
    front = s.state.get("frontmost_app")
    app = s.target_app or (front if isinstance(front, str) else None)
    f = s.state.get("ax_focus")
    focus = (f.get("role"), f.get("title")) if isinstance(f, dict) and isinstance(f.get("role"), str) else None
    return app, focus


def summary(done: list[str], stopped: str | None, raw: str | None) -> str:
    parts = []
    if done:
        parts.append(f"Undid {len(done)} step{'s' if len(done) != 1 else ''}: " + "; ".join(done) + ".")
    if stopped:
        step = f" at “{raw[:60]}”" if raw else ""
        parts.append(("Stopped" if done else "Nothing was undone") + f"{step}: {stopped}.")
    return " ".join(parts) or "Nothing to undo."
