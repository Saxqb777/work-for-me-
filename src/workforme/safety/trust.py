"""What the user asked for, and what one step would do.

The safety gate uses this for a job the user gave in their own words (typed,
spoken, scheduled or sent from their phone). Such a job runs without asking,
except for a step that does one of these:

- pays, deletes something, or enters a password: asks once per job;
- sends, signs in, closes, joins, unsubscribes or runs a command: asks once,
  and not at all when the user's own words asked for it ("send it", "close
  that tab", "tell Bob I'm late").

`wants()` reads the user's words; `Lands` reads what the step lands on. The two
never mix: a word in the job says what the user allows, it never makes an
ordinary click risky, and text on the screen never allows anything.

Jobs that are not the user's own words (an MCP client, a task a model added)
do not come here: the gate stays strict for them (gate.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from ..commands import element_dialog, element_name, element_names, element_role
from ..decide.local import _LOOKALIKES, BACKS_OUT, normalize, risky, strip_marks
from ..instant import is_browser

SEND, REPLY, DELETE, PAY = "send", "reply", "delete", "pay"
SECRET, SIGN_IN, LEAVE = "secret", "sign_in", "leave"
CLOSE, RUN, JOIN = "close", "run", "join"
SHORTCUT, AGENT, SYSTEM = "shortcut", "agent", "system"
# A checker that sees the screen called the step risky; a risk word no kind
# knows; Return with nothing known about where it goes.
FLAGGED, OTHER, UNKNOWN = "flagged", "other", "unknown"

# What the user's words can allow without a question. The rest asks once.
BY_WORDS = frozenset({SEND, REPLY, SIGN_IN, LEAVE, CLOSE, RUN, JOIN, SHORTCUT})
# A yes to one of these is for that step only.
EACH_TIME = frozenset({SHORTCUT, AGENT, SYSTEM, OTHER, UNKNOWN})

SAYS = {
    SEND: "sends something",
    REPLY: "starts a reply",
    DELETE: "deletes something",
    PAY: "pays or buys",
    SECRET: "uses a password or card",
    SIGN_IN: "signs in",
    LEAVE: "unsubscribes or leaves",
    CLOSE: "closes something",
    RUN: "runs a command",
    JOIN: "joins a call",
    FLAGGED: "may not be undone",
    OTHER: "may not be undone",
    UNKNOWN: "the focused element is unknown",
}

# ------------------------------------------------------------- words by kind
# decide/local.py RISKY and its other-language lists, sorted by what the word
# does. tests/test_trust_words.py checks that every word there has a kind.
_LATIN = {
    SEND: (
        r"send(?:s|ing)?|submit(?:s|ting)?|publish(?:es|ing)?|post(?:ing)?|tweet(?:s|ing)?|resend(?:s|ing)?|"
        r"envía|enviar|envia|manda|mandar|publica|publicar|enviando|envío|envíos|"
        r"envoie|envoyer|publie|publier|soumettre|envoyez|envoyant|envoi|publiez|soumettez|"
        r"sende|senden|schick|schicke|schicken|veröffentliche|veröffentlichen|absenden|abschicken|einreichen|"
        r"sendet|versenden|versende|verschicken|envie|publique|envio|"
        r"отправь|отправить|опубликуй|опубликовать|отправка|отправки|отправляю|отправлять|отправляет|отправьте"
    ),
    REPLY: r"repl(?:y|ying)|forward(?:s|ing)?",
    DELETE: (
        r"delet(?:e|es|ing|ions?)|remov(?:e|es|ing|al)|eras(?:e|es|ing|ure)|trash(?:es|ing)?|permanently|"
        r"uninstall(?:s|ing)?|rm\s+-rf|drop\s+table|format|"
        r"cancel(?:s|ing|ling)?\s+(?:my\s+|the\s+|your\s+)?(?:subscriptions?|membership|plan|account|order)|"
        r"borra|borrar|elimina|eliminar|suprimir|eliminando|eliminación|borrando|suprime|suprimiendo|"
        r"supprime|supprimer|efface|effacer|retirer|supprimez|supprimant|suppression|effacez|"
        r"lösche|löschen|entfernen|löscht|löschung|entferne|"
        r"apague|apagar|exclua|excluir|excluindo|exclusão|apagando|remover|removendo|"
        r"удали|удалить|удаление|стереть|удаления|удаляю|удалять|удаляет|удалите"
    ),
    PAY: (
        r"buy(?:s|ing)?|purchas(?:e|es|ing)|pay(?:s|ing)?|payments?|checkout|"
        r"plac(?:e|es|ing)\s+(?:an?\s+|the\s+|your\s+)?orders?|order\s+now|transfer(?:s|ring)?|wires?|"
        r"compra|comprar|paga|pagar|transfiere|transferir|pago|realizar pedido|pagando|pagos|comprando|"
        r"achète|acheter|paie|paye|payer|transfère|transférer|virement|paiement|commander|valider la commande|"
        r"payez|payant|paiements|achetez|achat|"
        r"kaufe|kaufen|bezahle|bezahlen|zahle|zahlen|überweise|überweisen|zahlung|bestellen|"
        r"zahlungspflichtig bestellen|kauft|kauf|bezahlung|zahlungen|"
        r"compre|pague|transfira|pagamento|finalizar compra|pagamentos|"
        r"купи|купить|оплати|оплатить|переведи|перевести|оплата|заказать|оформить заказ|оплаты|оплачиваю|"
        r"оплатите|покупка|покупки|купите"
    ),
    SECRET: (
        r"passwords?|passcodes?|passphrases?|credentials?|(?:api|secret|private)\s+keys?|contraseña|contraseñas|"
        r"mot de passe|mots de passe|passwort|kennwort|passwörter|kennwörter|senha|senhas|"
        r"пароль|пароли|пароля|паролем"
    ),
    SIGN_IN: (
        r"sign(?:s|ing)?[\s-]*in|log(?:s|ging)?[\s-]*in|logins?|iniciar sesión|se connecter|connexion|"
        r"connectez-vous|anmelden|einloggen|anmeldung|войти|вход|войдите"
    ),
    LEAVE: (
        r"unsubscrib(?:e|es|ing)|darse de baja|darme de baja|cancelar (?:la )?suscripción|se désabonner|"
        r"désabonner|se désinscrire|désinscrire|désabonnez-vous|abbestellen|cancelar inscrição|"
        r"отписаться|отпишитесь|отписка"
    ),
}
_PLAIN = {
    SEND: (
        "أرسل|ارسل|انشر|إرسال|ارسال|نشر|يرسل|ترسل|भेज|सबमिट|जमा करें|发送|发布|提交|發送|送信|送って|投稿|提出|"
        "보내|전송|게시|제출|보냈|보낼|송신"
    ),
    DELETE: (
        "احذف|امسح|حذف|إزالة|ازالة|हटा|मिटा|डिलीट|删除|移除|清空回收站|清空废纸篓|刪除|削除|消去|삭제|지우기|제거|탈퇴"
    ),
    PAY: (
        "اشتر|ادفع|دفع|شراء|حوالة|تحويل الأموال|تحويل الاموال|تحويل المبلغ|تحويل مالي|खरीद|भुगतान|ऑर्डर करें|"
        "购买|付款|支付|转账|下单|購買|轉帳|購入|支払|送金|注文する|注文を確定|注文確定|구매|결제|송금|주문하|주문 확정|구입"
    ),
    SECRET: "كلمة المرور|كلمات المرور|كلمة السر|पासवर्ड|密码|密碼|パスワード|비밀번호|암호(?!화)",
    SIGN_IN: "تسجيل الدخول|लॉग इन|लॉगिन|साइन इन|登录|登入|ログイン|サインイン|로그인",
    LEAVE: (
        "إلغاء الاشتراك|الغاء الاشتراك|सदस्यता रद्द|अनसब्सक्राइब|退订|取消订阅|取消訂閱|配信停止|購読解除|登録解除|"
        "구독 취소|구독취소|수신 거부|수신거부"
    ),
}
_KIND_WORD = {k: re.compile(rf"\b(?:{w})\b", re.I) for k, w in _LATIN.items()}
_KIND_PLAIN = {k: re.compile(w) for k, w in _PLAIN.items()}

# Names on ordinary controls that only look like one of those words: the
# Format menu every Mac app has, "12 posts", the Sent and Trash folders'
# headings, a browser's Forward button, a page about payment methods.
_HARMLESS = re.compile(
    r"\bformat\b(?!\s+(?:the\s+|this\s+|your\s+)?(?:disk|drive|volume|usb|sd|card|partition))|"
    r"\bposts\b|\breplies\b|\bsubmissions?\b|\bsent\b|"
    r"\b(?:go|skip|step|seek|fast|jump)[\s-]*forward\b|\bforward\s+\d+|"
    r"\bpayments?\s+(?:methods?|history|settings|options|details)\b|"
    r"\bpasswords?\s+(?:settings|manager|options)\b|^\s*passwords\s*$|"
    r"\b(?:remove|delete)\s+(?:the\s+|this\s+)?(?:filters?|formatting|background|link|highlight|"
    r"rows?|columns?|cells?|table|slide|bullets?|spacing)\b|"
    r"\bsend\s+(?:to\s+back|backwards?|behind)\b",
    re.I,
)


def word_kinds(text: str) -> frozenset[str]:
    """What the words in `text` do, read the ways `risky` reads them (marks
    stripped, lookalike letters as Latin). A risk word no kind knows is
    OTHER, which always asks."""
    n = _HARMLESS.sub(" ", normalize(text).replace("_", " "))
    out = set()
    for t in (n, strip_marks(n)):
        for r in (t, t.translate(_LOOKALIKES)):
            out |= {k for k, rx in _KIND_WORD.items() if rx.search(r)}
            out |= {k for k, rx in _KIND_PLAIN.items() if rx.search(r)}
    if not out and risky(n):
        out.add(OTHER)
    return frozenset(out)


# --------------------------------------------------------- the user's words
@dataclass(frozen=True)
class Wants:
    """What the user's own words asked for."""

    words: str = ""  # normalized, for a Shortcut's name
    may: frozenset[str] = frozenset()  # runs without a question
    about: frozenset[str] = frozenset()  # the job pays, deletes or uses a password: a press
    # on something with no name asks once

    def names(self, name: str) -> bool:
        """The user said this name as whole words, and it reads as a name:
        two words or more, or next to the word "shortcut"."""
        n = " ".join(re.findall(r"\w+", normalize(name)))
        if len(n) < 3 or not re.search(rf"\b{re.escape(n)}\b", self.words):
            return False
        return " " in n or "shortcut" in self.words


# Where a message's own words end: "tell Bob I paid him, then open Notes".
_NEXT = (
    r"(?=(?:[.;!?](?:\s|$)|\n|,?\s*\b(?:and\s+)?(?:then|after\s+that|afterwards|finally)\b|"
    r",?\s+and\s+(?:send|submit|post|share|press|hit|click|open|close|quit|save|forward|give|delete|buy|pay)\b)|$)"
)
# The words of a message, a note or a search are not instructions: "tell
# Claude to delete the intro" deletes nothing on this Mac.
_QUOTED = re.compile(r"[\"“”«][^\"“”»]*[\"“”»]")
_SAID = re.compile(
    r"\b((?:tell|ask|remind|warn|let)\s+(?!me\b|us\b)[^,.;\n]{1,40}?\s+)"
    r"(?:to|that|know|if|whether|about|how|what|when|why|where|i|i['’]?m|i['’]?ll|we|we['’]?re|he|she|it|they)\b"
    rf".*?{_NEXT}|"
    rf"\b((?:saying|that\s+says|which\s+says|say|type|write\s+down|titled|called|named|note\s+that))\s+.*?{_NEXT}",
    re.I | re.S,
)
_SEARCHED = re.compile(
    r"\b(search(?:\s+(?:for|up))?|google|look\s+up|find\s+out|how\s+to)\s+.*?"
    r"(?=\s+(?:and|then)\s|[,.;!?](?:\s|$)|\n|$)",
    re.I | re.S,
)

_NOT = re.compile(
    r"(?:\bdon['’]?t|\bdo\s+not|\bnever|\bwithout|\bnot|\bno\s+need\s+to|\bavoid|\bbefore(?:\s+you)?|"
    r"\binstead\s+of|\bdoesn['’]?t|\bshouldn['’]?t|\bwon['’]?t)\s+(?:\w+\s+){0,2}$",
    re.I,
)
_CHECK_FIRST = re.compile(
    r"\b(?:ask|check\s+with|confirm\s+with|show|run\s+it\s+(?:by|past))\s+me\b(?=[^.;\n]{0,20}\b(?:first|before)\b)|"
    r"\b(?:check|confirm)\s+with\s+me\b|\bwait\s+for\s+(?:me|my)\b|"
    r"\blet\s+me\s+(?:check|see|look|review|read|approve)\b|\bmy\s+(?:ok|okay|approval|go[\s-]ahead)\b",
    re.I,
)
# The word before makes it a thing, not an instruction: "my last post".
_THING = re.compile(
    r"\b(?:the|my|a|an|this|that|last|latest|blog|first|new|each|every|his|her|their|your|go|skip|fast|step|of|"
    r"unread|from|which|what)\s+$",
    re.I,
)
_START = r"(?:^|[,.;:\n]\s*|\b(?:and|then|to|please|also|just|you|now|go|me|or)\s+)"

_SEND_WORDS = re.compile(
    r"\b(?:send(?:ing)?|resend|submit(?:ting)?|publish(?:ing)?|post(?:ing)?|tweet|dm|forward(?:ing)?)\b", re.I
)
_PRESS_SEND = re.compile(r"\b(?:click|press|hit|tap|push)\s+(?:on\s+)?(?:the\s+)?[\"“']?(?:send|submit|post)\b", re.I)
# Reaching someone is sending: "tell Bob", "give it to this chat".
_REACH = re.compile(
    r"\b(?:tell|ask|remind|warn)\s+(?!me\b|us\b|you\b)\w+|\blet\s+(?!me\b|us\b)(?:\w+\s+){1,3}know\b|"
    rf"{_START}(?:text|message|email|e-mail|mail|ping)\s+"
    r"(?!me\b|us\b|app\b|and\b|then\b|from\b|in\b|or\b|inbox\b|about\b|to\s+(?:me|myself)\b)\w+|"
    r"\b(?:give|hand|pass|share)\b[^.;\n]{1,80}?\b(?:to|with)\s+(?!me\b)\w+|"
    r"\b(?:put|drop|paste|upload|add)\b[^.;\n]{1,80}?\b(?:to|in|into)\s+(?:\w+\s+){1,3}(?:chat|conversation|channel|thread)\b|"
    rf"{_START}(?:reply|respond|answer|comment)\b",
    re.I,
)
_SAY_TO = re.compile(r"\bsay\b[^.;\n]{1,60}?\bto\s+(?!me\b)\w+", re.I)
_WRITES = re.compile(
    r"\b(?:repl(?:y|ies|ying)|respond|answer|comment|forward(?:ing)?|draft|compose|write|message|e-?mail|tell)\b", re.I
)
_DRAFT = re.compile(r"\bdrafts?\b", re.I)
_SIGN_IN = re.compile(r"\b(?:sign(?:ing)?[\s-]*in(?:to)?|log(?:ging)?[\s-]*in(?:to)?|login)\b", re.I)
_LEAVE = re.compile(r"\b(?:unsubscrib(?:e|ing)|opt\s+out|leave\s+(?:the|this|that)\s+(?:group|channel|list))\b", re.I)
_CLOSE = re.compile(
    r"\b(?:clos(?:e|ing)(?!\s+(?:to|by)\b)|quit(?:ting)?|exit|shut|"
    r"cierra|cerrar|ferme|fermer|schließ\w*|feche|fechar|закрой|закрыть)\b|"
    r"أغلق|اغلق|बंद कर|关闭|關閉|閉じ|닫아|닫기",
    re.I,
)
_RUN = re.compile(
    r"\b(?:run|execute|terminal|shell|command\s+line|commands?|scripts?|compile|git|npm|pip|brew|docker|ssh)\b", re.I
)
_JOIN = re.compile(r"\b(?:join|hop\s+on|jump\s+on|get\s+me\s+(?:in|on)(?:to)?)\b", re.I)

_DELETE = re.compile(
    r"\b(?:delet(?:e|ing)|remov(?:e|ing)|eras(?:e|ing)|trash|wipe|uninstall(?:ing)?|get\s+rid\s+of|"
    r"empty\s+(?:the\s+|my\s+)?(?:trash|bin)|(?:put|throw|move)\b[^.;\n]{1,40}\b(?:trash|bin)|"
    r"cancel\s+(?:my|the|this)\s+(?:\w+\s+){0,2}(?:subscription|membership|plan|account|order|booking|reservation))\b",
    re.I,
)
# Editing a document is not deleting a file.
_EDIT_OBJECT = re.compile(
    r"\b(?:lines?|paragraphs?|sentences?|words?|text|titles?|headings?|rows?|columns?|cells?|slides?|background|"
    r"formatting|spaces?|commas?|bullets?|links?|filters?|tags?|intro|section|page\s+breaks?|"
    r"from\s+(?:the|my|this|that)\s+(?:\w+\s+)?(?:doc|document|sheet|list|note|text|draft|slide|cart|paper|email))\b",
    re.I,
)
_PAY = re.compile(
    r"\b(?:buy(?:ing)?|purchas(?:e|ing)|pay(?:ing)?|check\s*out|plac(?:e|ing)\s+(?:an?\s+|the\s+|my\s+)?order|"
    r"donate|top\s+up|renew)\b|"
    rf"{_START}(?:order|book|reserve|rent)\s+(?:me\s+|us\s+)?(?:an?|the|some|this|that|two|three|\d+)\b|"
    r"\b(?:transfer|wire)\b[^.;\n]{0,40}(?:[$€£₹]|\d|\bmoney\b|\bfunds\b)",
    re.I,
)
_SEND_MONEY = re.compile(
    r"\bsend(?:ing)?\b[^.;\n]{0,30}?(?:[$€£₹]\s?\d|\b\d[\d,.]*\s?(?:dollars?|euros?|pounds?|bucks|aed|usd|eur|gbp|"
    r"rupees?|dirhams?|riyals?)\b|\bmoney\b|\bpayment\b)",
    re.I,
)
_SECRET = re.compile(
    r"\b(?:enter|type|use|fill|put|change|reset|set|paste|give)\b[^.;\n]{0,40}"
    r"\b(?:passwords?|passcode|pin|credit\s+card|card\s+(?:number|details))\b",
    re.I,
)
_NOT_ABROAD = re.compile(
    r"\b(?:no|nicht|nie|kein\w*|ne|n['’]\w+|pas|não|nao|sin|ohne|sans|sem|не|без)\b|"
    r"لا\s|بدون|मत|नहीं|बिना|不要|别|別|勿|しない|せずに|하지\s?마|지\s?말",
    re.I,
)


def _asks(rx: re.Pattern, text: str, *, things: bool = False) -> tuple[bool, bool]:
    """(asked for, told not to): any match, and any match the words before it
    turn around ("don't send it"). `things`: a match can also be a noun."""
    yes = no = False
    for m in rx.finditer(text):
        before = text[max(0, m.start() - 40) : m.start()]
        if _NOT.search(before):
            no = True
        elif not (things and _THING.search(before)):
            yes = True
    return yes, no


def instruction(text: str) -> str:
    """The user's words without what is only being said, written or searched
    for: "tell Claude to delete the intro, then close Teams" keeps "tell
    Claude" and "then close Teams"."""
    out = _QUOTED.sub(" ", text)
    out = _SAID.sub(lambda m: f"{m.group(1) or m.group(2)} ", out)
    return _SEARCHED.sub(lambda m: f"{m.group(1)} ", out)


def wants(text: str) -> Wants:
    """Read the user's own words. Only ever a user's words: never a page, a
    file, or a task a model wrote."""
    say = text.replace("’", "'")
    todo = instruction(say)
    may: set[str] = set()
    sends, not_send = _asks(_SEND_WORDS, todo, things=True)
    sends = sends or _asks(_PRESS_SEND, todo)[0]
    reaches, not_reach = _asks(_REACH, todo)
    reaches = reaches or _asks(_SAY_TO, say)[0]
    if (sends or (reaches and not _DRAFT.search(todo))) and not (not_send or not_reach):
        may.add(SEND)
    if _WRITES.search(todo) or sends:
        may.add(REPLY)
    for kind, rx in ((SIGN_IN, _SIGN_IN), (LEAVE, _LEAVE), (CLOSE, _CLOSE), (RUN, _RUN), (JOIN, _JOIN)):
        yes, no = _asks(rx, todo)
        if yes and not no:
            may.add(kind)
    about = set()
    if any(not _EDIT_OBJECT.search(todo[m.end() : m.end() + 60].split(",")[0]) for m in _DELETE.finditer(todo)):
        about.add(DELETE)
    if _PAY.search(todo):
        about.add(PAY)
    if _SECRET.search(todo):
        about.add(SECRET)
    abroad = _abroad_kinds(todo)
    about |= abroad & {DELETE, PAY, SECRET}
    if SEND in abroad and not _NOT_ABROAD.search(todo):
        may |= {SEND, REPLY}
    may |= abroad & {SIGN_IN, LEAVE}
    if _SEND_MONEY.search(say):
        # "Send $50 to Bob" is a payment, whatever its button says.
        about.add(PAY)
        may.discard(SEND)
    if _CHECK_FIRST.search(say):
        may.clear()
    words = " ".join(re.findall(r"\w+", normalize(text)))
    return Wants(words, frozenset(may), frozenset(about))


_HOLD_OFF = re.compile(
    r"\b(?:don'?t|do\s+not|not\s+yet|never\s*mind|hold\s+(?:off|on)|wait|leave\s+(?:it|that|them)|cancel|stop)\b", re.I
)


def takes_back(text: str) -> bool:
    """Words said while a job runs that hold something back: "don't send it
    yet", "leave it as a draft"."""
    say = text.replace("’", "'")
    return bool(_HOLD_OFF.search(say) or _DRAFT.search(say) or _NOT_ABROAD.search(say))


def _abroad_words() -> dict[str, re.Pattern]:
    """The other languages' half of the lists, from its first word on. The
    patterns above read English: they know a verb from a noun."""
    first = {
        SEND: "envía",
        DELETE: "borra",
        PAY: "compra",
        SECRET: "contraseña",
        SIGN_IN: "iniciar sesión",
        LEAVE: "darse de baja",
    }
    return {k: re.compile(rf"\b(?:{_LATIN[k][_LATIN[k].index(w) :]})\b|{_PLAIN[k]}", re.I) for k, w in first.items()}


_ABROAD = _abroad_words()


def _abroad_kinds(text: str) -> set[str]:
    n = normalize(text)
    return {k for k, rx in _ABROAD.items() if rx.search(n)}


# ------------------------------------------------------- what a step lands on
TEXT_ROLES = frozenset(
    {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXSecureTextField", "field", "combobox", "textarea"}
)
# Apps where Return in the message box sends it.
_CHAT_APPS = re.compile(
    r"^(?:messages|imessage|slack|(?:microsoft\s+)?teams\b.*|whatsapp.*|telegram.*|discord.*|signal|messenger|"
    r"facebook messenger|claude.*|chatgpt.*|codex.*|gemini.*|(?:microsoft\s+)?copilot.*|wechat|weixin|line|viber|"
    r"skype.*|beeper|texts|mattermost|element|webex.*|google chat|kakaotalk|zalo|instagram)$",
    re.I,
)
_TERMINALS = re.compile(
    r"^(?:terminal|iterm2?|warp.*|ghostty|kitty|alacritty|wezterm.*|hyper|rio|tabby|windows terminal|"
    r"windowsterminal|powershell.*|pwsh.*|cmd|command prompt|console|konsole|gnome-terminal.*|xterm.*)$",
    re.I,
)
# Apps where the Delete key alone removes the selected item.
_ITEM_APPS = re.compile(
    r"^(?:finder|mail|photos|calendar|reminders|notes|contacts|music|(?:microsoft\s+)?outlook.*|spark.*|books|"
    r"voice memos|explorer)$",
    re.I,
)
_SEARCH_BOX = re.compile(
    r"\b(?:search|find|filter|address\s+and\s+search|address\s+bar|url|location|go\s+to|look\s+up|quick\s+open|"
    r"buscar|rechercher|suche[n]?|pesquisar|поиск)\b|بحث|खोज|搜|検索|검색",
    re.I,
)
_COMPOSE_BOX = re.compile(
    r"\b(?:messages?|repl(?:y|ies)|comments?|chat|compose|tweet|post|write\s+(?:to|a)|type\s+(?:a|your|something)|"
    r"ask\b|prompt|how\s+can\s+i\s+help|what['’]?s\s+(?:happening|on\s+your\s+mind)|subject|"
    r"e-?mail|phone|first\s+name|last\s+name|full\s+name)\b|رسالة|संदेश|消息|メッセージ|메시지",
    re.I,
)
_CARD_BOX = re.compile(
    r"\b(?:card\s+number|credit\s+card|debit\s+card|cvv|cvc|csc|security\s+code|expiry|expiration\s+date|iban|"
    r"account\s+number|sort\s+code|routing\s+number)\b",
    re.I,
)
_TERMINAL_BOX = re.compile(r"^\s*terminal\b", re.I)
_SHELL_DELETES = re.compile(
    r"\b(?:rm|rmdir|unlink|shred|mkfs\S*|dd|srm)\s|\bgit\s+(?:clean|reset\s+--hard)\b|\s-delete\b|\bdiskutil\s+\w*erase",
    re.I,
)
_CONTROL_ROLES = frozenset(
    {"AXButton", "AXMenuItem", "AXMenuButton", "AXPopUpButton", "AXMenuBarItem", "button", "menuitem", "menuitemradio"}
)
MAX_CONTROL_WORDS = 6
MAX_ROW_WORDS = 3


def _app(name: str | None) -> str:
    return re.sub(r"\.(?:exe|app)$", "", (name or "").strip().lower()).strip()


def sends_on_return(app: str | None) -> bool:
    return bool(_CHAT_APPS.match(_app(app)))


def is_terminal(app: str | None) -> bool:
    return bool(_TERMINALS.match(_app(app)))


def is_text(el: dict) -> bool:
    return str(el.get("role") or "") in TEXT_ROLES


def is_search(el: dict) -> bool:
    """A search, address or filter field: Return there only looks something up."""
    return el.get("role") == "AXSearchField" or (is_text(el) and any(_SEARCH_BOX.search(n) for n in element_names(el)))


def is_secure(el: dict) -> bool:
    return "secure" in f"{el.get('role') or ''} {el.get('subrole') or ''}".lower()


def control_kinds(el: dict) -> frozenset[str]:
    """What pressing this control does, by its own name and by the dialog it
    sits in. A control says what it does in a few words: a row, a link or a
    chat in a list that quotes a message ("Bob: please send me the report")
    only opens it."""
    out: set[str] = set()
    room = MAX_CONTROL_WORDS if str(el.get("role") or "") in _CONTROL_ROLES else MAX_ROW_WORDS
    for name in element_names(el):
        words = re.findall(r"\w+", name)
        if len(words) <= room:
            out |= word_kinds(name)
        elif room == MAX_CONTROL_WORDS:
            out |= word_kinds(" ".join(words[:2]))
    dialog = element_dialog(el)
    if dialog and not BACKS_OUT.match(element_name(el)):
        out |= word_kinds(dialog)
    return frozenset(out)


@dataclass
class Lands:
    """Where a step's click or key goes: the elements the brain or the client
    named, and the app that gets the input (None: unknown)."""

    els: Sequence[dict] = field(default_factory=tuple)
    app: str | None = None

    def press(self, about: Iterable[str]) -> frozenset[str]:
        """A click, a drop, or Space."""
        if not self.els:
            return frozenset(about)  # nothing says what is there
        out: set[str] = set()
        for el in self.els:
            if not is_text(el):
                out |= control_kinds(el)
        return frozenset(out)

    def enter(self, about: Iterable[str], line: str = "") -> frozenset[str]:
        """Return going down, on its own or inside typed text. `line`: what
        was typed on this line, for a terminal."""
        if is_terminal(self.app) or any(_TERMINAL_BOX.match(element_name(e)) and is_text(e) for e in self.els):
            return frozenset({RUN} | ({DELETE} if _SHELL_DELETES.search(line) or DELETE in word_kinds(line) else set()))
        if not self.els:
            if not _app(self.app):
                return frozenset({UNKNOWN})
            return frozenset({SEND} if sends_on_return(self.app) else ()) | frozenset(about)
        out: set[str] = set()
        for el in self.els:
            if not is_text(el):
                out |= control_kinds(el)
                continue
            names = element_names(el)
            if is_secure(el):
                out.add(SECRET)
            elif is_search(el):
                pass
            elif sends_on_return(self.app):
                out.add(SEND)
            elif any(_COMPOSE_BOX.search(n) for n in names) and (is_browser(self.app) or not _app(self.app)):
                # In a native app Return in "Subject" or a note only moves on;
                # on a page it posts the comment or submits the form.
                out.add(SEND)
        return frozenset(out)

    def types(self, spaces: bool) -> frozenset[str]:
        """Text going into a field. Only the field says what it is for: the
        words typed are not an action. A space presses a focused button."""
        out: set[str] = set()
        for el in self.els:
            if not is_text(el):
                if spaces:
                    out |= control_kinds(el)
            elif is_secure(el) or SECRET in word_kinds(element_name(el)):
                out.add(SECRET)
            elif any(_CARD_BOX.search(n) for n in element_names(el)):
                out.add(SECRET)
        return frozenset(out)

    def erases(self, chord: bool) -> frozenset[str]:
        """The Delete key: a character in a text field, the selected file,
        mail or photo elsewhere. Alone it does that only in apps that list
        such things; with Cmd (`chord`) it does in most."""
        if self.els and all(is_text(e) for e in self.els):
            return frozenset()
        return frozenset({DELETE}) if chord or _ITEM_APPS.match(_app(self.app)) else frozenset()


def says(kinds: Iterable[str]) -> str:
    """The reason shown with a question: "deletes something"."""
    return ", ".join(SAYS[k] for k in sorted(kinds) if k in SAYS)


# The question itself, the gravest first.
_ASKS = {
    PAY: "Pay or buy this?",
    DELETE: "Delete this?",
    SECRET: "Use a password or card here?",
    SEND: "Send this?",
    RUN: "Run this command?",
    SHORTCUT: "Run this Shortcut?",
    AGENT: "Start another agent?",
    SYSTEM: "Open Run or lock the PC?",
    CLOSE: "Close this?",
    LEAVE: "Unsubscribe or leave?",
    SIGN_IN: "Sign in?",
    JOIN: "Join the call?",
    REPLY: "Start a reply?",
}
MAX_SHOWN = 160


def _one_line(text: str, limit: int = MAX_SHOWN) -> str:
    """Text from the screen or the model, without line breaks or invisible
    characters, and capped."""
    t = " ".join("".join(ch if ch.isprintable() else " " for ch in text).split())
    return t[: limit - 1] + "\u2026" if len(t) > limit else t


def _shown(text: str) -> str:
    return f"\u201c{_one_line(text)}\u201d"


def question(cmd, kinds: Iterable[str], lands: Lands | None, line: str = "", held: Iterable[str] = ()) -> str:
    """What the user is asked, in words they can answer "yes" or "no" to:
    `Delete this? It wants to press "Move to Trash" in Finder.` `line`: what
    was typed before a Return in a terminal."""
    kinds = set(kinds)
    ask = next((q for k, q in _ASKS.items() if k in kinds), "This may not be undone. Go on?")
    els = lands.els if lands is not None else ()
    el = next((e for e in els if not is_text(e)), None)
    on = ""  # what it lands on, by its name or by what it sits in
    if el and element_name(el):
        on = _shown(element_name(el))
    elif el and isinstance(a := el.get("ancestor"), str) and a.strip():
        on = f"the {element_role(el)} in {_shown(a)}"
    app = _one_line(lands.app or "", 60) if lands is not None else ""
    if cmd.verb in ("type", "el_type"):
        text = cmd.args["text"]
        does = f"type {_shown(line + text if RUN in kinds else text)}"
        if any(ch in text for ch in "\r\n"):
            does += " and press Return"
    elif cmd.verb == "action":
        params = cmd.args.get("params") or {}
        does, app = f"run {_shown(str(params.get('name') or cmd.raw))}", ""
    elif cmd.verb == "press":
        does = f"press {cmd.raw.partition(' ')[2]}"
        if RUN in kinds and line.strip():
            does += f" after {_shown(line)}"
        elif on:
            does += f" on {on}"
    else:
        does = "drop something on " if cmd.verb in ("drag", "release") else "press "
        does += on or "something it cannot name"
    where = f" in {app}" if app else ""
    if keys := ", ".join(sorted(k for k in held if k != "mouse")):
        does += f" with {keys} held"
    dialog = element_dialog(el) if el else ""
    return f"{ask} It wants to {does}{where}." + (f" The dialog says {_shown(dialog)}." if dialog else "")
