"""Operational SQLite connection and transaction management."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


def get_db_path():
    return os.getenv("MTA_DB_PATH", "mta.db")


@contextmanager
def get_db_connection():
    """Open a connection; commit on success, roll back on error, always close."""
    uri = Path(get_db_path()).resolve().as_uri() + "?mode=rw"
    conn = sqlite3.connect(uri, timeout=5, uri=True)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        with conn:
            yield conn
    finally:
        conn.close()
