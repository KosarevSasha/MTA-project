"""Engineering correction core; deployment authorization is supplied by E9.4."""

import re
import sqlite3
from collections.abc import Callable, Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from mta_project.maintenance import migrations
from mta_project.services.inventory import (
    INTEGER_MAX,
    InventoryError,
    InventoryState,
    apply_absolute,
    read_inventory,
)
from mta_project.time_utils import server_received_at

REASONS = frozenset({
    "PHYSICAL_LOSS", "DAMAGED_PRODUCT", "INVENTORY_MISMATCH", "NVS_RECOVERY",
    "FIFO_RECOVERY", "ACCOUNTING_ERROR", "ENGINEERING_RECOVERY", "OTHER",
})
UUID4 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
FIELDS = (
    "correction_id,device_id,product_id,old_quantity,new_quantity,old_revision,"
    "new_revision,reason_code,reason,operator_id,applied_at,"
    "related_conflict_id,related_gap_id,notes"
)


@dataclass(frozen=True)
class CorrectionRequest:
    correction_id: str
    device_id: str
    product_id: str
    expected_quantity: int
    expected_revision: int
    new_quantity: int
    reason_code: str
    reason: str
    related_conflict_id: int | None = None
    related_gap_id: int | None = None
    notes: str | None = None


@dataclass(frozen=True)
class AuthorizedTarget:
    """Trusted adapter output, not proof of OS authorization by itself."""

    operator_id: str
    environment: str
    path: Path
    expected_identity: tuple[int, int] | None = None


@dataclass(frozen=True)
class CorrectionRecord:
    correction_id: str
    device_id: str
    product_id: str
    old_quantity: int
    new_quantity: int
    old_revision: int
    new_revision: int
    reason_code: str
    reason: str
    operator_id: str
    applied_at: str
    related_conflict_id: int | None
    related_gap_id: int | None
    notes: str | None

    @property
    def delta(self) -> int:
        return self.new_quantity - self.old_quantity

    def matches(self, request: CorrectionRequest, operator: str) -> bool:
        return (
            self.correction_id, self.device_id, self.product_id, self.old_quantity,
            self.old_revision, self.new_quantity, self.reason_code, self.reason,
            self.related_conflict_id, self.related_gap_id, self.notes, self.operator_id,
        ) == (
            request.correction_id, request.device_id, request.product_id, request.expected_quantity,
            request.expected_revision, request.new_quantity, request.reason_code, request.reason,
            request.related_conflict_id, request.related_gap_id, request.notes, operator,
        )


@dataclass(frozen=True)
class CorrectionResult:
    status: str
    record: CorrectionRecord | None = None
    inventory: InventoryState | None = None


class Rejection(Exception):
    pass


def _valid_text(value: object) -> bool:
    if not isinstance(value, str) or "\0" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return True


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and _valid_text(value)


def _identifier(value: object, size: int) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= size and re.fullmatch(r"[A-Za-z0-9_-]+", value) is not None


def _uuid(value: object) -> bool:
    return isinstance(value, str) and UUID4.fullmatch(value) is not None


def _integer(value: object) -> bool:
    return type(value) is int and 0 <= value <= INTEGER_MAX


def _validate(request: CorrectionRequest) -> None:
    if not (
        isinstance(request, CorrectionRequest)
        and _uuid(request.correction_id)
        and _identifier(request.device_id, 32)
        and _identifier(request.product_id, 64)
        and all(_integer(v) for v in (request.expected_quantity, request.expected_revision, request.new_quantity))
        and isinstance(request.reason_code, str) and request.reason_code in REASONS
        and _text(request.reason)
        and all(v is None or _integer(v) for v in (request.related_conflict_id, request.related_gap_id))
        and (request.notes is None or _valid_text(request.notes))
    ):
        raise Rejection("invalid_parameters")


# No default grant, CLI, HTTP or PROD adapter. A trusted deployment adapter must
# perform actual authentication and bind environment/path before returning a target.
Authorizer = Callable[[str], AuthorizedTarget | None]


def _authorize(authorize: Authorizer, action: str) -> AuthorizedTarget:
    try:
        target = authorize(action)
    except Exception as error:
        raise Rejection("access_denied") from error
    if (
        not isinstance(target, AuthorizedTarget) or not _text(target.operator_id)
        or target.environment not in ("DEV", "TEST") or not isinstance(target.path, Path)
        or not target.path.is_absolute()
    ):
        raise Rejection("access_denied")
    return target


def _identity(path: Path) -> tuple[int, int]:
    info = path.stat()
    if not path.is_file() or not info.st_ino:
        raise Rejection("storage_error")
    return info.st_dev, info.st_ino


@contextmanager
def _transaction(target: AuthorizedTarget, *, write: bool) -> Generator[sqlite3.Cursor]:
    try:
        path = target.path.resolve(strict=True)
    except RuntimeError as error:
        raise Rejection("storage_error") from error
    identity = _identity(path)
    if target.expected_identity is not None and (
        path != target.path or identity != target.expected_identity
    ):
        raise Rejection("storage_error")
    mode = "rw" if write else "ro"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=5)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        with conn, closing(conn.cursor()) as cur:
            cur.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if _identity(path) != identity:
                raise Rejection("storage_error")
            # Verify the actual transaction's schema and ledger, not a second connection.
            if migrations.validate_schema(conn) != 10:
                raise Rejection("storage_error")
            yield cur
            if _identity(path) != identity:
                raise Rejection("storage_error")
        if _identity(path) != identity:
            raise Rejection("storage_error")


def _record(cur: sqlite3.Cursor, correction_id: str) -> CorrectionRecord | None:
    row = cur.execute(
        f"SELECT {FIELDS} FROM stock_corrections WHERE correction_id=?", (correction_id,),
    ).fetchone()
    return None if row is None else CorrectionRecord(*row)


def _references(cur: sqlite3.Cursor, request: CorrectionRequest) -> None:
    for table, field, value in (
        ("event_conflicts", "conflict_id", request.related_conflict_id),
        ("event_sequence_gaps", "gap_id", request.related_gap_id),
    ):
        if value is not None and cur.execute(
            f"SELECT 1 FROM {table} WHERE {field}=? AND device_id=?", (value, request.device_id),
        ).fetchone() is None:
            raise Rejection("invalid_reference")


def _failure(error: Exception) -> CorrectionResult:
    if isinstance(error, Rejection):
        return CorrectionResult(str(error))
    if isinstance(error, InventoryError) and error.code in {
        "inventory_not_found", "stale_inventory", "no_change",
    }:
        return CorrectionResult(error.code)
    return CorrectionResult("storage_error")


def preview_correction(authorize: Authorizer, device_id: str, product_id: str) -> CorrectionResult:
    try:
        target = _authorize(authorize, "preview")
        if not _identifier(device_id, 32) or not _identifier(product_id, 64):
            raise Rejection("invalid_parameters")
        with _transaction(target, write=False) as cur:
            state = read_inventory(cur, device_id, product_id)
        return CorrectionResult("preview", inventory=state)
    except (Rejection, InventoryError, sqlite3.Error, migrations.MigrationError, OSError, ValueError, OverflowError) as error:
        return _failure(error)


def get_correction(authorize: Authorizer, correction_id: str) -> CorrectionResult:
    try:
        target = _authorize(authorize, "history")
        if not _uuid(correction_id):
            raise Rejection("invalid_parameters")
        with _transaction(target, write=False) as cur:
            record = _record(cur, correction_id)
        return CorrectionResult("found" if record else "correction_not_found", record=record)
    except (Rejection, InventoryError, sqlite3.Error, migrations.MigrationError, OSError, ValueError, OverflowError) as error:
        return _failure(error)


def apply_correction(authorize: Authorizer, request: CorrectionRequest) -> CorrectionResult:
    try:
        target = _authorize(authorize, "apply")
        _validate(request)
        with _transaction(target, write=True) as cur:
            existing = _record(cur, request.correction_id)
            if existing is not None:
                if not existing.matches(request, target.operator_id):
                    raise Rejection("correction_conflict")
                result = CorrectionResult("already_applied", record=existing)
            else:
                state = read_inventory(cur, request.device_id, request.product_id)
                if (state.quantity, state.revision) != (request.expected_quantity, request.expected_revision):
                    raise Rejection("stale_inventory")
                if state.quantity == request.new_quantity:
                    raise Rejection("no_change")
                _references(cur, request)
                if request.expected_revision == INTEGER_MAX:
                    raise Rejection("storage_error")
                stamp = server_received_at()
                record = CorrectionRecord(
                    request.correction_id, request.device_id, request.product_id,
                    state.quantity, request.new_quantity, request.expected_revision,
                    request.expected_revision + 1, request.reason_code, request.reason,
                    target.operator_id, stamp, request.related_conflict_id,
                    request.related_gap_id, request.notes,
                )
                cur.execute(
                    f"INSERT INTO stock_corrections ({FIELDS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (record.correction_id, record.device_id, record.product_id,
                     record.old_quantity, record.new_quantity, record.old_revision, record.new_revision,
                     record.reason_code, record.reason, record.operator_id, record.applied_at,
                     record.related_conflict_id, record.related_gap_id, record.notes),
                )
                change = apply_absolute(
                    cur, request.device_id, request.product_id,
                    expected_quantity=request.expected_quantity, expected_revision=request.expected_revision,
                    new_quantity=request.new_quantity, timestamp=stamp,
                )
                if change.after.revision != record.new_revision or change.after.quantity != record.new_quantity:
                    raise Rejection("storage_error")
                result = CorrectionResult("applied", record=record)
        return result
    except (Rejection, InventoryError, sqlite3.Error, migrations.MigrationError, OSError, ValueError, OverflowError) as error:
        return _failure(error)
