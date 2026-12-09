"""Real process identity and native filesystem primitives, no installation mutation."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mta_project.authorization import current_identity, _check_linux_object
from mta_project.windows_config import TRUSTED_OWNERS


def test_native_identity(monkeypatch):
    monkeypatch.setenv("USERNAME", "spoofed-engineer")
    monkeypatch.setenv("USER", "spoofed-engineer")
    monkeypatch.setenv("SUDO_UID", "999999")
    identity = current_identity()
    if sys.platform == "linux":
        assert identity.platform == "linux"
        assert identity.identifier == os.getuid() == os.geteuid()
    elif sys.platform == "win32":
        # Independent native command, not the environment username.
        import csv
        raw = subprocess.check_output(["whoami", "/user", "/fo", "csv", "/nh"],
                                      encoding="utf-8", errors="replace")
        sid = next(csv.reader(raw.strip().splitlines()))[-1]
        assert identity.platform == "windows"
        assert identity.identifier == sid
    else:
        pytest.fail("Unsupported MTR platform")


def test_native_untrusted_configuration(tmp_path):
    path = tmp_path / "untrusted.json"
    path.write_text("{}", encoding="utf-8")
    if sys.platform == "linux":
        path.chmod(0o666)
        from mta_project.authorization import AuthorizationError

        with pytest.raises(AuthorizationError):
            _check_linux_object(path.stat(), directory=False)
    elif sys.platform == "win32":
        # This only checks native identity/owner classification. The full
        # positive and negative handle-based DACL tests require provisioning.
        identity = current_identity()
        assert identity.identifier not in TRUSTED_OWNERS
        assert Path(path).is_file()
    else:
        pytest.fail("Unsupported MTR platform")
