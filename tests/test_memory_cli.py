"""`workforme memory --json` and `workforme routines --json`: what
WorkForMe.app's Settings run. One ASCII JSON object, exit 0 ok, 1 refused,
2 for a broken config."""

import json
import os
import sys

import pytest

from workforme.cli import main
from workforme.memory import FILE_NAME


# -------------------------------------------------------------------- CLI
@pytest.fixture
def cli(tmp_path, capsys):
    cfg = tmp_path / "config.toml"
    cfg.write_text(f"data_dir = '{tmp_path / 'data'}'\n", encoding="utf-8")

    def run(*argv):
        code = main(["memory", "--config", str(cfg), *argv])
        out = capsys.readouterr()
        return code, out.out, out.err

    return run


def test_cli_json_adds_edits_removes_and_refuses(cli, tmp_path):
    code, out, _ = cli("--json", "add-person", "John Smith", "--alias", "John", "--email", "john@example.com")
    got = json.loads(out)
    assert code == 0 and got["ok"] and got["enabled"] and got["id"].startswith("p_")
    assert got["people"][0]["aliases"] == ["John"] and out.isascii()
    code, out, _ = cli("--json", "edit", "John", "--org", "Acme", "--email", "")
    got = json.loads(out)
    assert code == 0 and got["people"][0]["org"] == "Acme" and got["people"][0]["email"] == ""
    code, out, _ = cli("--json", "add-fact", "my password is hunter2")
    got = json.loads(out)
    assert code == 1 and not got["ok"] and "never remembers" in got["error"] and got["facts"] == []
    code, out, _ = cli("--json", "add-fact", "I like tea")
    fact = json.loads(out)["facts"][0]["id"]
    assert json.loads(cli("--json", "remove", fact)[1])["facts"] == []
    assert json.loads(cli("--json", "disable")[1])["enabled"] is False
    assert json.loads(cli("--json", "enable")[1])["enabled"] is True
    assert cli("--json", "remove", "Nobody")[0] == 1
    assert cli("--json", "clear")[0] == 0 and not (tmp_path / "data" / FILE_NAME).exists()


def test_cli_text_lists_and_names_the_file(cli):
    assert cli("add-person", "Ann Lee", "--email", "ann@example.net")[1] == "remembered Ann Lee\n"
    code, out, _ = cli()
    assert code == 0 and "- Ann Lee; email ann@example.net" in out and FILE_NAME in out
    code, _, err = cli("add-fact", "the door code is 1234")
    assert code == 1 and "error:" in err


def test_cli_json_says_plainly_when_the_config_is_broken(tmp_path, capsys):
    broken = tmp_path / "config.toml"
    broken.write_text("data_dir = [\n", encoding="utf-8")
    code = main(["memory", "--config", str(broken), "--json", "list"])
    got = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 2 and not got["ok"] and got["people"] == [] and "config file has an error" in got["error"]


def test_cli_json_is_ascii_whatever_the_locale(tmp_path):
    import subprocess

    cfg = tmp_path / "config.toml"
    cfg.write_text(f"data_dir = '{tmp_path / 'data'}'\n", encoding="utf-8")
    env = dict(os.environ, PYTHONIOENCODING="ascii", LC_ALL="C")
    cmd = [sys.executable, "-m", "workforme.cli", "memory", "--config", str(cfg), "--json", "add-fact", "Café at 9 ☕"]
    done = subprocess.run(cmd, capture_output=True, env=env, timeout=60)
    assert done.returncode == 0, done.stderr.decode(errors="replace")
    line = done.stdout.strip().splitlines()[-1]
    assert line.isascii() and json.loads(line)["facts"][0]["text"] == "Café at 9 ☕"


# --------------------------------------------------------------- routines
@pytest.fixture
def routines_cli(tmp_path, capsys):
    cfg = tmp_path / "config.toml"
    cfg.write_text(f"data_dir = '{tmp_path / 'data'}'\n", encoding="utf-8")

    def run(*argv):
        code = main(["routines", "--config", str(cfg), *argv])
        out = capsys.readouterr()
        return code, out.out, out.err

    return run


def test_routines_cli_json_adds_renames_removes_and_refuses(routines_cli, tmp_path):
    code, out, _ = routines_cli(
        "--json", "add", "weekly report", "--template", "email the weekly report to {person}", "--person", "person"
    )
    got = json.loads(out)
    assert code == 0 and got["ok"] and got["name"] == "weekly report" and out.isascii()
    (r,) = got["routines"]
    assert r["variables"] == [{"name": "person", "kind": "person", "example": ""}]
    assert r["steps"] == [{"action": "plan"}] and r["summary"] == "planned again each time"
    assert r["usage"] == "“do weekly report for person”"
    got = json.loads(routines_cli("--json", "rename", "weekly report", "friday report")[1])
    assert [r["name"] for r in got["routines"]] == ["friday report"]
    for bad in (
        ("add", "x", "--template", "{text}"),  # no words of its own
        ("add", "x", "--template", "log in with my password {text}"),
        ("add", "x", "--template", "email {a}", "--person", "b"),
        ("remove", "nope"),
        ("rename", "nope", "other"),
    ):
        code, out, _ = routines_cli("--json", *bad)
        got = json.loads(out)
        assert code == 1 and not got["ok"] and got["error"] and len(got["routines"]) == 1, bad
    assert routines_cli("--json", "remove", "Friday Report")[0] == 0
    assert not (tmp_path / "data" / "routines.json").exists()


def test_routines_cli_text(routines_cli):
    code, out, _ = routines_cli()
    assert code == 0 and "no routines yet" in out
    assert routines_cli("add", "inbox", "--template", "open the inbox")[1] == "saved inbox: say “do inbox”\n"
    code, out, _ = routines_cli("list")
    assert "- inbox: open the inbox" in out and "planned again each time" in out
    assert routines_cli("clear")[1] == "removed every routine\n"


def test_routines_cli_json_says_plainly_when_the_config_is_broken(tmp_path, capsys):
    broken = tmp_path / "config.toml"
    broken.write_text("data_dir = [\n", encoding="utf-8")
    code = main(["routines", "--config", str(broken), "--json"])
    got = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 2 and not got["ok"] and got["routines"] == [] and "config file has an error" in got["error"]


def test_the_apps_argument_lists_parse_as_meant():
    """The exact lists MemoryModel.swift and RoutinesModel.swift build
    (MemoryRoutinesModelTests.swift): a value or name that starts with "-"
    stays a value, "" clears a field."""
    from workforme.cli import build_parser

    def parse(*argv):
        return build_parser().parse_args(list(argv))

    a = parse("memory", "--json", "add-person", "--alias=J", "--email=j@example.net", "--", "-John")
    assert (a.memory_cmd, a.name, a.aliases, a.email) == ("add-person", "-John", ["J"], "j@example.net")
    a = parse("memory", "--json", "edit", "--name=John Smith", "--no-aliases", "--org=", "--", "p_1")
    assert (a.key, a.new_name, a.no_aliases, a.org, a.email) == ("p_1", "John Smith", True, "", None)
    assert parse("memory", "--json", "add-fact", "--", "-x").text == "-x"
    assert parse("memory", "--json", "disable").memory_cmd == "disable"
    a = parse("routines", "--json", "add", "--template=email {person}", "--person=person", "--", "-x")
    assert (a.name, a.template, a.person) == ("-x", "email {person}", ["person"])
    a = parse("routines", "--json", "rename", "--", "a", "-b")
    assert (a.name, a.new_name) == ("a", "-b")
