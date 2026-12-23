"""Every risk word the checker knows has a kind in safety/trust.py, so a step
in the user's own job asks about what it does, not about "something"."""

import re

import pytest

from workforme.decide import local
from workforme.safety import trust
from workforme.safety.trust import DELETE, OTHER, PAY, SECRET, SEND, SIGN_IN, word_kinds

ENGLISH = """
send sends sending submit submits submitting reply replying forward forwards forwarding publish publishes
publishing post posting tweet tweets tweeting delete deletes deleting deletion deletions remove removes removing
removal erase erases erasing erasure trash trashes trashing permanently uninstall uninstalls uninstalling
buy buys buying purchase purchases purchasing pay pays paying payment payments checkout transfer transfers
transferring wire wires password passcode passcodes passphrase credential credentials unsubscribe
unsubscribes unsubscribing login logins resend resends resending
""".split() + [
    "empty the trash", "rm -rf", "drop table", "place an order", "placing your order", "order now", "api key",
    "secret keys", "private key", "sign in", "signs in", "log in", "logging in", "cancel my subscription",
    "cancelling the order", "cancels your membership",
]  # fmt: skip


def spelled(pattern: str) -> list[str]:
    """The words of a list in local.py, without its few regex pieces."""
    words = re.sub(r"\(\?:la \)\?", "la ", pattern)
    words = re.sub(r"\(\?!.*?\)", "", words)
    return [w for w in re.sub(r"\\b|[()]", "", words).split("|") if w]


@pytest.mark.parametrize("word", ENGLISH)
def test_english_risk_words_have_a_kind(word):
    assert local.risky(word)
    kinds = word_kinds(word)
    assert kinds and OTHER not in kinds


def test_risk_words_of_the_other_languages_have_a_kind():
    words = spelled(local.RISKY_I18N.pattern) + spelled(local.RISKY_I18N_PLAIN.pattern)
    assert len(words) > 250
    # "Passwords" alone is an app and a heading; a field or a button says more.
    lost = [w for w in words if not local.risky(w) or not word_kinds(w) or OTHER in word_kinds(w)]
    assert lost == []


@pytest.mark.parametrize(
    "name, kind",
    [("Send", SEND), ("Delete “Report 12”?", DELETE), ("Place order", PAY), ("Password", SECRET), ("Sign in", SIGN_IN),
     ("Empty Trash", DELETE), ("Format disk", DELETE), ("Löschen", DELETE), ("Отправить", SEND), ("支払う", PAY)],
)  # fmt: skip
def test_what_a_name_does(name, kind):
    assert kind in word_kinds(name)


@pytest.mark.parametrize(
    "name",
    ["Format", "12 posts", "Sent", "Skip forward 15 seconds", "Payment methods", "Remove filter", "Delete row",
     "Send to back", "Password settings", "Save", "Next", "Download", "New chat", "Bold"],
)  # fmt: skip
def test_ordinary_controls_do_nothing_risky(name):
    assert word_kinds(name) == frozenset()


def test_every_kind_can_be_said_and_asked():
    kinds = {v for k, v in vars(trust).items() if k.isupper() and k[0] != "_" and isinstance(v, str)}
    assert kinds == set(trust.SAYS) | {trust.SHORTCUT, trust.AGENT, trust.SYSTEM}
    assert kinds == set(trust._ASKS) | {trust.FLAGGED, trust.OTHER, trust.UNKNOWN}
    assert {*trust.BY_WORDS, *trust.EACH_TIME} <= kinds
