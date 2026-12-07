"""MTR v1 structural validation and read-only Git registration checks."""
import json
import re
import subprocess
from datetime import datetime
from engineering.test_runner.profile_catalog import QUICK_TARGETS, CONCURRENCY_TARGETS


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
           ("parent_test_id", "schemas", "test_set", "repetitions"))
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
    validate_profile(req)
    return req

def validate_profile(req):
    """Reject unsupported combinations rather than silently weaken a profile."""
    profile, level = req["profile"], req["level"]
    os_set, schemas, checks = set(req["environments"]), set(req.get("schemas") or []), set(req["checks"])
    linux, both = {"ubuntu-26.04"}, {"ubuntu-26.04", "windows-2025"}
    full = {"ruff", "ty", "pytest", "wheel_smoke"}
    if level in ("L1", "L2", "L3"):
        require(os_set == linux, "L1-L3 default to Linux in initial implementation")
    if level == "L3":
        require(schemas == {6, 8} and "pytest" in checks, "L3 requires full regression")
    if level == "L4":
        require(os_set == both and schemas == {6, 8} and full <= checks, "L4 requires complete release matrix")
    special = profile in ("QUICK","CONCURRENCY","MIGRATION")
    if not special:
        require("test_set" not in req and "repetitions" not in req, "selection only for special profiles")
    if special:
        require(level in ("L1","L2") and os_set == linux and len(schemas)==1,
                "special profiles require L1/L2 and one Linux schema")
        require("pytest" in checks, "special profiles require pytest")
        require(isinstance(req.get("test_set"),str), "approved test_set required")
        if profile == "QUICK":
            require(level=="L1" and checks=={"ruff","ty","pytest"} and req["test_set"] in QUICK_TARGETS,
                    "invalid QUICK profile")
            require("repetitions" not in req, "QUICK does not repeat")
        elif profile == "CONCURRENCY":
            require(checks=={"pytest"} and req["test_set"] in CONCURRENCY_TARGETS,
                    "invalid CONCURRENCY profile")
            require(positive(req.get("repetitions"),100), "repetitions must be 1..100")
            require("expected_tests" in req["acceptance"], "CONCURRENCY requires EXACT per iteration")
            expected = 2 if req["test_set"]=="CONCURRENT_CONFLICTS" else 3
            require(req["acceptance"]["expected_tests"]==expected, "incorrect per-iteration test count")
        else:
            require(level=="L2" and checks=={"pytest","wheel_smoke"} and req["test_set"]=="MIGRATION_SUITE",
                    "invalid MIGRATION profile")
            require("repetitions" not in req, "MIGRATION does not repeat")
        return
    if profile == "STANDARD":
        require(os_set == linux and len(schemas) == 1 and {"ruff", "ty", "pytest"} <= checks,
                "invalid STANDARD profile")
    elif profile == "REGRESSION":
        require(schemas == {6, 8} and "pytest" in checks, "invalid REGRESSION profile")
    elif profile == "CROSS_PLATFORM":
        require(os_set == both and schemas == {6, 8} and "pytest" in checks, "invalid CROSS_PLATFORM profile")
    elif profile == "RELEASE":
        require(level == "L4", "RELEASE requires L4")
    elif profile == "CUSTOM":
        pass
    else:
        raise RequestRejected(f"profile not implemented yet: {profile}")


class RegistrationError(RuntimeError):
    """Git infrastructure or evidence is unavailable."""


def git(repo, *args, allowed=(0,)):
    try:
        p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                           timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RegistrationError("Git unavailable") from exc
    if p.returncode not in allowed:
        raise RegistrationError(f"Git {args[0]} failed: {p.returncode}")
    return p


def output(repo, *args):
    return git(repo, *args).stdout.decode("utf-8", errors="strict").strip()


def require_commit(repo, sha):
    require(isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha) is not None, "invalid commit SHA")
    p = git(repo, "cat-file", "-t", sha, allowed=(0, 1, 128))
    require(p.returncode == 0 and p.stdout.strip() == b"commit", "unknown or non-commit SHA")


def register_request(repo, before, head, trusted_tips):
    """Read-only validation of one push and its immutable request.

    trusted_tips must originate from independently approved refs, never the request.
    Caller must supply a complete, non-shallow checkout and trusted event SHAs.
    """
    if output(repo, "rev-parse", "--is-shallow-repository") != "false":
        raise RegistrationError("full Git history required")
    require_commit(repo, before)
    require_commit(repo, head)
    require(output(repo, "rev-list", "--parents", "-n", "1", head).split() == [head, before],
            "one non-merge commit required")
    prefix = "engineering/requests/"
    changes = git(repo, "diff", "--name-status", "-z", "--no-renames", before, head).stdout.split(b"\0")
    require(len(changes) == 3 and changes[0] == b"A" and changes[-1] == b"",
            "registration commit must add exactly one file")
    path = changes[1].decode("utf-8")
    require(path.startswith(prefix) and path.endswith(".json"), "invalid request path")
    ident = path[len(prefix):-5]
    require(test_id(ident), "invalid request filename")
    entry = output(repo, "ls-tree", head, "--", path)
    require(entry.startswith("100644 blob "), "request must be a regular file")
    history = output(repo, "log", "--full-history", "--format=%H", before, "--", path)
    require(not history, "test ID previously registered")
    raw = git(repo, "show", f"{head}:{path}").stdout
    require(len(raw) <= 65536, "request too large")
    try:
        req = parse_request(raw.decode("utf-8"))
    except UnicodeError as exc:
        raise RequestRejected("invalid UTF-8 request") from exc
    require(req["test_id"] == ident, "filename and ID differ")
    parent = req.get("parent_test_id")
    if parent:
        parent_path = f"{prefix}{parent}.json"
        p = git(repo, "cat-file", "-e", f"{before}:{parent_path}", allowed=(0, 1, 128))
        require(p.returncode == 0, "parent request missing")
        old = parse_request(git(repo, "show", f"{before}:{parent_path}").stdout.decode("utf-8"))
        require(old["test_id"] == parent, "invalid parent record")
    target = req["target_commit"]
    require_commit(repo, target)
    require(bool(trusted_tips), "no approved target tips")
    for tip in trusted_tips:
        require_commit(repo, tip)
    require(any(git(repo, "merge-base", "--is-ancestor", target, tip, allowed=(0, 1)).returncode == 0
                for tip in trusted_tips), "target outside approved history")
    return req
