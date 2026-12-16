"""A web page snapshot as an element table the planner already knows.

The extension lists the visible, interactive elements of the active tab
(role, accessible name, label, placeholder, tooltip, id, value, rect in CSS
pixels of the viewport). Here they become the same `#N` table as the
client's accessibility tables (elements.py): roles map to AX roles, so the
prompt, the line parser and the safety gate read them exactly as they read a
native app; rects map from the viewport through the browser window's place on
screen into the frame's pixels, so `@x,y` matches the screenshot and the
overlay circles the right spot. Elements whose centre is not on the frame are
dropped (parse_table), as for AX: nothing the screenshot does not show
reaches a model through the table.

The window-to-viewport offset is an estimate (the toolbar is above the page,
nothing below it, the page starts at the window's left edge): with DevTools
docked below or a side panel on the left the circles land off, while the
actions themselves go by element and are unaffected.
"""

from __future__ import annotations

import math
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field

from ..elements import ElementStore, ElementTable, parse_table
from ..redact import redact

# The extension's roles -> the AX roles the gate and prompt understand.
WEB_ROLES = {
    "button": "AXButton",
    "link": "AXLink",
    "textbox": "AXTextField",
    "textarea": "AXTextArea",
    "editor": "AXTextArea",  # contenteditable
    "searchbox": "AXSearchField",
    "checkbox": "AXCheckBox",
    "switch": "AXCheckBox",
    "radio": "AXRadioButton",
    "combobox": "AXComboBox",
    "select": "AXPopUpButton",
    "tab": "AXTab",
    "menuitem": "AXMenuItem",
    "option": "AXMenuItem",
    "slider": "AXSlider",
    "disclosure": "AXDisclosureTriangle",
}
TEXT_KEYS = ("title", "label", "placeholder", "help", "id", "value", "ancestor", "dialog")
LAYERS = {"dialog", "menu"}
TABLE_PREFIX = "web"
KEPT_TABLES = 8  # tables a late command may still name
SNAPSHOT_TIMEOUT_S = 0.5
REUSE_S = 0.25  # a second ask for the same frame within this reuses the snapshot

# macOS app names of Chromium browsers -> the brand the extension reports
# (navigator.userAgentData.brands). None: the browser adds no brand of its
# own, so only a connection reporting plain "Chromium" matches it.
BROWSERS = {
    "Google Chrome": "Google Chrome",
    "Google Chrome Beta": "Google Chrome",
    "Google Chrome Dev": "Google Chrome",
    "Google Chrome Canary": "Google Chrome",
    "Microsoft Edge": "Microsoft Edge",
    "Microsoft Edge Beta": "Microsoft Edge",
    "Microsoft Edge Dev": "Microsoft Edge",
    "Brave Browser": "Brave",
    "Opera": "Opera",
    "Chromium": None,
    "Arc": None,
    "Vivaldi": None,
    "Dia": None,
}


def browser_brand(app: str | None) -> tuple[bool, str | None]:
    """(is a known Chromium browser, the brand its extension reports)."""
    if not isinstance(app, str):
        return False, None
    name = app.strip()
    if name in BROWSERS:
        return True, BROWSERS[name]
    return False, None


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def frame_box(frame, displays: dict) -> tuple[float, float, float, float] | None:
    """The frame's place in global points: (x, y, w, h). A cropped frame
    (Private mode) carries `region`; a whole-display frame uses its display
    from session.create (the same rule as instant.pointer_in_frame)."""
    region = frame.meta.get("region")
    if isinstance(region, list) and len(region) == 4 and all(_num(v) is not None for v in region):
        ox, oy, w, h = (float(v) for v in region)
    else:
        d = displays.get(frame.meta.get("display"))
        if not d:
            return None
        try:
            ox, oy = float(d["origin"][0]), float(d["origin"][1])
            w, h = float(d["width_pt"]), float(d["height_pt"])
        except (KeyError, IndexError, TypeError, ValueError):
            return None
    return (ox, oy, w, h) if w > 0 and h > 0 else None


def viewport_origin(snap: dict) -> tuple[float, float, float] | None:
    """Where the page's (0, 0) is on screen in global points, and the CSS
    pixel -> point factor (the tab's zoom). None when the snapshot lacks the
    numbers."""
    win, vp, tab = snap.get("window"), snap.get("viewport"), snap.get("tab")
    if not (isinstance(win, dict) and isinstance(vp, dict) and isinstance(tab, dict)):
        return None
    left, top, wh = _num(win.get("left")), _num(win.get("top")), _num(win.get("height"))
    vh = _num(vp.get("height"))
    zoom = _num(tab.get("zoom")) or 1.0
    if None in (left, top, wh, vh) or not (0.25 <= zoom <= 5.0):
        return None
    return left, top + max(0.0, wh - vh * zoom), zoom


def page_label(snap: dict) -> str:
    """`example.com/search` for the prompt: origin and path, no query or
    fragment (they can hold tokens), redacted, capped."""
    tab = snap.get("tab") if isinstance(snap.get("tab"), dict) else {}
    url = tab.get("url") if isinstance(tab.get("url"), str) else ""
    host_path = url.split("://", 1)[-1].split("?", 1)[0].split("#", 1)[0]
    return redact(host_path)[:120]


@dataclass
class WebTable:
    """What a brain table id stands for: the connection that read it and the
    extension's own table id, plus each element's rect in CSS pixels (the
    extension re-checks it before acting)."""

    conn: object
    ext_table: str
    css: dict[int, dict]
    label: str = ""
    t: float = field(default_factory=time.monotonic)


def build_table(snap: dict, frame, displays: dict, table_id: str) -> tuple[ElementTable, dict[int, dict]] | None:
    """The snapshot's elements in `frame`'s pixels, as a validated
    ElementTable (elements.parse_table), and each kept element's CSS rect.
    None when the snapshot cannot be placed on this frame."""
    box = frame_box(frame, displays)
    origin = viewport_origin(snap)
    els = snap.get("elements")
    if box is None or origin is None or not isinstance(els, list):
        return None
    fx, fy, fw, fh = box
    vx, vy, zoom = origin
    sx, sy = frame.width / fw, frame.height / fh
    wire, css = [], {}
    for e in els[:300]:
        if not isinstance(e, dict):
            continue
        role = WEB_ROLES.get(e.get("role"))
        n = e.get("n")
        x, y, w, h = (_num(e.get(k)) for k in ("x", "y", "w", "h"))
        if role is None or type(n) is not int or None in (x, y, w, h) or w <= 0 or h <= 0:
            continue
        if e.get("secure") is True or e.get("role") == "password":
            continue  # the extension never lists password fields; drop one anyway
        gx, gy = vx + x * zoom, vy + y * zoom
        px, py = (gx - fx) * sx, (gy - fy) * sy
        pw, ph = max(1, round(w * zoom * sx)), max(1, round(h * zoom * sy))
        item = {"n": n, "role": role, "x": round(px), "y": round(py), "w": pw, "h": ph}
        name = e.get("name")
        if isinstance(name, str) and name.strip():
            item["title"] = name
        for k in TEXT_KEYS:
            v = e.get(k)
            if k != "title" and isinstance(v, str) and v.strip():
                item[k] = v
        if e.get("enabled") is False:
            item["enabled"] = False
        if e.get("layer") in LAYERS:
            item["layer"] = e["layer"]
        wire.append(item)
        css[n] = {"role": e.get("role"), "x": x, "y": y, "w": w, "h": h}
    table = parse_table(
        {
            "table": table_id,
            "frame_seq": frame.seq,
            "frame": [frame.width, frame.height],
            "elements": wire,
            "truncated": snap.get("truncated") is True,
        }
    )
    if not table.elements:
        return None
    return table, {n: css[n] for n in table.elements}


class PageSource:
    """The front web page's element tables for one session, read from the
    browser extension that serves the browser the session acts in."""

    def __init__(
        self,
        bridge,
        browser_app: Callable[[], str | None],
        frame_for: Callable[[int], object | None],
        displays: Callable[[], dict],
        frontmost: Callable[[], bool] = lambda: True,
    ):
        self.bridge = bridge
        self.browser_app = browser_app
        self.frontmost = frontmost
        self.frame_for = frame_for
        self.displays = displays
        self.tables: OrderedDict[str, WebTable] = OrderedDict()
        self.serial = 0
        self._last: tuple[int, float, ElementTable] | None = None

    @property
    def latest(self) -> ElementTable | None:
        """The newest table read, while its connection is still the one serving."""
        last = self._last
        if last is None:
            return None
        web = self.tables.get(last[2].table)
        return last[2] if web is not None and web.conn is self.connection() else None

    def connection(self):
        app = self.browser_app()
        known, brand = browser_brand(app)
        if not known or self.bridge is None:
            return None
        return self.bridge.connection_for(brand, frontmost=self.frontmost())

    async def table(
        self, seq: int, width: int, height: int, timeout: float = SNAPSHOT_TIMEOUT_S
    ) -> ElementTable | None:
        """The page's table for frame `seq`, or None (no extension serving
        this browser, no page in front, a read that failed or timed out).
        A None also ends `latest`: nothing older stands in for this frame."""
        table = await self._read(seq, width, height, timeout)
        if table is None:
            self._last = None
        return table

    async def _read(self, seq: int, width: int, height: int, timeout: float) -> ElementTable | None:
        conn = self.connection()
        if conn is None:
            return None
        frame = self.frame_for(seq)
        if frame is None or (frame.width, frame.height) != (width, height):
            return None
        last = self._last
        if last and last[0] == frame.seq and time.monotonic() - last[1] < REUSE_S and self.tables.get(last[2].table):
            return last[2]
        snap = await conn.request("snapshot", timeout=timeout)
        if not isinstance(snap, dict) or snap.get("ok") is not True:
            return None
        ext_table = snap.get("table")
        if not (isinstance(ext_table, str) and 0 < len(ext_table) <= 32 and ext_table.isprintable()):
            return None
        self.serial += 1
        table_id = f"{TABLE_PREFIX}{conn.id}-{self.serial}"
        try:
            built = build_table(snap, frame, self.displays(), table_id)
        except ValueError:
            return None
        if built is None:
            return None
        table, css = built
        self.tables[table_id] = WebTable(conn, ext_table, css, page_label(snap))
        while len(self.tables) > KEPT_TABLES:
            self.tables.popitem(last=False)
        self._last = (frame.seq, time.monotonic(), table)
        return table

    def lookup(self, table_id: object) -> WebTable | None:
        return self.tables.get(table_id) if isinstance(table_id, str) else None

    def label(self, table: ElementTable | None) -> str | None:
        w = self.lookup(table.table) if table is not None else None
        return w.label if w is not None else None


class SessionElements:
    """The element table a session's planner reads each turn: the web page's
    while the extension serves the browser the session acts in, else the
    client's accessibility tables (when the session has them)."""

    def __init__(self, ax: ElementStore | None, page: PageSource | None):
        self.ax = ax
        self.page = page

    @property
    def latest(self):
        return self.ax.latest if self.ax is not None else None

    @property
    def received(self) -> int:
        return self.ax.received if self.ax is not None else 0

    async def wait_for(self, seq: int, width: int, height: int, timeout: float = 0.3) -> ElementTable | None:
        if self.page is not None:
            # A short wait (the "same elements?" check) stays short; the
            # turn's own read may take the whole snapshot budget.
            table = await self.page.table(seq, width, height, SNAPSHOT_TIMEOUT_S if timeout >= 0.3 else timeout)
            if table is not None:
                return table
        return await self.ax.wait_for(seq, width, height, timeout=timeout) if self.ax is not None else None

    def for_frame(self, width: int, height: int) -> ElementTable | None:
        web = self.page.latest if self.page is not None else None
        if web is not None and web.fits(width, height):
            return web
        return self.ax.for_frame(width, height) if self.ax is not None else None

    async def next_table(self, previous):
        """Live lookups read accessibility tables only."""
        if self.ax is None:
            raise RuntimeError("no accessibility tables in this session")
        return await self.ax.next_table(previous)

    def label(self, table: ElementTable | None) -> str | None:
        """`web page in Google Chrome: example.com/path` for a web table, else None."""
        if self.page is None or table is None:
            return None
        where = self.page.label(table)
        if where is None:
            return None
        app = self.page.browser_app() or "the browser"
        return f"web page in {app}" + (f": {where}" if where else "")
