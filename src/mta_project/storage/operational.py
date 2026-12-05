"""Operational SQLite connection and transaction management."""

import os
import sqlite3
from contextlib import contextmanager


def get_db_path():
    return os.getenv("MTA_DB_PATH", "mta.db")


@contextmanager
def get_db_connection():
    """Open a connection; commit on success, roll back on error, always close."""
    conn = sqlite3.connect(get_db_path(), timeout=5)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        with conn:
            yield conn
    finally:
        conn.close()
