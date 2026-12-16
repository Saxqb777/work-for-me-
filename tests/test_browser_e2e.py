"""End to end: Chromium with the unpacked extension (clients/browser-extension),
paired through its own popup with a real brain endpoint, reading and acting on
a local form (tests/browser_e2e/form.html).

Needs node with Playwright and its Chromium; skipped without them, unless
WORKFORME_BROWSER_E2E=1 says they must be there.
"""

import asyncio
import functools
import http.server
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

import pytest
from websockets.asyncio.server import serve as listen

from workforme.browser import bridge as bridge_mod
from workforme.browser.bridge import BrowserBridge
from workforme.browser.page import build_table
from workforme.browser.store import BrowserStore
from workforme.server import origin_policy
from workforme.types import Frame

ROOT = Path(__file__).resolve().parents[1]
EXTENSION = ROOT / "clients" / "browser-extension"
HERE = Path(__file__).resolve().parent / "browser_e2e"
SECRETS = ("hunter2-secret", "hunter3-secret", "4111111111111111")


def _playwright() -> bool:
    node = shutil.which("node")
    if not node:
        return False
    probe = subprocess.run([node, "-e", "require('playwright')"], capture_output=True, cwd=HERE, timeout=30)
    return probe.returncode == 0


REQUIRED = os.environ.get("WORKFORME_BROWSER_E2E") == "1"
if not REQUIRED and not _playwright():
    pytest.skip(
        "node with Playwright is not installed (WORKFORME_BROWSER_E2E=1 to require it)", allow_module_level=True
    )


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def by_name(snap, name):
    found = [e for e in snap["elements"] if e.get("name") == name]
    return found[0] if found else None


def test_extension_reads_acts_revalidates_and_never_sees_passwords(tmp_path):
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(HERE)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    form = f"http://127.0.0.1:{httpd.server_address[1]}/form.html"
    store = BrowserStore.in_data_dir(tmp_path / "data")
    bridge = BrowserBridge(store)

    async def route(ws):
        await bridge.handler(ws) if ws.request.path == bridge_mod.PATH else await ws.close(1008)

    async def run():
        async with listen(route, "127.0.0.1", 0, process_request=origin_policy) as server:
            port = server.sockets[0].getsockname()[1]
            code, _ = store.start_pairing()
            proc = await asyncio.create_subprocess_exec(
                "node",
                str(HERE / "drive.js"),
                str(EXTENSION),
                str(port),
                code,
                form,
                str(tmp_path / "profile"),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                cwd=str(HERE),
            )
            try:
                async with asyncio.timeout(60):
                    ready = json.loads(await proc.stdout.readline())
                assert ready.get("ready"), ready
                assert ready["status"] == "Connected"
                assert [d["name"] for d in store.status()["devices"]] != []  # paired, the token stored hashed
                conn = next(iter(bridge.connections.values()))

                async def snapshot(text=False):
                    snap = (
                        await conn.request("snapshot", timeout=5, text=text)
                        if text
                        else await conn.request("snapshot", timeout=5)
                    )
                    assert snap and snap["ok"], snap
                    return snap

                async def act(snap, name, action, **kw):
                    el = by_name(snap, name)
                    assert el, (name, [e.get("name") for e in snap["elements"]])
                    return await conn.request("act", timeout=5, table=snap["table"], n=el["n"], action=action, **kw)

                # Read: the visible controls, never a password field or a card number.
                snap = await snapshot(text=True)
                names = [e.get("name") for e in snap["elements"]]
                for want in ("Email", "Plan", "I agree", "Save", "Rename save", "Card number", "Unavailable"):
                    assert want in names, names
                for never in ("Password", "Shown password", "Hidden", "Covered"):
                    assert never not in names, names
                raw = json.dumps(snap)
                assert not any(secret in raw for secret in SECRETS)
                assert "value" not in by_name(snap, "Card number")
                assert by_name(snap, "Plan")["value"] == "Free" and by_name(snap, "I agree")["value"] == "unchecked"
                assert by_name(snap, "Unavailable")["enabled"] is False
                assert snap["tab"]["url"] == form and "Echo: none" in snap["text"]

                # The brain's own table for it: AX roles, frame pixels, the same ids.
                win = snap["window"]
                displays = {
                    1: {"origin": [win["left"], win["top"]], "width_pt": win["width"], "height_pt": win["height"]}
                }
                table, css = build_table(
                    snap, Frame(b"", win["width"], win["height"], 0.0, seq=1, meta={"display": 1}), displays, "web1-1"
                )
                lines = "\n".join(table.lines())
                assert 'textfield "Email"' in lines and 'button "Save"' in lines and "Password" not in lines

                # Act: type (the page sees input events), choose an option, check a box, press.
                assert (await act(snap, "Email", "type", text="sam@example.com"))["ok"]
                assert (await act(snap, "Plan", "type", text="Pro"))["ok"]
                assert (await act(snap, "I agree", "press"))["ok"]
                assert (await act(snap, "Save", "press"))["ok"]
                after = await snapshot(text=True)
                assert (
                    by_name(after, "Email")["value"] == "sam@example.com" and "Echo: sam@example.com" in after["text"]
                )
                assert by_name(after, "Plan")["value"] == "Pro" and by_name(after, "I agree")["value"] == "checked"
                assert "Saved 1" in after["text"]
                refused = await act(after, "Unavailable", "press")
                assert refused == {"ok": False, "error": "element_disabled"} or refused["error"] == "element_disabled"
                assert (await act(after, "Plan", "press"))["error"] == "use_type"
                assert (await act(after, "Save", "type", text="x"))["error"] == "not_editable"

                # Revalidate: an element that changed since the read is stale, never acted on.
                assert (await act(after, "Rename save", "press"))["ok"]
                stale = await act(after, "Save", "press")
                assert stale["ok"] is False and stale["error"] == "stale_target"
                fresh = await snapshot(text=True)
                assert "Saved 1" in fresh["text"] and by_name(fresh, "Save draft")
                gone = await conn.request("act", timeout=5, table="999.t1", n=1, action="press")
                assert gone["error"] == "stale_target"

                # Dry run: checks the element, changes nothing.
                assert (await act(fresh, "Save draft", "press", dry_run=True))["ok"]
                assert "Saved 1" in (await snapshot(text=True))["text"]

                # A field that turned into a password field is never typed into.
                assert (await act(fresh, "Hide email", "press"))["ok"]
                secret = await act(fresh, "Email", "type", text="more")
                assert secret["ok"] is False and secret["error"] == "secure_field"
                last = await snapshot()
                assert by_name(last, "Email") is None and not any(s in json.dumps(last) for s in SECRETS + ("more",))
            finally:
                if proc.returncode is None:
                    proc.stdin.write(b"quit\n")
                    await proc.stdin.drain()
                    try:
                        async with asyncio.timeout(15):
                            await proc.wait()
                    except TimeoutError:
                        proc.kill()

    try:
        asyncio.run(run())
    finally:
        httpd.shutdown()
