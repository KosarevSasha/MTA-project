"""CLI integration on disposable schema-10 DBs, with OS auth boundary mocked."""
import json
from dataclasses import replace

import pytest

from mta_project import cli
from mta_project.database_binding import file_identity
from mta_project.maintenance.locking import maintenance_lock
from mta_project.services import stock_correction as sc
from test_stock_correction_service import db, make_db, snap, stock  # noqa: F401

CID = "550e8400-e29b-41d4-a716-446655440000"
ROOT = ["stock-correction"]
ENV = ["--environment", "TEST", "--format", "json"]
ITEM = ["--device-id", "MTA-001", "--product-id", "COLA"]
PREVIEW = ROOT + ["preview"] + ENV + ITEM
HISTORY = ROOT + ["history"] + ENV + ["--correction-id", CID]
APPLY = ROOT + ["apply"] + ENV + ITEM + [
    "--correction-id", CID, "--yes", "--expected-quantity", "7",
    "--expected-revision", "0", "--new-quantity", "4", "--reason-code", "OTHER",
    "--reason", "Сверка", "--notes", "",
]


@pytest.fixture
def bound(db, monkeypatch):  # noqa: F811
    target = sc.AuthorizedTarget("engineer", "TEST", db.resolve(), file_identity(db))
    monkeypatch.setattr(cli, "authorize_target", lambda *args: target)
    return target


def invoke(capsys, argv, code, status):
    assert cli.main(argv) == code
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == status
    return result


def test_full_flow(db, bound, capsys):  # noqa: F811
    before, ledger = snap(db)
    preview = invoke(capsys, PREVIEW, 0, "preview")
    assert (preview["quantity"], preview["revision"]) == (7, 0)
    invoke(capsys, HISTORY, 1, "correction_not_found")
    assert snap(db) == (before, ledger)
    applied = invoke(capsys, APPLY, 0, "applied")
    assert applied["delta"] == -3 and applied["operator_id"] == "engineer"
    assert applied["reason"] == "Сверка" and applied["notes"] == ""
    assert stock(db)[:2] == (4, 1)
    after, actual_ledger = snap(db)
    assert actual_ledger == ledger
    assert {key for key in before if before[key] != after[key]} == {
        "inventory", "stock_corrections",
    }
    history = invoke(capsys, HISTORY, 0, "found")
    replay = invoke(capsys, APPLY, 0, "already_applied")
    for field in ("correction_id", "operator_id", "applied_at", "old_quantity",
                  "new_quantity", "old_revision", "new_revision", "reason", "notes"):
        assert history[field] == replay[field] == applied[field]
    assert snap(db) == (after, ledger)


def test_locked_database(db, bound, capsys):  # noqa: F811
    before = snap(db)
    with maintenance_lock(db):
        invoke(capsys, APPLY, 4, "storage_error")
    assert snap(db) == before


def test_changed_identity(db, bound, monkeypatch, capsys):  # noqa: F811
    before = snap(db)
    assert bound.expected_identity is not None
    changed = replace(bound, expected_identity=(bound.expected_identity[0], 0))
    targets = iter([bound, changed])
    monkeypatch.setattr(cli, "authorize_target", lambda *args: next(targets))
    invoke(capsys, APPLY, 3, "access_denied")
    assert snap(db) == before


def test_core_identity_mismatch(db, bound):  # noqa: F811
    before = snap(db)
    wrong = replace(bound, expected_identity=(0, 0))
    result = sc.preview_correction(lambda action: wrong, "MTA-001", "COLA")
    assert result.status == "storage_error"
    assert snap(db) == before


def test_preflight_failure(db, bound, monkeypatch, capsys):  # noqa: F811
    before = snap(db)
    def failed(*args):
        raise OSError("preflight output failed")
    monkeypatch.setattr(cli, "_confirm", failed)
    invoke(capsys, APPLY, 4, "storage_error")
    assert snap(db) == before


def test_interrupted_before_service(db, bound, monkeypatch, capsys):  # noqa: F811
    before = snap(db)
    def interrupted(*args):
        raise KeyboardInterrupt
    monkeypatch.setattr(cli, "_confirm", interrupted)
    invoke(capsys, APPLY, 5, "cancelled")
    assert snap(db) == before


def test_interrupted_after_commit(db, bound, monkeypatch, capsys):  # noqa: F811
    original = sc.apply_correction
    def interrupted(authorize, request):
        result = original(authorize, request)
        assert result.status == "applied"
        raise KeyboardInterrupt
    monkeypatch.setattr(sc, "apply_correction", interrupted)
    invoke(capsys, APPLY, 4, "storage_error")
    assert stock(db)[:2] == (4, 1)
    monkeypatch.setattr(sc, "apply_correction", original)
    invoke(capsys, APPLY, 0, "already_applied")
    assert stock(db)[:2] == (4, 1)
