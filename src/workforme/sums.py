"""Sums said out loud: "100 plus 100", "what's twenty five times four",
"20 percent of 150", and then "plus 50" about the answer before.

parse(text, last) gives the sum, or None when the words are anything else: a
word it does not know means it is no sum, and a model reads the sentence.
Exact arithmetic, no eval, no model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction

_UNITS = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen".split()
    )
}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_SCALES = {"thousand": 10**3, "million": 10**6, "billion": 10**9}
MAX_TERMS = 12
MAX_VALUE = 10**15
DIGITS = 10  # shown of an answer that does not end (10 / 3)

_LEAD = re.compile(
    r"^(?:(?:what is|what's|whats|what are|how much is|how much are|how much would|calculate|compute|work out|"
    r"figure out|solve|do|find|give me|tell me|type|enter|put in|the sum of|the answer to|now|and|then|so|ok|okay|"
    r"please)\s+)+"
)
_TAIL = re.compile(
    r"\s*(?:=|\?|\bequals?\b|\bis what\b|\bmake\b|\bmakes\b|\bplease\b|\bfor me\b|\bthere\b|"
    r"\b(?:in|on|with|using)\s+(?:the\s+|my\s+|a\s+)?calculator\b)\s*$"
)
_MONEY = re.compile(r"[$€£]|\b(?:dollars?|dirhams?|euros?|aed|usd|bucks)\b")
_OPS = (
    (re.compile(r"multiplied by|multiply by|times|[×*]|(?<![a-z])x(?![a-z])"), " * "),
    (re.compile(r"divided by|divide by|÷"), " / "),
    (re.compile(r"\bplus\b"), " + "),
    (re.compile(r"\b(?:minus|take away)\b|[−–]"), " - "),
    (re.compile(r"\bper\s?cent\b"), "%"),
)
_THAT = r"(?:that|it|this|the (?:answer|result|total))"
_SIGN = {"+": "+", "-": "−", "*": "×", "/": "÷"}


@dataclass(frozen=True)
class Sum:
    keys: str  # what a calculator is given: "100+100="
    shown: str  # "100 + 100"
    value: Fraction

    @property
    def answer(self) -> str:
        return number(self.value, grouped=True)

    @property
    def says(self) -> str:
        return f"{self.shown} = {self.answer}"


def number(v: Fraction, grouped: bool = False) -> str:
    """A plain decimal, rounded when it has no end."""
    if v.denominator == 1:
        return f"{v.numerator:,}" if grouped else str(v.numerator)
    whole = len(str(abs(int(v))))
    text = f"{round(v, max(1, DIGITS - whole)):.{max(1, DIGITS - whole)}f}".rstrip("0").rstrip(".")
    left, _, right = text.partition(".")
    if grouped:
        left = ("-" if left.startswith("-") else "") + f"{abs(int(left)):,}"
    return left + ("." + right if right else "")


def _spoken(words: list[str]) -> Fraction | None:
    """["one", "hundred", "and", "five"] -> 105; None when it is no number."""
    if not words:
        return None
    if len(words) == 1 and re.fullmatch(r"\d{1,15}(?:\.\d{1,10})?|\.\d{1,10}", words[0]):
        return Fraction(words[0])
    whole, _, rest = " ".join(words).partition("point")
    left, right = whole.split(), rest.split()
    if "point" in words:
        # "two point five", "2 point 5"
        digits = "".join(str(_UNITS[w]) if w in _UNITS else w for w in right)
        if not right or not digits.isdecimal() or any(_UNITS.get(w, 0) > 9 for w in right):
            return None
        base = _spoken(left) if left else Fraction(0)
        return None if base is None else base + Fraction(int(digits), 10 ** len(digits))
    total = part = 0
    last = None  # what came before: no "five six", no "twenty thirty"
    for i, w in enumerate(left):
        if w == "and":
            if last not in ("hundred", "scale") or i == len(left) - 1:
                return None
            continue
        if w in ("a", "an") and i == 0 and len(left) > 1 and (left[1] == "hundred" or left[1] in _SCALES):
            part, last = 1, "unit"
        elif w in _UNITS and last in (None, "hundred", "scale") or w in _UNITS and last == "ten" and 0 < _UNITS[w] < 10:
            part, last = part + _UNITS[w], "unit"
        elif w in _TENS and last in (None, "hundred", "scale"):
            part, last = part + _TENS[w], "ten"
        elif w == "hundred" and last == "unit" and 0 < part < 100:
            part, last = part * 100, "hundred"
        elif w in _SCALES and part:
            total, part, last = total + part * _SCALES[w], 0, "scale"
        elif re.fullmatch(r"\d{1,15}(?:\.\d{1,10})?", w) and last is None:
            if len(left) == 1:
                return Fraction(w)
            part, last = Fraction(w), "unit"  # "5 hundred", "2.5 million"
        else:
            return None
    return Fraction(total + part)


def _number(text: str) -> Fraction | None:
    return _spoken(text.replace("-", " ").split())


def _clean(text: str) -> str:
    s = " ".join(text.lower().replace("’", "'").split()).strip(" .!,?")
    s = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", s)
    while (t := _TAIL.sub("", _LEAD.sub("", s)).strip(" .!,?")) != s:
        s = t
    return " ".join(_MONEY.sub(" ", s).split())


def _turned(s: str, last: Fraction | None) -> str | None:
    """Words that put the operator first: "add 5 and 6", "divide that by 2"."""
    for rx, form in (
        (rf"add (.+) to {_THAT}", "that + {0}"),
        (r"add (.+) to (.+)", "{1} + {0}"),
        (rf"(?:subtract|take|take away) (.+) from {_THAT}", "that - {0}"),
        (r"(?:subtract|take|take away) (.+) from (.+)", "{1} - {0}"),
        (r"(?:multiply|times) (.+) (?:by|and) (.+)", "{0} * {1}"),
        (r"divide (.+) by (.+)", "{0} / {1}"),
        (rf"double {_THAT}", "that * 2"),
        (rf"halve {_THAT}", "that / 2"),
        (r"subtract (.+)", "that - {0}"),
    ):
        if m := re.fullmatch(rx, s):
            return form.format(*m.groups())
    if m := re.fullmatch(r"add (.+)", s):
        rest = m[1]
        if _number(rest) is not None and last is not None:
            return f"that + {rest}"
        # "add 5 and 6", "add 5, 6 and 7": each "and" that joins two numbers.
        parts = re.split(r",\s*(?:and\s+)?|\s+and\s+|\s+\+\s+", rest)
        if len(parts) > 1 and all(_number(p) is not None for p in parts):
            return " + ".join(parts)
        return None
    return s


def parse(text: str, last: Fraction | None = None) -> Sum | None:
    """The sum in `text`. `last` is the answer they may go on from."""
    if not isinstance(text, str) or len(text) > 200:
        return None
    asked = " ".join(text.lower().replace("’", "'").split())
    s = _clean(text)
    if not s:
        return None
    turned = _turned(s, last)
    if turned is None:
        return None
    # "24/7", "12-25": how people write other things. Asked for, it is a sum.
    plain = turned == s and not _LEAD.match(asked) and not re.search(r"=|\bequals?\b", asked)
    if plain and re.fullmatch(r"[\d.]+(?:[-/][\d.]+)+", s):
        return None
    s = turned
    if re.search(r"\d\s*over\s*\d", s):
        if plain:
            return None
        s = re.sub(r"\bover\b", " / ", s)
    for rx, op in _OPS:
        s = rx.sub(op, s)
    s = re.sub(r"\s*%", "%", " ".join(s.split()))
    s = re.sub(rf"^{_THAT}(?=\s+[-+*/])", "that", s)
    if re.match(r"[-+*/]\s", s):  # "plus 50": from the answer before
        s = "that " + s
    if m := re.fullmatch(r"(.+)% of (.+)", s):
        return _percent_of(_number(m[1]), last if re.fullmatch(_THAT, m[2]) else _number(m[2]))
    # A hyphen joins number words ("twenty-five"); between spaces or digits it takes away.
    parts = re.split(r"\s([-+*/])\s|(?<=[\d%])\s?([-+*/])\s?(?=[\d.])", s)
    terms = [p for p in parts if p is not None]
    if len(terms) < 3 or len(terms) % 2 == 0 or len(terms) > 2 * MAX_TERMS - 1:
        return None
    values: list[Fraction] = []
    for i, t in enumerate(terms[::2]):
        t = t.strip()
        if t == "that":
            v = last if i == 0 else None
        elif t.endswith("%"):
            # "150 plus 20 percent" is a fifth more of the 150.
            p = _number(t[:-1])
            if p is None or len(terms) != 3 or i != 1 or terms[1] not in "+-":
                return None
            return _percent_more(values[0], terms[1], p)
        else:
            v = _number(t)
        if v is None:
            return None
        values.append(v)
    ops = terms[1::2]
    value = _worked_out(values, ops)
    if value is None:
        return None
    keys = _typed(values[0]) + "".join(o + number(v) for o, v in zip(ops, values[1:])) + "="
    shown = number(values[0], True) + "".join(f" {_SIGN[o]} {number(v, True)}" for o, v in zip(ops, values[1:]))
    return Sum(keys, shown, value)


def _typed(first: Fraction) -> str:
    return number(first) if first >= 0 else f"0{number(first)}"  # 0-50: a calculator has no key for -50


def _worked_out(values: list[Fraction], ops: list[str]) -> Fraction | None:
    """Times and divide before plus and minus, as Calculator does it."""
    sums, sign, product = Fraction(0), 1, values[0]
    for op, v in zip(ops, values[1:]):
        if op == "*":
            product *= v
        elif op == "/":
            if not v:
                return None
            product /= v
        else:
            sums, sign, product = sums + sign * product, 1 if op == "+" else -1, v
    value = sums + sign * product
    return value if abs(value) < MAX_VALUE else None


def _percent_of(p: Fraction | None, whole: Fraction | None) -> Sum | None:
    if p is None or whole is None:
        return None
    value = whole * p / 100
    keys = f"{_typed(whole)}*{number(p)}/100="
    return Sum(keys, f"{number(p, True)}% of {number(whole, True)}", value) if abs(value) < MAX_VALUE else None


def _percent_more(whole: Fraction, op: str, p: Fraction) -> Sum | None:
    value = whole + (1 if op == "+" else -1) * whole * p / 100
    w = _typed(whole)
    keys = f"{w}{op}{number(whole)}*{number(p)}/100=" if whole >= 0 else ""
    shown = f"{number(whole, True)} {_SIGN[op]} {number(p, True)}%"
    return Sum(keys, shown, value) if keys and abs(value) < MAX_VALUE else None
