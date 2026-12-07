import hashlib
import io
import json
import unittest
import zipfile
from engineering.test_runner.report_registry import build_entry,verify_archived
from engineering.test_runner.recovery import passport_contract,PASSPORT_BASELINE

class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.data=json.dumps(dict(report_version=1,test_id="T",run_id=12,run_attempt=1,finished=True,status="PASSED",runner_commit="a"*40)).encode()
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr("T-run-12-attempt-1.json",self.data)
        self.raw=b.getvalue()
        self.a=dict(id=5,name="mtr-report-12-1",digest="sha256:"+hashlib.sha256(self.raw).hexdigest(),expired=False,size_in_bytes=len(self.raw),created_at="2026-01-01T00:00:00Z",expires_at="2026-01-31T00:00:00Z",archive_download_url="https://api.github.com/repos/example/actions/artifacts/5/zip")
    def entry(self):
        return build_entry(self.a,self.raw,hashlib.sha256(self.data).hexdigest(),12,1,verified_at="2026-01-02T00:00:00Z")
    def test_exact_report_and_passport(self):
        e,d=self.entry()
        self.assertEqual(d,self.data)
        self.assertEqual(e["passport"]["artifact_type"],"REPORT")
        self.assertEqual(verify_archived(e,d)["status"],"PASSED")
    def test_expired_primary_archive_does_not_invalidate_history(self):
        e,d=self.entry()
        # Expiration is in the past; no network or present-time validity test.
        self.assertEqual(verify_archived(e,d)["status"],"PASSED")
        with self.assertRaises(ValueError):
            build_entry(self.a,self.raw,hashlib.sha256(d).hexdigest(),12,1,verified_at="2026-02-01T00:00:00Z")
    def test_changed_archived_bytes(self):
        e,d=self.entry()
        with self.assertRaisesRegex(ValueError,"digest mismatch"):
            verify_archived(e,d+b" ")
    def test_wrong_report_digest(self):
        with self.assertRaisesRegex(ValueError,"report digest mismatch"):
            build_entry(self.a,self.raw,"0"*64,12,1,verified_at="2026-01-02T00:00:00Z")
    def test_original_contract(self):
        def g(*args):
            return "commit" if args[0]=="cat-file" else PASSPORT_BASELINE
        self.assertTrue(passport_contract("a"*40,g))
        def legacy(*args):
            return "commit" if args[0]=="cat-file" else "b"*40
        self.assertFalse(passport_contract("a"*40,legacy))
        with self.assertRaises(ValueError):
            passport_contract("bad",g)
