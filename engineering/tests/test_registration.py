import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from test_request_manager import valid
from engineering.test_runner.request_manager import register_request, RequestRejected


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "MTR test")
        self.git("commit", "--allow-empty", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")
        self.dir = self.repo / "engineering/requests"
        self.dir.mkdir(parents=True)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], stderr=subprocess.STDOUT).decode().strip()

    def add(self, ident="MTR-TEST-001", **changes):
        req = valid()
        req.update(test_id=ident, target_commit=self.base)
        req.update(changes)
        (self.dir / f"{ident}.json").write_text(json.dumps(req), encoding="utf-8")

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "request")
        return self.git("rev-parse", "HEAD")

    def test_registration(self):
        self.add()
        head = self.commit()
        self.assertEqual(register_request(self.repo, self.base, head, [self.base])["test_id"], "MTR-TEST-001")

    def test_unknown_target(self):
        self.add(target_commit="f"*40)
        with self.assertRaises(RequestRejected):
            register_request(self.repo, self.base, self.commit(), [self.base])

    def test_multiple(self):
        self.add()
        self.add("MTR-TEST-002")
        with self.assertRaises(RequestRejected):
            register_request(self.repo, self.base, self.commit(), [self.base])

    def test_untrusted(self):
        self.git("commit", "--allow-empty", "-qm", "unapproved")
        previous = self.git("rev-parse", "HEAD")
        self.add(target_commit=previous)
        with self.assertRaises(RequestRejected):
            register_request(self.repo, previous, self.commit(), [self.base])

    def test_modified(self):
        self.add()
        previous = self.commit()
        self.add(description="changed")
        with self.assertRaises(RequestRejected):
            register_request(self.repo, previous, self.commit(), [self.base])

    def test_reused_id(self):
        self.add()
        self.commit()
        (self.dir / "MTR-TEST-001.json").unlink()
        previous = self.commit()
        self.add()
        with self.assertRaises(RequestRejected):
            register_request(self.repo, previous, self.commit(), [self.base])

    def test_parent(self):
        self.add()
        previous = self.commit()
        self.add("MTR-TEST-002", parent_test_id="MTR-TEST-001")
        self.assertEqual(register_request(self.repo, previous, self.commit(), [self.base])["parent_test_id"], "MTR-TEST-001")

    def test_missing_parent(self):
        self.add(parent_test_id="MTR-MISSING")
        with self.assertRaises(RequestRejected):
            register_request(self.repo, self.base, self.commit(), [self.base])

    def test_extra_file(self):
        self.add()
        (self.repo / "extra").write_text("extra")
        with self.assertRaises(RequestRejected):
            register_request(self.repo, self.base, self.commit(), [self.base])
