"""Teach mode: do a task once, then repeat it with new values.

After a task the user asked for finishes, "save that as weekly report" keeps
it as a named routine. The words of the request that the task typed become
variables: "send the weekly report to maria@example.com" typed into the To field
becomes "send the weekly report to {to}". "Do the weekly report for Omar" (or
the template itself with new words) replays it.

What a routine holds, and what it never does:
- Only the user's own words and app element names: the template is the
  request with its typed spans cut out, each step is an element's role and
  name, never a raw command, a coordinate or an AX value. A typed value is
  kept only when it is a span of the request or a memory book contact of a
  person the request names; anything the model wrote itself (a mail body) ends
  the recorded steps there, and the planner does the rest on replay.
- No secrets: a request or value that looks like a password, code, key or
  card number is never saved or typed (memory.looks_secret, redact).
- Every replayed step is checked again on the live element table (one enabled
  match by role and name, not in a dialog, a text field that the fast gate
  calls ordinary) and goes through the safety gate like a model's line, with
  its confirmations. A step that no longer matches hands the rest to the
  planner with what is already done (server/routines.py).

One owner-only file in the data folder (~/.workforme/routines.json), written
with the same lock and atomic replace as the memory book. The Mac app's own
routines (routines.set, "run <name>") are separate and keep their rules.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..commands import (
    MUTATING,
    Command,
    command_element,
    element_dialog,
    element_name,
    element_names,
    parse_line,
    quote,
)
from ..elements import ACTIONABLE, ElementTable
from ..jsonstore import JsonFile, StoreError
from ..memory import Book, Person, looks_secret
from ..redact import redact
from ..safety.gate import fast_name_ok

FILE_NAME = "routines.json"
VERSION = 1
MAX_ROUTINES = 50
MAX_VARS = 4
MAX_STEPS = 40
MAX_VALUE = 160
MAX_SPAN_WORDS = 12
MAX_TEMPLATE = 300
LESSON_TTL_S = 30 * 60
TEXT_ROLES = {"AXTextField", "AXSearchField", "AXTextArea", "AXComboBox"}
# Keys a step may press again: moving and confirming, never a shortcut.
SAFE_KEYS = {"return", "tab", "escape", "up", "down", "left", "right", "space", "pageup", "pagedown", "home", "end"}
CONTACT_FIELDS = ("email", "handle", "phone")
ACTIONS = ("press", "focus", "type", "key", "plan")
STEP_KEYS = ("action", "role", "label", "var", "contact", "key", "text")

_NAME = re.compile(r"^[\w][\w '’&-]{0,59}$")
_VAR = re.compile(r"^[a-z][a-z0-9_]{0,19}$")
_SLOT = re.compile(r"\{([a-z][a-z0-9_]{0,19})\}")
_EDGE = "\"'“”‘’()[],.;:!?"
_POLITE = re.compile(r"^(?:(?:hey|ok|okay|please|work for me|workforme|can you|could you)[,!.]?\s+)+", re.I)
_SAVE = re.compile(
    r"^(?P<verb>save|remember|keep|store)\s+(?P<what>this|that|it)(?P<noun>\s+(?:task|routine))?\s+as"
    r"\s+(?P<routine>(?:a\s+)?routine\s+(?:called|named)\s+)?(?:the\s+|my\s+)?(?P<name>.+)$",
    re.I,
)
# "Save this as a PDF" is a task for the app, not a routine.
_NOT_A_NAME = re.compile(
    r"^(?:an?\s+)?(?:pdf|png|jpe?g|gif|heic|tiff?|docx?|xlsx?|pptx?|csv|txt|html?|rtf|zip|markdown|"
    r"draft|template|file|copy|new\s+\w+|image|picture|photo|screenshot|favou?rites?|bookmarks?|contact|note|"
    r"(?:\w+\s+)?(?:file|document|format|version))$",
    re.I,
)
_FORGET = re.compile(
    r"^(?:forget|delete|remove)\s+(?:the\s+|my\s+)?routine\s+(?:called\s+|named\s+)?(?P<a>.+)$"
    r"|^(?:forget|delete|remove)\s+(?:the\s+|my\s+)?(?P<b>.+?)\s+routine$",
    re.I,
)
_LIST = re.compile(
    r"^(?:(?:list|show)\s+(?:me\s+)?(?:my\s+|the\s+)?(?:saved\s+)?routines"
    r"|what\s+(?:routines|can\s+you\s+repeat)(?:\s+(?:do\s+you\s+know|have\s+i\s+saved|are\s+there|do\s+i\s+have))?)$",
    re.I,
)
_INVOKE = r"^(?:(?P<verb>run|do|start|repeat|redo)\s+)?(?:the\s+|my\s+)?{name}(?:\s+routine)?(?:\s+(?:for|to|with|on|about|using)\s+(?P<rest>.+))?$"


class TeachError(ValueError):
    """A routine refused: the message is meant for the user."""


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold()


def _public(value: Any, limit: int) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and bool(value.strip())
        and value.isprintable()
        and redact(value) == value
    )


def _strip_end(text: str) -> str:
    t = " ".join(text.split()).strip().rstrip(".!?").strip()
    if len(t) >= 2 and t[0] in "\"'“‘" and t[-1] in "\"'”’":
        t = t[1:-1].strip()
    return t


def clean_value(value: str) -> str:
    """A value a routine may type, or TeachError with what to say."""
    v = _strip_end(value)
    if not _public(v, MAX_VALUE):
        raise TeachError("That value is too long or has characters I can't type from a routine.")
    if looks_secret(v):
        raise TeachError("That looks like a password, code or number I never type from a routine.")
    return v


def clean_name(name: str) -> str:
    n = _strip_end(name)
    n = re.sub(r"\s+routine$", "", n, flags=re.I).strip()
    if not _NAME.match(n) or not re.search(r"[^\W\d_]", n) or looks_secret(n):
        raise TeachError("Give the routine a short name in plain words, like “weekly report”.")
    return n


def _valid_request(request: Any) -> bool:
    # Not SENSITIVE_FIELD: that list is for field names ("Email" asks for a
    # login), and "email Maria the report" is an ordinary request.
    return _public(request, 512) and not looks_secret(request)


def text_field_ok(el: object) -> bool:
    """A field a step may type a value into: an ordinary named text field,
    not secure, not in a dialog, every name of it one the fast gate calls
    ordinary (To, Subject, Message, Search; never Password, Email, Code)."""
    if not isinstance(el, dict):
        return False
    role = str(el.get("role") or "")
    if role not in TEXT_ROLES or "secure" in f"{role} {el.get('subrole') or ''}".lower():
        return False
    if not element_name(el) or element_dialog(el):
        return False
    names = element_names(el)
    return bool(names) and all(fast_name_ok(n) for n in names)


def _slug(label: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", label.casefold()).strip("_")[:20].strip("_")
    return s if s and s[0].isalpha() else "text"


def _words(text: str) -> list[str]:
    return text.split()


def _core(word: str) -> str:
    return word.strip(_EDGE).casefold()


def _find_span(request: str, value: str, unique: bool = True) -> tuple[int, int] | None:
    """The word span of `request` that says `value` (case and edge
    punctuation ignored), or None. unique: None when it says it twice."""
    want = [_core(w) for w in value.split()]
    if not want or not all(want) or len(want) > MAX_SPAN_WORDS:
        return None
    words = [_core(w) for w in _words(request)]
    hits = [i for i in range(len(words) - len(want) + 1) if words[i : i + len(want)] == want]
    return (hits[0], hits[0] + len(want)) if hits and (len(hits) == 1 or not unique) else None


# ------------------------------------------------------------------ steps
@dataclass(frozen=True)
class Variable:
    name: str
    kind: str = "text"  # "text": typed as said; "person": a memory book person's contact
    example: str = ""

    def payload(self) -> dict:
        return dict(name=self.name, kind=self.kind, example=self.example)

    @classmethod
    def read(cls, row: object) -> Variable:
        if not isinstance(row, dict) or set(row) - {"name", "kind", "example"}:
            raise ValueError("invalid routine variable")
        name, kind, example = row.get("name"), row.get("kind", "text"), row.get("example", "")
        if not isinstance(name, str) or not _VAR.match(name) or kind not in ("text", "person"):
            raise ValueError("invalid routine variable")
        if example:
            try:
                example = clean_value(example)
            except TeachError:
                example = ""
        return cls(name, kind, example if isinstance(example, str) else "")


@dataclass(frozen=True)
class TeachStep:
    action: str
    role: str = ""
    label: str = ""
    var: str = ""  # type: the variable whose value is typed
    contact: str = ""  # type with a person variable: email, handle or phone
    key: str = ""  # key: one of SAFE_KEYS
    text: str = ""  # type, instead of a variable: words of the template itself

    def payload(self) -> dict:
        out: dict[str, Any] = {"action": self.action}
        for k in STEP_KEYS[1:]:
            if v := getattr(self, k):
                out[k] = v
        return out

    @classmethod
    def read(cls, row: object, variables: dict[str, Variable]) -> TeachStep:
        if not isinstance(row, dict) or set(row) - set(STEP_KEYS):
            raise ValueError("invalid routine step")
        step = cls(**{k: row.get(k, "") for k in STEP_KEYS})
        if not all(isinstance(getattr(step, k), str) for k in STEP_KEYS):
            raise ValueError("invalid routine step")
        if step.action not in ACTIONS:
            raise ValueError("invalid routine action")
        if step.action == "plan":
            if step.role or step.label or step.var or step.contact or step.key or step.text:
                raise ValueError("invalid plan step")
        elif step.action == "key":
            if step.key not in SAFE_KEYS or step.role or step.label or step.var or step.contact or step.text:
                raise ValueError("invalid key step")
        else:
            if step.role not in ACTIONABLE or not _public(step.label, 200) or step.key:
                raise ValueError("invalid routine target")
            if step.action == "type":
                if not text_field_ok({"role": step.role, "title": step.label}):
                    raise ValueError("invalid typing step")
                if step.text:
                    if step.var or step.contact or clean_value(step.text) != step.text:
                        raise ValueError("invalid typing step")
                else:
                    var = variables.get(step.var)
                    if var is None or (var.kind == "person") != bool(step.contact):
                        raise ValueError("invalid typing step")
                    if step.contact not in ("", *CONTACT_FIELDS):
                        raise ValueError("invalid typing step")
            elif step.var or step.contact or step.text:
                raise ValueError("unexpected routine value")
        return step

    def resolve_value(self, table: ElementTable, value: str) -> Command | None:
        """The command for this step on the live table, or None when it does
        not match exactly one enabled element any more."""
        if self.action == "plan" or table.truncated:
            return None
        if self.action == "key":
            cmd = parse_line(f"press {self.key}", width=table.width, height=table.height)
            return cmd if isinstance(cmd, Command) else None
        matches = [
            (n, el) for n, el in table.elements.items() if el["role"] == self.role and element_name(el) == self.label
        ]
        if len(matches) != 1:
            return None
        n, el = matches[0]
        if el.get("enabled") is False or element_dialog(el):
            return None
        line = f"{self.action} #{n}"
        if self.action == "type":
            if not text_field_ok(el):
                return None
            if self.contact:
                # A memory book contact, checked when it was saved.
                if not _public(value, 254) or looks_secret(value) and self.contact != "phone":
                    return None
                line += " " + quote(value)
            else:
                try:
                    line += " " + quote(clean_value(self.text or value))
                except TeachError:
                    return None
        cmd = parse_line(line, width=table.width, height=table.height, elements=table)
        return cmd if isinstance(cmd, Command) else None

    def describe(self) -> str:
        if self.action == "plan":
            return "the rest, by looking at the screen"
        if self.action == "key":
            return f"press {self.key}"
        target = f"{self.role.removeprefix('AX')} {self.label!r}"
        if self.action == "type":
            return f"type {self.text!r} into {target}" if self.text else f"type {{{self.var}}} into {target}"
        return f"{self.action} {target}"


@dataclass(frozen=True)
class Bound:
    """A step with its value for one replay (server/routines.replay reads
    action, role, label and resolve)."""

    step: TeachStep
    value: str = ""

    @property
    def action(self) -> str:
        return self.step.action

    @property
    def role(self) -> str:
        return self.step.role

    @property
    def label(self) -> str:
        return self.step.label

    def resolve(self, table: ElementTable, request: str) -> Command | None:
        return self.step.resolve_value(table, self.value)


@dataclass(frozen=True)
class Filled:
    """One replay of a routine: the request with this run's values, and its
    steps bound to them. Shaped like tasks.routines.Routine for replay()."""

    name: str
    request: str
    target: str
    steps: tuple[Bound, ...]

    @property
    def replayable(self) -> bool:
        return bool(self.steps) and self.steps[0].action != "plan"


# ------------------------------------------------------------------ routine
@dataclass(frozen=True)
class TeachRoutine:
    name: str
    template: str
    target: str = ""
    variables: tuple[Variable, ...] = ()
    steps: tuple[TeachStep, ...] = ()
    created: float = field(default_factory=time.time)
    runs: int = 0
    last_run: float = 0.0

    @property
    def key(self) -> str:
        return _fold(self.name)

    def payload(self) -> dict:
        return dict(
            name=self.name,
            template=self.template,
            target=self.target,
            variables=[v.payload() for v in self.variables],
            steps=[s.payload() for s in self.steps],
            created=self.created,
            runs=self.runs,
            last_run=self.last_run,
        )

    @classmethod
    def read(cls, row: object) -> TeachRoutine:
        if not isinstance(row, dict):
            raise ValueError("invalid routine")
        name = clean_name(row.get("name") if isinstance(row.get("name"), str) else "")
        template, target = row.get("template"), row.get("target", "")
        if not isinstance(template, str) or not isinstance(target, str) or (target and not _public(target, 256)):
            raise ValueError("invalid routine")
        rows = row.get("variables", [])
        steps = row.get("steps", [])
        if not isinstance(rows, list) or len(rows) > MAX_VARS or not isinstance(steps, list) or len(steps) > MAX_STEPS:
            raise ValueError("invalid routine")
        variables = tuple(Variable.read(v) for v in rows)
        by_name = {v.name: v for v in variables}
        if len(by_name) != len(variables):
            raise ValueError("duplicate routine variable")
        check_template(template, by_name)
        parsed = tuple(TeachStep.read(s, by_name) for s in steps)
        if any(s.action == "plan" for s in parsed[:-1]):
            raise ValueError("a plan step ends a routine")
        literal = _SLOT.sub(" ", template)
        if any(s.text and _find_span(literal, s.text, unique=False) is None for s in parsed):
            raise ValueError("a typed text is not the user's own words")
        numbers = [row.get(k, 0) for k in ("created", "runs", "last_run")]
        if not all(isinstance(n, (int, float)) and not isinstance(n, bool) and n >= 0 for n in numbers):
            raise ValueError("invalid routine")
        return cls(name, template, target, variables, parsed, float(numbers[0]), int(numbers[1]), float(numbers[2]))

    def example(self) -> str:
        return self.fill({v.name: v.example or v.name for v in self.variables})

    def fill(self, values: dict[str, str]) -> str:
        return _SLOT.sub(lambda m: values.get(m.group(1), m.group(0)), self.template)

    def usage(self) -> str:
        if not self.variables:
            return f"“do {self.name}”"
        first = self.variables[0]
        return f"“do {self.name} for {first.example or first.name}”"

    def summary(self) -> str:
        if all(s.action == "plan" for s in self.steps):
            return "planned again each time"
        return "; ".join(s.describe() for s in self.steps)

    def literal(self) -> str:
        return _SLOT.sub(" ", self.template)

    def pattern(self) -> re.Pattern | None:
        """The template as a sentence pattern, only when its own words are
        specific enough (at least two words and eight letters around the
        variables): "{text}" alone must never match every request."""
        literal = [w for w in self.literal().split() if w.strip(_EDGE)]
        if not self.variables or len(literal) < 2 or len("".join(literal)) < 8:
            return None
        out, last = [], 0
        for m in _SLOT.finditer(self.template):
            out.append(_flex(self.template[last : m.start()]))
            out.append(f"(?P<{m.group(1)}>.+?)")
            last = m.end()
        out.append(_flex(self.template[last:]))
        return re.compile("^" + "".join(out) + "$", re.I)

    def bind(self, values: dict[str, str], book: Book | None) -> Filled:
        """This run's request and steps. TeachError: what to ask the user
        (a missing value, or a name that could be two people)."""
        missing = [v.name for v in self.variables if not values.get(v.name)]
        if missing:
            raise TeachError(f"Who or what is {self.name} for this time? Say it like {self.usage()}.")
        clean = {k: clean_value(v) for k, v in values.items()}
        typed: dict[str, str | None] = {}
        for v in self.variables:
            typed[v.name] = clean[v.name]
            if v.kind != "person":
                continue
            people = _people(book, clean[v.name])
            if len(people) > 1:
                names = " or ".join(p.name + (f" at {p.org}" if p.org else "") for p in people[:3])
                raise TeachError(f"Which {clean[v.name]}: {names}? Say the full name.")
            typed[v.name] = None  # resolved per step: the contact field it types
            if people:
                typed[v.name] = people[0].id
        request = self.fill(clean)
        if not _valid_request(request):
            raise TeachError("I can't run that routine with those words.")
        steps: list[Bound] = []
        for s in self.steps:
            if s.action != "type" or s.text:
                steps.append(Bound(s))
                if s.action == "plan":
                    break
                continue
            value = typed.get(s.var)
            if s.contact:
                person = next((p for p in (book.people if book else []) if p.id == value), None)
                contact = getattr(person, s.contact, "") if person else ""
                if not contact and s.contact == "email" and re.fullmatch(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", clean[s.var]):
                    contact = clean[s.var]  # the user said the address itself
                value = contact
            if not value:
                steps.append(Bound(TeachStep("plan")))  # the planner finds the contact
                break
            steps.append(Bound(s, value))
        return Filled(self.name, request, self.target, tuple(steps))


def _flex(text: str) -> str:
    """Literal template text as a pattern: any spacing, edge punctuation optional."""
    parts = [re.escape(w) for w in text.split()]
    if not parts:
        return r"\s*" if text else ""
    body = r"\s+".join(parts)
    lead = r"\s+" if text[:1].isspace() else ""
    tail = r"\s+" if text[-1:].isspace() else ""
    return lead + body + tail


def _people(book: Book | None, name: str) -> list[Person]:
    if book is None or not book.enabled:
        return []
    key = _fold(name)
    exact = [p for p in book.people if key == _fold(p.name) or key in map(_fold, p.aliases)]
    return exact or [p for p in book.people if key in p.keys()]


def check_template(template: str, variables: dict[str, Variable]) -> None:
    if not _public(template, MAX_TEMPLATE) or not _valid_request(_SLOT.sub("x", template)):
        raise ValueError("invalid routine template")
    slots = _SLOT.findall(template)
    if not re.search(r"[^\W\d_]{2}", _SLOT.sub(" ", template)):
        raise ValueError("a routine template needs words of its own")
    if sorted(slots) != sorted(variables) or len(set(slots)) != len(slots):
        raise ValueError("every routine variable appears once in its template")
    if "{" in _SLOT.sub("", template) or "}" in _SLOT.sub("", template):
        raise ValueError("invalid routine template")


# ------------------------------------------------------------------ recording
@dataclass
class Lesson:
    """What one finished task can teach: the request, the steps and the
    request's spans that were typed (word index ranges)."""

    request: str
    target: str
    steps: tuple[TeachStep, ...]
    spans: tuple[tuple[int, int, Variable], ...]
    at: float = field(default_factory=time.monotonic)

    def fresh(self, now: float | None = None) -> bool:
        return (now if now is not None else time.monotonic()) - self.at <= LESSON_TTL_S


@dataclass
class TeachRecorder:
    """Records the acknowledged actions of one user task (dispatch.py), like
    tasks.routines.Recording, but keeps typed values as variables."""

    request: str
    target: str = ""
    people: list[Person] = field(default_factory=list)  # memory book people, when memory is on
    steps: list[TeachStep] = field(default_factory=list)
    spans: list[tuple[int, int, Variable]] = field(default_factory=list)
    closed: bool = False

    def _close(self) -> None:
        if not self.closed:
            self.steps.append(TeachStep("plan"))
            self.closed = True

    def acknowledge(self, cmd: Command, hit: dict | None = None) -> None:
        if self.closed or cmd.verb not in MUTATING:
            return
        if len(self.steps) >= MAX_STEPS - 1 or "dictation_id" in cmd.args:
            return self._close()
        el = command_element(cmd)
        if cmd.verb == "click" and cmd.args.get("button") == "left" and cmd.args.get("count") == 1 and hit:
            el, action = hit, "press"
        elif cmd.verb in ("el_press", "el_focus"):
            action = cmd.verb.removeprefix("el_")
        elif cmd.verb == "el_type":
            return self._typed(el, cmd.args.get("text"))
        elif cmd.verb == "press" and len(keys := cmd.args.get("keys") or []) == 1 and keys[0] in SAFE_KEYS:
            self.steps.append(TeachStep("key", key=keys[0]))
            return
        else:
            return self._close()  # coordinates, shortcuts, scrolls: the screen decides
        if not el or el.get("role") not in ACTIONABLE or not _public(element_name(el), 200) or element_dialog(el):
            return self._close()
        self.steps.append(TeachStep(action, el["role"], element_name(el)))

    def _typed(self, el: dict | None, text: object) -> None:
        if not el or not isinstance(text, str) or not text_field_ok(el):
            return self._close()
        label = element_name(el)
        span = var = contact = None
        for p in self.people:
            for f in CONTACT_FIELDS:
                if (value := getattr(p, f)) and _fold(value) == _fold(text):
                    for k in [p.name, *p.aliases, *p.keys()]:
                        if span := _find_span(self.request, k):
                            said = " ".join(_words(self.request)[span[0] : span[1]]).strip(_EDGE)
                            var, contact = Variable("person", "person", said), f
                            break
                if span:
                    break
            if span:
                break
        if span is None:
            try:
                clean_value(text)
            except TeachError:
                return self._close()
            span = _find_span(self.request, text)
            if span is None:
                return self._close()  # the model's own words: the planner writes them again
            var = Variable(_slug(label), "text", " ".join(_words(self.request)[span[0] : span[1]]).strip(_EDGE))
        for s0, s1, v in self.spans:
            if (s0, s1) == span and v.kind == var.kind:
                var = v
                break
            if s0 < span[1] and span[0] < s1:
                return self._close()  # overlapping values cannot be told apart
        else:
            if len(self.spans) >= MAX_VARS:
                return self._close()
            var = Variable(_unique(var.name, {v.name for _, _, v in self.spans}), var.kind, var.example)
            self.spans.append((span[0], span[1], var))
        self.steps.append(TeachStep("type", el["role"], label, var.name, contact or ""))

    def lesson(self, status: str) -> Lesson | None:
        if status != "done" or not _valid_request(self.request):
            return None
        if self.target and not _public(self.target, 256):
            return None
        return Lesson(self.request, self.target, tuple(self.steps), tuple(self.spans))


def _unique(name: str, taken: set[str]) -> str:
    if name not in taken:
        return name
    for i in range(2, 10):
        if (n := f"{name[:18]}{i}") not in taken:
            return n
    raise TeachError("too many values in one routine")


_PEOPLE_CUE = re.compile(r"^(?:to|for|with|cc|email|e-mail|message|text|call|ping|invite|tell|ask|remind)$", re.I)


def generalize(lesson: Lesson, name: str, book: Book | None = None) -> TeachRoutine:
    """The routine a lesson teaches. Besides the typed spans: a memory book
    person named after "to", "for", "email" and the like, and quoted text,
    become variables too (a task done by looking, with no steps recorded)."""
    name = clean_name(name)
    words = _words(lesson.request)
    # A typed span the routine's name says ("weekly report" in "send the weekly
    # report to Maria", saved as "weekly report") stays: the name fixes it.
    named = set(_core(w) for w in name.split())
    fixed = {v.name: v.example for _, _, v in lesson.spans if all(_core(w) in named for w in v.example.split())}
    spans = [s for s in lesson.spans if s[2].name not in fixed]
    steps_in = tuple(
        TeachStep(s.action, s.role, s.label, text=fixed[s.var]) if s.action == "type" and s.var in fixed else s
        for s in lesson.steps
    )

    def free(a: int, b: int) -> bool:
        return all(b <= s0 or a >= s1 for s0, s1, _ in spans)

    taken = {v.name for _, _, v in spans}
    if book is not None and book.enabled:
        for p in book.people:
            for k in [p.name, *p.aliases, *p.keys()]:
                span = _find_span(lesson.request, k)
                if span and span[0] > 0 and _PEOPLE_CUE.match(_core(words[span[0] - 1])) and free(*span):
                    if len(spans) < MAX_VARS:
                        v = Variable(_unique("person", taken), "text", " ".join(words[span[0] : span[1]]).strip(_EDGE))
                        spans.append((span[0], span[1], v))
                        taken.add(v.name)
                    break
    for m in re.finditer(r"[\"“]([^\"“”]{1,%d})[\"”]" % MAX_VALUE, lesson.request):
        span = _find_span(lesson.request, m.group(1))
        if span and free(*span) and len(spans) < MAX_VARS:
            try:
                clean_value(m.group(1))
            except TeachError:
                continue
            v = Variable(_unique("text", taken), "text", m.group(1).strip())
            spans.append((span[0], span[1], v))
            taken.add(v.name)
    out = list(words)
    for s0, s1, v in sorted(spans, key=lambda s: -s[0]):
        first, last = words[s0], words[s1 - 1]
        lead = first[: len(first) - len(first.lstrip(_EDGE))]
        tail = last[len(last.rstrip(_EDGE)) :]
        out[s0:s1] = [f"{lead}{{{v.name}}}{tail}"]
    template = " ".join(out).rstrip(".!? ")
    variables = tuple(v for _, _, v in sorted(spans, key=lambda s: s[0]))
    steps = steps_in if steps_in else (TeachStep("plan"),)
    try:
        check_template(template, {v.name: v for v in variables})
    except ValueError:
        raise TeachError("I can't save that task as a routine.") from None
    return TeachRoutine(name, template, lesson.target, variables, tuple(steps))


# ------------------------------------------------------------------ commands
@dataclass(frozen=True)
class TeachCommand:
    kind: str  # "save", "forget", "list"
    name: str = ""
    # save only: False when it could also be a task for the app ("save that
    # as Q3 notes" in a Save dialog). The session takes it as a teach command
    # only right after a task that can teach.
    sure: bool = True


def parse_command(text: str) -> TeachCommand | None:
    t = _POLITE.sub("", " ".join(text.split())).strip().rstrip(".!?").strip()
    if _LIST.match(t):
        return TeachCommand("list")
    if m := _FORGET.match(t):
        return TeachCommand("forget", (m.group("a") or m.group("b") or "").strip())
    if m := _SAVE.match(t):
        name = m.group("name").strip()
        if re.match(r"(?:to|not to)\s", name, re.I) or "." in name or "/" in name or _NOT_A_NAME.match(name):
            return None
        sure = bool(m.group("noun") or m.group("routine")) or m.group("verb").casefold() == "remember"
        if not sure and m.group("what").casefold() != "that":
            return None  # "save this as ...", "keep it as ...": the app's Save As
        return TeachCommand("save", name, sure)
    return None


@dataclass(frozen=True)
class Match:
    routine: TeachRoutine
    values: dict[str, str]


# ------------------------------------------------------------------ storage
class RoutineBook:
    def __init__(self, path: str | Path):
        self.file = JsonFile(path, "routines")

    @property
    def path(self) -> Path:
        return self.file.path

    @classmethod
    def in_data_dir(cls, data_dir: str | Path) -> RoutineBook:
        return cls(Path(data_dir).expanduser() / FILE_NAME)

    def list(self) -> list[TeachRoutine]:
        """The saved routines; rows a hand edit broke are skipped."""
        raw = self.file.read()
        if raw is None:
            return []
        if raw.get("version", VERSION) != VERSION:
            raise StoreError(f"cannot read {self.path}: unsupported routines version")
        out: dict[str, TeachRoutine] = {}
        for row in raw.get("routines", []) if isinstance(raw.get("routines"), list) else []:
            try:
                r = TeachRoutine.read(row)
            except (ValueError, TypeError):
                continue
            if r.key not in out and len(out) < MAX_ROUTINES:
                out[r.key] = r
        return list(out.values())

    def safe_list(self) -> list[TeachRoutine]:
        try:
            return self.list()
        except StoreError:
            return []

    def get(self, name: str) -> TeachRoutine | None:
        key = _fold(_strip_end(name))
        return next((r for r in self.list() if r.key == key), None)

    def _change(self, fn):
        with self.file.locked():
            routines = self.list()
            out = fn(routines)
            if routines:
                self.file.write(dict(version=VERSION, routines=[r.payload() for r in routines]))
            else:
                self.file.unlink()
            return out

    def add(self, routine: TeachRoutine) -> bool:
        """Save a routine, replacing one with the same name. True: it is new."""

        def fn(routines: list[TeachRoutine]) -> bool:
            for i, r in enumerate(routines):
                if r.key == routine.key:
                    routines[i] = routine
                    return False
            if len(routines) >= MAX_ROUTINES:
                raise TeachError(f"Work For Me keeps at most {MAX_ROUTINES} routines; remove one first.")
            routines.append(routine)
            return True

        TeachRoutine.read(routine.payload())  # the same checks as a stored one
        return self._change(fn)

    def remove(self, name: str) -> TeachRoutine | None:
        key = _fold(_strip_end(name))

        def fn(routines: list[TeachRoutine]) -> TeachRoutine | None:
            for r in routines:
                if r.key == key:
                    routines.remove(r)
                    return r
            return None

        return self._change(fn)

    def rename(self, name: str, new: str) -> TeachRoutine:
        key, new = _fold(_strip_end(name)), clean_name(new)

        def fn(routines: list[TeachRoutine]) -> TeachRoutine:
            if any(r.key == _fold(new) and r.key != key for r in routines):
                raise TeachError(f"A routine called {new} already exists.")
            for i, r in enumerate(routines):
                if r.key == key:
                    routines[i] = TeachRoutine(
                        new, r.template, r.target, r.variables, r.steps, r.created, r.runs, r.last_run
                    )
                    return routines[i]
            raise TeachError(f"No routine called {name.strip()}.")

        return self._change(fn)

    def clear(self) -> None:
        self._change(lambda routines: routines.clear())

    def record_run(self, name: str) -> None:
        key = _fold(name)

        def fn(routines: list[TeachRoutine]) -> None:
            for i, r in enumerate(routines):
                if r.key == key:
                    routines[i] = TeachRoutine(
                        r.name, r.template, r.target, r.variables, r.steps, r.created, r.runs + 1, time.time()
                    )

        self._change(fn)

    def match(self, text: str, routines: list[TeachRoutine] | None = None) -> Match | None:
        """The routine a request invokes and its values: by name ("do the
        weekly report for Omar") first, then by its template. Values are
        checked when bound (TeachRoutine.bind)."""
        t = _POLITE.sub("", " ".join(text.split())).strip().rstrip(".!?").strip()
        if not t:
            return None
        pool = sorted(self.safe_list() if routines is None else routines, key=lambda r: -len(r.name))
        for r in pool:
            name = r"\s+".join(re.escape(w) for w in r.name.split())
            if (m := re.match(_INVOKE.format(name=name), t, re.I)) and (m.group("verb") or _fold(t) == r.key):
                rest = (m.group("rest") or "").strip()
                if not rest:
                    return Match(r, {})
                if len(r.variables) == 1:
                    return Match(r, {r.variables[0].name: rest})
                if not r.variables:
                    continue  # "do backup for Omar" is not this routine
                if (p := r.pattern()) and (pm := p.match(t)):
                    return Match(r, {k: v.strip() for k, v in pm.groupdict().items()})
                return Match(r, {})  # asks for the values
        for r in sorted(pool, key=lambda r: -len(r.literal())):
            if (p := r.pattern()) and (m := p.match(t)):
                return Match(r, {k: v.strip() for k, v in m.groupdict().items()})
        return None
