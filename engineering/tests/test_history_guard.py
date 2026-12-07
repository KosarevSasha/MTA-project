import subprocess
import tempfile
import unittest
from pathlib import Path
from engineering.test_runner.history_guard import audit
from engineering.test_runner.request_manager import RequestRejected

class HistoryGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.git("init")
        self.git("config","user.email","test@example.invalid")
        self.git("config","user.name","Test")
        self.write("engineering/requests/OLD.json","old")
        self.write("engineering/reports/old.json","old report")
        self.write("engineering/recovery_requests/1-1.json","old recovery")
        self.baseline=self.commit()
    def git(self,*args):
        return subprocess.check_output(["git","-C",str(self.root),*args],stderr=subprocess.STDOUT,text=True).strip()
    def write(self,path,value):
        p=self.root/path
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(value)
    def commit(self):
        self.git("add","-A")
        self.git("commit","-m","fixture")
        return self.git("rev-parse","HEAD")
    def check(self):
        return audit(self.root,self.git("rev-parse","HEAD"),self.baseline)
    def test_allowed_additions_and_code(self):
        for p in ("engineering/requests/NEW.json","engineering/reports/new.json","engineering/recovery_requests/2-1.json","engineering/test_runner/example.py","engineering/docs/example.md"):
            self.write(p,"new")
        self.commit()
        self.assertEqual(self.check(),{"commits":1,"additions":3})
    def test_existing_request_modified(self):
        self.write("engineering/requests/OLD.json","changed")
        self.commit()
        with self.assertRaises(RequestRejected): self.check()
    def test_existing_report_deleted(self):
        (self.root/"engineering/reports/old.json").unlink()
        self.commit()
        with self.assertRaises(RequestRejected): self.check()
    def test_recovery_modified(self):
        self.write("engineering/recovery_requests/1-1.json","changed")
        self.commit()
        with self.assertRaises(RequestRejected): self.check()
    def test_modify_and_restore_still_rejected(self):
        self.write("engineering/requests/OLD.json","changed")
        self.commit()
        self.write("engineering/requests/OLD.json","old")
        self.commit()
        with self.assertRaises(RequestRejected): self.check()
    def test_new_then_delete_rejected(self):
        self.write("engineering/reports/new.json","new")
        self.commit()
        (self.root/"engineering/reports/new.json").unlink()
        self.commit()
        with self.assertRaises(RequestRejected): self.check()
    def test_missing_baseline_rejected(self):
        self.git("checkout","--orphan","other")
        self.write("unrelated.txt","unrelated")
        head=self.commit()
        with self.assertRaises(RequestRejected): audit(self.root,head,self.baseline)
    def test_invalid_new_path(self):
        self.write("engineering/reports/nested/new.json","new")
        self.commit()
        with self.assertRaises(RequestRejected): self.check()
