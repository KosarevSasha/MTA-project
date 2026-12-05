from datetime import datetime

import pytest

from mta_project.services.event_normalizer import (
    Comparison,
    canonical_json,
    canonical_v1,
    compare_v1,
    fingerprint,
    parse_json,
)


def payload(data, timestamp="2026-12-05T09:00:00Z", session=None):
    return canonical_v1("E1", "MTA-001", "LOAD", session,
                        datetime.fromisoformat(timestamp), data)


@pytest.mark.parametrize(("left", "right", "equal"), [
    ('{"a":1,"b":{"x":2,"y":3}}', '{"b":{"y":3,"x":2},"a":1}', True),
    ('{"v":10}', '{"v": 10}', True),
    ('{"v":1}', '{"v":1.0}', False),
    ('{"v":1}', '{"v":true}', False),
    ('{"v":1}', '{"v":"1"}', False),
    ('{"v":null}', '{}', False),
    ('{"v":[1,2]}', '{"v":[2,1]}', False),
    ('{"v":"COLA"}', '{"v":"cola"}', False),
    ('{"v":"\\u0041"}', '{"v":"A"}', True),
])
def test_canonical_json(left, right, equal):
    assert (canonical_json(parse_json(left)) == canonical_json(parse_json(right))) is equal


@pytest.mark.parametrize("raw", [
    '{"a":1,"a":2}', '{"a":{"x":1,"x":2}}', '{"v":NaN}',
    '{"v":Infinity}', '{"v":-Infinity}',
])
def test_invalid_json(raw):
    with pytest.raises(ValueError):
        parse_json(raw)


def test_overflow_is_not_canonical():
    with pytest.raises(ValueError):
        canonical_json(parse_json('{"v":1e999}'))


def test_time_and_fingerprint():
    first = payload({"quantity": 1})
    second = payload({"quantity": 1}, "2026-12-05T12:00:00+03:00")
    assert first == second
    assert fingerprint(first) == fingerprint(second)
    assert len(fingerprint(first)) == 64
    assert fingerprint(first) != fingerprint(payload({"quantity": 2}))
    assert first != payload({"quantity": 1}, session="")


@pytest.mark.parametrize(("change", "expected"), [
    ({}, Comparison.IDENTICAL),
    ({"device_id": "other"}, Comparison.CONFLICT),
    ({"event_type": "UNLOAD"}, Comparison.CONFLICT),
    ({"session_id": ""}, Comparison.CONFLICT),
    ({"created_at": "2026-12-05T12:00:00+03:00"}, Comparison.IDENTICAL),
    ({"created_at": "2026-12-05T09:00:01Z"}, Comparison.CONFLICT),
    ({"created_at": "2026-12-05T09:00:00"}, Comparison.UNCOMPARABLE),
    ({"data": '{"quantity":2}'}, Comparison.CONFLICT),
    ({"data": '{"quantity":1,"quantity":1}'}, Comparison.UNCOMPARABLE),
    ({"data": '[]'}, Comparison.UNCOMPARABLE),
])
def test_compare_stored(change, expected):
    stored = {
        "event_id": "E1", "device_id": "MTA-001", "event_type": "LOAD",
        "session_id": None, "created_at": "2026-12-05T09:00:00Z",
        "data": '{"quantity":1}', **change,
    }
    assert compare_v1(payload({"quantity": 1}), stored) == expected


@pytest.mark.parametrize("data", [
    '{"quantity":1,"extra":0.10000000000000001}',
    '{"quantity":1,"extra":1e-999}',
])
def test_lossy_historical_float_is_uncomparable(data):
    stored = {
        "event_id": "E1", "device_id": "MTA-001", "event_type": "LOAD",
        "session_id": None, "created_at": "2026-12-05T09:00:00Z", "data": data,
    }
    assert compare_v1(payload({"quantity": 1, "extra": 0.1}), stored) == Comparison.UNCOMPARABLE
