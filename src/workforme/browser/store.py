"""Pairing codes and paired browsers, in one owner-only JSON file.

`workforme browser pair` writes a one-time code (only its hash is stored)
that expires after PAIR_TTL_S and dies after MAX_CODE_ATTEMPTS wrong tries.
The extension sends the code once; the brain answers with a long random token
and stores only the token's hash, with the extension's origin
(chrome-extension://<id>). Later connections must present that token from
that origin. `workforme browser unpair` forgets every paired browser.

The file lives in the data folder (~/.workforme/browser.json, 0600) and is
changed under an exclusive lock with an atomic replace, because the app's
Settings (through the CLI) and the running brain both write it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:  # macOS and Linux
    msvcrt = None

FILE_NAME = "browser.json"
PAIR_TTL_S = 300.0
MAX_CODE_ATTEMPTS = 5
MAX_DEVICES = 8
LAST_SEEN_EVERY_S = 30.0  # how often a connected browser refreshes last_seen
CONNECTED_WITHIN_S = 75.0  # status: a browser seen this recently counts as connected
# No 0/O, 1/I/L: a code read off the screen and typed into the popup.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LEN = 8
TOKEN_BYTES = 32
LOCK_WAIT_S = 10.0
EXTENSION_ORIGIN = re.compile(r"^chrome-extension://[a-p]{32}$")
MAX_NAME = 80


class BrowserStoreError(ValueError):
    """A request the store refuses (bad code, too many browsers, a file it will not read)."""


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def normalize_code(code: str) -> str:
    """What the user typed, without spaces, dashes and case: "7k3q-9mpa" -> "7K3Q9MPA"."""
    return re.sub(r"[\s\-_.]", "", code).upper() if isinstance(code, str) else ""


def shown_code(code: str) -> str:
    """ "7K3Q9MPA" -> "7K3Q-9MPA", easier to read off the screen."""
    return f"{code[:4]}-{code[4:]}" if len(code) == CODE_LEN else code


def clean_name(name: object) -> str:
    """A short printable label for a paired browser ("Google Chrome 131")."""
    if not isinstance(name, str):
        return "Browser"
    name = " ".join("".join(ch if ch.isprintable() else " " for ch in name).split())
    return name[:MAX_NAME] or "Browser"


@dataclass
class Device:
    id: str
    name: str
    origin: str
    token_hash: str
    paired_at: float
    last_seen: float

    def public(self, now: float) -> dict:
        """What the CLI and the app may show: never the token's hash."""
        return {
            "id": self.id,
            "name": self.name,
            "paired_at": round(self.paired_at),
            "last_seen": round(self.last_seen),
            "connected": now - self.last_seen <= CONNECTED_WITHIN_S,
        }


class BrowserStore:
    def __init__(self, path: str | Path, clock=time.time):
        self.path = Path(path).expanduser()
        self.clock = clock

    @classmethod
    def in_data_dir(cls, data_dir: str | Path, clock=time.time) -> "BrowserStore":
        return cls(Path(data_dir).expanduser() / FILE_NAME, clock=clock)

    # ------------------------------------------------------------------ file
    def _read(self) -> dict:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {"version": 1, "pairing": None, "devices": []}
        except OSError as exc:
            raise BrowserStoreError(f"cannot read {self.path}: {exc.strerror or exc}") from None
        try:
            data = json.loads(raw)
        except ValueError:
            raise BrowserStoreError(f"{self.path} is not valid JSON; delete it to pair again") from None
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("devices"), list):
            raise BrowserStoreError(f"{self.path} is not a browser pairing file; delete it to pair again")
        return data

    def _devices(self, data: dict) -> list[Device]:
        out = []
        for d in data.get("devices", []):
            try:
                out.append(
                    Device(
                        id=str(d["id"]),
                        name=clean_name(d.get("name")),
                        origin=str(d["origin"]),
                        token_hash=str(d["token_hash"]),
                        paired_at=float(d["paired_at"]),
                        last_seen=float(d.get("last_seen", d["paired_at"])),
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue  # a damaged entry pairs nothing
        return out

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.path.with_name(self.path.name + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            elif msvcrt is not None:
                deadline = time.monotonic() + LOCK_WAIT_S
                while True:
                    os.lseek(fd, 0, os.SEEK_SET)
                    try:
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise BrowserStoreError("another program kept the browser pairing locked") from None
                        time.sleep(0.01)
                try:
                    yield
                finally:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                yield
        finally:
            os.close(fd)

    def _write(self, data: dict) -> None:
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:  # mkstemp makes it 0600
                json.dump(data, fh, ensure_ascii=True, indent=2)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    # ------------------------------------------------------------------- API
    def status(self) -> dict:
        now = self.clock()
        data = self._read()
        p = data.get("pairing")
        pending = isinstance(p, dict) and float(p.get("expires", 0)) > now
        return {
            "devices": [d.public(now) for d in self._devices(data)],
            "pairing": {"expires_in": max(0, round(float(p["expires"]) - now))} if pending else None,
        }

    def start_pairing(self) -> tuple[str, float]:
        """A fresh one-time code (replacing any earlier one) and when it expires."""
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
        expires = self.clock() + PAIR_TTL_S
        with self._locked():
            data = self._read()
            if len(self._devices(data)) >= MAX_DEVICES:
                raise BrowserStoreError(f"at most {MAX_DEVICES} browsers can be paired; unpair one first")
            data["pairing"] = {"code_hash": _hash(code), "expires": expires, "attempts": 0}
            self._write(data)
        return code, expires

    def cancel_pairing(self) -> None:
        with self._locked():
            data = self._read()
            if data.get("pairing") is not None:
                data["pairing"] = None
                self._write(data)

    def pair(self, code: str, origin: str, name: str) -> str:
        """Trade a valid code for a new token (returned once, stored hashed).
        Raises BrowserStoreError for a wrong, expired or used-up code."""
        if not EXTENSION_ORIGIN.match(origin or ""):
            raise BrowserStoreError("pairing needs the extension's origin")
        code = normalize_code(code)
        with self._locked():
            data = self._read()
            p = data.get("pairing")
            if not isinstance(p, dict) or float(p.get("expires", 0)) <= self.clock():
                if p is not None:
                    data["pairing"] = None
                    self._write(data)
                raise BrowserStoreError("no pairing code is waiting; make a new one in Work For Me")
            if len(code) != CODE_LEN or not hmac.compare_digest(_hash(code), str(p.get("code_hash", ""))):
                p["attempts"] = int(p.get("attempts", 0)) + 1
                if p["attempts"] >= MAX_CODE_ATTEMPTS:
                    data["pairing"] = None  # too many tries: this code is gone
                self._write(data)
                raise BrowserStoreError("that pairing code is not right")
            token = secrets.token_urlsafe(TOKEN_BYTES)
            now = self.clock()
            devices = [d for d in data["devices"] if isinstance(d, dict) and d.get("origin") != origin]
            devices.append(
                {
                    "id": secrets.token_hex(6),
                    "name": clean_name(name),
                    "origin": origin,
                    "token_hash": _hash(token),
                    "paired_at": now,
                    "last_seen": now,
                }
            )
            data["devices"] = devices[-MAX_DEVICES:]
            data["pairing"] = None
            self._write(data)
        return token

    def check_token(self, token: str, origin: str) -> Device | None:
        """The paired browser this token belongs to, from that same origin, or None."""
        if not isinstance(token, str) or not (20 <= len(token) <= 200) or not EXTENSION_ORIGIN.match(origin or ""):
            return None
        want = _hash(token)
        found = None
        for d in self._devices(self._read()):
            # Compare every entry: the time taken does not say which one matched.
            if hmac.compare_digest(want, d.token_hash) and d.origin == origin:
                found = d
        return found

    def version(self) -> tuple[int, ...]:
        """Changes whenever the file does (empty: no file yet). Every write
        replaces the file, so the file's own number and size tell apart two
        writes within one tick of the clock (about 16 ms on Windows)."""
        try:
            st = self.path.stat()
        except OSError:
            return ()
        return st.st_mtime_ns, st.st_ino, st.st_size

    def paired(self, device_id: str, token_hash: str) -> bool:
        """This device is still paired with this token (not unpaired since)."""
        return any(
            d.id == device_id and hmac.compare_digest(d.token_hash, token_hash) for d in self._devices(self._read())
        )

    def seen(self, device_id: str) -> None:
        """Refresh last_seen for a connected browser."""
        with self._locked():
            data = self._read()
            for d in data["devices"]:
                if isinstance(d, dict) and d.get("id") == device_id:
                    d["last_seen"] = self.clock()
                    self._write(data)
                    return

    def unpair(self, device_id: str | None = None) -> int:
        """Forget one paired browser (by id) or all of them; returns how many."""
        with self._locked():
            data = self._read()
            before = len(data["devices"])
            data["devices"] = (
                []
                if device_id is None
                else [d for d in data["devices"] if not (isinstance(d, dict) and d.get("id") == device_id)]
            )
            data["pairing"] = None
            removed = before - len(data["devices"])
            self._write(data)
        return removed
