"""CLI-01.1 registry and permission tests (not platform acceptance)."""
import json

import pytest

from mta_project import authorization as auth


def registry(**changes):
    user = {
        "operator_id": "engineer", "display_name": "Engineer", "enabled": True,
        "role": "ENGINEER", "os_identities": [{"platform": "linux", "uid": 1001}],
        "allowed_environments": ["TEST"],
    }
    user.update(changes)
    return json.dumps({"schema_version": 1, "users": [user]})


@pytest.mark.parametrize("role,allowed", [
    ("OPERATOR", False), ("ENGINEER", True), ("DEVELOPER", True),
])
@pytest.mark.parametrize("permission", sorted(auth.PERMISSIONS))
def test_roles(role, allowed, permission):
    users = auth.parse_registry(registry(role=role))
    if allowed:
        assert auth.check_permission(users, auth.Identity("linux", 1001),
                                     permission, "TEST").operator_id == "engineer"
    else:
        with pytest.raises(auth.AuthorizationError):
            auth.check_permission(users, auth.Identity("linux", 1001),
                                  permission, "TEST")


@pytest.mark.parametrize("changes", [
    {"enabled": 1}, {"role": "ADMIN"}, {"operator_id": ""},
    {"allowed_environments": ["PROD"]}, {"allowed_environments": ["TEST", "TEST"]},
    {"os_identities": [{"platform": "linux", "uid": True}]},
    {"os_identities": [{"platform": "linux", "uid": -1}]},
    {"os_identities": []}, {"extra": True},
])
def test_bad_registry(changes):
    with pytest.raises(auth.AuthorizationError):
        auth.parse_registry(registry(**changes))


@pytest.mark.parametrize("source", [
    '{"schema_version":1,"schema_version":1,"users":[]}',
    '{"schema_version":true,"users":[]}',
    '{"schema_version":NaN,"users":[]}',
])
def test_strict_json(source):
    with pytest.raises(auth.AuthorizationError):
        auth.parse_registry(source)


def test_duplicate_identity():
    data = json.loads(registry())
    second = dict(data["users"][0], operator_id="other")
    data["users"].append(second)
    with pytest.raises(auth.AuthorizationError):
        auth.parse_registry(json.dumps(data))


@pytest.mark.parametrize("environment", ["DEV", "PROD", "UNKNOWN"])
def test_environment_denied(environment):
    with pytest.raises(auth.AuthorizationError):
        auth.check_permission(auth.parse_registry(registry()),
                              auth.Identity("linux", 1001),
                              "stock_correction.apply", environment)


def test_disabled_and_unknown():
    for users, identity in [
        (auth.parse_registry(registry(enabled=False)), auth.Identity("linux", 1001)),
        (auth.parse_registry(registry()), auth.Identity("linux", 1002)),
    ]:
        with pytest.raises(auth.AuthorizationError):
            auth.check_permission(users, identity, "stock_correction.apply", "TEST")


def test_unknown_permission():
    with pytest.raises(auth.AuthorizationError):
        auth.check_permission(auth.parse_registry(registry()),
                              auth.Identity("linux", 1001), "unknown", "TEST")
