"""What went wrong, in plain words.

The user never reads a Python error name or a server's error code: they read
what happened and what to do about it. The technical line goes to the log
(`redact.error_text`)."""

from __future__ import annotations

import re

# Nothing newer than the last stop arrived, or no picture at all.
NO_PICTURE = (
    "I can't see your screen right now, so I did nothing. Try again. If it keeps happening, turn Work For Me off "
    "and on in System Settings > Privacy & Security > Screen Recording."
)
TOO_LONG = "This took too long, so I stopped."
WENT_WRONG = "Something went wrong on my side, so I stopped. Try again."

WHO = {
    "anthropic": "Claude",
    "claude": "Claude",
    "chatgpt": "ChatGPT",
    "codex": "ChatGPT",
    "openai": "OpenAI",
    "openai-realtime": "OpenAI",
    "gemini": "Gemini",
    "google": "Gemini",
    "gemini-live": "Gemini",
    "gemini-computer-use": "Gemini",
    "openrouter": "OpenRouter",
    "deepseek": "DeepSeek",
    "vercel": "Vercel",
    "ollama": "Ollama",
    "lmstudio": "LM Studio",
    "vllm": "vLLM",
}
LOCAL = {"ollama", "lmstudio", "vllm"}

# "ValueError: …", "ReadTimeout (host)", "HTTPStatusError": the class name of an exception.
_CLASS = re.compile(r"([A-Za-z_]\w*)(?:: ?| ?(?=\()|$)")
_HTTP = re.compile(r"^HTTP \d{3} from \S+: ")


class NoPicture(ValueError):
    """No recent picture of the screen: nothing may act."""

    def __init__(self, held: str = ""):
        super().__init__(f"I can't see your screen right now ({held}), so I did nothing." if held else NO_PICTURE)


def _error_name(text: str) -> str:
    """The exception class name `text` starts with, or ""."""
    m = _CLASS.match(text)
    return m[0] if m and sum(c.isupper() for c in m[1]) >= 2 and any(c.islower() for c in m[1]) else ""


def is_technical(text: str) -> bool:
    """True when `text` starts with the name of an exception class."""
    return bool(_error_name(text))


def model_trouble(model: str, reason: str) -> str:
    """Why the model `model` ("anthropic:claude-…") did not answer, and what
    to do about it."""
    vendor = model.partition(":")[0].strip().lower()
    who = WHO.get(vendor, "The model")
    whom = WHO.get(vendor, "the model")  # inside a sentence
    low = reason.lower()

    def has(*words: str) -> bool:
        return any(w in low for w in words)

    if has(
        "credit balance", "insufficient_quota", "insufficient balance", "insufficient credits", "http 402", "billing"
    ):
        return f"{who} is out of credit. Add some to your account, then try again."
    if has("http 401", "http 403", "401 unauthorized", "403 forbidden", "api key", "api_key", "x-api-key"):
        return f"{who} refused the key. Check it in Settings > Models."
    if has("http 429", "http 529", "rate limit", "rate_limit", "resource_exhausted", "quota", "overloaded"):
        return f"{who} is busy or at its limit. Wait a minute and try again."
    if has("could not read the model's reply", "not valid json", "invalid content block", "message_stop"):
        return f"{who} sent an answer I could not read. Try again, or pick another model in Settings > Models."
    if has("timeout", "timed out", "took longer"):
        return f"{who} took too long to answer. Try again."
    if has("connecterror", "connection", "network", "getaddrinfo", "name or service", "nodename", "proxy", "readerror"):
        if vendor in LOCAL:
            return f"{who} is not running on this computer. Start it, then try again."
        return f"I can't reach {whom}. Check the internet connection and try again."
    if has("http 5", "server_error", "server error", "api_error", "http 500"):
        return f"{who} has a problem on its side. Try again in a minute."
    if has("http 404", "not_found", "model not found"):
        return f"{who} does not have that model. Pick another one in Settings > Models."
    detail = reason[len(_error_name(reason)) :]
    detail = _HTTP.sub("", detail).strip()
    return f"{who} could not do this" + (f": {detail}" if detail else ". Try again.")


def job_trouble(reason: str) -> str:
    """Why a job stopped when the model was not to blame."""
    if not reason or is_technical(reason):
        return WENT_WRONG
    if reason[0].isupper():
        return reason  # already a sentence for the user
    return f"I stopped: {reason}"


def crash(exc: BaseException) -> str:
    """What the user reads when an unexpected exception ended a job."""
    return str(exc) if isinstance(exc, NoPicture) else WENT_WRONG


# What macOS has not allowed yet: only the user can change it.
NOT_ALLOWED = {
    "no_accessibility": "Work For Me may not click or type yet. Turn it on in System Settings > "
    "Privacy & Security > Accessibility",
}


def refusal(code: str) -> str:
    """A refusal code the app sent back ("stale_target") as words."""
    if code in NOT_ALLOWED:
        return NOT_ALLOWED[code]
    return code.replace("_", " ") if re.fullmatch(r"[a-z]+(?:_[a-z]+)+", code) else code
