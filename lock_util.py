"""Thread-safe file-based mutex lock for Windows MS Word COM operations."""

from __future__ import annotations

import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

DEFAULT_LOCK_FILE = Path("scratch") / ".word_com.lock"


class WordCOMLockTimeout(TimeoutError):
    """Raised when the COM mutex lock cannot be acquired within timeout."""


@contextmanager
def acquire_word_com_lock(
    lock_path: Path = DEFAULT_LOCK_FILE,
    timeout_seconds: float = 60.0,
    poll_interval: float = 0.25,
) -> Iterator[None]:
    """Acquire an exclusive file-based lock for Word COM PDF conversion."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_seconds
    fd: int | None = None

    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            os.write(fd, str(os.getpid()).encode("utf-8"))
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise WordCOMLockTimeout(
                    f"Timed out waiting {timeout_seconds}s for Word COM lock: {lock_path}"
                )
            time.sleep(poll_interval)

    try:
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass
