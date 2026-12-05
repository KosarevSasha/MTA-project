"""Targeted regression coverage for defects found during R10."""

import logging
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from fastapi import HTTPException

from mta_project.models import DeviceEvent
from mta_project.services import events
from mta_project.storage import operational


@pytest.mark.parametrize(
    ("event_type", "data", "field"),
    [
        ("LOAD", {"product_id": "COLA", "quantity": 0}, "data.quantity"),
        (
            "SALE",
            {"product_id": "COLA", "price": -1, "payment": "SUCCESS", "dispense": "SUCCESS"},
            "data.price",
        ),
    ],
)
def test_def001_validation_reports_field(event_type, data, field):
    event = DeviceEvent(
        event_id="regression-001",
        device_id="MTA-TEST",
        event_type=event_type,
        session_id="test-session",
        created_at=datetime.now(UTC),
        data=data,
    )
    with pytest.raises(HTTPException) as exc:
        events.process_event(event)
    assert exc.value.status_code == 400
    assert exc.value.detail == {
        "status": "bad_request",
        "event_id": event.event_id,
        "reason": f"{field} must be a positive integer",
    }


def test_def002_database_failure_logs_event_id(monkeypatch, caplog):
    @contextmanager
    def unavailable_db():
        raise sqlite3.OperationalError("simulated database failure")
        yield  # pragma: no cover

    monkeypatch.setattr(events, "get_db_connection", unavailable_db)
    event = DeviceEvent(
        event_id="regression-002",
        device_id="MTA-TEST",
        event_type="LOAD",
        created_at=datetime.now(UTC),
        data={"product_id": "COLA", "quantity": 1},
    )
    with (
        caplog.at_level(logging.ERROR, logger=events.logger.name),
        pytest.raises(HTTPException) as exc,
    ):
        events.process_event(event)
    assert exc.value.status_code == 503
    assert exc.value.detail == "Database temporarily unavailable"
    records = [r for r in caplog.records if r.name == events.logger.name]
    assert len(records) == 1
    assert records[0].getMessage() == f"Event database failure: {event.event_id}"
    assert records[0].exc_info is not None
    assert isinstance(records[0].exc_info[1], sqlite3.OperationalError)


@pytest.mark.parametrize("failing_pragma", ["foreign_keys", "journal_mode"])
def test_def004_connection_closes_on_setup_failure(failing_pragma, monkeypatch):
    connection = Mock(spec=sqlite3.Connection)

    def execute(sql):
        if failing_pragma in sql:
            raise sqlite3.OperationalError("simulated PRAGMA failure")

    connection.execute.side_effect = execute
    monkeypatch.setenv("MTA_DB_PATH", "regression.db")
    with patch.object(operational.sqlite3, "connect", return_value=connection) as connect:
        with (
            pytest.raises(sqlite3.OperationalError, match="simulated PRAGMA failure"),
            operational.get_db_connection(),
        ):
            pytest.fail("A failed connection must not be yielded")
        connect.assert_called_once_with(
            Path("regression.db").resolve().as_uri() + "?mode=rw", timeout=5, uri=True
        )
    connection.close.assert_called_once_with()
