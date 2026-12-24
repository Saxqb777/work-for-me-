"""One connection for all of a job's requests to Claude (providers/_http.py).

A reply was read up to its last event and no further, so its connection could
not be used again: every step of every job connected anew. Real sockets on
this computer, no key, no model."""

import asyncio
import json
from contextlib import asynccontextmanager

import pytest

from workforme.providers import _http
from workforme.providers.anthropic import AnthropicProvider
from workforme.providers.base import Message

EVENTS = [
    {"type": "message_start", "message": {"usage": {"input_tokens": 5}}},
    {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "done\n"}},
    {"type": "message_delta", "usage": {"output_tokens": 2}},
    {"type": "message_stop"},
]


class Server:
    def __init__(self, ends=True):
        self.connections, self.asked, self.ends = 0, [], ends

    async def handle(self, reader, writer):
        self.connections += 1
        try:
            while True:
                head = (await reader.readuntil(b"\r\n\r\n")).decode().lower()
                self.asked.append(head)
                length = [ln.split(":")[1] for ln in head.split("\r\n") if ln.startswith("content-length")]
                if length:
                    await reader.readexactly(int(length[0]))
                if head.startswith("head "):
                    writer.write(b"HTTP/1.1 404 Not Found\r\ncontent-length: 9\r\n\r\n")
                    await writer.drain()
                    continue
                writer.write(b"HTTP/1.1 200 OK\r\ntransfer-encoding: chunked\r\n\r\n")
                for e in EVENTS:
                    data = f"data: {json.dumps(e)}\n\n".encode()
                    writer.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
                    await writer.drain()
                await asyncio.sleep(0.003)  # the end marker comes on its own, as over a real network
                if not self.ends:
                    await asyncio.sleep(30)
                writer.write(b"0\r\n\r\n")
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()


@asynccontextmanager
async def claude(**kw):
    s = Server(**kw)
    listener = await asyncio.start_server(s.handle, "127.0.0.1", 0)
    base = f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
    try:
        yield s, AnthropicProvider("claude-haiku-5-5", "k", base), base
    finally:
        await _http.aclose_all()
        listener.close()


async def ask(provider):
    return "".join([t async for t in provider.stream([Message("user", "hi")])])


def test_all_steps_of_a_job_use_one_connection():
    async def run():
        async with claude() as (s, provider, _):
            for _ in range(4):
                assert await ask(provider) == "done\n"
                assert provider.timing.done_at is not None and provider.timing.output_tokens == 2
            return s.connections

    assert asyncio.run(run()) == 1


def test_a_stream_that_never_ends_costs_half_a_second_at_most(monkeypatch):
    monkeypatch.setattr(_http, "END_S", 0.05)

    async def run():
        async with claude(ends=False) as (s, provider, _):
            async with asyncio.timeout(5):
                assert await ask(provider) == "done\n"
                assert await ask(provider) == "done\n"
            return s.connections

    assert asyncio.run(run()) == 2


def test_the_connection_is_open_before_the_request_and_says_nothing():
    async def run():
        async with claude() as (s, provider, base):
            assert await _http.warm(base) is True
            assert await _http.warm(base) is False  # open already
            await ask(provider)
            return s

    s = asyncio.run(run())
    assert s.connections == 1
    hello = s.asked[0]
    assert hello.startswith("head ") and "api-key" not in hello and "content-length" not in hello


def test_no_connection_is_no_error():
    async def run():
        try:
            return await _http.warm("http://127.0.0.1:9")
        finally:
            await _http.aclose_all()

    assert asyncio.run(run()) is False


@pytest.mark.parametrize("gone", [_http.KEEP_S + 1, 8 * 3600, -3600])
def test_after_a_sleep_a_new_connection_is_made(monkeypatch, gone):
    """The monotonic clock stands still while a Mac sleeps, so httpx would
    use the dead connection and hang."""

    async def run():
        async with claude() as (s, provider, _):
            await ask(provider)
            now = _http.time.time()
            monkeypatch.setattr(_http.time, "time", lambda: now + gone)
            await ask(provider)
            await asyncio.sleep(0.01)
            return s.connections

    assert asyncio.run(run()) == 2


def test_a_request_under_way_keeps_its_client(monkeypatch):
    async def run():
        async with claude() as (_, _, base):
            with _http._using(base) as c:
                now = _http.time.time()
                monkeypatch.setattr(_http.time, "time", lambda: now + 500)  # a long reply
                assert _http.client(base) is c and not c.is_closed

    asyncio.run(run())
