"""Shared inventory primitives; the caller owns the connection and transaction."""

import sqlite3
from dataclasses import dataclass

from mta_project.time_utils import nonregressing_time, normalize_calendar_time

INTEGER_MAX = 2**63 - 1


class InventoryError(ValueError):
    """Expected inventory rejection, independent of HTTP and CLI."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class InventoryState:
    device_id: str
    product_id: str
    quantity: int
    revision: int | None
    updated_at: str | None


@dataclass(frozen=True)
class InventoryChange:
    before: InventoryState
    after: InventoryState

    @property
    def delta(self) -> int:
        return self.after.quantity - self.before.quantity


def _integer(value: object) -> bool:
    return type(value) is int and 0 <= value <= INTEGER_MAX


def _columns(cur: sqlite3.Cursor) -> tuple[bool, bool]:
    names = {row[1] for row in cur.execute("PRAGMA table_info(inventory)")}
    timed, revisioned = "updated_at" in names, "revision" in names
    if not {"device_id", "product_id", "quantity"} <= names or (revisioned and not timed):
        raise sqlite3.OperationalError("Unsupported inventory layout")
    return timed, revisioned


def _read(cur: sqlite3.Cursor, device_id: str, product_id: str,
          timed: bool, revisioned: bool) -> InventoryState:
    fields = "quantity," + ("revision" if revisioned else "NULL")
    fields += "," + ("updated_at" if timed else "NULL")
    row = cur.execute(
        f"SELECT {fields} FROM inventory WHERE device_id=? AND product_id=?",
        (device_id, product_id),
    ).fetchone()
    if row is None:
        raise InventoryError("inventory_not_found")
    quantity, revision, updated_at = row
    if not _integer(quantity):
        raise InventoryError("invalid_inventory_quantity")
    if revisioned and not _integer(revision):
        raise sqlite3.OperationalError("Invalid inventory revision")
    if updated_at is not None and not isinstance(updated_at, str):
        raise sqlite3.OperationalError("Invalid inventory timestamp")
    return InventoryState(device_id, product_id, quantity, revision, updated_at)


def read_inventory(cur: sqlite3.Cursor, device_id: str, product_id: str) -> InventoryState:
    return _read(cur, device_id, product_id, *_columns(cur))


def _require_transaction(cur: sqlite3.Cursor) -> None:
    # in_transaction cannot distinguish DEFERRED from IMMEDIATE.
    # Caller must acquire the write reservation before reading.
    if not cur.connection.in_transaction:
        raise RuntimeError("Inventory mutation requires caller transaction")


def _write(cur: sqlite3.Cursor, before: InventoryState, quantity: int,
           timestamp: str | None, timed: bool, revisioned: bool) -> InventoryChange:
    if not _integer(quantity):
        raise InventoryError("quantity_out_of_range")
    if quantity == before.quantity:
        raise InventoryError("no_change")
    if timed:
        if timestamp is None or normalize_calendar_time(timestamp) != timestamp:
            raise InventoryError("invalid_parameters")
        try:
            updated_at = nonregressing_time(before.updated_at, timestamp)
        except (ValueError, TypeError, OverflowError) as error:
            raise sqlite3.OperationalError("Invalid inventory timestamp") from error
    else:
        updated_at = None
    revision = before.revision
    if revisioned:
        assert revision is not None
        if revision == INTEGER_MAX:
            raise InventoryError("revision_overflow")
        revision += 1
    assignments = ["quantity=?"]
    params: list[int | str | None] = [quantity]
    if timed:
        assignments.append("updated_at=?")
        params.append(updated_at)
    if revisioned:
        assignments.append("revision=revision+1")
    where = "device_id=? AND product_id=? AND typeof(quantity)='integer' AND quantity=?"
    params.extend((before.device_id, before.product_id, before.quantity))
    if timed:
        where += " AND updated_at IS ?"
        params.append(before.updated_at)
    if revisioned:
        where += " AND typeof(revision)='integer' AND revision=?"
        params.append(before.revision)
    rows = cur.execute(
        f"UPDATE inventory SET {','.join(assignments)} WHERE {where} RETURNING quantity",
        params,
    ).fetchall()
    if len(rows) != 1:
        raise InventoryError("stale_inventory")
    after = InventoryState(before.device_id, before.product_id, quantity, revision, updated_at)
    return InventoryChange(before, after)


def apply_delta(cur: sqlite3.Cursor, device_id: str, product_id: str, delta: int,
                *, timestamp: str | None = None) -> InventoryChange:
    _require_transaction(cur)
    if type(delta) is not int or delta == 0 or not -INTEGER_MAX <= delta <= INTEGER_MAX:
        raise InventoryError("invalid_parameters")
    timed, revisioned = _columns(cur)
    before = _read(cur, device_id, product_id, timed, revisioned)
    return _write(cur, before, before.quantity + delta, timestamp, timed, revisioned)


def apply_absolute(cur: sqlite3.Cursor, device_id: str, product_id: str, *,
                   expected_quantity: int, expected_revision: int, new_quantity: int,
                   timestamp: str) -> InventoryChange:
    _require_transaction(cur)
    if not all(_integer(v) for v in (expected_quantity, expected_revision, new_quantity)):
        raise InventoryError("invalid_parameters")
    timed, revisioned = _columns(cur)
    if not revisioned:
        raise InventoryError("unsupported_schema")
    before = _read(cur, device_id, product_id, timed, revisioned)
    if (before.quantity, before.revision) != (expected_quantity, expected_revision):
        raise InventoryError("stale_inventory")
    return _write(cur, before, new_quantity, timestamp, timed, revisioned)
