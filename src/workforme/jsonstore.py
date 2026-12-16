"""One small owner-only JSON file in the data folder, changed safely.

The app (through the brain's `--json` commands) and a terminal can both change
the same file, so every change is a read-modify-write under an exclusive lock
on a lock file next to it (flock on macOS and Linux, msvcrt.locking on
Windows), and every write goes through a unique temp file and an atomic
replace: a reader never sees half a file. The folder is created 0700 and the
file 0600, like the rest of the data folder. Same rules as app_notes.py.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # Windows: msvcrt.locking below instead
    fcntl = None
try:
    import msvcrt
except ImportError:  # macOS and Linux: fcntl.flock above
    msvcrt = None

LOCK_WAIT_S = 10.0
SHARING_RETRY_S = (0.001, 0.004, 0.016, 0.032, 0.064)


class StoreError(ValueError):
    """A value the store refuses, or a file it cannot read or will not overwrite."""


def _while_shared(op: Callable[[], Any]) -> Any:
    """Run `op`, retrying when Windows says another program has the file open."""
    for delay in SHARING_RETRY_S:
        try:
            return op()
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32):
                raise
            time.sleep(delay)
    return op()


def _lock_windows(fd: int, what: str) -> None:
    deadline = time.monotonic() + LOCK_WAIT_S
    while True:
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise StoreError(f"another program kept the {what} locked; try again") from None
            time.sleep(0.01)


class JsonFile:
    """`path` holds one JSON object. `what` names it in errors ("memory")."""

    def __init__(self, path: str | Path, what: str):
        self.path = Path(path).expanduser()
        self.what = what

    def read(self) -> dict | None:
        """The stored object, or None when there is no file. Raises StoreError
        when the file is unreadable or not an object."""
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            raise StoreError(f"cannot read {self.path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise StoreError(f"cannot read {self.path}: not a JSON object")
        return raw

    @contextmanager
    def locked(self) -> Iterator[None]:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.path.with_name(self.path.name + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            elif msvcrt is not None:
                _lock_windows(fd, self.what)
                try:
                    yield
                finally:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                yield
        finally:
            os.close(fd)  # closing releases a flock

    def write(self, data: dict) -> None:
        """Replace the file atomically. Call with the lock held."""
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:  # mkstemp makes it 0600
                json.dump(data, fh, ensure_ascii=False, indent=2)
            _while_shared(lambda: os.replace(tmp, self.path))
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def unlink(self) -> None:
        try:
            _while_shared(self.path.unlink)
        except FileNotFoundError:
            pass
