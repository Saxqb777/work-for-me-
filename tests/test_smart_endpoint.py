"""Smart end of speech (audio/endpoint.py): a hands-free utterance closes as
soon as its early transcript is a whole request, and keeps the full hangover
for anything open-ended. No microphone, no model, no network."""

import asyncio
import json
from pathlib import Path

import pytest

from workforme.audio.early import EarlyTranscriber
from workforme.audio.endpoint import CHECK_MS, SHORT_MS, complete_request
from workforme.audio.vad import EnergyVAD
from workforme.audio.voice import VoicePipeline

from test_early_stt import CountingSTT, feed_all, quiet, voiced

FIX = Path(__file__).parent / "fixtures" / "voice-bench"


# ------------------------------------------------------------ the words
@pytest.mark.parametrize(
    "text",
    [
        "Click the search button.",
        "Open the find bar.",
        "What does the results say?",
        "Open Safari, please.",
        "Close this tab!",
        "Ouvre le Finder.",
        "“Send it to Sam.”",
    ],
)
def test_whole_requests(text):
    assert complete_request(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Click",  # no end punctuation: the speech-to-text heard no sentence end
        "Click the search button",
        "Search for Jeff,",  # a comma: more is coming
        "Search for Jeff and",
        "Type hello and then.",
        "Open the.",
        "Move it to.",
        "Click on um.",
        "Stop.",  # one word: too little to be sure (stop words have their own path)
        "Scroll down.",  # adjusting: "a bit more" often follows
        "Scroll down. A bit more.",
        "Zoom in.",
        "Turn the volume up.",
        "Go back.",
        "Make it bigger.",
        "Search for Jeff.",  # puts text somewhere: ", then press search" often follows
        "Type hello world.",
        "Open the find bar...",
        "Open the find bar…",
    ],
)
def test_open_ended_or_unsure_keep_the_long_wait(text):
    assert not complete_request(text)


# -------------------------------------------------------- the pieces
def test_end_now_closes_an_open_utterance_and_resets():
    vad = EnergyVAD(rate=16000)
    for i in range(0, len(voiced(400, 16000)), 640):
        vad.feed(voiced(400, 16000)[i : i + 640])
    assert vad.utterance()
    (ev,) = vad.end_now()
    assert ev.kind == "end" and ev.pcm and vad.utterance() == b""
    assert vad.end_now() == []


def test_ready_text_waits_for_the_run_and_does_not_take_it():
    async def run():
        stt = CountingSTT(text="Open the find bar.", delay=0.05)
        early = EarlyTranscriber(stt, 24000, pause_ms=CHECK_MS)
        feed_all(early, voiced(500), quiet(200))
        assert early.ready_text() is None  # still running
        await asyncio.sleep(0.08)
        assert early.ready_text() == "Open the find bar." and early.quiet_ms >= CHECK_MS
        assert await early.take() == "Open the find bar."

    asyncio.run(run())


def test_ready_text_is_none_once_they_speak_again():
    async def run():
        early = EarlyTranscriber(CountingSTT(text="Open the find bar."), 24000, pause_ms=CHECK_MS)
        audio = bytearray(feed_all(early, voiced(500), quiet(200)))
        await asyncio.sleep(0.01)
        assert early.ready_text() == "Open the find bar."
        early.feed(voiced(100), audio + voiced(100))
        assert early.ready_text() is None

    asyncio.run(run())


# --------------------------------------------------------- the pipeline
async def pipeline_run(text, *pieces, smart=True, delay=0.0):
    """Feed 20 ms chunks at 16 kHz in fake real time (one loop pass each);
    returns (finals, STT calls, the chunk index each final arrived at)."""
    stt = CountingSTT(text=text, delay=delay)
    finals, at = [], []
    n = 0

    def on_final(t):
        finals.append(t)
        at.append(n)

    pipe = VoicePipeline(stt, None, partial_every_s=60, on_final=on_final, early=True, smart_end=smart)

    async def chunks():
        nonlocal n
        for c in pieces:
            for i in range(0, len(c), 640):
                n += 1
                yield c[i : i + 640], 16000
                await asyncio.sleep(0)

    await pipe.run(chunks())
    return finals, stt.calls, at


def test_a_whole_request_closes_well_before_the_hangover():
    # 200 ms of room, 700 ms of speech, then silence: chunk 45 is the speech end.
    finals, calls, at = asyncio.run(
        pipeline_run("Open the find bar.", quiet(200, 16000), voiced(700, 16000), quiet(900, 16000))
    )
    assert finals == ["Open the find bar."] and len(calls) == 1
    quiet_chunks = at[0] - 45
    assert SHORT_MS / 20 <= quiet_chunks < 500 / 20, at  # closed on SHORT_MS of quiet, not the 500 ms hangover


def test_without_smart_end_the_same_request_waits_out_the_hangover():
    finals, calls, at = asyncio.run(
        pipeline_run("Open the find bar.", quiet(200, 16000), voiced(700, 16000), quiet(900, 16000), smart=False)
    )
    assert finals == ["Open the find bar."] and len(calls) == 1
    assert at[0] - 45 >= 500 / 20, at


@pytest.mark.parametrize("text", ["Scroll down.", "Search for Jeff,", "Type hello and"])
def test_open_ended_requests_wait_out_the_hangover(text):
    finals, _, at = asyncio.run(pipeline_run(text, quiet(200, 16000), voiced(700, 16000), quiet(900, 16000)))
    assert finals == [text] and at[0] - 45 >= 500 / 20, at


def test_words_after_a_short_pause_are_not_cut_off_when_the_transcript_is_slow():
    # The early run takes longer than the pause: by the time it returns, they
    # are talking again, so nothing closes until the second part ends.
    finals, calls, _ = asyncio.run(
        pipeline_run(
            "Open the find bar.",
            quiet(200, 16000),
            voiced(700, 16000),
            quiet(400, 16000),
            voiced(300, 16000),
            quiet(900, 16000),
            delay=0.5,
        )
    )
    assert len(finals) == 1 and len(calls) >= 2  # the early run was dropped and the whole recording transcribed


# ------------------------------------------------- the replay's transcripts
def test_prefix_transcripts_cover_every_fixture_and_end_with_the_whole_request():
    raw = json.loads((FIX / "prefixes.json").read_text(encoding="utf-8"))
    names = {p.stem for p in FIX.glob("*.wav")}
    assert names <= set(raw)
    for name in names:
        rows = raw[name]
        assert rows == sorted(rows, key=lambda r: r[0]) and rows[-1][1], name


def test_the_committed_continued_requests_never_look_whole_at_their_pause():
    # pause: "Search for Jeff, ... then press search."; trailing: "Scroll
    # down. ... A bit more.": what speech-to-text returned for the audio up to
    # each pause must keep the long wait, or the replay would cut them off.
    raw = json.loads((FIX / "prefixes.json").read_text(encoding="utf-8"))
    for name in ("pause", "trailing"):
        rows = raw[name]
        full = rows[-1][1]
        assert not any(complete_request(t) for _, t in rows if t and t != full), (name, rows)
