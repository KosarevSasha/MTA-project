"""Internal v2 event comparison on known-time schema-5 payloads."""

from datetime import datetime

import pytest

from mta_project.services.event_normalizer import (
    Comparison,
    canonical_stored_v2,
    canonical_v2,
    compare_v2,
    parse_json,
)
from mta_project.services.event_sequence import SequenceMetadata


def _stored(**changes):
    row = {
        "api_version": 2, "event_id": "MTA-001-E0000000125",
        "device_id": "MTA-001", "event_type": "SALE", "session_id": "S125",
        "created_at": "2026-12-06T08:00:00Z",
        "data": '{"product_id":"COLA","price":150}',
        "event_seq": 125, "boot_id": "a" * 32, "boot_seq": 1, "uptime_ms": 100,
    }
    row.update(changes)
    return row


def _incoming(**changes):
    row = _stored(**changes)
    return canonical_v2(
        row["event_id"], row["device_id"], row["event_type"], row["session_id"],
        datetime.fromisoformat(row["created_at"]), parse_json(row["data"]),
        SequenceMetadata(row["event_seq"], row["boot_id"], row["boot_seq"], row["uptime_ms"]),
    )


def test_v2_identical_normalization():
    incoming = _incoming(
        created_at="2026-12-06T11:00:00+03:00",
        data='{"price":150,"product_id":"COLA"}',
    )
    assert compare_v2(incoming, _stored()) == Comparison.IDENTICAL
    assert "received_at" not in parse_json(incoming)


@pytest.mark.parametrize("changes", [
    {"event_seq": 126},
    {"boot_id": "b" * 32},
    {"boot_seq": 2},
    {"uptime_ms": 101},
    {"data": '{"product_id":"COLA","price":151}'},
    {"session_id": "S126"},
    {"created_at": "2026-12-06T08:00:01Z"},
])
def test_v2_changed_content(changes):
    assert compare_v2(_incoming(**changes), _stored()) == Comparison.CONFLICT


@pytest.mark.parametrize("changes", [
    {"api_version": 3},
    {"event_seq": None},
    {"event_id": "WRONG"},
    {"data": '{"price":150,"price":151}'},
    {"created_at": "2026-12-06T08:00:00"},
])
def test_v2_uncomparable_history(changes):
    assert compare_v2(_incoming(), _stored(**changes)) == Comparison.UNCOMPARABLE


def test_v2_legacy_id_collision():
    assert compare_v2(_incoming(), _stored(api_version=1)) == Comparison.CONFLICT


def test_v2_safe_noncanonical_id():
    assert parse_json(_incoming(event_id="OTHER-ID"))["event_id"] == "OTHER-ID"
    with pytest.raises(ValueError, match="identity"):
        _incoming(event_id="unsafe id")


def test_v2_maximum_identity_length():
    device = "A" * 64
    event_id = device + "-E0000000125"
    payload = _incoming(device_id=device, event_id=event_id)
    assert len(parse_json(payload)["event_id"]) == 76
    assert canonical_stored_v2(_stored(device_id=device, event_id=event_id)) == payload
