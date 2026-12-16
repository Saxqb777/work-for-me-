"""`workforme schedules` and `workforme phone`: the optional features the app
switches on and off. Both follow `workforme notes`: plain lines for people,
and with --json one ASCII JSON object for WorkForMe.app, exit 0 when the
action worked. They only edit files in the data dir; a running brain picks
the change up within a second or two."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone


def add_parsers(sub) -> None:
    sch = sub.add_parser("schedules", help="scheduled tasks (off until enabled): every weekday at 9, in 20 minutes...")
    sch.add_argument("--config", help="TOML config path")
    sch.add_argument("--json", action="store_true", help="one JSON object (WorkForMe.app reads it)")
    ssub = sch.add_subparsers(dest="schedules_cmd")
    ssub.add_parser("list", help="show every schedule (the default)")
    sa = ssub.add_parser("add", help='add one: workforme schedules add "every weekday at 9, clear my inbox"')
    sa.add_argument("phrase")
    for name, what in (
        ("remove", "delete a schedule"),
        ("pause", "keep a schedule but stop running it"),
        ("resume", "run a paused schedule again"),
        ("run-now", "run a schedule once now (when Work For Me is idle)"),
    ):
        ssub.add_parser(name, help=what).add_argument("id")
    ssub.add_parser("enable", help="turn scheduled tasks on")
    ssub.add_parser("disable", help="turn scheduled tasks off (schedules are kept)")
    ssub.add_parser("clear", help="delete every schedule and turn the feature off")
    sch.set_defaults(func=cmd_schedules)

    ph = sub.add_parser("phone", help="the phone remote (off until enabled): a page on your home Wi-Fi")
    ph.add_argument("--config", help="TOML config path")
    ph.add_argument("--json", action="store_true", help="one JSON object (WorkForMe.app reads it)")
    psub = ph.add_subparsers(dest="phone_cmd")
    psub.add_parser("status", help="on or off, the address, the paired phones (the default)")
    psub.add_parser("enable", help="turn the phone remote on (it turns itself off after 30 minutes unused)")
    psub.add_parser("disable", help="turn it off now")
    psub.add_parser("pair", help="show a one-time code to pair a phone (good for 5 minutes)")
    psub.add_parser("revoke", help="unpair one phone").add_argument("id")
    psub.add_parser("revoke-all", help="unpair every phone")
    pv = psub.add_parser("preview", help="let paired phones see the screen (off by default)")
    pv.add_argument("state", choices=["on", "off"])
    pp = psub.add_parser("port", help="the port to listen on (default 8766)")
    pp.add_argument("port", type=int)
    ph.set_defaults(func=cmd_phone)


def _config(args):
    from .cli import _config_from_args

    return _config_from_args(args)


def _print(out: dict) -> None:
    print(json.dumps(out, ensure_ascii=True))


# ------------------------------------------------------------------ schedules
def cmd_schedules(args) -> int:
    from .config import ConfigError
    from .jsonstore import StoreError
    from .schedules import Schedules, local_zone_name, public

    as_json = getattr(args, "json", False)
    try:
        cfg = _config(args)
    except ConfigError as exc:
        if not as_json:
            raise
        message = (
            f"The brain's config file has an error, so schedules cannot be read or changed until it is fixed: {exc}"
        )
        _print({"ok": False, "error": message, "enabled": False, "zone": None, "item": None, "items": []})
        return 2
    store = Schedules.in_data_dir(cfg.data_dir)
    now = datetime.now(timezone.utc)
    zone = local_zone_name()
    out = {"ok": True, "error": None, "enabled": False, "zone": zone, "item": None, "items": []}
    cmd = args.schedules_cmd or "list"
    try:
        match cmd:
            case "add":
                out["item"] = public(store.add(args.phrase, now, zone))
            case "remove":
                out["item"] = public(store.remove(args.id))
            case "pause" | "resume":
                out["item"] = public(store.pause(args.id, cmd == "pause", now))
            case "run-now":
                out["item"] = public(store.request_run(args.id))
            case "enable" | "disable":
                store.set_enabled(cmd == "enable", now)
            case "clear":
                store.clear()
    except StoreError as exc:
        out.update(ok=False, error=str(exc))
    try:
        state = store.state()  # what is stored now, also after a refused change
        out["enabled"] = state["enabled"]
        out["items"] = [public(it) for it in state["items"]]
    except StoreError as exc:
        out.update(ok=False, error=out["error"] or str(exc))
    if as_json:
        _print(out)
        return 0 if out["ok"] else 1
    if not out["ok"]:
        print(f"error: {out['error']}", file=sys.stderr)
        return 2
    _show_schedules(cmd, out, store.path)
    return 0


def _local(iso: str | None) -> str:
    if not iso:
        return "-"
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%a %d %b %H:%M")
    except ValueError:
        return iso


def _show_schedules(cmd: str, out: dict, path) -> None:
    it = out["item"]
    if cmd == "add":
        print(f"added {it['id']}: {it['when']}: {it['task']} (next {_local(it['next'])})")
    elif cmd in ("remove", "pause", "resume", "run-now"):
        verb = {"remove": "removed", "pause": "paused", "resume": "resumed", "run-now": "will run now"}[cmd]
        print(f"{it['id']} {verb}: {it['task']}")
    elif cmd in ("enable", "disable"):
        print(f"scheduled tasks are {'on' if out['enabled'] else 'off'}")
    elif cmd == "clear":
        print("removed every schedule; scheduled tasks are off")
    else:
        if not out["items"]:
            print('no schedules yet: workforme schedules add "every weekday at 9, clear my inbox"')
        for it in out["items"]:
            state = "paused" if it["paused"] else f"next {_local(it['next'])}"
            print(f"{it['id']}  {it['when']}  ({state})  {it['task']}")
            if it["last"]:
                print(f"        last: {it['last']['outcome']} {_local(it['last']['at'])} {it['last']['detail']}")
        print(f"scheduled tasks are {'on' if out['enabled'] else 'off'} (stored in {path})")
        if not out["enabled"] and out["items"]:
            print("note: nothing runs until you turn them on: workforme schedules enable")


# ---------------------------------------------------------------------- phone
def cmd_phone(args) -> int:
    from .config import ConfigError
    from .jsonstore import StoreError
    from .phone import tls
    from .phone.server import lan_address, read_status
    from .phone.store import CODE_TTL_S, PhoneStore, public

    as_json = getattr(args, "json", False)
    empty = {"ok": False, "enabled": False, "preview": False, "port": None, "listening": False, "url": None,
             "fingerprint": None, "pair_code": None, "pair_url": None, "pairing_expires": None, "devices": [],
             "last_used": None, "brain_error": None}  # fmt: skip
    try:
        cfg = _config(args)
    except ConfigError as exc:
        if not as_json:
            raise
        message = (
            f"The brain's config file has an error, so the phone remote cannot be changed until it is fixed: {exc}"
        )
        _print({**empty, "error": message})
        return 2
    store = PhoneStore.in_data_dir(cfg.data_dir)
    out = {**empty, "ok": True, "error": None}
    cmd = args.phone_cmd or "status"
    code = None
    try:
        match cmd:
            case "enable" | "disable":
                store.set_enabled(cmd == "enable")
            case "pair":
                code = store.start_pairing()
            case "revoke":
                store.revoke(args.id)
            case "revoke-all":
                store.revoke_all()
            case "preview":
                store.set_preview(args.state == "on")
            case "port":
                store.set_port(args.port)
    except StoreError as exc:
        out.update(ok=False, error=str(exc))
    try:
        out.update(public(store.state()))
    except StoreError as exc:
        out.update(ok=False, error=out["error"] or str(exc))
    running = read_status(cfg.data_dir)
    if out["enabled"] and running.get("listening"):
        out.update(listening=True, url=running.get("url"), fingerprint=running.get("fingerprint"))
    else:
        out["brain_error"] = running.get("error") if out["enabled"] else None
        host = lan_address() if out["enabled"] else None
        if host and out["port"]:
            out["url"] = f"https://{host}:{out['port']}/"
        out["fingerprint"] = tls.current_fingerprint(cfg.data_dir) if out["enabled"] else None
    if code is not None:
        out["pair_code"] = code
        # The code rides in the fragment: the page reads it, the server and
        # any log never see it.
        out["pair_url"] = f"{out['url']}#pair={code}" if out["url"] else None
    if as_json:
        _print(out)
        return 0 if out["ok"] else 1
    if not out["ok"]:
        print(f"error: {out['error']}", file=sys.stderr)
        return 2
    if code is not None:
        print(f"pairing code: {code[:4]} {code[4:]} (one phone, {CODE_TTL_S // 60} minutes)")
        if out["pair_url"]:
            print(f"or open on the phone: {out['pair_url']}")
    print(f"phone remote is {'on' if out['enabled'] else 'off'}")
    if out["enabled"]:
        if out["listening"]:
            print(f"  address: {out['url']}")
        elif out["brain_error"]:
            print(f"  not listening: {out['brain_error']}")
        else:
            print("  not listening yet: start Work For Me (the brain listens within a few seconds)")
        if out["fingerprint"]:
            print(f"  certificate SHA-256: {out['fingerprint']}")
        print(f"  screen preview: {'on' if out['preview'] else 'off'}")
    for d in out["devices"]:
        print(f"  paired: {d['id']}  {d['name']}  last seen {_local(d['last_seen'])}")
    return 0
