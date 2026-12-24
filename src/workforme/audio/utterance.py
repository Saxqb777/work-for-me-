"""What a push-to-talk recording asks for, before anything is planned.

  heard_speech(pcm, rate)   False for silence: nothing is transcribed (or sent
                            to a cloud speech service) for a recording without
                            a single loud enough moment
  clean_transcript(text)    drops the non-speech tags speech-to-text writes for
                            noise ("[BLANK_AUDIO]", "(coughing)", "[gunshot]", "♪")
  is_stop(text)             True when the whole utterance is a stop word
                            ("stop", "arrête", "توقف" ...): the session stops
                            the running task instead of starting a new one
  is_sleep(text)            True for "go to sleep", "stop listening" ...: the
                            switch goes off (server/listening.py)
  is_wait(text)             True for "wait", "hold on": stops a running job
  yes_or_no(text)           the answer to an open question, and what was said
                            after it ("no, send it to Bob")
  is_resume(text)           True for "continue", "go on", "try again": the job
                            that stopped goes on
  is_meant(text)            True for "that was for you": what was just taken
                            for talk is done after all
  is_filler(text)           True for sounds and small talk that ask for nothing
                            ("um", "okay", "thank you")
  is_request(text)          True when the words clearly ask for something to be
                            done ("open Teams", "can you find ...")

Stop, sleep and wait words are whole utterances only, so "stop the timer"
stays a task.
"""

from __future__ import annotations

import re
import unicodedata

from .vad import rms_dbfs

# Quieter than this in every 30 ms window: digital or near silence. Far below
# speech from any microphone (about -40 to -15 dBFS), so a quiet speaker
# still gets through; a noisy room does too and is left to the transcript check.
SILENCE_DBFS = -55.0
_WINDOW_S = 0.03


def heard_speech(pcm: bytes, rate: int) -> bool:
    step = max(2, int(rate * _WINDOW_S) * 2)
    return any(rms_dbfs(pcm[i : i + step]) > SILENCE_DBFS for i in range(0, len(pcm), step))


# [BLANK_AUDIO], [ Silence ], (coughs), (music), *laughs*, ♪ ... ♪
_TAGS = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|[♪♫]+")


def clean_transcript(text: str) -> str:
    """The spoken words only; "" when the transcript holds nothing but noise tags."""
    words = _TAGS.sub(" ", text or "")
    if not any(unicodedata.category(ch)[0] in "LN" for ch in words):
        return ""
    return " ".join(words.split())


def _norm(text: str) -> str:
    """Lower case, no punctuation except ' and -, no combining marks (Arabic
    short vowels, decomposed accents), single spaces."""
    s = unicodedata.normalize("NFD", text.replace("’", "'").lower())
    s = "".join(
        " " if unicodedata.category(ch)[0] == "P" and ch not in "'-" else ch
        for ch in s
        if unicodedata.category(ch) != "Mn"
    )
    return " ".join(s.split()).strip(" '-")


_STOP_WORDS = {
    # English
    "stop",
    "stop it",
    "stop now",
    "stop that",
    "stop stop",
    "cancel",
    "cancel that",
    "cancel it",
    "abort",
    "halt",
    "never mind",
    "nevermind",
    "freeze",
    # French
    "arrête",
    "arrete",
    "arrêtez",
    "arretez",
    "arrête-toi",
    "arrête toi",
    "arrête ça",
    "stoppe",
    "annule",
    "annuler",
    # Spanish, Portuguese
    "para",
    "pare",
    "detente",
    "alto",
    "cancela",
    "basta",
    "parar",
    # German
    "stopp",
    "abbrechen",
    "aufhören",
    "hör auf",
    # Arabic (with and without the article and hamza forms)
    "توقف",
    "وقف",
    "قف",
    "أوقف",
    "اوقف",
    "كفى",
    "إلغاء",
    "الغاء",
    "ألغ",
    "الغ",
    # Hindi, Chinese, Japanese, Korean, Russian
    "रुको",
    "बंद करो",
    "रुक जाओ",
    "停",
    "停止",
    "停下",
    "别动",
    "取消",
    "止めて",
    "やめて",
    "ストップ",
    "止まれ",
    "멈춰",
    "그만",
    "정지",
    "стоп",
    "остановись",
    "хватит",
    "отмена",
}
_STOP_WORDS = {_norm(w) for w in _STOP_WORDS}
_POLITE = r"hey|ok|okay|please|work for me|workforme|s'il te plait|por favor|bitte|من فضلك"
_LEAD = re.compile(rf"^(?:(?:{_POLITE})\s+)+")
_TRAIL = re.compile(rf"(?:\s+(?:{_POLITE}))+$")


def is_stop(text: str) -> bool:
    s = _norm(clean_transcript(text))
    s = _TRAIL.sub("", _LEAD.sub("", s)).strip()
    if s in _STOP_WORDS:
        return True
    # "stop, stop" / "arrête arrête"
    parts = s.split()
    return len(parts) in (2, 3) and len(set(parts)) == 1 and parts[0] in _STOP_WORDS


def _bare(text: str) -> str:
    """The spoken words without "hey", "please" or the app's name around them."""
    s = _norm(clean_transcript(text))
    return _TRAIL.sub("", _LEAD.sub("", s)).strip()


_SLEEP_WORDS = {
    _norm(w)
    for w in (
        # English
        "go to sleep|go sleep|sleep|sleep now|time to sleep|you can sleep now|go back to sleep|stop listening|"
        "stop listening to me|don't listen|turn off|turn yourself off|switch off|switch yourself off|mic off|"
        "turn off the mic|turn the mic off|turn off the microphone|good night|goodnight|"
        # French, Spanish, Portuguese, German, Italian
        "va dormir|dors|arrête d'écouter|éteins-toi|bonne nuit|duérmete|vete a dormir|a dormir|deja de escuchar|"
        "apágate|buenas noches|vai dormir|dorme|pare de ouvir|desliga-te|boa noite|geh schlafen|schlaf|schlaf jetzt|"
        "hör auf zuzuhören|schalte dich aus|gute nacht|vai a dormire|dormi|smetti di ascoltare|buonanotte|"
        # Arabic, Hindi, Chinese, Japanese, Korean, Russian
        "نام|اذهب للنوم|توقف عن الاستماع|सो जाओ|सुनना बंद करो|去睡觉|睡觉吧|别听了|停止聆听|寝て|おやすみ|聞くのをやめて|"
        "잘 자|그만 들어|спи|иди спать|перестань слушать"
    ).split("|")
}
_WAIT_WORDS = {
    _norm(w) for w in "wait|wait wait|hold on|hang on|one second|one sec|wait a second|wait a minute|no wait".split("|")
}


def _any(words: str) -> str:
    """A pattern for any of `words` ("yes|go ahead"), normalized like what is heard."""
    return "|".join(sorted((re.escape(_norm(w)) for w in words.split("|")), key=len, reverse=True))


_YES = _any(
    "yes|yeah|yea|yep|yup|ya|sure|ok|okay|absolutely|definitely|correct|confirm|confirmed|approve|approved|allow|"
    "allow it|go ahead|do it|go for it|oui|vas-y|sí|claro|adelante|sim|ja|mach das|va bene|"
    "да|давай|نعم|ايوه|أيوه|हाँ|हाँ जी|是|是的|好|好的|可以|はい|いいよ|네|예|응"
)
# What may come with a yes. Anything else after it is not a plain yes.
_YES_MORE = _any(
    "please|thanks|thank you|of course|that's fine|that's right|that's ok|that's okay|fine|good|do that|"
    "send it|send|delete it|delete|pay|pay it|buy it|close it|run it|submit it|sign in|and|then|work for me"
)
_YES_ONLY = re.compile(rf"^(?:{_YES})(?:\s+(?:{_YES}|{_YES_MORE}))*$")
_NO_WORDS = _any(
    "no|nope|nah|not|never mind|nevermind|cancel|stop|non|nein|não|nee|не|нет|لا|नहीं|मत|不|不要|不行|别|いいえ|だめ|"
    "아니|아니요|안 돼"
)
_DONT = (
    r"(?:don't|do not)(?:\s+(?:do|send|delete|pay|buy|close|run|submit|press|click|open)(?:\s+(?:it|that|this|them))?)?"
)
_NO = re.compile(rf"^(?:{_NO_WORDS}|{_DONT})(?:\s+(?:{_NO_WORDS}|{_DONT}|thanks|thank you|please))*(?=\s|$)")
_NOT_A_NO = re.compile(r"^no (?:problem|worries|issue|doubt)\b")


def yes_or_no(text: str) -> tuple[bool, str] | None:
    """(True, "") for a plain yes; (False, what follows) for a no: "no, send
    it to Bob" gives (False, "send it to Bob"). None when it is neither."""
    said = clean_transcript(text)
    s = _norm(said)
    if _YES_ONLY.match(s):
        return True, ""
    if _NOT_A_NO.match(s):
        return None
    m = _NO.match(s)
    if m is None:
        return None
    # The words after the no, as they were said (case and accents kept).
    drop = len(s[: m.end()].split())
    return False, " ".join(said.split()[drop:]).strip(" ,.-") if len(said.split()) == len(s.split()) else s[m.end() :]


def is_sleep(text: str) -> bool:
    return _bare(text) in _SLEEP_WORDS


def is_wait(text: str) -> bool:
    return _bare(text) in _WAIT_WORDS


_RESUME_WORDS = {
    _norm(w)
    for w in (
        "continue|continue it|continue that|continue the job|continue from there|you can continue|go on|go on then|"
        "carry on|keep going|keep at it|resume|resume it|resume that|proceed|finish it|finish that|finish the job|"
        "pick up where you left off|continue where you left off|try again|try that again|try it again|retry|"
        # French, Spanish, Portuguese, German, Italian, Arabic, Hindi, Russian
        "continue s'il te plaît|continuez|reprends|réessaie|sigue|continúa|inténtalo de nuevo|continua|tenta de novo|"
        "weiter|mach weiter|versuch es noch mal|riprova|كمل|أكمل|استمر|जारी रखो|продолжай|продолжи"
    ).split("|")
}
_MEANT = re.compile(
    r"^(?:yes |no )?(?:(?:that|this|it) (?:was|is) (?:for|to) you|i (?:was|am) (?:talking|speaking) to you|"
    r"i'm (?:talking|speaking) to you|i meant you|i mean you|i said (?:it|that) to you|you do it|do it|do that)$"
)


def is_resume(text: str) -> bool:
    return _bare(text) in _RESUME_WORDS


def is_meant(text: str) -> bool:
    return bool(_MEANT.match(_bare(text)))


_FILLER = re.compile(
    r"^(?:(?:um+|uh+|erm*|hm+|mm+|mhm+|mm-hmm|mm hmm|uh-huh|uh huh|ah+|oh+|eh|huh|wow|whoa|oops|haha|ha|"
    r"yes|yeah|yep|yup|no|nope|nah|ok|okay|alright|all right|right|well|so|like|and|but|the|a|i|you|it|"
    r"thanks|thank you|thank you very much|thank you so much|thanks for watching|please|sorry|cool|nice|great|good|"
    r"perfect|awesome|hi|hey|hello|bye|goodbye|bye-bye|bye bye|see you|i see|got it|you know|sure|"
    r"let me see|let's see|let me think)(?:\s+|$))+$"
)


def is_filler(text: str) -> bool:
    """Nothing to do for it, and nothing to ask a checker about."""
    s = _norm(clean_transcript(text))
    return not s or bool(_FILLER.match(s))


# "Can you", "I want you to", "now", "and then" in front of what is asked.
_ASKS = re.compile(
    r"^(?:(?:hey|ok|okay|alright|please|now|then|next|also|and|so|just|first|after that|work for me|workforme|bro|dude|"
    r"(?:can|could|will|would) you(?: please| just)?|"
    r"(?:i want|i need|i'd like|i would like) you to|i want to|i need to|i'd like to|go ahead and|go and|"
    r"let's|help me(?: to)?|try to)\s+)*"
)
_DO = frozenset(
    "open close quit launch start stop pause resume play skip mute unmute click press tap hit select choose pick check "
    "uncheck tick type write enter fill put paste copy cut undo redo save download upload attach export import print "
    "scan scroll swipe zoom go switch move drag drop resize maximize minimize hide show find search look google browse "
    "read summarize summarise translate explain describe compare count calculate list tell ask say send reply respond "
    "answer forward email message text dm call ring post share tweet comment like follow subscribe unsubscribe create "
    "make add new build draft compose edit change update rename replace remove delete clear empty archive restore sort "
    "filter organize organise group merge split combine format highlight bold turn set enable disable connect "
    "disconnect join leave book reserve order buy pay cancel schedule remind reschedule accept decline sign log "
    "submit upload install uninstall run give get grab take fetch bring pull push refresh reload restart lock record "
    "screenshot capture crop convert remember forget repeat continue finish use teach watch".split()
)
_NAMED = re.compile(r"\b(?:work for me|workforme)\b")


_QUESTION = re.compile(
    r"^(?:what|what's|whats|who|who's|when|where|where's|why|how|which|whose|is|are|was|were|do|does|did|can|could|"
    r"will|would|should|has|have)\b.*\s"
)


def is_question(text: str) -> bool:
    """It asks something. Whom, only the checker can say."""
    s = _norm(clean_transcript(text))
    return bool(_QUESTION.match(s[_JOINING.match(s).end() :]))


_JOINING = re.compile(r"^(?:(?:hey|ok|okay|alright|now|then|and|so|bro|dude)\s+)*")


def asks_until(text: str) -> int:
    """Where "can you", "now", "I want you to" ends and what is asked begins."""
    return _ASKS.match(text.lower().replace("’", "'")).end()


def is_request(text: str) -> bool:
    """The words clearly ask for something: they name the app, or start with
    what to do. False only means "not sure" (English is all it reads)."""
    s = _norm(clean_transcript(text))
    if _NAMED.search(s):
        return True
    words = s[_ASKS.match(s).end() :].split()
    return len(words) >= 2 and words[0] in _DO
