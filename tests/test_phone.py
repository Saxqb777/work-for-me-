"""The phone remote: off by default, home network only, one-time pairing
codes, a revocable token per device, every request checked (address, host,
token, origin, size, rate), confirmations answered like the app's, and no
screen unless the owner turned the preview on."""

import asyncio
import json
import os
import ssl
import stat
import sys
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from workforme.cli import main
from workforme.phone import tls
from workforme.phone.server import (
    BAD_AUTH_LIMIT,
    Bucket,
    PhoneController,
    Remote,
    make_app,
    private_address,
    snapshot,
)
from workforme.phone.store import CODE_TRIES, IDLE_OFF_S, MAX_DEVICES, PhoneError, PhoneStore

HOST, PORT = "192.168.1.20", 8766
ORIGIN = f"https://{HOST}:{PORT}"
NOW = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def store(tmp_path):
    return PhoneStore.in_data_dir(tmp_path / "data")


# ------------------------------------------------------------------ store
def test_off_by_default_and_pairing_needs_it_on(store):
    assert store.state()["enabled"] is False
    with pytest.raises(PhoneError, match="turn the phone remote on"):
        store.start_pairing()
    with pytest.raises(PhoneError, match="turn the phone remote on"):
        store.set_preview(True)


def test_a_code_pairs_one_device_once_and_only_hashes_are_stored(store):
    store.set_enabled(True, NOW)
    code = store.start_pairing(NOW)
    assert len(code) == 8 and code.isdigit()
    device, token = store.pair(code, "Sam's iPhone", NOW)
    assert len(token) >= 40 and device["name"] == "Sam's iPhone"
    text = store.path.read_text()
    assert code not in text and token not in text
    if sys.platform != "win32":  # POSIX modes; Windows reports 0o666
        assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
    assert store.device_for(token)["id"] == device["id"]
    with pytest.raises(PhoneError, match="no pairing code"):
        store.pair(code, "again", NOW)  # single use
    store.revoke(device["id"])
    assert store.device_for(token) is None


def test_wrong_and_expired_codes(store):
    store.set_enabled(True, NOW)
    code = store.start_pairing(NOW)
    wrong = "0" * 8 if code != "0" * 8 else "1" * 8
    for _ in range(CODE_TRIES - 1):
        with pytest.raises(PhoneError, match="not right"):
            store.pair(wrong, "x", NOW)
    with pytest.raises(PhoneError, match="too many"):
        store.pair(wrong, "x", NOW)
    with pytest.raises(PhoneError, match="no pairing code"):
        store.pair(code, "x", NOW)  # the right code is gone too
    code = store.start_pairing(NOW)
    with pytest.raises(PhoneError, match="expired"):
        store.pair(code, "x", NOW + timedelta(minutes=6))


def test_turning_it_off_disables_every_token_and_the_preview(store):
    store.set_enabled(True, NOW)
    _, token = store.pair(store.start_pairing(NOW), "x", NOW)
    store.set_preview(True)
    store.set_enabled(False, NOW)
    assert store.device_for(token) is None
    assert store.state()["preview"] is False
    store.set_enabled(True, NOW)
    assert store.device_for(token) is not None  # still paired, usable again once on


def test_device_cap_and_idle_off(store):
    store.set_enabled(True, NOW)
    for i in range(MAX_DEVICES):
        store.pair(store.start_pairing(NOW), f"p{i}", NOW)
    with pytest.raises(PhoneError, match=f"at most {MAX_DEVICES}"):
        store.start_pairing(NOW)
    assert store.idle_off(NOW + timedelta(seconds=IDLE_OFF_S - 1)) is False
    assert store.idle_off(NOW + timedelta(seconds=IDLE_OFF_S)) is True
    assert store.state()["enabled"] is False


@pytest.mark.parametrize(
    "ip, allowed",
    [
        ("192.168.1.30", True), ("10.0.0.7", True), ("172.20.1.1", True), ("169.254.3.4", True),
        ("127.0.0.1", True), ("::1", True), ("fe80::1%en0", True), ("fd12::1", True), ("::ffff:192.168.1.3", True),
        ("8.8.8.8", False), ("100.64.0.1", False), ("172.32.0.1", False), ("2001:db8::1", False),
        ("::ffff:8.8.8.8", False), ("", False), ("nonsense", False),
    ],
)  # fmt: skip
def test_only_home_network_addresses(ip, allowed):
    assert private_address(ip) is allowed


def test_bucket_refills():
    t = [0.0]
    b = Bucket(1, 2, lambda: t[0])
    assert b.take("a") and b.take("a") and not b.take("a")
    t[0] = 1.0
    assert b.take("a") and not b.take("a")
    assert b.take("b")


# ------------------------------------------------------------------ the API
class FakeTasks:
    def __init__(self):
        self.items = []

    def list(self):
        return self.items


class Task:
    def __init__(self, id, title):
        self.id, self.title = id, title


class FakeSession:
    def __init__(self):
        self.local = False
        self.owner = True
        self.status = "Listening"
        self.mode = "background"
        self.pending = {}
        self.confirms = {}
        self.steps = []
        self.tasks = FakeTasks()
        self.current = None
        self.busy = False
        self.started = []
        self.stopped = 0
        self.resolved = []
        self.ring = self
        self.frame = None

    def turn_busy(self):
        return self.busy

    def describe(self, t):
        return {"task_id": t.id, "title": t.title, "state": "active", "notes": []}

    async def start(self, text, user=False):
        self.started.append((text, user))
        self.tasks.items.append(Task(len(self.started), text))
        return {"task_id": len(self.started)}

    async def stop(self):
        self.stopped += 1

    def resolve(self, key, value):
        self.resolved.append((key, value))

    def newest(self):
        return self.frame


class Hub:
    def __init__(self, *sessions):
        self.sessions = set(sessions)


@pytest.fixture
def paired(store):
    store.set_enabled(True)
    _, token = store.pair(store.start_pairing(), "iPhone")
    return token


def api(store, session=None, client_ip="192.168.1.30", **kw):
    remote = Remote(Hub(session) if session else Hub(), store, HOST, PORT, **kw)
    transport = httpx.ASGITransport(app=make_app(remote), client=(client_ip, 50000))
    return httpx.AsyncClient(transport=transport, base_url=ORIGIN), remote


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def post_headers(token=None, origin=ORIGIN):
    h = {"Content-Type": "application/json", "Origin": origin}
    return {**h, **(auth(token) if token else {})}


def run(coro):
    return asyncio.run(coro)


def test_page_is_served_with_strict_headers(store):
    async def go():
        c, _ = api(store)
        async with c:
            r = await c.get("/")
            assert r.status_code == 200 and "Work For Me" in r.text
            csp = r.headers["content-security-policy"]
            assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp and "script-src 'self'" in csp
            assert r.headers["x-frame-options"] == "DENY" and r.headers["referrer-policy"] == "no-referrer"
            assert r.headers["cache-control"] == "no-store"
            assert "access-control-allow-origin" not in r.headers
            assert (await c.get("/app.js")).headers["content-type"].startswith("text/javascript")
            assert (await c.get("/app.css")).status_code == 200
            assert "<script>" not in r.text and "onclick" not in r.text  # nothing inline: the CSP holds

    run(go())


def test_public_addresses_are_refused(store, paired):
    async def go():
        c, _ = api(store, FakeSession(), client_ip="8.8.8.8")
        async with c:
            assert (await c.get("/")).status_code == 403
            assert (await c.get("/api/state", headers=auth(paired))).status_code == 403

    run(go())


def test_pairing_over_the_api_and_its_rate_limit(store):
    store.set_enabled(True, NOW)
    code = store.start_pairing()

    async def go():
        c, _ = api(store, FakeSession())
        async with c:
            r = await c.post("/api/pair", json={"code": code, "name": "iPhone"}, headers=post_headers())
            data = r.json()
            assert r.status_code == 200 and data["ok"] and data["device"]["name"] == "iPhone"
            r = await c.get("/api/state", headers=auth(data["token"]))
            assert r.status_code == 200 and r.json()["connected"] is True
            # 5 tries a minute from one address, right or wrong.
            codes = [(await c.post("/api/pair", json={"code": "12345678"}, headers=post_headers())).status_code
                     for _ in range(6)]  # fmt: skip
            assert codes[:4] == [403] * 4 and codes[-1] == 429

    run(go())


def test_every_api_call_needs_a_paired_token_and_bad_ones_lock_out(store, paired):
    async def go():
        c, remote = api(store, FakeSession())
        async with c:
            assert (await c.get("/api/state")).status_code == 401
            r = await c.post("/api/task", json={"text": "x"}, headers=post_headers())
            assert r.status_code == 401
            for _ in range(BAD_AUTH_LIMIT):
                await c.get("/api/state", headers=auth("x" * 43))
            # Locked out now, even with the right token.
            assert (await c.get("/api/state", headers=auth(paired))).status_code == 429
            remote.locked.clear()
            assert (await c.get("/api/state", headers=auth(paired))).status_code == 200

    run(go())


def test_csrf_and_rebinding_defences(store, paired):
    async def go():
        s = FakeSession()
        c, _ = api(store, s)
        async with c:
            body = json.dumps({"text": "open Mail"})
            # A form post from another page: wrong type, wrong origin.
            r = await c.post(
                "/api/task",
                content="text=open",
                headers={**auth(paired), "Content-Type": "application/x-www-form-urlencoded"},
            )
            assert r.status_code == 415
            r = await c.post("/api/task", content=body, headers=post_headers(paired, origin="https://evil.example"))
            assert r.status_code == 403
            r = await c.post(
                "/api/task", content=body, headers={**post_headers(paired), "Sec-Fetch-Site": "cross-site"}
            )
            assert r.status_code == 403
            r = await c.get("/api/state", headers={**auth(paired), "Host": "evil.example:8766"})
            assert r.status_code == 421
            r = await c.post("/api/task", content=b"{" + b" " * 5000 + b"}", headers=post_headers(paired))
            assert r.status_code == 413
            assert s.started == []

    run(go())


def test_a_job_from_the_phone_starts_as_a_user_task(store, paired):
    async def go():
        s = FakeSession()
        c, _ = api(store, s)
        async with c:
            r = await c.post("/api/task", json={"text": "clear\u0007inbox"}, headers=post_headers(paired))
            assert r.status_code == 400  # plain text only
            r = await c.post("/api/task", json={"text": "x" * 501}, headers=post_headers(paired))
            assert r.status_code == 400
            r = await c.post("/api/task", json={"text": "clear my inbox"}, headers=post_headers(paired))
            assert r.status_code == 200 and s.started == [("clear my inbox", True)]
            s.busy = True
            r = await c.post("/api/task", json={"text": "another"}, headers=post_headers(paired))
            assert r.status_code == 409 and "busy" in r.json()["error"]
            assert (await c.post("/api/stop", json={}, headers=post_headers(paired))).status_code == 200
            assert s.stopped == 1
            state = (await c.get("/api/state", headers=auth(paired))).json()
            assert state["busy"] is True and state["tasks"][0]["title"] == "clear my inbox"

    run(go())


def test_confirmations_are_answered_once_and_only_when_waiting(store, paired):
    async def go():
        s = FakeSession()
        c, _ = api(store, s)
        async with c:
            r = await c.post("/api/confirm", json={"id": "k1", "approved": True}, headers=post_headers(paired))
            assert r.status_code == 409  # nothing is waiting
            s.pending["k1"] = object()
            s.confirms["k1"] = {"summary": "press cmd+w (closes the tab)", "deadline": 1e12}
            state = (await c.get("/api/state", headers=auth(paired))).json()
            assert state["confirm"]["id"] == "k1" and "cmd+w" in state["confirm"]["summary"]
            r = await c.post("/api/confirm", json={"id": "k1", "approved": "yes"}, headers=post_headers(paired))
            assert r.status_code == 400
            r = await c.post("/api/confirm", json={"id": "k1", "approved": False}, headers=post_headers(paired))
            assert r.status_code == 200 and s.resolved == [("k1", False)]

    run(go())


def test_no_screen_unless_the_owner_turned_the_preview_on(store, paired):
    async def go():
        s = FakeSession()
        s.frame = type("F", (), {"jpeg": b"\xff\xd8jpeg"})()
        c, _ = api(store, s)
        async with c:
            r = await c.get("/api/preview", headers=auth(paired))
            assert r.status_code == 403
            assert (await c.get("/api/state", headers=auth(paired))).json()["preview"] is False
            store.set_preview(True)
            r = await c.get("/api/preview", headers=auth(paired))
            assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"

    run(go())


def test_unpair_revokes_this_device(store, paired):
    async def go():
        c, _ = api(store, FakeSession())
        async with c:
            assert (await c.post("/api/unpair", json={}, headers=post_headers(paired))).status_code == 200
            assert (await c.get("/api/state", headers=auth(paired))).status_code == 401

    run(go())


def test_snapshot_without_a_session(store):
    store.set_enabled(True, NOW)
    remote = Remote(Hub(), store, HOST, PORT)
    assert snapshot(remote)["connected"] is False


def test_state_shows_the_current_tasks_steps(store, paired):
    s = FakeSession()
    s.tasks.items = [Task(1, "old"), Task(2, "now")]
    s.current = 2
    s.steps = [(1, "scroll 1 2 0 -3"), (2, 'type "hi"'), (2, "press return")]
    remote = Remote(Hub(s), store, HOST, PORT)
    snap = snapshot(remote)
    assert snap["steps"] == ['type "hi"', "press return"] and snap["tasks"][0]["title"] == "now"


# ------------------------------------------------------------ TLS + server
def test_certificate_is_private_and_follows_the_address(tmp_path):
    cert, key, fp = tls.ensure(tmp_path, "192.168.1.20")
    assert len(fp.split(":")) == 32
    if sys.platform != "win32":  # POSIX modes; Windows reports 0o666
        assert stat.S_IMODE(os.stat(key).st_mode) == 0o600
    assert tls.ensure(tmp_path, "192.168.1.20")[2] == fp  # reused
    assert tls.ensure(tmp_path, "192.168.1.21")[2] != fp  # new address: new certificate
    assert tls.current_fingerprint(tmp_path) is not None


def test_the_controller_serves_https_only_while_on(tmp_path):
    async def go():
        data = tmp_path / "data"
        store = PhoneStore.in_data_dir(data)
        ctl = PhoneController(Hub(FakeSession()), data, host="127.0.0.1")
        await ctl.step()
        assert ctl.listening is None  # off by default
        store.set_port(18766)
        store.set_enabled(True)
        _, token = store.pair(store.start_pairing(), "iPhone")
        await ctl.step()
        assert ctl.listening == ("127.0.0.1", 18766)
        ctx = ssl.create_default_context(cafile=str(data / tls.CERT_NAME))
        ctx.check_hostname = False  # the certificate names the LAN address, the test uses loopback
        async with httpx.AsyncClient(verify=ctx, base_url="https://127.0.0.1:18766") as c:
            r = await c.get("/api/state", headers=auth(token))
            assert r.status_code == 200 and r.json()["connected"] is True
        with pytest.raises(httpx.HTTPError):
            async with httpx.AsyncClient(base_url="http://127.0.0.1:18766") as c:
                await c.get("/")  # no plain HTTP
        status = json.loads((data / "phone-status.json").read_text())
        assert status["listening"] and status["url"] == "https://127.0.0.1:18766/"
        store.set_enabled(False)
        await ctl.step()
        assert ctl.listening is None
        with pytest.raises(httpx.HTTPError):
            async with httpx.AsyncClient(verify=ctx, base_url="https://127.0.0.1:18766") as c:
                await c.get("/")

    asyncio.run(go())


# ------------------------------------------------------------------- CLI
@pytest.fixture
def cli(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("workforme.phone.server.lan_address", lambda: "192.168.1.20")
    cfg = tmp_path / "config.toml"
    cfg.write_text(f"data_dir = '{tmp_path / 'data'}'\n", encoding="utf-8")

    def run(*argv):
        code = main(["phone", "--config", str(cfg), *argv])
        out = capsys.readouterr()
        return code, out.out, out.err

    return run


def test_cli_json_for_the_app(cli):
    data = json.loads(cli("--json")[1])
    assert data["ok"] and data["enabled"] is False and data["devices"] == []
    code, out, _ = cli("--json", "pair")
    assert code == 1 and "turn the phone remote on" in json.loads(out)["error"]
    assert json.loads(cli("--json", "enable")[1])["enabled"] is True
    data = json.loads(cli("--json", "pair")[1])
    assert len(data["pair_code"]) == 8
    assert data["pair_url"] == f"https://192.168.1.20:8766/#pair={data['pair_code']}"
    assert "token" not in json.dumps(data) and "sha256" not in json.dumps(data)
    assert json.loads(cli("--json", "preview", "on")[1])["preview"] is True
    assert json.loads(cli("--json", "disable")[1])["preview"] is False
    code, out, _ = cli("--json", "port", "80")
    assert code == 1 and "1024" in json.loads(out)["error"]


def test_cli_plain_lines(cli):
    assert "phone remote is off" in cli()[1]
    cli("enable")
    code, out, _ = cli("pair")
    assert code == 0 and "pairing code:" in out and "#pair=" in out
    assert cli("revoke", "nope")[0] == 2
