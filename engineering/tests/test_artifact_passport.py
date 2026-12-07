import hashlib
import tempfile
import unittest
from pathlib import Path
from engineering.test_runner.artifact_passport import passport,inventory,verify_inventory,category

class PassportTests(unittest.TestCase):
    def metadata(self,raw):
        return dict(id=1,digest="sha256:"+hashlib.sha256(raw).hexdigest(),expired=False,size_in_bytes=len(raw),created_at="2026-12-07T10:00:00Z",expires_at="2027-01-06T10:00:00Z",archive_download_url="https://api.github.com/repos/example/actions/artifacts/1/zip",name="evidence")
    def test_metadata(self):
        raw=b"zip"
        p=passport(self.metadata(raw),raw,dict(test_id="T",run_id=1,run_attempt=1),"PLAN")
        self.assertTrue(p["verified"])
        self.assertEqual(p["size_bytes"],3)
    def test_expired_or_corrupt(self):
        raw=b"zip"
        a=self.metadata(raw)
        for key,value in (("expired",True),("size_in_bytes",4),("digest","sha256:"+"0"*64),("expires_at",a["created_at"])):
            with self.subTest(key=key),self.assertRaises(ValueError):
                passport({**a,key:value},raw,dict(test_id="T",run_id=1,run_attempt=1),"PLAN")
    def test_categories(self):
        self.assertEqual([category(x) for x in ("mtr-plan.json","environment.json","result.json","setup-uv.log","pytest-001.xml","test.whl","report.json")],["PLAN","ENVIRONMENT","EXECUTION","LOG","JUNIT","BUILD","REPORT"])
    def test_inventory(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"result.json").write_text("{}")
            (root/"a.log").write_text("ok")
            (root/"test.whl").write_bytes(b"wheel")
            manifest=dict(version=1,files=inventory(root))
            (root/"manifest.json").write_text("{}")
            members,issues=verify_inventory(root,manifest,1,{},dict(status="ERROR"))
            self.assertEqual(issues,[])
            self.assertEqual(len(members),4)
            (root/"a.log").write_text("changed")
            (root/"test.whl").unlink()
            members,issues=verify_inventory(root,manifest,1,{},dict(status="ERROR"))
            self.assertEqual(set(issues),{"manifest mismatch: a.log","manifest mismatch: test.whl"})
            self.assertFalse(next(x for x in members if x["name"]=="a.log")["verified"])
    def test_required_wheel(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"result.json").write_text("{}")
            manifest=dict(version=1,files=inventory(root))
            (root/"manifest.json").write_text("{}")
            _,issues=verify_inventory(root,manifest,1,dict(checks=["wheel_smoke"]),dict(status="PASSED"))
            self.assertIn("required wheel missing or ambiguous",issues)
