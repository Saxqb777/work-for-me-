"""Anthropic Messages API (streaming SSE) over httpx.

Two things keep the first command line quick:

- Prompt caching. The planner's system prompt (about 1,000 to 1,400 tokens)
  is the same on every turn of a session; only the user turn (screenshot,
  element table, task state) changes. The system prompt goes out as one text
  block with a `cache_control` breakpoint, so from the second request on the
  API reads it from cache instead of processing it again. Render order is
  tools, then system, then messages, and the planner sends no tools, so the
  cached prefix is exactly the system prompt. Claude 5.5 models cache a
  prefix of 512 tokens or more; a shorter one is simply not cached (no
  error). `message_start` reports `cache_read_input_tokens`, kept as
  `timing.cached_input_tokens` and logged with every turn.
- No thinking before the first line. The brain parses command lines while
  the model writes them, and thinking would hold back the first one.
  `fast_settings` turns thinking off (or to its lowest effort where it cannot
  be turned off) per model family. A 400 for the fast request is retried
  once with the plain one, the way gemini.py drops its thinking config.

`meter`, when set, gets (model, timing) once for every request the API counted,
also one that failed or was cut short: spend.py turns it into money.
"""

from __future__ import annotations

import re
from contextlib import aclosing
from typing import AsyncIterator, Callable, Sequence

from ._http import sse_json
from .base import Frame, Message, ProviderError, StreamTiming, ToolSpec

API_VERSION = "2023-06-01"
CACHE = {"type": "ephemeral"}  # the 5-minute cache; every hit refreshes it
# Thinking counts against max_tokens. A model that always thinks gets this
# much on top, so the command lines after it are not cut off. Only tokens
# actually written are billed.
THINKING_ROOM = 4000
CHARS_PER_TOKEN = 3  # to estimate the output of a reply that was cut short
_ALWAYS_THINKS = re.compile(r"claude-(?:sonnet-5-6|opus-5-[56]|fable-5(?:-\d+)?|mythos-5(?:-\d+)?)")


def fast_settings(model: str) -> dict:
    """Request fields for the lowest-latency reply on `model`; {} when unsure.

    - Claude Haiku 5.5, Sonnet 5 and Opus 5 think by default and accept
      `thinking: disabled` at their default effort.
    - Claude Sonnet 5.5 rejects `disabled`; `between_tools` is how it turns
      thinking off (the planner sends no tools).
    - Claude Sonnet 5.6, Opus 5.5 and 5.6, Fable and Mythos cannot turn
      thinking off; low effort keeps it short.
    - Opus 4.x, Sonnet 4.x, Haiku 4.5 and older do not think unless asked,
      and an unknown model keeps the API's defaults.
    """
    name = model.lower().rsplit("/", 1)[-1]
    if re.fullmatch(r"claude-sonnet-5-5", name):
        return {"thinking": {"type": "between_tools"}}
    if re.fullmatch(r"claude-(?:haiku-5-5|sonnet-5|opus-5)", name):
        return {"thinking": {"type": "disabled"}}
    if _ALWAYS_THINKS.fullmatch(name):
        return {"output_config": {"effort": "low"}}
    return {}


def always_thinks(model: str) -> bool:
    return _ALWAYS_THINKS.fullmatch(model.lower().rsplit("/", 1)[-1]) is not None


def build_payload(
    model: str, messages: list[Message], images: Sequence[Frame], max_tokens: int, *, fast: bool = True
) -> dict:
    """The request body. fast=False is the plain request a 400 falls back to:
    no thinking or effort fields and no cache breakpoint."""
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    convo: list[dict] = []
    for m in messages:
        if m.role == "system":
            continue
        convo.append({"role": m.role, "content": [{"type": "text", "text": m.content}]})
    if images:
        if not convo or convo[-1]["role"] != "user":
            convo.append({"role": "user", "content": []})
        blocks = [
            {"type": "image", "source": {"type": "base64", "media_type": f.mime, "data": f.b64()}} for f in images
        ]
        # Images before the text of the last user turn, as Anthropic recommends.
        convo[-1]["content"] = blocks + convo[-1]["content"]
    if always_thinks(model):
        max_tokens += THINKING_ROOM
    payload: dict = {"model": model, "max_tokens": max_tokens, "messages": convo, "stream": True}
    if system:
        payload["system"] = [{"type": "text", "text": system, "cache_control": dict(CACHE)}] if fast else system
    if fast:
        payload.update(fast_settings(model))
    return payload


def _refused(exc: ProviderError) -> bool:
    # Only the prefix comes from the HTTP status (see gemini.py).
    return str(exc).startswith("HTTP 400 from ")


class AnthropicProvider:
    supports_images = True
    supports_audio_in = False

    def __init__(self, model: str, api_key: str | None, base_url: str):
        self.model = model
        self.name = f"anthropic:{model}"
        self._key = api_key
        self.base_url = base_url
        self.timing = StreamTiming()
        # False once the API refused the fast request and took the plain one:
        # later turns send the plain one straight away.
        self.fast = True
        self.meter: Callable[[str, StreamTiming], None] | None = None

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        if not self._key:
            raise ProviderError("no Anthropic API key (set ANTHROPIC_API_KEY)")
        self.timing = StreamTiming()
        headers = {"x-api-key": self._key, "anthropic-version": API_VERSION, "content-type": "application/json"}
        payload = build_payload(self.model, messages, images, max_tokens, fast=self.fast)
        yielded = False
        try:
            async with aclosing(self._events(headers, payload)) as events:
                async for text in events:
                    yielded = True
                    yield text
            return
        except ProviderError as exc:
            if yielded or not self.fast or not _refused(exc):
                raise
        self.timing = StreamTiming()
        payload = build_payload(self.model, messages, images, max_tokens, fast=False)
        async with aclosing(self._events(headers, payload)) as events:
            async for text in events:
                yield text
        self.fast = False

    async def _events(self, headers: dict, payload: dict) -> AsyncIterator[str]:
        timing, chars = self.timing, 0
        try:
            async with aclosing(self._read(headers, payload, timing)) as reply:
                async for text in reply:
                    chars += len(text)
                    yield text
        finally:
            if self.meter is not None and timing.input_tokens is not None:
                if timing.done_at is None:  # cut short: the final count never came
                    timing.output_tokens = max(timing.output_tokens or 0, chars // CHARS_PER_TOKEN)
                self.meter(self.model, timing)

    async def _read(self, headers: dict, payload: dict, timing: StreamTiming) -> AsyncIterator[str]:
        ended = False
        async for ev in sse_json(
            f"{self.base_url}/messages",
            headers=headers,
            payload=payload,
            timing=timing,
            base_url=self.base_url,
            last="message_stop",
        ):
            kind = ev.get("type")
            if kind == "content_block_delta":
                delta = ev.get("delta")
                if not isinstance(delta, dict):
                    raise ProviderError("Anthropic sent an invalid content block delta")
                if delta.get("type") != "text_delta":
                    continue
                text = delta.get("text")
                if not isinstance(text, str):
                    raise ProviderError("Anthropic sent an invalid content block delta")
                if text:
                    timing.mark_token()
                    yield text
            elif kind == "message_start":
                usage = ev.get("message", {}).get("usage", {})
                fresh = usage.get("input_tokens")
                read = usage.get("cache_read_input_tokens") or 0
                written = usage.get("cache_creation_input_tokens") or 0
                # Every prompt token, as the other adapters count them; the
                # cached share is kept apart. input_tokens alone is only the
                # part after the last cache breakpoint.
                timing.input_tokens = fresh + read + written if isinstance(fresh, int) else fresh
                timing.cached_input_tokens = read if isinstance(read, int) else None
                timing.cache_write_tokens = written if isinstance(written, int) else None
            elif kind == "message_delta":
                timing.output_tokens = ev.get("usage", {}).get("output_tokens")
            elif kind == "error":
                raise ProviderError(f"Anthropic error: {ev.get('error', {}).get('type', 'unknown')}")
            elif kind == "message_stop":
                timing.mark_done()
                ended = True  # and the loop ends: read to its end, the connection is used again
        if not ended:
            raise ProviderError("Anthropic stream ended before message_stop")


# "Claude (Auto)": the smallest Claude that does the job.
AUTO = "auto"
AUTO_MODELS = ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6")
# Refusals of the model itself, not of this request: no access, or not there.
_NO_MODEL = re.compile(r"HTTP (?:400|403|404) from ")


class ClaudeAuto:
    """Three Claude models behind one provider. `choose` picks the first from
    the request (brain/route.py: a small job starts on Haiku, a chain on
    Sonnet) and `step_up` moves up one for the rest of the job when steps
    keep failing. Each job gets its own instance, so the next one starts
    small again. `name`, `model` and `timing` are the current model's.

    A model the account cannot use (some organizations cannot use every one)
    is dropped for this job and the next one down takes the turn."""

    supports_images = True
    supports_audio_in = False

    def __init__(self, tiers: Sequence[AnthropicProvider]):
        self.tiers = list(tiers)
        self.tier = 0

    @property
    def current(self) -> AnthropicProvider:
        return self.tiers[self.tier]

    @property
    def model(self) -> str:
        return self.current.model

    @property
    def name(self) -> str:
        return self.current.name

    @property
    def timing(self) -> StreamTiming:
        return self.current.timing

    @property
    def meter(self):
        return self.current.meter

    @meter.setter
    def meter(self, value) -> None:
        for p in self.tiers:
            p.meter = value

    def choose(self, chain: bool) -> None:
        self.tier = min(1 if chain else 0, len(self.tiers) - 1)

    def step_up(self) -> bool:
        """The next larger model from here on; False when this is the largest."""
        if self.tier + 1 >= len(self.tiers):
            return False
        self.tier += 1
        return True

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        while True:
            yielded = False
            try:
                reply = self.current.stream(messages, images=images, tools=tools, max_tokens=max_tokens)
                async with aclosing(reply) as texts:
                    async for text in texts:
                        yielded = True
                        yield text
                return
            except ProviderError as exc:
                if yielded or self.tier == 0 or not _NO_MODEL.match(str(exc)):
                    raise
                del self.tiers[self.tier :]
                self.tier -= 1


def create(model: str, config) -> AnthropicProvider | ClaudeAuto:
    key, base_url = config.api_key("anthropic"), config.base_url("anthropic")
    if model.lower() == AUTO:
        return ClaudeAuto([AnthropicProvider(m, key, base_url) for m in AUTO_MODELS])
    return AnthropicProvider(model, key, base_url)
