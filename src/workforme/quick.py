"""Simple jobs that need no model: opening an app or a website, searching the
web, a sum, and any chain of these ("Open Chrome and search for Anthropic").

steps(text, ...) reads the sentence and gives what to do, in order, or None
when any part of it is something else: then a model does the whole job. Only
words are read here; the session runs the steps through the safety gate and
its mode like every other line, and checks that each one happened.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction
from urllib.parse import quote_plus

from . import instant, sums
from .audio.utterance import asks_until, is_request
from .commands import MAX_OPEN_CHARS, quote
from .open_links import instant_link, link_error

# How long "plus 50" goes on from the answer before, and "search for ..." stays
# on the site just opened (they may have gone elsewhere since).
TOTAL_S = 600.0
SITE_S = 120.0


@dataclass(frozen=True)
class Site:
    name: str
    url: str
    search: str = ""  # the results page; the words go on the end
    app: str = ""  # many have this app: tried first


_G = "https://www.google.com"
SITES: dict[str, Site] = {
    key: site
    for names, site in (
        ("google|google.com", Site("Google", _G, _G + "/search?q=")),
        (
            "youtube|you tube",
            Site("YouTube", "https://www.youtube.com", "https://www.youtube.com/results?search_query="),
        ),
        ("gmail|g mail|google mail", Site("Gmail", "https://mail.google.com")),
        ("google maps", Site("Google Maps", _G + "/maps", _G + "/maps/search/")),
        ("google docs", Site("Google Docs", "https://docs.google.com")),
        ("google sheets", Site("Google Sheets", "https://sheets.google.com")),
        ("google slides", Site("Google Slides", "https://slides.google.com")),
        ("google drive", Site("Google Drive", "https://drive.google.com")),
        ("google calendar", Site("Google Calendar", "https://calendar.google.com")),
        ("google translate", Site("Google Translate", "https://translate.google.com")),
        ("google images", Site("Google Images", "https://images.google.com", _G + "/search?udm=2&q=")),
        ("wikipedia", Site("Wikipedia", "https://www.wikipedia.org", "https://en.wikipedia.org/w/index.php?search=")),
        ("amazon", Site("Amazon", "https://www.amazon.com", "https://www.amazon.com/s?k=")),
        ("ebay", Site("eBay", "https://www.ebay.com", "https://www.ebay.com/sch/i.html?_nkw=")),
        ("reddit", Site("Reddit", "https://www.reddit.com", "https://www.reddit.com/search/?q=")),
        ("github|git hub", Site("GitHub", "https://github.com", "https://github.com/search?q=")),
        ("netflix", Site("Netflix", "https://www.netflix.com", "https://www.netflix.com/search?q=")),
        ("facebook", Site("Facebook", "https://www.facebook.com")),
        ("instagram", Site("Instagram", "https://www.instagram.com")),
        ("twitter|x", Site("X", "https://x.com", "https://x.com/search?q=")),
        ("tiktok|tik tok", Site("TikTok", "https://www.tiktok.com", "https://www.tiktok.com/search?q=")),
        ("pinterest", Site("Pinterest", "https://www.pinterest.com", "https://www.pinterest.com/search/pins/?q=")),
        ("linkedin|linked in", Site("LinkedIn", "https://www.linkedin.com", app="LinkedIn")),
        ("hotmail", Site("Outlook", "https://outlook.live.com")),
        ("chatgpt|chat gpt|chat g p t", Site("ChatGPT", "https://chatgpt.com", app="ChatGPT")),
        ("claude", Site("Claude", "https://claude.ai", app="Claude")),
        ("whatsapp|whats app", Site("WhatsApp", "https://web.whatsapp.com", app="WhatsApp")),
        ("spotify", Site("Spotify", "https://open.spotify.com", app="Spotify")),
        ("telegram", Site("Telegram", "https://web.telegram.org", app="Telegram")),
        ("notion", Site("Notion", "https://www.notion.so", app="Notion")),
        ("canva", Site("Canva", "https://www.canva.com", app="Canva")),
        ("discord", Site("Discord", "https://discord.com/app", app="Discord")),
        ("maps", Site("Maps", _G + "/maps", _G + "/maps/search/", app="Maps")),
    )
    for key in names.split("|")
}
_ANY_WEB = {"the web", "web", "the internet", "internet", "online", "the browser", "my browser", "browser", "google"}
# What people call them -> what `action url.open browser=` calls them.
BROWSERS = {
    "safari": "safari",
    "chrome": "chrome",
    "google chrome": "chrome",
    "firefox": "firefox",
    "mozilla firefox": "firefox",
    "edge": "edge",
    "microsoft edge": "edge",
    "brave": "brave",
    "brave browser": "brave",
    "arc": "arc",
}
BROWSER_APPS = {
    "safari": "Safari",
    "chrome": "Google Chrome",
    "firefox": "Firefox",
    "edge": "Microsoft Edge",
    "brave": "Brave Browser",
    "arc": "Arc",
}


@dataclass(frozen=True)
class Step:
    kind: str  # open | web | sum | keys
    name: str = ""  # open: the app; web: what the page is, for a sentence
    url: str = ""  # web; open: the page when there is no such app
    browser: str = ""  # web: the browser it goes to; "" is the default one
    sum: sums.Sum | None = None
    intent: instant.Intent | None = None  # keys: any other instant command
    site: str = ""  # web: the key in SITES, so that "search for ..." stays there

    @property
    def what(self) -> str:
        return self.intent.kind if self.intent is not None else self.kind

    def did(self) -> str:
        """In a few words, once it is done."""
        if self.sum is not None:
            return self.sum.says
        if self.intent is not None:
            keys = "+".join(self.intent.keys)
            return {"press": f"pressed {keys}", "type": f"typed “{self.intent.text}”"}.get(self.what, self.what)
        where = f" in {BROWSER_APPS[self.browser]}" if self.browser else ""
        return f"opened {self.name}{where}"


@dataclass
class Past:
    """What this conversation did last, for the words that go on from it."""

    total: Fraction | None = None
    total_t: float = float("-inf")
    site: str = ""
    site_t: float = float("-inf")

    def last_total(self, now: float) -> Fraction | None:
        return self.total if now - self.total_t <= TOTAL_S else None

    def last_site(self, now: float) -> str:
        return self.site if now - self.site_t <= SITE_S else ""

    def did(self, step: Step, now: float) -> None:
        if step.kind == "sum" and step.sum is not None:
            self.total, self.total_t = step.sum.value, now
        elif step.kind in ("web", "open"):
            self.site, self.site_t = step.site, now


@dataclass
class _Where:
    """Where the next part of the sentence acts."""

    app: str = ""  # in front, or just opened
    browser: str = ""  # the one just opened by name
    page: bool = False  # a page was just opened: some browser is in front
    site: str = ""
    total: Fraction | None = None

    @property
    def on_the_web(self) -> bool:
        return bool(self.browser) or self.page or instant.is_browser(self.app)

    @property
    def shortcuts(self) -> str | None:
        """The app a shortcut goes to; for "reload" any browser will do."""
        return "Safari" if self.page and not self.app else self.app or None

    def named(self) -> str:
        """The browser a page goes to: the one they are in."""
        return self.browser or BROWSERS.get(self.app.strip().lower(), "")


_TAIL = re.compile(r"(?:\s*,?\s*\b(?:please|for me|thanks|thank you|now|real quick|quickly|bro|man)\b)+\s*$", re.I)
_OPEN = re.compile(r"^(?:open up|open|launch|bring up|pull up|go to|take me to|go on|visit|switch to)\s+(.+)$", re.I)
_SITE_WORDS = re.compile(r"^(?:the\s+)?(.+?)(?:\s+(?:website|web site|site|page|\.com|dot com))?$", re.I)
_IN_BROWSER = re.compile(
    r"\s+(?:in|on|with|using|inside)\s+(?:the\s+|my\s+)?(" + "|".join(sorted(BROWSERS, key=len, reverse=True)) + r")$",
    re.I,
)
_PLACES = "|".join(sorted((re.escape(k) for k in [*SITES, *_ANY_WEB]), key=len, reverse=True))
_SEARCH_IN = re.compile(rf"^(?:search|look|check)\s+(?:on\s+|in\s+|up\s+on\s+)?({_PLACES})\s+for\s+(.+)$", re.I)
_FIND_ON = re.compile(rf"^(?:search|find|look)\s+(?:for\s+|up\s+)?(.+?)\s+(?:on|in|using)\s+({_PLACES})$", re.I)
_GOOGLE = re.compile(r"^google\s+(?:for\s+|search\s+(?:for\s+)?)?(.+)$", re.I)
_SEARCH = re.compile(r"^(?:search(?:\s+up|\s+for)?|look\s+up)\s+(.+)$", re.I)
# "search this page for ...", "look up Anna in my contacts": not the web.
_NOT_THE_WEB = re.compile(
    r"\b(?:(?:on|in|inside|through|from)\s+)?(?:this|my|that|the)\s+(?:page|tab|site|website|document|doc|files?|folder|"
    r"notes?|e?mails?|inbox|chats?|messages?|calendar|contacts?|finder|apps?|computer|mac|downloads?|desktop|list|"
    r"table|sheet|spreadsheet|history|bookmarks?|settings)\b"
    r"|\b(?:in|on)\s+(?:finder|notes|mail|messages|calendar|contacts|photos|music|teams|slack|outlook|word|excel|"
    r"whatsapp|telegram|spotify|notion|discord|settings|app store|claude|chatgpt)$",
    re.I,
)
_VAGUE = re.compile(r"^(?:it|this|that|them|these|those|him|her|something|stuff|things?|anything)$", re.I)
_NEW_TAB = re.compile(r"^(?:open\s+)?(?:a\s+)?new\s+tab$", re.I)
_JOINT = re.compile(r"\s*(?:[,.;]\s*(?:and\s+then|and|then)?|\s(?:and\s+then|and|then))\s+", re.I)


def _tidy(text: str) -> str:
    s = " ".join(text.split()).strip()
    s = s[asks_until(s) :]
    while (t := _TAIL.sub("", s.rstrip(" .!?,;"))) != s:
        s = t
    return s


def _parts(text: str) -> list[str]:
    """The sentence cut where something new to do begins: "search for cats
    and dogs" is one, "open Chrome and search for cats" is two."""
    out, start, at = [], 0, 0
    while m := _JOINT.search(text, at):
        rest = text[m.end() :]
        next_part = _JOINT.split(rest, maxsplit=1)[0]
        if m.start() > start and (is_request(rest) or sums.parse(next_part, Fraction(1)) is not None):
            out.append(text[start : m.start()])
            start = m.end()
        at = m.end()
    out.append(text[start:])
    return out


def results(site: Site, words: str) -> str:
    return site.search + quote_plus(words)


def _web(site: Site | None, url: str, where: _Where, browser: str = "", name: str = "", key: str = "") -> Step | None:
    if link_error(url):
        return None
    return Step("web", name or (site.name if site else url), url=url, browser=browser or where.named(), site=key)


def _searched(s: str, where: _Where) -> Step | None:
    """A web search. Without "google" or a site it needs a browser in front:
    "search for the report" in Finder is about files."""
    browser = ""
    if m := _IN_BROWSER.search(s):
        browser, s = BROWSERS[m[1].lower()], s[: m.start()]
    place = words = ""
    if m := _SEARCH_IN.match(s):
        place, words = m[1].lower(), m[2]
    elif m := _FIND_ON.match(s):
        words, place = m[1], m[2].lower()
    elif (m := _GOOGLE.match(s)) and s.lower() not in SITES and s.lower() not in BROWSERS:
        place, words = "google", m[1]
    elif m := _SEARCH.match(s):
        words = m[1]
        if not (browser or where.on_the_web):
            return None
        place = where.site if SITES.get(where.site, Site("", "")).search else "google"
    words = words.strip(" .!?,;:\"“”'‘’")
    if not words or _VAGUE.match(words) or _NOT_THE_WEB.search(words):
        return None
    key = place if place in SITES else "google"
    site = SITES[key]
    if not site.search:
        return None
    return _web(site, results(site, words), where, browser, f"{site.name}: {words}", key)


def _opened(s: str, where: _Where, platform: str | None) -> Step | None:
    m = _OPEN.match(s)
    if m is None:
        return None
    verb, what = s[: m.start(1)].strip().lower(), m[1].strip()
    browser = ""
    if b := _IN_BROWSER.search(" " + what):
        browser, what = BROWSERS[b[1].lower()], (" " + what)[: b.start()].strip()
    low = _SITE_WORDS.match(what.lower())[1]
    if (site := SITES.get(low)) is not None:
        if site.app and not browser and low == what.lower():
            return Step("open", site.app, url=site.url, site=low)
        return _web(site, site.url, where, browser, key=low)
    spoken = re.sub(r"\s+dot\s+", ".", what, flags=re.I)
    if not re.search(r"\s", spoken) and (link := instant_link(spoken)) and link.startswith("http"):
        return _web(None, link, where, browser, name=spoken)
    if browser or verb in ("go to", "take me to", "go on", "visit"):
        return None  # "go to the settings": what that is takes a look at the screen
    intent = instant.match(f"open {what}", platform=platform, app=where.shortcuts)
    if intent is None or intent.kind != "open" or instant_link(intent.text):
        return None
    return Step("open", intent.text)


def _step(part: str, where: _Where, platform: str | None, last_scroll, now: float | None) -> Step | None:
    s = _tidy(part)
    if not s:
        return None
    if (found := sums.parse(s, where.total)) is not None:
        return Step("sum", "Calculator", sum=found)
    if step := _searched(s, where) or _opened(s, where, platform):
        return step
    for said in (part, s):  # "next tab" is no "next, tab"
        intent = instant.match(said, last_scroll=last_scroll, now=now, platform=platform, app=where.shortcuts)
        if intent is not None:
            return None if intent.kind == "open" else Step("keys", intent=intent)
    return None


def steps(
    text: str,
    *,
    app: str | None = None,
    past: Past | None = None,
    platform: str | None = None,
    last_scroll: tuple[float, int, int] | None = None,
    now: float = 0.0,
) -> list[Step] | None:
    """What to do for `text`, or None: a model reads it.

    `app`: the app in front, as the client reports it. A lone instant command
    that is none of the kinds here ("scroll down") is None too: instant.py
    has it."""
    if not isinstance(text, str) or "\n" in text.strip() or len(text) > 400:
        return None
    past = past or Past()
    where = _Where(app=app or "", site=past.last_site(now), total=past.last_total(now))
    if where.site and not instant.is_browser(where.app):
        where.site = ""  # they went on to something else
    out: list[Step] = []
    parts = _parts(_tidy(text))
    for i, part in enumerate(parts):
        if _NEW_TAB.match(_tidy(part)) and i + 1 < len(parts) and where.on_the_web:
            continue  # the page that comes next opens in a tab of its own
        step = _step(part, where, platform, last_scroll, now)
        if step is None:
            return None
        if step.kind == "web" and out and out[-1].kind == "web" and out[-1].site == step.site and step.site:
            out.pop()  # "open Google and search for ...": straight to the results
        out.append(step)
        if step.kind == "open":
            where.app, where.browser = step.name, BROWSERS.get(step.name.lower(), "")
            where.page, where.site = False, ""
        elif step.kind == "web":
            where.app, where.browser = BROWSER_APPS.get(step.browser, ""), step.browser
            where.page, where.site = True, step.site
        elif step.kind == "sum":
            where.app, where.browser = "Calculator", ""
            where.page, where.site, where.total = False, "", step.sum.value
    if not out or all(s.kind == "keys" for s in out):
        return None
    if out[0].kind == "open" and len(out) > 1 and out[1].kind == "sum" and out[0].name.lower() == "calculator":
        out.pop(0)  # the sum opens it
    if (
        out[0].kind == "open"
        and len(out) > 1
        and out[1].kind == "web"
        and out[1].browser == BROWSERS.get(out[0].name.lower())
    ):
        out.pop(0)  # the page opens it, without an empty window first
    return out


def web_lines(step: Step, actions: bool) -> list[str]:
    """The line that opens a page: in the browser they are in, where the app
    can choose one."""
    if actions and step.browser:
        return [f"action url.open url={quote(step.url)} browser={quote(step.browser)}"]
    if len(step.url) > MAX_OPEN_CHARS:
        return [f"action url.open url={quote(step.url)}"] if actions else []
    return [f"open {quote(step.url)}"]
