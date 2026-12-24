"""Per-run bridge from the streaming planner to an acknowledging client."""

import base64
import math
import time
import uuid
from contextlib import suppress
from io import BytesIO

from PIL import Image
from .. import draw, plain, undo
from ..act.quartz import DryRunBackend
from ..act.executor import Executor, ExecResult
from ..brain.loop import STOPPED_BEFORE_SEND, Brain
from ..clock import ActionTiming
from ..commands import (
    COORD_VERBS,
    ELEMENT_REF_VERBS,
    GUIDE_VERBS,
    MUTATING,
    Command,
    describe_command,
    parse_line,
    quote,
)
from ..elements import _clean_text
from ..act.keys import normalize_key
from ..safety import trust
from ..safety.gate import MODIFIER_KEYS, SafetyGate, _unside
from ..tasks.routines import Recording
from ..tasks.teach import TeachRecorder


def target(cmd, frame):
    if cmd.verb in ELEMENT_REF_VERBS:
        el = cmd.args["element"]
        return dict(x=el["x"] + el["w"] // 2, y=el["y"] + el["h"] // 2, display=frame.meta.get("display", 0))
    if cmd.verb not in COORD_VERBS:
        return None
    a = cmd.args
    return dict(
        x=a.get("x", a.get("x1")),
        y=a.get("y", a.get("y1")),
        display=frame.meta.get("display", 0),
    )


CLIPBOARD_NOTICE = "I copied a picture to your clipboard. It replaced what you had copied before."


def crop_png(frame, a):
    """`copy X Y W H`: that region of `frame` as a base64 PNG with its size,
    clipped to the frame, or None when nothing of it is inside."""
    try:
        img = Image.open(BytesIO(frame.jpeg))
        box = (max(0, a["x"]), max(0, a["y"]), min(img.width, a["x"] + a["w"]), min(img.height, a["y"] + a["h"]))
        if box[2] - box[0] < 2 or box[3] - box[1] < 2:
            return None
        crop = img.crop(box).convert("RGB")
        buf = BytesIO()
        crop.save(buf, "PNG")
    except Exception:
        return None
    return dict(png=base64.b64encode(buf.getvalue()).decode("ascii"), width=crop.width, height=crop.height)


# Coordinate lines that post no input and read the turn's own frame (the
# brain crops inspect's zoom from it before the client runs the line): a
# screen that changed since cannot make them act on the wrong thing.
READS_ITS_FRAME = frozenset({"inspect"})


def stale(cmd, frame, latest, now):
    if cmd.verb in ELEMENT_REF_VERBS:
        return False  # the client re-reads the element itself before acting
    if cmd.verb in READS_ITS_FRAME:
        return False  # posts no input; its zoom comes from the turn's own frame (public #938)
    point = target(cmd, frame)
    if not point or latest is frame or now - frame.t <= 1.5:
        return False
    if (frame.width, frame.height, frame.meta.get("display")) != (
        latest.width,
        latest.height,
        latest.meta.get("display"),
    ):
        return True
    if frame.jpeg == latest.jpeg:
        return False
    x, y = point["x"], point["y"]
    u, v = cmd.args.get("x2", x), cmd.args.get("y2", y)
    box = (min(x, u) - 8, min(y, v) - 8, max(x, u) + 9, max(y, v) + 9)

    def pixels(f):
        with Image.open(BytesIO(f.jpeg)) as im:
            return im.crop(box).tobytes()

    return pixels(frame) != pixels(latest)


def _reported_name(name: str) -> str:
    """A client's held-key name as the gate names it: mouse_left -> mouse,
    ctrl -> control, alt -> option, win -> cmd, rightctrl -> control. A name
    normalize_key does not know stays as sent, lowercased."""
    k = name.strip().lower()
    if k.startswith("mouse"):
        return "mouse"
    return _unside(normalize_key(k) or k)


class WireGate(SafetyGate):
    def __init__(self, session, decider):
        self.s = session
        cfg = session.cfg
        live = session.mode != "dry-run"
        super().__init__(
            decider,
            live=live,
            confirm=self.ask,
            threshold=cfg.risk_threshold,
            timeout_s=cfg.risk_timeout_s,
            # risk_check = "off" only applies to dry runs. In background and
            # drive mode, sends, deletes, purchases, payments and credentials
            # are always risk-checked, whatever the config file says; they ask
            # first unless the user turned confirmations off in the app.
            mode=cfg.risk_check if not live else "mutating",
            confirmations=getattr(session, "confirmations", True),
            platform=getattr(session, "platform", None),
            fast_path=cfg.risk_fast_path,
            allowed_shortcuts=getattr(cfg, "allowed_shortcuts", ()) or (),
        )

        self.held = session.held
        self.line = session.typed_line

    def reported_held(self) -> set[str]:
        """Keys the client says are down (client.state `held`), named as the
        gate names them (mouse_left is the mouse). The Windows and Linux
        clients send ctrl, alt and win, the gate's rules say control, option
        and cmd, so each name goes through normalize_key and loses its side
        (rightctrl is control). A report the gate cannot read counts as every
        modifier held."""
        names = self.s.state.get("held") or []
        if not isinstance(names, list) or not all(isinstance(k, str) for k in names):
            return set(MODIFIER_KEYS)
        return {_reported_name(k) for k in names}

    # The gate's own held set holds only keys it approved; the client
    # reports what is really down. After a desync (a reconnect with cmd
    # still down, the set cleared on Paused or Listening) either can miss a
    # key, so a key either one holds counts: `press delete` under a reported
    # cmd asks like `press cmd+delete`.
    def held_keys(self, held=()):
        return super().held_keys(set(held) | self.reported_held())

    def mouse_held(self, held=()):
        return super().mouse_held(set(held) | self.reported_held())

    async def ask(self, cmd, verdict):
        s = self.s
        if self.wants is not None and verdict.kinds:  # the user's own job: in plain words
            summary = trust.question(cmd, verdict.kinds, verdict.lands, self.typed_line, self.held)
            return await ask_user(s, summary, s.cmd_id)
        # A floor on the target names what the line lands on: `press space
        # (button "Delete selected")`, `press #2 (button "OK" in dialog ...)`.
        target = (
            verdict.reason.removeprefix("target is ")
            if verdict.reason.startswith("target is ")
            else (verdict.reason if verdict.reason.startswith("the focused element") else "")
        )
        what = f"{cmd.raw} ({target})" if target else describe_command(cmd)
        summary = what + (" (held: " + ", ".join(sorted(self.held)) + ")" if self.held else "")
        return await ask_user(s, summary, s.cmd_id)

    async def finalize(self, cmd, v):
        v = self.ordered_verdict(cmd, v)
        s = self.s
        await s.emit(
            "computer.safety.finished",
            cmd_id=s.cmd_id,
            outcome="block" if v.action == "deny" else v.action,
            risk=v.risk,
            reason=v.reason,
        )
        return await super().finalize(cmd, v)


class DryRunOnly(ValueError):
    """A scripted (fake:) planner asked to act outside dry-run."""

    MESSAGE = (
        "The Demo model is scripted and runs in dry-run only. "
        "Switch to Dry-run, or pick a real model for Background or Drive."
    )

    def __init__(self, message: str = MESSAGE):
        super().__init__(message)


# How the apps name each keyed vendor (Settings > Models).
VENDOR_NAMES = {
    "openrouter": "OpenRouter",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "gemini": "Gemini",
    "deepseek": "DeepSeek",
    "vercel": "Vercel AI Gateway",
    "typesafe": "Typesafe",
}


class MissingKey(ValueError):
    """The chosen model needs an API key that is not set (code `missing_key`).

    The message leads with "No key for <provider>." so it survives the Mac
    overlay's 40 characters."""

    def __init__(self, vendor: str, env: str):
        self.vendor, self.env = vendor, env
        name = VENDOR_NAMES.get(vendor, vendor)
        super().__init__(f"No key for {name}. Add it in Settings > Models, or set {env}.")


SCRIPTED_VENDORS = {"fake"}


def scripted(spec: str | None) -> bool:
    """True for providers that replay a fixed script instead of looking at the screen."""
    return (spec or "").partition(":")[0].strip().lower() in SCRIPTED_VENDORS


# Web page elements (browser/page.py): the extension acts on them in the page
# itself. The ink colour marks where it acts (the overlay draws no pointer
# there: nothing moves the real mouse).
WEB_INK = "#2140B8"
WEB_ACT_TIMEOUT_S = 5.0
# How long a click waits for the name of what is under it (an app that hangs).
AX_AT_TIMEOUT_S = 0.5
WEB_ACTIONS = {"el_press": "press", "el_type": "type", "el_focus": "focus"}
WEB_ERRORS = {
    "stale_target": "stale_target",
    "element_disabled": "element_disabled",
    "secure_field": "bad_command: Work For Me never types into or reads a password field; ask the user to fill it in",
    "not_editable": "not_editable",
    "use_type": "use_type",
    "no_option": "bad_command: that list has no option with that text; use an option the page shows",
}


def web_show_line(cmd, frame):
    """`point #N` or a drawing on a web element as the same line at the
    element's place in frame pixels: the client has no such table and draws
    by coordinates instead. None for a shape with no coordinate form here."""
    el = cmd.args["element"]
    w, h = frame.width, frame.height

    def cx(v):
        return max(0, min(w - 1, int(v)))

    def cy(v):
        return max(0, min(h - 1, int(v)))

    x, y = cx(el["x"]), cy(el["y"])
    ew, eh = max(1, min(el["w"], w - x)), max(1, min(el["h"], h - y))
    mx, my = cx(el["x"] + el["w"] // 2), cy(el["y"] + el["h"] // 2)
    if cmd.verb == "el_point":
        label = cmd.args.get("label") or ""
        raw = f"point {mx} {my}" + (f" {quote(label)}" if label else "")
        return Command("point_at", {"x": mx, "y": my, "label": label}, raw, cmd.index, source=cmd.raw)
    verb = draw.base_verb(cmd.verb)
    args = {k: v for k, v in cmd.args.items() if k not in ("el", "element", "table", "ax_only")}
    if verb in ("box", "highlight", "ellipse"):
        args.update(x=x, y=y, w=ew, h=eh)
    elif verb == "circle":
        args.update(x=mx, y=my, r=max(4, max(el["w"], el["h"]) // 2 + 4))
    elif verb == "step":
        args.update(x=x, y=y)
    elif verb in ("label", "card", "answer"):
        args.update(x=x, y=cy(el["y"] + el["h"] + 4))
    elif verb == "arrow":
        end_x = cx(el["x"] - 4) if el["x"] >= 60 else cx(el["x"] + el["w"] + 4)
        start_x = cx(end_x - 120) if el["x"] >= 60 else cx(end_x + 120)
        args.update(x1=start_x, y1=cy(my - 60), x2=end_x, y2=my)
        if (args["x1"], args["y1"]) == (args["x2"], args["y2"]):
            return None
    else:
        return None
    out = Command(verb, args, "", cmd.index, source=cmd.raw)
    out.raw = draw.format_line(out)
    return out


class WireSink(Executor):
    def __init__(self, session, scripted=False):
        super().__init__(DryRunBackend(), session.clock)
        self.s = session
        # Set when a scripted planner drives this sink: its lines never leave dry-run.
        self.scripted = scripted
        self.clipboard_said = False
        # The brain's stop check (SessionBrain sets it): asked again after the
        # last await before a line is posted.
        self.stopping = lambda: False

    async def execute(self, cmd, frame):
        s = self.s
        if self.scripted and not s.scripted_ok(s.mode):
            return ExecResult(cmd, error="dry_run_only")
        if s.mode == "guide" and cmd.verb not in GUIDE_VERBS:
            # The brain refuses these first; this holds even if a caller skips it.
            return ExecResult(cmd, error="guide_mode: Guide never acts")
        if cmd.verb == "say":
            await s.emit("say", text=cmd.args["text"])
        if cmd.verb == "task":
            await s.publish_tasks()
        if s.local:
            s.sent_cmd_id = s.cmd_id  # runs here, in the brain: not withdrawn
            res = await super().execute(cmd, frame)
            if cmd.verb == "scroll" and res.error is None:
                s.last_scroll = (s.clock.now(), cmd.args["dx"], cmd.args["dy"])
            return res
        s.validate_mode(s.mode)
        page = getattr(s, "page", None)
        if cmd.verb in ELEMENT_REF_VERBS and page is not None and (web := page.lookup(cmd.args.get("table"))):
            return await self.web(cmd, frame, web)
        if stale(cmd, frame, s.ring.newest(), s.clock.now()):
            return ExecResult(cmd, error="stale_target")
        if cmd.verb == "inspect":
            await s.emit("ink.draw", shape="rect", params=cmd.args, color="#4285ff", ttl_ms=1200)
        item = dict(
            cmd_id=s.cmd_id,
            line=cmd.raw,
            seq=frame.seq,
            frame_seq=frame.seq,
            mode=s.mode,
        )
        if point := target(cmd, frame):
            item["target"] = point
        if cmd.verb == "copy":
            # The picture is cut from the frame the model looked at, so it is
            # exactly what it asked for and nothing the client did not send.
            image = crop_png(frame, cmd.args)
            if image is None:
                return ExecResult(cmd, error="bad_command: nothing to copy in that region")
            item["image"] = image
        if cmd.verb in ELEMENT_REF_VERBS:
            if cmd.args.get("table") is None:
                return ExecResult(cmd, error="no element table")
            # The client resolves #N in this table and re-reads the element.
            item["element"] = dict(table=cmd.args["table"], n=cmd.args["el"])
            if cmd.args.get("ax_only"):
                # The line took the gate's fast path: no click or keys at the
                # element's centre if AX focus fails (ax_focus_failed).
                item["ax_only"] = True
        decided = s.clock.now()
        await s.label("Working")
        if self.stopping():
            # A stop or interrupt landed while the label went out: post nothing.
            return ExecResult(cmd, error=STOPPED_BEFORE_SEND)
        s.sent_cmd_id = s.cmd_id
        s.opened_app, s.keys_apps = "", ()
        reply = await s.request(s.cmd_id, "computer.commands", 30, cmds=[item])
        if not reply or reply.get("ok") is not True:
            return ExecResult(cmd, error=(reply or {}).get("error") or "no acknowledgement")
        if cmd.verb in MUTATING:
            acked = s.clock.now()
            s.acted.append((acked, cmd.verb, cmd.raw))
            s.action_times.append(
                dict(
                    line=cmd.raw,
                    frame_t=frame.t,
                    decided_t=decided,
                    posted_t=client_to_session(reply.get("at"), s.ring.newest()),
                    acked_t=acked,
                )
            )
        if cmd.verb == "copy" and s.mode != "dry-run" and not self.clipboard_said:
            # The picture replaced whatever the user had copied: say so, once per task.
            self.clipboard_said = True
            await s.emit("say", text=CLIPBOARD_NOTICE)
        if cmd.verb == "scroll":  # "again" / "a little more" repeat it (instant.py)
            s.last_scroll = (s.clock.now(), cmd.args["dx"], cmd.args["dy"])
        at = reply.get("at")
        client_t = (
            float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and math.isfinite(at) else None
        )
        result = ExecResult(cmd, posted_t=s.clock.now(), posted_client_t=client_t)
        observed = reply.get("observed")
        if cmd.verb in ("open", "action") and s.mode == "drive" and isinstance(observed, dict):
            display = observed.get("opened_app")
            if isinstance(display, str) and display.isprintable() and len(display) <= 256:
                s.opened_app = display
                if "frontmost_app" in s.state:  # the next report may come after the next line
                    s.state["frontmost_app"] = display
                if cmd.verb == "open":
                    result.opened_app = display
            elif observed.get("open") == "folder":
                s.opened_app = "folder"  # shown by the file manager, whatever its name
        if cmd.verb in ("press", "type") and isinstance(observed, dict):
            names = (observed.get("keys_app"), observed.get("keys_app_after"))
            s.keys_apps = tuple(n for n in names if isinstance(n, str) and n.isprintable() and 0 < len(n) <= 256)
        if (steps := getattr(s, "steps", None)) is not None:  # the phone remote's step list
            steps.append((s.current, describe_command(cmd)[:160]))
        journal = getattr(s, "journal", None)
        dry = s.mode == "dry-run" or (isinstance(observed, dict) and observed.get("via") == "dry-run")
        if cmd.verb in MUTATING and journal is not None and not dry:
            # "undo that" (undo.py): what really ran, with the app and focus it ran in.
            journal.record(undo.entry_for(s, cmd, result.opened_app))
        return result

    async def web(self, cmd, frame, web):
        """An element line on a web page table: the browser extension acts on
        the element in the page (it re-reads it first and refuses a changed
        one with stale_target); `point #N` and drawings go to the client as
        the same line at the element's place."""
        s = self.s
        if cmd.verb not in WEB_ACTIONS:
            shown = web_show_line(cmd, frame)
            if shown is None:
                return ExecResult(
                    cmd, error=f"bad_command: on a web page, draw {draw.base_verb(cmd.verb)} at coordinates"
                )
            res = await self.execute(shown, frame)
            res.command = cmd
            return res
        n = cmd.args["el"]
        if n not in web.css:
            return ExecResult(cmd, error="stale_target")
        el = cmd.args["element"]
        decided = s.clock.now()
        await s.label("Working")
        if self.stopping():
            return ExecResult(cmd, error=STOPPED_BEFORE_SEND)
        with suppress(Exception):  # feedback only
            pad = 4
            box = dict(x=el["x"] - pad, y=el["y"] - pad, w=el["w"] + 2 * pad, h=el["h"] + 2 * pad)
            await s.emit("ink.draw", shape="circle", params=box, color=WEB_INK, ttl_ms=900)
        if self.stopping():
            return ExecResult(cmd, error=STOPPED_BEFORE_SEND)
        data = dict(table=web.ext_table, n=n, action=WEB_ACTIONS[cmd.verb], dry_run=s.mode == "dry-run")
        if cmd.verb == "el_type":
            data["text"] = cmd.args["text"]
        reply = await web.conn.request("act", timeout=WEB_ACT_TIMEOUT_S, **data)
        if not isinstance(reply, dict):
            return ExecResult(cmd, error="no acknowledgement from the browser extension")
        if reply.get("ok") is not True:
            error = reply.get("error") if isinstance(reply.get("error"), str) else ""
            return ExecResult(
                cmd, error=WEB_ERRORS.get(error) or f"browser_extension: {_clean_text(error) or 'failed'}"
            )
        acked = s.clock.now()
        if cmd.verb in MUTATING:
            s.acted.append((acked, cmd.verb, cmd.raw))
            s.action_times.append(dict(line=cmd.raw, frame_t=frame.t, decided_t=decided, posted_t=acked, acked_t=acked))
        return ExecResult(cmd, posted_t=acked)


# Client refusals the planner can work around. Nothing was posted for any of
# them, so another turn is safe. A safety denial, a failed post or anything
# unknown still stops the task, and so does every refusal in Drive mode, where
# the real pointer and keyboard are in play.
RECOVERY_HINTS = {
    "no_target_app": 'no app is receiving input yet. Write open "App name" for the app you need, or click '
    "inside one of its windows first; system-wide shortcuts such as Spotlight do not work here.",
    "open_not_found": "no app or folder has that name on this computer. Use the exact app name, open it in the "
    "browser if it is a website, or do the job in an app that is already open.",
    "off_target_app": "this session is limited to one app, so another app or a folder cannot be opened. Do the "
    "task inside the shared app, or tell the user with say what you need them to share.",
    "element_disabled": "that element is disabled right now. Look at the screenshot for what must happen first.",
    "off_target_element": "that element is not in the app you are working in. Use the elements listed this turn.",
    "action_app_missing": "that app is not installed on this Mac. Do the step another way, or tell the user with say.",
    "action_not_found": "the action found nothing by that name (a Shortcut, song, list, calendar, file or folder). "
    "Check the exact name on screen, or do the step by hand.",
    "action_invalid": "the client refused the action's values. Fix them, or do the step by hand.",
    "action_unknown": "this version of the app does not know that action. Do the step by hand.",
    "use_type": 'that is a list on a web page: choose an option with type #N "option text".',
    "not_editable": "that web page element takes no text: press it, or type into a text field.",
    "background_focus": "focusing that element would bring its app to the front, which Background mode never "
    "does. Click it by its position, or type into it with type #N; if it really needs focus, say so with say "
    "and ask the user to switch to Drive mode.",
}
# With the real pointer and keyboard these still end the job: input could land
# in an app nobody meant.
FAIL_CLOSED = {"no_target_app", "background_focus"}
MAX_RECOVERIES = 2  # refusals in a row before the task stops
FOCUS_REPORT_LAG_S = 1.2  # a client.state this long after a focus move reflects it


def _cmd_serial(cmd_id) -> int:
    """c_000000000012 -> 12; 0 for anything else (no command run yet)."""
    if isinstance(cmd_id, str) and cmd_id.startswith("c_") and cmd_id[2:].isdigit() and len(cmd_id) <= 24:
        return int(cmd_id[2:])
    return 0


def recoverable(error, mode):
    """The planner hint for a client refusal it may recover from, else None."""
    if not isinstance(error, str) or mode not in ("background", "drive", "dry-run"):
        return None
    code = error.split(":")[0].strip()
    return None if mode == "drive" and code in FAIL_CLOSED else RECOVERY_HINTS.get(code)


def client_to_session(at, frame):
    """A client-clock time on the session clock, offset by the newest frame
    (its client timestamp vs when it reached the brain; on loopback the
    upload time, a few ms, is the error). None without both."""
    client_ts = frame.meta.get("client_ts") if frame is not None else None
    if not isinstance(at, (int, float)) or not isinstance(client_ts, (int, float)):
        return None
    return at + (frame.t - client_ts)


async def ask_user(s, summary: str, cmd_id: str | None = None) -> bool:
    """Put one yes-or-no question to the user of session `s`. No answer
    within 60 seconds is a no."""
    key = uuid.uuid4().hex
    await s.label("Waiting for you")
    # The phone remote (phone/server.py) shows the open question and may
    # answer it like the app does: once, with the same yes or no.
    confirms = getattr(s, "confirms", None)
    if confirms is not None:
        confirms[key] = {"summary": summary, "deadline": time.monotonic() + 60}
    try:
        approved = await s.request(
            key, "confirm.request", 60, confirm_id=key, cmd_id=cmd_id, summary=summary, countdown_s=60
        )
    finally:
        if confirms is not None:
            confirms.pop(key, None)
    await s.label("Working")
    return approved is True


class SessionBrain(Brain):
    recording: Recording | None = None
    teaching: TeachRecorder | None = None  # teach mode: the user task's steps, with variables
    _recoveries = 0
    _first_turn = False  # this turn's line is the user's own words (Brain.first_line)
    stops_on_refused_line = False  # _dispatch below stops or recovers on each line

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if isinstance(self.executor, WireSink):
            self.executor.stopping = self._stopping

    async def may_spend(self):
        return await self.executor.s.may_spend(self)

    def frontmost_app(self):
        """The client's last report (client.state); None in Private mode when
        another app is in front, or before the first report."""
        name = self.executor.s.state.get("frontmost_app")
        return name if isinstance(name, str) else None

    def notes_app(self):
        """The target app when the session has one (input goes only there),
        else the app the client reports in front."""
        return self.executor.s.target_app or self.frontmost_app()

    def fixed_app(self):
        return self.executor.s.target_app

    def input_app(self):
        """The target app; in Background the app the last `open` or click
        named, since keys go there while another app may be in front."""
        s = self.executor.s
        if not s.target_app and s.mode == "background" and self._keys_to:
            return self._keys_to
        return self.notes_app()

    async def element_at(self, x, y, frame):
        """The element under a point of the client's screen and its app, from
        its accessibility tree: untrusted app text, read by the safety gate."""
        s = self.executor.s
        if "ax.at" not in s.capabilities or s.local:
            return None, None
        key = "ax_" + uuid.uuid4().hex
        reply = await s.request(key, "ax.query", AX_AT_TIMEOUT_S, query_id=key, x=int(x), y=int(y))
        if not isinstance(reply, dict):
            return None, None
        els = [e for e in reply.get("elements") or [] if isinstance(e, dict) and isinstance(e.get("role"), str)]
        app = reply.get("app")
        return (els[0] if els else None), (app if isinstance(app, str) and app.strip() else None)

    def _note_focus_moved(self):
        # Kept on the session, not this brain: each task (and each Insert)
        # gets a new brain, and the client's report may predate any of them.
        super()._note_focus_moved()
        s = self.executor.s
        s.focus_moved_t = self._focus_moved_t
        s.focus_moved_serial = s.serial

    def client_focus(self):
        """The focused element of the target app (the frontmost app without
        one) from the client's last client.state `ax_focus`: {role, title,
        context?}, where context is the title and text of the dialog around
        it. Untrusted app text, read only by the safety gate.

        None when the report may predate the last line that moved focus.
        `after_cmd` names the last command the client had run when it started
        reading focus; a focus-moving line with a later id makes the report
        stale however recently it arrived (a slow read reports old focus).
        A report without `after_cmd` counts only before any line moved focus.
        Also, a report counts only once it arrived FOCUS_REPORT_LAG_S after
        that line ran."""
        s = self.executor.s
        if getattr(s, "state_t", 0.0) < getattr(s, "focus_moved_t", 0.0) + FOCUS_REPORT_LAG_S:
            return None
        f = s.state.get("ax_focus")
        if not isinstance(f, dict):
            return None
        after = _cmd_serial(f.get("after_cmd"))
        if after < getattr(s, "focus_moved_serial", 0) or after > s.serial:
            # Older than the last focus move, or naming a command this
            # session never sent (c_999999999999): not a report to trust.
            return None
        role, title, context = (_clean_text(f.get(k)) for k in ("role", "title", "context"))
        if not role:
            return None
        el = {"role": role[:64]}
        if title:
            el["title"] = title
        if context:
            el["dialog"] = context
        return el

    async def _dispatch(self, cmd, timing, frame, assessment=None, plan=None):
        if cmd.verb == "point" or self.refuses(cmd):
            # Not sent to the client: the pointer lane returns lines, and each
            # one comes back through this method (cmd id, gate, client ack).
            # Guide mode refuses acting lines before they get a command id.
            return await Brain._dispatch(self, cmd, timing, frame, assessment, plan)
        s = self.executor.s
        if (self.interrupted.is_set() or self.killswitch.stopped) and not self._releasing:
            self._not_run(cmd)
            if assessment:
                assessment.cancel()
            return
        if self.refuses_draw(cmd, timing, assessment):
            return  # over a limit or not drawable on this client: no command id, the run goes on
        if self.refuses_action(cmd, timing, assessment):
            return  # this client runs no app actions: no command id, the run goes on
        if self.skips_past_stroke_limit(cmd, timing, assessment):
            return  # past this turn's mouse-drawing limit: no command id, the run goes on next turn
        if not s.local:
            self.executor.held.keys = list(s.state.get("held", []))
        s.serial += 1
        s.cmd_id = f"c_{s.serial:012d}"
        # Where the line will act, so the overlay can fly there while the gate
        # decides (feedback only: nothing is posted before the gate allows it,
        # and a denied or stopped line never reaches the client).
        preview = target(cmd, frame) if cmd.verb in MUTATING and cmd.verb != "copy" and s.mode != "guide" else None
        cmd_id = s.cmd_id
        if preview:
            await s.emit("computer.safety.started", cmd_id=cmd_id, target=preview, frame_seq=frame.seq)
        else:
            await s.emit("computer.safety.started", cmd_id=cmd_id)
        try:
            await super()._dispatch(cmd, timing, frame, assessment, plan)
        finally:
            if preview and s.sent_cmd_id != cmd_id:
                # It showed where it would act but never went out (blocked,
                # declined, stale target, repeat guard, stopped): the client
                # takes the overlay back instead of leaving it on that target.
                with suppress(Exception):
                    await s.emit("computer.safety.finished", cmd_id=cmd_id, withdrawn=True)
        timing.extra["cmd_id"] = s.cmd_id
        await self.report(timing)
        if timing.extra.get("repeat_skipped") or timing.extra.get("skipped"):
            # The repeat guard skipped it, or a stop landed while it was gated
            # and it was never sent: the stop or interrupt already in force
            # decides what happens next.
            return
        error = timing.extra.get("error")
        if error and (cmd.verb in draw.ALL_DRAW_VERBS or cmd.verb in READS_ITS_FRAME):
            # A drawing the client could not show (over a password field, too
            # many on screen, drawing paused), or an inspect the client failed:
            # the model gets the feedback line, nothing was acted on, the run
            # goes on. Interrupting here dropped the turn's `done` (public #938).
            return
        if error or timing.extra.get("verdict") == "deny":
            self._done_summary = None
            # A previous click may have succeeded. Its screen cannot verify the refused step.
            self._refused_turn = True
            self.interrupt("command rejected")
            if error == "stale_target":
                if not await s.ring.wait_for(lambda f: f.seq > frame.seq, 5):
                    self.killswitch.trigger("no fresh frame")
            elif (hint := recoverable(error, self._recovery_mode(error))) and self._recoveries < MAX_RECOVERIES:
                # The client refused the line and posted nothing: tell the
                # planner why and let it try another way on the next turn.
                self._recoveries += 1
                self._went_wrong = True
                self.feedback.append(f"{cmd.raw} did not run ({error.split(':')[0]}): {hint}")
            else:
                self.killswitch.trigger(plain.NOT_ALLOWED.get(error) or "command failed or denied")
        elif cmd.verb == "note":
            await s.publish_tasks()
        elif cmd.verb in MUTATING:
            self._recoveries = 0
            recorders = [r for r in (self.recording, self.teaching) if r is not None]
            if recorders and timing.extra.get("verdict") in ("allow", "confirm"):
                hit = None
                if cmd.verb in COORD_VERBS:
                    x, y = ("x1", "y1") if cmd.verb == "drag" else ("x", "y")
                    hit = self._hit(cmd.args[x], cmd.args[y])
                for r in recorders:
                    r.acknowledge(cmd, hit)

    def _recovery_mode(self, error):
        """A name in the user's own first words (first_line) that is no app
        was misheard or is a website. Nothing was posted: in Drive mode, too,
        the planner sorts it out."""
        mode = self.executor.s.mode
        return "background" if self._first_turn and mode == "drive" and error == "open_not_found" else mode

    async def report(self, timing):
        c = timing.clocks()
        await self.executor.s.emit(
            "clock.report",
            cmd_id=timing.extra["cmd_id"],
            obs=c["observation"],
            net=c["transport"],
            inf=c["inference"],
            line=c["line"],
            disp=c["dispatch"],
            app=c["app_response"],
            fb=c["feedback"],
        )

    async def report_updates(self):
        """Re-send clocks that gained app response or feedback since."""
        for t in self.timings:
            if t.app_response_t is not None and t.extra.get("reported") != (
                t.app_response_t,
                t.feedback_t,
            ):
                await self.report(t)
                t.extra["reported"] = (t.app_response_t, t.feedback_t)

    async def _turn(self, turn):
        self._first_turn = bool(self.first_line)
        result = await super()._turn(turn)
        await self.report_updates()
        return result

    async def run(self, task):
        result = await super().run(task)
        await self.report_updates()
        return result

    async def raw(self, lines, frame=None):
        """frame: stands in when there is no picture, for lines that name no
        place on the screen."""
        frame = self.ring.newest() or frame
        if not frame or not lines:
            raise ValueError("need a frame and at least one command")
        table = self.elements.for_frame(frame.width, frame.height) if self.elements else None
        commands = [parse_line(line, width=frame.width, height=frame.height, elements=table) for line in lines]
        if any(not isinstance(c, Command) or "\n" in line or "\r" in line for c, line in zip(commands, lines)):
            raise ValueError("invalid command batch")
        self.task = "Direct commands"
        with self.acting():
            try:
                for i, cmd in enumerate(commands, 1):
                    t = self.clock.now()
                    await self._dispatch(cmd, ActionTiming(1, i, cmd.raw, frame.t, t, t, t, t), frame)
                    last = self.timings[-1].extra
                    if self.interrupted.is_set() or last["verdict"] == "deny" and not last.get("soft"):
                        break
            finally:
                # MCP act, Live act and Insert end here, and the caller then goes
                # back to Listening: never leave the mouse button down.
                await self._let_go_bounded("direct commands ended")
        return self.confirmed

    async def _release_after_stalled_move(self):
        """The move back stalled: send `release mouse` without waiting for
        its acknowledgement. The client runs lines in order, so the button
        goes up after the move, where it went down."""
        s = self.executor.s
        frame = self.ring.newest()
        if s.local or frame is None:
            return
        s.serial += 1
        s.cmd_id = f"c_{s.serial:012d}"
        item = dict(cmd_id=s.cmd_id, line="release mouse", seq=frame.seq, frame_seq=frame.seq, mode=s.mode)
        await s.emit("computer.commands", cmds=[item])
