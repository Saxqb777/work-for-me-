"""Browser pairings (browser/store.py) and `workforme browser --json`."""

import json
import os
import stat
import sys

import pytest

from workforme.browser import store as store_mod
from workforme.browser.store import (
    CODE_LEN,
    MAX_CODE_ATTEMPTS,
    MAX_DEVICES,
    BrowserStore,
    BrowserStoreError,
    normalize_code,
    shown_code,
)

EXT = "chrome-extension://" + "a" * 32
OTHER = "chrome-extension://" + "b" * 32


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def make(tmp_path, clock=None):
    return BrowserStore.in_data_dir(tmp_path, clock=clock or Clock())


def test_code_trades_once_for_a_token_bound_to_its_origin(tmp_path):
    s = make(tmp_path)
    code, _ = s.start_pairing()
    assert len(code) == CODE_LEN and s.status()["pairing"]["expires_in"] == 300
    token = s.pair(shown_code(code).lower(), EXT, "Google Chrome on this Mac")  # dashes and case do not matter
    device = s.check_token(token, EXT)
    assert device and device.name == "Google Chrome on this Mac"
    assert s.check_token(token, OTHER) is None  # another extension cannot use it
    assert s.check_token(token + "x", EXT) is None
    with pytest.raises(BrowserStoreError, match="no pairing code"):
        s.pair(code, EXT, "again")  # used up
    raw = (tmp_path / "browser.json").read_text()
    assert token not in raw and code not in raw  # only hashes are stored
    assert s.status()["pairing"] is None


def test_wrong_codes_burn_the_code_and_expiry_ends_it(tmp_path):
    clock = Clock()
    s = make(tmp_path, clock)
    code, _ = s.start_pairing()
    for _ in range(MAX_CODE_ATTEMPTS - 1):
        with pytest.raises(BrowserStoreError, match="not right"):
            s.pair("ZZZZZZZZ", EXT, "x")
    with pytest.raises(BrowserStoreError, match="not right"):
        s.pair("ZZZZZZZZ", EXT, "x")
    with pytest.raises(BrowserStoreError, match="no pairing code"):
        s.pair(code, EXT, "x")  # gone after too many tries, even the right one
    code, _ = s.start_pairing()
    clock.t += 301
    with pytest.raises(BrowserStoreError, match="no pairing code"):
        s.pair(code, EXT, "x")


def test_pairing_needs_an_extension_origin(tmp_path):
    s = make(tmp_path)
    code, _ = s.start_pairing()
    for origin in ("https://example.com", "chrome-extension://short", "", None):
        with pytest.raises(BrowserStoreError, match="origin"):
            s.pair(code, origin, "x")


def test_repairing_replaces_the_device_and_unpair_revokes(tmp_path):
    s = make(tmp_path)
    first = s.pair(s.start_pairing()[0], EXT, "one")
    second = s.pair(s.start_pairing()[0], EXT, "two")
    assert s.check_token(first, EXT) is None and s.check_token(second, EXT).name == "two"
    other = s.pair(s.start_pairing()[0], OTHER, "edge")
    devices = s.status()["devices"]
    assert [d["name"] for d in devices] == ["two", "edge"]
    assert all("token_hash" not in d and "origin" not in d for d in devices)
    dev = s.check_token(other, OTHER)
    assert s.paired(dev.id, dev.token_hash)
    version = s.version()
    assert s.unpair(dev.id) == 1 and s.version() != version
    assert not s.paired(dev.id, dev.token_hash) and s.check_token(other, OTHER) is None
    assert s.unpair() == 1 and s.status()["devices"] == []


def test_two_changes_in_one_clock_tick_are_both_seen(tmp_path):
    s = make(tmp_path)
    token = s.pair(s.start_pairing()[0], EXT, "one")
    version, tick = s.version(), s.path.stat().st_mtime_ns
    assert s.unpair(s.check_token(token, EXT).id) == 1
    os.utime(s.path, ns=(tick, tick))
    assert s.version() != version


def test_at_most_max_devices(tmp_path):
    s = make(tmp_path)
    for i in range(MAX_DEVICES):
        s.pair(s.start_pairing()[0], "chrome-extension://" + chr(ord("a") + i) * 32, f"b{i}")
    with pytest.raises(BrowserStoreError, match="at most"):
        s.start_pairing()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_file_is_private(tmp_path):
    s = make(tmp_path)
    s.start_pairing()
    assert stat.S_IMODE(os.stat(tmp_path / "browser.json").st_mode) == 0o600


def test_a_broken_file_is_an_error_not_a_reset(tmp_path):
    (tmp_path / "browser.json").write_text("{not json")
    with pytest.raises(BrowserStoreError):
        make(tmp_path).status()
    (tmp_path / "browser.json").write_text(json.dumps({"version": 9}))
    with pytest.raises(BrowserStoreError):
        make(tmp_path).status()


def test_codes(tmp_path):
    assert normalize_code(" abcd-efgh ") == "ABCDEFGH" and shown_code("ABCDEFGH") == "ABCD-EFGH"
    assert set(store_mod.CODE_ALPHABET).isdisjoint("01IOL")  # nothing to misread


def run_cli(capsys, monkeypatch, tmp_path, *args):
    from workforme.cli import main

    monkeypatch.setenv("WORKFORME_DATA_DIR", str(tmp_path))
    try:
        code = main(["browser", "--json", *args])
    except SystemExit as exc:
        code = exc.code
    out = capsys.readouterr().out.strip().splitlines()[-1]
    assert out.isascii()
    return code, json.loads(out)


def test_cli_json_pair_status_unpair(capsys, monkeypatch, tmp_path):
    code, out = run_cli(capsys, monkeypatch, tmp_path, "pair")
    assert code == 0 and out["ok"] and len(out["code"]) == 9 and out["expires_in"] == 300
    BrowserStore.in_data_dir(tmp_path).pair(out["code"], EXT, "Chrome")
    code, out = run_cli(capsys, monkeypatch, tmp_path, "status")
    assert code == 0 and [d["name"] for d in out["devices"]] == ["Chrome"] and out["devices"][0]["connected"]
    code, out = run_cli(capsys, monkeypatch, tmp_path, "unpair", "nope")
    assert code == 1 and not out["ok"] and "no paired browser" in out["error"]
    code, out = run_cli(capsys, monkeypatch, tmp_path, "unpair")
    assert code == 0 and out["removed"] == 1 and out["devices"] == []


def test_cli_json_reports_a_config_error(capsys, monkeypatch, tmp_path):
    from workforme import config
    from workforme.cli import main

    monkeypatch.setattr(config, "CONFIG_PATHS", [tmp_path / "absent.toml"])
    monkeypatch.setenv("WORKFORME_MAX_TURNS", "abc")
    assert main(["browser", "--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False and "WORKFORME_MAX_TURNS" in payload["error"]
