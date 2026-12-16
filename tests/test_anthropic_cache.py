"""Anthropic request shape: the system prompt carries the cache breakpoint,
thinking is off (or at its lowest effort) per model family, and a 400 for
the fast request falls back to the plain one once."""

import asyncio
import json

import httpx
import pytest

from workforme.brain.prompt import system_prompt
from workforme.config import Config
from workforme.providers import _http, get_provider
from workforme.providers.anthropic import build_payload, fast_settings
from workforme.providers.base import Message, ProviderError
from workforme.types import Frame

FRAME = Frame(b"jpg", 4, 2, 0.0)


def sse(events):
    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events)
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


OK = [
    {
        "type": "message_start",
        "message": {"usage": {"input_tokens": 40, "cache_read_input_tokens": 1200, "cache_creation_input_tokens": 0}},
    },
    {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "click 1 2\n"}},
    {"type": "message_delta", "usage": {"output_tokens": 5}},
    {"type": "message_stop"},
]


@pytest.fixture
def mock(monkeypatch):
    def install(handler):
        seen = []

        def wrapped(request):
            seen.append(json.loads(request.content))
            return handler(request, len(seen))

        c = httpx.AsyncClient(transport=httpx.MockTransport(wrapped))
        monkeypatch.setattr(_http, "client", lambda base_url="": c)
        return seen

    return install


def provider(monkeypatch, model="claude-haiku-5-5"):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-test-key")
    return get_provider(f"anthropic:{model}", Config())


def run(p, messages):
    async def go():
        return "".join([c async for c in p.stream(messages, images=(FRAME,), max_tokens=50)])

    return asyncio.run(go())


def planner_messages(task="Open the find bar."):
    return [Message("system", system_prompt("pixels", elements=True)), Message("user", f"Task: {task}")]


def test_system_prompt_is_one_cached_block_before_the_volatile_turn():
    body = build_payload("claude-haiku-5-5", planner_messages(), [FRAME], 600)
    assert body["system"] == [
        {"type": "text", "text": system_prompt("pixels", elements=True), "cache_control": {"type": "ephemeral"}}
    ]
    # One breakpoint, on the system prompt only: the user turn (screenshot,
    # task) changes every request and must stay after it.
    assert json.dumps(body["messages"]).count("cache_control") == 0
    assert [b["type"] for b in body["messages"][0]["content"]] == ["image", "text"]
    assert "temperature" not in body and "top_p" not in body and "top_k" not in body


def test_the_cached_prefix_is_byte_identical_across_turns_and_long_enough_to_cache():
    """Claude 5.5 models cache a prefix of 512 tokens or more; the planner's
    system prompt is well above that (4 characters a token is a low guess)."""
    a = build_payload("claude-haiku-5-5", planner_messages("Open the find bar."), [FRAME], 600)
    b = build_payload("claude-haiku-5-5", planner_messages("Scroll down."), [], 600)
    assert a["system"] == b["system"]
    assert len(a["system"][0]["text"]) // 4 >= 512


@pytest.mark.parametrize(
    "model, fields",
    [
        ("claude-haiku-5-5", {"thinking": {"type": "disabled"}}),
        ("claude-sonnet-5-5", {"thinking": {"type": "between_tools"}}),
        ("claude-sonnet-5", {"thinking": {"type": "disabled"}}),
        ("claude-opus-5", {"thinking": {"type": "disabled"}}),
        ("claude-opus-5-5", {"output_config": {"effort": "low"}}),
        ("claude-fable-5-2", {"output_config": {"effort": "low"}}),
        ("claude-mythos-5-2", {"output_config": {"effort": "low"}}),
        ("claude-opus-4-8", {}),
        ("claude-sonnet-4-6", {}),
        ("claude-haiku-4-5", {}),
        ("some-proxy-model", {}),
        ("claude-haiku-5-5-preview", {}),
    ],
)
def test_fast_settings_by_model_family(model, fields):
    assert fast_settings(model) == fields
    body = build_payload(model, planner_messages(), [], 600)
    for key in ("thinking", "output_config"):
        assert body.get(key) == fields.get(key)


def test_plain_payload_has_no_breakpoint_and_no_thinking_fields():
    body = build_payload("claude-sonnet-5-5", planner_messages(), [FRAME], 600, fast=False)
    assert isinstance(body["system"], str) and "thinking" not in body and "output_config" not in body


def test_cached_tokens_are_reported_and_counted_in_the_input(mock, monkeypatch):
    seen = mock(lambda r, n: sse(OK))
    p = provider(monkeypatch)
    assert run(p, planner_messages()) == "click 1 2\n"
    assert seen[0]["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert p.timing.input_tokens == 1240 and p.timing.cached_input_tokens == 1200


def test_a_refused_fast_request_is_sent_once_plain_and_later_turns_stay_plain(mock, monkeypatch):
    def handler(request, n):
        if n == 1:
            return httpx.Response(400, json={"error": {"type": "invalid_request_error", "message": "thinking"}})
        return sse(OK)

    seen = mock(handler)
    p = provider(monkeypatch, "claude-sonnet-5-5")
    assert run(p, planner_messages()) == "click 1 2\n"
    assert seen[0]["thinking"] == {"type": "between_tools"}
    assert isinstance(seen[1]["system"], str) and "thinking" not in seen[1]
    assert run(p, planner_messages()) == "click 1 2\n"
    assert len(seen) == 3 and isinstance(seen[2]["system"], str)


def test_a_400_the_plain_request_also_gets_is_raised_and_fast_stays_on(mock, monkeypatch):
    seen = mock(lambda r, n: httpx.Response(400, json={"error": {"message": "image too large"}}))
    p = provider(monkeypatch)
    with pytest.raises(ProviderError, match="HTTP 400"):
        run(p, planner_messages())
    assert len(seen) == 2 and p.fast is True


@pytest.mark.parametrize("status", [401, 429, 500])
def test_other_errors_are_not_retried(mock, monkeypatch, status):
    seen = mock(lambda r, n: httpx.Response(status, json={"error": {"message": "no"}}))
    p = provider(monkeypatch)
    with pytest.raises(ProviderError, match=f"HTTP {status}"):
        run(p, planner_messages())
    assert len(seen) == 1
