"""Claude checks the screen; the offline rules judge the risk.

For a setup with only a Claude key (`workforme serve` picks it then). A small
Claude model looks at the screenshot for "is it done?", "did the plan go
stale?" and "which one did they mean?". The offline checker (local.py) cannot
see the screen: it answers 0.5 to all of them, so without this a job counts
as done because the model said so.

Risk stays with the offline rules, so no model can talk the gate out of asking
before a delete or a payment. In the user's own job the gate does not even ask
this decider for a score (`offline_risk`): the word list would read the job's
words ("... and send it") into every click. It judges the step (trust.py).
"""

from __future__ import annotations

from typing import Sequence

from ..providers.base import Provider
from ..types import Frame
from .base import Answer, Question
from .local import LocalDecider
from .structured import StructuredDecider

DEFAULT_MODEL = "claude-haiku-5-5"
# These can only end or redirect a turn, so a slow check costs more than it saves.
OFFLINE = frozenset({"risk", "needs_replan"})


class ClaudeDecider:
    text_only = False
    offline_risk = True  # see LocalDecider

    def __init__(self, provider: Provider):
        self.provider = provider
        self.name = provider.name
        self._sees = StructuredDecider(provider)
        self._rules = LocalDecider()

    async def decide(
        self, questions: list[Question], *, text: str = "", images: Sequence[Frame] = (), state: dict | None = None
    ) -> list[Answer]:
        by_name: dict[str, Answer] = {}
        for backend, ask in (
            (self._rules, [q for q in questions if q.name in OFFLINE or q.kind == "score"]),
            (self._sees, [q for q in questions if not (q.name in OFFLINE or q.kind == "score")]),
        ):
            if ask:
                for a in await backend.decide(ask, text=text, images=images, state=state):
                    by_name[a.name] = a
        return [by_name[q.name] for q in questions]


def create(model: str, config) -> ClaudeDecider:
    from ..providers import get_provider

    return ClaudeDecider(get_provider(f"anthropic:{model or DEFAULT_MODEL}", config))
