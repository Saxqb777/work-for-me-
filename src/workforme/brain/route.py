"""How big a job is, read from the request alone: no model call, no wait, no cost.

"Claude (Auto)" (providers/claude_auto.py) starts a small job on Haiku and a
chain on Sonnet; a chain also gets more turns and time (`Config.limits_for`).
A wrong guess is cheap either way: a chain read as small moves up a model as
soon as two steps in a row go wrong, and a small job read as a chain costs a
cent. So the rules stay simple: words that join steps, a hand-off ("and send
it to..."), three or more actions, two apps, or a long request.
"""

from __future__ import annotations

import re

LONG_WORDS = 32
LONG_CHARS = 220
LONG_CJK = 45  # languages written without spaces

# Text in quotes is content to type, not steps.
_QUOTED = re.compile(r"“[^”]*”|\"[^\"]*\"|«[^»]*»|「[^」]*」")
_JOINED = re.compile(
    r"\b(?:then|after that|afterwards|once (?:it|that|you|they)|"
    r"when (?:it|that|you)(?:['’]?s|['’]?re| is| are) (?:done|finished|ready)|finally|one by one|for each|each of)\b"
    r"|;|->|→"
    r"|\b(?:luego|después|puis|ensuite|dann|danach|anschließend|depois|em seguida|затем|потом)\b"
    r"|ثم|بعد ذلك|फिर|उसके बाद|然后|然後|接着|それから|その後|그리고 나서|그다음|그 다음",
    re.I,
)
# "and send it", "and tell Sam": the result goes somewhere. Not "and tell me".
_HANDOFF = re.compile(
    r"\band\s+(?:also\s+)?(?:send|give|e-?mail|mail|message|text|tell|ask|share|post|forward|upload|attach|submit|"
    r"reply|paste)\b(?!\s+me\b)",
    re.I,
)
_CLAUSES = re.compile(r",|\band\b|\bthen\b|[.;:\n]\s*", re.I)
_LEAD_IN = re.compile(
    r"^(?:please|can you|could you|would you|i want you to|i need you to|i(?:'d| would) like you to|go(?: and)?|also|"
    r"now|just|to|first|next|finally|it|that|this)\s+",
    re.I,
)
_ACTION = re.compile(
    r"^(?:open|close|go to|find|search|look|check|read|click|press|type|write|draft|create|make|add|remove|delete|"
    r"send|give|e-?mail|mail|message|text|tell|ask|share|post|forward|upload|download|attach|submit|reply|paste|copy|"
    r"move|rename|save|export|convert|print|summari[sz]e|translate|compare|book|schedule|set|turn|play|pause|start|"
    r"join|switch|select|sort|fill|put|get|grab|take|use|install|update|change|edit|order|buy|pay)\b",
    re.I,
)
_BROWSERS = "chrome|safari|firefox|edge|arc|brave"
# Where the job runs ("in Chrome") is not a second app.
_IN_BROWSER = re.compile(rf"\b(?:in|on|with|using)\s+(?:google\s+)?(?:{_BROWSERS})\b", re.I)
_APPS = re.compile(
    rf"\b(teams|slack|claude|chatgpt|{_BROWSERS}|gmail|outlook|whatsapp|telegram|discord|zoom|notion|figma|canva|"
    r"spotify|finder|excel|word|powerpoint|keynote|numbers|notes|calendar|mail|imessage|messages|reminders|youtube|"
    r"github|linkedin|instagram|twitter|google (?:docs|sheets|drive|slides|calendar)|dropbox|trello|jira|linear|"
    r"vs ?code|xcode|terminal|photoshop|preview)\b",
    re.I,
)
_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")


def is_chain(request: str) -> bool:
    """True when the request reads as several steps, or steps in several apps."""
    text = _QUOTED.sub('""', request or "").strip()
    if not text:
        return False
    if len(text.split()) > LONG_WORDS or len(text) > LONG_CHARS or len(_CJK.findall(text)) > LONG_CJK:
        return True
    if _JOINED.search(text) or _HANDOFF.search(text) or len([ln for ln in text.splitlines() if ln.strip()]) > 2:
        return True
    apps = {m.lower() for m in _APPS.findall(_IN_BROWSER.sub(" ", text))}
    if len(apps) >= 2:
        return True
    return sum(1 for c in _CLAUSES.split(text) if _starts_action(c)) >= 3


def _starts_action(clause: str) -> bool:
    c = clause.strip()
    while (m := _LEAD_IN.match(c)) is not None:
        c = c[m.end() :]
    return bool(_ACTION.match(c))
