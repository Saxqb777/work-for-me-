"""What the user reads when something goes wrong: words, never an error name."""

import httpx
import pytest

from workforme import plain
from workforme.providers.base import ProviderError
from workforme.redact import error_text

CLAUDE = "anthropic:claude"


@pytest.mark.parametrize(
    "reason, says",
    [
        ("HTTP 401 from api.anthropic.com: invalid x-api-key", "refused the key"),
        ("HTTP 400 from api.anthropic.com: Your credit balance is too low to access the API", "out of credit"),
        ("HTTP 429 from api.anthropic.com: rate limit", "busy or at its limit"),
        ("HTTP 529 from api.anthropic.com: Overloaded", "busy or at its limit"),
        ("Anthropic error: overloaded_error", "busy or at its limit"),
        ("HTTP 500 from api.anthropic.com: Internal server error", "problem on its side"),
        ("ReadTimeout (api.anthropic.com)", "took too long"),
        ("ConnectError: All connection attempts failed (api.anthropic.com)", "check the internet connection"),
        ("HTTP 404 from api.anthropic.com: model not found", "does not have that model"),
    ],
)
def test_a_model_problem_says_what_to_do(reason, says):
    text = plain.model_trouble(CLAUDE, reason)
    assert says.lower() in text.lower() and "Claude" in text
    assert "HTTP" not in text and "Error" not in text


def test_an_unknown_model_problem_keeps_the_servers_words_only():
    text = plain.model_trouble(CLAUDE, "HTTP 400 from api.anthropic.com: image exceeds 5 MB maximum")
    assert text == "Claude could not do this: image exceeds 5 MB maximum"
    assert plain.model_trouble(CLAUDE, "KeyError: 'delta'") == "Claude could not do this: 'delta'"
    assert plain.model_trouble("", "") == "The model could not do this. Try again."


def test_a_model_on_this_computer_is_started_not_reconnected():
    text = plain.model_trouble("ollama:qwen", "ConnectError: refused (127.0.0.1)")
    assert text == "Ollama is not running on this computer. Start it, then try again."


@pytest.mark.parametrize(
    "exc",
    [
        ValueError("waiting for a fresh frame"),
        KeyError("x"),
        TimeoutError(),
        RuntimeError("a\nb"),
        httpx.ReadTimeout("", request=httpx.Request("GET", "https://example.com")),
    ],
)
def test_no_error_name_reaches_the_user(exc):
    assert plain.crash(exc) == plain.WENT_WRONG
    assert plain.is_technical(error_text(exc))
    assert plain.job_trouble(error_text(exc)) == plain.WENT_WRONG


def test_reasons_written_for_people_are_kept():
    assert not plain.is_technical(error_text(ProviderError("HTTP 500 from api.example.com")))
    assert plain.job_trouble("the app stopped sending the screen: Accessibility is off") == (
        "I stopped: the app stopped sending the screen: Accessibility is off"
    )
    assert plain.job_trouble(plain.NO_PICTURE) == plain.NO_PICTURE
    assert str(plain.NoPicture("Accessibility is off")) == (
        "I can't see your screen right now (Accessibility is off), so I did nothing."
    )
    assert plain.crash(plain.NoPicture()) == plain.NO_PICTURE


def test_refusal_codes_read_as_words():
    assert plain.refusal("stale_target") == "stale target"
    assert plain.refusal("stopped") == "stopped" and plain.refusal("No such file") == "No such file"
