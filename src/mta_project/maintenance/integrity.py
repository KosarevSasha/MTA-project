"""Verify preservation of pre-existing operational data during migrations."""

import hashlib
import sqlite3
import struct
from dataclasses import dataclass


def _identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _encode(value) -> bytes:
    # Preserve SQLite storage classes and exact values, including NULL and BLOB.
    if value is None:
        return b"N"
    if isinstance(value, int):
        return b"I" + struct.pack(">q", value)
    if isinstance(value, float):
        return b"R" + struct.pack(">d", value)
    if isinstance(value, str):
        return b"T" + value.encode("utf-8")
    if isinstance(value, bytes):
        return b"B" + value
    raise TypeError("Unsupported SQLite value")


def _frame(value: bytes) -> bytes:
    return len(value).to_bytes(8, "big") + value


@dataclass(frozen=True)
class TableSnapshot:
    columns: tuple[str, ...]
    count: int
    checksum: str


def _tables(conn: sqlite3.Connection) -> list[str]:
    return [
        row[0] for row in conn.execute(
            "SELECT name FROM main.sqlite_schema WHERE type = 'table' "
            "AND name NOT GLOB 'sqlite_*' AND name != 'schema_migrations' "
            "ORDER BY name"
        )
    ]


def _columns(conn: sqlite3.Connection, table: str) -> tuple[str, ...]:
    return tuple(
        row[1] for row in conn.execute(
            "SELECT * FROM pragma_table_xinfo(?, 'main') ORDER BY cid", (table,)
        ) if row[6] != 1
    )


def _snapshot(conn: sqlite3.Connection, table: str,
              columns: tuple[str, ...]) -> TableSnapshot:
    names = ", ".join(_identifier(column) for column in columns)
    # Sort digests rather than SQL values: independent of row order, collation
    # and physical storage. Duplicate rows remain represented.
    rows = []
    for row in conn.execute(f"SELECT {names} FROM main.{_identifier(table)}"):
        digest = hashlib.sha256()
        for value in row:
            digest.update(_frame(_encode(value)))
        rows.append(digest.digest())
    digest = hashlib.sha256()
    for row_hash in sorted(rows):
        digest.update(row_hash)
    return TableSnapshot(columns, len(rows), digest.hexdigest())


def capture(conn: sqlite3.Connection) -> dict[str, TableSnapshot]:
    """Capture existing tables, excluding the migration ledger."""
    return {
        table: _snapshot(conn, table, _columns(conn, table))
        for table in _tables(conn)
    }


def differences(conn: sqlite3.Connection,
                before: dict[str, TableSnapshot]) -> list[str]:
    """Allow new tables/columns, but preserve all prior columns and rows."""
    tables = set(_tables(conn))
    result = []
    for table, expected in before.items():
        if table not in tables:
            result.append(f"{table}: table removed")
            continue
        if not set(expected.columns).issubset(_columns(conn, table)):
            result.append(f"{table}: existing column removed")
            continue
        actual = _snapshot(conn, table, expected.columns)
        if actual != expected:
            result.append(
                f"{table}: historical data changed "
                f"(rows {expected.count} -> {actual.count})"
            )
    return result
