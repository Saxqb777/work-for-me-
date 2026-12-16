"""phone.json: whether the phone remote is on, the paired devices and the
pairing code waiting to be used. Off by default.

- A pairing code is 8 random digits, shown on the Mac, good for one device
  for 5 minutes and 5 tries. Only its SHA-256 is stored.
- Pairing gives the device a long random token (32 bytes). Only its SHA-256
  is stored; the device keeps the token. Each device can be revoked.
- `last_used` lets the brain turn the remote off after a while unused.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..jsonstore import JsonStore, StoreError

FILE_NAME = "phone.json"
CODE_DIGITS = 8
CODE_TTL_S = 5 * 60
CODE_TRIES = 5
MAX_DEVICES = 5
DEFAULT_PORT = 8766
IDLE_OFF_S = 30 * 60  # unused this long while on: the brain turns it off


class PhoneError(StoreError):
    pass


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _when(s: Any) -> datetime | None:
    if not isinstance(s, str):
        return None
    try:
        t = datetime.fromisoformat(s)
    except ValueError:
        return None
    return t if t.tzinfo else None


def clean_name(name: Any) -> str:
    if not isinstance(name, str):
        return "Phone"
    name = " ".join("".join(c for c in name if c.isprintable()).split())[:40]
    return name or "Phone"


class PhoneStore(JsonStore):
    LABEL = "phone remote"

    @classmethod
    def in_data_dir(cls, data_dir: str | Path) -> PhoneStore:
        return cls(Path(data_dir).expanduser() / FILE_NAME)

    def _load(self) -> dict[str, Any]:
        raw = self.read_raw()
        devices = []
        for d in raw.get("devices", []) if isinstance(raw.get("devices"), list) else []:
            if (
                isinstance(d, dict)
                and isinstance(d.get("id"), str)
                and re.fullmatch(r"[a-f0-9]{8}", d["id"])
                and isinstance(d.get("token_sha256"), str)
                and re.fullmatch(r"[a-f0-9]{64}", d["token_sha256"])
                and len(devices) < MAX_DEVICES
            ):
                devices.append(
                    {
                        "id": d["id"],
                        "name": clean_name(d.get("name")),
                        "token_sha256": d["token_sha256"],
                        "created": d.get("created") if _when(d.get("created")) else None,
                        "last_seen": d.get("last_seen") if _when(d.get("last_seen")) else None,
                    }
                )
        pairing = raw.get("pairing")
        if not (
            isinstance(pairing, dict)
            and isinstance(pairing.get("code_sha256"), str)
            and _when(pairing.get("expires"))
            and type(pairing.get("tries")) is int
        ):
            pairing = None
        port = raw.get("port")
        return {
            "enabled": raw.get("enabled") is True,
            "preview": raw.get("preview") is True,
            "port": port if type(port) is int and 1024 <= port <= 65535 else DEFAULT_PORT,
            "last_used": raw.get("last_used") if _when(raw.get("last_used")) else None,
            "devices": devices,
            "pairing": pairing,
        }

    def state(self) -> dict[str, Any]:
        return self._load()

    def _save(self, data: dict[str, Any]) -> None:
        self.write_raw(data)

    def _edit(self, fn):
        with self.locked():
            data = self._load()
            out = fn(data)
            self._save(data)
            return out

    # ------------------------------------------------------------ the owner
    def set_enabled(self, on: bool, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)

        def edit(data):
            data["enabled"] = bool(on)
            data["last_used"] = _iso(now) if on else data["last_used"]
            if not on:
                data["pairing"] = None
                data["preview"] = False  # the preview is per use, never left on

        self._edit(edit)

    def set_preview(self, on: bool) -> None:
        def edit(data):
            if on and not data["enabled"]:
                raise PhoneError("turn the phone remote on first")
            data["preview"] = bool(on)

        self._edit(edit)

    def set_port(self, port: int) -> None:
        if type(port) is not int or not 1024 <= port <= 65535:
            raise PhoneError("the port must be a number from 1024 to 65535")
        self._edit(lambda data: data.update(port=port))

    def start_pairing(self, now: datetime | None = None) -> str:
        """A new code for one device; any earlier code stops working."""
        now = now or datetime.now(timezone.utc)
        code = "".join(secrets.choice("0123456789") for _ in range(CODE_DIGITS))

        def edit(data):
            if not data["enabled"]:
                raise PhoneError("turn the phone remote on first")
            if len(data["devices"]) >= MAX_DEVICES:
                raise PhoneError(f"at most {MAX_DEVICES} devices; revoke one first")
            data["pairing"] = {
                "code_sha256": _sha(code),
                "expires": _iso(now + timedelta(seconds=CODE_TTL_S)),
                "tries": 0,
            }

        self._edit(edit)
        return code

    def revoke(self, device_id: str) -> dict[str, Any]:
        def edit(data):
            for d in data["devices"]:
                if d["id"] == device_id:
                    data["devices"].remove(d)
                    return d
            raise PhoneError(f"no device {device_id!r}")

        return self._edit(edit)

    def revoke_all(self) -> None:
        def edit(data):
            data["devices"] = []
            data["pairing"] = None

        self._edit(edit)

    # ----------------------------------------------------------- the server
    def pair(self, code: str, name: str, now: datetime | None = None) -> tuple[dict[str, Any], str]:
        """(device, token) for the right code; PhoneError otherwise. A wrong
        try counts; after CODE_TRIES the code is gone and the owner makes a
        new one."""
        now = now or datetime.now(timezone.utc)
        code = code.strip() if isinstance(code, str) else ""
        token = secrets.token_urlsafe(32)

        def edit(data):
            # Return the refusal instead of raising it: a wrong try and an
            # expired code must be saved, so they count.
            p = data["pairing"]
            if not data["enabled"] or p is None:
                return "no pairing code is waiting: make a new one on the Mac"
            if _when(p["expires"]) <= now:
                data["pairing"] = None
                return "that code has expired: make a new one on the Mac"
            if not (re.fullmatch(rf"\d{{{CODE_DIGITS}}}", code) and hmac.compare_digest(_sha(code), p["code_sha256"])):
                p["tries"] += 1
                if p["tries"] >= CODE_TRIES:
                    data["pairing"] = None
                    return "too many wrong codes: make a new one on the Mac"
                return "that code is not right"
            data["pairing"] = None  # one device per code
            ids = {d["id"] for d in data["devices"]}
            did = secrets.token_hex(4)
            while did in ids:
                did = secrets.token_hex(4)
            device = {
                "id": did,
                "name": clean_name(name),
                "token_sha256": _sha(token),
                "created": _iso(now),
                "last_seen": _iso(now),
            }
            data["devices"].append(device)
            data["last_used"] = _iso(now)
            return device

        out = self._edit(edit)
        if isinstance(out, str):
            raise PhoneError(out)
        return out, token

    def device_for(self, token: str | None) -> dict[str, Any] | None:
        """The paired device `token` belongs to, while the remote is on."""
        if not isinstance(token, str) or not 20 <= len(token) <= 100:
            return None
        try:
            data = self._load()
        except StoreError:
            return None
        if not data["enabled"]:
            return None
        digest = _sha(token)
        found = None
        for d in data["devices"]:
            if hmac.compare_digest(digest, d["token_sha256"]):  # check every one: no early exit
                found = d
        return found

    def touch(self, device_id: str, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)

        def edit(data):
            data["last_used"] = _iso(now)
            for d in data["devices"]:
                if d["id"] == device_id:
                    d["last_seen"] = _iso(now)

        try:
            self._edit(edit)
        except StoreError:
            pass

    def idle_off(self, now: datetime | None = None) -> bool:
        """Turn the remote off when it has been on and unused for IDLE_OFF_S."""
        now = now or datetime.now(timezone.utc)
        try:
            data = self._load()
        except StoreError:
            return False
        last = _when(data["last_used"])
        if data["enabled"] and (last is None or (now - last).total_seconds() >= IDLE_OFF_S):
            self.set_enabled(False, now)
            return True
        return False


def public(data: dict[str, Any]) -> dict[str, Any]:
    """What `phone --json` shows: never a token hash or code hash."""
    p = data["pairing"]
    return {
        "enabled": data["enabled"],
        "preview": data["preview"],
        "port": data["port"],
        "last_used": data["last_used"],
        "pairing_expires": p["expires"] if p else None,
        "devices": [{k: d[k] for k in ("id", "name", "created", "last_seen")} for d in data["devices"]],
    }
