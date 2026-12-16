"""The browser extension's connection to the brain: ws://127.0.0.1:PORT/v1/browser.

Who may connect: the WebSocket server listens on loopback only, and
server/__init__.py refuses this path unless the Origin header is a Chromium
extension (chrome-extension://<32 letters>) and Host is a loopback name. A
web page cannot send that Origin, so no page can reach this endpoint.

First message, within HELLO_TIMEOUT_S: {"type": "hello", "v": 1, ...} with
either "pair_code" (a code from `workforme browser pair`, traded once for a
token) or "token" (from an earlier pairing, valid only from the origin it was
paired from). Then the brain sends requests ({"type": "snapshot" | "act",
"id": ...}) and the extension answers each with {"type": "result", "id": ...}.
The extension may send "ping" (answered "pong") and "focus" ({"focused":
bool}, its window gained or lost focus).

Limits: a hello failure costs a slot of FAILED_HELLOS_PER_MIN for the whole
brain (then every hello waits out the minute); each connection may send at
most MSG_BURST messages at once and MSG_RATE per second after that, each at
most MAX_MESSAGE bytes, or it is closed.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import itertools
import json
import logging
import time
from collections import deque

from .store import EXTENSION_ORIGIN, LAST_SEEN_EVERY_S, BrowserStore, BrowserStoreError, clean_name

log = logging.getLogger("workforme.browser")

PATH = "/v1/browser"
HELLO_TIMEOUT_S = 5.0
FAILED_HELLOS_PER_MIN = 10
MSG_RATE = 40.0  # per second, sustained
MSG_BURST = 80
MAX_MESSAGE = 512 * 1024
MAX_PENDING = 16
VENDOR_BRANDS = ("Google Chrome", "Microsoft Edge", "Brave", "Opera")
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]")


def allowed_origin(origin: str | None) -> bool:
    return isinstance(origin, str) and bool(EXTENSION_ORIGIN.match(origin))


def allowed_host(host: str | None) -> bool:
    """Host header names a loopback address (no DNS rebinding through a name)."""
    if not isinstance(host, str):
        return False
    name = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    return name in LOOPBACK_HOSTS


def loopback_peer(address: str | None) -> bool:
    try:
        return ipaddress.ip_address((address or "").split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _brands(raw) -> tuple[str, ...]:
    if not isinstance(raw, list):
        return ()
    return tuple(clean_name(b)[:40] for b in raw[:8] if isinstance(b, str))


class BrowserConnection:
    def __init__(self, ws, conn_id: str, device, brands: tuple[str, ...], clock=time.monotonic, check=None):
        self.ws = ws
        self.check = check  # async (conn) -> still paired (the user may unpair from the CLI or app)
        self.checked = None  # the store version last found paired
        self.id = conn_id
        self.device = device
        self.brands = brands
        self.clock = clock
        self.connected_t = clock()
        self.focused_t = 0.0
        self.focused = False
        self._ids = itertools.count(1)
        self.pending: dict[str, asyncio.Future] = {}

    def serves(self, brand: str | None) -> bool:
        """This extension runs in the browser `brand` names; None: a Chromium
        browser that adds no brand of its own (Arc, Vivaldi, Chromium)."""
        if brand is not None:
            return brand in self.brands
        return not any(b in self.brands for b in VENDOR_BRANDS)

    async def request(self, kind: str, timeout: float, **data) -> dict | None:
        """Send one request and wait (bounded) for its result; None on a
        timeout or a closed connection."""
        if len(self.pending) >= MAX_PENDING:
            return None
        if self.check is not None and not await self.check(self):
            with contextlib.suppress(Exception):
                await self.ws.close(1008, "this browser was unpaired")
            return None
        rid = f"r{next(self._ids)}"
        fut = asyncio.get_running_loop().create_future()
        self.pending[rid] = fut
        try:
            await self.ws.send(json.dumps({"type": kind, "id": rid, **data}, ensure_ascii=False))
            async with asyncio.timeout(timeout):  # not wait_for: tests/test_no_wait_for.py
                return await fut
        except (TimeoutError, OSError, asyncio.CancelledError) as exc:
            if isinstance(exc, asyncio.CancelledError):
                raise
            return None
        except Exception:
            return None  # the socket closed under the send
        finally:
            self.pending.pop(rid, None)

    def resolve(self, msg: dict) -> None:
        fut = self.pending.get(msg.get("id")) if isinstance(msg.get("id"), str) else None
        if fut is not None and not fut.done():
            fut.set_result(msg)

    def fail_pending(self) -> None:
        for fut in self.pending.values():
            if not fut.done():
                fut.set_result(None)
        self.pending.clear()


class _Bucket:
    def __init__(self, rate: float, burst: int, clock):
        self.rate, self.burst, self.clock = rate, burst, clock
        self.tokens = float(burst)
        self.t = clock()

    def take(self) -> bool:
        now = self.clock()
        self.tokens = min(self.burst, self.tokens + (now - self.t) * self.rate)
        self.t = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


class BrowserBridge:
    def __init__(self, store: BrowserStore | None, clock=time.monotonic):
        self.store = store
        self.clock = clock
        self.connections: dict[str, BrowserConnection] = {}
        self._ids = itertools.count(1)
        self._failures: deque[float] = deque()

    # ------------------------------------------------------------- choosing
    def connection_for(self, brand: str | None, frontmost: bool = False) -> BrowserConnection | None:
        """The connected extension in the browser `brand` names (the one
        focused last when several match), or None.

        frontmost: that browser is the app in front, so its extension must
        say its window has focus. Two browsers with the extension (or two
        profiles) then never mix: only the one in front has focus, and a
        browser that reports another vendor's brand (Arc reports Chrome's)
        still matches by focus."""
        conns = list(self.connections.values())
        if frontmost:
            found = [c for c in conns if c.focused and (brand is None or c.serves(brand))]
        else:
            found = [c for c in conns if c.serves(brand)]
        if not found:
            return None
        return max(found, key=lambda c: (c.focused, c.focused_t, c.connected_t))

    async def still_paired(self, conn: BrowserConnection) -> bool:
        """Re-read the pairing file when it changed: a browser unpaired in the
        app or with `workforme browser unpair` loses its open connection at
        the next request."""
        if self.store is None:
            return False
        version = self.store.version()
        if version and version == conn.checked:
            return True
        try:
            ok = await asyncio.to_thread(self.store.paired, conn.device.id, conn.device.token_hash)
        except (BrowserStoreError, OSError):
            ok = False
        conn.checked = version if ok else None
        return ok

    # ---------------------------------------------------------------- hello
    def _limited(self) -> bool:
        now = self.clock()
        while self._failures and now - self._failures[0] > 60.0:
            self._failures.popleft()
        return len(self._failures) >= FAILED_HELLOS_PER_MIN

    def _failed(self) -> None:
        self._failures.append(self.clock())

    async def _hello(self, ws, origin: str):
        """(device, brands, token_or_None) for a good hello, else None (the
        socket is closed with the reason)."""
        if self.store is None:
            await ws.close(1008, "browser control is off in this brain")
            return None
        if self._limited():
            await ws.close(1013, "too many failed attempts; try again in a minute")
            return None
        try:
            async with asyncio.timeout(HELLO_TIMEOUT_S):
                raw = await ws.recv()
            msg = json.loads(raw) if isinstance(raw, str) and len(raw) <= 4096 else None
        except (TimeoutError, ValueError):
            msg = None
        if not isinstance(msg, dict) or msg.get("type") != "hello" or msg.get("v") != 1:
            self._failed()
            await ws.close(1008, "expected hello")
            return None
        brands = _brands(msg.get("brands"))
        token = None
        try:
            if isinstance(msg.get("pair_code"), str):
                name = msg.get("name") if isinstance(msg.get("name"), str) else " ".join(brands[:1]) or "Browser"
                token = await asyncio.to_thread(self.store.pair, msg["pair_code"], origin, name)
                device = await asyncio.to_thread(self.store.check_token, token, origin)
            elif isinstance(msg.get("token"), str):
                device = await asyncio.to_thread(self.store.check_token, msg["token"], origin)
                if device is None:
                    raise BrowserStoreError("this browser is not paired; pair it again in Work For Me")
            else:
                raise BrowserStoreError("hello needs a pairing code or a token")
        except BrowserStoreError as exc:
            self._failed()
            await ws.send(json.dumps({"type": "refused", "reason": str(exc)}))
            await ws.close(1008, "not paired")
            return None
        if device is None:
            self._failed()
            await ws.close(1008, "not paired")
            return None
        return device, brands, token

    # -------------------------------------------------------------- handler
    async def handler(self, ws) -> None:
        origin = ws.request.headers.get("Origin")
        peer = ws.remote_address[0] if ws.remote_address else ""
        if not (allowed_origin(origin) and allowed_host(ws.request.headers.get("Host")) and loopback_peer(peer)):
            await ws.close(1008, "not an extension")
            return
        hello = await self._hello(ws, origin)
        if hello is None:
            return
        device, brands, token = hello
        conn = BrowserConnection(ws, str(next(self._ids)), device, brands, clock=self.clock, check=self.still_paired)
        welcome = {"type": "welcome", "v": 1, "device": device.id, "name": device.name}
        if token is not None:
            welcome["token"] = token  # sent once; the store keeps only its hash
        await ws.send(json.dumps(welcome))
        self.connections[conn.id] = conn
        bucket = _Bucket(MSG_RATE, MSG_BURST, self.clock)
        seen = self.clock()
        try:
            async for raw in ws:
                if not bucket.take() or not isinstance(raw, str) or len(raw) > MAX_MESSAGE:
                    # Its unread messages may fill the buffer and hide its
                    # close reply: give it one second, not the usual ten.
                    ws.close_timeout = 1.0
                    await ws.close(1008, "too many or too large messages")
                    break
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                kind = msg.get("type")
                if kind == "result":
                    conn.resolve(msg)
                elif kind == "ping":
                    await ws.send('{"type":"pong"}')
                elif kind == "focus":
                    conn.focused = msg.get("focused") is True
                    if conn.focused:
                        conn.focused_t = self.clock()
                if self.clock() - seen >= LAST_SEEN_EVERY_S:
                    seen = self.clock()
                    try:
                        await asyncio.to_thread(self.store.seen, device.id)
                    except (BrowserStoreError, OSError):
                        pass
        except Exception as exc:  # a dropped socket ends the connection, nothing more
            log.debug("browser connection %s ended: %s", conn.id, exc)
        finally:
            self.connections.pop(conn.id, None)
            conn.fail_pending()
