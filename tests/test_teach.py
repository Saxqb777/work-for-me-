"""Teach mode without a screen or a model: what a finished task records, how
it generalizes into a routine with variables, how a request finds it, and
that every replayed step is checked again on the live element table."""

import json

import pytest

from workforme.commands import Command, parse_line
from workforme.memory import MemoryBook
from workforme.tasks.teach import (
    FILE_NAME,
    MAX_ROUTINES,
    Lesson,
    RoutineBook,
    TeachError,
    TeachRecorder,
    TeachRoutine,
    TeachStep,
    Variable,
    generalize,
    parse_command,
)

from test_routine_steps import SEND, table

COMPOSE = dict(n=6, role="AXButton", title="Compose", x=4, y=70, w=30, h=16)
TO = dict(n=4, role="AXTextField", title="To", x=4, y=30, w=80, h=16)
SUBJECT = dict(n=5, role="AXTextField", title="Subject", x=4, y=50, w=80, h=16)
SEARCH = dict(n=1, role="AXSearchField", placeholder="Search", x=4, y=10, w=80, h=16)
FIND = dict(n=2, role="AXButton", title="Find", x=90, y=10, w=30, h=16)
MAIL = (COMPOSE, TO, SUBJECT, SEND)


def command(line, *elements):
    cmd = parse_line(line, width=128, height=96, elements=table(*elements))
    assert isinstance(cmd, Command)
    return cmd


@pytest.fixture
def memory(tmp_path):
    book = MemoryBook.in_data_dir(tmp_path)
    book.add_person("Maria Lopez", aliases=["Maria"], email="maria@example.com")
    book.add_person("Omar Khan", email="omar@example.com")
    return book


def mail_lesson(memory, request="send the weekly report to Maria"):
    rec = TeachRecorder(request, "FixtureApp", people=memory.read().people)
    for line in ("press #6", 'type #4 "maria@example.com"', 'type #5 "weekly report"', "press #3"):
        rec.acknowledge(command(line, *MAIL))
    return rec.lesson("done")


def search_lesson(word="Jev"):
    rec = TeachRecorder(f"search for {word}", "FixtureApp")
    rec.acknowledge(command(f'type #1 "{word}"', SEARCH))
    rec.acknowledge(command("press #2", FIND))
    return rec.lesson("done")


# -------------------------------------------------------------- recording
def test_a_typed_span_of_the_request_becomes_a_variable():
    lesson = search_lesson()
    assert [s.payload() for s in lesson.steps] == [
        dict(action="type", role="AXSearchField", label="Search", var="search"),
        dict(action="press", role="AXButton", label="Find"),
    ]
    routine = generalize(lesson, "find")
    assert routine.template == "search for {search}"
    assert routine.variables == (Variable("search", "text", "Jev"),)
    encoded = json.dumps(routine.payload())
    assert "#" not in encoded and "table" not in encoded  # no element numbers or raw lines


def test_a_memory_contact_becomes_a_person_and_the_name_fixes_its_own_words(memory):
    routine = generalize(mail_lesson(memory), "weekly report", memory.read())
    assert routine.template == "send the weekly report to {person}"
    assert routine.variables == (Variable("person", "person", "Maria"),)
    assert [s.payload() for s in routine.steps] == [
        dict(action="press", role="AXButton", label="Compose"),
        dict(action="type", role="AXTextField", label="To", var="person", contact="email"),
        dict(action="type", role="AXTextField", label="Subject", text="weekly report"),
        dict(action="press", role="AXButton", label="Send"),
    ]
    assert "maria@example.com" not in json.dumps(routine.payload())  # looked up again on each run


def test_the_models_own_words_end_the_recording_there():
    rec = TeachRecorder("reply to Ann that I am late", "FixtureApp")
    rec.acknowledge(command("press #6", COMPOSE))
    rec.acknowledge(command('type #5 "Sorry, running ten minutes late!"', SUBJECT))
    rec.acknowledge(command("press #3", SEND))  # never recorded after the plan step
    assert [s.action for s in rec.lesson("done").steps] == ["press", "plan"]


@pytest.mark.parametrize(
    "field",
    [
        dict(role="AXSecureTextField"),
        dict(title="Password"),
        dict(title="Email"),  # a login field, not a recipient
        dict(help="Account PIN"),
        dict(dialog="Sign in"),
    ],
)
def test_typing_into_a_sensitive_field_is_never_recorded(field):
    rec = TeachRecorder("search for Jev", "FixtureApp")
    rec.acknowledge(command('type #1 "Jev"', {**SEARCH, **field}))
    assert [s.action for s in rec.lesson("done").steps] == ["plan"]


def test_coordinates_shortcuts_dictation_and_unknown_focus_hand_back_to_the_planner():
    for line, elements in (
        ("click 5 80", ()),
        ("press cmd+v", ()),
        ('type "Jev"', ()),
        ("scroll 10 10 0 3", ()),
    ):
        rec = TeachRecorder("search for Jev", "FixtureApp")
        rec.acknowledge(command(line, *elements))
        assert [s.action for s in rec.steps] == ["plan"], line
    rec = TeachRecorder("search for Jev", "FixtureApp")
    rec.acknowledge(command("click 92 11"), hit=FIND)  # a left click on a named element is a press
    rec.acknowledge(command("press return"))
    assert [s.payload() for s in rec.steps] == [
        dict(action="press", role="AXButton", label="Find"),
        dict(action="key", key="return"),
    ]


@pytest.mark.parametrize("status", ["asked", "stopped", "error", "timeout"])
def test_only_finished_tasks_teach(status):
    rec = TeachRecorder("search for Jev")
    assert rec.lesson(status) is None and rec.lesson("done") is not None


@pytest.mark.parametrize("request_", ["log in with password hunter2", "pay card 4111 1111 1111 1111", "x" * 600])
def test_a_secret_or_huge_request_never_teaches(request_):
    assert TeachRecorder(request_).lesson("done") is None


def test_without_steps_names_and_quotes_become_variables(memory):
    lesson = Lesson('email Omar Khan "running late"', "", (), ())
    routine = generalize(lesson, "late note", memory.read())
    assert routine.template == 'email {person} "{text}"'
    assert [v.name for v in routine.variables] == ["person", "text"]
    assert routine.steps == (TeachStep("plan"),) and routine.summary() == "planned again each time"


@pytest.mark.parametrize("name", ["", "   ", "1234", "my password hunter2", "x" * 70, "a/b"])
def test_routine_names_are_plain_words(name):
    with pytest.raises(TeachError):
        generalize(search_lesson(), name)


# ------------------------------------------------------------------ match
@pytest.fixture
def routines(tmp_path, memory):
    book = RoutineBook.in_data_dir(tmp_path)
    book.add(generalize(mail_lesson(memory), "weekly report", memory.read()))
    book.add(generalize(search_lesson(), "find"))
    return book


def test_a_request_finds_its_routine_by_name_or_by_template(routines):
    assert routines.match("do the weekly report for Omar Khan").values == {"person": "Omar Khan"}
    assert routines.match("Please run the weekly report routine for Omar.").values == {"person": "Omar"}
    assert routines.match("send the weekly report to Omar").values == {"person": "Omar"}
    assert routines.match("Search for Lisbon flights.").values == {"search": "Lisbon flights"}
    assert routines.match("weekly report").values == {}  # the bare name: asks for the value
    # Not a routine: no verb before a name, or a different sentence.
    assert routines.match("weekly report for Omar") is None
    assert routines.match("report to Omar") is None
    assert routines.match("find the file") is None
    assert routines.match("search") is None


def test_a_short_template_never_matches_every_request(tmp_path):
    book = RoutineBook.in_data_dir(tmp_path)
    book.add(TeachRoutine("echo", "say {text}", variables=(Variable("text"),), steps=(TeachStep("plan"),)))
    assert book.match("say hello") is None  # too few words of its own: only by name
    assert book.match("do echo for hello").values == {"text": "hello"}


def test_a_routine_without_values_never_swallows_more_words(tmp_path):
    book = RoutineBook.in_data_dir(tmp_path)
    book.add(TeachRoutine("backup", "back up my documents folder", steps=(TeachStep("plan"),)))
    assert book.match("run backup").values == {}
    assert book.match("run backup for Omar") is None


# ------------------------------------------------------------------- bind
def test_bind_fills_values_and_looks_contacts_up_again(routines, memory):
    r = routines.get("weekly report")
    filled = r.bind({"person": "Omar"}, memory.read())
    assert filled.request == "send the weekly report to Omar"
    assert [(b.action, b.value) for b in filled.steps] == [
        ("press", ""),
        ("type", "omar@example.com"),
        ("type", ""),
        ("press", ""),
    ]
    # An address said aloud is typed as said; an unknown name goes to the planner.
    assert r.bind({"person": "zed@example.org"}, memory.read()).steps[1].value == "zed@example.org"
    assert [b.action for b in r.bind({"person": "Zed"}, memory.read()).steps] == ["press", "plan"]
    # Memory off: no contacts at all.
    assert [b.action for b in r.bind({"person": "Omar"}, None).steps] == ["press", "plan"]


def test_bind_asks_for_a_missing_value_and_which_person(routines, memory):
    r = routines.get("weekly report")
    with pytest.raises(TeachError, match="Say it like “do weekly report for Maria”"):
        r.bind({}, memory.read())
    memory.add_person("Omar Ali", email="oali@example.org")
    with pytest.raises(TeachError, match="Which Omar: Omar Khan or Omar Ali"):
        r.bind({"person": "Omar"}, memory.read())


@pytest.mark.parametrize("value", ["my password hunter2", "4111 1111 1111 1111", "the wifi code 4455", "x" * 200])
def test_bind_never_types_a_secret(routines, value):
    with pytest.raises(TeachError):
        routines.get("find").bind({"search": value}, None)


# ----------------------------------------------------- replay revalidation
def test_each_step_resolves_again_on_the_live_table(routines, memory):
    filled = routines.get("weekly report").bind({"person": "Omar"}, memory.read())
    live = table(dict(COMPOSE, n=9), dict(TO, n=10), dict(SUBJECT, n=11), dict(SEND, n=12), seq=2)
    cmds = [b.resolve(live, filled.request) for b in filled.steps]
    assert [c.raw for c in cmds] == ["press #9", 'type #10 "omar@example.com"', 'type #11 "weekly report"', "press #12"]
    assert all(c.args["table"] == "table2" for c in cmds)


@pytest.mark.parametrize(
    "live",
    [
        table(),
        table(dict(TO, title="Cc")),  # renamed
        table(TO, dict(TO, n=7)),  # two of them
        table(dict(TO, enabled=False)),
        table(dict(TO, dialog="Discard draft?")),
        table(dict(TO, role="AXSecureTextField")),
        table(dict(TO, help="Password")),  # the same field, now asking for a password
        table(TO, truncated=True),
    ],
)
def test_a_step_that_no_longer_matches_hands_off(routines, memory, live):
    filled = routines.get("weekly report").bind({"person": "Omar"}, memory.read())
    assert filled.steps[1].resolve(live, filled.request) is None


# ---------------------------------------------------------------- storage
def test_saved_routines_round_trip_and_are_owner_only(routines, tmp_path):
    import os

    again = RoutineBook.in_data_dir(tmp_path).list()
    assert [r.name for r in again] == ["weekly report", "find"]
    if os.name == "posix":
        assert (tmp_path / FILE_NAME).stat().st_mode & 0o777 == 0o600
    assert routines.add(generalize(search_lesson("Rome"), "Find")) is False  # same name: updated
    assert routines.get("find").variables[0].example == "Rome"
    assert routines.rename("find", "look up").name == "look up"
    with pytest.raises(TeachError, match="already exists"):
        routines.rename("look up", "Weekly Report")
    routines.record_run("look up")
    assert routines.get("look up").runs == 1 and routines.get("look up").last_run > 0
    assert routines.remove("look up").name == "look up" and routines.remove("look up") is None
    routines.clear()
    assert not (tmp_path / FILE_NAME).exists()


def test_at_most_max_routines(tmp_path):
    book = RoutineBook.in_data_dir(tmp_path)
    for i in range(MAX_ROUTINES):
        book.add(
            TeachRoutine(f"task {chr(97 + i % 26)}{chr(97 + i // 26)}", "open the inbox", steps=(TeachStep("plan"),))
        )
    with pytest.raises(TeachError, match="at most"):
        book.add(TeachRoutine("one more", "open the inbox", steps=(TeachStep("plan"),)))


def row(**steps_and_more):
    base = dict(
        name="weekly report",
        template="send the weekly report to {person}",
        variables=[dict(name="person", kind="person")],
        steps=[dict(action="type", role="AXTextField", label="To", var="person", contact="email")],
    )
    return {**base, **steps_and_more}


@pytest.mark.parametrize(
    "bad",
    [
        row(steps=[dict(action="type", role="AXTextField", label="To", var="person", contact="email", line="type #1")]),
        row(steps=[dict(action="type", role="AXTextField", label="Password", var="person", contact="email")]),
        row(steps=[dict(action="type", role="AXTextField", label="To", text="hunter2 not in template")]),
        row(steps=[dict(action="key", key="cmd+q")]),
        row(steps=[dict(action="plan"), dict(action="press", role="AXButton", label="Send")]),
        row(steps=[dict(action="press", role="AXWindow", label="Main")]),
        row(steps=[dict(action="press", role="AXButton", label="Send", x=10, y=20)]),
        row(template="send the weekly report"),  # a variable without a slot
        row(template="{person} {person}"),
        row(variables=[dict(name="person", kind="secret")]),
    ],
)
def test_a_hand_edited_routine_cannot_smuggle_commands_or_secrets(tmp_path, bad):
    with pytest.raises((ValueError, TypeError)):
        TeachRoutine.read(bad)
    book = RoutineBook.in_data_dir(tmp_path)
    book.path.write_text(json.dumps(dict(version=1, routines=[bad, row(name="good one")])), encoding="utf-8")
    assert [r.name for r in book.list()] == ["good one"]


# --------------------------------------------------------------- commands
@pytest.mark.parametrize(
    "text, kind, name, sure",
    [
        # "save that as ..." could be a Save dialog: a teach command only right after a task
        ("save that as weekly report", "save", "weekly report", False),
        ("Please remember this as the weekly report.", "save", "weekly report", True),
        ("save it as a routine called morning check", "save", "morning check", True),
        ("save this routine as morning check", "save", "morning check", True),
        ("forget the weekly report routine", "forget", "weekly report", True),
        ("delete routine weekly report", "forget", "weekly report", True),
        ("list my routines", "list", "", True),
        ("what routines do you know?", "list", "", True),
    ],
)
def test_teach_commands(text, kind, name, sure):
    cmd = parse_command(text)
    assert (cmd.kind, cmd.name, cmd.sure) == (kind, name, sure)


@pytest.mark.parametrize(
    "text",
    [
        "save this file",
        "save this as a PDF",
        "save it as draft",
        "save that as report.docx",
        "save this as Q3 notes",  # Save As, with a file name
        "keep it as draft notes",
        "name this folder Projects",
        "call that number",
    ],
)
def test_app_tasks_that_sound_like_teach_commands_are_tasks(text):
    assert parse_command(text) is None
