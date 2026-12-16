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
"""

from __future__ import annotations

import re
from typing import AsyncIterator, Sequence

from ._http import sse_json
from .base import Frame, Message, ProviderError, StreamTiming, ToolSpec

API_VERSION = "2023-06-01"
CACHE = {"type": "ephemeral"}  # the 5-minute cache; every hit refreshes it


def fast_settings(model: str) -> dict:
    """Request fields for the lowest-latency reply on `model`; {} when unsure.

    - Claude Haiku 5.5, Sonnet 5 and Opus 5 think by default and accept
      `thinking: disabled` at their default effort.
    - Claude Sonnet 5.5 rejects `disabled`; `between_tools` is how it turns
      thinking off (the planner sends no tools).
    - Claude Opus 5.5, Fable and Mythos cannot turn thinking off; low effort
      keeps it short.
    - Opus 4.x, Sonnet 4.x, Haiku 4.5 and older do not think unless asked,
      and an unknown model keeps the API's defaults.
    """
    name = model.lower().rsplit("/", 1)[-1]
    if re.fullmatch(r"claude-sonnet-5-5", name):
        return {"thinking": {"type": "between_tools"}}
    if re.fullmatch(r"claude-(?:haiku-5-5|sonnet-5|opus-5)", name):
        return {"thinking": {"type": "disabled"}}
    if re.fullmatch(r"claude-(?:opus-5-5|fable-5(?:-\d+)?|mythos-5(?:-\d+)?)", name):
        return {"output_config": {"effort": "low"}}
    return {}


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
            async for text in self._events(headers, payload):
                yielded = True
                yield text
            return
        except ProviderError as exc:
            if yielded or not self.fast or not _refused(exc):
                raise
        self.timing = StreamTiming()
        async for text in self._events(headers, build_payload(self.model, messages, images, max_tokens, fast=False)):
            yield text
        self.fast = False

    async def _events(self, headers: dict, payload: dict) -> AsyncIterator[str]:
        async for ev in sse_json(
            f"{self.base_url}/messages", headers=headers, payload=payload, timing=self.timing, base_url=self.base_url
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
                    self.timing.mark_token()
                    yield text
            elif kind == "message_start":
                usage = ev.get("message", {}).get("usage", {})
                fresh = usage.get("input_tokens")
                read = usage.get("cache_read_input_tokens") or 0
                written = usage.get("cache_creation_input_tokens") or 0
                # Every prompt token, as the other adapters count them; the
                # cached share is kept apart. input_tokens alone is only the
                # part after the last cache breakpoint.
                self.timing.input_tokens = fresh + read + written if isinstance(fresh, int) else fresh
                self.timing.cached_input_tokens = read if isinstance(read, int) else None
            elif kind == "message_delta":
                self.timing.output_tokens = ev.get("usage", {}).get("output_tokens")
            elif kind == "error":
                raise ProviderError(f"Anthropic error: {ev.get('error', {}).get('type', 'unknown')}")
            elif kind == "message_stop":
                self.timing.mark_done()
                return
        raise ProviderError("Anthropic stream ended before message_stop")


def create(model: str, config) -> AnthropicProvider:
    return AnthropicProvider(model, config.api_key("anthropic"), config.base_url("anthropic"))
