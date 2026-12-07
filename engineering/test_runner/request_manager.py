"""MTR v1: initial strict request validation; no execution or Git authorization."""
import json
import re
from datetime import datetime


class RequestRejected(ValueError):
    """Invalid or unsupported request."""


def require(condition, message):
    if not condition:
        raise RequestRejected(message)


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def reject_constant(value):
    raise RequestRejected(f"invalid JSON constant: {value}")


def fields(obj, required, optional=()):
    require(type(obj) is dict, "expected object")
    require(set(required) <= obj.keys(), "missing required fields")
    require(obj.keys() <= set(required) | set(optional), "unknown fields")


def positive(value, maximum):
    return type(value) is int and 1 <= value <= maximum


def choices(values, allowed):
    return (type(values) is list and bool(values)
            and all(type(v) in (str, int) and v in allowed for v in values)
            and len(set(values)) == len(values))


def test_id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,79}", value) is not None


def parse_request(raw):
    """Validate the initial supported subset of v1. Git checks are separate."""
    require(isinstance(raw, str) and len(raw.encode("utf-8")) <= 65536,
            "request too large or not text")
    try:
        req = json.loads(raw, object_pairs_hook=unique_pairs, parse_constant=reject_constant)
    except (ValueError, RecursionError) as exc:
        raise RequestRejected(str(exc)) from exc
    fields(req, ("request_version", "test_id", "created_at", "description",
                 "target_commit", "development_stage", "level", "profile",
                 "environments", "checks", "acceptance", "limits"),
           ("parent_test_id", "schemas"))
    require(type(req["request_version"]) is int and req["request_version"] == 1, "unsupported version")
    require(test_id(req["test_id"]), "invalid test_id")
    parent = req.get("parent_test_id")
    require(parent is None or (test_id(parent) and parent != req["test_id"]), "invalid parent")
    require(isinstance(req["target_commit"], str) and
            re.fullmatch(r"[0-9a-f]{40}", req["target_commit"]) is not None, "full SHA required")
    for key in ("description", "development_stage"):
        require(isinstance(req[key], str) and 0 < len(req[key].strip()) <= 500, f"invalid {key}")
    stamp = req["created_at"]
    require(isinstance(stamp, str) and re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z", stamp) is not None,
        "UTC timestamp required")
    try:
        datetime.fromisoformat(stamp)
    except ValueError as exc:
        raise RequestRejected("invalid calendar timestamp") from exc
    require(isinstance(req["level"], str) and req["level"] in ("L1", "L2", "L3", "L4"), "unknown level")
    require(isinstance(req["profile"], str) and req["profile"] in
            ("QUICK", "STANDARD", "REGRESSION", "CROSS_PLATFORM", "CONCURRENCY",
             "MIGRATION", "RELEASE", "CUSTOM"), "unknown profile")
    require(choices(req["environments"], ("ubuntu-26.04", "windows-2025")), "invalid environments")
    require(choices(req["checks"], ("ruff", "ty", "pytest", "wheel_smoke")), "unsupported checks")
    schemas = req.get("schemas")
    if "pytest" in req["checks"]:
        require(choices(schemas, (6, 8)) and all(type(s) is int for s in schemas), "invalid schemas")
    else:
        require(schemas is None, "schemas require pytest")
    limits = req["limits"]
    fields(limits, ("timeout_minutes", "max_parallel_jobs"))
    require(positive(limits["timeout_minutes"], 20), "timeout outside MVP limit")
    require(positive(limits["max_parallel_jobs"], 4), "parallel limit")
    require(len(req["environments"]) * (len(schemas) if schemas else 1) <= 4, "matrix too large")
    acc = req["acceptance"]
    if "pytest" in req["checks"]:
        fields(acc, ("max_failures", "max_errors", "max_skipped"), ("expected_tests", "min_tests"))
        require(("expected_tests" in acc) != ("min_tests" in acc), "choose EXACT or MINIMUM")
        count = acc.get("expected_tests", acc.get("min_tests"))
        require(type(count) is int and count > 0, "positive test count required")
        for key in ("max_failures", "max_errors", "max_skipped"):
            require(type(acc[key]) is int and acc[key] == 0, "zero tolerance in initial MVP")
    else:
        fields(acc, ())
    return req
