"""The switch is on: the microphone stays open, and what is said is done.

One switch in the app (listen.set). On, the app streams the microphone and
nothing is held down: each thing said is found by the VAD, transcribed on this
computer and acted on here. Off, the app closes the microphone and stops
whatever was running.

What a thing said does, first match wins:

  "go to sleep"              the switch goes off (the app is told, and closes the mic)
  "stop", "wait"             the running job stops; still listening
  a question is open         "yes" or "no" answers it; "no, ..." goes on with the rest
  "Open Teams and"           cut off mid-sentence: joined with what follows
  "um", "thank you"          nothing
  a job is running           the words go to that job, which may still change course
  otherwise                  a new job

Words that do not start like a request ("dinner at eight then") are put to the
checker first, which reads text only; when it cannot say, they are a job.

Only speech to text on this computer: an open microphone is never streamed to
a company. The audio is kept in memory until it is transcribed, never written.
"""

from __future__ import annotations

import asyncio
import sys
from contextlib import suppress

from ..audio.endpoint import open_ended
from ..audio.local_speech import LocalSpeechError
from ..audio.stt import make_stt, voice_stays_local
from ..audio.utterance import clean_transcript, is_filler, is_request, is_sleep, is_stop, is_wait, yes_or_no
from ..audio.voice import VoicePipeline
from ..config import split_spec
from ..decide import base as dq
from ..redact import error_text

RATE = 24000
# Audio waiting for a slow transcription; past it the oldest is dropped.
MAX_WAITING_BYTES = RATE * 2 * 120
# How long half a sentence waits for its other half.
REST_S = 2.5
# How long the checker gets to say whether words were meant for the app.
CHECK_S = 3.0
NOT_FOR_US = 0.35
# Transcriptions failing in a row before the switch goes off.
MAX_FAILURES = 3

NEEDS_LOCAL = (
    "Listening needs the speech model on this computer, so an open microphone is never sent anywhere. "
    "Download it in Settings > Voice."
)
MAYBE_NOT = (
    "These words came from an open microphone and may not be meant for you. If they are clearly not a request "
    '(people talking to each other, a video playing), do nothing and write only: done "Not for me"'
)


class Listening:
    def __init__(self, session):
        self.s = session
        self.on = False
        self._chunks: asyncio.Queue[bytes] = asyncio.Queue()
        self._waiting = 0  # bytes in the queue
        self._ears: asyncio.Task | None = None
        self._part = ""  # half a sentence waiting for the rest
        self._part_timer: asyncio.Task | None = None
        self._speaking = False
        self._told = None  # the running job's brain, once words were added to it
        self._next: list[str] = []  # said while a job ran that could not take them
        self._follow: asyncio.Task | None = None
        self._failures = 0

    # ----------------------------------------------------------- the switch
    async def turn_on(self) -> None:
        if self.on:
            return await self.tell()
        s = self.s
        stt = None
        error = None
        if s.live is not None:
            error = "Live already listens. End it first."
        elif not (voice_stays_local(s.cfg) or split_spec(s.cfg.stt)[0] == "fake"):
            error = NEEDS_LOCAL
        else:
            try:
                stt = make_stt(s.cfg.stt, s.cfg)
                error = _not_ready(s.cfg.stt)
            except Exception as exc:
                error = str(exc)[:300]
        if error:
            return await s.emit("listen.state", on=False, error=error)
        self.on = True
        self._failures = 0
        self._chunks, self._waiting = asyncio.Queue(), 0
        s.drop_audio()
        self._ears = asyncio.create_task(self._run(stt))
        await self.tell()

    async def turn_off(self, error: str | None = None, notify: bool = True) -> None:
        """The app closes the microphone when it hears this."""
        if not self.on:
            return
        self.on = False
        self.forget()
        ears, self._ears = self._ears, None
        if ears is asyncio.current_task():
            self._chunks.put_nowait(b"")  # "go to sleep": the ears close themselves
        elif ears is not None:
            ears.cancel()
            await asyncio.gather(ears, return_exceptions=True)
        if notify:
            await self.tell(**({"error": error} if error else {}))

    async def sleep(self) -> None:
        """Off: the microphone closes and what was running stops."""
        if self.on:
            await self.turn_off()
            await self.s.stop()
            await self.s.label("Listening")

    async def tell(self, **more) -> None:
        await self.s.emit("listen.state", on=self.on, **more)

    def feed(self, pcm: bytes) -> None:
        self._waiting += len(pcm)
        self._chunks.put_nowait(bytes(pcm))
        while self._waiting > MAX_WAITING_BYTES:
            self._waiting -= len(self._chunks.get_nowait())

    def forget(self) -> None:
        """Drop what was said and not yet acted on (also when a job is stopped)."""
        self._part = ""
        for t in (self._part_timer, self._follow):
            if t is not None and t is not asyncio.current_task():
                t.cancel()
        self._part_timer = self._follow = self._told = None
        self._next.clear()

    # ------------------------------------------------------------- hearing
    async def _audio(self):
        while True:
            pcm = await self._chunks.get()
            if not self.on:
                return
            self._waiting -= len(pcm)
            yield pcm, RATE

    async def _run(self, stt) -> None:
        pipe = VoicePipeline(
            stt=stt,
            decider=None,
            partial_every_s=float("inf"),
            early=True,
            smart_end=True,
            max_utterance_s=60.0,
            on_speech=self._speech,
        )

        async def said(text: str) -> None:
            pipe.events.clear()  # nothing said is kept
            if not self.on:
                return
            self._failures = 0
            await self._heard(text)

        async def failed(exc: Exception) -> None:
            pipe.events.clear()
            pipe.stt_failures.clear()
            self._failures += 1
            if self._failures >= MAX_FAILURES:
                await self.turn_off(error=_ended(exc))

        pipe.on_final, pipe.on_error = said, failed
        try:
            await pipe.run(self._audio())
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self.turn_off(error=_ended(exc))

    def _speech(self, on: bool) -> None:
        self._speaking = on
        if on and self._part_timer is not None:
            self._part_timer.cancel()  # the other half may be coming
            self._part_timer = None
        elif not on and self._part and self._part_timer is None and self.on:
            self._part_timer = asyncio.create_task(self._rest_never_came())

    async def _rest_never_came(self) -> None:
        await asyncio.sleep(REST_S)
        self._part_timer = None
        text, self._part = self._part, ""
        if text:
            await self._guarded(self._act(text))

    async def _heard(self, text: str) -> None:
        await self._guarded(self._take(text))

    async def _guarded(self, work) -> None:
        """A problem with one thing said never ends the listening."""
        try:
            await work
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self.s.speech_failed(exc, "Heard you, but the job did not start.")

    # ------------------------------------------------------ what it means
    async def _take(self, text: str) -> None:
        s = self.s
        text = clean_transcript(text)
        if not text or s.guard_tripped():
            return
        if is_sleep(text):
            return await self.sleep()
        if is_stop(text) or (is_wait(text) and s.turn_busy()):
            await s.stop()  # forgets the rest too
            return await s.label("Listening")
        if (key := self._question()) is not None:
            answer = yes_or_no(text)
            if answer is None:
                return
            yes, rest = answer
            s.resolve(key, yes)
            await self.tell(heard=text)
            if not yes and is_request(rest):
                self._later(rest)
            return
        if self._part:
            text, self._part = f"{self._part.rstrip(' .,;:…')} {text}", ""
        if open_ended(text):
            self._part = text  # _speech starts the wait once this is dealt with
            return
        await self._act(text)

    def _question(self) -> str | None:
        """The question on the user's screen now, if one is."""
        return next((k for k in self.s.confirms if k in self.s.pending), None)

    async def _act(self, text: str) -> None:
        if is_filler(text):
            return
        unsure = not is_request(text)
        if unsure:
            p = await self._meant_for_us(text)
            if p is not None and p < NOT_FOR_US:
                return
            unsure = p is None or p < 0.7
        if not self.on:
            return  # switched off while it was checked
        s = self.s
        await self.tell(heard=text)
        if not s.turn_busy():
            try:
                s.request_pointer = s.pointer_now()
                await s.start(text, user=True, heard=True, maybe_not=MAYBE_NOT if unsure else None)
                return
            except ValueError:
                if not s.turn_busy():
                    raise
        # A job is running: it hears what was said and may still change
        # course. One that cannot listen (an instant step, a replay, another
        # agent's job) ends first.
        if (b := s.add_to_job(text, unsure)) is not None:
            self._told = b
            self._then()
        else:
            self._later(text)

    def _later(self, text: str) -> None:
        self._next.append(text)
        self._then()

    def _then(self) -> None:
        if self._follow is None or self._follow.done():
            self._follow = asyncio.create_task(self._after())

    async def _after(self) -> None:
        """When the running job ends: do what was said too late for it."""
        s = self.s
        while self.on:
            job = s.job
            if job is not None and not job.done():
                await asyncio.wait({job})
            b, self._told = self._told, None
            missed = [*(b.unheard if b is not None else []), *self._next]
            self._next.clear()
            if not missed or not self.on:
                return
            await self._guarded(s.start(". ".join(t.rstrip(" .") for t in missed), user=True, heard=True))

    async def _meant_for_us(self, text: str) -> float | None:
        """How likely the words were meant for the app; None: cannot say."""
        try:
            async with asyncio.timeout(CHECK_S):
                answers = await self.s.checker().decide([dq.addressed_to_agent()], text=text)
        except Exception:
            return None
        if not answers or answers[0].backend == "local":
            return None  # word rules only: they cannot tell
        return answers[0].probability

    async def close(self) -> None:
        with suppress(Exception):
            await self.turn_off(notify=False)


def _ended(exc: Exception) -> str:
    """Why the switch went off by itself, in plain words; the log names the error."""
    print(f"listening stopped: {error_text(exc)}", file=sys.stderr, flush=True)
    if isinstance(exc, LocalSpeechError):
        return str(exc)[:300]  # written for the user
    return "I stopped listening because I kept failing to understand speech. Switch me on to try again."


def _not_ready(spec: str) -> str | None:
    """Why the speech model on this computer cannot run now, or None."""
    from ..audio import local_speech

    return local_speech.problem(spec) if local_speech.is_local(spec) else None
