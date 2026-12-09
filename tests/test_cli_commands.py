"""CLI adapter contract tests; trusted test doubles, not OS authorization evidence."""
import json
from contextlib import nullcontext

import pytest

from mta_project import cli
from mta_project.authorization import AuthorizationError
from mta_project.services import stock_correction as sc

CID = "550e8400-e29b-41d4-a716-446655440000"
PREFIX = ["stock-correction"]
APPLY = PREFIX + [
    "apply", "--environment", "TEST", "--device-id", "MTA-001",
    "--product-id", "COLA", "--expected-quantity", "7",
    "--expected-revision", "0", "--new-quantity", "4",
    "--reason-code", "OTHER", "--reason", "Сверка", "--format", "json",
]


@pytest.fixture
def target(monkeypatch, tmp_path):
    value = sc.AuthorizedTarget("engineer", "TEST", tmp_path / "mta.db", (1, 2))
    monkeypatch.setattr(cli, "authorize_target", lambda *args: value)
    monkeypatch.setattr(cli, "maintenance_lock", lambda path: nullcontext())
    return value


def test_yes_requires_uuid(target, capsys):
    assert cli.main(APPLY + ["--yes"]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "invalid_parameters"


def test_apply_exact_request(target, monkeypatch, capsys):
    def apply(authorize, request):
        assert authorize("apply") == target
        assert request.correction_id == CID
        assert request.reason == "Сверка"
        assert request.notes == ""
        return sc.CorrectionResult("no_change")
    monkeypatch.setattr(sc, "apply_correction", apply)
    assert cli.main(APPLY + ["--yes", "--correction-id", CID, "--notes", ""]) == 1
    output = capsys.readouterr()
    assert json.loads(output.out)["status"] == "no_change"
    assert CID in output.err


def test_reauth_changed_target(target, monkeypatch, capsys):
    changed = sc.AuthorizedTarget("other", "TEST", target.path, target.expected_identity)
    values = iter([target, changed])
    monkeypatch.setattr(cli, "authorize_target", lambda *args: next(values))
    def apply(authorize, request):
        assert authorize("apply") is None
        return sc.CorrectionResult("access_denied")
    monkeypatch.setattr(sc, "apply_correction", apply)
    assert cli.main(APPLY + ["--yes", "--correction-id", CID]) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "access_denied"


def test_denial_no_preflight(monkeypatch, capsys):
    def denied(*args):
        raise AuthorizationError("private path")
    monkeypatch.setattr(cli, "authorize_target", denied)
    assert cli.main(APPLY + ["--yes", "--correction-id", CID]) == 3
    output = capsys.readouterr()
    assert "private path" not in output.err + output.out
    assert CID not in output.err + output.out


def test_noninteractive_cancel(target, monkeypatch, capsys):
    class Input:
        def isatty(self):
            return False
    monkeypatch.setattr(cli.sys, "stdin", Input())
    assert cli.main(APPLY) == 5
    assert json.loads(capsys.readouterr().out)["status"] == "cancelled"


def test_no_arbitrary_operator(capsys):
    with pytest.raises(SystemExit) as error:
        cli.main(APPLY + ["--operator-id", "other"])
    assert error.value.code == 2
    assert "other" not in capsys.readouterr().err
