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
        message = f"The brain's config file has an error, so schedules cannot be read or changed until it is fixed: {exc}"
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
