"""Operational SQLite connection and transaction management."""

import logging
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import RLock


def get_db_path():
    return os.getenv("MTA_DB_PATH", "mta.db")


logger = logging.getLogger(__name__)
_guard_lock = RLock()
_wal_setup_lock = RLock()
_identity: tuple[Path, int, int] | None = None
_guard_active = False
_blocked = False


class OperationalIdentityError(sqlite3.OperationalError):
    """The verified operational file is no longer available."""


def file_identity() -> tuple[Path, int, int]:
    path = Path(get_db_path()).resolve(strict=True)
    stat = path.stat()
    if not stat.st_ino or not path.is_file():
        raise OperationalIdentityError("Operational file identity unavailable")
    return path, stat.st_dev, stat.st_ino


def start_guard(identity: tuple[Path, int, int] | None):
    global _identity, _guard_active, _blocked
    with _guard_lock:
        _identity = identity
        _guard_active = True
        _blocked = identity is None


def stop_guard():
    global _identity, _guard_active, _blocked
    with _guard_lock:
        _identity = None
        _guard_active = False
        _blocked = False


def check_identity():
    global _blocked
    with _guard_lock:
        if not _guard_active:
            return
        if _blocked:
            raise OperationalIdentityError("Operational database blocked; restart required")
        try:
            if file_identity() == _identity:
                return
        except (OSError, OperationalIdentityError, RuntimeError):
            pass
        _blocked = True
        logger.error("Operational database identity changed or unavailable; restart required")
        raise OperationalIdentityError("Operational database identity changed or unavailable")


@contextmanager
def get_db_connection():
    """Open a connection; commit on success, roll back on error, always close."""
    check_identity()
    uri = Path(get_db_path()).resolve().as_uri() + "?mode=rw"
    conn = sqlite3.connect(uri, timeout=5, uri=True)
    try:
        check_identity()
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        # Serialize the initial persistent journal-mode transition within this process.
        # Never hold this lock for a commercial or registry transaction.
        with _wal_setup_lock:
            mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            if mode.lower() != "wal":
                raise sqlite3.OperationalError("Unable to enable WAL journal mode")
        with conn:
            yield conn
            check_identity()
        check_identity()
    finally:
        conn.close()
