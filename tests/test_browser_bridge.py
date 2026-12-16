"""The extension's endpoint (browser/bridge.py, /v1/browser) over real WebSocket frames on loopback."""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve as listen
from websockets.exceptions import ConnectionClosed, InvalidStatus

from workforme.browser import bridge as bridge_mod
from workforme.browser.bridge import BrowserBridge, BrowserConnection, allowed_host, allowed_origin, loopback_peer
from workforme.browser.store import BrowserStore
from workforme.config import Config
from workforme.server import origin_policy

from ws_test_server import socket_dir

EXT = "chrome-extension://" + "c" * 32


@asynccontextmanager
async def endpoint(tmp_path, store=True):
    bridge = BrowserBridge(BrowserStore.in_data_dir(tmp_path) if store else None)

    async def route(ws):
        if ws.request.path == bridge_mod.PATH:
            await bridge.handler(ws)
        else:
            await ws.close(1008, "expected /v1/session")

    async with listen(route, "127.0.0.1", 0, process_request=origin_policy) as server:
        port = server.sockets[0].getsockname()[1]
        yield bridge, f"ws://127.0.0.1:{port}"


async def hello(ws, **fields):
    await ws.send(json.dumps({"type": "hello", "v": 1, "brands": ["Chromium", "Google Chrome"], **fields}))
    return json.loads(await ws.recv())


async def closed(ws):
    with pytest.raises(ConnectionClosed):
        async with asyncio.timeout(3):
            while True:
                await ws.recv()
    return ws.close_code, ws.close_reason


def pair_code(bridge):
    return bridge.store.start_pairing()[0]


def test_only_an_extension_on_loopback_gets_in(tmp_path):
    async def run():
        async with endpoint(tmp_path) as (bridge, base):
            for origin in (None, "https://example.com", "chrome-extension://short", "null"):
                with pytest.raises(InvalidStatus) as err:
                    await connect(base + "/v1/browser", origin=origin, proxy=None)
                assert err.value.response.status_code == 403
            with pytest.raises(InvalidStatus) as err:
                await connect(base + "/v1/session", origin=EXT, proxy=None)  # sessions take no Origin at all
            assert err.value.response.status_code == 403
            async with connect(base + "/v1/browser", origin=EXT, proxy=None) as ws:
                await ws.send("{}")
                assert (await closed(ws))[0] == 1008

    asyncio.run(run())


def test_host_and_peer_rules():
    assert allowed_host("127.0.0.1:8765") and allowed_host("localhost:8765") and allowed_host("[::1]:8765")
    assert not allowed_host("evil.example:8765") and not allowed_host(None) and not allowed_host("127.0.0.1.nip.io")
    assert loopback_peer("127.0.0.1") and loopback_peer("::1") and not loopback_peer("192.168.1.5")
    assert not loopback_peer("") and not loopback_peer(None)
    assert allowed_origin(EXT) and not allowed_origin(EXT + "/") and not allowed_origin("moz-extension://" + "c" * 32)


def test_pair_then_reconnect_with_the_token_and_answer_requests(tmp_path):
    async def run():
        async with endpoint(tmp_path) as (bridge, base):
            async with connect(base + "/v1/browser", origin=EXT, proxy=None) as ws:
                welcome = await hello(ws, pair_code=pair_code(bridge), name="Chrome at work")
                assert welcome["type"] == "welcome" and welcome["name"] == "Chrome at work"
                token = welcome["token"]
            await asyncio.sleep(0.05)
            assert bridge.connections == {}
            async with connect(base + "/v1/browser", origin=EXT, proxy=None) as ws:
                welcome = await hello(ws, token=token)
                assert welcome["type"] == "welcome" and "token" not in welcome
                await ws.send(json.dumps({"type": "focus", "focused": True}))
                await asyncio.sleep(0.05)
                conn = bridge.connection_for("Google Chrome", frontmost=True)
                assert conn is not None and bridge.connection_for("Microsoft Edge") is None

                async def extension():
                    msg = json.loads(await ws.recv())
                    assert msg["type"] == "snapshot"
                    await ws.send(json.dumps({"type": "result", "id": "r999", "ok": True}))  # unknown id: ignored
                    await ws.send(json.dumps({"type": "result", "id": msg["id"], "ok": True, "table": "1.t1"}))

                task = asyncio.create_task(extension())
                got = await conn.request("snapshot", timeout=2)
                await task
                assert got["table"] == "1.t1"
                await ws.send('{"type":"ping"}')
                assert json.loads(await ws.recv()) == {"type": "pong"}
                assert await conn.request("snapshot", timeout=0.1) is None  # no answer in time
            await asyncio.sleep(0.05)
            assert bridge.connection_for("Google Chrome") is None

    asyncio.run(run())


def test_a_token_works_only_from_its_extension(tmp_path):
    async def run():
        async with endpoint(tmp_path) as (bridge, base):
            async with connect(base + "/v1/browser", origin=EXT, proxy=None) as ws:
                token = (await hello(ws, pair_code=pair_code(bridge)))["token"]
            other = "chrome-extension://" + "d" * 32
            async with connect(base + "/v1/browser", origin=other, proxy=None) as ws:
                refused = await hello(ws, token=token)
                assert refused["type"] == "refused" and "not paired" in refused["reason"]
                assert await closed(ws) == (1008, "not paired")

    asyncio.run(run())


def test_unpairing_drops_an_open_connection(tmp_path):
    async def run():
        async with endpoint(tmp_path) as (bridge, base):
            async with connect(base + "/v1/browser", origin=EXT, proxy=None) as ws:
                await hello(ws, pair_code=pair_code(bridge))
                conn = bridge.connection_for("Google Chrome")
                BrowserStore.in_data_dir(tmp_path).unpair()  # the CLI or the app, another process
                assert await conn.request("snapshot", timeout=1) is None
                assert (await closed(ws))[0] == 1008

    asyncio.run(run())


def test_failed_hellos_are_limited_for_the_whole_brain(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge_mod, "FAILED_HELLOS_PER_MIN", 3)

    async def run():
        async with endpoint(tmp_path) as (bridge, base):
            pair_code(bridge)
            for _ in range(3):
                async with connect(base + "/v1/browser", origin=EXT, proxy=None) as ws:
                    assert (await hello(ws, pair_code="WRONGCOD"))["type"] == "refused"
            async with connect(base + "/v1/browser", origin=EXT, proxy=None) as ws:
                assert (await closed(ws))[0] == 1013  # even before it says hello

    asyncio.run(run())


def test_a_flood_closes_the_connection(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge_mod, "MSG_BURST", 10)
    monkeypatch.setattr(bridge_mod, "MSG_RATE", 1.0)

    async def run():
        async with endpoint(tmp_path) as (bridge, base):
            async with connect(base + "/v1/browser", origin=EXT, proxy=None) as ws:
                await hello(ws, pair_code=pair_code(bridge))
                for _ in range(40):
                    await ws.send('{"type":"focus","focused":false}')
                code, reason = await closed(ws)
                assert code == 1008 and "too many" in reason

    asyncio.run(run())


def test_no_store_means_no_browser(tmp_path):
    async def run():
        async with endpoint(tmp_path, store=False) as (bridge, base):
            async with connect(base + "/v1/browser", origin=EXT, proxy=None) as ws:
                assert (await closed(ws))[0] == 1008

    asyncio.run(run())


class FakeWS:
    pass


def conn(i, brands, focused=False, focused_t=0.0):
    c = BrowserConnection(FakeWS(), str(i), None, tuple(brands), clock=lambda: 0.0)
    c.focused, c.focused_t = focused, focused_t
    return c


def test_choosing_a_connection():
    b = BrowserBridge(None)
    chrome = conn(1, ["Chromium", "Google Chrome"])
    chrome2 = conn(2, ["Chromium", "Google Chrome"], focused=True, focused_t=5)
    arc = conn(3, ["Chromium", "Google Chrome"])  # Arc reports Chrome's brand
    vivaldi = conn(4, ["Chromium"])
    b.connections = {c.id: c for c in (chrome, chrome2, arc, vivaldi)}
    assert b.connection_for("Google Chrome") is chrome2  # focused first
    assert b.connection_for("Google Chrome", frontmost=True) is chrome2
    assert b.connection_for(None) is vivaldi  # no vendor brand: not a Chrome window
    chrome2.focused = False
    assert b.connection_for("Google Chrome", frontmost=True) is None  # in front, but no window has focus
    arc.focused, arc.focused_t = True, 9
    assert b.connection_for(None, frontmost=True) is arc  # Arc in front: its window has focus
    assert b.connection_for("Microsoft Edge") is None


def test_the_brain_serves_the_endpoint(monkeypatch, tmp_path):
    from workforme import server

    async def run():
        ready = asyncio.get_running_loop().create_future()

        @asynccontextmanager
        async def capture_port(*args, **kwargs):
            async with listen(*args, **kwargs) as listener:
                ready.set_result(listener.sockets[0].getsockname()[1])
                yield listener

        monkeypatch.setattr(server, "listen", capture_port)
        monkeypatch.setattr(server, "socket_path", lambda port: Path(directory) / "test.sock")
        task = asyncio.create_task(server.serve("127.0.0.1", 0, Config(data_dir=str(tmp_path))))
        try:
            async with asyncio.timeout(5):
                port = await ready
            code = BrowserStore.in_data_dir(tmp_path).start_pairing()[0]
            async with connect(f"ws://127.0.0.1:{port}/v1/browser", origin=EXT, proxy=None) as ws:
                assert (await hello(ws, pair_code=code))["type"] == "welcome"
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    with socket_dir() as directory:
        asyncio.run(run())
