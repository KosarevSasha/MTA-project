"""CLI-01.2 target configuration tests (no production files)."""
import json

import pytest

from mta_project.authorization import AuthorizationError
from mta_project.database_binding import parse_bindings


def config(**paths):
    return json.dumps({
        "schema_version": 1,
        "environments": {key: {"database_path": str(path)} for key, path in paths.items()},
    })


def test_existing_target(tmp_path):
    path = tmp_path.resolve() / "mta.db"
    path.touch()
    assert parse_bindings(config(TEST=path))["TEST"][0] == path


def test_same_file_denied(tmp_path):
    path = tmp_path.resolve() / "mta.db"
    path.touch()
    with pytest.raises(AuthorizationError):
        parse_bindings(config(TEST=path, DEV=path))


def test_missing_does_not_create(tmp_path):
    path = tmp_path.resolve() / "missing.db"
    with pytest.raises(AuthorizationError):
        parse_bindings(config(TEST=path))
    assert not path.exists()


@pytest.mark.parametrize("environment", ["PROD", "UNKNOWN"])
def test_environment_denied(tmp_path, environment):
    with pytest.raises(AuthorizationError):
        parse_bindings(config(**{environment: tmp_path / "mta.db"}))


def test_relative_denied():
    with pytest.raises(AuthorizationError):
        parse_bindings(config(TEST="mta.db"))
