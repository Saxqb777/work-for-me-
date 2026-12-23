"""What a thing said means before any model reads it (audio/utterance.py,
audio/endpoint.py open_ended)."""

import pytest

from workforme.audio.endpoint import open_ended
from workforme.audio.utterance import is_filler, is_request, is_sleep, is_stop, is_wait, yes_or_no


@pytest.mark.parametrize(
    "text", ["Go to sleep.", "Okay, go to sleep", "go to sleep please", "Stop listening.", "Work for me, go to sleep",
             "Good night.", "Turn yourself off.", "va dormir", "¡Duérmete!", "おやすみ", "잘 자", "去睡觉"],
)  # fmt: skip
def test_go_to_sleep_turns_it_off(text):
    assert is_sleep(text)


@pytest.mark.parametrize(
    "text", ["Put the Mac to sleep", "Set a sleep timer", "Turn off the lights", "Stop", "Sleep well Bob"]
)
def test_a_request_about_sleep_is_not_the_switch(text):
    assert not is_sleep(text)


@pytest.mark.parametrize(
    "text",
    ["Yes.", "Yeah", "yes please", "Yep, go ahead.", "Okay", "Sure, do it", "Yes, send it.", "Go ahead and send it",
     "Oui", "Sí", "ja", "да", "हाँ", "是的", "はい", "네", "نعم"],
)  # fmt: skip
def test_a_plain_yes(text):
    assert yes_or_no(text) == (True, "")


@pytest.mark.parametrize(
    "text, rest",
    [
        ("No.", ""),
        ("Nope", ""),
        ("No, don't do that", ""),
        ("Don't send it", ""),
        ("No, open Slack instead", "open Slack instead"),
        ("No. Send it to José.", "Send it to José"),
        ("nein", ""),
        ("いいえ", ""),
        ("아니요", ""),
        ("لا", ""),
    ],
)
def test_a_no_and_what_follows_it(text, rest):
    assert yes_or_no(text) == (False, rest)


@pytest.mark.parametrize(
    "text",
    ["Yes I told him that yesterday", "yesterday was fun", "Now open Slack", "Notes", "no problem", "Okay so open Slack",
     "What is it asking?", "", "[coughing]", "sure is hot today"],
)  # fmt: skip
def test_anything_else_is_no_answer(text):
    assert yes_or_no(text) is None


@pytest.mark.parametrize(
    "text", ["um", "Uh, okay.", "Yeah.", "Thank you.", "Thanks for watching!", "Mm-hmm.", "you", "Oh wow.", "(laughs)"]
)
def test_sounds_and_small_talk_ask_for_nothing(text):
    assert is_filler(text)


@pytest.mark.parametrize("text", ["Open Teams", "Yes open it", "Thank Bob for the file", "next tab", "Hey Bob"])
def test_words_with_something_in_them_are_not_filler(text):
    assert not is_filler(text)


@pytest.mark.parametrize(
    "text",
    ["Open Teams.", "Hey, can you open Teams?", "Can you please find the invoice from Bob",
     "I want you to open Claude and paste this", "And then close the window", "Okay now scroll down",
     "Work for me, what's on my screen?", "Bro download this file", "Let's make a new note"],
)  # fmt: skip
def test_clear_requests_start_at_once(text):
    assert is_request(text)


@pytest.mark.parametrize(
    "text",
    ["Dinner at eight then", "What does this say?", "He said he would open it", "open", "I was thinking about lunch"],
)
def test_the_rest_is_put_to_the_checker(text):
    assert not is_request(text)


@pytest.mark.parametrize(
    "text", ["Open Teams and", "Open Teams, and.", "Send it to", "Open Teams,", "Go to the...", "find my"]
)
def test_half_a_sentence_waits_for_the_rest(text):
    assert open_ended(text)


@pytest.mark.parametrize(
    "text", ["Open Teams.", "Turn it on", "Log in", "Do that", "Zoom in", "And", "Download this", "Look for this"]
)
def test_a_finished_request_does_not_wait(text):
    assert not open_ended(text)


def test_wait_is_not_stop():
    assert is_wait("Wait!") and is_wait("hold on") and not is_stop("wait")
    assert not is_wait("wait for the download")
