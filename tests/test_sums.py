"""Sums said out loud (sums.py): no model, nothing looked up."""

from fractions import Fraction

import pytest

from workforme.sums import parse


@pytest.mark.parametrize(
    "said, keys, says",
    [
        ("100 plus 100", "100+100=", "100 + 100 = 200"),
        ("100 plus 100.", "100+100=", "100 + 100 = 200"),
        ("Now calculate 100 plus 100.", "100+100=", "100 + 100 = 200"),
        ("100+100", "100+100=", "100 + 100 = 200"),
        ("What's 100 + 100?", "100+100=", "100 + 100 = 200"),
        ("one hundred plus one hundred", "100+100=", "100 + 100 = 200"),
        ("a hundred and five minus twenty-five", "105-25=", "105 − 25 = 80"),
        ("what is twenty five times four", "25*4=", "25 × 4 = 100"),
        ("5 x 3", "5*3=", "5 × 3 = 15"),
        ("100 - 40", "100-40=", "100 − 40 = 60"),
        ("ten divided by four", "10/4=", "10 ÷ 4 = 2.5"),
        ("10 divided by 3", "10/3=", "10 ÷ 3 = 3.333333333"),
        ("5 plus 3 times 2", "5+3*2=", "5 + 3 × 2 = 11"),
        ("1,250 times 2", "1250*2=", "1,250 × 2 = 2,500"),
        ("two point five plus 2.5", "2.5+2.5=", "2.5 + 2.5 = 5"),
        ("2 million plus one", "2000000+1=", "2,000,000 + 1 = 2,000,001"),
        ("20 percent of 150", "150*20/100=", "20% of 150 = 30"),
        ("what's 15% of 80", "80*15/100=", "15% of 80 = 12"),
        ("150 plus 20 percent", "150+150*20/100=", "150 + 20% = 180"),
        ("add 5 and 6", "5+6=", "5 + 6 = 11"),
        ("add one hundred and five and 6", "100+5+6=", "100 + 5 + 6 = 111"),
        ("subtract 5 from 20", "20-5=", "20 − 5 = 15"),
        ("multiply 7 by 6", "7*6=", "7 × 6 = 42"),
        ("divide 90 by 3 on the calculator", "90/3=", "90 ÷ 3 = 30"),
        ("$100 plus $50", "100+50=", "100 + 50 = 150"),
        ("what's 24/8", "24/8=", "24 ÷ 8 = 3"),
        ("50 minus 100", "50-100=", "50 − 100 = -50"),
    ],
)
def test_a_sum(said, keys, says):
    found = parse(said)
    assert found is not None and (found.keys, found.says) == (keys, says)


@pytest.mark.parametrize(
    "said, keys, says",
    [
        ("plus 50", "200+50=", "200 + 50 = 250"),
        ("and times two", "200*2=", "200 × 2 = 400"),
        ("Now minus 20.", "200-20=", "200 − 20 = 180"),
        ("divided by 4", "200/4=", "200 ÷ 4 = 50"),
        ("add 50", "200+50=", "200 + 50 = 250"),
        ("add fifty to that", "200+50=", "200 + 50 = 250"),
        ("divide that by 3", "200/3=", "200 ÷ 3 = 66.66666667"),
        ("double it", "200*2=", "200 × 2 = 400"),
        ("10 percent of that", "200*10/100=", "10% of 200 = 20"),
        ("that minus 1", "200-1=", "200 − 1 = 199"),
        ("7 plus 7", "7+7=", "7 + 7 = 14"),
    ],
)
def test_going_on_from_the_answer(said, keys, says):
    found = parse(said, Fraction(200))
    assert found is not None and (found.keys, found.says) == (keys, says)
    if found.shown.startswith("200") or " of 200" in found.shown:
        assert parse(said) is None, "with no answer before there is nothing to go on from"


def test_going_on_from_less_than_nothing():
    assert parse("plus 20", Fraction(-50)).keys == "0-50+20="


@pytest.mark.parametrize(
    "said",
    [
        "",
        "plus",
        "100",
        "one hundred",
        "24/7",
        "12-25",
        "2024-12-24",
        "10 divided by 0",
        "open calculator",
        "one plus size dress",
        "add milk and eggs to the list",
        "add two people to the call",
        "call me at 100 plus",
        "five six plus one",
        "the meeting is at 5 minus the break",
        "google plus 2",
        "what is the time",
        "2 times a day",
        "1 " * 300,
        "9" * 40 + " plus 1",
        "multiply 999999999999 by 999999999999",
    ],
)
def test_everything_else_is_no_sum(said):
    assert parse(said) is None
    assert parse(said, None) is None
