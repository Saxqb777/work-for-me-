"""The phone remote: a small HTTPS page on the home network where the owner
types or dictates a job, watches its steps and answers confirmations.

Off by default. When the owner turns it on (`workforme phone enable` or the
app), the brain listens on the Mac's private LAN address only, and turns it
off again after IDLE_OFF_S without use.

Every request:
- comes from a private, link-local or loopback address, else 403;
- names this server in Host, else 421 (DNS rebinding);
- is rate-limited per address; repeated bad tokens lock the address out.
API requests also carry `Authorization: Bearer <device token>`. No cookies
are used, so another site cannot make a phone's browser send a request
that counts (no CSRF), and POSTs must be JSON from this page's own origin.
No CORS headers are sent. The screen is never sent unless the owner turned
the preview on, on the Mac. A confirmation answered here counts exactly like
one answered on the Mac: nothing here approves anything by itself.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import logging
import os
import socket
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from ..jsonstore import JsonStore, StoreError
from . import tls
from .store import PhoneError, PhoneStore

log = logging.getLogger("workforme.phone")

MAX_BODY = 4096
MAX_TASK_CHARS = 500
POLL_S = 1.0  # how often the controller checks phone.json (a stat)
TOUCH_EVERY_S = 60.0  # write last_used at most this often
BAD_AUTH_LIMIT = 10  # bad tokens from one address within BAD_AUTH_WINDOW_S...
BAD_AUTH_WINDOW_S = 10 * 60
LOCKOUT_S = 10 * 60  # ...lock it out this long
STATUS_NAME = "phone-status.json"

ALLOWED_NETS = [
    ipaddress.ip_network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8",
              "::1/128", "fe80::/10", "fc00::/7")
]  # fmt: skip


def private_address(host: str | None) -> bool:
    """A home-network (or this Mac's own) address: never a public one."""
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in net for net in ALLOWED_NETS)


def lan_address() -> str | None:
    """This Mac's private IPv4 address on the home network, or None. A UDP
    socket "connected" to a private address sends nothing; the OS only picks
    the interface it would use."""
    for probe in ("192.168.0.1", "10.0.0.1", "172.16.0.1"):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((probe, 9))
            ip = s.getsockname()[0]
        except OSError:
            continue
        finally:
            s.close()
        if private_address(ip) and not ipaddress.ip_address(ip).is_loopback:
            return ip
    return None


class Bucket:
    """Token bucket per address: `rate` per second, up to `burst`."""

    def __init__(self, rate: float, burst: float, clock=time.monotonic):
        self.rate, self.burst, self.clock = rate, burst, clock
        self.state: dict[str, tuple[float, float]] = {}

    def take(self, key: str) -> bool:
        now = self.clock()
        tokens, then = self.state.get(key, (self.burst, now))
        tokens = min(self.burst, tokens + (now - then) * self.rate)
        if len(self.state) > 1000:  # bounded: forget the oldest addresses
            for k in sorted(self.state, key=lambda k: self.state[k][1])[:500]:
                del self.state[k]
        if tokens < 1:
            self.state[key] = (tokens, now)
            return False
        self.state[key] = (tokens - 1, now)
        return True


@dataclass
class Remote:
    """What the page talks to: the hub (sessions), the store, and this
    server's own origin."""

    hub: object
    store: PhoneStore
    host: str
    port: int
    clock: object = time.monotonic
    api: Bucket = None
    pairing: Bucket = None
    bad: dict = field(default_factory=dict)  # address -> [times of bad tokens]
    locked: dict = field(default_factory=dict)  # address -> locked out until
    touched: dict = field(default_factory=dict)  # device id -> last write

    def __post_init__(self):
        self.api = self.api or Bucket(8, 40, self.clock)
        self.pairing = self.pairing or Bucket(5 / 60, 5, self.clock)

    @property
    def origin(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"https://{host}:{self.port}"

    def session(self):
        from ..server.scheduler import pick_session

        return pick_session(getattr(self.hub, "sessions", ()))


# ---------------------------------------------------------------- responses
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; "
        "manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}


def secure(resp: Response) -> Response:
    for k, v in SECURITY_HEADERS.items():
        resp.headers[k] = v
    return resp


def refuse(status: int, message: str) -> Response:
    return secure(JSONResponse({"ok": False, "error": message}, status_code=status))


def ok(**data) -> Response:
    return secure(JSONResponse({"ok": True, **data}))


def _static(name: str) -> bytes:
    return resources.files("workforme.phone").joinpath("page", name).read_bytes()


STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/manifest.json": ("manifest.json", "application/manifest+json"),
}


# ------------------------------------------------------------------ checks
def _client(request: Request) -> str:
    return request.client.host if request.client else ""


async def _check(remote: Remote, request: Request, *, auth: bool, post: bool):
    """(device or None, json body or None, refusal Response or None)."""
    ip = _client(request)
    if not private_address(ip):
        return None, None, refuse(403, "only devices on your home network")
    host = request.headers.get("host", "")
    if host not in (f"{remote.host}:{remote.port}", f"[{remote.host}]:{remote.port}"):
        return None, None, refuse(421, "wrong host")
    now = remote.clock()
    if remote.locked.get(ip, 0) > now:
        return None, None, refuse(429, "too many wrong tokens; try again later")
    if not remote.api.take(ip):
        return None, None, refuse(429, "slow down")
    body = None
    if post:
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            return None, None, refuse(415, "send JSON")
        origin = request.headers.get("origin")
        if origin is not None and origin != remote.origin:
            return None, None, refuse(403, "wrong origin")
        if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            return None, None, refuse(403, "wrong origin")
        raw = await request.body()
        if len(raw) > MAX_BODY:
            return None, None, refuse(413, "too big")
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return None, None, refuse(400, "not JSON")
        if not isinstance(body, dict):
            return None, None, refuse(400, "not a JSON object")
    device = None
    if auth:
        header = request.headers.get("authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else None
        device = remote.store.device_for(token)
        if device is None:
            seen = [t for t in remote.bad.get(ip, []) if now - t < BAD_AUTH_WINDOW_S] + [now]
            remote.bad[ip] = seen
            if len(seen) >= BAD_AUTH_LIMIT:
                remote.locked[ip] = now + LOCKOUT_S
                remote.bad.pop(ip, None)
            return None, None, refuse(401, "this phone is not paired")
        if now - remote.touched.get(device["id"], -1e9) >= TOUCH_EVERY_S:
            remote.touched[device["id"]] = now
            remote.store.touch(device["id"])
    return device, body, None


# ------------------------------------------------------------------- state
def _confirm(s) -> dict | None:
    confirms = getattr(s, "confirms", None) or {}
    for key, c in list(confirms.items()):
        if key in s.pending:
            left = max(0, int(c["deadline"] - time.monotonic()))
            return {"id": key, "summary": c["summary"][:300], "seconds_left": left}
    return None


def snapshot(remote: Remote) -> dict:
    s = remote.session()
    try:
        preview = remote.store.state()["preview"]
    except StoreError:
        preview = False
    if s is None:
        return {"connected": False, "label": "Not connected", "mode": None, "busy": False, "tasks": [],
                "steps": [], "confirm": None, "preview": preview}  # fmt: skip
    tasks = []
    for t in list(s.tasks.list())[-8:][::-1]:
        d = s.describe(t)
        tasks.append({"id": d["task_id"], "title": d["title"][:200], "state": d["state"],
                      "note": (d["notes"] or [""])[-1][:300]})  # fmt: skip
    current = s.current if s.current is not None else (tasks[0]["id"] if tasks else None)
    steps = [line for task_id, line in getattr(s, "steps", ()) if task_id == current][-40:]
    return {
        "connected": True,
        "label": s.status,
        "mode": s.mode,
        "busy": bool(s.turn_busy()),
        "tasks": tasks,
        "current": current,
        "steps": steps,
        "confirm": _confirm(s),
        "preview": preview,
    }


# ---------------------------------------------------------------- endpoints
def make_app(remote: Remote) -> Starlette:
    async def page(request: Request):
        ip = _client(request)
        if not private_address(ip):
            return refuse(403, "only devices on your home network")
        if not remote.api.take(ip):
            return refuse(429, "slow down")
        name, kind = STATIC[request.url.path]
        return secure(Response(_static(name), media_type=kind))

    async def pair(request: Request):
        _, body, no = await _check(remote, request, auth=False, post=True)
        if no:
            return no
        if not remote.pairing.take(_client(request)):
            return refuse(429, "too many tries; wait a minute")
        try:
            device, token = remote.store.pair(body.get("code"), body.get("name"))
        except PhoneError as exc:
            return refuse(403, str(exc))
        return ok(token=token, device={"id": device["id"], "name": device["name"]})

    async def state(request: Request):
        device, _, no = await _check(remote, request, auth=True, post=False)
        if no:
            return no
        return ok(device={"id": device["id"], "name": device["name"]}, **snapshot(remote))

    async def task(request: Request):
        _, body, no = await _check(remote, request, auth=True, post=True)
        if no:
            return no
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            return refuse(400, "say what to do")
        text = " ".join(text.split())
        if len(text) > MAX_TASK_CHARS or not text.isprintable():
            return refuse(400, f"one line of plain text, at most {MAX_TASK_CHARS} characters")
        s = remote.session()
        if s is None:
            return refuse(409, "Work For Me is not connected on the Mac")
        if s.turn_busy() or s.pending:
            return refuse(409, "Work For Me is busy; stop it first or wait")
        try:
            started = await s.start(text, user=True)
        except Exception as exc:  # MissingKey, DryRunOnly, a refused routine...
            return refuse(409, str(exc)[:300] or type(exc).__name__)
        return ok(task_id=started.get("task_id") if isinstance(started, dict) else None)

    async def stop(request: Request):
        _, _, no = await _check(remote, request, auth=True, post=True)
        if no:
            return no
        s = remote.session()
        if s is not None:
            await s.stop()
        return ok()

    async def confirm(request: Request):
        _, body, no = await _check(remote, request, auth=True, post=True)
        if no:
            return no
        s = remote.session()
        key, approved = body.get("id"), body.get("approved")
        confirms = getattr(s, "confirms", None) or {}
        if s is None or not isinstance(key, str) or key not in confirms or key not in s.pending:
            return refuse(409, "that question is no longer waiting")
        if not isinstance(approved, bool):
            return refuse(400, "approved must be true or false")
        s.resolve(key, approved)
        return ok()

    async def unpair(request: Request):
        device, _, no = await _check(remote, request, auth=True, post=True)
        if no:
            return no
        with contextlib.suppress(PhoneError):
            remote.store.revoke(device["id"])
        return ok()

    async def preview(request: Request):
        _, _, no = await _check(remote, request, auth=True, post=False)
        if no:
            return no
        try:
            on = remote.store.state()["preview"]
        except StoreError:
            on = False
        if not on:
            return refuse(403, "the preview is off; turn it on on the Mac")
        s = remote.session()
        frame = s.ring.newest() if s is not None else None
        if frame is None:
            return refuse(404, "no screen yet")
        return secure(Response(frame.jpeg, media_type="image/jpeg"))

    routes = [Route(path, page, methods=["GET"]) for path in STATIC]
    routes += [
        Route("/api/pair", pair, methods=["POST"]),
        Route("/api/state", state, methods=["GET"]),
        Route("/api/task", task, methods=["POST"]),
        Route("/api/stop", stop, methods=["POST"]),
        Route("/api/confirm", confirm, methods=["POST"]),
        Route("/api/unpair", unpair, methods=["POST"]),
        Route("/api/preview", preview, methods=["GET"]),
    ]

    app = Starlette(routes=routes)

    async def guarded(scope, receive, send):
        # Unknown paths and methods get the same headers as everything else.
        if scope["type"] == "http":
            ip = (scope.get("client") or ("", 0))[0]
            if not private_address(ip):
                await refuse(403, "only devices on your home network")(scope, receive, send)
                return
        await app(scope, receive, send)

    return guarded


# --------------------------------------------------------------- controller
class Status(JsonStore):
    LABEL = "phone status"


class PhoneController:
    """Starts the HTTPS server while phone.json says on, stops it when off,
    and turns it off after IDLE_OFF_S without use. Never stops the brain."""

    def __init__(self, hub, data_dir: str | Path, *, host: str | None = None, now=None):
        self.hub = hub
        self.data_dir = Path(data_dir).expanduser()
        self.store = PhoneStore.in_data_dir(self.data_dir)
        self.status = Status(self.data_dir / STATUS_NAME)
        self.fixed_host = host
        self._now = now or (lambda: datetime.now(timezone.utc))
        self.server = None
        self.task: asyncio.Task | None = None
        self.listening: tuple[str, int] | None = None
        self.error: str | None = None

    def _write_status(self, fingerprint: str | None = None) -> None:
        url = None
        if self.listening:
            host, port = self.listening
            url = f"https://{host}:{port}/"
        try:
            with self.status.locked():
                self.status.write_raw(
                    {
                        "listening": self.listening is not None,
                        "url": url,
                        "fingerprint": fingerprint,
                        "error": self.error,
                        "pid": os.getpid(),
                    }  # fmt: skip
                )
        except (OSError, StoreError):
            pass

    async def start(self, port: int) -> None:
        import uvicorn

        host = self.fixed_host or lan_address()
        if host is None:
            self.error = "no home network found: connect the Mac to your Wi-Fi"
            self._write_status()
            return
        cert, key, fp = tls.ensure(self.data_dir, host)
        sock = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
            sock.listen(16)
            sock.setblocking(False)
        except OSError as exc:
            sock.close()
            self.error = f"could not listen on {host}:{port}: {exc.strerror or exc}"
            self._write_status()
            return
        remote = Remote(self.hub, self.store, host, port)

        class Server(uvicorn.Server):
            def capture_signals(self):  # the brain keeps its own signal handlers
                return contextlib.nullcontext()

        config = uvicorn.Config(
            make_app(remote), ssl_certfile=str(cert), ssl_keyfile=str(key), log_level="warning",
            access_log=False, lifespan="off", proxy_headers=False, server_header=False, date_header=False,
            timeout_keep_alive=20, limit_concurrency=32,
        )  # fmt: skip
        self.server = Server(config)
        self.task = asyncio.create_task(self.server.serve(sockets=[sock]), name="phone remote")
        self.listening = (host, port)
        self.error = None
        self._write_status(fp)
        log.warning("phone remote listening on https://%s:%d/ (certificate %s)", host, port, fp)

    async def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True
        if self.task is not None:
            with contextlib.suppress(Exception, asyncio.CancelledError):
                async with asyncio.timeout(5):
                    await self.task
            if not self.task.done():
                self.task.cancel()
        self.server = self.task = self.listening = None
        self._write_status()

    async def step(self) -> None:
        try:
            if self.store.idle_off(self._now()):
                log.warning("phone remote turned off: unused for a while")
            data = self.store.state()
        except StoreError as exc:
            log.warning("phone.json unreadable: %s", exc)
            data = {"enabled": False, "port": None}
        want = data["enabled"]
        if self.task is not None and self.task.done():  # it ended by itself
            self.server = self.task = self.listening = None
        if want and self.listening and self.listening[1] != data["port"]:
            await self.stop()
        if want and self.listening is None:
            await self.start(data["port"])
        elif not want:
            self.error = None
            if self.listening is not None:
                await self.stop()

    async def run(self) -> None:
        seen = object()
        last = 0.0
        try:
            while True:
                stamp = self.store.stamp()
                if stamp != seen or time.monotonic() - last >= 30:
                    seen, last = stamp, time.monotonic()
                    try:
                        await self.step()
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        log.exception("phone remote step failed")
                    seen = self.store.stamp()
                await asyncio.sleep(POLL_S)
        finally:
            await self.stop()


def read_status(data_dir: str | Path) -> dict:
    """The running brain's phone-status.json, if that brain is alive."""
    st = Status(Path(data_dir).expanduser() / STATUS_NAME)
    try:
        data = st.read_raw()
    except StoreError:
        return {}
    pid = data.get("pid")
    if type(pid) is not int:
        return {}
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return {}
    except PermissionError:
        pass
    return data
