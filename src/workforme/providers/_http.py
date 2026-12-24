"""Small shared HTTP helpers for adapters (httpx only, no vendor SDKs)."""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import aclosing, contextmanager, suppress
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx

from ..config import _is_loopback
from ..redact import redact_provider_text
from .base import ProviderError, StreamTiming

DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0)
USER_AGENT = "workforme/0.1"

# An idle connection is kept this long, so the next request does not first
# have to connect again (httpx's own default is 5 s: every job would). Short
# enough that a home router has not forgotten it.
KEEP_S = 55.0
# `warm` connects again once the last use is this long ago: the request that
# follows a few seconds later still finds the connection open.
WARM_AFTER_S = 40.0
# After the last event of a reply only its end marker is left. It is read, so
# the connection goes back to the pool; a server that keeps the stream open
# loses it instead.
END_S = 0.5


@dataclass
class _Pool:
    """A pooled client. An httpx.AsyncClient belongs to the loop that first
    used it (its pool holds loop-owned sockets and locks), so a client from a
    finished loop must never be handed to the next one: the CLI runs several
    asyncio.run() blocks in one process."""

    loop: asyncio.AbstractEventLoop
    client: httpx.AsyncClient
    busy: int = 0  # requests under way
    # Wall-clock time of the last use. The monotonic clock httpx counts by
    # stands still while a Mac sleeps, and no connection survives that.
    used: float = field(default_factory=time.time)

    @property
    def stale(self) -> bool:
        return not self.busy and not -1 <= time.time() - self.used <= KEEP_S


_clients: dict[str, _Pool] = {}
_closing: set[asyncio.Task] = set()


def _origin(url: str) -> str:
    """Keep local and remote pools separate without caching paths or query strings."""
    target = httpx.URL(url)
    return f"{target.scheme}://{target.netloc.decode('ascii')}"


def client(base_url: str = "") -> httpx.AsyncClient:
    """One pooled client per base URL and event loop so TLS sessions are reused."""
    loop = asyncio.get_running_loop()
    entry = _clients.get(base_url)
    if entry is not None and entry.loop is loop and not entry.client.is_closed:
        if not entry.stale:
            return entry.client
        # Idle too long, or the computer slept: its connections are dead, and
        # a request on one would hang until it timed out.
        task = loop.create_task(entry.client.aclose())
        _closing.add(task)
        task.add_done_callback(_closed)
    # Match doctor: a local model should not require NO_PROXY to be reachable.
    c = httpx.AsyncClient(
        timeout=DEFAULT_TIMEOUT,
        headers={"user-agent": USER_AGENT},
        limits=httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=KEEP_S),
        trust_env=not _is_loopback(httpx.URL(base_url).host),
    )
    _clients[base_url] = _Pool(loop, c)
    return c


def _closed(task: asyncio.Task) -> None:
    _closing.discard(task)
    if not task.cancelled():
        task.exception()  # a dead connection may fail to close: nothing to do


@contextmanager
def _using(base_url: str):
    """The client for one request; its connection counts as fresh after it."""
    c = client(base_url)
    pool = _clients.get(base_url)
    if pool is None or pool.client is not c:  # not a pooled one
        yield c
        return
    pool.busy += 1
    try:
        yield c
    finally:
        pool.busy -= 1
        pool.used = time.time()


async def warm(base_url: str) -> bool:
    """Open the connection to `base_url` now, before the first request needs
    it: called when the user starts to speak. It asks for nothing and carries
    no key and nothing the user said or has on screen. False when a
    connection is open already or none could be opened; never raises."""
    entry = _clients.get(base_url)
    if entry is not None and entry.loop is asyncio.get_running_loop() and not entry.client.is_closed:
        if entry.busy or 0 <= time.time() - entry.used < WARM_AFTER_S:
            return False
    try:
        with _using(base_url) as c:
            await c.head(base_url, timeout=5.0)
        return True
    except (httpx.HTTPError, OSError, RuntimeError):
        return False  # the request itself says what is wrong


async def aclose_all() -> None:
    """Close this loop's pooled clients. Clients from another loop cannot be
    closed safely from here; they are dropped and reclaimed by the GC."""
    loop = asyncio.get_running_loop()
    for key in [k for k, entry in _clients.items() if entry.loop is loop]:
        await _clients.pop(key).client.aclose()


def _safe_error_text(body: bytes, limit: int = 400) -> str:
    """Error message only, with credentials scrubbed. Drops account ids and
    other echoed fields; keeps the error code when the body has one."""
    text = body.decode("utf-8", "replace")
    try:
        data = json.loads(text)
        err = data.get("error", data) if isinstance(data, dict) else data
        if isinstance(err, list) and err and isinstance(err[0], dict):
            err = err[0].get("error", err[0])
        if isinstance(err, dict):
            text = str(err.get("message") or err.get("type") or err.get("status") or err)
            code = err.get("code") or err.get("status")
            if isinstance(code, (str, int)) and str(code) not in text:
                # After the message, not before: "invalid_api_key: Incorrect..."
                # reads to redact() as "api_key: <value>" and loses a word.
                text = f"{text} ({code})"
        else:
            text = str(err)
    except (ValueError, AttributeError):
        pass
    # Scrub before cutting, so a key is never left half-visible at the limit.
    return redact_provider_text(text)[:limit]


async def _sse_data(lines: AsyncIterator[str]) -> AsyncIterator[str | None]:
    """Mark event boundaries with None, including a missing final blank line."""
    async for line in lines:
        if not line:
            yield None
        elif line.startswith("data:"):
            data = line[5:].strip()
            if data == "[DONE]":
                break
            if data:
                yield data
    yield None


async def sse_json(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    timing: StreamTiming | None = None,
    base_url: str = "",
    last: str = "",
) -> AsyncIterator[dict[str, Any]]:
    """POST `payload` and yield each SSE `data:` JSON object as it arrives.
    `last`: the `type` of the event that ends a reply. Read this to its end:
    a reply left before it costs the connection, and the next request pays
    for a new one."""
    with _using(base_url or _origin(url)) as c:
        async with aclosing(_sse_events(c, url, headers, payload, timing, last)) as events:
            async for event in events:
                yield event


async def _sse_events(c, url, headers, payload, timing, last) -> AsyncIterator[dict[str, Any]]:
    async with c.stream("POST", url, headers=headers, json=payload) as resp:
        if timing:
            timing.mark_headers()
        if resp.status_code >= 400:
            body = await resp.aread()
            raise ProviderError(f"HTTP {resp.status_code} from {httpx.URL(url).host}: {_safe_error_text(body)}")
        pending: list[str] = []
        lines = resp.aiter_lines()
        async for data in _sse_data(lines):
            if data is None:
                if not pending:
                    continue
                raw = "\n".join(pending)
                pending.clear()
            elif pending:
                pending.append(data)
                continue
            else:
                # Some compatible servers omit separators between complete objects.
                raw = data
            try:
                event = json.loads(raw)
            except json.JSONDecodeError as exc:
                # Only an incomplete first line can continue after a newline.
                if data is not None and exc.pos == len(raw):
                    pending.append(data)
                continue
            if isinstance(event, dict):
                yield event
                if last and event.get("type") == last:
                    break
        with suppress(TimeoutError, httpx.HTTPError):
            async with asyncio.timeout(END_S):
                async for _ in lines:
                    pass


async def post_json(
    url: str, *, headers: dict[str, str], payload: dict[str, Any], base_url: str = "", timeout: float | None = None
) -> dict[str, Any]:
    with _using(base_url or _origin(url)) as c:
        resp = await c.post(url, headers=headers, json=payload, timeout=timeout or DEFAULT_TIMEOUT)
    if resp.status_code >= 400:
        raise ProviderError(f"HTTP {resp.status_code} from {httpx.URL(url).host}: {_safe_error_text(resp.content)}")
    return resp.json()
