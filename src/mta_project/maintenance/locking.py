"""Cooperative exclusive lock shared by server and maintenance writers."""

import os
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path


class MaintenanceBusyError(RuntimeError):
    """Exclusive operational access could not be acquired."""


@contextmanager
def maintenance_lock(database: Path):
    # Stable sidecar name: never unlink a lock file, even after release.
    try:
        path = database.resolve(strict=True)
    except FileNotFoundError as error:
        raise sqlite3.OperationalError(f"Operational database not found: {database}") from error
    lock_path = path.with_name(path.name + ".maintenance.lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        # Windows locks a byte range, including beyond EOF.
        try:
            if sys.platform == "win32":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise MaintenanceBusyError(
                f"Exclusive operational access unavailable: {path}"
            ) from error
        yield
    finally:
        # Closing the descriptor releases the OS lock, including on failure.
        os.close(fd)
