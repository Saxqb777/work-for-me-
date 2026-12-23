"""Smart end of speech: close a hands-free utterance as soon as what was
said is clearly a whole request, instead of always waiting out the VAD's
hangover (audio/vad.py, 500 ms of silence).

The early transcription (audio/early.py) already transcribes what was said
once the speaker has been quiet for a short pause. When that transcript comes
back, the speaker is still quiet (as strictly as early.py judges quiet: a soft
last word over a fan counts as talking) and has been for at least `SHORT_MS`,
and `complete_request` says the words are a whole request, the utterance ends
there and that transcript is the answer: no hangover left to wait, and no
transcription after the end either.

Everything else keeps the full hangover: a trailing comma, "and", "then", a
preposition, or a filler word at the end; a single word; requests that
people often continue after a pause because they adjust something ("Scroll
down. A bit more.", "Zoom in. More."); and requests that put text somewhere,
whose next step often follows after a breath ("Search for Jeff, then press
search.": speech-to-text writes the first half as "Search for Jeff." with a
full stop, the same as the whole request "Search for Jeff."). The rules only decide when to stop
listening early, never what the request means, and they fail towards the
long wait: a request they do not recognize ends after the hangover as before.
The end-of-speech replay (scripts/bench_speed.py --replay --endpoint smart)
checks that no committed recording is cut off early.
"""

from __future__ import annotations

import re
import unicodedata

# The early transcription's pause when the smart end is on (early.py's own
# default is 250 ms): a run thrown away because the speaker went on costs
# only CPU, and the sooner it starts the sooner the utterance can close.
CHECK_MS = 150
# The least quiet a complete request closes on. Gaps between the words of a
# sentence are shorter; a speaker who pauses longer mid-request ends it with
# a comma or "and", which keeps the long wait.
SHORT_MS = 250

# Words that leave a sentence open when they come last.
_OPEN_END = frozenset(
    "and or but then so to for with of in on at from into onto by about than as if when while because "
    "the a an my your this that these those its their our "
    "um uh er erm hmm like also plus".split()
)
# Of those, the ones a finished request never ends with ("turn it on", "log
# in" and "do that" are finished).
_MORE_COMES = _OPEN_END - frozenset("in on this that these those as than about like also plus for".split())
# Requests people often continue after a pause: they adjust something by an
# amount and then correct it ("a bit more", "no, up").
_ADJUST_VERBS = frozenset(
    "scroll zoom move drag turn raise lower increase decrease resize nudge swipe page shift volume".split()
)
# Requests that put text somewhere: "then press search" or "and hit return"
# often follows after a pause.
_TEXT_VERBS = frozenset("search type write enter fill input put paste rename find look google call text".split())
_ADJUST_WORDS = frozenset(
    "up down left right more less bit further again back forward louder quieter softer bigger smaller "
    "higher lower faster slower".split()
)


def _words(text: str) -> list[str]:
    s = unicodedata.normalize("NFKC", text).lower().replace("’", "'")
    return re.findall(r"[^\W_]+(?:'[^\W_]+)?", s)


def open_ended(text: str) -> bool:
    """True when `text` stops in the middle of a sentence: "Open Teams and",
    "Send it to". The rest usually follows after a breath."""
    t = (text or "").strip().rstrip("\"'”’)»")
    if not t:
        return False
    if t[-1] in ",，、:;…" or t.endswith(".."):
        return True
    words = _words(t)
    return len(words) > 1 and words[-1] in _MORE_COMES


def complete_request(text: str) -> bool:
    """True when `text` (a transcript so far) clearly ends a whole request:
    "Click the search button.", "Open the find bar.", "What does it say?".
    False for anything open-ended or unsure (see the module doc)."""
    t = (text or "").strip().rstrip("\"'”’)»")
    if not t or t[-1] not in ".?!。？！":
        return False
    if t.endswith("..") or t.endswith("…"):
        return False  # trailing off
    words = _words(t)
    if len(words) < 2:
        return False
    if words[-1] in _OPEN_END:
        return False
    if words[0] in _ADJUST_VERBS or words[-1] in _ADJUST_WORDS or words[0] in _TEXT_VERBS:
        return False
    return True
