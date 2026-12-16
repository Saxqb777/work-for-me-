"""Skill packs: built-in notes about one app reach the model only in that app,
can be turned off one by one, and never weaken safety."""

import asyncio
import json
import re
import sys

import pytest

from workforme import actions, skills
from workforme.act.keys import parse_combo
from workforme.brain.prompt import build_context
from workforme.cli import main
from workforme.config import Config
from workforme.server.session import Session
from workforme.skills import MAX_CHARS, MAX_LINES, MAX_PACKS_PER_TURN, SkillPacks, SkillsError
from workforme.types import Frame

from test_brain import make


@pytest.fixture
def store(tmp_path):
    return SkillPacks.in_data_dir(tmp_path / "data")


# ------------------------------------------------------------------ packs
def test_the_requested_packs_ship():
    ids = {p.id for p in skills.builtin()}
    assert ids == {
        "gmail", "slack", "teams", "excel", "google-sheets", "outlook", "notion", "figma", "vscode", "finder",
        "safari", "chrome",
    }  # fmt: skip


def test_every_pack_is_short_plain_text():
    for p in skills.builtin():
        assert 1 <= len(p.lines) and len(p.lines) + len(p.action_lines) <= MAX_LINES, p.id
        for line in p.lines + p.action_lines:
            assert line.isprintable() and len(line) <= MAX_CHARS and "```" not in line, (p.id, line)
        assert p.apps or p.web, p.id


def test_every_shortcut_a_pack_names_is_a_key_the_grammar_knows():
    combo = re.compile(r"\b((?:cmd|control|option|shift)(?:\+[^\s,.;:()]+|\+[.,/\[\]`=-])+)")
    seen = 0
    for p in skills.builtin():
        for line in p.lines:
            for c in combo.findall(line):
                seen += 1
                assert parse_combo(c.rstrip(".")) is not None, (p.id, c)
    assert seen > 40


def test_pack_lines_never_name_an_action_that_does_not_exist():
    for p in skills.builtin():
        assert not any("action " in line for line in p.lines), p.id  # actions only in action_lines
        for line in p.action_lines:
            for name in re.findall(r"\baction ([a-z]+(?:\.[a-z_]+)+)", line):
                assert actions.spec(name) is not None, (p.id, name)


def test_packs_never_mention_turning_confirmations_off():
    for p in skills.builtin():
        text = " ".join(p.lines + p.action_lines).lower()
        assert "confirmation" not in text and "without asking" not in text, p.id


def test_a_broken_pack_file_is_refused():
    with pytest.raises(SkillsError):
        skills._pack({"id": "x", "lines": ["one\ttab"]})
    with pytest.raises(SkillsError):
        skills._pack({"id": "x", "lines": ["ok"], "action_lines": ["action terminal.run does things"]})
    with pytest.raises(SkillsError):
        skills._pack({"id": "Bad Id", "lines": ["ok"]})
    with pytest.raises(SkillsError):
        skills._pack({"id": "x", "lines": []})


# --------------------------------------------------------------- matching
def names(packs):
    return [p.id for p in packs]


def test_a_native_pack_is_for_its_app_only(store):
    assert names(store.matching("Slack")) == ["slack"]
    assert names(store.matching("slack.app")) == ["slack"]
    assert names(store.matching("Microsoft Excel")) == ["excel"]
    assert names(store.matching("Code")) == ["vscode"]
    assert store.matching("Slack Helper") == [] and store.matching("Mailspring") == []
    assert store.matching(None) == [] and store.matching("") == []


def test_a_web_pack_needs_a_browser_and_its_name_in_the_task(store):
    assert names(store.matching("Safari", "archive the newsletter in Gmail")) == ["gmail", "safari"]
    assert names(store.matching("Google Chrome", "fill the Google Sheets budget")) == ["google-sheets", "chrome"]
    assert names(store.matching("Safari", "buy bed sheets")) == ["safari"]
    assert names(store.matching("Slack", "paste the gmail link")) == ["slack"]  # not a browser
    assert names(store.matching("Firefox", "check gmail")) == ["gmail"]  # no Firefox pack
    assert names(store.matching("Safari", "gmailish")) == ["safari"]  # a word, not a substring


def test_at_most_two_packs_and_the_web_app_first(store):
    got = store.matching("Google Chrome", "copy the gmail table into a spreadsheet")
    assert len(got) == MAX_PACKS_PER_TURN and names(got) == ["gmail", "google-sheets"]


def test_action_lines_only_for_a_client_that_runs_actions(store):
    ((_, without),) = store.for_app("Finder")
    ((_, with_actions),) = store.for_app("Finder", actions=True)
    assert not any("action " in line for line in without)
    assert any("action finder.reveal" in line for line in with_actions)


# ------------------------------------------------------------------ state
def test_packs_are_on_until_turned_off_and_back_on(store):
    assert all(p["enabled"] for p in store.listing())
    store.set_enabled("slack", False)
    assert store.matching("Slack") == []
    assert json.loads(store.path.read_text()) == {"version": 1, "disabled": ["slack"]}
    if sys.platform != "win32":  # POSIX modes; Windows reports 0o666
        assert (store.path.stat().st_mode & 0o777) == 0o600
    assert {p["id"]: p["enabled"] for p in store.listing()}["slack"] is False
    store.set_enabled("slack", True)
    assert names(store.matching("Slack")) == ["slack"]
    assert not store.path.exists()  # nothing off: no file


def test_an_unknown_pack_is_refused(store):
    with pytest.raises(SkillsError, match="no skill pack 'nope'"):
        store.set_enabled("nope", False)


def test_an_unreadable_state_file_sends_no_pack_and_is_never_overwritten(store):
    store.path.parent.mkdir(parents=True)
    store.path.write_text("{not json", encoding="utf-8")
    assert store.matching("Slack") == []
    with pytest.raises(SkillsError):
        store.set_enabled("slack", False)
    assert store.path.read_text(encoding="utf-8") == "{not json"


# ------------------------------------------------------------------ prompt
def context_with(skill_packs, app_notes=None):
    frame = Frame(b"\xff\xd8jpeg", 1280, 800, 0.0)
    return build_context(
        task="reply",
        frame=frame,
        turn=1,
        max_turns=3,
        held="none",
        confirmed=[],
        feedback=[],
        app_notes=app_notes,
        skill_packs=skill_packs,
    )


def test_the_context_lists_a_pack_under_its_app_and_keeps_safety_first(store):
    ctx = context_with(store.for_app("Slack"))
    assert "Work For Me's notes for Slack" in ctx and "never override the safety rules" in ctx
    assert "- Jump to a channel or a person: cmd+k, type the name, return." in ctx
    assert "Work For Me's notes" not in context_with(None) and "Work For Me's notes" not in context_with([])


def test_the_model_sees_a_pack_only_while_its_app_is_in_front(store):
    fronts = ["Slack", "Notes"]
    brain, provider, _, _ = make(["click 5 5\n", 'done "ok"\n'])
    brain.skills = store
    brain.frontmost_app = lambda: fronts.pop(0) if len(fronts) > 1 else fronts[0]
    logged = []
    brain._log = lambda type_, **fields: logged.append((type_, fields))
    assert asyncio.run(brain.run("reply to Anna")).status == "done"
    first, second = (c["messages"][1].content for c in provider.calls)
    assert "notes for Slack" in first and "notes for Slack" not in second
    turns = [f for t, f in logged if t == "turn"]
    assert turns[0]["skill_packs"] == ["Slack"] and turns[1]["skill_packs"] == []
    assert "cmd+k" not in turns[0]["context"]  # the log names the pack, not its text


def session(tmp_path, **cfg):
    return Session(Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path / "data"), **cfg))


def test_the_session_brain_gets_the_packs_unless_the_config_turns_them_off(tmp_path):
    s = session(tmp_path)
    try:
        assert s.brain().skills.path == tmp_path / "data" / "skills.json"
    finally:
        s.tasks.close()
    s = session(tmp_path, skill_packs=False)
    try:
        assert s.brain().skills is None
    finally:
        s.tasks.close()


# --------------------------------------------------------------------- CLI
@pytest.fixture
def cli(tmp_path, capsys):
    cfg = tmp_path / "config.toml"
    cfg.write_text(f"data_dir = '{tmp_path / 'data'}'\n", encoding="utf-8")

    def run(*argv):
        code = main(["skills", "--config", str(cfg), *argv])
        out = capsys.readouterr()
        return code, out.out, out.err

    return run


def test_cli_json_lists_turns_off_and_on(cli):
    code, out, _ = cli("--json")
    got = json.loads(out)
    assert code == 0 and got["ok"] and got["error"] is None and got["enabled"] is True
    assert {p["id"] for p in got["packs"]} == {p.id for p in skills.builtin()}
    # The shape SkillPacks.Answer (app/Sources/WorkForMeCore/SkillPacks.swift) decodes.
    assert set(got) == {"ok", "error", "packs", "enabled"}
    assert all(set(p) == {"id", "name", "apps", "web", "enabled"} for p in got["packs"])
    code, out, _ = cli("--json", "disable", "gmail")
    got = json.loads(out)
    assert code == 0 and {p["id"]: p["enabled"] for p in got["packs"]}["gmail"] is False
    code, out, _ = cli("--json", "enable", "gmail")
    assert code == 0 and all(p["enabled"] for p in json.loads(out)["packs"])
    code, out, _ = cli("--json", "disable", "nope")
    got = json.loads(out)
    assert code == 1 and not got["ok"] and "no skill pack" in got["error"] and got["packs"]
    assert out.isascii() and out.count("\n") == 1


def test_cli_text_listing(cli):
    cli("disable", "slack")
    code, out, _ = cli()
    assert code == 0 and "off  slack" in out and "on   gmail" in out


def test_cli_json_says_plainly_when_the_config_is_broken(tmp_path, capsys):
    broken = tmp_path / "broken.toml"
    broken.write_text("data_dir = [", encoding="utf-8")
    code = main(["skills", "--config", str(broken), "--json", "list"])
    got = json.loads(capsys.readouterr().out)
    assert code == 2 and not got["ok"] and "config file has an error" in got["error"]
