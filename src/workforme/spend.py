"""What Claude calls cost: the price list, one call's cost, and today's total.

The numbers are an estimate from Anthropic's public price list and the token
counts in each reply (docs: about-claude/pricing). The bill in the Anthropic
Console is the real one. Only Claude is counted: a model with no price here
has no cost line and never reaches the daily cap.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .jsonstore import JsonStore, StoreError

KEEP_DAYS = 62


@dataclass(frozen=True)
class Price:
    """US dollars for a million tokens. cache_write: the 5-minute cache."""

    input: float
    output: float
    cache_read: float
    cache_write: float


PRICES: dict[str, Price] = {
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125),
    "claude-sonnet-5-6": Price(2, 10, 0.10, 2.50),
    "claude-sonnet-5-5": Price(2, 10, 0.10, 2.50),
    "claude-sonnet-5": Price(2, 10, 0.20, 2.50),
    "claude-opus-5-6": Price(4, 20, 0.20, 5),
    "claude-opus-5-5": Price(4, 20, 0.20, 5),
    "claude-opus-5": Price(5, 25, 0.50, 6.25),
}
# Haiku 5.5 costs more for a prompt over 100,000 tokens.
LONG_PROMPT = 100_000
LONG_PRICES: dict[str, Price] = {"claude-haiku-5-5": Price(0.50, 2.50, 0.05, 0.625)}

_FAMILY = re.compile(r"claude-(haiku|sonnet|opus|fable|mythos)\b")


def model_label(model: str) -> str | None:
    """ "Claude Sonnet" for claude-sonnet-5-6 (with or without a vendor
    prefix); None for a model that is not Claude."""
    m = _FAMILY.search((model or "").lower())
    return f"Claude {m[1].capitalize()}" if m else None


def _count(value) -> int:
    return value if type(value) is int and value > 0 else 0


def call_cost(model: str, timing) -> float | None:
    """US dollars for one reply (StreamTiming), or None without a price or
    before the API counted the prompt."""
    name = (model or "").lower().rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    price = PRICES.get(name)
    total = getattr(timing, "input_tokens", None)
    if price is None or type(total) is not int:
        return None
    if total > LONG_PROMPT:
        price = LONG_PRICES.get(name, price)
    read, written = _count(timing.cached_input_tokens), _count(timing.cache_write_tokens)
    fresh = max(0, total - read - written)
    usd = fresh * price.input + read * price.cache_read + written * price.cache_write
    return (usd + _count(timing.output_tokens) * price.output) / 1_000_000


def money(usd: float) -> str:
    """ "$1.20", "4¢", "under 1¢"."""
    if usd >= 0.995:
        return f"${usd:.2f}"
    return f"{round(usd * 100)}¢" if usd >= 0.01 else "under 1¢"


class SpendLog(JsonStore):
    """Each day's total in the data folder ({"days": {"2026-12-22": 0.42}}).
    Amounts only: no request, app or model name is written."""

    LABEL = "spending"

    def __init__(self, path: str | Path, today=date.today):
        super().__init__(path)
        self._today = today
        # What this brain could not write, so the cap holds on a full disk.
        self._unsaved: dict[str, float] = {}

    @classmethod
    def in_data_dir(cls, data_dir: str | Path) -> SpendLog:
        return cls(Path(data_dir).expanduser() / "spend.json")

    def _days(self) -> dict[str, float]:
        days = self.read_raw().get("days")
        if not isinstance(days, dict):
            return {}
        return {
            k: float(v)
            for k, v in days.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e9
        }

    def today(self) -> float:
        day = self._today().isoformat()
        try:
            saved = self._days().get(day, 0.0)
        except StoreError:
            saved = 0.0
        return saved + self._unsaved.get(day, 0.0)

    def add(self, usd: float) -> float:
        """Add one call's cost; today's total after it."""
        day = self._today().isoformat()
        usd = max(0.0, usd) + self._unsaved.pop(day, 0.0)
        try:
            with self.locked():
                try:
                    days = self._days()
                except StoreError:
                    days = {}  # an unreadable file starts over: it only holds estimates
                days[day] = days.get(day, 0.0) + usd
                self.write_raw({"days": dict(sorted(days.items())[-KEEP_DAYS:])})
                return days[day]
        except (OSError, StoreError):
            self._unsaved = {day: usd}
            return self.today()
